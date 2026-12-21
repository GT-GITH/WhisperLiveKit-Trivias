"""Waarom gedraagt de anti-lek zich op de simulatie anders dan op echte opnames? Metingen zonder ASR, alleen lezen.

- modelwinsten: welke lekwinst per paar het lekmodel zélf schat (uit zijn eigen logregels), per blok van 10 min,
  en of het paar wordt behandeld (winst ≤ MAX_GAIN_DB) of juist niet (lekt te hard: het model grijpt dan bewust
  niet in om eigen woorden te sparen);
- bandprofiel: overspraak j → mic_i per toonhoogteband (de banden van het lekmodel) tijdens solo-spraak van j;
  laat zien of het lek op echte dasspelden een andere klankkleur heeft dan de eigen spraak (kleding, borst,
  richting) dan in de simulatie;
- tijdvariatie: spreiding van de overspraak binnen een paar over de tijd (IQR van de solo-stukken): beweging.
"""

from __future__ import annotations

import logging
import re
from typing import Dict

import numpy as np

from . import ijking

_REGEL = re.compile(r"session=\S*@(\d+)s (\S+) klinkt op (\S+) door met (-?[\d.]+) dB")


class _Vanger(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.regels = []

    def emit(self, record):
        self.regels.append(record.getMessage())


def modelwinsten(lekmodel, audio: Dict[str, np.ndarray], sr: int = 16000) -> dict:
    """{'j->i': [{blok_s, winst_db, behandeld}]} + welke paren het model niet kon schatten (te weinig bewijs)."""
    log = logging.getLogger("whisperlivekit.leak_model")
    v, oud = _Vanger(), log.level
    log.addHandler(v)
    log.setLevel(logging.INFO)
    try:
        lekmodel.maskers(audio, sr)
    finally:
        log.removeHandler(v)
        log.setLevel(oud)
    grens = float(getattr(lekmodel._mod, "MAX_GAIN_DB", -7.0))
    uit: Dict[str, list] = {}
    for r in v.regels:
        m = _REGEL.search(r)
        if m:
            blok, j, i, g = int(m.group(1)), m.group(2), m.group(3), float(m.group(4))
            uit.setdefault(f"{j}->{i}", []).append({"blok_s": blok, "winst_db": g, "behandeld": g <= grens})
    paren = [f"{j}->{i}" for j in audio for i in audio if i != j]
    alle = [x for p in uit.values() for x in p]
    return {"grens_db": grens, "paren": uit, "niet_geschat": [p for p in paren if p not in uit],
            "aandeel_behandeld": round(float(np.mean([x["behandeld"] for x in alle])), 3) if alle else None,
            "winsten_db": sorted(round(x["winst_db"], 1) for x in alle)}


def bandprofiel(lekmodel, audio: Dict[str, np.ndarray], woorden: Dict[str, list]) -> dict:
    """Per paar j->i: mediane overspraak per band (dB) in solo-frames van j waarin die band bij j luid is."""
    mod = lekmodel._mod
    n = min(len(x) for x in audio.values()) // ijking.HOP
    r = ijking.Rooster.maak(woorden, n)
    B = {a: mod.band_levels_db(x)[:, :n] for a, x in audio.items()}
    uit = {}
    for j in audio:
        solo = r.solo(j)
        if solo.sum() < 100:
            continue
        for i in audio:
            if i == j:
                continue
            per_band = []
            for b in range(B[j].shape[0]):
                bj, bi = B[j][b][solo], B[i][b][solo]
                sterk = bj > np.percentile(bj, 50)
                per_band.append(round(float(np.median((bi - bj)[sterk])), 2) if sterk.sum() > 20 else None)
            uit[f"{j}->{i}"] = per_band
    ok = [v for v in uit.values() if None not in v]
    gem = np.mean(ok, axis=0) if ok else None
    return {"banden_hz": list(mod.BAND_EDGES_HZ), "paren": uit,
            "gemiddeld_per_band": [round(float(x), 2) for x in gem] if gem is not None else None,
            # hoog (3000-7000 Hz) min laag (100-450 Hz): negatief = lek doffer dan eigen spraak
            "kanteling_db": round(float(np.mean(gem[-2:]) - np.mean(gem[:2])), 2) if gem is not None else None}


def tijdvariatie(overspraak: dict) -> dict:
    iqr = [p["q3"] - p["q1"] for p in overspraak["paren"].values() if p.get("n", 0) >= 5]
    return {"iqr_mediaan_db": round(float(np.median(iqr)), 2) if iqr else None,
            "iqr_per_paar_db": [round(x, 2) for x in iqr]}


def diagnose(lekmodel, audio: Dict[str, np.ndarray], woorden: Dict[str, list], overspraak: dict) -> dict:
    return {"modelwinsten": modelwinsten(lekmodel, audio), "bandprofiel": bandprofiel(lekmodel, audio, woorden),
            "tijdvariatie": tijdvariatie(overspraak)}
