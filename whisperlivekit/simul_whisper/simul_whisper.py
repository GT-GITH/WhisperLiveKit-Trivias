import logging
import os
import subprocess
from time import time
from typing import List, Optional, Tuple

import numpy as np
import torch
import torch.nn.functional as F

from whisperlivekit.backend_support import (faster_backend_available,
                                            mlx_backend_available)
from whisperlivekit import no_text
from whisperlivekit.timed_objects import ASRToken
from whisperlivekit.whisper import DecodingOptions, tokenizer
from whisperlivekit.whisper.audio import (N_FRAMES, N_SAMPLES,
                                          TOKENS_PER_SECOND,
                                          log_mel_spectrogram, pad_or_trim)
from whisperlivekit.whisper.decoding import (BeamSearchDecoder, GreedyDecoder,
                                             SuppressTokens)
from whisperlivekit.whisper.timing import median_filter

from ..timed_objects import PUNCTUATION_MARKS
from .beam import BeamPyTorchInference
from .config import AlignAttConfig
from .decoder_state import DecoderState
from .eow_detection import fire_at_boundary, load_cif
from .token_buffer import TokenBuffer

DEC_PAD = 50257
from whisperlivekit.server_logging import DEBUG_LOG, spoken
logger = logging.getLogger(__name__)

# Bovengrens voor nieuwe TEKST-tokens per seconde audio in één infer()-aanroep (zie de
# lusbeveiliging in infer()). Whisper's eigen maximum: n_text_ctx // 2 = 224 tokens per
# 30 s-venster ~ 7.5/s; normale spraak ligt rond 3-7/s.
MAX_TEXT_TOKENS_PER_S = 8

# A/B-schakelaars voor het live-buffer-onderzoek (2026-11-17). Standaard ongewijzigd.
# Commit 7095524 (maart 2026) maakte de rewind-detectie gevoeliger (200 -> 120 frames)
# EN verving de oorspronkelijke afhandeling ("omit": alleen de tokens van deze stap
# weggooien) door een volledige reset die tot 30 s audio + alle context weggooit.
#   TRIVIAS_LIVE_REWIND=reset (standaard, huidig) | omit (oorspronkelijk SimulStreaming)
#   TRIVIAS_LIVE_REWIND_FRAMES=<n>  drempel in frames (leeg = config.rewind_threshold)
LIVE_REWIND_MODE = os.environ.get("TRIVIAS_LIVE_REWIND", "reset")
LIVE_REWIND_FRAMES = int(os.environ.get("TRIVIAS_LIVE_REWIND_FRAMES", "0") or 0)
# A/B live-haperen (2026-11-18): "geen spraak, stop" vuurde 345 van 353 keer midden in
# echte spraak (yt4/yt2, p mediaan 0.63-0.65 bij drempel 0.5). Leeg = config.nonspeech_prob
# (0.5, ongewijzigd); >1.0 = uit (de VAC filtert stilte al voor de decoder).
LIVE_NONSPEECH_PROB = (float(os.environ["TRIVIAS_LIVE_NONSPEECH_PROB"])
                       if os.environ.get("TRIVIAS_LIVE_NONSPEECH_PROB") else None)
# Live-start (live-test 2026-11-19, sessie ebaacadc): het eerste token van een segment
# wordt geforceerd (blank/EOT onderdrukt). Op 0.92 s buffer (0.82 s stilte + 0.1 s
# spraak) koos de decoder ' İ' met logprob -1.96, aandacht op de stilte (frame 6); dat
# token werd vastgelegd en trok 'İzlediğiniz için teşekkür ederim' mee -- de echte
# eerste zin verscheen live nooit. Is het eerste token van een nog leeg segment zo
# onzeker, dan niets vastleggen en op meer audio wachten (zelfde criterium als
# Whisper's logprob_threshold -1.0). 'off' = uit.
# Alleen wachten zolang de buffer korter is dan MAX_BUFFER_S: onbegrensd wachten gaf in
# de A/B (2026-11-19) 13.4 s live-stilte bij de tolk (echte spraak waar Whisper blijvend
# twijfelt tussen ' De' en ' Ze', logprob ~-1.6). Met grens 2.0 s (A/B C vs A, 6
# scenario's): definitieve tekst identiek, live gemist 12 -> 11, live-WER opgeteld
# 2.24 -> 2.01, langste stilte hooguit ~1 s langer. Daarom standaard aan.
def _env_float_or_off(name: str, default: Optional[float]) -> Optional[float]:
    v = os.environ.get(name)
    if v is None or v.strip() == "":
        return default
    return None if v.strip().lower() == "off" else float(v)


# Kanaal met twee talen (tolk): per beurt de taal kiezen uit het paar. Wachten tot er genoeg
# spraak is; bij twijfel iets langer, maar nooit langer dan MAX (dan wint de waarschijnlijkste).
LANG_PAIR_MIN_S = 1.0
LANG_PAIR_MAX_S = 2.5
LANG_PAIR_MIN_P = 0.8
# Zwijgen (taal zonder spraakherkenning) pas na meer spraak: na 1 s wordt Nederlands nog in
# 30% van de gevallen niet herkend, na 2 s in 2% (zie no_text.py).
LANG_MUTE_MIN_S = 2.5
LANG_MUTE_MAX_S = 4.0

LIVE_FIRST_TOKEN_MIN_LOGPROB = _env_float_or_off("TRIVIAS_LIVE_FIRST_TOKEN_MIN_LOGPROB", -1.0)
LIVE_FIRST_TOKEN_MAX_BUFFER_S = _env_float_or_off("TRIVIAS_LIVE_FIRST_TOKEN_MAX_BUFFER_S", 2.0)

# [DIAG][GPU] (2026-08-23) onderzoek naar sporadisch trage encoder-aanroepen
# (zie [DIAG][LIVE_PERF] hieronder): op verzoek rechtstreeks in het serverlog
# opgenomen i.p.v. een losse handmatige `nvidia-smi -l 1`-sessie ernaast nodig
# te hebben. clocks.sm/clocks.max.sm + pstate testen direct de hypothese dat
# de GPU tussen bursts in terugzakt naar een lagere energiestand (geen
# "persistence mode") en bij hervatten eerst moet opschalen. Gethrottled
# (max. 1x per _GPU_DIAG_INTERVAL_S) en volledig fail-safe: nvidia-smi
# ontbreken/falen mag de transcriptie nooit raken, dus altijd een stille
# no-op bij een fout (bv. lokaal zonder GPU tijdens ontwikkelen).
_last_gpu_diag_log = 0.0
_GPU_DIAG_INTERVAL_S = 2.0 if DEBUG_LOG else 30.0


def _diag_log_gpu_state() -> None:
    global _last_gpu_diag_log
    now = time()
    if now - _last_gpu_diag_log < _GPU_DIAG_INTERVAL_S:
        return
    _last_gpu_diag_log = now
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=clocks.sm,clocks.max.sm,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,pstate",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=2.0,
        )
        if result.returncode == 0 and result.stdout.strip():
            logger.info(f"[DIAG][GPU] sm_clock_MHz,max_sm_clock_MHz,util_pct,mem_used_MiB,mem_total_MiB,temp_C,power_W,pstate = {result.stdout.strip()}")
    except Exception as e:
        logger.debug(f"[DIAG][GPU] nvidia-smi query mislukt (fail-safe genegeerd): {e}")

if mlx_backend_available():
    from mlx_whisper.audio import \
        log_mel_spectrogram as mlx_log_mel_spectrogram
    from mlx_whisper.transcribe import pad_or_trim as mlx_pad_or_trim

if faster_backend_available():
    from faster_whisper.audio import pad_or_trim as fw_pad_or_trim
    from faster_whisper.feature_extractor import FeatureExtractor

USE_MLCORE = False


def load_coreml_encoder():
    try:
        from coremltools.models import MLModel
    except ImportError:
        logger.warning("coremltools is not installed")
        return None
    COREML_ENCODER_PATH = os.environ.get("MLCORE_ENCODER_PATH", "whisperlivekit/whisper/whisper_encoder.mlpackage")
    _coreml_encoder = MLModel(COREML_ENCODER_PATH)
    spec = _coreml_encoder.get_spec()
    _coreml_input_name = spec.description.input[0].name if spec.description.input else "mel"
    _coreml_output_name = spec.description.output[0].name if spec.description.output else None
    return _coreml_encoder, _coreml_input_name, _coreml_output_name


class AlignAtt:
    """
    Alignment-based Attention decoder for SimulStreaming.
    
    This class is now hookless - the model can be shared across multiple
    sessions, with each session maintaining its own DecoderState.
    """
    
    # Property accessors for backward compatibility
    @property
    def speaker(self):
        return self.state.speaker
    
    @speaker.setter
    def speaker(self, value):
        self.state.speaker = value
    
    @property
    def global_time_offset(self):
        return self.state.global_time_offset
    
    @global_time_offset.setter
    def global_time_offset(self, value):
        self.state.global_time_offset = value
    
    def __init__(
            self, 
            cfg: AlignAttConfig,
            loaded_model=None,
            mlx_encoder=None,
            fw_encoder=None,
        ) -> None:
        self.logger = logging.getLogger("whisperlivekit.simul_whisper.AlignAtt")
        self.logger.setLevel(logging.DEBUG)
        self.logger.debug("🔥 AlignAtt logger ACTIVE, DEBUG level 🔥")
        self.language_pair = None      # (taal1, taal2) bij een tolkkanaal
        self._muted = False            # deze beurt is in een taal zonder spraakherkenning (no_text.py)
        self._language_pending = False  # taal van deze beurt nog niet (zeker) bekend
        self._segment_open = False  # audio ontvangen sinds de laatste infer()?
        # Shared model reference (can be shared across sessions)
        self.model = loaded_model
        self.mlx_encoder = mlx_encoder
        self.fw_encoder = fw_encoder            
        if fw_encoder:
            self.fw_feature_extractor = FeatureExtractor(feature_size=self.model.dims.n_mels)
        self.coreml_encoder_tuple = None
        if USE_MLCORE:
            self.coreml_encoder_tuple = load_coreml_encoder()
        self.use_mlcore = self.coreml_encoder_tuple is not None
        
        self.device = 'cuda' if torch.cuda.is_available() else 'cpu'
        
        logger.info(f"Model dimensions: {self.model.dims}")
        self.decode_options = DecodingOptions(
            language=cfg.language, 
            without_timestamps=True,
            task=cfg.task
        )
        self.tokenizer_is_multilingual = cfg.tokenizer_is_multilingual
        
        self.max_text_len = self.model.dims.n_text_ctx
        self.num_decoder_layers = len(self.model.decoder.blocks)
        self.cfg = cfg
        
        #GT added for debug   
        self.logger.debug("=== ALIGNATT CONFIGURATION ===")
        for k, v in vars(self.cfg).items():
            self.logger.debug(f"{k}: {v}")
        self.logger.debug("=== END CONFIGURATION ===")

        if self.cfg.max_context_tokens is None:
            self.max_context_tokens = self.max_text_len
        else:
            self.max_context_tokens = self.cfg.max_context_tokens

        # Initialize per-session state
        self.state = DecoderState()
        self._init_state(cfg)
        # Coöperatief stopsignaal voor de decodeerlus (gezet door audio_processor bij een
        # time-out). asyncio.wait_for kan de thread waarin infer() draait niet stoppen;
        # zonder dit signaal liep een vastgelopen infer() door terwijl de time-out-reset
        # dezelfde decoderstatus al aanpaste -> beschadigde kv-cache en een reeks
        # 'size of tensor a (6) must match ... (4)'-fouten (live YouTube-test 2026-11-15).
        self.abort_requested = False
        
    def _init_state(self, cfg: AlignAttConfig):
        """Initialize the per-session decoder state."""
        # Create tokenizer
        self.create_tokenizer(cfg.language if cfg.language != "auto" else None)
        self.state.tokenizer = self.tokenizer
        self.state.detected_language = cfg.language if cfg.language != "auto" else None
        
        # Timing state
        self.state.global_time_offset = 0.0
        self.state.last_attend_frame = -cfg.rewind_threshold
        self.state.speaker = -1
        
        # CIF helpers for end-of-word boundary detection
        self.state.CIFLinear, self.state.always_fire, self.state.never_fire = load_cif(
            cfg,
            n_audio_state=self.model.dims.n_audio_state,
            device=self.model.device
        )

        # Build alignment source mapping from model's alignment_heads
        self.state.align_source = {}
        self.state.num_align_heads = 0
        for layer_rank, head_id in self.model.alignment_heads.indices().T:
            layer_rank = layer_rank.item()
            heads = self.state.align_source.get(layer_rank, [])
            heads.append((self.state.num_align_heads, head_id.item()))
            self.state.align_source[layer_rank] = heads
            self.state.num_align_heads += 1

        # Build suppress tokens function
        suppress_tokens = [
            self.tokenizer.transcribe,
            self.tokenizer.translate,
            self.tokenizer.sot,
            self.tokenizer.sot_prev,
            self.tokenizer.sot_lm,
            self.tokenizer.no_timestamps,
        ] + list(self.tokenizer.all_language_tokens)
        if self.tokenizer.no_speech is not None:
            suppress_tokens.append(self.tokenizer.no_speech)
        suppress_tokens = tuple(sorted(set(suppress_tokens)))
        logger.debug(f"Suppress tokens: {suppress_tokens}")
        sup_tokens = SuppressTokens(suppress_tokens)
        self.state.suppress_tokens_fn = lambda logits: sup_tokens.apply(logits, None)

        # Initialize tokens
        self.init_tokens()
        self.init_context()

        # Set up decoder type
        self.state.decoder_type = cfg.decoder_type
        if cfg.decoder_type == "greedy":
            logger.info("Using greedy decoder")
            self.state.token_decoder = GreedyDecoder(0.0, self.tokenizer.eot)
        elif cfg.decoder_type == "beam":
            logger.info("Using beam decoder")
            self.state.inference = BeamPyTorchInference(self.model, self.state.initial_token_length)
            self.state.inference.kv_cache = self.state.kv_cache
            self.state.token_decoder = BeamSearchDecoder(
                inference=self.state.inference, 
                eot=self.tokenizer.eot, 
                beam_size=cfg.beam_size
            )

    def warmup(self, audio):
        try:
            self.insert_audio(audio)
            self.infer(is_last=True)
            self.refresh_segment(complete=True)
            logger.info("Model warmed up successfully")
        except Exception as e:
            logger.exception(f"Model warmup failed: {e}")

    def create_tokenizer(self, language=None):
        self.tokenizer = tokenizer.get_tokenizer(
            multilingual=self.tokenizer_is_multilingual,  
            language=language,
            num_languages=self.model.num_languages,
            task=self.decode_options.task
        )
        self.state.tokenizer = self.tokenizer

    def init_context(self):
        kw = {'tokenizer': self.tokenizer, 
              'device': self.model.device, 
              'prefix_token_ids': [self.tokenizer.sot_prev]}
        self.state.context = TokenBuffer.empty(**kw)
        if self.cfg.static_init_prompt is not None:
            self.state.context = TokenBuffer.from_text(self.cfg.static_init_prompt, **kw)
        if self.cfg.init_prompt is not None:
            self.state.context.text += self.cfg.init_prompt

    def init_tokens(self):
        logger.debug(f"init tokens, {len(self.state.segments)}")
        # init tokens (mandatory prompt)
        self.state.initial_tokens = torch.tensor(
            self.tokenizer.sot_sequence_including_notimestamps, 
            dtype=torch.long, 
            device=self.model.device).unsqueeze(0)
        self.state.initial_token_length = self.state.initial_tokens.shape[1]
        self.state.sot_index = self.tokenizer.sot_sequence.index(self.tokenizer.sot)
        logger.debug(f"init tokens after, {len(self.state.segments)}")
        self.state.tokens = [self.state.initial_tokens]

    def trim_context(self):
        logger.debug("Trimming context")
        c = len(self.state.context.as_token_ids()) - len(self.state.context.prefix_token_ids)
        logger.debug(f"Context text: {self.state.context.as_text()}")
        l = sum(t.shape[1] for t in self.state.tokens) + c
        if self.cfg.static_init_prompt is None:
            after = 0
        else:
            after = len(self.cfg.static_init_prompt)
        while c > self.max_context_tokens or l > self.max_text_len - 20:
            t = self.state.context.trim_words(after=after)
            l -= t
            c -= t
            logger.debug(f"len {l}, c {c}, max_context_tokens {self.max_context_tokens}")
            if t == 0:
                break
        logger.debug(f"Context after trim: {self.state.context.text} (len: {l})")


    def logits(
        self, 
        tokens: torch.Tensor, 
        audio_features: torch.Tensor,
        return_cross_attn: bool = False
    ):
        """Get logits from decoder, optionally returning cross-attention weights."""
        if self.state.decoder_type == "greedy":
            return self.model.decoder(
                tokens, audio_features, 
                kv_cache=self.state.kv_cache,
                return_cross_attn=return_cross_attn
            )
        else:
            logger.debug(f"Logits shape: {tokens.shape}")
            return self.state.inference.logits(
                tokens, audio_features,
                return_cross_attn=return_cross_attn
            )
    

    def refresh_segment(self, complete=False):
        logger.debug("Refreshing segment:")

        # 1) Cache/state eerst echt opschonen
        try:
            self._clean_cache()
        except Exception as e:
            logger.warning(f"[refresh_segment] clean_cache failed: {e}")

        # 2) Tokens + context opnieuw initialiseren
        self._language_pending = self.language_pair is not None
        self._muted = False
        self.init_tokens()
        self.state.last_attend_frame = -self.cfg.rewind_threshold
        self.state.cumulative_time_offset = 0.0
        self.init_context()
        logger.debug(f"Context: {self.state.context}")

        # 3) Audio-segmentbuffer resetten / inkorten
        if not complete and len(self.state.segments) > 2:
            self.state.segments = self.state.segments[-2:]
        else:
            logger.debug("removing all segments.")
            self.state.segments = []
        # cumulative_time_offset is hierboven op 0 gezet en (een deel van) de buffer is
        # weg: de tijd van de weggegooide audio zit nergens meer in. Voorheen bleef de
        # live-klok daardoor tot 30 s per reset achter (live-test 2026-11-15: 50-130 s
        # achterstand -> live-woorden in al definitieve blokken -> weggesnoeid of midden
        # tussen de definitieve tekst). De verwerker, die de audioklok kent, ijkt opnieuw.
        self.state.needs_reanchor = True

        # 4) Incomplete hypotheses weggooien
        self.state.pending_incomplete_tokens = []

        # 5) BEAM-SAFE re-init van inference/token decoder
        if self.state.decoder_type == "beam":
            self.state.inference = BeamPyTorchInference(
                self.model,
                self.state.initial_token_length
            )
            self.state.inference.kv_cache = self.state.kv_cache
            self.state.token_decoder = BeamSearchDecoder(
                inference=self.state.inference,
                eot=self.tokenizer.eot,
                beam_size=self.cfg.beam_size
            )
        elif self.state.decoder_type == "greedy":
            self.state.token_decoder = GreedyDecoder(0.0, self.tokenizer.eot)

        self.state.log_segments += 1

    def fire_at_boundary(self, chunked_encoder_feature: torch.Tensor):
        if self.state.always_fire: 
            return True
        if self.state.never_fire: 
            return False
        return fire_at_boundary(chunked_encoder_feature, self.state.CIFLinear)

    def _current_tokens(self):
        toks = self.state.tokens
        # very first infer: duplicate start of seq to beam_size
        if toks[0].shape[0] == 1:
            toks[0] = toks[0].repeat_interleave(self.cfg.beam_size, dim=0)

        # Positie van <|startoftranscript|> in de prompt die naar het model gaat. Met
        # context ervoor schuift die op; de no-speech-kans moet op DEZE positie gelezen
        # worden. Met de oude vaste sot_index (=0) werd bij gevulde context de positie
        # van <|startofprev|> gelezen -- betekenisloos getal, vaak > 0.5 -> live viel
        # stil zodra de buffer vol raakte (bewezen 2026-11-15: 233/233 stops bij volle
        # buffer hadden gevulde context; op de juiste positie p ~ 0.000).
        self.state.prompt_sot_index = self.state.sot_index
        if not self.state.context.is_empty():
            context_toks = self.state.context.as_tensor_beam(self.cfg.beam_size, device=self.model.device)
            toks = [context_toks] + toks
            self.state.prompt_sot_index = context_toks.shape[1] + self.state.sot_index

        # make it one tensor
        if len(toks) > 1:
            current_tokens = torch.cat(toks, dim=1)
        else:
            current_tokens = toks[0]
        logger.debug("debug print current_tokens:")
        self.debug_print_tokens(current_tokens)
        return current_tokens


    def debug_print_tokens(self, tokens):
        for i in range(self.cfg.beam_size):
            logger.debug(self.tokenizer.decode_with_timestamps(tokens[i].tolist()))

    ### audio buffer 

    def segments_len(self):
        segments_len = sum(s.shape[0] for s in self.state.segments) / 16000
        return segments_len

    def _apply_minseglen(self):
        segments_len = self.segments_len()
        # wait for long enough audio to start
        if segments_len < self.cfg.audio_min_len: 
            logger.debug("waiting for next segment")
            return False
        return True

    def insert_audio(self, segment=None):
        if self._muted:
            return  # klok wordt na de pauze opnieuw geijkt (_reanchor_live_clock)
        if segment is not None:
            # Eén segment per decodeerstap: hieronder verdwijnt per weggegooid segment ook één
            # stuk tekst (state.tokens). Losse blokken tussen twee stappen zouden de tekst
            # dus te vroeg wissen; na 30 s was de context leeg en kwamen er halve woorden
            # ("posit", "tevred", gemeten 2026-12-08).
            if self._segment_open and self.state.segments:
                self.state.segments[-1] = torch.cat([self.state.segments[-1], segment])
            else:
                self.state.segments.append(segment)
            self._segment_open = True

        removed_len = 0
        # len of audio is bigger than buffer_len. Going to remove the first segment
        segments_len = self.segments_len()
        while len(self.state.segments) > 1 and segments_len > self.cfg.audio_max_len:
            removed_len = self.state.segments[0].shape[0] / 16000
            segments_len -= removed_len
            self.state.last_attend_frame -= int(TOKENS_PER_SECOND * removed_len)
            self.state.cumulative_time_offset += removed_len  # Track cumulative time removed
            self.state.segments = self.state.segments[1:]
            # [DIAG] end_buffer-drift onderzoek (2026-07-19): elke ophoging van
            # cumulative_time_offset buiten _hard_reset_live_decoder om (audio_processor.py)
            # loopt via dit pad -- removed_len hoort exact de duur van het verwijderde
            # segment te zijn, nooit meer.
            logger.debug(
                f"[DIAG][OFFSET_TRIM] cumulative_time_offset += {removed_len:.2f}s -> "
                f"{self.state.cumulative_time_offset:.2f}s (segments resterend: {len(self.state.segments)})"
            )
            logger.debug(f"remove segments: {len(self.state.segments)} {len(self.state.tokens)}, cumulative offset: {self.state.cumulative_time_offset:.2f}s")
            if len(self.state.tokens) > 1:
                self.state.context.append_token_ids(self.state.tokens[1][0, :].tolist())
                self.state.tokens = [self.state.initial_tokens] + self.state.tokens[2:]
        return removed_len

    def _clean_cache(self):
        """Clean the kv_cache after each inference step."""
        self.state.clean_cache()

    @torch.no_grad()
    def lang_id(self, encoder_features):
        """Language detection from encoder features.
        This code is trimmed and copy-pasted from whisper.decoding.detect_language.
        """
        # forward pass using a single token, startoftranscript
        n_audio = encoder_features.shape[0]
        x = torch.tensor([[self.tokenizer.sot]] * n_audio).to(self.model.device)  # [n_audio, 1]
        # Note: don't use kv_cache for language detection
        logits = self.model.logits(x, encoder_features)[:, 0]

        # collect detected languages; suppress all non-language tokens
        mask = torch.ones(logits.shape[-1], dtype=torch.bool)
        mask[list(self.tokenizer.all_language_tokens)] = False
        logits[:, mask] = -np.inf
        language_tokens = logits.argmax(dim=-1)
        language_token_probs = logits.softmax(dim=-1).cpu()
        language_probs = [
            {
                c: language_token_probs[i, j].item()
                for j, c in zip(self.tokenizer.all_language_tokens, self.tokenizer.all_language_codes)
            }
            for i in range(n_audio)
        ]

        single = encoder_features.ndim == 2
        if single:
            language_tokens = language_tokens[0]
            language_probs = language_probs[0]

        self._clean_cache()
        return language_tokens, language_probs

    def set_language_pair(self, lang1: str, lang2: str) -> None:
        # lang1 kent Whisper altijd; lang2 mag onbekend zijn (online_factory, no_text.py)
        if lang1 == lang2 or lang1 not in self.tokenizer.all_language_codes:
            logger.warning(f"[LIVE][TAAL] taalpaar {lang1}/{lang2} niet bruikbaar, live blijft op {self.tokenizer.language}")
            return
        self.language_pair = (lang1, lang2)
        self._language_pending = True

    def _choose_language(self, encoder_feature, is_last: bool) -> str:
        """Kies de taal van deze beurt: 'ok', 'wait' (meer audio nodig) of 'switched' (taal
        gewisseld nadat er al tekst was vastgelegd: opnieuw encoderen met alleen nieuwe audio)."""
        _, probs = self.lang_id(encoder_feature)
        p1, p2 = (probs[0].get(c) for c in self.language_pair)
        unknown2 = p2 is None
        if unknown2:
            p1 = no_text.p_known(p1)
            p2 = 1.0 - p1
        lang = self.language_pair[0] if p1 >= p2 else self.language_pair[1]
        p = max(p1, p2) / max(p1 + p2, 1e-9)
        dur = self.segments_len()
        mute = unknown2 and lang == self.language_pair[1]
        min_s, max_s = (LANG_MUTE_MIN_S, LANG_MUTE_MAX_S) if mute else (LANG_PAIR_MIN_S, LANG_PAIR_MAX_S)
        sure = dur >= min_s and (p >= LANG_PAIR_MIN_P or dur >= max_s)
        if not sure and not is_last:
            return "wait"
        # Korte uiting ("Ja.") gevolgd door een adempauze: nu kiezen, straks opnieuw kijken.
        self._language_pending = not sure
        if mute:
            # Geen tekst tot de volgende pauze (refresh_segment); de batch zet de markering.
            self._muted = sure
            logger.info(f"[LIVE][TAAL] {lang} p={p:.2f} na {dur:.1f}s: geen spraakherkenning, geen live-tekst")
            return "wait"
        has_text = any(t.shape[1] for t in self.state.tokens[1:])
        changed = lang != self.state.detected_language
        logger.info(f"[LIVE][TAAL] {lang} p={p:.2f} na {dur:.1f}s zeker={sure} gewisseld={changed}")
        if not changed:
            return "ok"
        self.create_tokenizer(lang)
        self.state.detected_language = lang
        self.state.pending_incomplete_tokens = []
        self.state.last_attend_frame = -self.cfg.rewind_threshold
        self.init_tokens()
        self.init_context()
        if has_text and len(self.state.segments) > 1:
            # Al getoonde audio niet nog eens decoderen in de andere taal
            self.state.cumulative_time_offset += dur - self.state.segments[-1].shape[0] / 16000
            self.state.segments = self.state.segments[-1:]
            return "switched"
        return "ok"

    ### transcription / translation

    @torch.no_grad()
    def infer(self, is_last=False):
        new_segment = True
        if self._muted:
            return []
        if len(self.state.segments) == 0:
            logger.debug("No segments, nothing to do")
            return []
        if not self._apply_minseglen():
            logger.debug(f"applied minseglen {self.cfg.audio_min_len} > {self.segments_len()}.")
            input_segments = torch.cat(self.state.segments, dim=0)
            return []

        if self._language_pending and not is_last and self.segments_len() < LANG_PAIR_MIN_S:
            return []
        was_open, self._segment_open = self._segment_open, False

        # input_segments is concatenation of audio, it's one array
        if len(self.state.segments) > 1:
            input_segments = torch.cat(self.state.segments, dim=0)
        else:
            input_segments = self.state.segments[0]

        beg_encode = time()
        if self.use_mlcore:
            coreml_encoder, coreml_input_name, coreml_output_name = self.coreml_encoder_tuple
            mel_padded = log_mel_spectrogram(
                input_segments,
                n_mels=self.model.dims.n_mels,
                padding=N_SAMPLES,
                device="cpu",
            ).unsqueeze(0)
            mel = pad_or_trim(mel_padded, N_FRAMES)
            content_mel_len = int((mel_padded.shape[2] - mel.shape[2]) / 2)
            mel_np = np.ascontiguousarray(mel.numpy())
            ml_inputs = {coreml_input_name or "mel": mel_np}
            coreml_outputs = coreml_encoder.predict(ml_inputs)
            if coreml_output_name and coreml_output_name in coreml_outputs:
                encoder_feature_np = coreml_outputs[coreml_output_name]
            else:
                encoder_feature_np = next(iter(coreml_outputs.values()))
            encoder_feature = torch.as_tensor(
                np.array(encoder_feature_np),
                device=self.device,
            )
        if self.mlx_encoder:
            mlx_mel_padded = mlx_log_mel_spectrogram(audio=input_segments.detach(), n_mels=self.model.dims.n_mels, padding=N_SAMPLES)
            mlx_mel = mlx_pad_or_trim(mlx_mel_padded, N_FRAMES, axis=-2)
            mlx_encoder_feature = self.mlx_encoder.encoder(mlx_mel[None])
            encoder_feature = torch.as_tensor(mlx_encoder_feature)
            content_mel_len = int((mlx_mel_padded.shape[0] - mlx_mel.shape[0])/2)
        elif self.fw_encoder:
            audio_length_seconds = len(input_segments) / 16000   
            content_mel_len = int(audio_length_seconds * 100)//2      
            mel_padded_2 = self.fw_feature_extractor(waveform=input_segments.numpy(), padding=N_SAMPLES)[None, :]
            mel = fw_pad_or_trim(mel_padded_2, N_FRAMES, axis=-1)
            encoder_feature_ctranslate = self.fw_encoder.encode(mel)
            if self.device == 'cpu': #it seems that on gpu, passing StorageView to torch.as_tensor fails and wrapping in the array works
                encoder_feature_ctranslate = np.array(encoder_feature_ctranslate)
            try:
                encoder_feature = torch.as_tensor(encoder_feature_ctranslate, device=self.device)
            except TypeError: # Normally the cpu condition should prevent having exceptions, but just in case:
                encoder_feature = torch.as_tensor(np.array(encoder_feature_ctranslate), device=self.device)
        else:
            # mel + padding to 30s
            mel_padded = log_mel_spectrogram(input_segments, n_mels=self.model.dims.n_mels, padding=N_SAMPLES,
                                                device=self.device).unsqueeze(0)
            # trim to 3000
            mel = pad_or_trim(mel_padded, N_FRAMES)
            # the len of actual audio
            content_mel_len = int((mel_padded.shape[2] - mel.shape[2])/2)
            encoder_feature = self.model.encoder(mel)
        end_encode = time()
        # [DIAG] end_buffer-drift onderzoek (2026-07-19): content_mel_len bepaalt tot welk
        # encoder-frame de attention-gebaseerde tokentijdstempel mag reiken (zie
        # _process_cross_attention hieronder). Als deze waarde negatief of groter dan
        # segments_len()*50 (frames/s op 20ms-resolutie) is, is dat een aanwijzing dat het
        # "echte-audio"-gedeelte van een sterk opgevulde 30s-chunk verkeerd wordt bepaald --
        # een kandidaat-oorzaak voor tokentijdstempels die verder reiken dan er audio is.
        _diag_segments_len_s = self.segments_len()
        _diag_max_plausible_frames = int(_diag_segments_len_s * 50) + 5  # marge
        if content_mel_len < 0 or content_mel_len > _diag_max_plausible_frames:
            logger.warning(
                f"[DIAG][CONTENT_MEL_LEN] verdachte waarde: content_mel_len={content_mel_len} "
                f"terwijl segments_len={_diag_segments_len_s:.2f}s "
                f"(max plausibel ~{_diag_max_plausible_frames} frames), "
                f"cumulative_time_offset={self.state.cumulative_time_offset:.2f}s"
            )
        # [DIAG][LIVE_PERF] (2026-08-23) onderzoek naar groeiende live-lag: puur
        # observerend, geen gedragswijziging. Meet per infer()-aanroep de
        # encoder-duur apart van de (hieronder gemeten) decode-lus-duur, plus de
        # actuele omvang van state.tokens/state.segments -- om te zien of de
        # vertraging meegroeit met het aantal tokens (decoder-context, zie
        # _current_tokens()) of met de audiobufferduur (encoder-input), of geen
        # van beide (dan is de oorzaak elders, bv. GPU-contentie met de
        # batch-worker).
        _diag_total_tokens = sum(t.shape[1] for t in self.state.tokens)
        logger.debug(
            f"[DIAG][LIVE_PERF] encoder_duration={end_encode - beg_encode:.3f}s "
            f"segments_len={_diag_segments_len_s:.2f}s state_tokens_items={len(self.state.tokens)} "
            f"state_tokens_total={_diag_total_tokens}"
        )
        _diag_log_gpu_state()

        if self._language_pending:
            choice = self._choose_language(encoder_feature, is_last)
            if choice == "wait":
                self._segment_open = was_open
                return []
            if choice == "switched":
                return self.infer(is_last)

        if self.cfg.language == "auto" and self.state.detected_language is None and self.state.first_timestamp:
            seconds_since_start = self.segments_len() - self.state.first_timestamp
            if seconds_since_start >= 2.0:
                language_tokens, language_probs = self.lang_id(encoder_feature) 
                top_lan, p = max(language_probs[0].items(), key=lambda x: x[1])
                print(f"Detected language: {top_lan} with p={p:.4f}")
                self.create_tokenizer(top_lan)
                self.state.last_attend_frame = -self.cfg.rewind_threshold
                self.state.cumulative_time_offset = 0.0
                self.init_tokens()
                self.init_context()
                self.state.detected_language = top_lan
                logger.info(f"Tokenizer language: {self.tokenizer.language}, {self.tokenizer.sot_sequence_including_notimestamps}")

        self.trim_context()
        current_tokens = self._current_tokens()
   
        fire_detected = self.fire_at_boundary(encoder_feature[:, :content_mel_len, :])


        sum_logprobs = torch.zeros(self.cfg.beam_size, device=self.device)
        completed = False
        # punctuation_stop = False

        attn_of_alignment_heads = None
        most_attended_frame = None

        token_len_before_decoding = current_tokens.shape[1]
        # Nog niets vastgelegd in dit segment (alleen de verplichte prompt)?
        segment_empty = sum(t.shape[1] for t in self.state.tokens[1:]) == 0

        l_absolute_timestamps = []
        
        accumulated_cross_attns = []
        
        audio_duration_s = self.segments_len()
        # Lusbeveiliging in TEKST-tokens per seconde audio. Voorheen
        # audio_duration_s * TOKENS_PER_SECOND * 2 -- maar TOKENS_PER_SECOND is 50 AUDIO-
        # frames/s (whisper/audio.py), geen teksttokens: bij 30 s buffer een grens van
        # 3000, die een herhalingslus ('Evet, evet, Evet, evet...', live-test
        # 2026-11-15, 173 stappen) nooit afkapte vóór de 15 s-time-out. Whisper's eigen
        # maximum is n_text_ctx // 2 = 224 tokens per 30 s-venster (~7.5/s); hier
        # MAX_TEXT_TOKENS_PER_S = 8/s, min 20 voor korte buffers.
        max_tokens_per_chunk = max(20, int(audio_duration_s * MAX_TEXT_TOKENS_PER_S))
        tokens_produced_this_chunk = 0
        _diag_decode_loop_start = time()  # [DIAG][LIVE_PERF], zie loggingregel na de lus

        while not completed and current_tokens.shape[1] < self.max_text_len:  # bos is 3 tokens
            tokens_produced_this_chunk += 1

            if self.abort_requested:
                logger.warning(
                    f"[LIVE][ABORT] decodeerlus gestopt op verzoek (time-out) na "
                    f"{tokens_produced_this_chunk - 1} tokens; nieuwe tokens weggegooid"
                )
                current_tokens = current_tokens[:, :token_len_before_decoding]
                break

            if tokens_produced_this_chunk > max_tokens_per_chunk:
                logger.warning(f"[Loop Detection] Too many tokens ({tokens_produced_this_chunk}) for {audio_duration_s:.2f}s audio. Breaking.")
                current_tokens = current_tokens[:, :token_len_before_decoding]  # Discard all new tokens
                break

            if new_segment:
                tokens_for_logits = current_tokens
            else:
                # only need to use the last token except in the first forward pass
                tokens_for_logits = current_tokens[:, -1:]

            # Get logits and cross-attention weights from decoder
            result = self.logits(tokens_for_logits, encoder_feature, return_cross_attn=True)
            logits, cross_attns = result
            
            # Alleen de uitlijnkoppen bewaren, niet alle lagen en koppen (VRAM)
            accumulated_cross_attns.append(self._alignment_attention(cross_attns))

            if new_segment and self.tokenizer.no_speech is not None:
                probs_at_sot = logits[:, self.state.prompt_sot_index, :].float().softmax(dim=-1)
                no_speech_probs = probs_at_sot[:, self.tokenizer.no_speech].tolist()
                if no_speech_probs[0] > (LIVE_NONSPEECH_PROB if LIVE_NONSPEECH_PROB is not None else self.cfg.nonspeech_prob):
                    # [DIAG][LIVE_NOSPEECH] (2026-11-15, live-stilstand bij muziek): puur
                    # observerend -- welke kans, over hoeveel buffer-audio, met welke drempel.
                    logger.info(
                        f"no speech, stop [DIAG][LIVE_NOSPEECH] p={no_speech_probs[0]:.3f} "
                        f"drempel={self.cfg.nonspeech_prob} buffer={self.segments_len():.1f}s "
                        f"offset={self.state.cumulative_time_offset + self.state.global_time_offset:.1f}s"
                    )
                    break

            logits = logits[:, -1, :]  # logits for the last token

            # suppress blank tokens only at the beginning of the segment
            if new_segment:
                logits[:, self.tokenizer.encode(" ") + [self.tokenizer.eot]] = -np.inf
            new_segment = False
            self.state.suppress_tokens_fn(logits)

            # Anti-herhaling: een patroon van 1, 2 of 3 tokens mag hoogstens 2x
            # achter elkaar voorkomen (bv. "nee nee" is legitieme spraak); bij een
            # 3e herhaling op rij wordt het token dat 'm zou starten onderdrukt.
            # Periode 2/3 vangt ook afwisselende patronen zoals " Ja" + "." die
            # als aparte tokens blijven herhalen ("Ja. Ja. Ja. Ja...") -- een
            # letterlijk-hetzelfde-token-check (periode 1 alleen) mist dit soort
            # cycli. Voorkomt runaway-herhaal-lussen die de live-decoder kan
            # produceren op ambigue/muzikale audio, én voorkomt onderweg dat een
            # decodeerstap zo lang blijft duren dat de 15s process_iter-timeout
            # afgaat (die zelf een race-condition-crash kan veroorzaken omdat de
            # afgebroken thread op de achtergrond blijft doorrekenen tegen
            # inmiddels gereset state). Raakt alleen de live-pass -- batch heeft
            # al een eigen compression-ratio-check en blijft ongewijzigd.
            for period in (1, 2, 3):
                needed = period * 2
                if current_tokens.shape[1] < needed:
                    continue
                prev_block = current_tokens[:, -needed:-period]
                last_block = current_tokens[:, -period:]
                cycle_repeats = (prev_block == last_block).all(dim=1)
                if cycle_repeats.any():
                    next_in_cycle = last_block[:, 0]
                    logits[cycle_repeats, next_in_cycle[cycle_repeats]] = -np.inf

            current_tokens, completed = self.state.token_decoder.update(current_tokens, logits, sum_logprobs)

            if (tokens_produced_this_chunk == 1 and segment_empty and not is_last
                    and LIVE_FIRST_TOKEN_MIN_LOGPROB is not None
                    and (LIVE_FIRST_TOKEN_MAX_BUFFER_S is None
                         or self.segments_len() < LIVE_FIRST_TOKEN_MAX_BUFFER_S)):
                first_lp = float(sum_logprobs[0].item())
                if first_lp < LIVE_FIRST_TOKEN_MIN_LOGPROB:
                    logger.info(
                        f"[LIVE][FIRST_TOKEN] onzeker begin van segment, wacht op meer audio: "
                        f"token={spoken(self.tokenizer.decode([current_tokens[0, -1].item()]))} "
                        f"logprob={first_lp:.2f} drempel={LIVE_FIRST_TOKEN_MIN_LOGPROB} "
                        f"buffer={self.segments_len():.2f}s"
                    )
                    current_tokens = current_tokens[:, :token_len_before_decoding]
                    break

            logger.debug(f"Decoding completed: {completed}, sum_logprobs: {sum_logprobs.tolist()}, tokens: ")
            self.debug_print_tokens(current_tokens)

            # Process accumulated cross-attention weights for alignment
            attn_of_alignment_heads = self._process_cross_attention(accumulated_cross_attns, content_mel_len)

            # for each beam, the most attended frame is:
            most_attended_frames = torch.argmax(attn_of_alignment_heads[:, -1, :], dim=-1)
            
            # Calculate absolute timestamps accounting for cumulative offset
            absolute_timestamps = [
                (frame * 0.02 + self.state.cumulative_time_offset) 
                for frame in most_attended_frames.tolist()
            ]
            
            logger.debug(str(most_attended_frames.tolist()) + " most att frames")
            logger.debug(f"Absolute timestamps: {absolute_timestamps} (offset: {self.state.cumulative_time_offset:.2f}s)")

            # [DIAG] end_buffer-drift onderzoek (2026-07-19): een absolute tokentijdstempel
            # kan nooit legitiem verder reiken dan cumulative_time_offset + de audio die
            # daadwerkelijk in de sliding-window buffer zit (segments_len()). Als dat toch
            # gebeurt, wijst een token op audio die niet bestaat -- de vermoedelijke bron van
            # de state.end_buffer-drift na pauzes (zie audio_processor.py _hard_reset_live_decoder
            # en _read_wav_slice_float32 voor de andere twee meetpunten in deze keten).
            _diag_max_plausible_ts = self.state.cumulative_time_offset + self.segments_len() + 2.0
            for _diag_ts in absolute_timestamps:
                if _diag_ts > _diag_max_plausible_ts:
                    logger.warning(
                        f"[DIAG][TOKEN_TS_OVERSHOOT] absolute timestamp {_diag_ts:.2f}s "
                        f"overschrijdt plausibel maximum {_diag_max_plausible_ts:.2f}s "
                        f"(cumulative_time_offset={self.state.cumulative_time_offset:.2f}s + "
                        f"segments_len={self.segments_len():.2f}s + marge) -- "
                        f"content_mel_len={content_mel_len}, most_attended_frames={most_attended_frames.tolist()}"
                    )
                    break

            most_attended_frame = most_attended_frames[0].item()
            l_absolute_timestamps.append(absolute_timestamps[0])

            logger.debug("current tokens" + str(current_tokens.shape))
            if completed:
                # stripping the last token, the eot
                current_tokens = current_tokens[:, :-1]
                break
            
            # for some rare cases where the attention fails
            if not is_last and self.state.last_attend_frame - most_attended_frame > (LIVE_REWIND_FRAMES or self.cfg.rewind_threshold):
                if current_tokens.shape[1] > 1 and current_tokens[0, -2] >= DEC_PAD:
                    logger.debug("omit rewinding from special tokens")
                    self.state.last_attend_frame = most_attended_frame
                elif LIVE_REWIND_MODE == "omit":
                    # Oorspronkelijke SimulStreaming-afhandeling (vóór 7095524): alleen de
                    # tokens van DEZE stap weggooien; audiobuffer en context blijven staan.
                    logger.warning(
                        f"[rewind detected] current attention pos: {most_attended_frame}, "
                        f"last attention pos: {self.state.last_attend_frame}; omit this step (mode=omit)"
                    )
                    self.state.last_attend_frame = -self.cfg.rewind_threshold
                    current_tokens = current_tokens[:, :token_len_before_decoding]
                    break
                else:
                    logger.warning(
                        f"[rewind detected] current attention pos: {most_attended_frame}, "
                        f"last attention pos: {self.state.last_attend_frame}; HARD RESET LIVE SEGMENT"
                    )

                    # Zet attend-state terug
                    self.state.last_attend_frame = -self.cfg.rewind_threshold

                    # Wis incomplete/partial state zodat we niet opnieuw dezelfde rommel hergebruiken
                    self.state.pending_incomplete_tokens = []

                    # Volledige segment-reset
                    self.refresh_segment(complete=True)

                    # Geen hypothese uit deze infer-step teruggeven
                    return []
            else:
                self.state.last_attend_frame = most_attended_frame

            if content_mel_len - most_attended_frame <= (4 if is_last else self.cfg.frame_threshold):
                logger.debug(f"attention reaches the end: {most_attended_frame}/{content_mel_len}")
                # stripping the last token, the one that is attended too close to the end
                current_tokens = current_tokens[:, :-1]
                break
        
            # debug print
            for i in range(self.cfg.beam_size):
                logger.debug("attn: {}, current pos: {}, current token: {}({})".format(
                    attn_of_alignment_heads.shape if attn_of_alignment_heads is not None else None,
                    most_attended_frames[i], 
                    current_tokens[i, -1].item(),
                    self.tokenizer.decode([current_tokens[i, -1].item()])
                ))

        # [DIAG][LIVE_PERF] (2026-08-23) zie de encoder-logregel hierboven -- dit is
        # de tegenhanger voor het token-decode-gedeelte, apart gemeten zodat een
        # groeiende looptijd hier (i.t.t. de encoder-duur) op een groeiende
        # decoder-context (state.tokens) i.p.v. een groeiende audiobuffer wijst.
        logger.debug(
            f"[DIAG][LIVE_PERF] decode_loop_duration={time() - _diag_decode_loop_start:.3f}s "
            f"tokens_produced_this_chunk={tokens_produced_this_chunk} "
            f"current_tokens_len={current_tokens.shape[1]}"
        )

        tokens_to_split = current_tokens[0, token_len_before_decoding:]

        # Prepend pending tokens from previous chunk if any
        if self.state.pending_incomplete_tokens:
            logger.debug(f"[UTF-8 Fix] Prepending {len(self.state.pending_incomplete_tokens)} pending tokens: {self.state.pending_incomplete_tokens}")
            pending_tensor = torch.tensor(self.state.pending_incomplete_tokens, dtype=torch.long, device=self.device)
            tokens_to_split = torch.cat([pending_tensor, tokens_to_split])

        if fire_detected or is_last:
            new_hypothesis = tokens_to_split.flatten().tolist()
            split_words, split_tokens = self.tokenizer.split_to_word_tokens(new_hypothesis)
        else:
            # going to truncate the tokens after the last space
            full_split_words, full_split_tokens = self.tokenizer.split_to_word_tokens(tokens_to_split.tolist())
            if len(full_split_words) > 1:
                # Let op: split_words/split_tokens moeten dezelfde afgekapte subset zijn als
                # new_hypothesis. Eerder werden hier de VOLLEDIGE (niet-afgekapte) lijsten
                # gebruikt om timestamped_words op te bouwen, terwijl new_hypothesis het
                # laatste woord al weghield -- het vastgehouden woord werd zo elke cyclus
                # opnieuw als "nieuw" naar de UI gestuurd, wat tot structurele woordherhaling
                # leidde (bv. "okuyorum okuyorum okuyorum ..."). Nu blijven weergave en
                # gecommitte modelcontext exact gelijk.
                split_words, split_tokens = full_split_words[:-1], full_split_tokens[:-1]
                new_hypothesis = [i for sublist in split_tokens for i in sublist]
            else:
                split_words, split_tokens = [], []
                new_hypothesis = []

        logger.debug(f"new_hypothesis: {new_hypothesis}")
        new_tokens = torch.tensor([new_hypothesis], dtype=torch.long).repeat_interleave(self.cfg.beam_size, dim=0).to(
            device=self.device,
        )
        self.state.tokens.append(new_tokens)

        logger.debug(f"Output: {self.tokenizer.decode(new_hypothesis)}")
        
        self._clean_cache()

        if len(l_absolute_timestamps) >= 2 and self.state.first_timestamp is None:
            self.state.first_timestamp = l_absolute_timestamps[0]

        timestamped_words = []
        timestamp_idx = 0
        replacement_char = "\ufffd"
        for word, word_tokens in zip(split_words, split_tokens):
            # Skip words containing incomplete UTF-8 from client output
            if replacement_char in word:
                logger.warning(f"[UTF-8 Filter] Skipping incomplete word from client output: {spoken(word)}")
                timestamp_idx += len(word_tokens)
                continue

            try:
                current_timestamp = l_absolute_timestamps[timestamp_idx]
            except:
                pass
            timestamp_idx += len(word_tokens)

            timestamp_entry = ASRToken(
                start=round(current_timestamp, 2),
                end=round(current_timestamp + 0.1, 2),
                text=word,
                speaker=self.state.speaker,
                detected_language=self.state.detected_language
            ).with_offset(
                self.state.global_time_offset
            )
            timestamped_words.append(timestamp_entry)

        # Hold incomplete tokens for next chunk (with limit to prevent hallucination accumulation)
        self.state.pending_incomplete_tokens = []
        MAX_PENDING_TOKENS = 10  # Real incomplete UTF-8 chars are at most a few tokens
        if split_words and replacement_char in split_words[-1]:
            if len(split_tokens[-1]) <= MAX_PENDING_TOKENS:
                self.state.pending_incomplete_tokens = split_tokens[-1]
                logger.debug(f"[UTF-8 Fix] Holding {len(self.state.pending_incomplete_tokens)} incomplete tokens for next chunk")
            else:
                logger.warning(f"[UTF-8 Fix] Skipping {len(split_tokens[-1])} tokens (exceeds limit of {MAX_PENDING_TOKENS}, likely hallucination)")

        return timestamped_words

    def _alignment_attention(self, cross_attns: List[torch.Tensor]) -> Optional[torch.Tensor]:
        """Aandacht van de uitlijnkoppen uit een decoderstap: (batch, koppen, tokens, audio).
        cross_attns: per laag (batch, koppen, tokens, audio), of zonder batch."""
        heads = {}
        for layer, attn_mat in enumerate(cross_attns):
            for rank, head_id in self.state.align_source.get(layer, []):
                a = attn_mat if attn_mat.dim() == 4 else attn_mat.unsqueeze(0)
                if self.cfg.beam_size == 1:
                    a = a[:1]
                heads[rank] = F.softmax(a[:, head_id], dim=-1)
        return torch.stack([heads[r] for r in sorted(heads)], dim=1) if heads else None

    def _process_cross_attention(
        self,
        alignment_attns: List[Optional[torch.Tensor]],
        content_mel_len: int
    ) -> torch.Tensor:
        """Uitlijning van het LAATSTE token, shape (batch, 1, content_mel_len).

        Genormaliseerd over alle tokens van deze infer-aanroep. Het mediaanfilter werkt per
        token; voorheen werd het bij elk nieuw token voor alle tokens opnieuw berekend,
        terwijl alleen de laatste rij gebruikt wordt."""
        mats = [a for a in alignment_attns if a is not None]
        if not mats:
            return torch.zeros(self.cfg.beam_size, 1, content_mel_len, device=self.device)
        attn = torch.cat(mats, dim=2)
        std, mean = torch.std_mean(attn, dim=-2, keepdim=True, unbiased=False)
        last = median_filter((attn[:, :, -1:] - mean) / (std + 1e-8), 7)
        return last.mean(dim=1)[:, :, :content_mel_len]
