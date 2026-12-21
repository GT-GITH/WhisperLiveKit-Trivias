"""Tijdlijnlogboek van een sessie: `recordings/session_<id>.tijdlijn.jsonl`, append-only.

Eén regel per gebeurtenis (JSON). Elke regel krijgt bij het schrijven de serverklok mee:
`s_mono_ms` (monotone klok van dit serverproces), `s_utc_ms` (systeemklok) en `server_id`
(nieuw bij elke start van het serverproces; de monotone klok begint dan opnieuw).

Het logboek is de bron voor de tijdlijn (whisperlivekit/tijdlijn.py) en wordt vóór de
bijbehorende audio geschreven (write-ahead): een gebeurtenis die verwijst naar audio die
door een crash nooit in de WAV kwam, valt bij het lezen weg tegen de lengte van de WAV.

Puur Python, geen server nodig: tests/test_tijdlijn.py.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

VERSIE = 1
SERVER_ID = uuid.uuid4().hex  # per serverproces
_lock = threading.Lock()
_gecontroleerd: set = set()  # logboeken waarvan dit proces het einde al heeft nagekeken


def log_pad(session_id: str, root: Optional[Path] = None) -> Path:
    return (root or Path("recordings")) / f"session_{session_id}.tijdlijn.jsonl"


def apart_pad(session_id: str, channel_id: str, root: Optional[Path] = None) -> Path:
    """Audio die niet op zijn plek in de WAV kon (te laat, of in strijd met wat er al
    staat): ruwe s16le, alleen aangevuld. Het logboek zegt welk stuk wat is."""
    return (root or Path("recordings")) / f"session_{session_id}_{channel_id}.apart.pcm"


def serverklok() -> Dict[str, Any]:
    return {"s_mono_ms": round(time.monotonic() * 1000.0, 3),
            "s_utc_ms": round(time.time() * 1000.0, 3),
            "server_id": SERVER_ID}


def schrijf(session_id: str, regel: Dict[str, Any], root: Optional[Path] = None,
            fsync: bool = True) -> Dict[str, Any]:
    """Voeg één regel toe. fsync: zodat een regel die vóór de audio staat, er na een
    stroomstoring ook echt staat (write-ahead)."""
    r = {"v": VERSIE, **regel, **serverklok()}
    pad = log_pad(session_id, root)
    data = (json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    with _lock:
        pad.parent.mkdir(parents=True, exist_ok=True)
        if pad not in _gecontroleerd:
            # Eerste schrijfactie van dit proces op dit logboek: eindigde het vorige proces
            # midden in een regel (crash), dan begint deze regel op een nieuwe regel --
            # anders wordt ook deze regel onleesbaar.
            if pad.exists() and pad.stat().st_size > 0:
                with open(pad, "rb") as f:
                    f.seek(-1, os.SEEK_END)
                    if f.read(1) != b"\n":
                        data = b"\n" + data
            _gecontroleerd.add(pad)
        with open(pad, "ab") as f:
            f.write(data)
            f.flush()
            if fsync:
                os.fsync(f.fileno())
    return r


def lees(session_id: str, root: Optional[Path] = None,
         max_bytes: Optional[int] = None) -> Tuple[List[Dict[str, Any]], List[str]]:
    """(regels, waarschuwingen). Een afgebroken laatste regel (crash tijdens schrijven)
    wordt overgeslagen en gemeld, nooit stil weggelaten. max_bytes: alleen het begin van het
    logboek, zoals het was bij een momentopname (het logboek groeit alleen aan)."""
    pad = log_pad(session_id, root)
    if not pad.exists():
        return [], []
    data = pad.read_bytes()
    if max_bytes is not None:
        data = data[:max_bytes]
    return lees_regels(data.decode("utf-8", errors="replace").splitlines())


def momentopname(session_id: str, root: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """{"file", "bytes", "sha256"} van het logboek zoals het nu is, of None. Omdat het logboek
    alleen aangroeit, blijft een momentopname controleerbaar: de eerste `bytes` bytes moeten
    later dezelfde hash geven (zie prefix_klopt)."""
    pad = log_pad(session_id, root)
    if not pad.exists():
        return None
    data = pad.read_bytes()
    return {"file": pad.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def prefix_klopt(session_id: str, opname: Dict[str, Any], root: Optional[Path] = None) -> str:
    """"ok", "ontbreekt", "ingekort" of "GEWIJZIGD" voor een eerdere momentopname."""
    pad = log_pad(session_id, root)
    if not pad.exists():
        return "ontbreekt"
    data = pad.read_bytes()
    if len(data) < opname["bytes"]:
        return "ingekort"
    return "ok" if hashlib.sha256(data[:opname["bytes"]]).hexdigest() == opname["sha256"] else "GEWIJZIGD"


def bestand_opname(pad: Path) -> Optional[Dict[str, Any]]:
    """Zelfde als momentopname, voor een ander aangroeiend bestand (apart-audio)."""
    if not pad.exists():
        return None
    data = pad.read_bytes()
    return {"file": pad.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def bestand_prefix_klopt(pad: Path, opname: Dict[str, Any]) -> str:
    if not pad.exists():
        return "ontbreekt"
    data = pad.read_bytes()
    if len(data) < opname["bytes"]:
        return "ingekort"
    return "ok" if hashlib.sha256(data[:opname["bytes"]]).hexdigest() == opname["sha256"] else "GEWIJZIGD"


def lees_regels(lijnen: Iterable[str]) -> Tuple[List[Dict[str, Any]], List[str]]:
    regels, waarsch = [], []
    for i, lijn in enumerate(lijnen, 1):
        if not lijn.strip():
            continue
        try:
            r = json.loads(lijn)
        except ValueError:
            waarsch.append(f"regel {i} onleesbaar (afgebroken schrijfactie?), overgeslagen")
            continue
        if not isinstance(r, dict) or "t" not in r:
            waarsch.append(f"regel {i} zonder soort, overgeslagen")
            continue
        regels.append(r)
    return regels, waarsch


def voeg_apart_toe(session_id: str, channel_id: str, pcm: bytes, root: Optional[Path] = None) -> int:
    """Schrijf audio apart weg; geeft de byte-positie in het apart-bestand terug."""
    pad = apart_pad(session_id, channel_id, root)
    with _lock:
        pad.parent.mkdir(parents=True, exist_ok=True)
        with open(pad, "ab") as f:
            pos = f.seek(0, os.SEEK_END)
            f.write(pcm)
            f.flush()
            os.fsync(f.fileno())
    return pos
