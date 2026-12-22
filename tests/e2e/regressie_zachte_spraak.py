"""Blijvende regressietest zachte/afgewende spraak (Ververs, dekking samenvoegen + beveiliging).

Draait het Ververs-decodeerpad (transcribe_full met merge_coverage, mark_unreliable,
gate_batch_sentence) op twee vaste gevallen en toetst wat nooit meer mag gebeuren:

1. Eigen opname f880180d (employee, 193,7-206,0 s: "…transcriptie aan het testen en gaat allemaal
   heel stroperig. Kijk je mee in de logs?"). Het hele stuk moet onder regels liggen die
   samen (met de afspeelmarge van het detailvenster) zonder gat terug te luisteren zijn; alles
   daar blijft aandacht; "kijk je mee" staat als tekst. De WAV staat buiten Git:
   tests/e2e/scenarios/eigen_zachte_spraak_f880180d/ (sha256 gecontroleerd).
2. Perzisch "nee" (stress schoon/kort_fa, 4,37-4,50 s): er ligt een regel over, terug te
   luisteren (tekst of aandachtspunt). Bij samenvoegen zonder beveiliging verdween die stil.

Plus voor allebei: geen automatisch geaccepteerde regel die over geen enkele verwachte plek
ligt is nieuw t.o.v. vastgelegd (zie VERWACHT_GEACCEPTEERD), en WAV-hash ongewijzigd.

    .venv/bin/python tests/e2e/regressie_zachte_spraak.py          (GPU, ~2 min)

Rapporten: docs/reviews/2026-12-22-rca-zachte-spraak.md, -rca-varianten-meting.md,
-rca-validatie-variant2.md.
"""
import hashlib
import json
import sys
import wave
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent.parent)]

import stress_test  # noqa: E402
from scoring import normalize  # noqa: E402
from whisperlivekit.simul_whisper import backend  # noqa: E402

MARGE_MS = 250  # = FRAGMENT_MARGIN_MS in web_trivias/app.js (afspelen in het detailvenster)
EIGEN = HERE / "scenarios" / "eigen_zachte_spraak_f880180d" / "sessie"
EIGEN_SHA = "0d008f57fbd71d2e93837b8a0f17b6827dbd2c54118323bf543cf1c9cf6b4863"
UITSPRAAK_MS = (193700, 206000)


def rows_for(asr, audio, lang):
    rows = []
    for seg in asr.transcribe_full(audio, language_override=lang, merge_coverage=True):
        seg = backend.mark_unreliable(dict(seg))
        ok, reden = backend.gate_batch_sentence(seg)
        rows.append({"start_ms": int(round(seg["start"] * 1000)), "end_ms": int(round(seg["end"] * 1000)),
                     "text": seg["text"], "geaccepteerd": ok, "reden": reden})
    return rows


def afspeelbaar(rows, a, b):
    """Is [a, b] volledig terug te luisteren via de afspeelvensters van de regels erover?"""
    vensters = sorted((r["start_ms"] - MARGE_MS, r["end_ms"] + MARGE_MS) for r in rows
                      if r["end_ms"] + MARGE_MS > a and r["start_ms"] - MARGE_MS < b)
    t = a
    for s, e in vensters:
        if s > t:
            return False, t
        t = max(t, e)
    return t >= b, t


def main():
    asr = backend.BatchFasterWhisperASR(model="large-v3", language="nl", beam_size=7)
    asr.temperature = [0.0]
    asr.condition_on_previous_text, asr.initial_prompt = False, None
    fouten = []

    # 1. eigen opname
    wavs = sorted(EIGEN.glob("session_f880180d*_employee_*.wav"))
    if not wavs:
        fouten.append(f"eigen opname ontbreekt in {EIGEN} (buiten Git; zie verwachting.json)")
    else:
        raw = wavs[0].read_bytes()
        if hashlib.sha256(raw).hexdigest() != EIGEN_SHA:
            fouten.append("eigen opname: WAV-hash wijkt af")
        with wave.open(str(wavs[0])) as w:
            audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        rows = rows_for(asr, audio, "nl")
        a, b = UITSPRAAK_MS
        stuk = [r for r in rows if r["end_ms"] > a and r["start_ms"] < b]
        print("eigen opname 193,7-206,0 s:")
        for r in stuk:
            print(f"  {r['start_ms']:>7}-{r['end_ms']:<7} {'geaccepteerd' if r['geaccepteerd'] else 'aandacht':12} {r['text']}")
        ok, tot = afspeelbaar(rows, a, b)
        if not ok:
            fouten.append(f"eigen opname: niet volledig terug te luisteren, gat vanaf {tot} ms")
        if any(r["geaccepteerd"] for r in stuk if a <= r["start_ms"] and r["end_ms"] <= b):
            fouten.append("eigen opname: regel in het zachte stuk automatisch geaccepteerd")
        if "kijk je mee" not in normalize(" ".join(r["text"] for r in stuk)):
            fouten.append("eigen opname: 'kijk je mee' niet herkend")
        assert hashlib.sha256(wavs[0].read_bytes()).hexdigest() == EIGEN_SHA, "WAV gewijzigd"

    # 2. Perzisch "nee"
    clip = stress_test.CONDITIONS["schoon"](stress_test.Clip("kort_fa", zlib.crc32(b"schoon/kort_fa")))
    audio = (np.clip(clip.audio, -1, 1) * 32767).astype(np.int16).astype(np.float32) / 32768
    nee = next(u for u in clip.utts if 4000 <= u["start_ms"] <= 5000)
    rows = rows_for(asr, audio, "fa")
    over = [r for r in rows if r["end_ms"] + MARGE_MS > nee["start_ms"] and r["start_ms"] - MARGE_MS < nee["end_ms"]]
    print(f"Perzisch 'nee' {nee['start_ms']}-{nee['end_ms']} ms:",
          [(r["start_ms"], r["end_ms"], "geaccepteerd" if r["geaccepteerd"] else "aandacht") for r in over])
    ok, tot = afspeelbaar(rows, nee["start_ms"], nee["end_ms"])
    if not over or not ok:
        fouten.append("Perzisch 'nee': stil verloren (geen regel of niet terug te luisteren)")

    if fouten:
        print("MISLUKT:\n  " + "\n  ".join(fouten))
        sys.exit(1)
    print("OK: regressie zachte spraak (eigen opname + Perzisch 'nee')")


if __name__ == "__main__":
    main()
