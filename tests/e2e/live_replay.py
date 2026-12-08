"""Herspeel hele scenario's door de live-decoder, zonder server en zonder toeval.

Voor het vergelijken van live-instellingen. Volgt de volgorde van audio_processor
(_feed_live + transcription_processor), maar met een virtuele klok: er wordt gedecodeerd
zodra er --step seconden nieuwe audio is. Vertraging = moment van verschijnen minus het
einde van het woord, zonder rekentijd.

  python tests/e2e/live_replay.py nl_basis gehoor_tr_3kanaal --variants 0.5/40/0/0 0.5/40/0/0.7

Variant = stap(s) / frame_threshold / wachttijd(s) voordat een stilte de tekst afsluit
/ pauze(s) waarna een tolkkanaal opnieuw de taal kiest (0 = vaste taal).
"""
import argparse
import json
import logging
import sys
import time
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
from scoring import edit_distance, normalize  # noqa: E402

SR = 16000
CHUNK = SR // 10


def replay(engine, audio, lang, lang2, step_s, frame_threshold, hold_s, turn_s):
    from whisperlivekit.silero_vad_iterator import FixedVADIterator, OnnxWrapper, load_jit_vad
    from whisperlivekit.simul_whisper.backend import SimulStreamingOnlineProcessor
    import whisperlivekit.simul_whisper.backend as be
    be.LIVE_TURN_SILENCE_S = turn_s
    proc = SimulStreamingOnlineProcessor(engine.asr, language=lang, language2=lang2 if turn_s else None)
    proc.model.cfg.frame_threshold = frame_threshold
    vad = OnnxWrapper(session=engine.vac_session) if engine.vac_session is not None else load_jit_vad()
    vac = FixedVADIterator(vad, threshold=0.35)
    words, delays, langs = [], [], []
    silence_from, closed = 0, True  # server begint ook in stilte
    pending, clock = [], 0.0

    def emit(tokens, now):
        for t in tokens:
            words.append(t.text)
            if t.text.strip():
                delays.append(now - t.end)
                langs.append((t.start, t.detected_language))

    def flush(now, decode=True):
        nonlocal pending, clock
        if not pending:
            return
        for block in pending:  # los aanleveren, zoals de server
            clock += len(block) / SR
            proc.insert_audio_chunk(block, clock)
        pending = []
        if decode:
            emit(proc.process_iter()[0], now)

    for a in range(0, len(audio), CHUNK):
        x = audio[a:a + CHUNK]
        now = (a + len(x)) / SR
        res = vac(x) or {}
        if "start" in res and silence_from is not None:
            dur = (a - silence_from) / SR
            clock += dur
            proc.end_silence(dur, 0)
            silence_from = None
        if "end" in res and silence_from is None:
            n = min(max(int(res["end"]) - a, 0), len(x))
            if n:
                pending.append(x[:n])
            flush(now, decode=False)  # de stilte zelf decodeert de rest
            silence_from, closed = a + n, False
        if silence_from is not None:
            if not closed and now - silence_from / SR >= hold_s:
                emit(proc.start_silence()[0], now)
                closed = True
            continue
        pending.append(x)
        if sum(map(len, pending)) >= step_s * SR:
            flush(now)
    flush(len(audio) / SR)
    emit(proc.start_silence()[0], len(audio) / SR)
    return "".join(words), delays, langs


def check_languages(utts, langs):
    """(aantal goed, totaal, fouten) voor uitingen met meta.lang: meest gekozen taal per uiting."""
    fouten, n, prev_end = [], 0, 0
    for u in utts:
        want = (u.get("meta") or {}).get("lang")
        if want:
            n += 1
            got = [l for t, l in langs if u["start_ms"] - 200 <= t * 1000 <= u["end_ms"] + 200]
            best = max(set(got), key=got.count) if got else "niets"
            if best != want:
                fouten.append(f"{want}->{best} op {u['start_ms'] / 1000:.0f}s na {(u['start_ms'] - prev_end) / 1000:.1f}s pauze")
        prev_end = u["end_ms"]
    return n - len(fouten), n, fouten


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenarios", nargs="+")
    ap.add_argument("--variants", nargs="+", required=True)
    ap.add_argument("--model", default="large-v3")
    ap.add_argument("--channel", help="alleen dit kanaal")
    ap.add_argument("--texts", action="store_true")
    args = ap.parse_args()
    logging.disable(logging.ERROR)

    import whisperlivekit.core as core
    core.BatchFasterWhisperASR = lambda *a, **k: None  # alleen live nodig
    # zelfde waarden als scripts/init.sh
    engine = core.TranscriptionEngine(model_size=args.model, lan="nl", pcm_input=True,
                                      frame_threshold=25, audio_min_len=0.0, audio_max_len=30.0, beams=1)
    chans = []
    for name in args.scenarios:
        ref = json.loads((HERE / "scenarios" / name / "reference.json").read_text(encoding="utf-8"))
        for ch, c in ref["channels"].items():
            if args.channel and ch != args.channel:
                continue
            with wave.open(str(HERE / "scenarios" / name / f"{ch}.wav"), "rb") as w:
                audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
            utts = sorted(c["utterances"], key=lambda u: u["start_ms"])
            chans.append((f"{name}/{ch}", audio, c["lang"], c.get("lang2"), normalize(" ".join(u["text"] for u in utts)).split(), utts))
    for v in args.variants:
        step, thr, hold, turn = v.split("/")
        t0, errs, total, all_d, parts = time.time(), 0, 0, [], []
        for label, audio, lang, lang2, ref, utts in chans:
            text, d, langs = replay(engine, audio, lang, lang2, float(step), int(thr), float(hold), float(turn))
            e = edit_distance(ref, normalize(text).split())
            errs, total = errs + e, total + len(ref)
            all_d += d
            parts.append(f"{label.split('_', 1)[1]} {e / len(ref):.1%}")
            good, n, wrong = check_languages(utts, langs)
            if lang2 and n:
                print(f"   {label}: taal goed {good}/{n} {wrong}", flush=True)
            if args.texts:
                print(f"   {label}: {text}", flush=True)
        print(f"[{v}] fout {errs / total:.1%} ({errs}/{total}) vertraging mediaan {np.median(all_d):.1f}s "
              f"p90 {np.percentile(all_d, 90):.1f}s rekentijd {time.time() - t0:.0f}s | " + ", ".join(parts), flush=True)


if __name__ == "__main__":
    # In een thread, zoals de server: in de hoofdthread faalde ctranslate2 na torch met
    # 'cudaErrorInvalidDevice'.
    from concurrent.futures import ThreadPoolExecutor
    ThreadPoolExecutor(1).submit(main).result()
