"""Toetst productverbetering 1 (anti-lek -4 dB) aan de vooraf vastgelegde beslisregels G1-G5
(`gehoorkamer/beslisregels_min4db.json`), op de uitvoer van `asr_meting validatie` + `asr_analyse`.

    python -m gehoorkamer.beslis_min4db MAP

Primair: dasspeld (D), kandidaat streng (-4/2) tegenover huidig (-7/4). Verklarend (geen kandidaat): grens (-4/4),
tol (-7/2) en de headset. Alles per vergadering en geaggregeerd. Elk criterium in beide leeswijzen (alle tekst / alleen bevestigd). Uitvoer: beslissing.json en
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


def weggevallen(taken: dict, naam: str, kanalen=None, vergadering: str = None) -> float:
    d = r = 0
    for k, v in taken.items():
        bron, m, n, a = k.split("/")
        if bron != "validatie" or n != naam or (kanalen is not None and (m, a) not in kanalen) or (vergadering and m != vergadering):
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


def _geval(m, a, r0, r1, soort):
    return {"soort": soort, "vergadering": m, "spreker": a, "begin": r0["begin"], "eind": r0["eind"], "ref": r0["ref"],
            "betekenis_ref": r0["betekenis_ref"], "huidig": r0["hyp"], "betekenis_huidig": r0["betekenis_hyp"],
            "variant": r1["hyp"], "betekenis_variant": r1["betekenis_hyp"], "status_variant": r1["status"],
            "gedempt_variant": r1.get("gedempt")}


def janee_overgangen(rij: dict, van: str, naar: str, vergadering: str = None):
    """G4a: goed->fout tegen fout->goed (ja/nee, huidig -> variant). G4b: elk goed verstaan ja/nee dat in de variant
    verdwijnt of van betekenis verandert, ongeacht de oorzaak. G4c: nieuwe betekenisveranderende fouten: de variant
    geeft een ja/nee-betekenis die niet klopt, waar de huidige instelling die fout niet had (ook buiten ja/nee-referenties)."""
    goed_fout = fout_goed = 0
    g4b, g4c = [], []
    for (m, a, b, v), r0 in rij.items():
        if v != van or (vergadering and m != vergadering):
            continue
        r1 = rij.get((m, a, b, naar))
        if r1 is None:
            continue
        g0, g1 = r0["betekenis_hyp"] == r0["betekenis_ref"], r1["betekenis_hyp"] == r1["betekenis_ref"]
        if r0["betekenis_ref"] in JANEE:
            goed_fout += g0 and not g1
            fout_goed += g1 and not g0
            if g0 and not g1:
                g4b.append(_geval(m, a, r0, r1, "G4b"))
        if (r1["betekenis_hyp"] in JANEE and r1["betekenis_hyp"] != r1["betekenis_ref"]
                and r1["betekenis_hyp"] != r0["betekenis_hyp"]):
            g4c.append(_geval(m, a, r0, r1, "G4c"))
    return goed_fout, fout_goed, g4b, g4c


def samenvatting_vergadering(taken: dict, naam: str, m: str) -> dict:
    """Zelfde maten als asr_analyse.samenvatting, maar voor één vergadering."""
    from collections import Counter
    c = Counter()
    for k, v in taken.items():
        bron, mm, n, a = k.split("/")
        if bron != "validatie" or n != naam or mm != m:
            continue
        for x, y in v["woordfouten"].items():
            c["w_" + x] += y
        c["ref"] += v["ref_woorden"]
        c["ander"] += v["toewijzing"].get("ander", 0)
        c["gemist"] += v["uitingen_gemist"]
        for x, y in v["kort"].items():
            c["k_" + x] += y
        c["verzinsels"] += sum(y for z, y in v["verzinsels"].items() if z != "you")
    ref = max(c["ref"], 1)
    return {"wer": round(100 * (c["w_sub"] + c["w_del"] + c["w_ins"]) / ref, 2), "weggevallen_pct": round(100 * c["w_del"] / ref, 2),
            "woorden_ander": c["ander"], "uitingen_gemist": c["gemist"], "kort_herkend": c["k_herkend"],
            "kort_weg": c["k_weg"], "verzinsels": c["verzinsels"]}


def _criteria(h, v, gf, fg, g4b, g4c, g2b_h, g2b_v, nieuw) -> dict:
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
        "G4c": {"gevallen": len(g4c)},
        "G5": {"huidig": h["wer"], "variant": v["wer"]},
        "secundair": {k: (h[k], v[k]) for k in ("kort_herkend", "kort_weg", "verzinsels")},
    }
    c["G1"]["gehaald"] = c["G1"]["daling_pct"] >= 50
    c["G2a"]["gehaald"] = c["G2a"]["verschil_pp"] <= 1.0
    c["G2b"]["gehaald"] = (not nieuw) or not (c["G2b"]["verschil_pp"] > 2.0)
    c["G3"]["gehaald"] = v["uitingen_gemist"] <= 1.10 * h["uitingen_gemist"]
    c["G4a"]["gehaald"] = gf <= fg
    c["G4b"]["gehaald"] = not g4b
    c["G4c"]["gehaald"] = not g4c
    c["G5"]["gehaald"] = v["wer"] <= h["wer"]
    return c


GS = ("G1", "G2a", "G2b", "G3", "G4a", "G4b", "G4c", "G5")


def toets(map_: Path, x: str = "D", variant: str = "streng") -> dict:
    an = json.loads((map_ / "analyse.json").read_text(encoding="utf-8"))
    huidig, var = f"{x}-L3", f"{x}-L3-{variant}"
    nieuw = nieuw_behandelde_kanalen(map_, "Lapel" if x == "D" else "Headset")
    uit = {"vergelijking": f"{huidig} -> {var}", "kanalen_nieuw_behandeld": sorted(f"{m}/{a}" for m, a in nieuw), "modi": {}}
    alle_ok = True
    vergaderingen = sorted({k.split("/")[1] for k in an["alle"]["taken"] if k.startswith("validatie/")})
    for modus in ("alle", "bevestigd"):
        sv, taken = an[modus]["samenvatting"], an[modus]["taken"]
        rij = korte(map_, modus)
        per = {}
        for m in vergaderingen:
            nm = {k for k in nieuw if k[0] == m}
            gf_, fg_, b_, c_ = janee_overgangen(rij, huidig, var, m)
            per[m] = _criteria(samenvatting_vergadering(taken, huidig, m), samenvatting_vergadering(taken, var, m), gf_, fg_, b_,
                               c_, weggevallen(taken, huidig, nm, m), weggevallen(taken, var, nm, m), nm)
        h, v = sv[f"validatie/{huidig}"], sv[f"validatie/{var}"]
        gf, fg, g4b, g4c = janee_overgangen(rij, huidig, var)
        g2b_h, g2b_v = weggevallen(taken, huidig, nieuw), weggevallen(taken, var, nieuw)
        h = {**h, "verzinsels": sum(y for z, y in h["verzinsels_soort"].items() if z != "you")}
        v = {**v, "verzinsels": sum(y for z, y in v["verzinsels_soort"].items() if z != "you")}
        c = _criteria(h, v, gf, fg, g4b, g4c, g2b_h, g2b_v, nieuw)
        alle_ok &= all(c[k]["gehaald"] for k in GS)
        lokaal = {m: [k for k in GS if not p_[k]["gehaald"]] for m, p_ in per.items()}
        uit["modi"][modus] = {"geaggregeerd": c, "per_vergadering": per,
                              "lokale_verslechteringen": {m: [k for k in ks if c[k]["gehaald"]] for m, ks in lokaal.items()}}
        if g4b or g4c:
            with open(map_ / f"betekenisgevallen_{x}_{variant}_{modus}.csv", "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list((g4b + g4c)[0]))
                w.writeheader()
                w.writerows(g4b + g4c)
    uit["alle_gehaald"] = alle_ok
    return uit


def main():
    map_ = Path(sys.argv[1])
    regels = json.loads(REGELS.read_text(encoding="utf-8"))
    res = {"regels": regels, "primair": toets(map_, "D", "streng"),
           "verklarend": {"D_grens(-4/4)": toets(map_, "D", "grens"), "D_tol(-7/2)": toets(map_, "D", "tol"),
                          "H_streng(-4/2)": toets(map_, "H", "streng"), "H_grens(-4/4)": toets(map_, "H", "grens"),
                          "H_tol(-7/2)": toets(map_, "H", "tol")}}
    (map_ / "beslissing.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    for naam, r in [("primair D streng(-4/2)", res["primair"])] + list(res["verklarend"].items()):
        print(naam, "alle gehaald:", r["alle_gehaald"])
        for modus, x in r["modi"].items():
            c = x["geaggregeerd"]
            print("  ", modus, {k: (v.get("gehaald"), {kk: vv for kk, vv in v.items() if kk != "gehaald"}) for k, v in c.items()})
            print("     lokaal:", x["lokale_verslechteringen"])


if __name__ == "__main__":
    main()
