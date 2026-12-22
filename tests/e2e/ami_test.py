"""Echte vergaderkamer (AMI-corpus, CC BY 4.0): vier sprekers, elk eigen headset of dasspeld.

Meet per filter (oud = cross_channel_gate, nieuw = leak_model) hoeveel eigen woorden gedempt
worden en hoeveel van andermans spraak open blijft. Met --asr ook wat Ververs ervan maakt.

    .venv/bin/python tests/e2e/ami_test.py /workspace/ami [--asr --seconds 600 --only ES2004a/Lapel]

Verwacht <map>/<meeting>.<Headset|Lapel>-<0..3>.wav en <map>/ann/words/*.xml. Engels, vier
vrij door elkaar pratende mensen en één gedeelde opnameklok: zwaarder en anders dan een gehoor.
"""

import argparse
import json
import logging
import re
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent.parent)]
from scoring import technisch_geaccepteerd  # noqa: E402  (automatisch, nooit menselijk)
SR = 16000


def words(root, meeting, agent, end_s):
    x = (root / "ann/words" / f"{meeting}.{agent}.words.xml").read_text(encoding="latin1")
    out = []
    for attrs, text in re.findall(r"<w ([^>]*)>([^<]*)</w>", x):
        a = dict(re.findall(r'(\w+)="([^"]*)"', attrs))
        if "punc" not in a and "starttime" in a and "endtime" in a and float(a["endtime"]) < end_s:
            out.append((float(a["starttime"]), float(a["endtime"]), text.replace("&#39;", "'")))
    return out


def span_mask(ws, n, pad=0.0):
    m = np.zeros(n, bool)
    for a, b, _ in ws:
        m[max(0, int((a - pad) * SR)):int((b + pad) * SR)] = True
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--only")
    ap.add_argument("--seconds", type=int, default=10 ** 6)
    ap.add_argument("--asr", action="store_true")
    ap.add_argument("--variants", default="zonder,oud,nieuw")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    from whisperlivekit.cross_channel_gate import compute_cross_channel_gate_masks
    from whisperlivekit.leak_model import leak_masks
    logging.getLogger("whisperlivekit.leak_model").setLevel(logging.INFO)
    if args.asr:
        from offline_refresh import decode
        from stress_test import write_wav
        from whisperlivekit.simul_whisper import backend
        asr = backend.BatchFasterWhisperASR(model="large-v3", language="en", beam_size=7)
        asr.temperature, asr.condition_on_previous_text, asr.initial_prompt = [0.0], False, None
    result, tmp = {}, Path(tempfile.mkdtemp())
    for name in sorted({f.name.rsplit("-", 1)[0].replace(".", "/") for f in args.root.glob("*.*-0.wav")}):
        if args.only and name not in args.only.split(","):
            continue
        meeting, kind = name.split("/")
        mics = {}
        for i in range(4):
            with wave.open(str(args.root / f"{meeting}.{kind}-{i}.wav")) as w:
                assert w.getframerate() == SR and w.getnchannels() == 1
                pcm = w.readframes(min(w.getnframes(), args.seconds * SR))
            mics["ABCD"[i]] = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
        ws = {c: words(args.root, meeting, c, len(a) / SR) for c, a in mics.items()}
        for variant in args.variants.split(","):
            masks = {"zonder": lambda m, *a, **k: {c: np.ones(len(x), bool) for c, x in m.items()},
                     "oud": compute_cross_channel_gate_masks, "nieuw": leak_masks}[variant](mics, SR, session_id=name)
            for c, mic in mics.items():
                n = len(mic)
                others = np.any([span_mask(ws[d], n) for d in mics if d != c], axis=0)
                lost = [(round(a, 2), t, "door elkaar" if others[int(a * SR):int(b * SR)].mean() > 0.5 else "alleen")
                        for a, b, t in ws[c] if b > a and masks[c][int(a * SR):int(b * SR)].mean() < 0.5]
                leak = others & ~span_mask(ws[c], n, 0.3)
                row = {"woorden": len(ws[c]), "weg": len(lost), "weg_alleen": sum(x[2] == "alleen" for x in lost),
                       "lek_open_%": round(100 * float(masks[c][leak].mean()), 1)}
                segs = []
                if args.asr:
                    write_wav(tmp / "x.wav", np.where(masks[c], mic, 0))
                    segs = decode(asr, tmp / "x.wav", "en", False)
                    for s in segs:  # regels waarin de eigen spreker volgens de uitschrijver niets zei
                        s["eigen"] = any(a < s["end_ms"] / 1000 + 0.3 and b > s["start_ms"] / 1000 - 0.3 for a, b, _ in ws[c])
                    cover = [(s["start_ms"] / 1000 - 0.3, s["end_ms"] / 1000 + 0.3) for s in segs]
                    row |= {"regels": len(segs), "regels_van_ander": sum(not s["eigen"] for s in segs),
                            "idem_geaccepteerd": sum(not s["eigen"] and technisch_geaccepteerd(s) for s in segs),
                            "asr_woorden": sum(len(s["text_final"].split()) for s in segs),
                            "eigen_zonder_regel": sum(not any(x <= (a + b) / 2 <= y for x, y in cover) for a, b, _ in ws[c])}
                print(f"{name}/{variant}/{c}", row, flush=True)
                result[f"{name}/{variant}/{c}"] = {**row, "lost": lost, "segments": segs, "words": ws[c]}
                if args.out:
                    args.out.write_text(json.dumps(result, ensure_ascii=False, default=float), encoding="utf-8")
    print("KLAAR")


if __name__ == "__main__":
    main()
