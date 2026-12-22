"""Validatiemeting (geen functionele wijziging): 'ref' en 'samen2' = variant 2 (samenvoegen) + beveiliging.

Beveiliging (alleen dekkingspass): na het samengevoegde decoderen wordt elk ORIGINEEL dekkingsstuk
opnieuw getoetst. Ligt er nog spraak (VAD-aanwijzing) zonder tekst in, dan
  1. dat stuk alleen decoderen zoals nu (coverage_clips per stuk); dubbele tekst eruit;
  2. levert dat niets bruikbaars, dan een terugluisterbaar aandachtspunt over het stuk, ongeacht de duur.
Overige varianten uit rca_varianten.py staan nog in de code maar worden niet gedraaid.

Oorspronkelijke docstring:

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
    backend.coverage_clips = samen_coverage_clips if v in ("samen", "beide", "samen2") else _orig_coverage_clips
    backend.BatchFasterWhisperASR._decode = decode_v2 if v == "samen2" else decode_wrap


PLACEHOLDER = "[mogelijk onverstaanbare spraak]"
LEFT_VOICED_S = 0.1   # zoveel echte spraak (zonder VAD-marge) zonder tekst = niet afgedekt
DUP_WIN_S = 1.0


def _leftover(regions, spans, voiced):
    """Delen van de originele dekkingsstukken die na decoderen nog spraak zonder tekst hebben."""
    out = []
    for r in regions:
        pieces = CV.uncovered_regions([r], spans, min_s=0.0)
        for ps, pe in pieces:
            v = CV.speech_after(voiced, ps, pe)
            if v >= LEFT_VOICED_S or (pe - ps) >= 0.5 * (r[1] - r[0]):
                out.append((ps, pe))
    return out


def _words(t):
    return normalize(t or "").split()


def decode_v2(self, audio_f32, lang, word_timestamps, coverage_start_s=0.0, vad_context_f32=None,
              multilingual=False, language_pair=None):
    """Kopie van BatchFasterWhisperASR._decode (81aa3d6) met de beveiliging in de dekkingspass.
    Ververs roept zonder vad_context/coverage_start aan; die takken zijn weggelaten."""
    B = backend
    STATE["audio"] = audio_f32
    STATE["placeholders"] = []
    STATE["safeguard"] = {"regios": 0, "na_samen_onbedekt": 0, "solo_tekst": 0, "solo_dubbel": 0, "aandachtspunt": 0}
    probs = B.frame_probs(audio_f32)
    duration_s = len(audio_f32) / 16000
    speech = B.intervals_from_probs(probs, duration_s)
    clips = B.clips_from_speech(speech)
    opts = dict(language=lang if lang and lang != "auto" else None, beam_size=self.beam_size,
                condition_on_previous_text=self.condition_on_previous_text, temperature=self.temperature,
                initial_prompt=self.initial_prompt, vad_filter=False, word_timestamps=word_timestamps,
                no_speech_threshold=0.9)
    if multilingual and opts["language"] is None:
        opts["multilingual"] = True
    pair = self.usable_pair(language_pair)
    units = B.intervals_from_probs(probs, duration_s, pad_s=0.0) if pair else []
    zones = []
    if units:
        p_first = [self._p_first(audio_f32, u, pair) for u in units]
        turns = B.assign_languages(units, p_first)
        zones = B.language_zones(units, turns, duration_s)

    def run(spans):
        if not pair:
            segs, _info = self.model.transcribe(audio_f32, clip_timestamps=B.to_clip_timestamps(spans), **opts)
            return list(segs)
        pieces = []
        for span in spans:
            if B.speech_after(units, *span) > 0:
                pieces += B.split_spans([span], zones)
            else:
                pieces.append((*span, 0 if self._p_first(audio_f32, span, pair) >= 0.5 else 1))
        out = []
        for k in (0, 1):
            own = [(s, e) for s, e, kk in pieces if kk == k]
            if own:
                out += self.model.transcribe(audio_f32, clip_timestamps=B.to_clip_timestamps(own),
                                             **{**opts, "language": pair[k], "multilingual": False})[0]
        return sorted(out, key=lambda s: s.start)

    if zones:
        clips = [(s, e) for s, e, _ in B.split_spans(clips, zones)]
    segments = run(clips) if clips else []
    done = set()
    for _ in range(B.MAX_RESUME_ROUNDS):
        tails = [t for t in B.uncovered_tails(clips, [(s.start, s.end) for s in segments], speech)
                 if (round(t[0], 2), round(t[1], 2)) not in done]
        if not tails:
            break
        new = run(tails)
        for t in tails:
            done.add((round(t[0], 2), round(t[1], 2)))
        if not new:
            break
        segments = sorted(segments + new, key=lambda s: s.start)
    if word_timestamps:
        B.refine_segments(segments, B.pauses(probs, audio_f32), duration_s)
    coverage_ids = set()
    if B.COVERAGE_ENABLED:
        def spans_at(pad_s):
            found = B.intervals_from_probs(probs, duration_s, B.COVERAGE_VAD_THRESHOLD, pad_s)
            return [(max(a, coverage_start_s), b) for a, b in found if b > coverage_start_s]
        voiced = spans_at(0.0)
        regions = B.uncovered_regions(spans_at(B.SPEECH_PAD_S), [(s.start, s.end) for s in segments], voiced=voiced)
        if regions:
            sg = STATE["safeguard"]
            sg["regios"] = len(regions)
            main_spans = [(s.start, s.end) for s in segments]
            new = run(samen_coverage_clips(regions, main_spans, duration_s))
            if word_timestamps:
                B.refine_segments(new, [], duration_s)
            # --- beveiliging ---
            new = [x for x in new if _words(x.text)]
            left = _leftover(regions, [(x.start, x.end) for x in segments + new], voiced)
            sg["na_samen_onbedekt"] = len(left)
            if left:
                cur = [(x.start, x.end) for x in segments + new]
                solo = run(_orig_coverage_clips(left, cur, duration_s))
                if word_timestamps:
                    B.refine_segments(solo, [], duration_s)
                keep = []
                for x in solo:
                    w = _words(x.text)
                    if not w:
                        continue
                    near = set()
                    for y in segments + new:
                        if y.end >= x.start - DUP_WIN_S and y.start <= x.end + DUP_WIN_S:
                            near.update(_words(y.text))
                    if all(t in near for t in w):
                        sg["solo_dubbel"] += 1
                        continue
                    keep.append(x)
                sg["solo_tekst"] = len(keep)
                new = sorted(new + keep, key=lambda x: x.start)
                left = _leftover(left, [(x.start, x.end) for x in segments + new], voiced)
                ph = []
                for a, b in sorted(left):
                    if ph and a - ph[-1][1] < 0.5:
                        ph[-1] = (ph[-1][0], max(b, ph[-1][1]))
                    else:
                        ph.append((a, b))
                STATE["placeholders"] = ph
                sg["aandachtspunt"] = len(ph)
            coverage_ids = {id(x) for x in new}
            segments = sorted(segments + new, key=lambda x: x.start)
    return segments, coverage_ids, B.isolated_noise_ids(segments)


VARIANTS = ("ref", "samen2")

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
    if STATE.get("variant") == "samen2":
        for a, b in STATE.get("placeholders") or []:
            rows.append({"start_ms": int(round(a * 1000)), "end_ms": int(round(b * 1000)), "text_final": PLACEHOLDER,
                         "text_batch": "", "state": "FINAL", "reden": "spraak_zonder_tekst", "coverage": True,
                         "aandachtspunt": True, "kwaliteit": {"oordeel": "aandacht"}})
        rows.sort(key=lambda r: r["start_ms"])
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
                STATE["variant"] = v
                STATE["placeholders"] = []
                STATE["safeguard"] = None
                t = time.monotonic()
                rows = decode(asr, asr_audio, talen)
                per["varianten"][v] = {"regels": rows, "markeringen": markers(asr_audio, rows),
                                       "beveiliging": STATE.get("safeguard"),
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
