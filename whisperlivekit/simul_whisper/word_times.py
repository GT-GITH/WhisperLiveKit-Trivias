"""Woordgrenzen van faster-whisper op de echte pauzes in de audio leggen.

faster-whisper laat elk woord eindigen waar het volgende begint; een pauze ertussen wordt
bij een van beide woorden geteld, en de grens ligt bovendien meestal te vroeg. Klikken op
een regel speelde daardoor eerst het einde van de vorige regel af (user 2026-12-07).

Twee correcties, gemeten tegen een onafhankelijk uitlijnmodel (Engels, Nederlands, Turks):
1. LEAD_S: de woordtijden van faster-whisper liggen vast te vroeg (mediaan 0,14-0,24 s).
2. Ziet de spraakdetectie een pauze bij een woordgrens, dan eindigt het woord ervoor waar
   de pauze begint en begint het woord erna waar hij eindigt.
3. Zet faster-whisper een woord in de pauze ná de spraak waar het bij hoort ("Goedemorgen" ... "ik
   ben"), dan gaat het terug naar die spraak. Doorschuiven tot na de pauze (stap 2) liet die spraak
   zonder tekst achter, waarna de dekkingscontrole hem nog een keer uitschreef (user 2026-12-25).
Tekst en volgorde veranderen nooit. Niet gemeten voor Arabisch, Farsi en finetunes.

Puur numpy; getest in tests/test_word_times.py.
"""

from __future__ import annotations

from typing import List, Sequence, Tuple

import numpy as np

LEAD_S = 0.15
FRAME_S = 512 / 16000
SPEECH_PROB = 0.35
LEVEL_DROP_DB = 8.0
MIN_PAUSE_S = 0.16
MATCH_S = 0.35      # een pauze hoort bij een woordgrens die er hooguit zo ver vandaan ligt
CLOSE_MATCH_S = 0.6  # ... en zoveel als die grens een regel of zin afsluit
MAX_PUSH_S = 1.0    # ligt een woord verder in een pauze dan dit, dan niet verschuiven
EDGE_S = 0.05       # marge zodat een zachte eerste of laatste klank niet wegvalt
MIN_WORD_S = 0.06
# Stap 3 alleen als de spraak bij de woorden past. Veel langere spraak zonder tekst kan gemiste spraak zijn:
# die moet de dekkingscontrole blijven zien.
ISLAND_MIN_S = 0.3
ISLAND_EXTRA_S = 0.5


def levels_db(audio: np.ndarray, n_frames: int) -> np.ndarray:
    a = np.zeros(n_frames * 512, np.float32)
    n = min(len(a), len(audio))
    a[:n] = audio[:n]
    return 10 * np.log10(np.mean(a.reshape(-1, 512) ** 2, axis=1) + 1e-10)


def pauses(probs: Sequence[float], audio: np.ndarray, min_s: float = MIN_PAUSE_S,
           drop_db: float = LEVEL_DROP_DB) -> List[Tuple[float, float]]:
    """Stukken van minstens min_s zonder spraak volgens Silero EN zonder luide momenten
    (t.o.v. de spraak in de buurt, +-3 s). Silero mist soms echte spraak (opname 1f31af74, 3-9 s);
    zonder die tweede eis zouden woorden dan naar een verkeerde plek schuiven."""
    quiet = np.concatenate([[False], np.asarray(probs) < SPEECH_PROB, [False]]).astype(int)
    edges = np.flatnonzero(np.diff(quiet))
    level = levels_db(audio, len(probs))
    half = int(3 / FRAME_S)
    out = []
    for a, b in zip(edges[::2], edges[1::2]):
        if (b - a) * FRAME_S < min_s:
            continue
        near = np.percentile(level[max(0, a - half):b + half], 90)
        if np.percentile(level[a:b], 95) < near - drop_db:
            out.append((a * FRAME_S, b * FRAME_S))
    return out


def refine(words: Sequence[Tuple[float, float]], quiet: Sequence[Tuple[float, float]],
           closes: Sequence[bool] | None = None, lead_s: float = LEAD_S,
           close_match_s: float = CLOSE_MATCH_S) -> List[Tuple[float, float]]:
    """words: [(start, eind)] op volgorde -> zelfde aantal, met verplaatste grenzen.
    closes: per woord of het een regel of zin afsluit. Een pauze hoort daar eerder thuis
    dan na een kort woord ernaast ("... now | I think": pauze vóór "I")."""
    n = len(words)
    if not n:
        return []
    out = [[a + lead_s, b + lead_s] for a, b in words]
    # Grens k ligt tussen woord k-1 en woord k.
    ends = np.array([-np.inf] + [w[1] for w in out])
    starts = np.array([w[0] for w in out] + [np.inf])
    reach = np.full(n + 1, MATCH_S)
    if closes is not None:
        reach[1:][np.asarray(closes, bool)] = close_match_s
    voice_from = 0.0  # einde van de vorige pauze: [voice_from, p] is de spraak vóór deze pauze
    for p, q in quiet:
        q_prev, voice_from = voice_from, q
        dist = np.minimum(np.abs(ends - p), np.abs(starts - p))
        k = int(np.argmin(dist / reach))
        if dist[k] <= reach[k]:
            if k > 0 and p - out[k - 1][0] >= MIN_WORD_S and out[k - 1][1] > p - reach[k]:
                out[k - 1][1] = p + EDGE_S
        else:
            k = int(np.searchsorted(starts, p))
        # Woorden die ruim vóór het einde van de pauze ophouden, terwijl de spraak ervoor geen tekst heeft.
        m = k
        while m < n and out[m][1] <= q - MATCH_S:
            m += 1
        spoken = sum(b - a for a, b in out[k:m])
        if (m > k and ISLAND_MIN_S <= p - q_prev <= spoken + ISLAND_EXTRA_S
                and (k == 0 or out[k - 1][1] <= q_prev + EDGE_S)):
            t, scale = max(0.0, q_prev - EDGE_S), (p - q_prev + 2 * EDGE_S) / spoken
            for j in range(k, m):
                dur = (out[j][1] - out[j][0]) * scale
                out[j][0], out[j][1] = t, t + dur
                t += dur
            k = m
        # Wat erna komt, begint niet in de pauze.
        for j in range(k, n):
            start = q - EDGE_S + (j - k) * MIN_WORD_S
            if out[j][0] >= start or q - out[j][1] >= MAX_PUSH_S:
                break
            out[j][0] = start
            out[j][1] = max(out[j][1], start + MIN_WORD_S)
    return [tuple(w) for w in out]


def refine_segments(segments: Sequence, quiet: Sequence[Tuple[float, float]], duration_s: float) -> None:
    """Pas refine() toe op faster-whisper-segmenten (met words), ter plekke."""
    segments = [s for s in segments if getattr(s, "words", None)]
    words = [w for s in segments for w in s.words]
    closes = [i == len(s.words) - 1 or w.word.strip()[-1:] in tuple(".?!,؟،")
              for s in segments for i, w in enumerate(s.words)]
    for w, (start, end) in zip(words, refine([(w.start, w.end) for w in words], quiet, closes)):
        w.start = round(float(min(start, duration_s)), 3)
        w.end = round(float(min(max(end, start), duration_s)), 3)
    for s in segments:
        s.start, s.end = s.words[0].start, max(w.end for w in s.words)
