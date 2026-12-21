"""Akoestische ijking op AMI: wat doet echte overspraak, en wat doet de anti-lek ermee. Zonder ASR, zonder GPU.

Alles op een raster van 20 ms. Wie spreekt komt uit de woordannotatie (handmatig, AMI 1.6.2).
- solo(j): j spreekt, niemand anders binnen ±MARGE_S;  stil: niemand binnen ±0,5 s.
- Overspraak j → microfoon van i: per aaneengesloten solo-stuk van j (≥ 0,5 s) het vermogen op mic_i t.o.v.
  mic_j, na aftrek van de ruisvloer van elk kanaal (gemeten in de stille stukken). Komt mic_i niet boven zijn
  ruisvloer uit, dan telt het stuk als "onder de ruis" (de waarde is dan een bovengrens). Per microfoonpaar:
  gemiddelde, spreiding, mediaan, P90, P95 en uitschieters (Tukey: buiten Q1 − 1,5·IQR … Q3 + 1,5·IQR).
- Vertraging j → mic_i: GCC-PHAT per solo-stuk ≥ 1 s, binnen ±25 ms; mediaan per paar.
- Anti-lek (masker per sample van het algoritme): per frame "weg" als > 50 % van de samples gedempt is.
  eigen spraak weg = aandeel van de frames waarin de eigenaar woorden heeft dat weg is, apart voor alleen
  (eigenaar alleen), door elkaar (eigenaar + anderen), korte reacties (eigen stuk ≤ 1 s) en zachte reacties
  (eigen stuk ≥ 6 dB onder de mediaan van die spreker); lek weg = aandeel weg van de frames waarin de eigenaar
  zwijgt (±MARGE_S) en een ander spreekt; apart voor 1 en voor ≥ 2 anderen tegelijk.
Annotatietijden zijn niet op de ms precies: aan woordranden liggen fouten van enkele tientallen ms. Daarom zijn de
'eigen spraak weg'-cijfers op echte opnames een bovengrens; de gesimuleerde zijn exact.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
from scipy import ndimage, signal

SR = 16000
HOP = 320                      # 20 ms
MARGE_S = 0.3
MIN_SOLO_S = 0.5


def frames_db(x: np.ndarray) -> np.ndarray:
    n = len(x) // HOP
    p = np.mean(x[: n * HOP].astype(np.float64).reshape(n, HOP) ** 2, axis=1)
    return p


def activiteit(woorden: List[Tuple[float, float, str]], n: int, pad_s: float = 0.0) -> np.ndarray:
    a = np.zeros(n, bool)
    for s, e, _ in woorden:
        a[max(0, int((s - pad_s) * SR / HOP)):min(n, int(np.ceil((e + pad_s) * SR / HOP)))] = True
    return a


def stukken(mask: np.ndarray, min_frames: int) -> List[Tuple[int, int]]:
    lab, k = ndimage.label(mask)
    uit = []
    for sl in ndimage.find_objects(lab):
        a, b = sl[0].start, sl[0].stop
        if b - a >= min_frames:
            uit.append((a, b))
    return uit


def gcc_phat(x: np.ndarray, y: np.ndarray, max_s: float = 0.025) -> float:
    """Vertraging van x t.o.v. y in seconden (positief: x komt later)."""
    n = len(x) + len(y)
    X, Y = np.fft.rfft(x, n), np.fft.rfft(y, n)
    R = X * np.conj(Y)
    R /= np.abs(R) + 1e-12
    cc = np.fft.irfft(R, n)
    m = int(max_s * SR)
    cc = np.concatenate([cc[-m:], cc[: m + 1]])
    return (int(np.argmax(np.abs(cc))) - m) / SR


def statistiek(v: List[float]) -> dict:
    if not v:
        return {"n": 0}
    a = np.asarray(v, float)
    q1, q3 = np.percentile(a, [25, 75])
    iqr = q3 - q1
    uit = a[(a < q1 - 1.5 * iqr) | (a > q3 + 1.5 * iqr)]
    return {"n": int(len(a)), "gemiddeld": round(float(a.mean()), 2), "sd": round(float(a.std(ddof=1)) if len(a) > 1 else 0.0, 2),
            "mediaan": round(float(np.median(a)), 2), "p90": round(float(np.percentile(a, 90)), 2),
            "p95": round(float(np.percentile(a, 95)), 2), "min": round(float(a.min()), 2), "max": round(float(a.max()), 2),
            "q1": round(float(q1), 2), "q3": round(float(q3), 2), "uitschieters": int(len(uit)),
            "uitschieters_waarden": [round(float(x), 1) for x in sorted(uit)][:20]}


@dataclass
class Rooster:
    act: Dict[str, np.ndarray]          # woorden, zonder marge
    breed: Dict[str, np.ndarray]        # met marge
    n: int

    @staticmethod
    def maak(woorden: Dict[str, list], n: int) -> "Rooster":
        return Rooster({a: activiteit(w, n) for a, w in woorden.items()},
                       {a: activiteit(w, n, MARGE_S) for a, w in woorden.items()}, n)

    def solo(self, a: str) -> np.ndarray:
        anderen = np.zeros(self.n, bool)
        for b, x in self.breed.items():
            if b != a:
                anderen |= x
        return self.act[a] & ~anderen

    def stil(self) -> np.ndarray:
        s = np.zeros(self.n, bool)
        for w in self.act.values():
            s |= ndimage.binary_dilation(w, iterations=int(0.5 * SR / HOP))
        return ~s

    def aantal_anderen(self, a: str) -> np.ndarray:
        return sum((x.astype(int) for b, x in self.act.items() if b != a), np.zeros(self.n, int))


def overspraak(audio: Dict[str, np.ndarray], woorden: Dict[str, list], met_vertraging: bool = True) -> dict:
    """Per paar 'j->i': overspraak in dB (per solo-stuk) + vertraging. audio: {agent: signaal}."""
    n = min(len(x) for x in audio.values()) // HOP
    P = {a: frames_db(x)[:n] for a, x in audio.items()}
    r = Rooster.maak(woorden, n)
    stil = r.stil()
    vloer = {a: float(np.median(P[a][stil])) if stil.sum() > 50 else float(np.percentile(P[a], 5)) for a in audio}
    uit = {"ruisvloer_dbfs": {a: round(10 * np.log10(v + 1e-20), 1) for a, v in vloer.items()},
           "stil_s": round(stil.sum() * HOP / SR, 1), "paren": {}}
    snr = {}
    for j in audio:
        st = stukken(r.solo(j), int(MIN_SOLO_S * SR / HOP))
        eig = [10 * np.log10(max(P[j][a:b].mean() - vloer[j], 1e-20) / vloer[j]) for a, b in st]
        snr[j] = statistiek(eig)
        for i in audio:
            if i == j:
                continue
            waarden, onder, vert = [], 0, []
            for a, b in st:
                pi, pj = P[i][a:b].mean() - vloer[i], P[j][a:b].mean() - vloer[j]
                if pj <= 0:
                    continue
                if pi <= 0.1 * vloer[i]:                      # < 0,4 dB boven de vloer: niet te meten
                    onder += 1
                    pi = 0.1 * vloer[i]
                waarden.append(10 * np.log10(pi / pj))
                if met_vertraging and b - a >= int(1.0 * SR / HOP):
                    xi, xj = audio[i][a * HOP:b * HOP], audio[j][a * HOP:b * HOP]
                    vert.append(gcc_phat(xi, xj) * 1000)
            s = statistiek(waarden)
            s["onder_ruis"] = onder
            s["vertraging_ms"] = statistiek(vert) if vert else {"n": 0}
            uit["paren"][f"{j}->{i}"] = s
    uit["eigen_snr_db"] = snr
    return uit


def antilek_echt(audio: Dict[str, np.ndarray], woorden: Dict[str, list], maskers: Dict[str, np.ndarray]) -> dict:
    """Wat doet een masker op echte opnames (annotatie als waarheid voor wie spreekt)."""
    n = min(len(x) for x in audio.values()) // HOP
    r = Rooster.maak(woorden, n)
    uit = {}
    for a in audio:
        m = np.asarray(maskers[a], bool)[: n * HOP].reshape(n, HOP)
        weg = (~m).mean(axis=1) > 0.5
        P = frames_db(audio[a])[:n]
        eigen = r.act[a]
        anderen = r.aantal_anderen(a)
        res = {}

        def aandeel(sel):
            k = int(sel.sum())
            return {"frames": k, "weg": round(float(weg[sel].mean()), 4) if k else None}

        res["eigen_alles"] = aandeel(eigen)
        res["eigen_alleen"] = aandeel(eigen & (anderen == 0))
        res["eigen_door_elkaar"] = aandeel(eigen & (anderen >= 1))
        res["lek_1_ander"] = aandeel(~r.breed[a] & (anderen == 1))
        res["lek_2plus_anderen"] = aandeel(~r.breed[a] & (anderen >= 2))
        res["niemand"] = aandeel(r.stil())
        # eigen stukken (woorden met gaten < 0,5 s samengevoegd)
        st = stukken(ndimage.binary_closing(eigen, iterations=int(0.25 * SR / HOP)) | eigen, 1)
        niveaus = [10 * np.log10(P[x:y].mean() + 1e-20) for x, y in st]
        med = float(np.median(niveaus)) if niveaus else 0.0
        kort, zacht = [], []
        for (x, y), lv in zip(st, niveaus):
            f = float(weg[x:y][eigen[x:y]].mean()) if eigen[x:y].any() else 0.0
            if (y - x) * HOP / SR <= 1.0:
                kort.append(f)
            if lv <= med - 6:
                zacht.append(f)
        for naam, v in (("korte_reacties", kort), ("zachte_reacties", zacht)):
            res[naam] = {"aantal": len(v), "gemiddeld_weg": round(float(np.mean(v)), 4) if v else None,
                         "aangetast_30pct": int(sum(x > 0.3 for x in v)),
                         "geheel_weg_90pct": int(sum(x > 0.9 for x in v))}
        uit[a] = res
    return uit


def woordstukken(woorden: List[Tuple[float, float, str]], gat_s: float = 0.5) -> List[Tuple[float, float, str]]:
    """Woorden samenvoegen tot stukken (gat < gat_s): de intervallen voor bron.Gesprek."""
    uit: List[list] = []
    for s, e, w in sorted(woorden):
        if uit and s - uit[-1][1] < gat_s:
            uit[-1][1] = max(uit[-1][1], e)
            uit[-1][2].append((s, e, w))
        else:
            uit.append([s, e, [(s, e, w)]])
    return [(a, b, ws) for a, b, ws in uit]
