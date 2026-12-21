"""Invloed van een gelijktijdig draaiend taalmodel op de batch-spraakherkenning (benadering van het Ververs-pad).

    python asr_gelijktijdig.py <label> <uit.json> kanaal=taal=pad.wav ...

faster-whisper large-v3, float16, beam 7 (zoals batch_beam_size), zonder VAD-filter, per kanaal het hele bestand.
Legt per kanaal de rekentijd, de tekst en het piekgeheugen van dit proces vast; zelfde instellingen in elke meting,
zodat alleen het gelijktijdige taalmodel verschilt.
"""
import hashlib
import json
import sys
import time

import soundfile as sf
from faster_whisper import WhisperModel

label, uit = sys.argv[1], sys.argv[2]
t0 = time.time()
m = WhisperModel("large-v3", device="cuda", compute_type="float16")
laad = time.time() - t0
res = {"label": label, "laden_s": round(laad, 1), "kanalen": {}}
for arg in sys.argv[3:]:
    kanaal, taal, pad = arg.split("=", 2)
    t = time.time()
    audio, sr = sf.read(pad, dtype="float32")
    assert sr == 16000
    segs, info = m.transcribe(audio, language=taal, beam_size=7, vad_filter=False, condition_on_previous_text=False)
    tekst = [(round(s.start, 2), round(s.end, 2), s.text.strip()) for s in segs]
    res["kanalen"][kanaal] = {"s": round(time.time() - t, 1), "audio_s": round(info.duration, 1), "segmenten": len(tekst),
                              "hash": hashlib.sha256(json.dumps(tekst, ensure_ascii=False).encode()).hexdigest()[:16], "tekst": tekst}
    print(label, kanaal, res["kanalen"][kanaal]["s"], "s", res["kanalen"][kanaal]["hash"], flush=True)
res["totaal_s"] = round(sum(k["s"] for k in res["kanalen"].values()), 1)
json.dump(res, open(uit, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
print(label, "totaal", res["totaal_s"], "s")
