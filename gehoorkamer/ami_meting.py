"""AMI-ijking (G3, signaalniveau) en, pas na vastgestelde grenzen, de onafhankelijke validatie.

    python -m gehoorkamer.ami_meting ijking   [--uit MAP]
    python -m gehoorkamer.ami_meting validatie [--uit MAP]   # weigert zonder vastgestelde grenzen in git

IJking per vergadering (alleen IJKING):
1. echte overspraak op dasspelden (Lapel) en headsets (= bestaande overspraak in het brongeluid);
2. anti-lek (TriviasLekmodel, ongewijzigd) op de echte dasspelden: eigen spraak weg, lek weg, door elkaar,
   korte en zachte reacties;
3. virtuele gesprekken: zuivere headset-fragmenten (geen ander binnen ±0,3 s) op de oorspronkelijke tijdlijn,
   gerenderd in de standaardopstelling over een rooster van afstand × nagalm; zelfde schatter als op echt;
4. keuze van de opstelling die de echte overspraakverdeling het best benadert, en de anti-lek op die simulatie.
Uitvoer: resultaten.json (geen audio, geen tekst) + grafieken.
"""

from __future__ import annotations

import argparse
import datetime
import json
import subprocess
import time
from pathlib import Path
from typing import Dict, List

import numpy as np

from . import ami, ijking, meten
from .antilek import TriviasLekmodel
from .bron import Gesprek, Interval, selecteer
from .scenario import Ruis, standaardopstelling
from .simuleer import render

ROOT = Path(__file__).resolve().parent.parent
GRENZEN = ROOT / "gehoorkamer" / "grenzen_ami.json"
AFSTANDEN = (0.8, 1.0, 1.2, 1.5, 2.0)
NAGALM = (0.3, 0.5, 0.8)


def _woorden(m) -> Dict[str, list]:
    return {a: s.woorden for a, s in ami.sprekers(m).items()}


def _bijsnijden(woorden: Dict[str, list], duur_s: float) -> Dict[str, list]:
    return {a: [w for w in ws if w[1] <= duur_s] for a, ws in woorden.items()}


def virtueel_gesprek(m: str, headsets: Dict[str, np.ndarray], woorden: Dict[str, list], duur_s: float):
    iv = []
    for a, ws in woorden.items():
        for s, e, wl in ijking.woordstukken(ws):
            iv.append(Interval(a, s, e, " ".join(w for _, _, w in wl), [(x, y, w) for x, y, w in wl]))
    g = Gesprek(m, "en", "spontaan", "zuiver_volgens_annotatie", {a: f"{m}.Headset-{a}" for a in headsets}, iv,
                duur_s, sprekers_extra=())
    return selecteer(g, met_hash=False)


def _laad(headsets):
    return lambda bestand: headsets[bestand.rsplit("-", 1)[1]]


def _gepoold(ov: dict) -> List[float]:
    return [p["mediaan"] for p in ov["paren"].values() if p.get("n")]


def ijk_vergadering(m: str, lek: TriviasLekmodel, rooster=True) -> dict:
    t0 = time.time()
    lap, hs = ami.audio(m, "Lapel"), ami.audio(m, "Headset")
    n = min(min(len(x) for x in lap.values()), min(len(x) for x in hs.values()))
    lap = {a: x[:n] for a, x in lap.items()}
    hs = {a: x[:n] for a, x in hs.items()}
    duur = n / ami.SR
    w = _bijsnijden(_woorden(m), duur)
    uit = {"vergadering": m, "duur_s": round(duur, 1),
           "deelnemers": {a: s.persoon for a, s in ami.sprekers(m).items()}}
    uit["overspraak_dasspeld"] = ijking.overspraak(lap, w)
    uit["overspraak_headset"] = ijking.overspraak(hs, w)
    mk = lek.maskers(lap, ami.SR)
    uit["antilek_echt_dasspeld"] = ijking.antilek_echt(lap, w, mk)
    sel = virtueel_gesprek(m, hs, w, duur)
    uit["bruikbaarheid"] = sel.bruikbaarheid
    echt = np.median(_gepoold(uit["overspraak_dasspeld"]))
    snr = np.median([s["mediaan"] for s in uit["overspraak_dasspeld"]["eigen_snr_db"].values() if s.get("n")])
    uit["echt_mediaan_overspraak_db"] = round(float(echt), 2)
    uit["echt_eigen_snr_db"] = round(float(snr), 1)
    sim = {}
    if rooster:
        for afst in AFSTANDEN:
            for rt in NAGALM:
                sc = standaardopstelling(f"{m}_{afst}_{rt}", rollen=tuple(sorted(hs)), afstand_m=afst, rt60_s=rt,
                                         snr_db=float(snr))
                r = render(sel, sc, _laad(hs))
                wv = {a: [x for f in r.fragmenten if f.spreker == a for x in (f.woorden or [])] for a in hs}
                ov = ijking.overspraak({a: r.mengsel[f"mic_{a}"] for a in hs}, wv, met_vertraging=False)
                sim[f"{afst}|{rt}"] = {"mediaan_db": round(float(np.median(_gepoold(ov))), 2),
                                       "paren": {k: v.get("mediaan") for k, v in ov["paren"].items()}}
    uit["simulatie_rooster"] = sim
    uit["rekentijd_s"] = round(time.time() - t0, 1)
    return uit


def simuleer_gekozen(m: str, afst: float, rt: float, lek: TriviasLekmodel) -> dict:
    lap, hs = ami.audio(m, "Lapel"), ami.audio(m, "Headset")
    n = min(min(len(x) for x in lap.values()), min(len(x) for x in hs.values()))
    hs = {a: x[:n] for a, x in hs.items()}
    duur = n / ami.SR
    w = _bijsnijden(_woorden(m), duur)
    sel = virtueel_gesprek(m, hs, w, duur)
    snr = np.median([s["mediaan"] for s in ijking.overspraak({a: x[:n] for a, x in lap.items()}, w,
                                                              met_vertraging=False)["eigen_snr_db"].values() if s.get("n")])
    sc = standaardopstelling(f"{m}_gekozen", rollen=tuple(sorted(hs)), afstand_m=afst, rt60_s=rt, snr_db=float(snr))
    r = render(sel, sc, _laad(hs))
    wv = {a: [x for f in r.fragmenten if f.spreker == a for x in (f.woorden or [])] for a in hs}
    mics = {a: r.mengsel[f"mic_{a}"] for a in hs}
    ov = ijking.overspraak(mics, wv)
    mk = lek.maskers(mics, ami.SR)
    mk_mic = {f"mic_{a}": mk[a] for a in hs}
    o = r.conditie("O")
    mk_o = lek.maskers({a: o[f"mic_{a}"] for a in hs}, ami.SR)
    return {"vergadering": m, "afstand_m": afst, "rt60_s": rt, "snr_db": round(float(snr), 1),
            "scenario_sha256": sc.sha256(), "render_sha256": r.sha256,
            "overspraak": ov,
            "antilek_schatter": ijking.antilek_echt(mics, wv, mk),            # zelfde meetlat als op echt
            "antilek_exact_L1": meten.signaal(r, mk_mic, "L1"),
            "antilek_exact_O1": meten.signaal(r, {f"mic_{a}": mk_o[a] for a in hs}, "O1"),
            "bruikbaarheid": sel.bruikbaarheid}


def ijking_draai(uit: Path) -> dict:
    lek = TriviasLekmodel()
    res = {"tijd": datetime.datetime.now(datetime.timezone.utc).isoformat(), "antilek": {"naam": lek.naam, "versie": lek.versie},
           "vergaderingen": list(ami.IJKING), "deelnemers_gescheiden": ami.deelnemers_gescheiden(),
           "audio_hashes": json.loads((ami.bronmap() / "audio_hashes.json").read_text()), "per_vergadering": {}}
    for m in ami.IJKING:
        print("ijking", m, flush=True)
        res["per_vergadering"][m] = ijk_vergadering(m, lek)
    # keuze: kleinste gemiddelde absolute afwijking van de gepoolde mediaan over de ijkvergaderingen
    fout = {}
    for k in next(iter(res["per_vergadering"].values()))["simulatie_rooster"]:
        fout[k] = float(np.mean([abs(v["simulatie_rooster"][k]["mediaan_db"] - v["echt_mediaan_overspraak_db"])
                                 for v in res["per_vergadering"].values()]))
    beste = min(fout, key=fout.get)
    afst, rt = (float(x) for x in beste.split("|"))
    res["rooster_afwijking_db"] = {k: round(v, 2) for k, v in fout.items()}
    res["gekozen"] = {"afstand_m": afst, "rt60_s": rt, "afwijking_db": round(fout[beste], 2)}
    res["simulatie_gekozen"] = {}
    for m in ami.IJKING:
        print("simulatie", m, afst, rt, flush=True)
        res["simulatie_gekozen"][m] = simuleer_gekozen(m, afst, rt, lek)
    uit.mkdir(parents=True, exist_ok=True)
    (uit / "resultaten.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res


def grenzen_vastgesteld() -> dict:
    """Validatie mag alleen met grenzen die in git staan, ongewijzigd, en goedgekeurd zijn."""
    if not GRENZEN.exists():
        raise SystemExit("geen gehoorkamer/grenzen_ami.json: eerst grenzen vaststellen")
    rel = str(GRENZEN.relative_to(ROOT)).replace("\\", "/")
    g = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)
    if g("ls-files", "--error-unmatch", rel).returncode != 0 or g("diff", "--quiet", "HEAD", "--", rel).returncode != 0:
        raise SystemExit("grenzen_ami.json staat niet ongewijzigd in git: eerst committen")
    d = json.loads(GRENZEN.read_text(encoding="utf-8"))
    if not d.get("goedgekeurd_door") or not d.get("goedgekeurd_op"):
        raise SystemExit("grenzen_ami.json is nog niet goedgekeurd")
    d["commit"] = g("log", "-1", "--format=%H", "--", rel).stdout.strip()
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stap", choices=["ijking", "validatie"])
    ap.add_argument("--uit", default=None)
    a = ap.parse_args()
    stempel = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    uit = Path(a.uit) if a.uit else ami.bronmap().parent / "ami_resultaten" / f"{a.stap}_{stempel}"
    if a.stap == "ijking":
        ijking_draai(uit)
    else:
        grenzen_vastgesteld()
        raise SystemExit("validatie: nog te bouwen na vaststelling van de grenzen")
    print("resultaten:", uit)


if __name__ == "__main__":
    main()
