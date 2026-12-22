"""Offline meting (geen functionele wijziging): vier varianten van de Ververs-route naast elkaar.

  ref    huidige werking
  samen  dekkingsstukken verlengen op energie in het spraakbereik + samenvoegen (gat < 2 s, geen tekst ertussen)
  hp     alleen de INVOER VAN DE SPRAAKDETECTIE door een hoogdoorlaat 150 Hz (Whisper krijgt het origineel)
  beide  samen + hp

Plus, per variant achteraf: signalering "mogelijk spraak zonder tekst" (energie in het spraakbereik zonder tekst).

Volgt rebuild_channel_transcript: anti-lekmasker (leak_masks) bij 2+ kanalen, taal/taalpaar per kanaal,
transcribe_full -> mark_unreliable -> gate_batch_sentence. Laadt alleen het batchmodel (past naast de server).
Testsets zonder tijdlijn hebben geen naden. ar_ma_routering ontbreekt (ander model).

    cd <project> && .venv/bin/python rca_varianten.py --out /workspace/rca/varianten [--only ...]
"""
import argparse
import json
import sys
import time
import wave
import zlib
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

ROOT = Path("/workspace/WhisperLiveKit-Trivias")
E2E = ROOT / "tests" / "e2e"
sys.path[:0] = [str(E2E), str(ROOT)]

import stress_test  # noqa: E402
from ami_test import words as ami_words  # noqa: E402
from scoring import normalize  # noqa: E402
from whisperlivekit.leak_model import leak_masks  # noqa: E402
from whisperlivekit.simul_whisper import backend, chunked_vad as CV  # noqa: E402
from whisperlivekit.simul_whisper.config import strip_dialect_suffix  # noqa: E402

SR = 16000
FRAME = 512
ap = argparse.ArgumentParser()
ap.add_argument("--out", type=Path, required=True)
ap.add_argument("--only")
opts = ap.parse_args()

# ---------------- energie in het spraakbereik (gedeeld door 'samen' en de signalering) ----------------
BAND = (300, 3400)
SMOOTH_FR = 8        # 256 ms
FLOOR_WIN_S = 30.0   # ruisvloer = p20 binnen +-30 s
FLOOR_MIN_DB = -85.0
ACT_DB = 6.0         # actief = >= vloer + 6 dB
GAP_S = 0.3
MIN_ACT_S = 0.5
EXT_MAX_S = 3.0      # verlengen: hooguit zoveel aan elke kant
_act_cache = {}


def activity(audio):
    key = (id(audio), len(audio))
    if key in _act_cache:
        return _act_cache[key]
    n = len(audio) // FRAME
    if n < 2:
        return []
    x = audio[:n * FRAME].reshape(n, FRAME)
    X = np.abs(np.fft.rfft(x * np.hanning(FRAME), axis=1)) ** 2
    f = np.fft.rfftfreq(FRAME, 1 / SR)
    p = X[:, (f >= BAND[0]) & (f < BAND[1])].sum(1) / FRAME ** 2
    p = np.convolve(p, np.ones(SMOOTH_FR) / SMOOTH_FR, mode="same")
    d = 10 * np.log10(p + 1e-14)
    fs = FRAME / SR
    blk = int(1.0 / fs)
    half = int(FLOOR_WIN_S / fs)
    floor = np.empty(n)
    for i in range(0, n, blk):
        floor[i:i + blk] = max(np.percentile(d[max(0, i - half):i + half], 20), FLOOR_MIN_DB)
    on = d >= floor + ACT_DB
    out, start = [], None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start * fs, i * fs))
            start = None
    if start is not None:
        out.append((start * fs, n * fs))
    merged = []
    for s, e in out:
        if merged and s - merged[-1][1] < GAP_S:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    res = [(s, e) for s, e in merged if e - s >= MIN_ACT_S]
    _act_cache.clear()
    _act_cache[key] = res
    return res


def subtract(spans, cover):
    out = []
    for s, e in spans:
        pieces = [(s, e)]
        for cs, ce in cover:
            nxt = []
            for ps, pe in pieces:
                if ce <= ps or cs >= pe:
                    nxt.append((ps, pe))
                    continue
                if cs > ps:
                    nxt.append((ps, cs))
                if ce < pe:
                    nxt.append((ce, pe))
            pieces = nxt
        out += pieces
    return out


def markers(audio, rows):
    """Signalering: energie in het spraakbereik >= MIN_ACT_S waar geen tekst (+-0,3 s) staat."""
    cover = [(r["start_ms"] / 1000 - 0.3, r["end_ms"] / 1000 + 0.3) for r in rows]
    return [(round(s, 2), round(e, 2)) for s, e in subtract(activity(audio), cover) if e - s >= MIN_ACT_S]


# ---------------- varianten ----------------
_orig_frame_probs = backend.frame_probs
_orig_coverage_clips = backend.coverage_clips
_orig_decode = backend.BatchFasterWhisperASR._decode
_HP = butter(4, 150, "highpass", fs=SR, output="sos")
STATE = {"audio": None, "samen": False}


def hp_frame_probs(audio, probs_fn=None):
    return _orig_frame_probs(sosfilt(_HP, audio).astype(np.float32), probs_fn)


def samen_coverage_clips(regions, spans, duration_s):
    act = activity(STATE["audio"])
    text = sorted(spans)
    clips = []
    for a, b in regions:
        lo = max([e for s, e in text if e <= a + 1e-6], default=0.0) + 0.05
        hi = min([s for s, e in text if s >= b - 1e-6], default=duration_s) - 0.05
        nb = b
        for s, e in act:
            if s <= nb + GAP_S and e > nb:
                nb = e
        na = a
        for s, e in reversed(act):
            if e >= na - GAP_S and s < na:
                na = s
        ea = min(a, max(na, a - EXT_MAX_S, lo))
        eb = max(b, min(nb, b + EXT_MAX_S, hi))
        for s, e in _orig_coverage_clips([(ea, eb)], spans, duration_s):
            # verlengde kant: nooit in bestaande tekst (anders dubbele woorden)
            clips.append((max(s, lo) if ea < a else s, min(e, hi) if eb > b else e))
    clips.sort()
    merged = []
    for s, e in clips:
        if merged and s - merged[-1][1] < CV.MERGE_GAP_S and \
                not any(ts < s and te > merged[-1][1] for ts, te in text):
            merged[-1] = (merged[-1][0], max(e, merged[-1][1]))
        else:
            merged.append((s, e))
    STATE["clips"] = merged
    return merged


def decode_wrap(self, audio_f32, *a, **k):
    STATE["audio"] = audio_f32
    STATE["clips"] = None
    return _orig_decode(self, audio_f32, *a, **k)


backend.BatchFasterWhisperASR._decode = decode_wrap


def set_variant(v):
    backend.frame_probs = hp_frame_probs if v in ("hp", "beide") else _orig_frame_probs
    backend.coverage_clips = samen_coverage_clips if v in ("samen", "beide") else _orig_coverage_clips


VARIANTS = ("ref", "samen", "hp", "beide")

# ---------------- sets (zoals nulmeting.laad_set) ----------------
HEARINGS = ("gehoor_tr_alevitisch", "gehoor_tr_dienstweigeraar", "gehoor_tr_ontslagen_leraar")
SCENARIOS = HEARINGS + ("gehoor_tr_3kanaal", "tolk_tr", "tolk_ar", "tolk_fa", "nl_basis", "nl_lange_pauze",
                        "muziek_tr", "muziek_zacht_tr")
STRESS = [f"{c}/{lg}" for c in ("schoon", "ruis_10dB", "ruis_0dB", "geluiden", "alleen_geluid", "alleen_geluid_2",
                                "mic_ver_weg", "zacht_-30dB")
          for lg in ("nl", "tr", "ar", "fa")] + \
         [f"{c}/kort_{lg}" for c in ("schoon", "geluiden", "mic_ver_weg") for lg in ("nl", "tr", "ar", "fa")]
AMI = [f"{m}.{k}" for m in ("ES2004a", "IS1008a") for k in ("Lapel", "Headset")]
YT = [f"live_tr_youtube{n}" for n in ("", "2", "3", "4", "5")]
EIGEN = sorted((ROOT / "recordings").glob("session_f880180d*_employee_*.wav"))
SETS = ["eigen:f880180d"] + [f"scenario:{s}" for s in SCENARIOS] + [f"stress:{s}" for s in STRESS] + \
       [f"ami:{s}" for s in AMI] + [f"zonder_ref:{s}" for s in YT]
if opts.only:
    SETS = [s for s in SETS if s.split(":", 1)[1] in opts.only.split(",")]


def read_wav(p, max_s=None):
    with wave.open(str(p)) as w:
        n = w.getnframes() if max_s is None else min(w.getnframes(), int(max_s * SR))
        return np.frombuffer(w.readframes(n), np.int16).astype(np.float32) / 32768


def laad(item):
    """-> {kanaal: (audio, (lang, lang2), uitingen of None)}"""
    soort, naam = item.split(":", 1)
    out = {}
    if soort == "eigen":
        out["employee"] = (read_wav(EIGEN[0]), ("nl", None), None)
    elif soort in ("scenario", "zonder_ref"):
        ref = json.loads((E2E / "scenarios" / naam / "reference.json").read_text(encoding="utf-8"))
        for ch, info in ref["channels"].items():
            out[ch] = (read_wav(E2E / "scenarios" / naam / f"{ch}.wav"), (info["lang"], info.get("lang2")),
                       info["utterances"] if soort == "scenario" else None)
    elif soort == "stress":
        cond, lang = naam.split("/")
        clip = stress_test.CONDITIONS[cond](stress_test.Clip(lang, zlib.crc32(naam.encode())))
        kaal = lang.split("_")[-1]
        a = np.clip(clip.audio, -1, 1)
        a = (a * 32767).astype(np.int16).astype(np.float32) / 32768  # zoals via de WAV
        out["employee" if kaal == "nl" else f"foreign_{kaal}"] = (a, (kaal, None), clip.utts)
    else:
        meeting = naam.split(".")[0]
        for i, ch in enumerate(("employee", "lawyer", "interpreter", "default")):
            a = read_wav(Path("/workspace/ami") / f"{naam}-{i}.wav", 600)
            u = [{"start_ms": int(s * 1000), "end_ms": int(e * 1000), "text": t}
                 for s, e, t in ami_words(Path("/workspace/ami"), meeting, "ABCD"[i], 600)]
            out[ch] = (a, ("en", None), u)
    return out


def decode(asr, audio, talen):
    l1, l2 = talen
    lang = strip_dialect_suffix(l1)
    pair = (lang, strip_dialect_suffix(l2)) if l2 else None
    res = asr.transcribe_full(audio, language_override="auto" if pair else lang, multilingual=bool(pair),
                              language_pair=pair)
    rows = []
    for seg in res:
        seg = backend.mark_unreliable(dict(seg))
        ok, reason = backend.gate_batch_sentence(seg)
        rows.append({"start_ms": int(round(seg["start"] * 1000)), "end_ms": int(round(seg["end"] * 1000)),
                     "text_final": seg["text"], "text_batch": seg.get("hallucination_text") or seg["text"],
                     "state": "FINAL", "reden": None if ok else reason, "coverage": bool(seg.get("coverage")),
                     "kwaliteit": {"oordeel": "geen_bijzonderheden" if ok else "aandacht"}})
    return rows


def main():
    opts.out.mkdir(parents=True, exist_ok=True)
    asr = backend.BatchFasterWhisperASR(model="large-v3", language="nl", beam_size=7)
    asr.temperature = [0.0]
    asr.condition_on_previous_text, asr.initial_prompt = False, None
    uitf = opts.out / "ruw.json"
    uit = json.loads(uitf.read_text(encoding="utf-8")) if uitf.exists() else {}
    t0 = time.time()
    for item in SETS:
        if item in uit:
            continue
        chans = laad(item)
        masks = leak_masks({c: v[0] for c, v in chans.items()}, SR, session_id=item) if len(chans) > 1 else {}
        uit_item = {}
        for ch, (audio, talen, utts) in chans.items():
            m = masks.get(ch)
            asr_audio = audio
            if m is not None and len(m) == len(audio) and not m.all():
                asr_audio = audio.copy()
                asr_audio[~m] = 0.0
            per = {"taal": talen, "duur_s": round(len(audio) / SR, 1), "uitingen": utts, "varianten": {}}
            for v in VARIANTS:
                set_variant(v)
                t = time.monotonic()
                rows = decode(asr, asr_audio, talen)
                per["varianten"][v] = {"regels": rows, "markeringen": markers(asr_audio, rows),
                                       "reken_s": round(time.monotonic() - t, 1)}
            set_variant("ref")
            uit_item[ch] = per
            print(item, ch, {v: len(x["regels"]) for v, x in per["varianten"].items()},
                  {v: len(x["markeringen"]) for v, x in per["varianten"].items()},
                  round(time.time() - t0), flush=True)
        uit[item] = uit_item
        uitf.write_text(json.dumps(uit, ensure_ascii=False), encoding="utf-8")
    (opts.out / "klaar.json").write_text(json.dumps({"duur_s": round(time.time() - t0, 1)}))
    print("KLAAR", round(time.time() - t0), flush=True)


if __name__ == "__main__":
    main()
