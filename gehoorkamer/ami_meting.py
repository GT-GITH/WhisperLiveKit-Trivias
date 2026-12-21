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
AFSTANDEN = (0.6, 0.9, 1.2, 1.6, 2.0)
NAGALM = (0.3, 0.6)
DASSPELD = (0.15, 0.3)


def _woorden(m) -> Dict[str, list]:
    return {a: s.woorden for a, s in ami.sprekers(m).items()}


def _bijsnijden(woorden: Dict[str, list], duur_s: float) -> Dict[str, list]:
    return {a: [w for w in ws if w[1] <= duur_s] for a, ws in woorden.items()}


def virtueel_gesprek(m: str, headsets: Dict[str, np.ndarray], woorden: Dict[str, list], duur_s: float):
    """Intervallen per woord gezuiverd: een woord is 'vuil' als een ander binnen ±MARGE_S spreekt. Opeenvolgende
    woorden met dezelfde status (gat < 0,5 s) vormen één interval; vuile intervallen verwijdert bron.selecteer
    als verwijderde overlap. Zo valt alleen weg wat echt met een ander samenvalt, niet de hele beurt."""
    marge = ijking.MARGE_S
    alle = [(s, e, a) for a, ws in woorden.items() for s, e, _ in ws]
    alle.sort()
    starts = np.array([x[0] for x in alle])
    iv = []
    for a, ws in woorden.items():
        runs = []
        for s, e, w in sorted(ws):
            lo = np.searchsorted(starts, s - marge - 5.0)
            vuil = any(b != a and x < e + marge and s - marge < y for x, y, b in alle[lo:np.searchsorted(starts, e + marge)])
            if runs and runs[-1][0] == vuil and s - runs[-1][2] < 0.5:
                runs[-1][2] = e
                runs[-1][3].append((s, e, w))
            else:
                runs.append([vuil, s, e, [(s, e, w)]])
        for vuil, s, e, wl in runs:
            iv.append(Interval(a, s, e, " ".join(w for _, _, w in wl), [(x, y, w) for x, y, w in wl]))
    g = Gesprek(m, "en", "spontaan", "zuiver_volgens_annotatie", {a: f"{m}.Headset-{a}" for a in headsets}, iv,
                duur_s, sprekers_extra=())
    return selecteer(g, min_duur_s=0.1, met_hash=False)      # korte reacties ("yeah") horen erbij


def _laad(headsets):
    return lambda bestand: headsets[bestand.rsplit("-", 1)[1]]


def _gepoold(ov: dict) -> List[float]:
    return [p["mediaan"] for p in ov["paren"].values() if p.get("n")]


def _vertraging(ov: dict) -> float:
    v = [p["vertraging_ms"]["mediaan"] for p in ov["paren"].values() if p.get("vertraging_ms", {}).get("n")]
    return round(float(np.median(v)), 2) if v else float("nan")


def voorvallen_maken(sel, zaad: int, n_kort: int = 25, n_onderbreking: int = 15):
    """Gecontroleerde overlap (laag V): korte reacties (≤ 1 s) van de een midden in een lange beurt (≥ 3 s) van
    een ander, en onderbrekingen (een volgende beurt van een ander 0,3–0,8 s eerder laten beginnen). Nooit over
    eigen spraak van dezelfde spreker heen."""
    from .scenario import Voorval
    rng = np.random.default_rng(zaad)
    fr = sel.fragmenten
    bezet = {s: [(f.begin_s, f.eind_s) for f in fr if f.spreker == s] for s in {f.spreker for f in fr}}
    vrij = lambda s, a, b: all(b + 0.2 <= x or y + 0.2 <= a for x, y in bezet[s])
    kort = [f for f in fr if f.eind_s - f.begin_s <= 1.0]
    lang = [f for f in fr if f.eind_s - f.begin_s >= 3.0]
    uit, gebruikt = [], set()
    for _ in range(n_kort * 20):
        if sum(v.soort == "kort_antwoord" for v in uit) >= n_kort or not kort or not lang:
            break
        x, y = kort[rng.integers(len(kort))], lang[rng.integers(len(lang))]
        d = x.eind_s - x.begin_s
        if x.spreker == y.spreker or y.eind_s - y.begin_s < d + 1.6:
            continue
        t = round(float(rng.uniform(y.begin_s + 0.8, y.eind_s - 0.8 - d)), 3)
        if vrij(x.spreker, t, t + d):
            uit.append(Voorval("kort_antwoord", x.id, tijd_s=t))
            bezet[x.spreker].append((t, t + d))
    volg = sorted(fr, key=lambda f: f.begin_s)
    for a, b in zip(volg, volg[1:]):
        if sum(v.soort == "onderbreking" for v in uit) >= n_onderbreking:
            break
        if a.spreker == b.spreker or b.id in gebruikt or not (0 <= b.begin_s - a.eind_s < 1.0) or a.eind_s - a.begin_s < 1.5:
            continue
        e = float(rng.uniform(300, 800))
        nb, ne = b.begin_s - e / 1000, b.eind_s - e / 1000
        bezet[b.spreker].remove((b.begin_s, b.eind_s))
        if nb > 0 and vrij(b.spreker, nb, ne) and rng.random() < 0.5:
            uit.append(Voorval("onderbreking", b.id, eerder_ms=round(e, 1)))
            bezet[b.spreker].append((nb, ne))
            gebruikt.add(b.id)
        else:
            bezet[b.spreker].append((b.begin_s, b.eind_s))
    return uit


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
    uit["echt_sd_paren_db"] = round(float(np.std(_gepoold(uit["overspraak_dasspeld"]), ddof=1)), 2)
    uit["echt_vertraging_ms"] = _vertraging(uit["overspraak_dasspeld"])
    uit["echt_eigen_snr_db"] = round(float(snr), 1)
    sim = {}
    if rooster:
        for afst in AFSTANDEN:
          for rt in NAGALM:
            for ds in DASSPELD:
                sc = standaardopstelling(f"{m}_{afst}_{rt}_{ds}", rollen=tuple(sorted(hs)), afstand_m=afst, rt60_s=rt,
                                         snr_db=float(snr), dasspeld_m=ds)
                r = render(sel, sc, _laad(hs))
                wv = {a: [x for f in r.fragmenten if f.spreker == a for x in (f.woorden or [])] for a in hs}
                ov = ijking.overspraak({a: r.mengsel[f"mic_{a}"] for a in hs}, wv)
                sim[f"{afst}|{rt}|{ds}"] = {"mediaan_db": round(float(np.median(_gepoold(ov))), 2),
                                           "sd_paren_db": round(float(np.std(_gepoold(ov), ddof=1)), 2),
                                           "vertraging_ms": _vertraging(ov),
                                           "paren": {k: v.get("mediaan") for k, v in ov["paren"].items()}}
    uit["simulatie_rooster"] = sim
    uit["rekentijd_s"] = round(time.time() - t0, 1)
    return uit


def simuleer_gekozen(m: str, afst: float, rt: float, lek: TriviasLekmodel, ds: float = 0.2,
                     sd_db: float = 0.0) -> dict:
    lap, hs = ami.audio(m, "Lapel"), ami.audio(m, "Headset")
    n = min(min(len(x) for x in lap.values()), min(len(x) for x in hs.values()))
    hs = {a: x[:n] for a, x in hs.items()}
    duur = n / ami.SR
    w = _bijsnijden(_woorden(m), duur)
    sel = virtueel_gesprek(m, hs, w, duur)
    snr = np.median([s["mediaan"] for s in ijking.overspraak({a: x[:n] for a, x in lap.items()}, w,
                                                              met_vertraging=False)["eigen_snr_db"].values() if s.get("n")])
    sc = standaardopstelling(f"{m}_gekozen", rollen=tuple(sorted(hs)), afstand_m=afst, rt60_s=rt, snr_db=float(snr),
                             dasspeld_m=ds, versterking_sd_db=sd_db, zaad=20261221 + sum(map(ord, m)))
    sc.voorvallen = voorvallen_maken(sel, sc.zaad)
    r = render(sel, sc, _laad(hs))
    wv = {a: [x for f in r.fragmenten if f.spreker == a for x in (f.woorden or [])] for a in hs}
    mics = {a: r.mengsel[f"mic_{a}"] for a in hs}
    ov = ijking.overspraak(mics, wv)
    mk = lek.maskers(mics, ami.SR)
    mk_mic = {f"mic_{a}": mk[a] for a in hs}
    o = r.conditie("O")
    mk_o = lek.maskers({a: o[f"mic_{a}"] for a in hs}, ami.SR)
    return {"vergadering": m, "afstand_m": afst, "rt60_s": rt, "dasspeld_m": ds, "versterking_sd_db": sd_db,
            "versterkingen_db": {k: v.versterking_db for k, v in sc.microfoons.items()},
            "voorvallen": {"kort_antwoord": sum(v.soort == "kort_antwoord" for v in sc.voorvallen),
                           "onderbreking": sum(v.soort == "onderbreking" for v in sc.voorvallen)},
            "snr_db": round(float(snr), 1),
            "scenario_sha256": sc.sha256(), "render_sha256": r.sha256,
            "overspraak": ov,
            "antilek_schatter": ijking.antilek_echt(mics, wv, mk),            # zelfde meetlat als op echt
            "antilek_exact_L1": meten.signaal(r, mk_mic, "L1"),
            "antilek_exact_O1": meten.signaal(r, {f"mic_{a}": mk_o[a] for a in hs}, "O1"),
            "bruikbaarheid": sel.bruikbaarheid}


def _ijk_los(m):
    return ijk_vergadering(m, TriviasLekmodel())


def _sim_los(a):
    m, afst, rt, ds, sd = a
    return simuleer_gekozen(m, afst, rt, TriviasLekmodel(), ds, sd)


def _hashes(vergaderingen) -> dict:
    import hashlib
    return {f"{p.parent.name}/{p.name}": hashlib.sha256(p.read_bytes()).hexdigest()
            for m in vergaderingen for p in sorted((ami.bronmap() / "audio" / m).glob("*.wav"))}


def ijking_draai(uit: Path) -> dict:
    lek = TriviasLekmodel()
    res = {"tijd": datetime.datetime.now(datetime.timezone.utc).isoformat(), "antilek": {"naam": lek.naam, "versie": lek.versie},
           "vergaderingen": list(ami.IJKING), "deelnemers_gescheiden": ami.deelnemers_gescheiden(),
           "audio_hashes": _hashes(ami.IJKING), "per_vergadering": {}}
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(max_workers=len(ami.IJKING)) as ex:
        for m, r in zip(ami.IJKING, ex.map(_ijk_los, ami.IJKING)):
            print("ijking klaar", m, r["rekentijd_s"], flush=True)
            res["per_vergadering"][m] = r
    # keuze: vertraging moet kloppen (gemiddeld binnen 1 ms), dan de kleinste afwijking van de mediaan overspraak
    pv = res["per_vergadering"]
    fout, vfout = {}, {}
    for k in next(iter(pv.values()))["simulatie_rooster"]:
        fout[k] = float(np.mean([abs(v["simulatie_rooster"][k]["mediaan_db"] - v["echt_mediaan_overspraak_db"]) for v in pv.values()]))
        vfout[k] = float(np.mean([abs(v["simulatie_rooster"][k]["vertraging_ms"] - v["echt_vertraging_ms"]) for v in pv.values()]))
    kandidaten = [k for k in fout if vfout[k] <= 1.0] or list(fout)
    beste = min(kandidaten, key=lambda k: fout[k] + (0 if vfout[k] <= 1.0 else vfout[k]))
    afst, rt, ds = (float(x) for x in beste.split("|"))
    # spreiding tussen paren: wat de geometrie niet verklaart, komt uit verschillen in versterking per kanaal
    # (lek j->i verschuift met g_i - g_j, dus var neemt toe met 2·sd²)
    extra = [max(0.0, v["echt_sd_paren_db"] ** 2 - v["simulatie_rooster"][beste]["sd_paren_db"] ** 2) / 2 for v in pv.values()]
    sd = round(float(np.sqrt(np.mean(extra))), 2)
    res["rooster_afwijking_db"] = {k: round(v, 2) for k, v in fout.items()}
    res["rooster_afwijking_vertraging_ms"] = {k: round(v, 2) for k, v in vfout.items()}
    res["gekozen"] = {"afstand_m": afst, "rt60_s": rt, "dasspeld_m": ds, "versterking_sd_db": sd,
                      "afwijking_db": round(fout[beste], 2), "afwijking_vertraging_ms": round(vfout[beste], 2)}
    print("gekozen", res["gekozen"], flush=True)
    res["simulatie_gekozen"] = {}
    with ProcessPoolExecutor(max_workers=len(ami.IJKING)) as ex:
        for m, r in zip(ami.IJKING, ex.map(_sim_los, [(m, afst, rt, ds, sd) for m in ami.IJKING])):
            print("simulatie klaar", m, flush=True)
            res["simulatie_gekozen"][m] = r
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
