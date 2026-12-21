"""Draai lagen en varianten op een selectie en schrijf de resultaten weg (buiten git).

    python -m benchmark.run --set benchmark/sets/nl_cgn_dev.json --model large-v3 --varianten alles \
        --uit /workspace/bench_results [--data /workspace/bench_data] [--apparaat cuda]

--varianten: basis (L1, L2, L3) | zonder (+ L3 zonder één stap) | trap (+ trap van niets naar alles) | alles
Uitvoer in <uit>/<set>/<tijdstempel>/: run.json (herkomst), <variant>/hyp.jsonl, <variant>/per_uiting.json,
<variant>/beoordelen.jsonl (afwijkingen zonder vinkje), samenvatting.json en samenvatting.md.
Een blinde set wordt geweigerd (zie manifest.weiger_blind).
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import platform
import shutil
import subprocess
import threading
import time
import wave
from pathlib import Path
from typing import Dict, List

import numpy as np

from . import lagen as L
from . import normaliseer as N
from . import score as S
from .manifest import Selectie, controleer_audio, laad_referenties, weiger_blind

ROOT = Path(__file__).resolve().parent.parent


def lees_wav(pad: Path) -> np.ndarray:
    with wave.open(str(pad)) as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
            raise ValueError(f"{pad}: geen 16 kHz mono s16le (zet om met benchmark.bronnen.naar_wav16k)")
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def git_stand() -> dict:
    def g(*a):
        try:
            return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:
            return None
    return {"commit": g("rev-parse", "HEAD"), "gewijzigd": bool(g("status", "--porcelain", "--", "whisperlivekit", "benchmark"))}


def model_herkomst(model: str) -> dict:
    import hashlib
    uit = {"model": model}
    pad = Path(model)
    if not pad.exists():
        try:
            from faster_whisper.utils import download_model
            pad = Path(download_model(model, local_files_only=True))
        except Exception:
            return uit
    h = hashlib.sha256()
    for f in sorted(p for p in pad.rglob("*") if p.is_file()):
        h.update(f.name.encode())
        with open(f, "rb") as fh:
            for blok in iter(lambda: fh.read(1 << 22), b""):
                h.update(blok)
    uit.update({"map": str(pad), "sha256": h.hexdigest()})
    return uit


class GpuMeter:
    """Piek GPU-geheugen via nvidia-smi (CTranslate2 gebruikt geen torch-allocator)."""

    def __init__(self):
        self.piek_mib, self.naam, self._stop = None, None, threading.Event()
        self.smi = shutil.which("nvidia-smi")

    def __enter__(self):
        if self.smi:
            try:
                self.naam = subprocess.run([self.smi, "--query-gpu=name,driver_version", "--format=csv,noheader"],
                                           capture_output=True, text=True, timeout=10).stdout.strip()
            except Exception:
                self.smi = None
            threading.Thread(target=self._meet, daemon=True).start()
        return self

    def _meet(self):
        while not self._stop.wait(0.5):
            try:
                v = subprocess.run([self.smi, "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True, timeout=5).stdout.split()
                if v:
                    self.piek_mib = max(self.piek_mib or 0, int(v[0]))
            except Exception:
                pass

    def __exit__(self, *a):
        self._stop.set()


def draai(sel_pad: Path, model: str, soort: str, uit_map: Path, data: str = None, open_blind: str = None,
          asr=None, varianten_filter: List[str] = None) -> Path:
    sel = Selectie.laden(sel_pad)
    weiger_blind(sel, open_blind, uit_map / "blind_geopend.jsonl")
    refs = laad_referenties(sel, data)
    audio_pad = controleer_audio(sel, data)
    audio = {oid: lees_wav(p) for oid, p in audio_pad.items()}
    per_opname: Dict[str, list] = {}
    for u in sel.uitingen:
        per_opname.setdefault(u.opname, []).append(u)
    talen = {u.taal for u in sel.uitingen}
    if len(talen) != 1:
        raise ValueError(f"één taal per selectie verwacht, gevonden: {talen}")
    taal = talen.pop()
    soorten_spraak = {u.soort for u in sel.uitingen}
    if len(soorten_spraak) != 1:
        raise ValueError(f"één soort spraak per selectie verwacht (voorgelezen en spontaan nooit samen), "
                         f"gevonden: {soorten_spraak}")
    groepen: Dict[str, Dict[str, str]] = {}
    for o in sel.opnames:
        if o.groep:
            groepen.setdefault(o.groep, {})[o.kanaal or o.id] = o.id
    maskers: Dict[str, np.ndarray] = {}
    for g, kan in groepen.items():
        for k, m in L.lek_maskers({k: audio[oid] for k, oid in kan.items()}).items():
            maskers[kan[k]] = m
    if asr is None:
        asr = L.maak_asr(model, taal)
    stempel = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
    doel = uit_map / sel.naam / stempel
    doel.mkdir(parents=True, exist_ok=True)
    duur_s = sum(o.duur_s for o in sel.opnames)
    lijst = L.varianten(soort, met_lek=bool(groepen))
    if varianten_filter:
        lijst = [v for v in lijst if v[0] in varianten_filter]
    samenvatting, per_uiting = {}, {}
    with GpuMeter() as gpu:
        for naam, laag, uit in lijst:
            vmap = doel / naam.replace(":", "_").replace("+", "-")
            vmap.mkdir(parents=True, exist_ok=True)
            t0 = time.perf_counter()
            hyps = {}
            for o in sel.opnames:
                if laag == 1:
                    hyps[o.id] = L.laag1(asr, audio[o.id], per_opname.get(o.id, []), taal)
                elif laag == 2:
                    hyps[o.id] = L.laag2(asr, audio[o.id], taal)
                else:
                    hyps[o.id] = L.laag3(asr, audio[o.id], taal, uit, maskers.get(o.id))
            rekentijd = time.perf_counter() - t0
            scores = {o.id: S.scoor_opname(per_opname.get(o.id, []), refs, hyps[o.id], taal, o.negeer)
                      for o in sel.opnames}
            with open(vmap / "hyp.jsonl", "w", encoding="utf-8") as f:
                for oid, segs in hyps.items():
                    for s in segs:
                        f.write(json.dumps({"opname": oid, **s}, ensure_ascii=False) + "\n")
            per_uiting[naam] = {k: v for sc in scores.values() for k, v in sc["per_uiting"].items()}
            (vmap / "per_uiting.json").write_text(json.dumps(per_uiting[naam]), encoding="utf-8")
            with open(vmap / "beoordelen.jsonl", "w", encoding="utf-8") as f:
                for sc in scores.values():
                    for a in sc["afwijkingen"] + [{**v, "soort": "verzonnen"} for v in sc["verzonnen"]]:
                        f.write(json.dumps({k: v for k, v in a.items() if k != "geaccepteerd"}, ensure_ascii=False) + "\n")
            groepering: Dict[tuple, list] = {}
            for o in sel.opnames:
                us = per_opname.get(o.id, [])
                if us:
                    groepering.setdefault((us[0].taal, us[0].dialect or "-", us[0].soort), []).append(o)
            samenvatting[naam] = {"laag": laag, "uit": list(uit), "totaal": S.samenvatten(
                sel.uitingen, scores, duur_s, rekentijd), "per_groep": {
                "/".join(k): S.samenvatten([u for o in ops for u in per_opname[o.id]], {o.id: scores[o.id] for o in ops},
                                           sum(o.duur_s for o in ops), rekentijd * sum(o.duur_s for o in ops) / duur_s)
                for k, ops in groepering.items()}}
    run = {"set": sel.naam, "set_sha256": sel.sha256(), "split": sel.split, "bron": sel.bron,
           "normalisatie": {"versie": N.VERSIE, "vingerafdruk": N.vingerafdruk()},
           "git": git_stand(), "model": model_herkomst(model) if isinstance(model, str) else {"model": str(model)},
           "decodeeropties": {k: v for k, v in L.opties(asr, taal).items()},
           "apparaat": {"device": getattr(asr, "device", None), "compute_type": getattr(asr, "compute_type", None),
                        "gpu": gpu.naam, "piek_gpu_mib": gpu.piek_mib, "platform": platform.platform(),
                        "cpu": platform.processor(), "threads": os.cpu_count()},
           "soort_spraak": soorten_spraak.pop(), "versies": _versies(), "pakketten": _pakketten(),
           "python": platform.python_version(), "audio_s": duur_s, "varianten": [v[0] for v in lijst], "tijd": stempel}
    run["stappen"] = analyseer_stappen(samenvatting, per_uiting, sel.uitingen)
    (doel / "run.json").write_text(json.dumps(run, indent=1, ensure_ascii=False), encoding="utf-8")
    (doel / "samenvatting.json").write_text(json.dumps(samenvatting, indent=1, ensure_ascii=False), encoding="utf-8")
    (doel / "samenvatting.md").write_text(verslag(run, samenvatting), encoding="utf-8")
    return doel


def _pakketten() -> list:
    """Volledige lijst geïnstalleerde pakketten (zoals pip freeze): een meting is alleen te herhalen met dezelfde set."""
    from importlib import metadata
    return sorted(f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions() if d.metadata["Name"])


def _versies() -> dict:
    uit = {}
    for m in ("faster_whisper", "ctranslate2", "onnxruntime", "numpy"):
        try:
            uit[m] = __import__(m).__version__
        except Exception:
            uit[m] = None
    return uit


def _oordeel(ivs: list) -> str:
    """ivs: 95 %-intervallen van 'WER zonder de stap − WER met de stap' (positief = de stap helpt)."""
    ivs = [iv for iv in ivs if iv]
    if not ivs:
        return "niet te bepalen (te weinig sprekers voor een interval)"
    if all(iv[0] > 0 for iv in ivs):
        return "winst"
    if all(iv[1] < 0 for iv in ivs):
        return "verlies"
    if all(iv[0] <= 0 <= iv[1] for iv in ivs):
        return "geen meetbaar effect"
    return "niet eenduidig: het effect hangt af van welke andere stappen aan staan (interactie)"


def analyseer_stappen(sam: dict, per_uiting: dict, uitingen) -> dict:
    """Per stap twee metingen van hetzelfde effect, gepaard over dezelfde uitingen:
    - 'zonder': L3 met alles aan, alleen deze stap uit;
    - 'trap': de stap erbij, met alleen de eerdere stappen aan.
    Wijzen beide dezelfde kant op (intervallen), dan is het oordeel eenduidig; anders hangt het effect af van
    andere stappen en zegt deze meting niet welke stap 'het' doet."""
    from .vergelijk import gepaard
    trap = sorted((n for n in sam if n.startswith("trap")), key=lambda n: int(n[4:].split(":")[0]))
    trap_volgorde = trap + (["L3"] if "L3" in sam else [])
    uit = {}
    for stap in L.STAPPEN:
        r = {"onderdeel": L.ONDERDEEL[stap]}
        zn = f"L3-zonder-{stap}"
        if zn in sam and "L3" in sam:
            g = gepaard(per_uiting["L3"], per_uiting[zn], uitingen, bootstrap=1000)
            r["zonder"] = {"wer_verschil": g["verschil"], "wer_95": g["verschil_95"],
                           "gemist_verschil": g["gemist_b"] - g["gemist_a"],
                           "verzonnen_woorden_verschil": sam[zn]["totaal"]["verzonnen_woorden"]
                           - sam["L3"]["totaal"]["verzonnen_woorden"],
                           "rekentijd_verschil_s": sam[zn]["totaal"]["rekentijd_s"] - sam["L3"]["totaal"]["rekentijd_s"]}
        for i, n in enumerate(trap_volgorde[:-1]):
            volgende = trap_volgorde[i + 1]
            erbij = sam[n]["uit"][0] if sam[n]["uit"] else None
            if erbij == stap:
                g = gepaard(per_uiting[volgende], per_uiting[n], uitingen, bootstrap=1000)
                r["trap"] = {"van": n, "naar": volgende, "wer_verschil": g["verschil"], "wer_95": g["verschil_95"],
                             "gemist_verschil": g["gemist_b"] - g["gemist_a"],
                             "verzonnen_woorden_verschil": sam[n]["totaal"]["verzonnen_woorden"]
                             - sam[volgende]["totaal"]["verzonnen_woorden"]}
        if "zonder" in r or "trap" in r:
            r["oordeel_wer"] = _oordeel([r.get(k, {}).get("wer_95") for k in ("zonder", "trap") if k in r])
            gm = [r[k]["gemist_verschil"] for k in ("zonder", "trap") if k in r]
            r["oordeel_gemist"] = ("stap voorkomt gemiste uitingen" if all(x > 0 for x in gm) else
                                   "stap veroorzaakt gemiste uitingen" if all(x < 0 for x in gm) else
                                   "geen verschil" if all(x == 0 for x in gm) else "niet eenduidig (interactie)")
            uit[stap] = r
    return uit


def _p(x):
    return "–" if x is None else f"{100 * x:.1f}%"


def verslag(run: dict, sam: dict) -> str:
    r = [f"# Benchmark {run['set']} ({run['tijd']})", "",
         f"Model `{run['model'].get('model')}` (sha256 {str(run['model'].get('sha256'))[:12]}…), commit "
         f"`{(run['git']['commit'] or '?')[:10]}`{' (gewijzigd!)' if run['git']['gewijzigd'] else ''}, "
         f"normalisatie {run['normalisatie']['versie']}, soort spraak **{run.get('soort_spraak', '?')}**, "
         f"{run['audio_s'] / 3600:.2f} u audio, "
         f"GPU {run['apparaat']['gpu'] or 'geen'} (piek {run['apparaat']['piek_gpu_mib'] or '–'} MiB).", "",
         "| Variant | WER | 95 %-interval | CER | gemiste uitingen | verzonnen (woorden) | met vinkje | zonder vinkje/u | ×realtime |",
         "|---|---|---|---|---|---|---|---|---|"]
    for naam, v in sam.items():
        t = v["totaal"]
        iv = t["wer_95"]
        r.append(f"| {naam} | {_p(t['wer'])} | {(_p(iv[0]) + '–' + _p(iv[1])) if iv else '–'} | {_p(t['cer'])} | "
                 f"{t['uitingen_volledig_gemist']}/{t['uitingen']} | {t['verzonnen_segmenten']} ({t['verzonnen_woorden']}) | "
                 f"{t['geaccepteerd']}/{t['met_vinkje_beoordeeld']} | "
                 f"{'–' if t['zonder_vinkje_per_uur'] is None else round(t['zonder_vinkje_per_uur'])} | "
                 f"{'–' if not t['realtime_factor'] else round(t['realtime_factor'], 1)} |")
    w = {n: v["totaal"]["wer"] for n, v in sam.items()}
    if all(k in w and w[k] is not None for k in ("L1", "L2", "L3")):
        r += ["", "**Toerekening (WER-punten):** knippen door het model (L2 − L1) "
              f"{100 * (w['L2'] - w['L1']):+.1f}; onze implementatie (L3 − L2) {100 * (w['L3'] - w['L2']):+.1f}."]
    st = run.get("stappen") or {}
    if st:
        def iv(m):
            return "–" if not m else (f"{100 * m['wer_verschil']:+.1f} ({_p(m['wer_95'][0])}…{_p(m['wer_95'][1])})"
                                      if m.get("wer_95") else f"{100 * m['wer_verschil']:+.1f}")
        r += ["", "**Per stap** (WER zonder de stap − WER met, in punten, met 95 %-interval over sprekers; "
              "positief = de stap helpt). 'Zonder' = alleen die stap uit; 'trap' = de stap erbij op de eerdere.", "",
              "| Stap | Onderdeel | zonder | trap | gemiste uitingen (zonder/trap) | verzonnen woorden (zonder/trap) | oordeel WER | oordeel gemist |",
              "|---|---|---|---|---|---|---|---|"]
        for stap, m in st.items():
            z, t = m.get("zonder"), m.get("trap")
            r.append(f"| {stap} | {m['onderdeel']} | {iv(z)} | {iv(t)} | "
                     f"{z['gemist_verschil'] if z else '–'}/{t['gemist_verschil'] if t else '–'} | "
                     f"{z['verzonnen_woorden_verschil'] if z else '–'}/{t['verzonnen_woorden_verschil'] if t else '–'} | "
                     f"{m['oordeel_wer']} | {m['oordeel_gemist']} |")
    r += ["", "Betekenisfouten en onterecht geaccepteerd: na menselijk oordeel over `beoordelen.jsonl` "
          "(sleutels worden hergebruikt). Kandidaten ontkenning/persoon zijn tellingen, geen oordeel.", ""]
    return "\n".join(r)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--set", required=True, type=Path)
    p.add_argument("--model", required=True)
    p.add_argument("--varianten", default="basis", choices=("basis", "zonder", "trap", "alles"))
    p.add_argument("--alleen", nargs="*", help="alleen deze varianten (namen)")
    p.add_argument("--uit", required=True, type=Path)
    p.add_argument("--data")
    p.add_argument("--open-blind", help="ALLEEN na akkoord, voor een slotmeting: reden (wordt vastgelegd)")
    a = p.parse_args()
    d = draai(a.set, a.model, a.varianten, a.uit, a.data, a.open_blind, varianten_filter=a.alleen)
    print((d / "samenvatting.md").read_text(encoding="utf-8"))
    print(f"resultaten: {d}")


if __name__ == "__main__":
    main()
