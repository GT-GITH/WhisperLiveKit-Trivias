"""Selecties (in git: alleen kenmerken, tijden en hashes) en lokale gegevens (buiten git: audio en tekst).

Een *selectie* (benchmark/sets/<naam>.json) bevat per opname het bestand (relatief pad in de datamap) en de
sha256 van de audio, en per uiting de tijden, een pseudoniem voor de spreker, taal, dialect, soort spraak en de
sha256 van de referentietekst. De tekst zelf staat in <datamap>/<naam>/referenties.jsonl, buiten git.
Een afwijkende hash breekt het laden af: dan meten we iets anders dan vastgelegd.

Blinde sets (split "blind") worden geweigerd, tenzij expliciet geopend voor een slotmeting met een reden
(die wordt vastgelegd). Openen gebeurt alleen na akkoord van de opdrachtgever.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

SOORTEN = ("voorgelezen", "spontaan", "synthetisch")
SPLITS = ("dev", "blind")
ROOT = Path(__file__).resolve().parent


def datamap(pad: Optional[str] = None) -> Path:
    """Buiten de repository: datasetinhoud komt nooit in git. Op de pod: /workspace/bench_data (netwerkvolume)."""
    return Path(pad or os.environ.get("TRIVIAS_BENCH_DATA") or (Path.home() / "trivias_bench_data"))


def sha256_bestand(pad: Path) -> str:
    h = hashlib.sha256()
    with open(pad, "rb") as f:
        for blok in iter(lambda: f.read(1 << 20), b""):
            h.update(blok)
    return h.hexdigest()


def sha256_tekst(tekst: str) -> str:
    return hashlib.sha256(tekst.encode("utf-8")).hexdigest()


def pseudoniem(bron: str, spreker: str) -> str:
    """Sprekerkenmerk uit de bron, niet terug te leiden zonder de bron zelf."""
    return hashlib.sha256(f"{bron}\x00{spreker}".encode("utf-8")).hexdigest()[:12]


@dataclass
class Opname:
    id: str
    bestand: str                 # relatief t.o.v. <datamap>/<selectie>/
    audio_sha256: str
    duur_s: float
    groep: Optional[str] = None  # opnames van hetzelfde gesprek (meer kanalen) -> lekmodel
    kanaal: Optional[str] = None
    negeer: List[List[float]] = field(default_factory=list)   # [begin, eind]: niet scoren (onverstaanbaar, door elkaar)


@dataclass
class Uiting:
    id: str
    opname: str
    begin_s: float
    eind_s: float
    spreker: str
    taal: str
    soort: str
    ref_sha256: str
    dialect: Optional[str] = None


@dataclass
class Selectie:
    naam: str
    versie: str
    split: str
    bron: Dict[str, str]          # naam, versie, licentie, url
    normalisatie: str
    opnames: List[Opname] = field(default_factory=list)
    uitingen: List[Uiting] = field(default_factory=list)

    def controleer(self) -> None:
        if self.split not in SPLITS:
            raise ValueError(f"split {self.split!r} onbekend")
        ids = {o.id for o in self.opnames}
        if len(ids) != len(self.opnames):
            raise ValueError("dubbele opname-id")
        if len({u.id for u in self.uitingen}) != len(self.uitingen):
            raise ValueError("dubbele uiting-id")
        for u in self.uitingen:
            if u.opname not in ids:
                raise ValueError(f"uiting {u.id}: onbekende opname {u.opname}")
            if u.soort not in SOORTEN:
                raise ValueError(f"uiting {u.id}: soort {u.soort!r} onbekend")
            if not u.eind_s > u.begin_s:
                raise ValueError(f"uiting {u.id}: eind niet na begin")

    def opslaan(self, pad: Path) -> None:
        self.controleer()
        d = asdict(self)
        Path(pad).parent.mkdir(parents=True, exist_ok=True)
        Path(pad).write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    @staticmethod
    def laden(pad: Path) -> "Selectie":
        d = json.loads(Path(pad).read_text(encoding="utf-8"))
        s = Selectie(**{k: v for k, v in d.items() if k not in ("opnames", "uitingen")},
                     opnames=[Opname(**o) for o in d["opnames"]], uitingen=[Uiting(**u) for u in d["uitingen"]])
        s.controleer()
        return s

    def sha256(self) -> str:
        return sha256_tekst(json.dumps(asdict(self), sort_keys=True, ensure_ascii=False))


class BlindeSetGeweigerd(RuntimeError):
    pass


def weiger_blind(sel: Selectie, open_reden: Optional[str], logboek: Optional[Path] = None) -> None:
    if sel.split != "blind":
        return
    if not open_reden:
        raise BlindeSetGeweigerd(
            f"{sel.naam} is een blinde set. Alleen voor een slotmeting, na akkoord: --open-blind \"<reden>\".")
    if logboek:
        import datetime
        logboek.parent.mkdir(parents=True, exist_ok=True)
        with open(logboek, "a", encoding="utf-8") as f:
            f.write(json.dumps({"set": sel.naam, "sha256": sel.sha256(), "reden": open_reden,
                                "tijd": datetime.datetime.now(datetime.timezone.utc).isoformat()}) + "\n")


@dataclass
class Referentie:
    tekst: str
    markeringen: List[Dict[str, str]] = field(default_factory=list)   # [{"soort": "naam|plaats|getal|datum", "tekst": ...}]


def lokale_map(sel: Selectie, data: Optional[str] = None) -> Path:
    return datamap(data) / sel.naam


def laad_referenties(sel: Selectie, data: Optional[str] = None) -> Dict[str, Referentie]:
    pad = lokale_map(sel, data) / "referenties.jsonl"
    refs: Dict[str, Referentie] = {}
    for regel in pad.read_text(encoding="utf-8").splitlines():
        if regel.strip():
            r = json.loads(regel)
            refs[r["id"]] = Referentie(r["tekst"], r.get("markeringen") or [])
    for u in sel.uitingen:
        if u.id not in refs:
            raise ValueError(f"referentie ontbreekt voor {u.id}")
        if sha256_tekst(refs[u.id].tekst) != u.ref_sha256:
            raise ValueError(f"referentie van {u.id} wijkt af van de vastgelegde hash")
    return refs


def controleer_audio(sel: Selectie, data: Optional[str] = None) -> Dict[str, Path]:
    m = lokale_map(sel, data)
    uit = {}
    for o in sel.opnames:
        p = m / o.bestand
        if not p.exists():
            raise FileNotFoundError(p)
        if sha256_bestand(p) != o.audio_sha256:
            raise ValueError(f"audio van {o.id} wijkt af van de vastgelegde hash")
        uit[o.id] = p
    return uit


def schrijf_lokaal(sel: Selectie, refs: Dict[str, Referentie], data: Optional[str] = None) -> None:
    m = lokale_map(sel, data)
    m.mkdir(parents=True, exist_ok=True)
    with open(m / "referenties.jsonl", "w", encoding="utf-8") as f:
        for u in sel.uitingen:
            r = refs[u.id]
            f.write(json.dumps({"id": u.id, "tekst": r.tekst, "markeringen": r.markeringen}, ensure_ascii=False) + "\n")
