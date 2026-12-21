"""Laag R + B: van een geannoteerd gesprek naar zuivere fragmenten per spreker, met bruikbaarheidsrapport.

Invoer (corpusonafhankelijk, `Gesprek`): per spreker intervallen met tekst (en optioneel woordtijden), plus de
audio: één gemengd bestand, of één bestand per spreker (echt eigen kanaal, bv. CGN component c).

Selectie:
- `zuiver_volgens_annotatie` (gemengde opname): een interval blijft alleen als op geen enkele andere laag (ook
  'onbekend') iets staat binnen ±marge, het geen onverstaanbaar stuk is en niet te kort. Wat wegvalt omdat
  sprekers door elkaar praten, wordt een **verwijderde-overlapzone**: expliciet in de referentie, en bij het
  meten een negeer-zone (de stilte die daar ontstaat is door ons gemaakt en mag niets beïnvloeden).
- `eigen_kanaal`: echte overlap blijft staan (elk kanaal hoort alleen zijn eigen spreker); alleen onverstaanbaar
  en te kort vallen weg.
Een fragment houdt zijn herkomst (bestand, sha256, kanaal, interval) en de tekst ongewijzigd.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

CATEGORIEEN = ("eigen_kanaal", "zuiver_volgens_annotatie")
ONVERSTAANBAAR = {"xxx", "ggg"}


@dataclass
class Interval:
    spreker: str
    begin_s: float
    eind_s: float
    tekst: str
    woorden: Optional[List[Tuple[float, float, str]]] = None


@dataclass
class Gesprek:
    id: str
    taal: str
    soort: str                       # spontaan / voorgelezen / ...
    categorie: str                   # zie CATEGORIEEN
    audio: Dict[str, str]            # {"*": gemengd bestand} of {spreker: eigen kanaal}
    intervallen: List[Interval]
    duur_s: float
    sprekers_extra: Tuple[str, ...] = ("onbekend",)   # lagen die alleen meetellen als 'iemand anders praat'

    def __post_init__(self):
        if self.categorie not in CATEGORIEEN:
            raise ValueError(f"categorie {self.categorie!r} niet toegestaan (bronscheiding is nooit referentie)")


@dataclass
class Fragment:
    id: str
    spreker: str
    begin_s: float                   # tijd in het samengestelde gesprek (= oorspronkelijke tijd, tenzij verschoven)
    eind_s: float
    tekst: str
    categorie: str
    herkomst: Dict[str, object]      # bestand, sha256, kanaal, bron_begin_s, bron_eind_s
    woorden: Optional[List[Tuple[float, float, str]]] = None
    ingevoegd: Optional[str] = None  # None = origineel; anders het voorval (laag V) dat het plaatste/verschoof


@dataclass
class Zone:
    begin_s: float
    eind_s: float
    sprekers: List[str]
    reden: str


@dataclass
class Selectie:
    gesprek: str
    taal: str
    soort: str
    categorie: str
    duur_s: float
    fragmenten: List[Fragment]
    verwijderd: List[Zone]           # verwijderde oorspronkelijke overlap (+ onverstaanbaar): in de referentie
    bruikbaarheid: Dict[str, object]

    def naar_dict(self) -> dict:
        return asdict(self)


def sha256_bestand(pad: str) -> str:
    h = hashlib.sha256()
    with open(pad, "rb") as f:
        for blok in iter(lambda: f.read(1 << 20), b""):
            h.update(blok)
    return h.hexdigest()


def _onverstaanbaar(tekst: str) -> bool:
    w = tekst.lower().split()
    return not w or any(x.strip(".,?!") in ONVERSTAANBAAR for x in w)


def _samenvoegen(zones: List[Tuple[float, float, set, str]]) -> List[Zone]:
    uit: List[Zone] = []
    for a, b, sp, r in sorted(zones, key=lambda z: z[0]):
        if uit and a <= uit[-1].eind_s and uit[-1].reden == r:
            uit[-1].eind_s = max(uit[-1].eind_s, b)
            uit[-1].sprekers = sorted(set(uit[-1].sprekers) | sp)
        else:
            uit.append(Zone(round(a, 3), round(b, 3), sorted(sp), r))
    return uit


def selecteer(g: Gesprek, marge_s: float = 0.3, min_duur_s: float = 0.3, met_hash: bool = True) -> Selectie:
    hashes = {k: (sha256_bestand(v) if met_hash else "") for k, v in g.audio.items()}
    redenen: Dict[str, Dict[str, float]] = {}

    def tel(r, iv):
        d = redenen.setdefault(r, {"aantal": 0, "seconden": 0.0, "woorden": 0})
        d["aantal"] += 1
        d["seconden"] += iv.eind_s - iv.begin_s
        d["woorden"] += len(iv.tekst.split())

    echte = [iv for iv in g.intervallen if iv.spreker not in g.sprekers_extra]
    fragmenten, zones = [], []
    for k, iv in enumerate(sorted(echte, key=lambda x: (x.begin_s, x.spreker))):
        if not iv.tekst.strip():
            tel("leeg", iv)
            continue
        if _onverstaanbaar(iv.tekst):
            tel("onverstaanbaar", iv)
            zones.append((iv.begin_s, iv.eind_s, {iv.spreker}, "onverstaanbaar"))
            continue
        if iv.eind_s - iv.begin_s < min_duur_s:
            tel("te_kort", iv)
            continue
        if g.categorie == "zuiver_volgens_annotatie":
            anderen = [o for o in g.intervallen if o.spreker != iv.spreker and o.tekst.strip()
                       and o.begin_s < iv.eind_s + marge_s and iv.begin_s - marge_s < o.eind_s]
            if anderen:
                tel("overlap", iv)
                a = min([iv.begin_s] + [o.begin_s for o in anderen])
                b = max([iv.eind_s] + [o.eind_s for o in anderen])
                zones.append((a, b, {iv.spreker} | {o.spreker for o in anderen}, "verwijderde_overlap"))
                continue
        kanaal = iv.spreker if iv.spreker in g.audio else "*"
        tel("bruikbaar", iv)
        fragmenten.append(Fragment(
            id=f"{g.id}_{iv.spreker}_{k:05d}", spreker=iv.spreker, begin_s=iv.begin_s, eind_s=iv.eind_s,
            tekst=iv.tekst, categorie=g.categorie, woorden=iv.woorden,
            herkomst={"bestand": Path(g.audio[kanaal]).name, "sha256": hashes[kanaal], "kanaal": kanaal,
                      "bron_begin_s": iv.begin_s, "bron_eind_s": iv.eind_s}))
    tot = sum(v["seconden"] for v in redenen.values()) or 1.0
    totw = sum(v["woorden"] for v in redenen.values()) or 1
    rapport = {"marge_s": marge_s, "min_duur_s": min_duur_s,
               "redenen": {r: {**v, "seconden": round(v["seconden"], 2)} for r, v in sorted(redenen.items())},
               "bruikbaar_aandeel_tijd": round(redenen.get("bruikbaar", {}).get("seconden", 0) / tot, 4),
               "bruikbaar_aandeel_woorden": round(redenen.get("bruikbaar", {}).get("woorden", 0) / totw, 4),
               "per_spreker": {s: round(sum(f.eind_s - f.begin_s for f in fragmenten if f.spreker == s), 2)
                               for s in sorted({iv.spreker for iv in echte})}}
    return Selectie(g.id, g.taal, g.soort, g.categorie, g.duur_s, fragmenten, _samenvoegen(zones), rapport)


def bruikbaarheid_totaal(selecties: List[Selectie]) -> dict:
    """Over een hele bron: hoeveel van het oorspronkelijke materiaal blijft na alle criteria over."""
    som: Dict[str, Dict[str, float]] = {}
    for s in selecties:
        for r, v in s.bruikbaarheid["redenen"].items():
            d = som.setdefault(r, {"aantal": 0, "seconden": 0.0, "woorden": 0})
            for k in d:
                d[k] += v[k]
    tot = sum(v["seconden"] for v in som.values()) or 1.0
    return {"gesprekken": len(selecties), "redenen": som,
            "bruikbaar_aandeel_tijd": round(som.get("bruikbaar", {}).get("seconden", 0) / tot, 4)}
