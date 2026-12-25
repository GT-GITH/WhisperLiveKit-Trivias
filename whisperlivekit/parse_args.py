
from argparse import ArgumentParser


def parse_args():
    parser = ArgumentParser(description="Whisper FastAPI Online Server")
    parser.add_argument(
        "--host",
        type=str,
        default="localhost",
        help="The host address to bind the server to.",
    )
    parser.add_argument(
        "--port", type=int, default=8000, help="The port number to bind the server to."
    )
    parser.add_argument(
        "--warmup-file",
        type=str,
        default=None,
        dest="warmup_file",
        help="""
        The path to a speech audio wav file to warm up Whisper so that the very first chunk processing is fast.
        If not set, uses https://github.com/ggerganov/whisper.cpp/raw/master/samples/jfk.wav.
        If empty, no warmup is performed.
        """,
    )

    parser.add_argument(
        "--confidence-validation",
        action="store_true",
        help="Accelerates validation of tokens using confidence scores. Transcription will be faster but punctuation might be less accurate.",
    )

    parser.add_argument(
        "--diarization",
        action="store_true",
        default=False,
        help="Enable speaker diarization.",
    )

    parser.add_argument(
        "--punctuation-split",
        action="store_true",
        default=False,
        help="Use punctuation marks from transcription to improve speaker boundary detection. Requires both transcription and diarization to be enabled.",
    )

    parser.add_argument(
        "--segmentation-model",
        type=str,
        default="pyannote/segmentation-3.0",
        help="Hugging Face model ID for pyannote.audio segmentation model.",
    )

    parser.add_argument(
        "--embedding-model",
        type=str,
        default="pyannote/embedding",
        help="Hugging Face model ID for pyannote.audio embedding model.",
    )

    parser.add_argument(
        "--diarization-backend",
        type=str,
        default="sortformer",
        choices=["sortformer", "diart"],
        help="The diarization backend to use.",
    )

    parser.add_argument(
        "--no-transcription",
        action="store_true",
        help="Disable transcription to only see live diarization results.",
    )
    
    parser.add_argument(
        "--disable-punctuation-split",
        action="store_true",
        help="Disable the split parameter.",
    )
    
    parser.add_argument(
        "--min-chunk-size",
        type=float,
        default=0.1,
        help="Minimum audio chunk size in seconds. It waits up to this time to do processing. If the processing takes shorter time, it waits, otherwise it processes the whole segment that was received by this time.",
    )
    
    parser.add_argument(
        "--model",
        type=str,
        default="base",
        dest='model_size',
        help="Name size of the Whisper model to use (default: tiny). Suggested values: tiny.en,tiny,base.en,base,small.en,small,medium.en,medium,large-v1,large-v2,large-v3,large,large-v3-turbo. The model is automatically downloaded from the model hub if not present in model cache dir.",
    )
    
    parser.add_argument(
        "--model_cache_dir",
        type=str,
        default=None,
        help="Overriding the default model cache dir where models downloaded from the hub are saved",
    )
    parser.add_argument(
        "--model_dir",
        type=str,
        default=None,
        help="Dir where Whisper model.bin and other files are saved. This option overrides --model and --model_cache_dir parameter.",
    )
    parser.add_argument(
        "--lora-path",
        type=str,
        default=None,
        dest="lora_path",
        help="Path or Hugging Face repo ID for LoRA adapter weights (e.g., QuentinFuxa/whisper-base-french-lora). Only works with native Whisper backend.",
    )
    parser.add_argument(
        "--lan",
        "--language",
        type=str,
        default="auto",
        dest='lan',
        help="Source language code, e.g. en,de,cs, or 'auto' for language detection.",
    )
    parser.add_argument(
        "--direct-english-translation",
        action="store_true",
        default=False,
        help="Use Whisper to directly translate to english.",
    )
    
    parser.add_argument(
        "--target-language",
        type=str,
        default="",
        dest="target_language",
        help="Target language for translation. Not functional yet.",
    )    

    parser.add_argument(
        "--backend-policy",
        type=str,
        default="simulstreaming",
        choices=["1", "2", "simulstreaming", "localagreement"],
        help="Select the streaming policy: 1 or 'simulstreaming' for AlignAtt, 2 or 'localagreement' for LocalAgreement.",
    )
    parser.add_argument(
        "--backend",
        type=str,
        default="auto",
        choices=["auto", "mlx-whisper", "faster-whisper", "whisper", "openai-api"],
        help="Select the Whisper backend implementation (auto: prefer MLX on macOS, otherwise Faster-Whisper, else Whisper). Use 'openai-api' with --backend-policy localagreement to call OpenAI's API.",
    )
    parser.add_argument(
        "--no-vac",
        action="store_true",
        default=False,
        help="Disable VAC = voice activity controller.",
    )
    parser.add_argument(
        "--vac-chunk-size", type=float, default=0.04, help="VAC sample size in seconds."
    )

    parser.add_argument(
        "--no-vad",
        action="store_true",
        help="Disable VAD (voice activity detection).",
    )
    
    parser.add_argument(
        "--buffer_trimming",
        type=str,
        default="segment",
        choices=["sentence", "segment"],
        help='Buffer trimming strategy -- trim completed sentences marked with punctuation mark and detected by sentence segmenter, or the completed segments returned by Whisper. Sentence segmenter must be installed for "sentence" option.',
    )
    parser.add_argument(
        "--buffer_trimming_sec",
        type=float,
        default=15,
        help="Buffer trimming length threshold in seconds. If buffer length is longer, trimming sentence/segment is triggered.",
    )
    parser.add_argument(
        "-l",
        "--log-level",
        dest="log_level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="Set the log level",
        default="DEBUG",
    )
    parser.add_argument("--ssl-certfile", type=str, help="Path to the SSL certificate file.", default=None)
    parser.add_argument("--ssl-keyfile", type=str, help="Path to the SSL private key file.", default=None)
    parser.add_argument("--forwarded-allow-ips", type=str, help="Allowed ips for reverse proxying.", default=None)
    parser.add_argument(
        "--pcm-input",
        action="store_true",
        default=False,
        help="If set, raw PCM (s16le) data is expected as input and FFmpeg will be bypassed. Frontend will use AudioWorklet instead of MediaRecorder."
    )
    # SimulStreaming-specific arguments
    simulstreaming_group = parser.add_argument_group('SimulStreaming arguments (only used with --backend simulstreaming)')

    simulstreaming_group.add_argument(
        "--disable-fast-encoder",
        action="store_true",
        default=False,
        dest="disable_fast_encoder",
        help="Disable Faster Whisper or MLX Whisper backends for encoding (if installed). Slower but helpful when GPU memory is limited",
    )

    simulstreaming_group.add_argument(
        "--custom-alignment-heads",
        type=str,
        default=None,
        help="Use your own alignment heads, useful when `--model-dir` is used",
    )
    
    simulstreaming_group.add_argument(
        "--frame-threshold",
        type=int,
        default=25,
        dest="frame_threshold",
        help="Threshold for the attention-guided decoding. The AlignAtt policy will decode only until this number of frames from the end of audio. In frames: one frame is 0.02 seconds for large-v3 model.",
    )
    
    simulstreaming_group.add_argument(
        "--beams",
        "-b",
        type=int,
        default=1,
        help="Number of beams for beam search decoding. If 1, GreedyDecoder is used.",
    )
    
    simulstreaming_group.add_argument(
        "--decoder",
        type=str,
        default=None,
        dest="decoder_type",
        choices=["beam", "greedy"],
        help="Override automatic selection of beam or greedy decoder. If beams > 1 and greedy: invalid.",
    )
    
    simulstreaming_group.add_argument(
        "--audio-max-len",
        type=float,
        default=30.0,
        dest="audio_max_len",
        help="Max length of the audio buffer, in seconds.",
    )
    
    simulstreaming_group.add_argument(
        "--audio-min-len",
        type=float,
        default=0.0,
        dest="audio_min_len",
        help="Skip processing if the audio buffer is shorter than this length, in seconds. Useful when the --min-chunk-size is small.",
    )
    
    simulstreaming_group.add_argument(
        "--cif-ckpt-path",
        type=str,
        default=None,
        dest="cif_ckpt_path",
        help="The file path to the Simul-Whisper's CIF model checkpoint that detects whether there is end of word at the end of the chunk. If not, the last decoded space-separated word is truncated because it is often wrong -- transcribing a word in the middle. The CIF model adapted for the Whisper model version should be used. Find the models in https://github.com/backspacetg/simul_whisper/tree/main/cif_models . Note that there is no model for large-v3.",
    )
    
    simulstreaming_group.add_argument(
        "--never-fire",
        action="store_true",
        default=False,
        dest="never_fire",
        help="Override the CIF model. If True, the last word is NEVER truncated, no matter what the CIF model detects. If False: if CIF model path is set, the last word is SOMETIMES truncated, depending on the CIF detection. Otherwise, if the CIF model path is not set, the last word is ALWAYS trimmed.",
    )
    
    simulstreaming_group.add_argument(
        "--init-prompt",
        type=str,
        default=None,
        dest="init_prompt",
        help="Init prompt for the model. It should be in the target language.",
    )
    
    simulstreaming_group.add_argument(
        "--static-init-prompt",
        type=str,
        default=None,
        dest="static_init_prompt",
        help="Do not scroll over this text. It can contain terminology that should be relevant over all document.",
    )
    
    simulstreaming_group.add_argument(
        "--max-context-tokens",
        type=int,
        default=None,
        dest="max_context_tokens",
        help="Max context tokens for the model. Default is 0.",
    )
    
    simulstreaming_group.add_argument(
        "--model-path",
        type=str,
        default=None,
        dest="model_path",
        help="Direct path to the SimulStreaming Whisper .pt model file. Overrides --model for SimulStreaming backend.",
    )
    
    simulstreaming_group.add_argument(
        "--nllb-backend",
        type=str,
        default="transformers",
        help="transformers or ctranslate2",
    )
    
    simulstreaming_group.add_argument(
        "--nllb-size",
        type=str,
        default="600M",
        help="600M or 1.3B",
    )

    # Gebruikt door de tolkcontrole (whisperlivekit/tolkcontrole.py). Standaard on-prem;
    # een extern (cloud)model alleen met --llm-extern, voor de demo met testgegevens.
    llm_group = parser.add_argument_group("LLM (tolkcontrole; standaard on-prem)")
    llm_group.add_argument(
        "--llm-backend-url",
        type=str,
        default=None,
        dest="llm_backend_url",
        help="Base-URL van een OpenAI-compatibel LLM-endpoint: on-prem (vLLM/Ollama, bv. "
             "http://localhost:8001/v1) of het eigen model van de klant. Een cloud-endpoint "
             "alleen samen met --llm-extern.",
    )
    llm_group.add_argument(
        "--llm-model",
        type=str,
        default=None,
        dest="llm_model",
        help="Modelnaam zoals bekend bij het LLM-endpoint (bv. 'llama3.1:8b').",
    )
    llm_group.add_argument(
        "--llm-api-key",
        type=str,
        default=None,
        dest="llm_api_key",
        help="API-key voor het LLM-endpoint indien vereist (lokale runtimes zoals "
             "Ollama hebben er meestal geen nodig).",
    )
    llm_group.add_argument(
        "--llm-provider",
        choices=["openai", "anthropic"],
        default="openai",
        dest="llm_provider",
        help="Aansluiting: 'openai' = elk OpenAI-compatibel endpoint (standaard, on-prem); "
             "'anthropic' = Claude via de Anthropic-API (cloud, vereist --llm-extern; model "
             "standaard claude-opus-5-5, sleutel via --llm-api-key of ANTHROPIC_API_KEY).",
    )
    llm_group.add_argument(
        "--llm-extern",
        action="store_true",
        default=False,
        dest="llm_extern",
        help="Bewuste opt-in: het taalmodel draait buiten deze machine. Alleen voor de demo "
             "met testgegevens.",
    )
    llm_group.add_argument(
        "--llm-effort",
        choices=["low", "medium", "high", "xhigh", "max"],
        default="medium",
        dest="llm_effort",
        help="Alleen bij --llm-provider anthropic: hoe grondig het model nadenkt (standaard medium).",
    )

    # Contextcontrole (whisperlivekit/contextcontrole.py): los van --llm-* (kan een ander model zijn).
    # Uit zolang er geen taalmodel is ingesteld; dan gedraagt de applicatie zich precies als zonder module.
    ctx_group = parser.add_argument_group("Contextcontrole (optioneel; standaard uit, alleen lokaal)")
    ctx_group.add_argument("--context-config", type=str, default=None, dest="context_config",
                           help="JSON-bestand met de instellingen van deze klantomgeving: provider, endpoint, "
                                "model, profiel, sleutel_env, intern_netwerk, extern_toegestaan, max_parallel. "
                                "Losse opties hieronder gaan voor.")
    ctx_group.add_argument("--context-llm-url", type=str, default=None, dest="context_llm_url",
                           help="OpenAI-compatibel endpoint (lokaal vLLM/Ollama of intern klantplatform), "
                                "bv. http://127.0.0.1:8001/v1.")
    ctx_group.add_argument("--context-llm-model", type=str, default=None, dest="context_llm_model",
                           help="Modelnaam bij het endpoint (standaard uit het profiel).")
    ctx_group.add_argument("--context-llm-profiel", type=str, default=None, dest="context_llm_profiel",
                           help="Modelprofiel uit whisperlivekit/taalmodel/profielen.json "
                                "(bv. gemma-4-31b-nadenken).")
    ctx_group.add_argument("--context-llm-sleutel-env", type=str, default=None, dest="context_llm_sleutel_env",
                           help="NAAM van de omgevingsvariabele met de API-sleutel (de sleutel zelf nooit op de "
                                "opdrachtregel).")
    ctx_group.add_argument("--context-intern-netwerk", type=str, default=None, dest="context_intern_netwerk",
                           help="Komma-gescheiden interne netwerken/hostnamen die niet als extern gelden "
                                "(bv. 10.0.0.0/8,llm.intern).")
    ctx_group.add_argument("--context-extern-toegestaan", action="store_true", default=False,
                           dest="context_extern_toegestaan",
                           help="Bewuste keuze van de beheerder: verwerking buiten deze omgeving is hier "
                                "toegestaan. Standaard uit; zonder deze keuze weigert een extern endpoint.")
    ctx_group.add_argument("--context-max-parallel", type=int, default=None, dest="context_max_parallel",
                           help="Maximaal aantal gelijktijdige vragen (standaard uit het profiel, anders 4). "
                                "Hangt van de videokaart af: per omgeving meten.")
    ctx_group.add_argument("--context-modus", type=str, default=None, dest="context_modus",
                           choices=["uit", "advies", "automatisch"],
                           help="Contextcontrole per omgeving: uit, advies (standaard: alleen voorstellen) of automatisch "
                                "(voorstellen worden toegepast; alleen voor beoordeling in een testomgeving, tot validatie "
                                "volgens ADR-003). Ook als 'modus' in --context-config.")
    ctx_group.add_argument("--context-niet-pauzeren", action="store_true", default=False,
                           dest="context_niet_pauzeren",
                           help="Ook vragen stellen tijdens een opname of Ververs (standaard: pauzeren, zodat "
                                "opname en spraakherkenning voorgaan).")

    # Gebruikt door het /translate-endpoint (zie whisperlivekit/nllb_backend.py) --
    # NIET dezelfde route als --nllb-backend/--nllb-size hierboven (die horen bij
    # het losstaande, nog ongebruikte `nllw`-streamingpakket/--target-language).
    # Los van het LLM-endpoint hierboven: een chatmodel bleek onbetrouwbaar voor
    # dit soort vertalingen, NLLB-200 is een specifiek op vertalen getraind model.
    nllb_group = parser.add_argument_group("NLLB-vertaling (on-prem, /translate-endpoint)")
    nllb_group.add_argument(
        "--nllb-model",
        type=str,
        default=None,
        dest="nllb_model",
        help="HuggingFace-repo (bv. entai2965/nllb-200-distilled-600M-ctranslate2) of "
             "lokaal pad naar een ctranslate2-geconverteerd NLLB-200-model. Onbekend/leeg "
             "= /translate draait in fail-safe fallback (503). Vereist de optionele "
             "'transformers'-dependency (pip install whisperlivekit[nllb_translation]).",
    )
    nllb_group.add_argument(
        "--nllb-device",
        type=str,
        default="auto",
        dest="nllb_device",
        help="Device voor het NLLB-model ('auto', 'cuda' of 'cpu'). Default 'auto'.",
    )

    # Modelroutering per kanaal (generiek, per taal -- zie
    # ChannelTranscriptionConfig.batch_model_path / TranscriptionEngine.get_batch_asr_for_channel()).
    routing_group = parser.add_argument_group("Modelroutering per kanaal (generiek, per taal)")
    routing_group.add_argument(
        "--batch-model-registry",
        type=str,
        default="batch_model_registry.json",
        dest="batch_model_registry",
        help="Pad naar een JSON-bestand (default: batch_model_registry.json in de "
             'projectroot, git-getrackt) dat taalcodes koppelt aan een eigen, apart '
             'geconverteerd CTranslate2-batchmodel, bv. {"ar_ma": {"hf_repo": "...", '
             '"ct2_dir": "/workspace/models/ar-ma-batch-ct2"}}. Een taal zonder '
             "vermelding blijft op het server-brede standaardmodel. Ontbrekend/leeg "
             "bestand = geen enkele taal krijgt een specialisatie, ongewijzigd "
             "gedrag. Alleen de batch-pass wordt gerouteerd, de live/AlignAtt-pass "
             "blijft ongemoeid. Zie scripts/prepare_batch_model_registry.py voor het "
             "voorbereiden (conversie) van elke vermelding.",
    )

    args = parser.parse_args()
    
    args.transcription = not args.no_transcription
    args.vad = not args.no_vad    
    delattr(args, 'no_transcription')
    delattr(args, 'no_vad')

    if args.backend_policy == "1":
        args.backend_policy = "simulstreaming"
    elif args.backend_policy == "2":
        args.backend_policy = "localagreement"
    
    return args
