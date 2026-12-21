"""Uitwisselbare anti-lekalgoritmen. Elk algoritme krijgt {kanaal: audio} en geeft {kanaal: keep-masker per
sample} terug (True = laten staan). Naam en versie (hash van de code) gaan mee in elke uitslag.

`TriviasLekmodel` laadt `whisperlivekit/leak_model.py` als los bestand (zonder het pakket `whisperlivekit` te
importeren): alleen lezen, niets in de app verandert.
"""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
from typing import Dict, Protocol

import numpy as np

ROOT = Path(__file__).resolve().parent.parent


class AntiLek(Protocol):
    naam: str
    versie: str

    def maskers(self, audio: Dict[str, np.ndarray], sr: int) -> Dict[str, np.ndarray]: ...


class Geen:
    naam, versie = "geen", "-"

    def maskers(self, audio, sr):
        return {k: np.ones(len(v), bool) for k, v in audio.items()}


class Vast:
    """Voor tests en ijking: een vooraf gegeven masker (bv. orakel = alleen waar de eigen spreker actief is)."""
    naam = "vast"

    def __init__(self, maskers: Dict[str, np.ndarray], versie: str = "-"):
        self._m, self.versie = maskers, versie

    def maskers(self, audio, sr):
        return {k: np.asarray(self._m[k], bool) for k in audio}


class TriviasLekmodel:
    naam = "trivias.leak_model"

    def __init__(self, pad: Path = ROOT / "whisperlivekit" / "leak_model.py"):
        self.pad = Path(pad)
        self.versie = hashlib.sha256(self.pad.read_bytes()).hexdigest()[:16]
        spec = importlib.util.spec_from_file_location("_trivias_leak_model_meting", self.pad)
        self._mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self._mod)

    def maskers(self, audio, sr):
        if len(audio) < 2:
            return {k: np.ones(len(v), bool) for k, v in audio.items()}
        return self._mod.leak_masks({k: np.asarray(v, np.float32) for k, v in audio.items()}, sr, session_id="gehoorkamer")
