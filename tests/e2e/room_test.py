"""Nagebootste gehoorkamer: drie microfoons die ook elkaars spreker oppikken.

Neemt een scenario met losse kanalen en bekende tekst, laat de stemmen in elkaars microfoon
lekken (zachter, vertraagd, met galm) en scoort per kanaal wat het Ververs-pad ervan maakt,
zonder en met cross_channel_gate. Elk kanaal start op een eigen moment, zoals in het echt.

    .venv/bin/python tests/e2e/room_test.py --out /tmp/kamer.json [--only tafelmic] [--seconds 150]

Lek = hoeveel zachter een ander binnenkomt dan de eigen spreker. Grenzen: TTS-stemmen,
lineaire nabootsing, vaste plaatsen; geen echte kamer.
"""

import argparse
import json
import sys
import tempfile
import zlib
from pathlib import Path

import numpy as np
from scipy.signal import fftconvolve

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent.parent)]

from stress_test import SR, db, read, rms, score, write_wav  # noqa: E402

START_MS = {"employee": 0, "interpreter": 350, "foreign_tr": 820}  # kanaal start later = kortere WAV

# leak_db, zachtere vreemdeling (dB), vreemdeling zoveel ms eerder (door elkaar praten)
ROOMS = {
    "zonder_lek": (None, 0, 0),
    "headset": (-25, 0, 0),
    "dichtbij": (-15, 0, 0),
    "tafelmic": (-9, 0, 0),
    "ver_weg": (-5, 0, 0),
    "dichtbij+zachte_vreemdeling": (-15, -10, 0),
    "dichtbij+door_elkaar": (-15, 0, 1500),
    "dichtbij+zacht+door_elkaar": (-15, -10, 1500),
}


def load(scenario, seconds):
    ref = json.loads((HERE / "scenarios" / scenario / "reference.json").read_text(encoding="utf-8"))
    chans = {}
    for ch, info in ref["channels"].items():
        utts = [u for u in info["utterances"] if u["end_ms"] < seconds * 1000]
        audio = read(HERE / "scenarios" / scenario / f"{ch}.wav")[:seconds * SR].copy()
        audio[(max(u["end_ms"] for u in utts) + 50) * 16:] = 0  # geen halve uiting aan het eind
        chans[ch] = (audio, utts)
    return chans


def room_ir(rng):
    n = int(0.35 * SR)
    tail = rng.standard_normal(n) * 10 ** (-3 * np.arange(n) / n)
    tail *= db(-3) / np.sqrt(np.sum(tail ** 2))
    ir = np.concatenate([np.zeros(int(0.005 * SR)), tail])  # ~1,7 m verder
    ir[int(0.005 * SR)] = 1.0
    return ir / np.sqrt(np.sum(ir ** 2))


def build_room(chans, leak_db, soft_db, early_ms, seed):
    rng = np.random.default_rng(seed)
    src, refs = {}, {}
    for ch, (a, utts) in chans.items():
        foreign = ch.startswith("foreign")
        shift = early_ms if foreign else 0
        src[ch] = np.roll(a, -shift * 16) * (db(soft_db) if foreign else 1.0)
        refs[ch] = [{**u, "start_ms": u["start_ms"] - shift, "end_ms": u["end_ms"] - shift} for u in utts]
    mics = {}
    for ch in src:
        mic = src[ch].copy()
        if leak_db is not None:
            for other in src:
                if other != ch:
                    mic += fftconvolve(src[other], room_ir(rng))[:len(mic)].astype(np.float32) * db(leak_db)
            mic += (rng.standard_normal(len(mic)) * db(-62)).astype(np.float32)  # rustige kamer
        off = START_MS[ch]
        mics[ch] = mic[off * 16:]
        refs[ch] = [{**u, "start_ms": max(0, u["start_ms"] - off), "end_ms": u["end_ms"] - off} for u in refs[ch]]
    return mics, refs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="gehoor_tr_dienstweigeraar")
    ap.add_argument("--seconds", type=int, default=150)
    ap.add_argument("--only")
    ap.add_argument("--variants", default="zonder,met")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    from offline_refresh import decode
    from whisperlivekit.cross_channel_gate import compute_cross_channel_gate_masks
    from whisperlivekit.leak_model import leak_masks
    from whisperlivekit.simul_whisper import backend
    asr = backend.BatchFasterWhisperASR(model="large-v3", language="nl", beam_size=7)
    asr.temperature, asr.condition_on_previous_text, asr.initial_prompt = [0.0], False, None

    chans, result, tmp = load(args.scenario, args.seconds), {}, Path(tempfile.mkdtemp())
    for room in (args.only.split(",") if args.only else ROOMS):
        mics, refs = build_room(chans, *ROOMS[room], zlib.crc32(room.encode()))
        for variant in args.variants.split(","):
            masks = {"zonder": lambda *a, **k: {}, "met": compute_cross_channel_gate_masks,
                     "nieuw": leak_masks}[variant](mics, SR, session_id=room)
            for ch, mic in mics.items():
                write_wav(tmp / "x.wav", np.where(masks[ch], mic, 0) if masks else mic)
                multi = ch == "interpreter"
                lang = None if multi else ch.split("_")[1] if ch.startswith("foreign_") else "nl"
                rows = decode(asr, tmp / "x.wav", lang, multi)
                sc = score(refs[ch], rows)
                if masks:
                    own = np.zeros(len(mic), bool)
                    for u in refs[ch]:
                        own[u["start_ms"] * 16:u["end_ms"] * 16] = True
                    loud = own & (np.abs(mic) > 0.1 * rms(mic[own]))
                    sc["eigen_spraak_weg_%"] = round(100 * float(np.mean(~masks[ch][loud])), 1)
                result[f"{room}/{variant}/{ch}"] = {"score": sc, "utterances": refs[ch], "segments": rows}
                print(f"{room}/{variant}/{ch}", sc, flush=True)
                Path(args.out).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    print("KLAAR")


if __name__ == "__main__":
    main()
