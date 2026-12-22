"""Analyse van de ASR-meting (gehoorkamer.asr_meting): wat doet onze verwerking met de herkende tekst?

    python -m gehoorkamer.asr_analyse MAP        # MAP = uitvoer van de pod (hyp/, echt/, sim/)

Per taak (bron, vergadering, variant, spreker), tegen de woorden van de eigen spreker (AMI-annotatie; bij sim de
fragmenten na voorvallen, zonder de verwijderde-overlapzones):
- woordfouten: goed / vervangen / weggevallen / ingevoegd, in blokken van 30 s uitgelijnd; WER;
- toewijzing: herkende woorden die niet bij de eigen spreker horen maar wel bij een ander die binnen ±0,5 s
  hetzelfde woord zei (= overspraak in de tekst, verkeerde spreker);
- korte reacties (≤ 2 woorden, eigen stuk met gaten < 0,5 s): herkend / deels / anders / weg, of er tegelijk een
  ander sprak, hoeveel het masker ervan dempte (0, ≤ 30 %, 30–90 %, > 90 %), en ja/nee-betekenis;
- gemiste uitingen: eigen stukken van ≥ 3 woorden waarvan niets herkend is.
Overgangen tussen varianten per korte reactie (bv. D-L3-geen → D-L3): wat verdwijnt of verandert door de
anti-lek, en wat er juist bij komt. Alles twee keer: alle tekst en alleen automatisch geaccepteerde tekst (modus-sleutel "bevestigd" blijft
voor de vergelijkbaarheid met afgesloten metingen; het is GEEN menselijke bevestiging). Uitvoer: analyse.json +
korte_reacties_<modus>.csv (bevat corpustekst: buiten git).
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

from benchmark import normaliseer as N
from benchmark.score import _uitlijn

from . import ami
from .ami_meting import _bijsnijden, _woorden, laad_maskers

TAAL = "en"
BLOK_S = 30.0
JA = {"yeah", "yes", "yep", "yup", "okay", "ok", "right", "sure", "mm-hmm", "mmhmm", "mhm", "uh-huh", "uhhuh",
      "alright", "exactly", "true", "correct"}
NEE = {"no", "nope", "not", "nah", "never"}
VERGELIJK = {"echt": [("D-L3-geen", "D-L3"), ("D-L2", "D-L3-geen"), ("H-L3-geen", "H-L3"), ("D-L3-geen", "D-L3-streng"),
                      ("D-L3-geen", "D-L3-mild")],
             "sim": [("O", "O1"), ("L0", "L1"), ("O", "L0"), ("L0", "L1-streng"), ("L0", "L1-mild")],
             "validatie": [("D-L3", "D-L3-streng"), ("D-L3", "D-L3-grens"), ("D-L3", "D-L3-tol"), ("D-L3-geen", "D-L3"), ("D-L3-geen", "D-L3-streng"),
                           ("H-L3", "H-L3-streng"), ("H-L3", "H-L3-grens"), ("H-L3", "H-L3-tol"), ("H-L3-geen", "H-L3")]}
MASKER_VAN = {"D-L3": "trivias", "D-L3-streng": "streng", "D-L3-mild": "mild", "H-L3": "trivias",
              "O1": "trivias", "L1": "trivias", "L1-streng": "streng", "L1-mild": "mild",
              "D-L3-grens": "grens", "H-L3-streng": "streng", "H-L3-grens": "grens", "D-L3-tol": "tol", "H-L3-tol": "tol"}


def tokens(woorden: List[Tuple[float, float, str]]) -> List[Tuple[float, float, str]]:
    uit = []
    for s, e, w in woorden:
        t = N.woorden(w, TAAL)
        for k, x in enumerate(t):     # tijd over de delen verdelen
            d = (e - s) / max(1, len(t))
            uit.append((s + k * d, s + (k + 1) * d, x))
    return uit


def stukken(tok: List[Tuple[float, float, str]], gat_s: float = 0.5) -> List[list]:
    uit = []
    for s, e, w in sorted(tok):
        if uit and s - uit[-1][1] < gat_s:
            uit[-1][1] = max(uit[-1][1], e)
            uit[-1][2].append(w)
        else:
            uit.append([s, e, [w]])
    return uit


def _mid(t):
    return (t[0] + t[1]) / 2


class Waarheid:
    """Referentie per spreker als (start, eind, token) + zones om te negeren + per kort stuk extra info."""

    def __init__(self, ref: Dict[str, list], zones: List[Tuple[float, float]], ingevoegd: Dict[Tuple[str, float], str]):
        self.ref, self.zones, self.ingevoegd = ref, zones, ingevoegd

    def buiten_zones(self, tok):
        return [t for t in tok if not any(a <= _mid(t) < b for a, b in self.zones)]


def waarheid_echt(m: str) -> Waarheid:
    w = _woorden(m)
    return Waarheid({a: tokens(x) for a, x in w.items()}, [], {})


def waarheid_sim(map_: Path) -> Waarheid:
    d = json.loads((map_ / "waarheid.json").read_text(encoding="utf-8"))
    ref, ing = defaultdict(list), {}
    for f in d["fragmenten"]:
        tok = tokens([tuple(x) for x in (f["woorden"] or [])]) or tokens([(f["begin_s"], f["eind_s"], f["tekst"])])
        ref[f["spreker"]] += tok
        if f.get("ingevoegd"):
            ing[(f["spreker"], round(f["begin_s"], 2))] = f["ingevoegd"].split("#")[0]
    return Waarheid({a: sorted(v) for a, v in ref.items()}, [(z["begin_s"], z["eind_s"]) for z in d["verwijderd"]], ing)


def hyp_tokens(pad: Path, alleen_bevestigd: bool = False) -> List[Tuple[float, float, str]]:
    """alleen_bevestigd: alleen automatisch geaccepteerde segmenten (geen menselijk oordeel); L2 heeft geen
    automatische keuring en telt dan helemaal."""
    d = json.loads(pad.read_text(encoding="utf-8"))
    ws = [tuple(w) for s in d["segmenten"] if not alleen_bevestigd or s.get("geaccepteerd") is not False
          for w in s.get("woorden", [])]
    return tokens(ws)


def woordfouten(ref, hyp) -> Counter:
    c = Counter()
    if not ref and not hyp:
        return c
    eind = max([e for _, e, _ in ref] + [e for _, e, _ in hyp] + [0])
    for k in range(int(eind // BLOK_S) + 1):
        a, b = k * BLOK_S, (k + 1) * BLOK_S
        r = [t[2] for t in ref if a <= _mid(t) < b]
        h = [t[2] for t in hyp if a <= _mid(t) < b]
        for soort, _, _ in _uitlijn(r, h):
            c[soort] += 1
    return c


def toewijzing(eigen: str, ref: Dict[str, list], hyp, venster: float = 0.5) -> Counter:
    c = Counter()
    idx = {a: (np.array([_mid(t) for t in v]), [t[2] for t in v]) for a, v in ref.items()}

    def zegt(a, t):
        tijd, w = idx[a]
        if not len(tijd):
            return False
        lo, hi = np.searchsorted(tijd, _mid(t) - venster), np.searchsorted(tijd, _mid(t) + venster)
        return t[2] in w[lo:hi]
    for t in hyp:
        if zegt(eigen, t):
            c["eigen"] += 1
        elif any(zegt(b, t) for b in ref if b != eigen):
            c["ander"] += 1
        else:
            c["onbepaald"] += 1
    return c


VERZINSELS = (("thank", "you"), ("thanks", "for", "watching"), ("thank", "you", "for", "watching"), ("bye",),
              ("you",))


def verzinsels(ref_alle: List[tuple], hyp, venster: float = 2.0) -> Counter:
    """Bekende Whisper-verzinsels op stilte ('thank you', 'bye', losse 'you') die niemand binnen ±2 s zei."""
    c = Counter()
    tijden = np.array(sorted(_mid(t) for t in ref_alle))
    woorden = [t[2] for t in sorted(ref_alle, key=_mid)]
    h = [t[2] for t in hyp]
    i = 0
    while i < len(h):
        for patroon in VERZINSELS:
            if tuple(h[i:i + len(patroon)]) == patroon:
                t = _mid(hyp[i])
                lo, hi = np.searchsorted(tijden, t - venster), np.searchsorted(tijden, t + venster)
                if patroon[0] not in woorden[lo:hi]:
                    c[" ".join(patroon)] += 1
                    i += len(patroon) - 1
                break
        i += 1
    return c


def betekenis(ws) -> str:
    s = set(ws)
    if s & NEE:
        return "nee"
    if s & JA:
        return "ja"
    return "overig"


def korte_reacties(eigen: str, w: Waarheid, hyp, masker=None) -> List[dict]:
    uit = []
    anderen = sorted((s, e) for b, v in w.ref.items() if b != eigen for s, e, _ in v)
    starts = np.array([s for s, _ in anderen]) if anderen else np.zeros(0)
    for s, e, ws in stukken(w.ref[eigen]):
        if len(ws) > 2 or any(a <= (s + e) / 2 < b for a, b in w.zones):
            continue
        lo = np.searchsorted(starts, s - 0.3 - 30)
        overlap = any(a < e + 0.3 and s - 0.3 < b for a, b in anderen[lo:np.searchsorted(starts, e + 0.3)])
        h = [t[2] for t in hyp if s - 0.3 <= _mid(t) <= e + 0.3]
        ops = _uitlijn(ws, h)
        goed = sum(o[0] == "goed" for o in ops)
        status = "herkend" if goed == len(ws) else "deels" if goed else "anders" if h else "weg"
        r = {"spreker": eigen, "begin": round(s, 2), "eind": round(e, 2), "ref": " ".join(ws), "hyp": " ".join(h),
             "status": status, "overlap": overlap, "ingevoegd": w.ingevoegd.get((eigen, round(s, 2)), ""),
             "betekenis_ref": betekenis(ws), "betekenis_hyp": betekenis(h) if h else "weg"}
        if masker is not None:
            a, b = int(s * 16000), int(e * 16000)
            r["gedempt"] = round(float((~masker[a:b]).mean()), 3) if b > a else 0.0
        uit.append(r)
    return uit


def demping_klasse(x) -> str:
    if x is None:
        return "-"
    return "geen" if x == 0 else "deels (≤30%)" if x <= 0.3 else "grotendeels (30-90%)" if x <= 0.9 else "volledig (>90%)"


def gemiste_uitingen(eigen: str, w: Waarheid, hyp) -> Tuple[int, int]:
    n = gemist = 0
    for s, e, ws in stukken(w.ref[eigen]):
        if len(ws) < 3 or any(a <= (s + e) / 2 < b for a, b in w.zones):
            continue
        n += 1
        h = [t[2] for t in hyp if s - 0.3 <= _mid(t) <= e + 0.3]
        if not any(o[0] == "goed" for o in _uitlijn(ws, h)):
            gemist += 1
    return n, gemist


RICHTING_MATEN = ("wer", "weggevallen_pct", "ingevoegd_pct", "woorden_ander", "uitingen_gemist", "kort_herkend", "kort_weg",
                  "verzinsels")
# (echt, sim): echte dasspeldvariant tegenover dezelfde variant in de simulatie
RICHTING_PAREN = (("D-L3-geen", "L0"), ("D-L3", "L1"), ("D-L3-streng", "L1-streng"), ("D-L3-mild", "L1-mild"))


def richting(sv: dict) -> dict:
    """Voorspelt de simulatie de richting van verschillen tussen varianten? Voor elk paar varianten (a, b) en elke
    maat: teken van (b − a) echt tegenover simulatie. Gelijk = de simulatie wijst dezelfde kant op."""
    paren = [(i, j) for i in range(len(RICHTING_PAREN)) for j in range(len(RICHTING_PAREN)) if i < j]
    rijen, eens, totaal = [], 0, 0
    for i, j in paren:
        (ea, sa), (eb, sb) = RICHTING_PAREN[i], RICHTING_PAREN[j]
        if not all(f"echt/{x}" in sv for x in (ea, eb)) or not all(f"sim/{x}" in sv for x in (sa, sb)):
            continue
        for m in RICHTING_MATEN:
            de = sv[f"echt/{eb}"][m] - sv[f"echt/{ea}"][m]
            ds = sv[f"sim/{sb}"][m] - sv[f"sim/{sa}"][m]
            gelijk = bool(np.sign(de) == np.sign(ds))
            eens += gelijk
            totaal += 1
            rijen.append({"van": ea, "naar": eb, "maat": m, "echt": round(de, 2), "sim": round(ds, 2), "zelfde_richting": gelijk})
    return {"rijen": rijen, "zelfde_richting": eens, "totaal": totaal}


def analyseer(map_: Path) -> dict:
    """Twee keer: alle herkende tekst (zoals hij in het transcript staat) en alleen de automatisch
    geaccepteerde tekst (sleutel "bevestigd", historisch; geen menselijke bevestiging)."""
    res = {m: analyseer_modus(map_, m == "bevestigd") for m in ("alle", "bevestigd")}
    for x in res.values():
        x["richting"] = richting(x["samenvatting"])
    (map_ / "analyse.json").write_text(json.dumps(res, indent=1, ensure_ascii=False, default=dict), encoding="utf-8")
    return res


def analyseer_modus(map_: Path, alleen_bevestigd: bool) -> dict:
    res = {"taken": {}, "samenvatting": {}, "overgangen": {}}
    rijen_csv = []
    waarheden, maskers = {}, {}
    kort_per = {}
    for pad in sorted((map_ / "hyp").glob("*/*/*/*.json")):
        bron, m, naam, a = pad.parts[-4], pad.parts[-3], pad.parts[-2], pad.stem
        if (bron, m) not in waarheden:
            waarheden[(bron, m)] = waarheid_sim(map_ / "sim" / m) if bron == "sim" else waarheid_echt(m)
        w = waarheden[(bron, m)]
        hyp = w.buiten_zones(hyp_tokens(pad, alleen_bevestigd))
        ref = w.buiten_zones(w.ref[a])
        mk = None
        if naam in MASKER_VAN:
            soort = ("O" if naam.startswith("O") else "L") if bron == "sim" else ("Headset" if naam.startswith("H") else "Lapel")
            sleutel = (bron, m, soort, MASKER_VAN[naam])
            if sleutel not in maskers:
                p = map_ / bron / m / f"masker_{soort}_{MASKER_VAN[naam]}.npz"
                maskers[sleutel] = laad_maskers(p) if p.exists() else None
            mm = maskers[sleutel]
            mk = None if mm is None else mm[f"mic_{a}" if bron == "sim" else a]
        wf = woordfouten(ref, hyp)
        tw = toewijzing(a, {b: w.buiten_zones(v) for b, v in w.ref.items()}, hyp)
        kr = korte_reacties(a, w, hyp, mk)
        n_u, gemist = gemiste_uitingen(a, w, hyp)
        vz = verzinsels([t for v in w.ref.values() for t in v], hyp)
        res["taken"][f"{bron}/{m}/{naam}/{a}"] = {"woordfouten": dict(wf), "ref_woorden": len(ref), "toewijzing": dict(tw),
                                                  "uitingen_3plus": n_u, "uitingen_gemist": gemist,
                                                  "kort": Counter(r["status"] for r in kr), "verzinsels": dict(vz)}
        kort_per[(bron, m, naam, a)] = kr
        for r in kr:
            rijen_csv.append({"bron": bron, "vergadering": m, "variant": naam, **r})
    # samenvatting per bron + variant
    agg = defaultdict(Counter)
    for k, v in res["taken"].items():
        bron, m, naam, a = k.split("/")
        c = agg[(bron, naam)]
        for x, y in v["woordfouten"].items():
            c["w_" + x] += y
        c["ref"] += v["ref_woorden"]
        for x, y in v["toewijzing"].items():
            c["t_" + x] += y
        c["uitingen"] += v["uitingen_3plus"]
        c["gemist"] += v["uitingen_gemist"]
        for x, y in v["kort"].items():
            c["k_" + x] += y
        for x, y in v["verzinsels"].items():
            c["verzinsel"] += y
            c["vz_" + x] += y
    for (bron, naam), c in sorted(agg.items()):
        fouten = c["w_sub"] + c["w_del"] + c["w_ins"]
        kort = sum(c[f"k_{s}"] for s in ("herkend", "deels", "anders", "weg"))
        res["samenvatting"][f"{bron}/{naam}"] = {
            "wer": round(100 * fouten / max(c["ref"], 1), 2), "weggevallen_pct": round(100 * c["w_del"] / max(c["ref"], 1), 2),
            "vervangen_pct": round(100 * c["w_sub"] / max(c["ref"], 1), 2), "ingevoegd_pct": round(100 * c["w_ins"] / max(c["ref"], 1), 2),
            "woorden_ander": c["t_ander"], "woorden_eigen": c["t_eigen"], "woorden_onbepaald": c["t_onbepaald"],
            "uitingen_3plus": c["uitingen"], "uitingen_gemist": c["gemist"],
            "kort_totaal": kort, **{f"kort_{s}": c[f"k_{s}"] for s in ("herkend", "deels", "anders", "weg")},
            "verzinsels": c["verzinsel"], "verzinsels_soort": {k[3:]: v for k, v in c.items() if k.startswith("vz_")}}
    # overgangen per korte reactie
    for bron, paren in VERGELIJK.items():
        for x, y in paren:
            tel, lijst = Counter(), []
            tel_demp = defaultdict(Counter)
            for (b, m, naam, a), kr in kort_per.items():
                if b != bron or naam != x or (b, m, y, a) not in kort_per:
                    continue
                for r0, r1 in zip(kr, kort_per[(b, m, y, a)]):
                    sleutel = f"{r0['status']}->{r1['status']}"
                    tel[sleutel] += 1
                    tel_demp[demping_klasse(r1.get("gedempt"))][sleutel] += 1
                    if (r0["betekenis_hyp"] != r1["betekenis_hyp"] and r0["status"] in ("herkend", "deels")
                            and r1["status"] != "weg"):
                        tel["betekenis_anders"] += 1
                    if r0["status"] != r1["status"] or r0["hyp"] != r1["hyp"]:
                        lijst.append({"vergadering": m, "spreker": a, "begin": r0["begin"], "ref": r0["ref"],
                                      "voor": r0["hyp"], "na": r1["hyp"], "status": sleutel, "overlap": r0["overlap"],
                                      "ingevoegd": r0["ingevoegd"], "gedempt": r1.get("gedempt"),
                                      "betekenis": f"{r0['betekenis_hyp']}->{r1['betekenis_hyp']}"})
            res["overgangen"][f"{bron}: {x} -> {y}"] = {"tellingen": dict(tel), "per_demping": {k: dict(v) for k, v in tel_demp.items()},
                                                        "voorbeelden": lijst}
    with open(map_ / f"korte_reacties_{'bevestigd' if alleen_bevestigd else 'alle'}.csv", "w", newline="", encoding="utf-8") as f:
        if rijen_csv:
            wr = csv.DictWriter(f, fieldnames=list(rijen_csv[0]) + (["gedempt"] if "gedempt" not in rijen_csv[0] else []))
            wr.writeheader()
            for r in rijen_csv:
                wr.writerow(r)
    return res


if __name__ == "__main__":
    r = analyseer(Path(sys.argv[1]))
    for modus, x in r.items():
        for k, v in x["samenvatting"].items():
            print(modus, k, v)
