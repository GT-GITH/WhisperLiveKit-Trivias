import copy
import gc
import logging
import os
import platform
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
try:
    import torch
except Exception:
    torch = None

from whisperlivekit.backend_support import (faster_backend_available,
                                            mlx_backend_available)
from whisperlivekit.model_paths import detect_model_format, resolve_model_path
from whisperlivekit.simul_whisper.config import AlignAttConfig
from whisperlivekit.simul_whisper.chunked_vad import (
    COVERAGE_DUP_WINDOW_S, COVERAGE_PLACEHOLDER_GAP_S, COVERAGE_VAD_THRESHOLD, SPEECH_PAD_S, clips_from_speech,
    coverage_clips, frame_probs, intervals_from_probs, merge_intervals, merged_coverage_clips, speech_after,
    speech_band_activity, to_clip_timestamps, unresolved_coverage, uncovered_regions, uncovered_tails)

# Uitschakelaar dekkingscontrole: TRIVIAS_COVERAGE=0 -> exact de werking van vóór
# de dekkingscontrole (alleen de standaard-VAD bepaalt wat Whisper hoort).
COVERAGE_ENABLED = os.environ.get("TRIVIAS_COVERAGE", "1") != "0"

# Max. aantal hervat-rondes per decode (elke ronde dekt alle staarten tegelijk); in de
# praktijk 1-3, de grens voorkomt alleen een eindeloze lus.
MAX_RESUME_ROUNDS = 10
from whisperlivekit.simul_whisper.language_turns import assign_languages, language_zones, split_spans
from whisperlivekit.simul_whisper.segment_split import split_on_word_gaps
from whisperlivekit.simul_whisper.word_times import pauses, refine_segments
from whisperlivekit.simul_whisper.simul_whisper import AlignAtt
from whisperlivekit.timed_objects import ASRToken, ChangeSpeaker, Transcript
from whisperlivekit.warmup import load_file
from whisperlivekit.whisper import load_model, tokenizer
from whisperlivekit.whisper.audio import TOKENS_PER_SECOND

from whisperlivekit.server_logging import spoken
logger = logging.getLogger(__name__)


HAS_MLX_WHISPER = mlx_backend_available(warn_on_missing=True)
if HAS_MLX_WHISPER:
    from .mlx_encoder import load_mlx_encoder, load_mlx_model, mlx_model_mapping
    from .mlx import MLXAlignAtt
else:
    mlx_model_mapping = {}
    MLXAlignAtt = None
HAS_FASTER_WHISPER = faster_backend_available(warn_on_missing=not HAS_MLX_WHISPER)
if HAS_FASTER_WHISPER:
    from faster_whisper import WhisperModel
else:
    WhisperModel = None

MIN_DURATION_REAL_SILENCE = 5
# Kanaal met twee talen (tolk): na zo'n pauze (s) opnieuw de taal bepalen.
LIVE_TURN_SILENCE_S = float(os.environ.get("TRIVIAS_LIVE_TURN_SILENCE_S", "0.7"))


def resolve_batch_precision() -> Tuple[str, str]:
    """Device + compute_type voor het batch-model: ALTIJD volle precisie.

    GPU -> float16, CPU -> float32. Bewust niet instelbaar en nooit "auto":
    met compute_type="auto" koos CTranslate2 op een RTX 4090 stilzwijgend
    int8_float16, en in die modus viel een complete Turkse uiting weg (6/6
    keer; in float16 6/6 keer aanwezig, zelfde audio en instellingen --
    e2e-suite, 2026-11-15). De batch-pass is de juridisch citeerbare bron
    (CLAUDE.md); een kleine VRAM-besparing weegt daar niet tegen op. Op CPU
    is float16 niet efficiënt, dus float32: trager, maar even nauwkeurig --
    batch hoeft niet realtime te zijn.
    """
    try:
        import ctranslate2
        has_cuda = ctranslate2.get_cuda_device_count() > 0
    except Exception:
        has_cuda = False
    return ("cuda", "float16") if has_cuda else ("cpu", "float32")


class BatchFasterWhisperASR:
    """
    Offline/batch ASR op basis van faster-whisper WhisperModel.
    Los van SimulStreaming/AlignAtt, zodat batch andere decode settings kan hebben.
    """
    def __init__(
        self,
        model: str,
        language: str = "nl",
        beam_size: int = 5,
        condition_on_previous_text: bool = False,
        temperature: float = 0.0,
        initial_prompt: str | None = None,
        #best_of=None,   
        #patience=None,
    ):
        if WhisperModel is None:
            raise RuntimeError("faster-whisper is not available (WhisperModel import failed).")
        #self.best_of = best_of
        #self.patience = patience
        self.language = language
        self.beam_size = beam_size
        self.condition_on_previous_text = condition_on_previous_text
        self.temperature = temperature
        self.initial_prompt = initial_prompt
        self.model_name = model  # herkomst: welk model maakte een transcript (ADR-001)
        self.device, self.compute_type = resolve_batch_precision()
        self.model = WhisperModel(
            model,
            device=self.device,
            compute_type=self.compute_type,
        )
        logger.info(
            f"[BATCH][PRECISION] model={model} device={self.device} "
            f"compute_type={self.compute_type} (volle precisie, vast -- zie resolve_batch_precision)"
        )

    def usable_pair(self, pair) -> tuple | None:
        """Taalpaar van een tolkkanaal, of None als het model een van de talen niet kent."""
        if not pair or not all(pair) or pair[0] == pair[1]:
            return None
        if not set(pair) <= set(self.model.supported_languages):
            logger.warning(f"[BATCH][TAAL] taalpaar {pair} niet bruikbaar, terug naar automatische taalkeuze")
            return None
        return tuple(pair)

    def _p_first(self, audio_f32: np.ndarray, span, pair) -> float:
        """Kans op de eerste taal van het paar (alleen die twee tellen)."""
        a, b = max(0, int((span[0] - 0.15) * 16000)), int((span[1] + 0.15) * 16000)
        probs = dict(self.model.detect_language(audio=audio_f32[a:b])[2])
        p1, p2 = probs.get(pair[0], 0.0), probs.get(pair[1], 0.0)
        return p1 / (p1 + p2) if p1 + p2 > 0 else 0.5

    def _decode(self, audio_f32: np.ndarray, lang: str | None, word_timestamps: bool,
                coverage_start_s: float = 0.0, vad_context_f32: np.ndarray | None = None,
                multilingual: bool = False, language_pair: tuple | None = None,
                merge_coverage: bool = False, placeholders: list | None = None,
                coverage_stats: dict | None = None):
        """Decodeer alleen de spraakstukken, bepaald met chunked_vad (frisse VAD-toestand
        per kort stuk) i.p.v. faster-whisper's vad_filter (één VAD-pass met opgebouwde
        toestand die na lange muziek/stilte spraak mist -- zie chunked_vad.py).
        clip_timestamps: faster-whisper decodeert de stukken op hun echte plek, zonder
        ze aan elkaar te plakken. Geen spraak gevonden -> geen segmenten.

        multilingual=True (alleen zonder vaste taal): faster-whisper bepaalt de taal per
        segment i.p.v. één keer voor het hele bestand. Nodig voor een tolkkanaal dat
        twee talen spreekt: met één detectie dwong Whisper de eerste taal op alles af
        en vertaalde de andere taal stilzwijgend (e2e gehoor_tr_dienstweigeraar
        2026-12-06: Turkse tolkzinnen als verzonnen Nederlands in de Ververs).

        language_pair: gaat vóór lang/multilingual. Per spraakstukje de taal bepalen en nooit
        twee talen in één decodeerblok (zie language_turns.py).

        merge_coverage (alleen Ververs, zie chunked_vad.merged_coverage_clips): dekkingsstukken
        verlengd en samengevoegd decoderen, met beveiliging. Een oorspronkelijk dekkingsstuk dat
        daarna nog spraak zonder tekst heeft, wordt apart gedecodeerd zoals zonder samenvoegen;
        levert ook dat niets op, dan komt (start, eind) in `placeholders` (een aandachtspunt
        zonder tekst). coverage_stats: tellers voor de herkomst."""
        probs = frame_probs(audio_f32)
        duration_s = len(audio_f32) / 16000
        speech = intervals_from_probs(probs, duration_s)
        clips = clips_from_speech(speech)
        if not clips:
            logger.info("[BATCH][VAD] geen spraak gevonden in dit fragment (standaarddrempel)")
        else:
            logger.info(
                f"[BATCH][VAD] {len(clips)} spraakstuk(ken), "
                f"{sum(e - s for s, e in clips):.1f}s van {len(audio_f32) / 16000:.1f}s"
            )
        opts = dict(
            language=lang if lang and lang != "auto" else None,
            beam_size=self.beam_size,
            condition_on_previous_text=self.condition_on_previous_text,
            temperature=self.temperature,
            initial_prompt=self.initial_prompt,
            vad_filter=False,
            word_timestamps=word_timestamps,
            no_speech_threshold=0.9,
        )
        if multilingual and opts["language"] is None:
            opts["multilingual"] = True

        pair = self.usable_pair(language_pair)
        units = intervals_from_probs(probs, duration_s, pad_s=0.0) if pair else []
        zones = []
        if units:
            p_first = [self._p_first(audio_f32, u, pair) for u in units]
            turns = assign_languages(units, p_first)
            zones = language_zones(units, turns, duration_s)
            logger.info("[BATCH][TAAL] %s", " ".join(f"{a:.1f}-{b:.1f}:{pair[k]}" for a, b, k in zones))
            logger.debug("[BATCH][TAAL] per stukje: %s", [
                (round(s, 2), round(e, 2), pair[k], round(p, 2)) for (s, e), k, p in zip(units, turns, p_first)])

        def run(spans):
            if not pair:
                segs, _info = self.model.transcribe(audio_f32, clip_timestamps=to_clip_timestamps(spans), **opts)
                return list(segs)
            pieces = []
            for span in spans:
                if speech_after(units, *span) > 0:
                    pieces += split_spans([span], zones)
                else:  # zachte spraak buiten de gewone detectie: eigen taalbepaling
                    pieces.append((*span, 0 if self._p_first(audio_f32, span, pair) >= 0.5 else 1))
            out = []
            for k in (0, 1):
                own = [(s, e) for s, e, kk in pieces if kk == k]
                if own:
                    out += self.model.transcribe(audio_f32, clip_timestamps=to_clip_timestamps(own),
                                                 **{**opts, "language": pair[k], "multilingual": False})[0]
            return sorted(out, key=lambda s: s.start)

        if zones:
            # Ook hervatten (uncovered_tails) per taalstuk bekijken
            clips = [(s, e) for s, e, _ in split_spans(clips, zones)]
        segments = run(clips) if clips else []
        # Hervat waar faster-whisper na een losse eindtijdstempel de rest van een clip
        # oversloeg (zie chunked_vad.uncovered_tails). Stopt zodra alles gedekt is of een
        # staart geen nieuwe tekst meer oplevert.
        done: set = set()
        for _ in range(MAX_RESUME_ROUNDS):
            tails = [t for t in uncovered_tails(clips, [(s.start, s.end) for s in segments], speech)
                     if (round(t[0], 2), round(t[1], 2)) not in done]
            if not tails:
                break
            new = run(tails)
            for t in tails:
                done.add((round(t[0], 2), round(t[1], 2)))
            logger.info(
                "[BATCH][RESUME] onbedekte spraak na losse eindtijdstempel opnieuw gedecodeerd: "
                f"{[(round(a, 2), round(b, 2), f'spraak {speech_after(speech, a, b):.1f}s') for a, b in tails]} "
                f"-> {len(new)} segment(en) "
                f"{[(round(s.start, 2), round(s.end, 2), spoken(s.text[:30])) for s in new]}"
            )
            if not new:
                break
            segments = sorted(segments + new, key=lambda s: s.start)

        # Vóór de dekkingscontrole: die vergelijkt spraak met de teksttijden, en te vroege
        # teksttijden lieten het eind van een al uitgeschreven woord als gemist lijken.
        if word_timestamps:
            refine_segments(segments, pauses(probs, audio_f32), duration_s)

        # Dekkingscontrole (zie chunked_vad.COVERAGE_VAD_THRESHOLD): spraak-aanwijzing
        # zonder tekst apart decoderen. ALLEEN TOEVOEGEN: de segmenten hierboven blijven
        # ongewijzigd, er komt alleen tekst bij waar nu geen tekst staat. Die tekst krijgt
        # nooit automatisch een vinkje (gate_batch_sentence: coverage) -- offline bleken
        # Whispers scores echte korte uitingen niet van hallucinaties boven geroezemoes te
        # scheiden; de mens beslist door te luisteren.
        coverage_ids: set = set()
        if COVERAGE_ENABLED:
            # VAD-context (alleen voor de spraak-aanwijzing, NIET gedecodeerd): Silero
            # begint per stuk zonder toestand en mist zo spraak aan het begin van een
            # kort incrementeel venster. Offline (yt4, 16 vensters naspeeld): met 10 s
            # audio ervoor gevonden -> "İstanbulluyum." (venster van 3 s) en de intro;
            # zonder niet.
            ctx_s = 0.0
            if vad_context_f32 is not None and len(vad_context_f32):
                ctx_s = len(vad_context_f32) / 16000
                probs = frame_probs(np.concatenate([vad_context_f32, audio_f32]))

            def spans_at(pad_s):
                # Audio vóór coverage_start_s (linkermarge van een incrementeel venster) is
                # van het vorige venster en daar al gedekt: niet nog eens decoderen.
                found = intervals_from_probs(probs, ctx_s + duration_s, COVERAGE_VAD_THRESHOLD, pad_s)
                return [(max(a - ctx_s, coverage_start_s), b - ctx_s) for a, b in found
                        if b - ctx_s > coverage_start_s]

            voiced = spans_at(0.0)
            regions = uncovered_regions(spans_at(SPEECH_PAD_S), [(s.start, s.end) for s in segments],
                                        voiced=voiced)
            if regions:
                main_spans = [(s.start, s.end) for s in segments]
                if merge_coverage:
                    clips_c = merged_coverage_clips(regions, main_spans, duration_s, speech_band_activity(audio_f32))
                else:
                    clips_c = coverage_clips(regions, main_spans, duration_s)
                new = run(clips_c)
                if word_timestamps:
                    # Zonder pauzes: juist hier is de spraakdetectie onzeker. "Atatürk!" (yt3)
                    # schoof zo ruim een seconde te ver door.
                    refine_segments(new, [], duration_s)
                if merge_coverage:
                    new = self._guard_merged_coverage(run, segments, new, regions, voiced, duration_s,
                                                      word_timestamps, placeholders, coverage_stats,
                                                      n_clips=len(clips_c))
                coverage_ids = {id(s) for s in new}
                logger.info(
                    f"[BATCH][COVERAGE] {len(regions)} onbedekt(e) stuk(ken) spraak-aanwijzing "
                    f"{[(round(a, 2), round(b, 2)) for a, b in regions]} -> {len(new)} segment(en), "
                    f"onbevestigd: {[(round(s.start, 2), round(s.end, 2), spoken(s.text[:30])) for s in new]}"
                )
                segments = sorted(segments + new, key=lambda s: s.start)
        return segments, coverage_ids, isolated_noise_ids(segments)

    @staticmethod
    def _guard_merged_coverage(run, segments, new, regions, voiced, duration_s, word_timestamps,
                               placeholders, stats, n_clips=0):
        """Beveiliging na samengevoegd decoderen (zie _decode, merge_coverage): niets van wat
        de tweede spraakdetectie vond mag ongemerkt verdwijnen. Geeft de dekkingssegmenten terug;
        aandachtspunten zonder tekst gaan naar `placeholders`."""
        def words(t):
            return re.findall(r"\w+", (t or "").lower())

        st = {"dekkingsstukken": len(regions), "samengevoegde_clips": n_clips, "na_samenvoegen_onbedekt": 0,
              "apart_tekst": 0, "apart_dubbel": 0, "aandachtspunten": 0}
        new = [x for x in new if words(x.text)]
        left = unresolved_coverage(regions, [(x.start, x.end) for x in segments + new], voiced)
        st["na_samenvoegen_onbedekt"] = len(left)
        if left:
            solo = run(coverage_clips(left, [(x.start, x.end) for x in segments + new], duration_s))
            if word_timestamps:
                refine_segments(solo, [], duration_s)
            keep = []
            for x in solo:
                w = words(x.text)
                if not w:
                    continue
                near = {t for y in segments + new
                        if y.end >= x.start - COVERAGE_DUP_WINDOW_S and y.start <= x.end + COVERAGE_DUP_WINDOW_S
                        for t in words(y.text)}
                if all(t in near for t in w):
                    st["apart_dubbel"] += 1
                    continue
                keep.append(x)
            st["apart_tekst"] = len(keep)
            new = sorted(new + keep, key=lambda x: x.start)
            ph = merge_intervals(unresolved_coverage(left, [(x.start, x.end) for x in segments + new], voiced),
                                 max_gap=COVERAGE_PLACEHOLDER_GAP_S)
            st["aandachtspunten"] = len(ph)
            if placeholders is not None:
                placeholders.extend(ph)
        logger.info("[BATCH][COVERAGE][SAMEN] %s", st)
        if stats is not None:
            for k, v in st.items():
                stats[k] = stats.get(k, 0) + v
        return new

    def transcribe(self, audio_f32: np.ndarray, word_timestamps: bool = False, language_override: str | None = None,
                   coverage_start_s: float = 0.0, vad_context_f32: np.ndarray | None = None,
                   language_pair: tuple | None = None) -> dict:
        lang = language_override if language_override is not None else self.language
        segments, coverage_ids, noise_ids = self._decode(audio_f32, lang, word_timestamps, coverage_start_s,
                                              vad_context_f32, language_pair=language_pair)

        texts = []
        avg_logprobs = []
        compression_ratios = []
        no_speech_probs = []
        sentence_segments = []  # lijst van {text, start, end} per faster-whisper segment

        for s in segments:
            if not getattr(s, "text", None):
                continue
            texts.append(s.text.strip())
            if hasattr(s, "avg_logprob"):
                avg_logprobs.append(s.avg_logprob)
            if hasattr(s, "compression_ratio"):
                compression_ratios.append(s.compression_ratio)
            if hasattr(s, "no_speech_prob"):
                no_speech_probs.append(s.no_speech_prob)
            if word_timestamps:
                # Splits op grote woordgaten -- zie segment_split.py (segment over
                # een VAD-stilte heen / één segment voor meerdere uitingen).
                parts = split_on_word_gaps(getattr(s, "words", None)) or [(s.text.strip(), s.start, s.end)]
                for text, start, end in parts:
                    # Vertrouwenswaarden per zin (geërfd van het faster-whisper-
                    # segment), zodat de batch-worker PER ZIN kan keuren i.p.v.
                    # één oordeel over het hele venster -- zie gate_batch_sentence().
                    sentence_segments.append({
                        "text": text, "start": start, "end": end,
                        "avg_logprob": getattr(s, "avg_logprob", None),
                        "compression_ratio": getattr(s, "compression_ratio", None),
                        "no_speech_prob": getattr(s, "no_speech_prob", None),
                        "coverage": id(s) in coverage_ids,
                        "likely_noise": id(s) in noise_ids,
                    })

        full_text = " ".join([t for t in texts if t]).strip()

        return {
            "text": full_text,
            "avg_logprob": float(np.mean(avg_logprobs)) if avg_logprobs else None,
            "compression_ratio": float(np.mean(compression_ratios)) if compression_ratios else None,
            "no_speech_prob": float(np.mean(no_speech_probs)) if no_speech_probs else None,
            "num_segments": len(texts),
            "sentence_segments": sentence_segments,  # alleen gevuld als word_timestamps=True
        }

    def transcribe_full(self, audio_f32: np.ndarray, language_override: str | None = None,
                        multilingual: bool = False, language_pair: tuple | None = None,
                        merge_coverage: bool = False, coverage_stats: dict | None = None) -> list[dict]:
        """Transcribeer een heel bestand in één keer en geef PER SEGMENT het eigen
        vertrouwen terug, i.p.v. het over het hele venster gemiddelde `transcribe()`
        hierboven levert.

        Gebouwd voor "Ververs Transcriptie" (2026-07-19): de incrementele
        pauze/stilte-getriggerde batch-vensters wijzen één vertrouwensoordeel toe aan
        een heel venster (tot 40s) -- één laag-vertrouwen fragment daarin kan zo een
        verder prima venster laten afkeuren (gezien: een 42s-blok volledig onbevestigd
        door één zwak stukje). faster-whisper's eigen VAD hakt een lang bestand al
        intern op in natuurlijke segmenten, elk met een EIGEN avg_logprob/
        compression_ratio/no_speech_prob -- die per-segment waarden hier gewoon
        doorgeven (i.p.v. ze te middelen) maakt een latere gate-beslissing per zin
        mogelijk, preciezer dan de huidige per-venster aanpak."""
        lang = language_override if language_override is not None else self.language
        placeholders: list = []
        segments, coverage_ids, noise_ids = self._decode(audio_f32, lang, word_timestamps=True,
                                              multilingual=multilingual, language_pair=language_pair,
                                              merge_coverage=merge_coverage, placeholders=placeholders,
                                              coverage_stats=coverage_stats)

        result = []
        for s in segments:
            text = (getattr(s, "text", None) or "").strip()
            if not text:
                continue
            # Splits op grote woordgaten (zie segment_split.py). De vertrouwens-
            # waarden zijn per faster-whisper-segment bekend, niet per deel: elk
            # deel erft die van zijn oorspronkelijke segment.
            parts = split_on_word_gaps(getattr(s, "words", None)) or [(text, s.start, s.end)]
            for part_text, start, end in parts:
                result.append({
                    "text": part_text,
                    "start": start,
                    "end": end,
                    "avg_logprob": getattr(s, "avg_logprob", None),
                    "compression_ratio": getattr(s, "compression_ratio", None),
                    "no_speech_prob": getattr(s, "no_speech_prob", None),
                    "coverage": id(s) in coverage_ids,
                    "likely_noise": id(s) in noise_ids,
                })
        # Spraak gevonden, geen bruikbare tekst (beveiliging bij merge_coverage): een
        # aandachtspunt met de bestaande markering, zodat de plek zichtbaar en terug te luisteren is.
        for start, end in placeholders:
            result.append({"text": UNRELIABLE_TEXT_MARKER, "hallucination_text": "", "start": start, "end": end,
                           "avg_logprob": None, "compression_ratio": None, "no_speech_prob": None,
                           "coverage": True, "likely_noise": False, "unreliable": True, "placeholder": True})
        result.sort(key=lambda r: r["start"])
        return result


# Kernlogica van de confidence-gate, gedeeld tussen de incrementele batch-worker
# (audio_processor.py, _batch_worker()) en "Ververs Transcriptie" (TriviasServer.py) --
# zodat de drempelwaarden nooit uiteen kunnen lopen tussen de twee paden.
# De lijst zelf staat in whisperlivekit/hallucination_patterns.py (gedeeld met de
# live-weergave in tokens_alignment); hier doorgegeven onder dezelfde naam.
from whisperlivekit.hallucination_patterns import HALLUCINATION_PATTERNS  # noqa: E402


# Los kort fragment dat Whisper zelf als "geen spraak" inschat: geen vinkje (de tekst blijft
# staan en is terug te luisteren). no_speech_prob geldt per decodeerblok, dus alleen
# bruikbaar als het fragment het ENIGE segment van zijn blok is.
# Grens gemeten met tests/e2e/stress_test.py (2026-12-07): hoesten, deuren, voetstappen e.d.
# kregen 22 verzonnen regels met vinkje, 21 daarvan >= 0.69. Echte losse antwoorden ("Ja.",
# "Nee.", ...; nl/ar/fa, ook zacht, met ruis en ver weg) kwamen tot 0.64.
NOISE_NO_SPEECH = 0.65
NOISE_MAX_WORDS = 4


def isolated_noise_ids(segments) -> set:
    per_block: dict = {}
    for s in segments:
        per_block.setdefault(getattr(s, "seek", None), []).append(s)
    return {
        id(block[0]) for block in per_block.values()
        if len(block) == 1 and block[0].words and len(block[0].words) <= NOISE_MAX_WORDS
        and block[0].no_speech_prob > NOISE_NO_SPEECH
    }


def gate_batch_sentence(seg: dict) -> tuple[bool, str]:
    """De ENIGE keuring per batch-zin, gedeeld door de incrementele batch-worker
    (audio_processor._batch_worker) en "Ververs Transcriptie" (TriviasServer), zodat
    beide paden nooit meer uiteen kunnen lopen.

    Per zin, nooit per venster: in een live-test (2026-11-15) keurde de incrementele
    worker een heel venster van 31 s met 10 prima zinnen af omdat het venster-
    gemiddelde no_speech_prob 0.66 was (> 0.6), opgetrokken door een paar korte,
    onduidelijke fragmenten. Eén zwakke zin mag nooit de rest meeslepen.
    no_speech_threshold=None: faster-whisper berekent no_speech_prob per intern
    ~30s-decodeerblok, niet per zin (zie evaluate_batch_segment) -- dus geen
    zinsniveau-signaal. seg: dict met text/start/end/avg_logprob/compression_ratio/
    no_speech_prob (start/end in seconden).

    coverage=True (tekst uit de dekkingscontrole, zie BatchFasterWhisperASR._decode):
    nooit automatisch bevestigd -- zichtbaar en terugluisterbaar, maar zonder vinkje."""
    if seg.get("placeholder"):
        return False, "speech_without_text (spraak gevonden, geen bruikbare tekst herkend)"
    if seg.get("unreliable"):
        return False, "hallucination_pattern"
    if seg.get("coverage"):
        return False, "coverage_redecode (onbevestigd: alleen door ruimere VAD gevonden)"
    if seg.get("likely_noise"):
        return False, "likely_noise (onbevestigd: los fragment, waarschijnlijk geen spraak)"
    return evaluate_batch_segment(
        seg.get("avg_logprob"), seg.get("compression_ratio"), seg.get("no_speech_prob"),
        seg.get("text") or "",
        no_speech_threshold=None,
        duration_s=(seg["end"] - seg["start"]) if seg.get("end") is not None and seg.get("start") is not None else None,
    )


# Verliesplek V4 (ontwerpplan "geen stille audioverliezen", 2026-11-15): een zin met een
# bekend hallucinatiepatroon werd in beide batch-paden stil verwijderd. Maar Whisper
# hallucineert zo'n patroon ook OVER ECHTE SPRAAK: gezien op yt4 117.1 s, waar
# "Sultanahmet'e götürdüm." (bevestigd gesproken) als "İzlediğiniz için teşekkür ederim."
# uit de decoder kwam en daarna spoorloos verdween. De hallucinatietekst zelf tonen is
# geen optie (onzin), verwijderen maakt het gat onzichtbaar. Daarom: de plek blijft staan
# als onbevestigde regel met deze markering -- met tijdstempel, dus terugluisterbaar.
UNRELIABLE_TEXT_MARKER = "[geen betrouwbare tekst]"


def mark_unreliable(seg: dict) -> dict:
    """Zin met een hallucinatiepatroon -> markering i.p.v. de hallucinatietekst
    (originele tekst bewaard in 'hallucination_text' voor de logs). Gedeeld door de
    incrementele batch-worker en "Ververs Transcriptie"."""
    if any(p in (seg.get("text") or "") for p in HALLUCINATION_PATTERNS):
        return {**seg, "text": UNRELIABLE_TEXT_MARKER, "hallucination_text": seg.get("text"),
                "unreliable": True}
    return seg


def evaluate_batch_segment(
    avg_logprob: float | None,
    compression_ratio: float | None,
    no_speech_prob: float | None,
    text: str,
    no_speech_threshold: float | None = 0.6,
    duration_s: float | None = None,
) -> tuple[bool, str]:
    """Kernbeslissing: is dit batch-resultaat betrouwbaar genoeg om als bevestigd
    (met vinkje) te tonen? Retourneert (geaccepteerd, reden-voor-logging).

    duration_s (optioneel, lengte van het gedecodeerde audiofragment in seconden):
    vangt een ander faalpatroon dan de bestaande checks hierboven. Geconstateerd
    2026-09-18 (foreign_so-modelroutering-PoC): na uitputting van de temperatuur-
    fallback-ladder op repetitie kan faster-whisper voor een venster van 25+
    seconden spraak een tekst van een paar tekens teruggeven (bv. "baki nda") --
    en omdat zo'n triviaal korte tekst per definitie een lage compression_ratio
    heeft, kwam die ondanks de mislukking gewoon door de bestaande checks heen.
    Alleen toegepast vanaf 3s (kortere fragmenten zijn te ruisgevoelig om op
    tekens/seconde te beoordelen) en met een bewust lage vloer (1 teken/seconde
    -- ruim onder normale spreeksnelheid van 10-15 tekens/seconde) zodat dit
    geen echte, beknopte uitspraken afkeurt.

    no_speech_threshold=None schakelt de no_speech_prob-check helemaal uit. Nodig
    voor "Ververs Transcriptie" (2026-07-19): faster-whisper berekent no_speech_prob
    ÉÉN keer per intern decodeer-blok (~30s), niet per zin -- als zo'n blok later in
    meerdere tekstzinnen wordt opgesplitst, erven ze allemaal diezelfde waarde.
    Bevestigd via reproductie: 19 zinnen in twee blokken kregen elk exact dezelfde
    no_speech_prob (0.921875 resp. 0.9306640625) ondanks compleet verschillende,
    prima tekst -- en in alle 19 gevallen was avg_logprob/compression_ratio wél
    goed. De incrementele batch-worker heeft dit lek niet: zijn vensters starten
    altijd op een stilte-grens (daar worden ze juist door getriggerd), dus hun
    no_speech_prob is al van nature representatief. transcribe_full()'s eigen
    interne 30s-hakking is niet stilte-uitgelijnd, dus een blokgrens kan toevallig
    net na een korte pauze vallen en een heel blok vol prima zinnen onterecht
    afkeuren op deze ene metriek."""
    if not text:
        return False, "empty_text"

    ok_logprob = (avg_logprob is None) or (avg_logprob > -1.3)
    ok_compr = (compression_ratio is None) or (compression_ratio < 2.4)
    ok_no_speech = (
        no_speech_threshold is None or
        no_speech_prob is None or
        no_speech_prob < no_speech_threshold or
        # zie _batch_worker(): hoge-kwaliteit audio (bv. Turks materiaal) scoort
        # structureel hoger op no_speech_prob ondanks uitstekende logprob.
        (no_speech_prob < 0.92 and avg_logprob is not None and avg_logprob > -0.3)
    )
    has_hallucination_pattern = any(p in text for p in HALLUCINATION_PATTERNS)
    MIN_CHARS_PER_SECOND = 1.0
    MIN_DURATION_FOR_DENSITY_CHECK_S = 3.0
    ok_density = (
        duration_s is None or
        duration_s < MIN_DURATION_FOR_DENSITY_CHECK_S or
        (len(text) / duration_s) >= MIN_CHARS_PER_SECOND
    )

    if ok_logprob and ok_compr and ok_no_speech and ok_density and not has_hallucination_pattern:
        return True, "accepted"

    reasons = []
    if not ok_logprob:
        reasons.append(f"logprob={avg_logprob}")
    if not ok_compr:
        reasons.append(f"compr={compression_ratio}")
    if not ok_no_speech:
        reasons.append(f"no_speech_prob={no_speech_prob}")
    if not ok_density:
        reasons.append(f"implausibly_short_for_duration=len={len(text)}/{duration_s:.1f}s")
    if has_hallucination_pattern:
        reasons.append("hallucination_pattern")
    return False, ",".join(reasons)


class SimulStreamingOnlineProcessor:
    """Online processor for SimulStreaming ASR."""
    SAMPLING_RATE = 16000

    def __init__(self, asr, logfile=sys.stderr, language: Optional[str] = None, language2: Optional[str] = None):
        self.logger = logging.getLogger("whisperlivekit.backend.SimulStreamingOnlineProcessor")
        self.logger.setLevel(logging.DEBUG)
        self.logger.debug("🔥 SimulStreamingOnlineProcessor logger ACTIVE, DEBUG level 🔥")
        self.asr = asr
        self.logfile = logfile
        self.end = 0.0
        self.buffer = []
        self.committed: List[ASRToken] = []
        self.last_result_tokens: List[ASRToken] = []
        # Per-sessie taaloverride: kopieer cfg zodat de singleton niet wordt gewijzigd
        self._session_cfg = copy.copy(asr.cfg)
        if language and language != self._session_cfg.language:
            self._session_cfg.language = language
        self.model = self._create_alignatt()

        # GT Added for debug
        self.logger.debug("=== INITIALIZING STREAMING DECODER ===")
        self.logger.debug(f"Decoder type: {self._session_cfg.decoder_type}")
        self.logger.debug(f"Beam size: {self._session_cfg.beam_size}")
        self.logger.debug(f"Language: {self._session_cfg.language} (singleton was: {asr.cfg.language})")
        self.logger.debug(f"Task: {self._session_cfg.task}")
        self.logger.debug(f"Tokenizer multilingual: {self._session_cfg.tokenizer_is_multilingual}")
        self.logger.debug(f"Audio min length: {self._session_cfg.audio_min_len}")
        self.logger.debug(f"Audio max length: {self._session_cfg.audio_max_len}")
        self.logger.debug("=== END STREAMING DECODER INIT ===")

        if asr.tokenizer and language is None:
            # Alleen singleton-tokenizer hergebruiken als taal niet is overschreven
            self.model.tokenizer = asr.tokenizer
            self.model.state.tokenizer = asr.tokenizer

        # Tolk: per beurt de taal kiezen uit het paar (niet in de MLX-variant)
        if language and language2 and hasattr(self.model, "set_language_pair"):
            self.model.set_language_pair(language, language2)

    def _create_alignatt(self):
        """Create the AlignAtt decoder instance based on ASR mode."""
        if self.asr.use_full_mlx and HAS_MLX_WHISPER:
            return MLXAlignAtt(cfg=self._session_cfg, mlx_model=self.asr.mlx_model)
        else:
            return AlignAtt(
                cfg=self._session_cfg,
                loaded_model=self.asr.shared_model,
                mlx_encoder=self.asr.mlx_encoder,
                fw_encoder=self.asr.fw_encoder,
            )

    def start_silence(self):
        tokens, processed_upto = self.process_iter(is_last=True)
        return tokens, processed_upto

    def _reanchor_live_clock(self, reason: str) -> None:
        """Koppel de live-klok opnieuw aan de audioklok na een (gedeeltelijke) buffer-reset.

        Invariant: begin van de live-audiobuffer = self.end (stream-tijd tot waar audio
        is aangeleverd, uit het aantal ontvangen samples + stilteduren) - bufferlengte.
        Tokentijd = frame * 0.02 + cumulative_time_offset + global_time_offset, dus na een
        reset: global = self.end - segments_len(), cumulative = 0.

        Vervangt drie losse reconstructies die elk konden afwijken (live-test 2026-11-15,
        50-130 s achterstand): rewind-reset die de weggegooide tijd vergat, lange stilte
        die 'laatste live-woord + stilteduur' nam, en de harde reset die end_buffer in
        cumulative_time_offset zette naast een al gevulde global_time_offset."""
        model = self.model
        buf = model.segments_len() if hasattr(model, "segments_len") else 0.0
        new_global = max(0.0, float(self.end) - float(buf))
        old = float(model.state.global_time_offset) + float(model.state.cumulative_time_offset)
        model.state.global_time_offset = new_global
        model.state.cumulative_time_offset = 0.0
        model.state.needs_reanchor = False
        self.logger.info(
            f"[LIVE][ANCHOR] reason={reason} buffer_start {old:.2f}s -> {new_global:.2f}s "
            f"(audioklok {float(self.end):.2f}s - buffer {buf:.2f}s)"
        )

    def end_silence(self, silence_duration, offset):
        """Handle silence period. `offset` wordt niet meer gebruikt (zie _reanchor_live_clock)."""
        self.end += silence_duration
        long_silence = silence_duration >= MIN_DURATION_REAL_SILENCE
        if getattr(self.model, "language_pair", None) and silence_duration >= LIVE_TURN_SILENCE_S:
            long_silence = True  # nieuwe beurt, mogelijk in de andere taal: schoon beginnen
        if not long_silence:
            gap_len = int(16000 * silence_duration)
            if gap_len > 0:
                if self.asr.use_full_mlx:
                    gap_silence = np.zeros(gap_len, dtype=np.float32)
                else:
                    gap_silence = torch.zeros(gap_len)
                self.model.insert_audio(gap_silence)
        if long_silence:
            self.model.refresh_segment(complete=True)
            self._reanchor_live_clock(f"long_silence {silence_duration:.1f}s")

    def insert_audio_chunk(self, audio: np.ndarray, audio_stream_end_time):
        """Append an audio chunk to be processed by SimulStreaming."""
        self.end = audio_stream_end_time
        if self.asr.use_full_mlx:
            self.model.insert_audio(audio)
        else:
            audio_tensor = torch.from_numpy(audio).float()
            self.model.insert_audio(audio_tensor)

    def new_speaker(self, change_speaker: ChangeSpeaker):
        """Handle speaker change event."""
        self.process_iter(is_last=True)
        self.model.refresh_segment(complete=True)
        self.model.speaker = change_speaker.speaker
        self.model.global_time_offset = change_speaker.start
        # Expliciet gezet (diarization-pad, ongewijzigd gedrag): niet opnieuw ijken.
        self.model.state.needs_reanchor = False
            
    def get_buffer(self):
        concat_buffer = Transcript.from_tokens(tokens= self.buffer, sep='')
        return concat_buffer

    def process_iter(self, is_last=False) -> Tuple[List[ASRToken], float]:
        """
        Process accumulated audio chunks using SimulStreaming.
        
        Returns a tuple: (list of committed ASRToken objects, float representing the audio processed up to time).
        """
        try:
            timestamped_words = self.model.infer(is_last=is_last)
            # Rewind-reset binnen infer() (of OOM-reset hieronder) heeft de buffer
            # weggegooid -> live-klok opnieuw aan de audioklok koppelen.
            if getattr(self.model.state, "needs_reanchor", False):
                self._reanchor_live_clock("refresh_segment in infer (rewind)")

            if not timestamped_words:
                return [], self.end
            
            if self.model.cfg.language == "auto" and timestamped_words[0].detected_language is None:
                self.buffer.extend(timestamped_words)
                return [], self.end
            
            self.committed.extend(timestamped_words)
            self.buffer = []
            return timestamped_words, self.end
        except RuntimeError as e:
            # Handle CUDA OOM gracefully
            msg = str(e).lower()
            if "out of memory" in msg or "cuda failed with error out of memory" in msg:
                logger.error(f"CUDA OOM in process_iter (is_last={is_last}). Resetting decoder and clearing cache.")
                try:
                    if torch is not None and torch.cuda.is_available():
                        torch.cuda.empty_cache()
                except Exception:
                    pass

                # Reset streaming decoder state so we can continue
                try:
                    self.model.refresh_segment(complete=True)
                    self._reanchor_live_clock("cuda_oom")
                except Exception:
                    pass

                # Drop current buffer content (avoid repeating the same huge batch)
                self.buffer = []
                return [], self.end

            # Not an OOM -> rethrow to be handled below/logged
            raise

        except Exception as e:
            logger.exception(f"SimulStreaming processing error: {e}")
            return [], self.end


    def warmup(self, audio, init_prompt=""):
        """Warmup the SimulStreaming model."""
        try:
            if self.asr.use_full_mlx:
                # MLX mode: ensure numpy array
                if hasattr(audio, 'numpy'):
                    audio = audio.numpy()
            self.model.insert_audio(audio)
            self.model.infer(True)
            self.model.refresh_segment(complete=True)
            logger.info("SimulStreaming model warmed up successfully")
        except Exception as e:
            logger.exception(f"SimulStreaming warmup failed: {e}")

    def __del__(self):
        gc.collect()
        if not getattr(self.asr, 'use_full_mlx', True) and torch is not None:
            try:
                torch.cuda.empty_cache()
            except Exception:
                pass


class SimulStreamingASR:
    """SimulStreaming backend with AlignAtt policy."""
    sep = ""

    def __init__(self, logfile=sys.stderr, **kwargs):
        self.logfile = logfile
        self.transcribe_kargs = {}
        
        for key, value in kwargs.items():
            setattr(self, key, value)

        if self.decoder_type is None:
            self.decoder_type = 'greedy' if self.beams == 1 else 'beam'

        self.fast_encoder = False
        self._resolved_model_path = None
        self.encoder_backend = "whisper"
        self.use_full_mlx = getattr(self, "use_full_mlx", False)
        preferred_backend = getattr(self, "backend", "auto")
        compatible_whisper_mlx, compatible_faster_whisper = True, True
        
        if self.model_path:
            resolved_model_path = resolve_model_path(self.model_path)
            self._resolved_model_path = resolved_model_path
            self.model_path = str(resolved_model_path)
            
            model_info = detect_model_format(resolved_model_path)
            compatible_whisper_mlx = model_info.compatible_whisper_mlx
            compatible_faster_whisper = model_info.compatible_faster_whisper
            
            if not self.use_full_mlx and not model_info.has_pytorch:
                raise FileNotFoundError(
                    f"No PyTorch checkpoint (.pt/.bin/.safetensors) found under {self.model_path}"
                )            
            self.model_name = resolved_model_path.name if resolved_model_path.is_dir() else resolved_model_path.stem
        elif self.model_size is not None:
            self.model_name = self.model_size
        else:
            raise ValueError("Either model_size or model_path must be specified for SimulStreaming.")

        is_multilingual = not self.model_name.endswith(".en")

        self.encoder_backend = self._resolve_encoder_backend(
            preferred_backend,
            compatible_whisper_mlx,
            compatible_faster_whisper,
        )
        self.fast_encoder = self.encoder_backend in ("mlx-whisper", "faster-whisper")
        if self.encoder_backend == "whisper":
            self.disable_fast_encoder = True
        
        if self.encoder_backend == "mlx-whisper" and platform.system() == "Darwin":
            if not hasattr(self, '_full_mlx_disabled'):
                self.use_full_mlx = True
                    
        self.cfg = AlignAttConfig(
                tokenizer_is_multilingual= is_multilingual,
                segment_length=self.min_chunk_size,
                frame_threshold=self.frame_threshold,
                language=self.lan,
                audio_max_len=self.audio_max_len,
                audio_min_len=self.audio_min_len,
                cif_ckpt_path=self.cif_ckpt_path,
                decoder_type="beam",
                beam_size=self.beams,
                task=self.task,
                never_fire=self.never_fire,
                init_prompt=self.init_prompt,
                max_context_tokens=self.max_context_tokens,
                static_init_prompt=self.static_init_prompt,
        )  
        
        # Set up tokenizer for translation if needed
        if self.direct_english_translation:
            self.tokenizer = self.set_translate_task()
        else:
            self.tokenizer = None

        self.mlx_encoder, self.fw_encoder, self.mlx_model = None, None, None
        self.shared_model = None
        
        if self.use_full_mlx and HAS_MLX_WHISPER:
            logger.info('MLX Whisper backend used.')
            if self._resolved_model_path is not None:
                mlx_model_path = str(self._resolved_model_path)
            else:
                mlx_model_path = mlx_model_mapping.get(self.model_name)
            if not mlx_model_path:
                raise FileNotFoundError(
                    f"MLX Whisper backend requested but no compatible weights found for model '{self.model_name}'."
                )
            self.mlx_model = load_mlx_model(path_or_hf_repo=mlx_model_path)
            self._warmup_mlx_model()
        elif self.encoder_backend == "mlx-whisper":
            # hybrid mode: mlx encoder + pytorch decoder
            logger.info('SimulStreaming will use MLX Whisper encoder with PyTorch decoder.')
            if self._resolved_model_path is not None:
                mlx_model_path = str(self._resolved_model_path)
            else:
                mlx_model_path = mlx_model_mapping.get(self.model_name)
            if not mlx_model_path:
                raise FileNotFoundError(
                    f"MLX Whisper backend requested but no compatible weights found for model '{self.model_name}'."
                )
            self.mlx_encoder = load_mlx_encoder(path_or_hf_repo=mlx_model_path)
            self.shared_model = self.load_model()
        elif self.encoder_backend == "faster-whisper":
            print('SimulStreaming will use Faster Whisper for the encoder.')
            if self._resolved_model_path is not None:
                fw_model = str(self._resolved_model_path)
            else:
                fw_model = self.model_name
            self.fw_encoder = WhisperModel(
                fw_model,
                device='auto',
                compute_type='auto',
            )
            self.shared_model = self.load_model()
        else:
            self.shared_model = self.load_model()
    
    def _warmup_mlx_model(self):
        """Warmup the full MLX model."""
        warmup_audio = load_file(self.warmup_file)
        if warmup_audio is not None:
            temp_model = MLXAlignAtt(
                cfg=self.cfg,
                mlx_model=self.mlx_model,
            )
            temp_model.warmup(warmup_audio)
            logger.info("Full MLX model warmed up successfully")


    def _resolve_encoder_backend(self, preferred_backend, compatible_whisper_mlx, compatible_faster_whisper):
        choice = preferred_backend or "auto"
        if self.disable_fast_encoder:
            return "whisper"
        if choice == "whisper":
            return "whisper"
        if choice == "mlx-whisper":
            if not self._can_use_mlx(compatible_whisper_mlx):
                raise RuntimeError("mlx-whisper backend requested but MLX Whisper is unavailable or incompatible with the provided model.")
            return "mlx-whisper"
        if choice == "faster-whisper":
            if not self._can_use_faster(compatible_faster_whisper):
                raise RuntimeError("faster-whisper backend requested but Faster-Whisper is unavailable or incompatible with the provided model.")
            return "faster-whisper"
        if choice == "openai-api":
            raise ValueError("openai-api backend is only supported with the LocalAgreement policy.")
        # auto mode
        if platform.system() == "Darwin" and self._can_use_mlx(compatible_whisper_mlx):
            return "mlx-whisper"
        if self._can_use_faster(compatible_faster_whisper):
            return "faster-whisper"
        return "whisper"

    def _has_custom_model_path(self):
        return self._resolved_model_path is not None

    def _can_use_mlx(self, compatible_whisper_mlx):
        if not HAS_MLX_WHISPER:
            return False
        if self._has_custom_model_path():
            return compatible_whisper_mlx
        return self.model_name in mlx_model_mapping

    def _can_use_faster(self, compatible_faster_whisper):
        if not HAS_FASTER_WHISPER:
            return False
        if self._has_custom_model_path():
            return compatible_faster_whisper
        return True

    def load_model(self):
        model_ref = str(self._resolved_model_path) if self._resolved_model_path else self.model_name
        lora_path = getattr(self, 'lora_path', None)
        whisper_model = load_model(
            name=model_ref,
            download_root=None,
            decoder_only=self.fast_encoder,
            custom_alignment_heads=self.custom_alignment_heads,
            lora_path=lora_path,
        )
        warmup_audio = load_file(self.warmup_file)
        if warmup_audio is not None:
            warmup_audio = torch.from_numpy(warmup_audio).float()
            if self.fast_encoder:
                temp_model = AlignAtt(
                    cfg=self.cfg,
                    loaded_model=whisper_model,
                    mlx_encoder=self.mlx_encoder,
                    fw_encoder=self.fw_encoder,
                )
                temp_model.warmup(warmup_audio)
            else:
                whisper_model.transcribe(warmup_audio, language=self.lan if self.lan != 'auto' else None)
        return whisper_model

    def set_translate_task(self):
        """Set up translation task."""
        if self.cfg.language == 'auto':
            raise Exception('Translation cannot be done with language = auto')
        return tokenizer.get_tokenizer(
            multilingual=True,
            language=self.cfg.language,
            num_languages=99,
            task="translate"
        )

    def transcribe(self, audio):
        """
        Warmup is done directly in load_model
        """
        pass
