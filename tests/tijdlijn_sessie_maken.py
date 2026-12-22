"""Maak met de simulator een complete sessie op schijf, voor servertests en de browserproef.

python tests/tijdlijn_sessie_maken.py <recordings-map> <session_id>
Schrijft: tijdlijnlogboek, WAV per kanaal, transcript (JSON) per kanaal met segmenten op
bekende plekken. Print de ware tijden als JSON (stdout), zodat de aanroeper kan toetsen.

Verloop (sessietijd ca.): 0-30 s beide kanalen; tolk: storing, pagina ververst (nieuwe
opnamereeks) -> 20 s audio ontbreekt; 60 s: pauze van 40 s voor beide; daarna 20 s door.
Losse proces (simulator vervangt de serverklok en stubt het pakket): zo blijft het
serverproces van de test schoon.
"""

from __future__ import annotations

import json
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_tijdlijn as T  # noqa: E402

SIM, TJ = T.SIM, T.TJ
S = 1000.0
STAMP = "20261221T100000Z"


def main(root: Path, sid: str) -> None:
    root.mkdir(parents=True, exist_ok=True)
    w = SIM.Wereld(root, sid=sid, zaad=5)
    a, b = T.kanaal(w, "employee"), T.kanaal(w, "interpreter")
    a.start()
    w.T += 37.0
    b.start()
    t0 = w.T
    w.loop_tot(w.T + 30 * S)
    b.verbreek()
    w.loop_tot(w.T + 20 * S)
    b.neemt_op = False
    b.nieuwe_pagina()
    b.start()
    w.loop_tot(w.T + 10 * S)
    for k in (a, b):
        k.pauze("start")
    w.loop_tot(w.T + 40 * S)
    for k in (a, b):
        k.pauze("eind")
    w.loop_tot(w.T + 20 * S)
    for k in (a, b):
        k.stop("stop")
    w.loop_tot(w.T + 1 * S)
    tl = w.tijdlijn()

    waarheid = {}
    for ch, k in w.kanalen.items():
        pad = root / f"session_{sid}_{ch}_{STAMP}.wav"
        with wave.open(str(pad), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(16000)
            f.writeframes(bytes(w.wav[ch]))
        stukken = tl["kanalen"][ch]["stukken"]
        segs = []
        status = {"verwerking": {"stap": "ververs", "run_id": "rtest", "herkomst_tekst": "ververs"},
                  "kwaliteit": {"regels_versie": "kwaliteit-1", "oordeel": "geen_bijzonderheden", "reden": None,
                                "redenen": [], "gevolg": "tekst_gebruikt", "signalen": {}}}
        # per stuk: een segment dat precies op het einde van het stuk eindigt en een segment
        # dat precies op het begin begint -- de grensgevallen
        for i, st in enumerate(stukken):
            van, tot = st["kanaal_van_ms"], st["kanaal_tot_ms"]
            segs.append({"id": f"refresh_{int(van) + 1000}", "type": "segment_update", "state": "FINAL",
                         "start_ms": int(van), "end_ms": int(van) + 2000,
                         "text_final": f"{ch} begin stuk {i}", "text_batch": f"{ch} begin stuk {i}", **status})
            segs.append({"id": f"refresh_{int(tot) - 2000}", "type": "segment_update", "state": "FINAL",
                         "start_ms": int(tot) - 2000, "end_ms": int(tot),
                         "text_final": f"{ch} eind stuk {i}", "text_batch": f"{ch} eind stuk {i}", **status})
        for o in tl["kanalen"][ch]["onderbrekingen"]:
            if o["soort"] == "ontbreekt":
                ms = int(round(o["kanaal_ms"]))
                segs.append({"id": f"gap_{ms}", "type": "segment_update", "state": "FINAL", "start_ms": ms,
                             "end_ms": ms, "text_final": "[opname onderbroken]", "text_batch": None, "gap": True})
        (root / f"session_{sid}_{ch}_{STAMP}.json").write_text(json.dumps(segs), encoding="utf-8")
        # ware sessietijd van het begin van elke reeks (eerste frame dat in de WAV staat)
        reeks_begin = {}
        for reeks_id, nr, T_cap, L in k.waarheid:
            if (reeks_id, nr) in k.verloren:
                continue
            reeks_begin.setdefault(reeks_id, T_cap - t0 + 37.0)
        waarheid[ch] = {"reeks_begin_ms": list(reeks_begin.values()), "wav_samples": len(w.wav[ch]) // 2}
    json.dump({"waarheid": waarheid, "tijdlijn_sha256": tl["tijdlijn_sha256"],
               "kanalen": {ch: {"stukken": c["stukken"], "onderbrekingen": c["onderbrekingen"]}
                           for ch, c in tl["kanalen"].items()}}, sys.stdout)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
