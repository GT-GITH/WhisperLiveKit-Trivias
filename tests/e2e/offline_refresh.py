"""Decodeer scenario's (en losse WAV's) offline met het Ververs-pad, zonder server.

Voor A/B van de spraakdetectie en voor onderzoek naar de vertrouwensscores. Schrijft per
segment ook no_speech_prob en woordkansen weg.

    .venv/bin/python tests/e2e/offline_refresh.py --out /tmp/nieuw.json
    .venv/bin/python tests/e2e/offline_refresh.py --vad /pad/naar/oude_chunked_vad.py --out /tmp/oud.json
    ... --wav en=/pad/opname.wav      (extra opname zonder referentie, taal=pad)
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent.parent)]

from scoring import score_channel, technisch_geaccepteerd  # noqa: E402
from whisperlivekit.simul_whisper import backend  # noqa: E402


def load(path) -> np.ndarray:
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def decode(asr, path, lang, multilingual, pair=None):
    segs, coverage_ids, noise_ids = asr._decode(load(path), lang, word_timestamps=True, multilingual=multilingual,
                                                language_pair=pair)
    rows = []
    for s in segs:
        if not s.text.strip():
            continue
        parts = backend.split_on_word_gaps(s.words) or [(s.text.strip(), s.start, s.end)]
        for text, start, end in parts:
            seg = backend.mark_unreliable({
                "text": text, "start": start, "end": end, "avg_logprob": s.avg_logprob,
                "compression_ratio": s.compression_ratio, "no_speech_prob": s.no_speech_prob,
                "coverage": id(s) in coverage_ids,
                "likely_noise": id(s) in noise_ids})
            ok, reason = backend.gate_batch_sentence(seg)
            rows.append({
                "start_ms": int(start * 1000), "end_ms": int(end * 1000), "text_final": seg["text"],
                "text_batch": seg.get("hallucination_text") or seg["text"], "state": "FINAL", "reason": reason,
                "kwaliteit": {"oordeel": "geen_bijzonderheden" if ok else "aandacht"},
                "seek": s.seek, "logprob": round(s.avg_logprob, 3), "no_speech": round(s.no_speech_prob, 3),
                "words": [(w.word, round(w.probability, 2)) for w in s.words or []
                          if start - 0.01 <= w.start < end + 0.01]})
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenarios", nargs="*")
    ap.add_argument("--vad", help="andere chunked_vad.py voor de spraakdetectie")
    ap.add_argument("--wav", action="append", default=[], help="taal=pad")
    ap.add_argument("--temperature", default="0.0", help="zoals de server: 0.0")
    ap.add_argument("--auto-lang", action="store_true", help="tolk zoals voor 2026-12-08: taal per blok")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    if args.vad:
        spec = importlib.util.spec_from_file_location("other_vad", args.vad)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for fn in ("frame_probs", "intervals_from_probs", "clips_from_speech"):
            setattr(backend, fn, getattr(mod, fn))

    # Zelfde instellingen als de server (RESOLVED BATCH CONFIG in het serverlog).
    asr = backend.BatchFasterWhisperASR(model="large-v3", language="nl", beam_size=7)
    asr.temperature = [float(t) for t in args.temperature.split(",")]
    asr.condition_on_previous_text, asr.initial_prompt = False, None

    result = {}
    names = args.scenarios or sorted(p.name for p in (HERE / "scenarios").iterdir() if p.is_dir())
    for name in names:
        ref = json.loads((HERE / "scenarios" / name / "reference.json").read_text(encoding="utf-8"))
        for ch, info in ref["channels"].items():
            multi = ch == "interpreter"
            lang = None if multi else ch.split("_")[1] if ch.startswith("foreign_") else "nl"
            rows = decode(asr, HERE / "scenarios" / name / f"{ch}.wav", lang, multi,
                          (info["lang"], info["lang2"]) if info.get("lang2") and not args.auto_lang else None)
            m = score_channel(info["utterances"], rows)
            result[f"{name}/{ch}"] = {"score": m, "segments": rows}
            print(f"{name}/{ch}: WER {m['wer']:.1%} gemist {m['missed']}/{m['n_ref_utterances']} "
                  f"{m.get('missed_utterances', [])} spurious {m['spurious']} "
                  f"segmenten {len(rows)} technisch_aandacht {sum(not technisch_geaccepteerd(r) for r in rows)}", flush=True)
    for item in args.wav:
        lang, path = item.split("=", 1)
        rows = decode(asr, path, lang, False)
        result[path] = {"segments": rows}
        print(f"{Path(path).name}: {len(rows)} segmenten", flush=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print("KLAAR")


if __name__ == "__main__":
    main()
