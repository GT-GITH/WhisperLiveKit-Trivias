"""Export van een render naar de bestaande benchmark (`benchmark/`), zodat L1–L3 en alle stapvarianten
ongewijzigd op de virtuele gehoorkamer draaien.

Per conditie een eigen selectie `<naam>_O` en `<naam>_L`. Elke microfoon is een opname in dezelfde groep
(→ de benchmark draait het lekmodel); de referentie per microfoon is alleen de eigen spreker. Zo geven de
benchmarkvarianten de vier condities:
    O  = selectie _O, variant L3-zonder-lek     O1 = selectie _O, variant L3 (anti-lek aan, geen lek aanwezig)
    L0 = selectie _L, variant L3-zonder-lek     L1 = selectie _L, variant L3
Verwijderde-overlapzones gaan als `negeer` mee: wat daar herkend wordt, telt niet mee.

Audio en tekst komen in de datamap (buiten git); de selectie-JSON bevat alleen tijden en hashes. Naast de audio
staat `waarheid.json` (scenario, fragmenten na voorvallen, zones, hashes) zodat elke uitslag terug te leiden is
naar R, B en V.
"""

from __future__ import annotations

import json
import wave
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List, Optional

from benchmark import normaliseer
from benchmark.manifest import (Opname, Referentie, Selectie as BSelectie, Uiting, lokale_map, pseudoniem,
                                schrijf_lokaal, sha256_bestand, sha256_tekst)

from .bron import Selectie
from .scenario import Scenario
from .simuleer import Render, int16


def _wav(pad: Path, x, sr: int) -> None:
    pad.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(pad), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(int16(x).tobytes())


def exporteer(r: Render, sel: Selectie, sc: Scenario, naam: str, split: str = "dev", data: Optional[str] = None,
              sets_map: Optional[Path] = None, bron_info: Optional[Dict[str, str]] = None) -> List[Path]:
    if r.scenario_sha256 != sc.sha256():
        raise ValueError("render hoort niet bij dit scenario")
    paden = []
    for cond in ("O", "L"):
        geluid = r.conditie(cond)
        snaam = f"{naam}_{cond}"
        leeg = BSelectie(snaam, "1", split, {}, normaliseer.VERSIE)
        m = lokale_map(leeg, data)
        opnames, uitingen, refs = [], [], {}
        groep = f"{sc.id}_{cond}"
        for mic in r.mics:
            bestand = f"{sc.id}/{mic}.wav"
            _wav(m / bestand, geluid[mic], r.sr)
            oid = f"{sc.id}_{cond}_{mic}"
            opnames.append(Opname(oid, bestand, sha256_bestand(m / bestand), round(len(geluid[mic]) / r.sr, 3),
                                  groep=groep, kanaal=mic,
                                  negeer=[[z.begin_s, z.eind_s] for z in r.verwijderd]))
            for f in r.fragmenten:
                if f.spreker != r.eigenaar[mic]:
                    continue
                uid = f"{oid}_{f.id}"
                refs[uid] = Referentie(f.tekst)
                uitingen.append(Uiting(uid, oid, round(max(0.0, f.begin_s), 3), round(f.eind_s, 3),
                                       pseudoniem(sel.gesprek, f.spreker), sel.taal, sel.soort, sha256_tekst(f.tekst)))
        waarheid = {"scenario": sc.naar_dict(), "scenario_sha256": sc.sha256(), "render_sha256": r.sha256,
                    "schaal": r.schaal, "conditie": cond, "eigenaar": r.eigenaar,
                    "fragmenten": [asdict(f) for f in r.fragmenten],
                    "verwijderd": [asdict(z) for z in r.verwijderd],
                    "bruikbaarheid": sel.bruikbaarheid, "stukken": r.stukken}
        (m / sc.id).mkdir(parents=True, exist_ok=True)
        (m / sc.id / "waarheid.json").write_text(json.dumps(waarheid, ensure_ascii=False, indent=1), encoding="utf-8")
        bs = BSelectie(snaam, "1", split, bron_info or {"naam": "gehoorkamer", "bron": sel.gesprek,
                                                        "categorie": sel.categorie},
                       normaliseer.VERSIE, opnames, uitingen)
        schrijf_lokaal(bs, refs, data)
        if sets_map is not None:
            p = Path(sets_map) / f"{snaam}.json"
            bs.opslaan(p)
            paden.append(p)
    return paden
