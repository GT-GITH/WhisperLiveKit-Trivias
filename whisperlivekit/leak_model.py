"""Lekmodel: welk geluid op microfoon i is volledig verklaard door de andere sprekers?

Per paar microfoons wordt gemeten hoe hard spreker j op microfoon i doorklinkt. Daarmee is
per moment het verwachte lekniveau bekend. Alleen geluid dat daar niet bovenuit komt, is
lek; is er meer te horen, dan spreekt de eigen spreker (ook) en blijft het staan. Een vaste
"wie is het hardst"-regel gooit juist een zachte spreker weg die door een ander heen praat.

Alles in dB op een raster van HOP_MS. Puur numpy/scipy, wijzigt nooit de invoer.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
from scipy import ndimage, signal

logger = logging.getLogger("whisperlivekit.leak_model")

HOP_MS = 20
MAX_LAG_S = 5.0
MIN_PROMINENCE = 2.0      # piek t.o.v. de beste andere piek (> 0,3 s ernaast); lek: 3,6-19, toeval: tot 1,5
TOLERANCE_DB = 4.0        # zoveel boven het verwachte lek = eigen spraak
DECAY_DB_PER_S = 80.0     # uitsterven van galm (RT60 = 0,75 s)
MAX_GAIN_DB = -7.0        # lekt er meer, dan niet ingrijpen: bij -5 dB vielen eigen woorden weg
MIN_EVIDENCE_S = 3.0
FLOOR_DB = 8.0            # zoveel boven de kamerruis telt als spraak (alleen voor de marge)
# Twee stemmen vallen zelden in dezelfde toonhoogtes samen: een zachte spreker die in het
# totaal verdwijnt onder een luide, steekt er per band vaak nog bovenuit.
BAND_EDGES_HZ = (100, 250, 450, 750, 1200, 1900, 3000, 4600, 7000)
BAND_TOLERANCE_DB = 7.0
MIN_BANDS = 1
BLOCK_S, CONTEXT_S = 600, 10  # zie leak_masks()
OPEN_MS, MARGIN_MS = 80, 200  # kortste eigen spraak; marge eromheen
BRIDGE_MS = 600           # kortere gaten tussen eigen spraak blijven open: geen gaten in een zin


INSTELLINGEN = ("HOP_MS", "MAX_LAG_S", "MIN_PROMINENCE", "TOLERANCE_DB", "DECAY_DB_PER_S", "MAX_GAIN_DB",
                "MIN_EVIDENCE_S", "FLOOR_DB", "BAND_EDGES_HZ", "BAND_TOLERANCE_DB", "MIN_BANDS", "BLOCK_S",
                "CONTEXT_S", "OPEN_MS", "MARGIN_MS", "BRIDGE_MS")


def beschrijving() -> dict:
    """Welk lekmodel met welke instellingen een masker maakte (ADR-001, invariant 6): naam, versie
    (sha256 van deze broncode, regeleinden genormaliseerd, eerste 16 tekens) en de instellingen."""
    bron = Path(__file__).read_bytes().replace(b"\r\n", b"\n")
    g = globals()
    return {"model": "leak_model", "versie": hashlib.sha256(bron).hexdigest()[:16],
            "instellingen": {k: list(g[k]) if isinstance(g[k], tuple) else g[k] for k in INSTELLINGEN}}


def level_db(audio: np.ndarray, sr: int = 16000) -> np.ndarray:
    """Niveau per HOP_MS, gemeten over 60 ms."""
    hop = sr * HOP_MS // 1000
    n = -(-len(audio) // hop)
    power = np.add.reduceat(audio.astype(np.float64) ** 2, np.arange(0, len(audio), hop)) / hop if n else np.zeros(0)
    return 10 * np.log10(ndimage.uniform_filter1d(power, 3) + 1e-10)


def band_levels_db(audio: np.ndarray, sr: int = 16000) -> np.ndarray:
    """(banden, frames): niveau per toonhoogteband, zelfde raster als level_db()."""
    hop, win = sr * HOP_MS // 1000, sr * 3 * HOP_MS // 1000
    n = -(-len(audio) // hop)
    x = np.pad(audio.astype(np.float32), (hop, win))
    window = np.hanning(win).astype(np.float32)
    bins = [int(round(f * win / sr)) for f in BAND_EDGES_HZ]
    out = np.zeros((len(bins) - 1, n))
    for k in range(0, n, 4000):  # in stukken: een blok van 10 minuten past anders niet zuinig in het geheugen
        idx = np.arange(k, min(n, k + 4000))[:, None] * hop + np.arange(win)
        power = np.abs(np.fft.rfft(x[idx] * window, axis=1)) ** 2 / win ** 2
        out[:, k:k + 4000] = np.add.reduceat(power[:, :bins[-1]], bins[:-1], axis=1).T
    return 10 * np.log10(out + 1e-12)


def find_lag(a: np.ndarray, b: np.ndarray) -> Tuple[int, float]:
    """(lag, prominentie): b[t] hoort bij a[t + lag]. Op het snelle verloop van het niveau in
    dB, zodat ook zacht lek meetelt; het lineaire niveau zag alleen hard lek."""
    def prep(x):
        x = np.maximum(x, np.percentile(x, 95) - 45)
        x = x - ndimage.uniform_filter1d(x, int(500 / HOP_MS))
        return x / (np.linalg.norm(x) + 1e-9)
    a, b = prep(a), prep(b)
    corr = signal.correlate(a, b, mode="full", method="fft")
    lags = np.arange(-len(b) + 1, len(a))
    ok = np.abs(lags) <= MAX_LAG_S * 1000 / HOP_MS
    corr, lags = corr[ok], lags[ok]
    k = int(np.argmax(corr))
    rest = corr[np.abs(lags - lags[k]) > 300 / HOP_MS]
    return int(lags[k]), float(corr[k] / max(1e-9, rest.max())) if len(rest) else 0.0


def smear(level: np.ndarray) -> np.ndarray:
    """Hoogste niveau binnen +-60 ms, daarna uitstervend als galm."""
    out = ndimage.maximum_filter1d(level, 7)
    step = DECAY_DB_PER_S * HOP_MS / 1000
    ramp = np.arange(len(out)) * step
    return np.maximum.accumulate(out + ramp) - ramp


def _block_masks(audio_by_channel: Dict[str, np.ndarray], sr: int = 16000, session_id: str = "",
                 tolerance_db: float = TOLERANCE_DB) -> Dict[str, np.ndarray]:
    """{kanaal: keep-mask}, even lang als de audio. Kanalen die niet betrouwbaar uit te lijnen
    zijn, doen niet mee en blijven volledig open."""
    chans = list(audio_by_channel)
    keep = {c: np.ones(len(a), bool) for c, a in audio_by_channel.items()}
    levels = {c: level_db(a, sr) for c, a in audio_by_channel.items() if len(a) >= sr}
    if len(levels) < 2:
        return keep
    # Uitlijnen: elk kanaal via het sterkste paar met een al geplaatst kanaal.
    pairs = {(a, b): find_lag(levels[a], levels[b]) for i, a in enumerate(levels) for b in list(levels)[i + 1:]}
    (first, _), _best = max(pairs.items(), key=lambda kv: kv[1][1])
    pos = {first: 0}
    while True:
        cand = [(p, b, pos[a] + lag) for (a, b), (lag, p) in pairs.items() if a in pos and b not in pos]
        cand += [(p, a, pos[b] - lag) for (a, b), (lag, p) in pairs.items() if b in pos and a not in pos]
        cand = [c for c in cand if c[0] >= MIN_PROMINENCE]
        if not cand:
            break
        _, c, at = max(cand)
        pos[c] = at
    logger.info(f"[LEAK] session={session_id} paren={ {k: (v[0] * HOP_MS, round(v[1], 2)) for k, v in pairs.items()} } "
                f"uitgelijnd={ {c: p * HOP_MS for c, p in pos.items()} } niet={[c for c in chans if c not in pos]}")
    if len(pos) < 2:
        return keep
    names, base = list(pos), min(pos.values())
    total = max(pos[c] - base + len(levels[c]) for c in names)
    grid = np.full((len(names), total), -100.0)
    for i, c in enumerate(names):
        grid[i, pos[c] - base:pos[c] - base + len(levels[c])] = levels[c]
    wide = np.array([smear(g) for g in grid])
    loud = np.array([g > np.percentile(g, 95) - 20 for g in grid])
    expected = np.zeros_like(grid)
    bands = np.full((len(names), len(BAND_EDGES_HZ) - 1, total), -120.0)
    for i, c in enumerate(names):
        at = pos[c] - base
        bands[i, :, at:at + len(levels[c])] = band_levels_db(audio_by_channel[c], sr)
    bands_wide = np.array([[smear(b) for b in x] for x in bands])
    bands_expected = np.zeros_like(bands)
    for i, c in enumerate(names):
        for j, d in enumerate(names):
            if i == j:
                continue
            rest = np.max(np.delete(grid, j, axis=0), axis=0)
            frames = loud[j] & (grid[j] > rest + 2) & (grid[i] > -99)
            if frames.sum() * HOP_MS < MIN_EVIDENCE_S * 1000:
                continue
            gain = float(np.median((grid[i] - grid[j])[frames]))
            logger.info(f"[LEAK] session={session_id} {d} klinkt op {c} door met {gain:.1f} dB")
            if gain <= MAX_GAIN_DB:
                expected[i] += 10 ** ((wide[j] + gain) / 10)
                for b in range(bands.shape[1]):
                    strong = frames & (bands[j, b] > np.percentile(bands[j, b][frames], 50))
                    band_gain = float(np.median((bands[i, b] - bands[j, b])[strong]))
                    bands_expected[i, b] += 10 ** ((bands_wide[j, b] + band_gain) / 10)
    for i, c in enumerate(names):
        own = grid[i] > 10 * np.log10(expected[i] + 1e-12) + tolerance_db
        own = ndimage.binary_opening(own, np.ones(OPEN_MS // HOP_MS))
        # Kamerruis komt in elke stilte boven het verwachte lek uit. Die blijft open, maar krijgt
        # geen marge: anders klinkt aan elke rand een flard van andermans zin door.
        heard = grid[i][grid[i] > -99]
        floor = min(np.percentile(heard, 10), np.percentile(heard, 95) - 30)
        speech = ndimage.binary_opening(own & (grid[i] > floor + FLOOR_DB), np.ones(OPEN_MS // HOP_MS))
        speech = ndimage.binary_dilation(speech, np.ones(2 * MARGIN_MS // HOP_MS + 1))
        floors = np.percentile(bands[i][:, grid[i] > -99], 10, axis=1)[:, None]
        above = (bands[i] > 10 * np.log10(bands_expected[i] + 1e-13) + BAND_TOLERANCE_DB) & (bands[i] > floors + FLOOR_DB)
        voice = ndimage.binary_opening(above.sum(axis=0) >= MIN_BANDS, np.ones(OPEN_MS // HOP_MS))
        speech |= ndimage.binary_dilation(voice, np.ones(2 * MARGIN_MS // HOP_MS + 1))
        own |= speech | ndimage.binary_closing(speech, np.ones(BRIDGE_MS // HOP_MS))
        at = pos[c] - base
        keep[c] = np.repeat(own[at:at + len(levels[c])], sr * HOP_MS // 1000)[:len(audio_by_channel[c])]
    return keep


def leak_masks(audio_by_channel: Dict[str, np.ndarray], sr: int = 16000, session_id: str = "") -> Dict[str, np.ndarray]:
    """{kanaal: keep-mask} voor een hele opname, per blok van 10 minuten opnieuw uitgelijnd en
    gemeten: microfoonklokken lopen in een lang gehoor uit elkaar, en mensen verschuiven."""
    keep = {c: np.ones(len(a), bool) for c, a in audio_by_channel.items()}
    longest = max((len(a) for a in audio_by_channel.values()), default=0)
    block, ctx = BLOCK_S * sr, CONTEXT_S * sr
    starts = list(range(0, longest, block))
    if len(starts) > 1 and longest - starts[-1] < block // 2:
        starts.pop()  # kort restje hoort bij het vorige blok
    for k, a in enumerate(starts):
        b = starts[k + 1] if k + 1 < len(starts) else longest
        lo = max(0, a - ctx)
        masks = _block_masks({c: x[lo:b + ctx] for c, x in audio_by_channel.items()}, sr, f"{session_id}@{a // sr}s")
        for c, m in masks.items():
            part = m[a - lo:b - lo]
            keep[c][a:a + len(part)] = part
    return keep
