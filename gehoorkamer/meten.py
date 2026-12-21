"""Metingen op een render: exact dankzij de losse onderdelen (geen schatting).

Signaal (zonder ASR), per microfoon en per conditie:
- lek_onderdrukt: aandeel van de lekenergie dat het masker dempt; apart voor momenten waarop de eigen spreker
  stil is (daar hoort alles weg) en waarop hij praat (daar kan lek niet weg zonder eigen spraak te raken);
- eigen_verwijderd: aandeel van de eigen spraakenergie dat het masker dempt;
- eigen_fragmenten_aangetast / eigen_woorden_aangetast: > 30 % van de duur gedempt;
- korte_antwoorden: ingevoegde of korte (≤ 2 woorden) eigen fragmenten, aangetast of niet.
Verwijderde-overlapzones tellen nergens mee (daar is de stilte door ons gemaakt).

Tekst (na ASR), per kanaal:
- toewijzing: herkende woorden die bij de referentie van een andere spreker horen (tekst + tijd);
- betekenis: kandidaten voor betekenisveranderende fouten per soort: ontkenning (weg of erbij), persoon,
  getal, naam (gemarkeerd of hoofdletter midden in de zin), kort antwoord. Automatisch geteld; het oordeel
  of de betekenis echt verandert blijft mensenwerk (beoordelingsblad).
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence

import numpy as np

from benchmark import normaliseer as N
from benchmark.score import ONTKENNING, PERSOON, _uitlijn

from .bron import Fragment, Zone
from .simuleer import Render

AANGETAST = 0.30


def _in_zones(n: int, sr: int, zones: Sequence[Zone]) -> np.ndarray:
    z = np.zeros(n, bool)
    for v in zones:
        z[max(0, int(v.begin_s * sr)):int(v.eind_s * sr)] = True
    return z


def signaal(r: Render, maskers: Dict[str, np.ndarray], conditie: str) -> dict:
    """conditie 'O1' (geen lek in het geluid: alleen schade door de anti-lek zelf) of 'L1' (met lek)."""
    sr, uit = r.sr, {}
    negeer = _in_zones(len(next(iter(r.eigen.values()))), sr, r.verwijderd)
    for m in r.mics:
        k = np.asarray(maskers[m], bool)
        weg = ~k & ~negeer
        eig = r.eigen[m].astype(np.float64) ** 2
        own = r.actief[r.eigenaar[m]]
        res = {"eigen_verwijderd": float(eig[weg].sum() / max(eig[~negeer].sum(), 1e-12))}
        ander = np.zeros(len(k), bool)
        for s_, a_ in r.actief.items():
            if s_ != r.eigenaar[m]:
                ander |= a_
        for naam, sel in (("eigen_verwijderd_alleen", own & ~ander & ~negeer), ("eigen_verwijderd_door_elkaar", own & ander & ~negeer)):
            res[naam] = float(eig[weg & sel].sum() / eig[sel].sum()) if eig[sel].sum() > 0 else None
        if conditie != "O1":
            lk = sum((v.astype(np.float64) ** 2 for v in r.lek[m].values()), np.zeros(len(k)))
            stil, praat = ~own & ~negeer, own & ~negeer
            res["lek_onderdrukt"] = float(lk[weg].sum() / max(lk[~negeer].sum(), 1e-12))
            res["lek_onderdrukt_eigen_stil"] = float(lk[weg & stil].sum() / max(lk[stil].sum(), 1e-12))
            res["lek_onderdrukt_eigen_praat"] = float(lk[weg & praat].sum() / max(lk[praat].sum(), 1e-12))
            res["lek_per_spreker"] = {s: float((v.astype(np.float64) ** 2)[weg].sum() /
                                               max((v.astype(np.float64) ** 2)[~negeer].sum(), 1e-12))
                                      for s, v in r.lek[m].items()}
        eigen_f = [f for f in r.fragmenten if f.spreker == r.eigenaar[m]]
        aangetast, woorden_tot, woorden_aan, kort = [], 0, 0, []
        for f in eigen_f:
            a, b = int(f.begin_s * sr), int(f.eind_s * sr)
            act = own[a:b]
            fr = float((~k[a:b] & act).sum() / max(act.sum(), 1))
            if fr > AANGETAST:
                aangetast.append(f.id)
            for wa, wb, _ in (f.woorden or []):
                x, y = int(wa * sr), int(wb * sr)
                woorden_tot += 1
                woorden_aan += float((~k[x:y]).mean() if y > x else 0) > AANGETAST
            if f.ingevoegd and f.ingevoegd.startswith("kort_antwoord") or len(f.tekst.split()) <= 2:
                kort.append({"fragment": f.id, "ingevoegd": f.ingevoegd, "gedempt_aandeel": round(fr, 3),
                             "aangetast": fr > AANGETAST})
        res.update({"eigen_fragmenten": len(eigen_f), "eigen_fragmenten_aangetast": len(aangetast),
                    "aangetaste_fragmenten": aangetast,
                    "eigen_woorden": woorden_tot or None, "eigen_woorden_aangetast": woorden_aan if woorden_tot else None,
                    "korte_antwoorden": len(kort), "korte_antwoorden_aangetast": sum(x["aangetast"] for x in kort),
                    "korte_antwoorden_lijst": kort})
        uit[m] = res
    return uit


# --------------------------------------------------------------------------- tekst
def _woorden(t: str, taal: str) -> List[str]:
    return N.woorden(t, taal)


def toewijzing(r: Render, hyp: Dict[str, List[dict]], taal: str, venster_s: float = 1.0) -> dict:
    """Per kanaal: hoeveel herkende woorden horen bij een andere spreker dan de eigenaar.
    Een segment hoort bij de spreker wiens referentietekst in [start − 1 s, eind + 1 s] er het meest mee
    gemeen heeft (woorden, uitgelijnd). Bij gelijkspel of geen overeenkomst: 'onbepaald'."""
    uit = {}
    for m in r.mics:
        eig, tellen = r.eigenaar[m], {"eigen": 0, "ander": 0, "onbepaald": 0, "per_ander": {}}
        for s in hyp.get(m, []):
            h = _woorden(s["text"], taal)
            if not h:
                continue
            best, score = {}, {}
            for f in r.fragmenten:
                if f.begin_s < s["end"] + venster_s and s["start"] - venster_s < f.eind_s:
                    best.setdefault(f.spreker, []).extend(_woorden(f.tekst, taal))
            for sp, ref in best.items():
                score[sp] = sum(1 for soort, _, _ in _uitlijn(ref, h) if soort == "goed")
            if not score or max(score.values()) == 0:
                tellen["onbepaald"] += len(h)
                continue
            top = max(score.values())
            winnaars = [sp for sp, v in score.items() if v == top]
            if len(winnaars) > 1:
                tellen["onbepaald"] += len(h)
            elif winnaars[0] == eig:
                tellen["eigen"] += len(h)
            else:
                tellen["ander"] += len(h)
                tellen["per_ander"][winnaars[0]] = tellen["per_ander"].get(winnaars[0], 0) + len(h)
        totaal = tellen["eigen"] + tellen["ander"] + tellen["onbepaald"]
        tellen["aandeel_ander"] = round(tellen["ander"] / totaal, 4) if totaal else None
        uit[m] = tellen
    return uit


_GETAL = re.compile(r"^\d+([.,]\d+)?$")


def betekenis(r: Render, hyp: Dict[str, List[dict]], taal: str, namen: Optional[Dict[str, List[str]]] = None) -> dict:
    """Kandidaten voor betekenisveranderende fouten, per kanaal, per soort. namen: {fragment_id: [naam, ...]}
    uit gemarkeerde referenties; anders: woorden met hoofdletter die niet aan het begin van een zin staan."""
    uit = {}
    ontk, pers = ONTKENNING.get(taal, set()), PERSOON.get(taal, set())
    for m in r.mics:
        tel = {k: {"in_referentie": 0, "fout": 0} for k in ("ontkenning", "persoon", "getal", "naam", "kort_antwoord")}
        tel["ontkenning_erbij"] = 0
        voorbeelden = []
        for f in (f for f in r.fragmenten if f.spreker == r.eigenaar[m]):
            segs = [s for s in hyp.get(m, []) if f.begin_s - 0.5 <= (s["start"] + s["end"]) / 2 <= f.eind_s + 0.5]
            ref, h = _woorden(f.tekst, taal), _woorden(" ".join(s["text"] for s in segs), taal)
            ops = _uitlijn(ref, h)
            fout_ref = {i for i, (soort, rw, _) in enumerate([o for o in ops if o[0] != "ins"]) if soort != "goed"}
            ref_seq = [o for o in ops if o[0] != "ins"]
            if namen and f.id in namen:
                naamset = {w for n in namen[f.id] for w in _woorden(n, taal)}
            else:
                ruw = f.tekst.split()
                naamset = {w for x in ruw[1:] if x[:1].isupper() and not ruw[ruw.index(x) - 1].endswith((".", "?", "!"))
                           for w in _woorden(x, taal)}
            for i, (soort, rw, _) in enumerate(ref_seq):
                for k, hoort in (("ontkenning", rw in ontk), ("persoon", rw in pers), ("getal", bool(_GETAL.match(rw or ""))),
                                 ("naam", rw in naamset)):
                    if hoort:
                        tel[k]["in_referentie"] += 1
                        if i in fout_ref:
                            tel[k]["fout"] += 1
                            voorbeelden.append({"fragment": f.id, "soort": k, "woord": rw,
                                                "herkend": " ".join(h)[:200]})
            tel["ontkenning_erbij"] += sum(1 for soort, _, hw in ops if soort in ("ins", "sub") and hw in ontk)
            if len(ref) <= 2:
                tel["kort_antwoord"]["in_referentie"] += 1
                if fout_ref or not h:
                    tel["kort_antwoord"]["fout"] += 1
                    voorbeelden.append({"fragment": f.id, "soort": "kort_antwoord", "woord": " ".join(ref),
                                        "herkend": " ".join(h)})
        tel["voorbeelden"] = voorbeelden
        uit[m] = tel
    return uit
