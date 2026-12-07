"""Basismateriaal voor de stresstest: menselijke spraak met bekende tekst + losse geluiden.

    /workspace/e2e-venv/bin/python tests/e2e/stress_build.py      (eenmalig, in de e2e-venv)

Schrijft tests/e2e/stress/<taal>.wav + <taal>.json en stress/geluiden/*.wav (gitignored).
Spraak: FLEURS. Geluiden: ESC-50 (CC BY-NC), alleen intern als testdata.
"""

import io
import json
import os
from collections import Counter

import numpy as np
import soundfile as sf

from build_scenarios import HERE, SR, load_clip

OUT = HERE / "stress"
LANGS = {"nl": "nl_nl", "tr": "tr_tr", "ar": "ar_eg", "fa": "fa_ir"}
N_UTT, STEP, GAP_S = 10, 17, 2.5
SOUNDS = ("door_wood_knock", "door_wood_creaks", "footsteps", "keyboard_typing", "mouse_click",
          "coughing", "sneezing", "vacuum_cleaner")
PER_SOUND = 4


def build_speech(lang: str, config: str) -> None:
    parts, utts, seen, i = [np.zeros(int(1.5 * SR), np.float32)], [], set(), 0
    while len(utts) < N_UTT:
        audio, text = load_clip({"dataset": "fleurs", "config": config, "index": i})
        i += STEP
        if text in seen:
            continue
        seen.add(text)
        start = sum(map(len, parts))
        parts += [audio, np.zeros(int(GAP_S * SR), np.float32)]
        utts.append({"start_ms": start * 1000 // SR, "end_ms": (start + len(audio)) * 1000 // SR, "text": text})
    audio = np.concatenate(parts)
    sf.write(OUT / f"{lang}.wav", audio, SR, subtype="PCM_16")
    (OUT / f"{lang}.json").write_text(json.dumps(utts, ensure_ascii=False, indent=1), encoding="utf-8")
    print(lang, f"{len(audio) / SR:.0f}s", len(utts), "uitingen", flush=True)


def build_sounds() -> None:
    import librosa
    from datasets import Audio, load_dataset
    (OUT / "geluiden").mkdir(exist_ok=True)
    count = Counter()
    for x in load_dataset("ashraq/esc50", split="train", streaming=True).cast_column("audio", Audio(decode=False)):
        c = x["category"]
        if c not in SOUNDS or count[c] >= PER_SOUND:
            continue
        a, sr = sf.read(io.BytesIO(x["audio"]["bytes"]), dtype="float32")
        a = librosa.resample(a if a.ndim == 1 else a.mean(axis=1), orig_sr=sr, target_sr=SR)
        a, _ = librosa.effects.trim(a, top_db=30)
        if len(a) < 0.1 * SR:
            continue
        sf.write(OUT / "geluiden" / f"{c}_{count[c]}.wav", a, SR, subtype="PCM_16")
        count[c] += 1
        if sum(count.values()) == len(SOUNDS) * PER_SOUND:
            break
    print("geluiden", dict(count), flush=True)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    build_sounds()
    for item in LANGS.items():
        build_speech(*item)
    print("KLAAR", flush=True)
    os._exit(0)  # zie build_scenarios.py
