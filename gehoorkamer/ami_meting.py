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

from . import ami, ijking, meten, oorzaken
from .antilek import VARIANTEN, TriviasLekmodel
from .bron import Gesprek, Interval, selecteer
from .scenario import Scenario, beweging, standaardopstelling, tafelopstelling
from .simuleer import int16, render

ROOT = Path(__file__).resolve().parent.parent
GRENZEN = ROOT / "gehoorkamer" / "grenzen_ami.json"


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


def _hashes(vergaderingen) -> dict:
    import hashlib
    return {f"{p.parent.name}/{p.name}": hashlib.sha256(p.read_bytes()).hexdigest()
            for m in vergaderingen for p in sorted((ami.bronmap() / "audio" / m).glob("*.wav"))}


ROOSTER = {"breedte_m": (1.0, 1.5), "zitafstand_m": (0.7, 1.1), "rt60_s": (0.3, 0.6), "beweging": (0, 1)}
DASSPELD_M, DASSPELD_SD_M, VERSTERKING_SD_DB, MOND_P = 0.25, 0.05, 1.7, 0.7
V2 = {"afstand_m": 1.6, "rt60_s": 0.3, "dasspeld_m": 0.3, "versterking_sd_db": 1.7}     # keuze ronde 2 (gelijkzijdig)
CATS = ("eigen_alleen", "eigen_door_elkaar", "korte_reacties", "zachte_reacties", "lek_1_ander", "lek_2plus_anderen")
A7_DB, A8_MS = 3.0, 2.0


def _sleutels() -> List[str]:
    import itertools
    return ["|".join(str(x) for x in c) for c in itertools.product(*ROOSTER.values())]


def _bron(m: str):
    lap, hs = ami.audio(m, "Lapel"), ami.audio(m, "Headset")
    n = min(min(len(x) for x in lap.values()), min(len(x) for x in hs.values()))
    lap = {a: x[:n] for a, x in lap.items()}
    hs = {a: x[:n] for a, x in hs.items()}
    duur = n / ami.SR
    w = _bijsnijden(_woorden(m), duur)
    return lap, hs, duur, w


def _zaad(m: str) -> int:
    return 20261221 + sum(map(ord, m))


def opstelling(m: str, sleutel: str, snr: float, rollen, duur: float) -> "Scenario":
    if sleutel == "v2":
        return standaardopstelling(f"{m}_v2", _zaad(m), rollen, V2["afstand_m"], V2["rt60_s"], snr,
                                   dasspeld_m=V2["dasspeld_m"], versterking_sd_db=V2["versterking_sd_db"])
    b, z, rt, bw = sleutel.split("|")
    sc = tafelopstelling(f"{m}_{sleutel}", _zaad(m), rollen, float(b), float(z), float(rt), snr, DASSPELD_M,
                         DASSPELD_SD_M, VERSTERKING_SD_DB, MOND_P)
    return beweging(sc, duur) if int(bw) else sc


def antilek_samenvatting(al: dict) -> dict:
    """Gemiddelde over de sprekers per categorie, in %."""
    uit = {}
    for c in CATS:
        v = []
        for x in al.values():
            d = x[c]
            y = d.get("weg") if "weg" in d else d.get("gemiddeld_weg")
            if y is not None:
                v.append(y)
        uit[c] = round(100 * float(np.mean(v)), 2) if v else None
    return uit


def _pakken(maskers: Dict[str, np.ndarray]) -> dict:
    return {k: np.packbits(np.asarray(v, bool)) for k, v in maskers.items()} | {
        f"_n_{k}": np.array([len(v)]) for k, v in maskers.items()}


def laad_maskers(pad: Path) -> Dict[str, np.ndarray]:
    d = np.load(pad)
    return {k: np.unpackbits(d[k])[: int(d[f"_n_{k}"][0])].astype(bool) for k in d.files if not k.startswith("_n_")}


def echte_maskers(m: str, uit: Path, varianten=("trivias", "streng", "mild"),
                  map_naam: str = "echt") -> Dict[str, Dict[str, Dict[str, np.ndarray]]]:
    """{soort: {variant: {agent: masker}}} op de echte dasspelden en headsets; bewaard in uit/echt/<m>/ (laden als
    ze er al zijn). Ook de invoer voor de ASR-meting op echte spraak."""
    map_ = uit / map_naam / m
    map_.mkdir(parents=True, exist_ok=True)
    lap, hs, _, _ = _bron(m)
    res = {}
    for soort, audio in (("Lapel", lap), ("Headset", hs)):
        res[soort] = {}
        for v in varianten:
            p = map_ / f"masker_{soort}_{v}.npz"
            if not p.exists():
                np.savez_compressed(p, **_pakken(VARIANTEN[v]().maskers(audio, ami.SR)))
            res[soort][v] = laad_maskers(p)
    return res


def _maskers_los(a):
    m, uit = a
    echte_maskers(m, Path(uit))
    return m


VALIDATIE_VARIANTEN = ("trivias", "streng", "grens", "tol")


def _maskers_val_los(a):
    """Productverbetering 1: maskers op de validatievergaderingen + de lekwinsten die het huidige model schat
    (voor G2b: welke kanalen een paar tussen -7 en -4 dB ontvangen)."""
    m, uit = a
    echte_maskers(m, Path(uit), VALIDATIE_VARIANTEN, "validatie")
    p = Path(uit) / "validatie" / m / "lekwinsten.json"
    if not p.exists():
        lap, hs, _, _ = _bron(m)
        p.write_text(json.dumps({s: oorzaken.modelwinsten(TriviasLekmodel(), a_) for s, a_ in
                                 (("Lapel", lap), ("Headset", hs))}, indent=1), encoding="utf-8")
    return m


def maskers_validatie_draai(uit: Path) -> None:
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(max_workers=len(ami.VALIDATIE)) as ex:
        for m in ex.map(_maskers_val_los, [(m, str(uit)) for m in ami.VALIDATIE]):
            print("maskers validatie klaar", m, flush=True)


def maskers_echt_draai(uit: Path) -> None:
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(max_workers=len(ami.IJKING)) as ex:
        for m in ex.map(_maskers_los, [(m, str(uit)) for m in ami.IJKING]):
            print("maskers klaar", m, flush=True)


def ijk_echt(m: str, uit: Path) -> dict:
    t0 = time.time()
    lap, hs, duur, w = _bron(m)
    res = {"vergadering": m, "duur_s": round(duur, 1),
           "deelnemers": {a: s.persoon for a, s in ami.sprekers(m).items()}}
    res["overspraak_dasspeld"] = ijking.overspraak(lap, w)
    res["overspraak_headset"] = ijking.overspraak(hs, w)
    mk = echte_maskers(m, uit)["Lapel"]
    res["antilek_echt"] = {v: ijking.antilek_echt(lap, w, mk[v]) for v in mk}
    res["antilek_echt_samenvatting"] = {v: antilek_samenvatting(x) for v, x in res["antilek_echt"].items()}
    res["oorzaken"] = oorzaken.diagnose(TriviasLekmodel(), lap, w, res["overspraak_dasspeld"])
    res["echt_mediaan_overspraak_db"] = round(float(np.median(_gepoold(res["overspraak_dasspeld"]))), 2)
    res["echt_sd_paren_db"] = round(float(np.std(_gepoold(res["overspraak_dasspeld"]), ddof=1)), 2)
    res["echt_vertraging_ms"] = _vertraging(res["overspraak_dasspeld"])
    res["echt_eigen_snr_db"] = round(float(np.median([s["mediaan"] for s in res["overspraak_dasspeld"]["eigen_snr_db"].values()
                                                       if s.get("n")])), 1)
    res["bruikbaarheid"] = virtueel_gesprek(m, hs, w, duur).bruikbaarheid
    res["rekentijd_s"] = round(time.time() - t0, 1)
    return res


def ijk_sim(m: str, sleutel: str, snr: float, met_oorzaken: bool = False) -> dict:
    """Eén roosterpunt: render zonder voorvallen (zoals de echte vergadering), zelfde schatters als op echt."""
    t0 = time.time()
    _, hs, duur, w = _bron(m)
    sel = virtueel_gesprek(m, hs, w, duur)
    sc = opstelling(m, sleutel, snr, tuple(sorted(hs)), duur)
    r = render(sel, sc, _laad(hs))
    wv = {a: [x for f in r.fragmenten if f.spreker == a for x in (f.woorden or [])] for a in hs}
    mics = {a: r.mengsel[f"mic_{a}"] for a in hs}
    ov = ijking.overspraak(mics, wv)
    lek = TriviasLekmodel()
    al = ijking.antilek_echt(mics, wv, lek.maskers(mics, ami.SR))
    uit = {"mediaan_db": round(float(np.median(_gepoold(ov))), 2),
           "sd_paren_db": round(float(np.std(_gepoold(ov), ddof=1)), 2), "vertraging_ms": _vertraging(ov),
           "paren": {k: v.get("mediaan") for k, v in ov["paren"].items()},
           "antilek": antilek_samenvatting(al), "wijzigingen": len(sc.wijzigingen),
           "scenario_sha256": sc.sha256(), "rekentijd_s": round(time.time() - t0, 1)}
    if met_oorzaken:
        uit["overspraak"] = ov
        uit["oorzaken"] = oorzaken.diagnose(lek, mics, wv, ov)
    return uit


def _ijk_los(a):
    soort, m, sleutel, snr, uit = a
    if soort == "echt":
        return a, ijk_echt(m, Path(uit))
    return a, ijk_sim(m, sleutel, snr, met_oorzaken=(sleutel == "v2"))


def _schrijf_wav(pad: Path, x) -> None:
    import wave
    pad.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(pad), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(ami.SR)
        f.writeframes(int16(x).tobytes())


def simuleer_gekozen(m: str, sleutel: str, snr: float, uit: Path) -> dict:
    """Virtueel gesprek in de gekozen opstelling, mét gecontroleerde overlap. Bewaart voor de ASR-meting: geluid O
    en L per microfoon, maskers per variant, en de waarheid (fragmenten, woorden, zones). Plus de exacte metingen."""
    from dataclasses import asdict
    _, hs, duur, w = _bron(m)
    sel = virtueel_gesprek(m, hs, w, duur)
    sc = opstelling(m, sleutel, snr, tuple(sorted(hs)), duur)
    sc.voorvallen = voorvallen_maken(sel, sc.zaad)
    r = render(sel, sc, _laad(hs))
    map_ = uit / "sim" / m
    res = {"vergadering": m, "sleutel": sleutel, "scenario_sha256": sc.sha256(), "render_sha256": r.sha256,
           "voorvallen": {"kort_antwoord": sum(v.soort == "kort_antwoord" for v in sc.voorvallen),
                          "onderbreking": sum(v.soort == "onderbreking" for v in sc.voorvallen)},
           "bruikbaarheid": sel.bruikbaarheid, "exact": {}}
    for cond in ("O", "L"):
        geluid = r.conditie(cond)
        for mic, x in geluid.items():
            _schrijf_wav(map_ / cond / f"{mic}.wav", x)
        for v in ("trivias", "streng", "mild"):
            mk = VARIANTEN[v]().maskers(geluid, ami.SR)
            np.savez_compressed(map_ / f"masker_{cond}_{v}.npz", **_pakken(mk))
            res["exact"][f"{cond}1_{v}"] = meten.signaal(r, mk, "O1" if cond == "O" else "L1")
    sc.opslaan(map_ / "scenario.json")
    (map_ / "waarheid.json").write_text(json.dumps({
        "eigenaar": r.eigenaar, "mics": r.mics, "fragmenten": [asdict(f) for f in r.fragmenten],
        "verwijderd": [asdict(z) for z in r.verwijderd], "schaal": r.schaal, "render_sha256": r.sha256},
        ensure_ascii=False), encoding="utf-8")
    return res


def _sim_los(a):
    m, sleutel, snr, uit = a
    return simuleer_gekozen(m, sleutel, snr, Path(uit))


def kies(res: dict) -> dict:
    """A7/A8 moeten per vergadering gehaald worden; daarbinnen de kleinste gemiddelde afwijking van het
    anti-lekgedrag (A9, procentpunt). Ter vergelijking ook de keuze op akoestiek alleen."""
    pv, rooster = res["echt"], res["rooster"]
    tab = {}
    for k in rooster:
        d7 = [abs(rooster[k][m]["mediaan_db"] - pv[m]["echt_mediaan_overspraak_db"]) for m in pv]
        d8 = [abs(rooster[k][m]["vertraging_ms"] - pv[m]["echt_vertraging_ms"]) for m in pv]
        d9 = [abs(rooster[k][m]["antilek"][c] - pv[m]["antilek_echt_samenvatting"]["trivias"][c])
              for m in pv for c in CATS
              if rooster[k][m]["antilek"][c] is not None and pv[m]["antilek_echt_samenvatting"]["trivias"][c] is not None]
        tab[k] = {"a7_max_db": round(max(d7), 2), "a7_gem_db": round(float(np.mean(d7)), 2),
                  "a8_max_ms": round(max(d8), 2), "a9_gem_pp": round(float(np.mean(d9)), 2),
                  "a9_max_pp": round(max(d9), 2), "a9_binnen_5": round(float(np.mean([x <= 5 for x in d9])), 3),
                  "a9_binnen_10": round(float(np.mean([x <= 10 for x in d9])), 3),
                  "a7a8_gehaald": max(d7) <= A7_DB and max(d8) <= A8_MS}
    ok = [k for k in tab if k != "v2" and tab[k]["a7a8_gehaald"]] or [k for k in tab if k != "v2"]
    return {"tabel": tab, "gekozen": min(ok, key=lambda k: tab[k]["a9_gem_pp"]),
            "akoestisch_beste": min(ok, key=lambda k: tab[k]["a7_gem_db"]), "a7a8_gehaald": [k for k in ok if tab[k]["a7a8_gehaald"]]}


def ijking_draai(uit: Path, werkers: int = 8) -> dict:
    from concurrent.futures import ProcessPoolExecutor
    uit.mkdir(parents=True, exist_ok=True)
    res = {"tijd": datetime.datetime.now(datetime.timezone.utc).isoformat(), "ronde": 3,
           "antilek": {k: {"naam": f().naam, "versie": f().versie} for k, f in VARIANTEN.items()},
           "rooster_def": ROOSTER, "vast": {"dasspeld_m": DASSPELD_M, "dasspeld_sd_m": DASSPELD_SD_M,
                                            "versterking_sd_db": VERSTERKING_SD_DB, "mond_p": MOND_P},
           "vergaderingen": list(ami.IJKING), "deelnemers_gescheiden": ami.deelnemers_gescheiden(),
           "audio_hashes": _hashes(ami.IJKING), "echt": {}, "rooster": {}}
    with ProcessPoolExecutor(max_workers=werkers) as ex:
        for (_, m, _, _, _), r in ex.map(_ijk_los, [("echt", m, None, None, str(uit)) for m in ami.IJKING]):
            res["echt"][m] = r
            print("echt klaar", m, r["rekentijd_s"], flush=True)
        taken = [("sim", m, k, res["echt"][m]["echt_eigen_snr_db"], str(uit)) for k in _sleutels() + ["v2"] for m in ami.IJKING]
        for (_, m, k, _, _), r in ex.map(_ijk_los, taken):
            res["rooster"].setdefault(k, {})[m] = r
            print("rooster", k, m, r["rekentijd_s"], flush=True)
    res["keuze"] = kies(res)
    print("gekozen", res["keuze"]["gekozen"], res["keuze"]["tabel"][res["keuze"]["gekozen"]], flush=True)
    (uit / "resultaten.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    g = res["keuze"]["gekozen"]
    with ProcessPoolExecutor(max_workers=len(ami.IJKING)) as ex:
        res["simulatie_gekozen"] = {r["vergadering"]: r for r in ex.map(
            _sim_los, [(m, g, res["echt"][m]["echt_eigen_snr_db"], str(uit)) for m in ami.IJKING])}
    print("simulatie gekozen klaar", flush=True)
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
    open_ = [k for k, c in d.get("criteria", {}).items() if c.get("status") != "vastgesteld"]
    if open_ or not d.get("criteria"):
        raise SystemExit(f"grenzen nog niet allemaal vastgesteld: {open_ or 'geen criteria'}")
    d["commit"] = g("log", "-1", "--format=%H", "--", rel).stdout.strip()
    return d


def _val_los(a):
    soort, m, sleutel, snr, uit = a
    if soort == "echt":
        return a, ijk_echt(m, Path(uit))
    return a, ijk_sim(m, sleutel, snr)


def toets(echt: dict, sim: dict, grenzen: dict) -> dict:
    """Per vergadering A7, A8, A9 tegen de vastgestelde grenzen, plus de afwijking per categorie."""
    c = grenzen["criteria"]
    d7 = abs(sim["mediaan_db"] - echt["echt_mediaan_overspraak_db"])
    d8 = abs(sim["vertraging_ms"] - echt["echt_vertraging_ms"])
    per_cat = {}
    for k in CATS:
        e, s_ = echt["antilek_echt_samenvatting"]["trivias"][k], sim["antilek"][k]
        per_cat[k] = None if e is None or s_ is None else {"echt": e, "sim": s_, "afwijking_pp": round(abs(s_ - e), 2)}
    d9v = [x["afwijking_pp"] for x in per_cat.values() if x]
    d9 = float(np.mean(d9v)) if d9v else None
    return {"A7_db": round(d7, 2), "A7_gehaald": d7 <= c["A7"]["grens"],
            "A8_ms": round(d8, 2), "A8_gehaald": d8 <= c["A8"]["grens"],
            "A9_gem_pp": None if d9 is None else round(d9, 2),
            "A9_gehaald": d9 is not None and d9 <= c["A9"]["grens"],
            "A9_streefwaarde_gehaald": d9 is not None and d9 <= c["A9"]["streefwaarde"],
            "A9_categorieen_gemeten": len(d9v), "per_categorie": per_cat}


def validatie_draai(uit: Path, werkers: int = 4) -> dict:
    """Eenmalig, met de bevroren opstelling en de vastgestelde grenzen uit grenzen_ami.json. Geen keuzes meer:
    alleen meten en toetsen op de onafhankelijke vergaderingen."""
    from concurrent.futures import ProcessPoolExecutor
    grenzen = grenzen_vastgesteld()
    bv = grenzen["bevroren_opstelling"]
    vast = {"dasspeld_m": DASSPELD_M, "dasspeld_sd_m": DASSPELD_SD_M, "versterking_sd_db": VERSTERKING_SD_DB, "mond_p": MOND_P}
    if any(abs(bv[k] - v) > 1e-9 for k, v in vast.items()):
        raise SystemExit(f"code wijkt af van de bevroren opstelling: {bv} tegen {vast}")
    overlap = set(ami.VALIDATIE) & set(ami.IJKING)
    if overlap or not ami.deelnemers_gescheiden():
        raise SystemExit(f"validatie niet onafhankelijk van de ijking: {overlap or 'zelfde deelnemers'}")
    uit.mkdir(parents=True, exist_ok=True)
    res = {"tijd": datetime.datetime.now(datetime.timezone.utc).isoformat(), "grenzen": grenzen,
           "antilek": {k: {"naam": f().naam, "versie": f().versie} for k, f in VARIANTEN.items()},
           "vergaderingen": list(ami.VALIDATIE), "audio_hashes": _hashes(ami.VALIDATIE), "echt": {}, "sim": {}}
    with ProcessPoolExecutor(max_workers=werkers) as ex:
        for (_, m, _, _, _), r in ex.map(_val_los, [("echt", m, None, None, str(uit)) for m in ami.VALIDATIE]):
            res["echt"][m] = r
            print("echt klaar", m, r["rekentijd_s"], flush=True)
        taken = [("sim", m, bv["sleutel"], res["echt"][m]["echt_eigen_snr_db"], str(uit)) for m in ami.VALIDATIE]
        for (_, m, _, _, _), r in ex.map(_val_los, taken):
            res["sim"][m] = r
            print("sim klaar", m, r["rekentijd_s"], flush=True)
    res["toets"] = {m: toets(res["echt"][m], res["sim"][m], grenzen) for m in ami.VALIDATIE}
    t = res["toets"].values()
    res["oordeel"] = {k: all(x[f"{k}_gehaald"] for x in t) for k in ("A7", "A8", "A9")}
    res["oordeel"]["A9_streefwaarde"] = all(x["A9_streefwaarde_gehaald"] for x in t)
    print("oordeel", res["oordeel"], flush=True)
    (uit / "validatie.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stap", choices=["maskers", "maskers-validatie", "ijking", "validatie"])
    ap.add_argument("--uit", default=None)
    ap.add_argument("--werkers", type=int, default=8)
    a = ap.parse_args()
    stempel = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    uit = Path(a.uit) if a.uit else ami.bronmap().parent / "ami_resultaten" / f"{a.stap}_{stempel}"
    if a.stap == "maskers":
        maskers_echt_draai(uit)
    elif a.stap == "maskers-validatie":
        maskers_validatie_draai(uit)
    elif a.stap == "ijking":
        ijking_draai(uit, a.werkers)
    else:
        validatie_draai(uit, a.werkers)
    print("resultaten:", uit)


if __name__ == "__main__":
    main()
