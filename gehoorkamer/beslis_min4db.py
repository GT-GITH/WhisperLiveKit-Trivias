"""Toetst productverbetering 1 (anti-lek -4 dB) aan de vooraf vastgelegde beslisregels G1-G5
(`gehoorkamer/beslisregels_min4db.json`), op de uitvoer van `asr_meting validatie` + `asr_analyse`.

    python -m gehoorkamer.beslis_min4db MAP

Primair dasspeld (D), variant = streng (-4/2) tegenover huidig (trivias). Ter informatie ook 'alleen de grens'
(-4/4) en de headset. Elk criterium in beide leeswijzen (alle tekst / alleen bevestigd). Uitvoer: beslissing.json en
g4b_gevallen.csv (bevat corpustekst: buiten git).
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGELS = ROOT / "gehoorkamer" / "beslisregels_min4db.json"
JANEE = ("ja", "nee")


def nieuw_behandelde_kanalen(map_: Path, soort: str = "Lapel") -> set:
    """(vergadering, ontvangend kanaal) met een paar waarvan het huidige model de lekwinst tussen -7 en -4 dB schat."""
    uit = set()
    for p in sorted((map_ / "validatie").glob("*/lekwinsten.json")):
        m = p.parent.name
        d = json.loads(p.read_text(encoding="utf-8"))[soort]
        for paar, blokken in d["paren"].items():
            if any(-7.0 < b["winst_db"] <= -4.0 for b in blokken):
                uit.add((m, paar.split("->")[1]))
    return uit


def weggevallen(taken: dict, naam: str, kanalen=None) -> float:
    d = r = 0
    for k, v in taken.items():
        bron, m, n, a = k.split("/")
        if bron != "validatie" or n != naam or (kanalen is not None and (m, a) not in kanalen):
            continue
        d += v["woordfouten"].get("del", 0)
        r += v["ref_woorden"]
    return 100 * d / r if r else float("nan")


def korte(map_: Path, modus: str) -> dict:
    rij = {}
    with open(map_ / f"korte_reacties_{modus}.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["bron"] == "validatie":
                rij[(r["vergadering"], r["spreker"], r["begin"], r["variant"])] = r
    return rij


def janee_overgangen(rij: dict, van: str, naar: str):
    goed_fout = fout_goed = 0
    g4b = []
    for (m, a, b, v), r0 in rij.items():
        if v != van or r0["betekenis_ref"] not in JANEE:
            continue
        r1 = rij.get((m, a, b, naar))
        if r1 is None:
            continue
        g0, g1 = r0["betekenis_hyp"] == r0["betekenis_ref"], r1["betekenis_hyp"] == r1["betekenis_ref"]
        goed_fout += g0 and not g1
        fout_goed += g1 and not g0
        if g0 and r1["status"] == "weg" and float(r1.get("gedempt") or 0) > 0.9:
            g4b.append({"vergadering": m, "spreker": a, "begin": r0["begin"], "eind": r0["eind"], "ref": r0["ref"],
                        "huidig": r0["hyp"], "variant": r1["hyp"], "gedempt": r1["gedempt"]})
    return goed_fout, fout_goed, g4b


def toets(map_: Path, x: str = "D", variant: str = "streng") -> dict:
    an = json.loads((map_ / "analyse.json").read_text(encoding="utf-8"))
    huidig, var = f"{x}-L3", f"{x}-L3-{variant}"
    nieuw = nieuw_behandelde_kanalen(map_, "Lapel" if x == "D" else "Headset")
    uit = {"vergelijking": f"{huidig} -> {var}", "kanalen_nieuw_behandeld": sorted(f"{m}/{a}" for m, a in nieuw), "modi": {}}
    alle_ok = True
    for modus in ("alle", "bevestigd"):
        sv, taken = an[modus]["samenvatting"], an[modus]["taken"]
        h, v = sv[f"validatie/{huidig}"], sv[f"validatie/{var}"]
        gf, fg, g4b = janee_overgangen(korte(map_, modus), huidig, var)
        g2b_h, g2b_v = weggevallen(taken, huidig, nieuw), weggevallen(taken, var, nieuw)
        c = {
            "G1": {"huidig": h["woorden_ander"], "variant": v["woorden_ander"],
                   "daling_pct": round(100 * (1 - v["woorden_ander"] / max(h["woorden_ander"], 1)), 1)},
            "G2a": {"huidig": h["weggevallen_pct"], "variant": v["weggevallen_pct"],
                    "verschil_pp": round(v["weggevallen_pct"] - h["weggevallen_pct"], 2)},
            "G2b": {"huidig": round(g2b_h, 2), "variant": round(g2b_v, 2), "verschil_pp": round(g2b_v - g2b_h, 2),
                    "kanalen": len(nieuw)},
            "G3": {"huidig": h["uitingen_gemist"], "variant": v["uitingen_gemist"],
                   "toename_pct": round(100 * (v["uitingen_gemist"] / max(h["uitingen_gemist"], 1) - 1), 1)},
            "G4a": {"goed_naar_fout": gf, "fout_naar_goed": fg},
            "G4b": {"gevallen": len(g4b)},
            "G5": {"huidig": h["wer"], "variant": v["wer"]},
            "secundair": {k: (h[k], v[k]) for k in ("kort_herkend", "kort_weg", "verzinsels")},
        }
        c["G1"]["gehaald"] = c["G1"]["daling_pct"] >= 50
        c["G2a"]["gehaald"] = c["G2a"]["verschil_pp"] <= 1.0
        c["G2b"]["gehaald"] = (not nieuw) or c["G2b"]["verschil_pp"] <= 2.0
        c["G3"]["gehaald"] = v["uitingen_gemist"] <= 1.10 * h["uitingen_gemist"]
        c["G4a"]["gehaald"] = gf <= fg
        c["G4b"]["gehaald"] = not g4b
        c["G5"]["gehaald"] = v["wer"] <= h["wer"]
        alle_ok &= all(c[k]["gehaald"] for k in ("G1", "G2a", "G2b", "G3", "G4a", "G4b", "G5"))
        uit["modi"][modus] = c
        if g4b:
            with open(map_ / f"g4b_gevallen_{x}_{variant}_{modus}.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(g4b[0]))
                w.writeheader()
                w.writerows(g4b)
    uit["alle_gehaald"] = alle_ok
    return uit


def main():
    map_ = Path(sys.argv[1])
    regels = json.loads(REGELS.read_text(encoding="utf-8"))
    res = {"regels": regels, "primair": toets(map_, "D", "streng"),
           "informatief": {"D_grens": toets(map_, "D", "grens"), "H_streng": toets(map_, "H", "streng"),
                           "H_grens": toets(map_, "H", "grens")}}
    (map_ / "beslissing.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    for naam, r in [("primair D streng", res["primair"])] + list(res["informatief"].items()):
        print(naam, "alle gehaald:", r["alle_gehaald"])
        for modus, c in r["modi"].items():
            print("  ", modus, {k: (v.get("gehaald"), {kk: vv for kk, vv in v.items() if kk != "gehaald"}) for k, v in c.items()})


if __name__ == "__main__":
    main()
