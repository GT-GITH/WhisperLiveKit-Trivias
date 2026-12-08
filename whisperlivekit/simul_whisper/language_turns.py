"""Batch op een kanaal met twee talen (tolk): welke taal wordt waar gesproken?

Whisper schrijft een decodeerblok (tot 30 s) in één taal uit. Zitten er twee talen in het
blok, dan 'vertaalt' hij de andere: verzonnen zinnen, met vinkje (e2e tolk_tr/ar/fa,
2026-12-08: pauzes van 0,4-3 s tussen de talen, 28-42% fout). Daarom eerst per stukje spraak
de taal bepalen, uit het taalpaar, en een blok nooit over een taalwissel laten lopen.
"""
from __future__ import annotations

import math
from typing import List, Sequence, Tuple

Span = Tuple[float, float]

MAX_LOGIT = 4.0        # één stukje mag nooit absolute zekerheid claimen
FULL_WEIGHT_S = 1.5    # korter stukje: taaldetectie telt naar rato minder
TURN_PAUSE_S = 0.7     # na zo'n pauze is een taalwissel aannemelijk
SWITCH_COST_PAUSE = 0.5
SWITCH_COST_NO_PAUSE = 2.0
MIN_PIECE_S = 0.3      # restje pauze naast een taalwissel: niet decoderen


def assign_languages(units: Sequence[Span], p_first: Sequence[float]) -> List[int]:
    """0 = eerste taal, 1 = tweede taal, per spraakstukje. p_first = kans op de eerste taal
    (binnen het paar). Beste reeks als geheel (Viterbi): een kort, twijfelachtig stukje volgt
    zijn buren, een duidelijk stukje niet."""
    if not units:
        return []
    cost, back = [0.0, 0.0], []
    for i, ((s, e), p) in enumerate(zip(units, p_first)):
        p = min(max(p, 1e-6), 1 - 1e-6)
        logit = max(-MAX_LOGIT, min(MAX_LOGIT, math.log(p / (1 - p)))) * min(1.0, (e - s) / FULL_WEIGHT_S)
        switch = 0.0
        if i:
            switch = SWITCH_COST_PAUSE if s - units[i - 1][1] >= TURN_PAUSE_S else SWITCH_COST_NO_PAUSE
        prev = [0 if cost[0] <= cost[1] + switch else 1, 1 if cost[1] <= cost[0] + switch else 0]
        cost = [cost[prev[k]] + (switch if prev[k] != k else 0.0) + (-logit if k == 0 else logit) / 2
                for k in (0, 1)]
        back.append(prev)
    k = 0 if cost[0] <= cost[1] else 1
    out = []
    for prev in reversed(back):
        out.append(k)
        k = prev[k]
    return out[::-1]


def language_zones(units: Sequence[Span], langs: Sequence[int], duration_s: float) -> List[Tuple[float, float, int]]:
    """Aaneengesloten (start, eind, taal) over de hele audio; wisselt midden in de pauze."""
    zones: List[Tuple[float, float, int]] = []
    start = 0.0
    for i in range(1, len(units)):
        if langs[i] != langs[i - 1]:
            cut = (units[i - 1][1] + units[i][0]) / 2
            zones.append((start, cut, langs[i - 1]))
            start = cut
    if units:
        zones.append((start, duration_s, langs[-1]))
    return zones


def split_spans(spans: Sequence[Span], zones: Sequence[Tuple[float, float, int]]) -> List[Tuple[float, float, int]]:
    """Knip te decoderen stukken op de taalwissels. Een stuk binnen één zone blijft heel."""
    out = []
    for s, e in spans:
        pieces = [(max(s, a), min(e, b), k) for a, b, k in zones if min(e, b) > max(s, a)]
        out += [p for p in pieces if len(pieces) == 1 or p[1] - p[0] >= MIN_PIECE_S]
    return out
