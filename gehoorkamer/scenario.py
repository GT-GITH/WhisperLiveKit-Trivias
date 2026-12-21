"""Laag V: opstelling, akoestiek, verstoringen en voorvallen, als één JSON met zaadwaarde.

Twee overspraakmodi:
- `fysiek`: kamer (afmetingen, RT60), posities van sprekers en microfoons, richtingsgevoeligheid; lek en galm
  volgen uit de natuurkunde (pyroomacoustics, beeldbronnen);
- `parametrisch`: per paar (spreker → microfoon van een ander) een vaste sterkte in dB en vertraging in ms, zonder
  galm. Voor exacte, los instelbare metingen ("hoeveel onderdrukt de anti-lek bij −20 dB?").

Dynamisch: `wijzigingen` zetten vanaf een tijdstip een veld op een andere waarde (bv. de aanvrager gaat zachter
praten, de deur gaat open: meer ruis, iemand schuift: andere positie). Overgangen krijgen een korte overvloeiing.

Voorvallen (ook laag V): een kort antwoord van een spreker midden in de beurt van een ander zetten, of een beurt
eerder laten beginnen (onderbreking). Ze staan in het scenario en in de waarheid; de referentietekst blijft die
van het corpus.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

MODI = ("fysiek", "parametrisch")
MIC_TYPES = ("omni", "cardioide", "dasspeld")


@dataclass
class Spreker:
    positie: List[float]                 # mond, meter
    niveau_db: float = 0.0               # spreekvolume t.o.v. de bron
    richting_graden: float = 0.0         # kijkrichting (azimut)
    mond_p: Optional[float] = None       # richtingsgevoeligheid van de mond (cardioïde familie: 1 = omni, 0,5 = cardioïde); None = omni


@dataclass
class Microfoon:
    spreker: str                         # van wie is deze microfoon (dasspeld) = welk kanaal hoort bij wie
    positie: List[float]
    type: str = "dasspeld"
    richting_graden: float = 0.0
    eigenruis_db: float = -90.0          # ruis van de microfoon zelf, dBFS (wit)
    hoogdoorlaat_hz: Optional[float] = 80.0     # frequentiekarakteristiek (2e orde Butterworth); None = vlak
    laagdoorlaat_hz: Optional[float] = None
    versterking_db: float = 0.0          # ingangsversterking van dit kanaal (echte dasspelden verschillen onderling)


@dataclass
class Ruis:
    soort: str = "roze"                  # roze / wit / bestand
    snr_db: float = 30.0                 # t.o.v. het gemiddelde spraakniveau op elke microfoon
    bestand: Optional[str] = None
    sha256: Optional[str] = None


@dataclass
class Wijziging:
    vanaf_s: float
    veld: str                            # pad, bv. "sprekers.aanvrager.niveau_db", "ruis.0.snr_db", "kamer.rt60_s"
    waarde: object


@dataclass
class Voorval:
    soort: str                           # "kort_antwoord" | "onderbreking"
    fragment: str                        # fragment-id uit de selectie
    tijd_s: Optional[float] = None       # kort_antwoord: nieuwe begintijd
    eerder_ms: Optional[float] = None    # onderbreking: zoveel eerder beginnen


@dataclass
class Scenario:
    id: str
    zaad: int
    modus: str = "fysiek"
    sr: int = 16000
    kamer: Dict[str, object] = field(default_factory=lambda: {"afmetingen": [5.0, 4.0, 2.8], "rt60_s": 0.5,
                                                              "max_orde": 10})
    sprekers: Dict[str, Spreker] = field(default_factory=dict)
    microfoons: Dict[str, Microfoon] = field(default_factory=dict)
    parametrisch: Dict[str, Dict[str, float]] = field(default_factory=dict)   # "a->mic_b": {gain_db, vertraging_ms}
    ruis: List[Ruis] = field(default_factory=list)
    wijzigingen: List[Wijziging] = field(default_factory=list)
    voorvallen: List[Voorval] = field(default_factory=list)
    overvloeien_ms: float = 50.0
    versie: str = "1"

    def __post_init__(self):
        if self.modus not in MODI:
            raise ValueError(f"modus {self.modus!r}")
        for m in self.microfoons.values():
            if m.type not in MIC_TYPES:
                raise ValueError(f"microfoontype {m.type!r}")

    def naar_dict(self) -> dict:
        return asdict(self)

    def sha256(self) -> str:
        return hashlib.sha256(json.dumps(self.naar_dict(), sort_keys=True).encode()).hexdigest()

    def opslaan(self, pad) -> None:
        with open(pad, "w", encoding="utf-8") as f:
            json.dump(self.naar_dict(), f, indent=1, ensure_ascii=False)

    @staticmethod
    def laden(pad) -> "Scenario":
        with open(pad, encoding="utf-8") as f:
            return Scenario.van_dict(json.load(f))

    @staticmethod
    def van_dict(d: dict) -> "Scenario":
        d = dict(d)
        d["sprekers"] = {k: Spreker(**v) for k, v in d.get("sprekers", {}).items()}
        d["microfoons"] = {k: Microfoon(**v) for k, v in d.get("microfoons", {}).items()}
        d["ruis"] = [Ruis(**r) for r in d.get("ruis", [])]
        d["wijzigingen"] = [Wijziging(**w) for w in d.get("wijzigingen", [])]
        d["voorvallen"] = [Voorval(**v) for v in d.get("voorvallen", [])]
        return Scenario(**d)

    # ------------------------------------------------------------ dynamiek
    def toestand_op(self, t: float) -> "Scenario":
        """Het scenario zoals het geldt op tijd t (alle wijzigingen met vanaf_s <= t toegepast)."""
        s = copy.deepcopy(self)
        for w in sorted(self.wijzigingen, key=lambda w: w.vanaf_s):
            if w.vanaf_s <= t:
                _zet(s, w.veld, w.waarde)
        s.wijzigingen = []
        return s

    def grenzen(self, duur_s: float) -> List[float]:
        return sorted({0.0, duur_s} | {w.vanaf_s for w in self.wijzigingen if 0 < w.vanaf_s < duur_s})


def _zet(s: Scenario, pad: str, waarde) -> None:
    delen = pad.split(".")
    o = s
    for d in delen[:-1]:
        o = o[int(d)] if isinstance(o, list) else (o[d] if isinstance(o, dict) else getattr(o, d))
    laatste = delen[-1]
    if isinstance(o, list):
        o[int(laatste)] = waarde
    elif isinstance(o, dict):
        o[laatste] = waarde
    else:
        if not hasattr(o, laatste):
            raise KeyError(f"onbekend veld {pad!r}")
        setattr(o, laatste, waarde)


def standaardopstelling(id_: str, zaad: int = 20261221, rollen=("medewerker", "aanvrager", "tolk"),
                        afstand_m: float = 1.2, rt60_s: float = 0.5, snr_db: float = 30.0,
                        modus: str = "fysiek", dasspeld_m: float = 0.2,
                        versterking_sd_db: float = 0.0) -> Scenario:
    """Configureerbare standaard: drie personen rond een tafel midden in een kamer van 5 × 4 × 2,8 m, ieder een
    dasspeld `dasspeld_m` (standaard 20 cm) onder de mond. Geen echte gehoorkamer; een aanname die in elk rapport staat."""
    import math
    cx, cy = 2.5, 2.0
    r = afstand_m / (2 * math.sin(math.pi / len(rollen)))       # onderlinge afstand = afstand_m
    sprekers, mics = {}, {}
    for i, rol in enumerate(rollen):
        hoek = 2 * math.pi * i / len(rollen)
        x, y = cx + r * math.cos(hoek), cy + r * math.sin(hoek)
        kijk = math.degrees(math.atan2(cy - y, cx - x))
        sprekers[rol] = Spreker([round(x, 3), round(y, 3), 1.2], 0.0, round(kijk, 1))
        mics[f"mic_{rol}"] = Microfoon(rol, [round(x + 0.05 * math.cos(math.radians(kijk)), 3),
                                             round(y + 0.05 * math.sin(math.radians(kijk)), 3),
                                             round(1.2 - dasspeld_m, 3)], "dasspeld",
                                       round(kijk, 1))
    if versterking_sd_db:
        import numpy as _np
        rng = _np.random.default_rng(zaad + 7)
        for m in mics.values():
            m.versterking_db = round(float(rng.normal(0, versterking_sd_db)), 2)
    return Scenario(id_, zaad, modus, kamer={"afmetingen": [5.0, 4.0, 2.8], "rt60_s": rt60_s, "max_orde": 10},
                    sprekers=sprekers, microfoons=mics, ruis=[Ruis("roze", snr_db)])


def tafelopstelling(id_: str, zaad: int = 20261221, rollen=("A", "B", "C", "D"), breedte_m: float = 1.2,
                    zitafstand_m: float = 0.9, rt60_s: float = 0.4, snr_db: float = 30.0, dasspeld_m: float = 0.25,
                    dasspeld_sd_m: float = 0.05, versterking_sd_db: float = 0.0, mond_p: Optional[float] = 0.7,
                    kamer=(6.0, 5.0, 2.8)) -> Scenario:
    """Rechthoekige tafel zoals bij AMI: de helft van de sprekers aan de ene lange kant, de rest tegenover.
    `breedte_m` = afstand tussen de monden aan weerszijden, `zitafstand_m` = afstand tussen buren aan één kant.
    Ieder kijkt naar het midden van de tafel. Dasspeld: gemiddeld `dasspeld_m` onder de mond, per persoon
    willekeurig verschoven (sd `dasspeld_sd_m` verticaal en zijwaarts): mensen dragen hem verschillend."""
    import math
    import numpy as _np
    rng = _np.random.default_rng(zaad + 3)
    cx, cy = kamer[0] / 2, kamer[1] / 2
    n1 = (len(rollen) + 1) // 2
    sprekers, mics = {}, {}
    for i, rol in enumerate(rollen):
        kant, k, nk = (0, i, n1) if i < n1 else (1, i - n1, len(rollen) - n1)
        x = cx + (k - (nk - 1) / 2) * zitafstand_m
        y = cy + (-breedte_m / 2 if kant == 0 else breedte_m / 2)
        kijk = math.degrees(math.atan2(cy - y, cx - x))
        sprekers[rol] = Spreker([round(x, 3), round(y, 3), 1.2], 0.0, round(kijk, 1), mond_p)
        dz = dasspeld_m + float(rng.normal(0, dasspeld_sd_m))
        zij = float(rng.normal(0, dasspeld_sd_m))
        r = math.radians(kijk)
        mics[f"mic_{rol}"] = Microfoon(rol, [round(x + 0.06 * math.cos(r) - zij * math.sin(r), 3),
                                             round(y + 0.06 * math.sin(r) + zij * math.cos(r), 3),
                                             round(1.2 - max(0.1, dz), 3)], "dasspeld", round(kijk, 1))
    if versterking_sd_db:
        for m in mics.values():
            m.versterking_db = round(float(rng.normal(0, versterking_sd_db)), 2)
    return Scenario(id_, zaad, "fysiek", kamer={"afmetingen": list(kamer), "rt60_s": rt60_s, "max_orde": 10},
                    sprekers=sprekers, microfoons=mics, ruis=[Ruis("roze", snr_db)])


def beweging(sc: Scenario, duur_s: float, interval_s: float = 20.0, positie_sd_m: float = 0.05,
             hoofd_sd_graden: float = 20.0) -> Scenario:
    """Kleine bewegingen: om de ±`interval_s` verschuift elke spreker een beetje (lichaam + dasspeld samen) en
    draait het hoofd (kijkrichting; de dasspeld draait niet mee). Rond de oorspronkelijke houding, niet cumulatief."""
    import numpy as _np
    rng = _np.random.default_rng(sc.zaad + 11)
    t = float(rng.uniform(0.3, 1.0) * interval_s)
    while t < duur_s - 1.0:
        for rol, sp in sc.sprekers.items():
            dx, dy = (float(v) for v in rng.normal(0, positie_sd_m, 2))
            sc.wijzigingen.append(Wijziging(round(t, 3), f"sprekers.{rol}.positie",
                                            [round(sp.positie[0] + dx, 3), round(sp.positie[1] + dy, 3), sp.positie[2]]))
            sc.wijzigingen.append(Wijziging(round(t, 3), f"sprekers.{rol}.richting_graden",
                                            round(sp.richting_graden + float(rng.normal(0, hoofd_sd_graden)), 1)))
            for mn, mic in sc.microfoons.items():
                if mic.spreker == rol:
                    sc.wijzigingen.append(Wijziging(round(t, 3), f"microfoons.{mn}.positie",
                                                    [round(mic.positie[0] + dx, 3), round(mic.positie[1] + dy, 3),
                                                     mic.positie[2]]))
        t += float(rng.uniform(0.5, 1.5) * interval_s)
    return sc
