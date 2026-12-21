"""ASR-meting met de echte keten van Trivias, op echte AMI-spraak en op de virtuele gesprekken. Alleen lezen: de
app en het lekmodel blijven ongewijzigd; stappen gaan uit via benchmark.lagen (zoals in de FLEURS-meting).

    python -m gehoorkamer.asr_meting echt --uit MAP [--deel 0 --delen 2]
    python -m gehoorkamer.asr_meting sim  --uit MAP [--deel 0 --delen 2]

Echt (ijkvergaderingen, per spreker):
  H-L2 / H-L3-geen / H-L3            headset: kaal model, ons Ververs-pad zonder en met anti-lek
  D-L2 / D-L3-geen / D-L3            dasspeld: idem
  D-L3-streng / D-L3-mild            dasspeld, meetvarianten van het lekmodel (alleen voor de richtingsvraag)
  D-L3-zonder-<stap>                 dasspeld, Ververs-pad met anti-lek maar één stap uit
Sim (gekozen opstelling, met gecontroleerde overlap), identiek geluid per paar:
  O (geen lek, geen anti-lek) / O1 (geen lek, anti-lek) / L0 (lek, geen anti-lek) / L1 (lek, anti-lek)
  L1-streng / L1-mild
De maskers komen uit `ami_meting maskers` (echt) en `ami_meting ijking` (sim). Uitvoer per taak een JSON met
segmenten mét woordtijden (opgevangen uit de decoder, zonder iets aan de uitkomst te veranderen).
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import List, Optional

import numpy as np

from benchmark import lagen as L
from benchmark.score import MARKER

from . import ami
from .ami_meting import laad_maskers

MODEL, TAAL = "large-v3", "en"
STAPPEN_LOS = ("vad", "splitsen", "hervatten", "dekking", "nabewerking")


def taken_echt() -> List[dict]:
    t = []
    for m in ami.IJKING:
        for a in sorted(ami.sprekers(m)):
            for naam, soort, laag, uit, var in (
                    [("H-L2", "Headset", 2, (), None), ("H-L3-geen", "Headset", 3, (), None),
                     ("H-L3", "Headset", 3, (), "trivias"),
                     ("D-L2", "Lapel", 2, (), None), ("D-L3-geen", "Lapel", 3, (), None),
                     ("D-L3", "Lapel", 3, (), "trivias"), ("D-L3-streng", "Lapel", 3, (), "streng"),
                     ("D-L3-mild", "Lapel", 3, (), "mild")]
                    + [(f"D-L3-zonder-{s}", "Lapel", 3, (s,), "trivias") for s in STAPPEN_LOS]):
                t.append({"bron": "echt", "m": m, "kanaal": a, "naam": naam, "soort": soort, "laag": laag,
                          "uit": list(uit), "variant": var})
    return t


def taken_validatie() -> List[dict]:
    """Productverbetering 1 (docs/reviews/2026-12-21-voorstel-antilek-min4db.md): Ververs-pad op de onafhankelijke
    validatievergaderingen, zonder anti-lek, huidig, variant (-4/2) en alleen de grens (-4/4); dasspeld en headset."""
    t = []
    for m in ami.VALIDATIE:
        for a in sorted(ami.sprekers(m)):
            for x, soort in (("D", "Lapel"), ("H", "Headset")):
                for naam, var in ((f"{x}-L3-geen", None), (f"{x}-L3", "trivias"), (f"{x}-L3-streng", "streng"),
                                  (f"{x}-L3-grens", "grens"), (f"{x}-L3-tol", "tol")):
                    t.append({"bron": "validatie", "m": m, "kanaal": a, "naam": naam, "soort": soort, "laag": 3,
                              "uit": [], "variant": var})
    return t


def taken_sim() -> List[dict]:
    t = []
    for m in ami.IJKING:
        for a in sorted(ami.sprekers(m)):
            for naam, cond, var in (("O", "O", None), ("O1", "O", "trivias"), ("L0", "L", None), ("L1", "L", "trivias"),
                                    ("L1-streng", "L", "streng"), ("L1-mild", "L", "mild")):
                t.append({"bron": "sim", "m": m, "kanaal": a, "naam": naam, "soort": cond, "laag": 3, "uit": [],
                          "variant": var})
    return t


def _audio_en_masker(taak: dict, uit: Path):
    m, a = taak["m"], taak["kanaal"]
    if taak["bron"] in ("echt", "validatie"):
        x = ami.lees(ami.bronmap() / "audio" / m / f"{m}.{taak['soort']}-{ami.sprekers(m)[a].kanaal}.wav")
        mp = uit / taak["bron"] / m / f"masker_{taak['soort']}_{taak['variant']}.npz"
        sleutel = a
    else:
        x = ami.lees(uit / "sim" / m / taak["soort"] / f"mic_{a}.wav")
        mp = uit / "sim" / m / f"masker_{taak['soort']}_{taak['variant']}.npz"
        sleutel = f"mic_{a}"
    masker = None
    if taak["variant"]:
        masker = laad_maskers(mp)[sleutel]
        n = min(len(masker), len(x))
        x, masker = x[:n], masker[:n]
    return x, masker


def transcribeer(asr, audio: np.ndarray, laag: int, uit=(), masker: Optional[np.ndarray] = None) -> List[dict]:
    """Segmenten zoals de keten ze geeft, met de woorden (tijd + tekst) die de decoder erbij leverde."""
    woorden = []
    if laag == 2:
        segs, _ = asr.model.transcribe(audio, **L.opties(asr, TAAL))
        rijen = []
        for s in segs:
            ws = [(float(w.start), float(w.end), w.word) for w in (s.words or [])]
            woorden += ws
            if (s.text or "").strip():
                rijen.append({"start": float(s.start), "end": float(s.end), "text": s.text.strip(), "geaccepteerd": None})
    else:
        orig = asr._decode

        def opvangen(*a, **k):
            segs, cov, ruis = orig(*a, **k)
            segs = list(segs)
            for s in segs:
                woorden.extend((float(w.start), float(w.end), w.word) for w in (getattr(s, "words", None) or []))
            return segs, cov, ruis
        asr._decode = opvangen
        try:
            rijen = L.laag3(asr, audio, TAAL, uit=uit, masker=masker)
        finally:
            del asr._decode
    woorden.sort()
    for r in rijen:
        if r["text"].strip() == MARKER:
            r["woorden"] = []
            continue
        r["woorden"] = [w for w in woorden if r["start"] - 0.02 <= (w[0] + w[1]) / 2 <= r["end"] + 0.02]
    return rijen


def draai(soort: str, uit: Path, deel: int = 0, delen: int = 1) -> None:
    taken = {"echt": taken_echt, "sim": taken_sim, "validatie": taken_validatie}[soort]()
    asr = L.maak_asr(MODEL, TAAL)
    for i, t in enumerate(taken):
        if i % delen != deel:
            continue
        pad = uit / "hyp" / t["bron"] / t["m"] / t["naam"] / f"{t['kanaal']}.json"
        if pad.exists():
            continue
        t0 = time.time()
        x, masker = _audio_en_masker(t, uit)
        rijen = transcribeer(asr, x, t["laag"], tuple(t["uit"]), masker)
        pad.parent.mkdir(parents=True, exist_ok=True)
        tmp = pad.with_suffix(".tmp")
        tmp.write_text(json.dumps({"taak": t, "model": MODEL, "audio_s": round(len(x) / ami.SR, 2),
                                   "gemaskeerd_aandeel": round(float((~masker).mean()), 4) if masker is not None else 0.0,
                                   "rekentijd_s": round(time.time() - t0, 1), "segmenten": rijen}, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(pad)
        print(f"{i + 1}/{len(taken)} {t['bron']} {t['m']} {t['naam']} {t['kanaal']} {time.time() - t0:.0f}s", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("soort", choices=["echt", "sim", "validatie"])
    ap.add_argument("--uit", required=True)
    ap.add_argument("--deel", type=int, default=0)
    ap.add_argument("--delen", type=int, default=1)
    a = ap.parse_args()
    draai(a.soort, Path(a.uit), a.deel, a.delen)


if __name__ == "__main__":
    main()
