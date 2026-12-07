"""Basismateriaal voor de stresstest: menselijke spraak met bekende tekst + losse geluiden.

    /workspace/e2e-venv/bin/python tests/e2e/stress_build.py      (eenmalig, in de e2e-venv; "kort" = alleen korte antwoorden)

Schrijft tests/e2e/stress/<taal>.wav + <taal>.json en stress/geluiden/*.wav (gitignored).
Spraak: FLEURS. Geluiden: ESC-50 (CC BY-NC), alleen intern als testdata.
"""

import io
import json
import os
import sys
from collections import Counter

import numpy as np
import soundfile as sf

from build_scenarios import HERE, SR, load_clip, load_tts

OUT = HERE / "stress"
LANGS = {"nl": "nl_nl", "tr": "tr_tr", "ar": "ar_eg", "fa": "fa_ir"}
N_UTT, STEP, GAP_S = 10, 17, 2.5
SOUNDS = ("door_wood_knock", "door_wood_creaks", "footsteps", "keyboard_typing", "mouse_click",
          "coughing", "sneezing", "vacuum_cleaner")
PER_SOUND = 4
# Korte antwoorden (TTS): een echt "Nee." mag niet voor geluid worden aangezien.
SHORT = {
    "nl": (["nl_NL-pim-medium", "nl_NL-ronnie-medium", "nl_BE-nathalie-medium"],
           ["Ja.", "Nee.", "Klopt.", "Twee keer.", "Nooit.", "Dat weet ik niet."]),
    "tr": (["tr_TR-dfki-medium", "tr_TR-fahrettin-medium", "tr_TR-fettah-medium"],
           ["Evet.", "Hayır.", "Doğru.", "İki kez.", "Asla.", "Bilmiyorum."]),
    "ar": (["ar_JO-kareem-medium"], ["نعم.", "لا.", "صحيح.", "مرتين.", "أبدا.", "لا أعرف."]),
    "fa": (["fa_IR-amir-medium", "fa_IR-gyro-medium"], ["بله.", "نه.", "درسته.", "دو بار.", "هرگز.", "نمی‌دانم."]),
}


def fleurs(config: str):
    seen, i = set(), 0
    while len(seen) < N_UTT:
        audio, text = load_clip({"dataset": "fleurs", "config": config, "index": i})
        i += STEP
        if text not in seen:
            seen.add(text)
            yield audio, text


def short_answers(lang: str):
    voices, texts = SHORT[lang]
    for voice in voices:
        for text in texts:
            yield load_tts({"tts": voice, "text": text})


def build_speech(name: str, clips) -> None:
    parts, utts = [np.zeros(int(1.5 * SR), np.float32)], []
    for audio, text in clips:
        start = sum(map(len, parts))
        parts += [audio, np.zeros(int(GAP_S * SR), np.float32)]
        utts.append({"start_ms": start * 1000 // SR, "end_ms": (start + len(audio)) * 1000 // SR, "text": text})
    audio = np.concatenate(parts)
    sf.write(OUT / f"{name}.wav", audio, SR, subtype="PCM_16")
    (OUT / f"{name}.json").write_text(json.dumps(utts, ensure_ascii=False, indent=1), encoding="utf-8")
    print(name, f"{len(audio) / SR:.0f}s", len(utts), "uitingen", flush=True)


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
    only_short = sys.argv[1:] == ["kort"]
    if not only_short:
        build_sounds()
        for lang, config in LANGS.items():
            build_speech(lang, fleurs(config))
    for lang in SHORT:
        build_speech(f"kort_{lang}", short_answers(lang))
    print("KLAAR", flush=True)
    os._exit(0)  # zie build_scenarios.py
