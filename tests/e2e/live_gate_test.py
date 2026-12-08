"""Het live browserfilter (pcm_worklet.js + computeCombinedGate in app.js) nagerekend op de
AMI-vergaderingen: hoeveel eigen woorden gaan dicht, hoeveel van een ander blijft open?

    .venv/bin/python tests/e2e/live_gate_test.py /workspace/ami [--thresholds 0.015,0.005,0] [--gain-db 0]

Alle kanalen lopen hier exact gelijk; in de browser zit er enkele ms tussen.
"""

import argparse
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent.parent)]
from ami_test import SR, span_mask, words  # noqa: E402

N = 43                      # 128 samples bij 48 kHz
HOLD = 113
MARGIN, CLOSE_FRAMES = 0.4, int(0.1 * SR / N)


def live_masks(mics, threshold, cross=True):
    chans = list(mics)
    k = min(len(a) for a in mics.values()) // N
    rms = np.array([np.sqrt(np.mean(mics[c][:k * N].reshape(k, N).astype(np.float64) ** 2, axis=1)) for c in chans])
    gate1 = np.ones_like(rms, bool)
    if threshold > 0:
        for i in range(len(chans)):
            last = np.maximum.accumulate(np.where(rms[i] >= threshold, np.arange(k), -10 ** 9))
            gate1[i] = np.arange(k) - last <= HOLD
    if not cross:
        return {c: np.repeat(gate1[i], N) for i, c in enumerate(chans)}
    out, n = gate1.copy(), len(chans)
    suspect, combined = [None] * n, [True] * n
    for t in range(k):
        r, g = rms[:, t].tolist(), gate1[:, t].tolist()
        for i in range(n):
            if not g[i]:
                continue  # zoals app.js: combinedGateOpen blijft dan staan
            peers = [j for j in range(n) if j != i and g[j]]
            loudest = max((r[j] for j in peers), default=0)
            is_open = True
            if loudest > 0 and r[i] < loudest * MARGIN:
                suspect[i] = t if suspect[i] is None else suspect[i]
                is_open = t - suspect[i] < CLOSE_FRAMES
            else:
                suspect[i] = None
            if not is_open and not any(combined[j] for j in peers):
                is_open, suspect[i] = True, None
            combined[i] = out[i, t] = is_open
    return {c: np.repeat(out[i], N) for i, c in enumerate(chans)}


def new_masks(mics, jitter_ms):
    """Het echte web_trivias/leak_gate.js, via node."""
    k, d = min(len(a) for a in mics.values()) // N, Path(tempfile.mkdtemp())
    rms = np.array([np.sqrt(np.mean(a[:k * N].reshape(k, N).astype(np.float64) ** 2, axis=1)) for a in mics.values()])
    rms.T.astype("<f4").tofile(d / "in.f32")
    subprocess.run(["node", HERE / "leak_gate_run.js", d / "in.f32", str(len(mics)), d / "out.u8", str(jitter_ms)], check=True)
    out = np.fromfile(d / "out.u8", np.uint8).reshape(k, -1).astype(bool)
    return {c: np.repeat(out[:, i], N) for i, c in enumerate(mics)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--thresholds", default="0.015,0,-1", help="-1 = leak_gate.js")
    ap.add_argument("--gain-db", type=float, default=0, help="alle microfoons harder/zachter")
    ap.add_argument("--jitter", type=float, default=20)
    ap.add_argument("--seconds", type=int, default=600)
    args = ap.parse_args()
    for f in sorted(args.root.glob("*.*-3.wav")):
        meeting, kind = f.name[:-6].split(".")
        mics = {}
        for i in range(4):
            with wave.open(str(args.root / f"{meeting}.{kind}-{i}.wav")) as w:
                pcm = np.frombuffer(w.readframes(args.seconds * SR), np.int16)
            mics["ABCD"[i]] = pcm.astype(np.float32) / 32768 * 10 ** (args.gain_db / 20)
        ws = {c: words(args.root, meeting, c, args.seconds - 1) for c in mics}
        for th in map(float, args.thresholds.split(",")):
            for cross in ("nieuw",) if th < 0 else (True, False):
                masks, row = new_masks(mics, args.jitter) if th < 0 else live_masks(mics, th, cross), []
                for c, m in masks.items():
                    n = len(m)
                    leak = np.any([span_mask(ws[d], n)[:n] for d in mics if d != c], axis=0) & ~span_mask(ws[c], n, 0.3)
                    lost = sum(b > a and m[int(a * SR):int(b * SR)].mean() < 0.5 for a, b, _ in ws[c])
                    row.append(f"{c}: weg {lost}/{len(ws[c])} lek {100 * m[leak].mean():.0f}%")
                print(f"{meeting}/{kind} drempel {th} kruis {cross} |", " | ".join(row), flush=True)
    print("KLAAR")


if __name__ == "__main__":
    main()
