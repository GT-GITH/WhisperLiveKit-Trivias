"""Root-causeanalyse 'Kijk hier.' (sessie f880180d, kanaal employee, ~198-208 s).

Speelt de Ververs-route na met DEZELFDE functies en instellingen als de server
(BatchFasterWhisperASR._decode -> transcribe_full -> mark_unreliable -> gate_batch_sentence),
en legt elk tussenresultaat vast. Wijzigt niets aan de opname of het transcript.
Daarnaast vergelijkingen met kaal faster-whisper (zelfde model en decodeerinstellingen).

Gebruik (pod): .venv/bin/python rca_kijkhier.py <wav> <uitvoermap>
"""
import copy
import json
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, "/workspace/WhisperLiveKit-Trivias")
from whisperlivekit.simul_whisper import backend as B  # noqa: E402
from whisperlivekit.simul_whisper import chunked_vad as CV  # noqa: E402
from whisperlivekit.simul_whisper import word_times as WT  # noqa: E402
from whisperlivekit.simul_whisper.config import get_channel_config  # noqa: E402

WAV, OUT = Path(sys.argv[1]), Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
T0, T1 = 196.0, 210.0        # ruimer dan 198-208 voor context
SR = 16000


def load(p):
    # identiek aan TriviasServer._load_wav_f32
    with wave.open(str(p), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def r(x, n=3):
    return None if x is None else round(float(x), n)


def seg_dict(s):
    return {"start": r(s.start), "end": r(s.end), "text": s.text, "seek": getattr(s, "seek", None),
            "avg_logprob": r(s.avg_logprob), "no_speech_prob": r(s.no_speech_prob),
            "compression_ratio": r(s.compression_ratio), "temperature": getattr(s, "temperature", None),
            "words": [{"w": w.word, "start": r(w.start), "end": r(w.end), "p": r(w.probability)}
                      for w in (s.words or [])]}


def in_win(a, b):
    return b > T0 and a < T1


audio = load(WAV)
dur = len(audio) / SR
rep = {"wav": WAV.name, "duur_s": dur}

# ---------- 1. audio zelf ----------
fr = CV.FRAME
n = len(audio) // fr
lv = WT.levels_db(audio, -(-len(audio) // fr))
probs = CV.frame_probs(audio)
rows = []
for i in range(int(T0 * SR / fr), int(T1 * SR / fr)):
    seg = audio[i * fr:(i + 1) * fr]
    rows.append({"t": round(i * fr / SR, 3), "rms_db": r(20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-9), 1),
                 "level_db": r(lv[i], 1), "vad_p": r(probs[i], 3),
                 "clip": int(np.sum(np.abs(seg) >= 0.999))})
rep["frames"] = rows
# ruisvloer / spraakniveau in heel bestand
allrms = np.array([20 * np.log10(np.sqrt(np.mean(audio[i * fr:(i + 1) * fr] ** 2)) + 1e-9) for i in range(n)])
rep["bestand_niveaus_db"] = {"p10": r(np.percentile(allrms, 10), 1), "p50": r(np.percentile(allrms, 50), 1),
                             "p90": r(np.percentile(allrms, 90), 1), "p99": r(np.percentile(allrms, 99), 1),
                             "piek_abs": r(np.max(np.abs(audio)), 4)}
# spectrale verdeling in het venster: spraakband vs. laag
w = audio[int(T0 * SR):int(T1 * SR)]
spec = []
for t in np.arange(T0, T1, 0.25):
    x = audio[int(t * SR):int((t + 0.25) * SR)]
    X = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    f = np.fft.rfftfreq(len(x), 1 / SR)
    tot = X.sum() + 1e-12
    spec.append({"t": r(t, 2), "laag_lt300": r(X[f < 300].sum() / tot, 2),
                 "spraak_300_3400": r(X[(f >= 300) & (f < 3400)].sum() / tot, 2),
                 "hoog_gt3400": r(X[f >= 3400].sum() / tot, 2),
                 "spraakband_db": r(10 * np.log10(X[(f >= 300) & (f < 3400)].sum() / len(x) ** 2 + 1e-12), 1)})
rep["spectrum"] = spec
import soundfile as sf  # noqa: E402
sf.write(OUT / "fragment_196_210.wav", w, SR, subtype="PCM_16")

# ---------- 2. VAD zoals de keten ----------
std = CV.intervals_from_probs(probs, dur)
clips = CV.clips_from_speech(std)
cov_ev = CV.intervals_from_probs(probs, dur, CV.COVERAGE_VAD_THRESHOLD, CV.SPEECH_PAD_S)
cov_voiced = CV.intervals_from_probs(probs, dur, CV.COVERAGE_VAD_THRESHOLD, 0.0)
rep["vad"] = {
    "drempels": {"standaard": CV.VAD_THRESHOLD, "neg_offset": CV.NEG_THRESHOLD_OFFSET,
                 "min_stilte_s": CV.MIN_SILENCE_S, "pad_s": CV.SPEECH_PAD_S,
                 "dekking": CV.COVERAGE_VAD_THRESHOLD, "dekking_pad_s": CV.COVERAGE_PAD_S,
                 "dekking_tekst_tol_s": CV.COVERAGE_TEXT_TOL_S, "dekking_min_s": CV.COVERAGE_MIN_S},
    "standaard_spraak_in_venster": [(r(a), r(b)) for a, b in std if in_win(a, b)],
    "clips_in_venster": [(r(a), r(b)) for a, b in clips if in_win(a, b)],
    "clip_ervoor": [(r(a), r(b)) for a, b in clips if b <= T0][-1:],
    "clip_erna": [(r(a), r(b)) for a, b in clips if a >= T1][:1],
    "dekking_aanwijzing_in_venster": [(r(a), r(b)) for a, b in cov_ev if in_win(a, b)],
    "dekking_voiced_in_venster": [(r(a), r(b)) for a, b in cov_voiced if in_win(a, b)],
    "pauzes_in_venster": [(r(a), r(b)) for a, b in WT.pauses(probs, audio) if in_win(a, b)],
}

# ---------- 3. Ververs-keten naspelen met opname van elke modelaanroep ----------
cfg = get_channel_config("employee")
asr = B.BatchFasterWhisperASR(model="large-v3", language=cfg.language, beam_size=cfg.batch_beam_size,
                              condition_on_previous_text=cfg.batch_condition_on_previous_text,
                              temperature=cfg.batch_temperature,
                              initial_prompt=cfg.batch_initial_prompt or None)
rep["instellingen"] = {"model": "large-v3", "language": cfg.language, "beam_size": cfg.batch_beam_size,
                       "condition_on_previous_text": cfg.batch_condition_on_previous_text,
                       "temperature": cfg.batch_temperature, "initial_prompt": cfg.batch_initial_prompt,
                       "word_timestamps": True, "no_speech_threshold": 0.9, "vad_filter": False,
                       "device": asr.device, "compute_type": asr.compute_type}
orig = asr.model.transcribe
calls = []


def spy(a, **kw):
    segs, info = orig(a, **kw)
    segs = list(segs)
    ct = kw.get("clip_timestamps")
    pairs = list(zip(ct[::2], ct[1::2])) if isinstance(ct, list) else ct
    calls.append({"clips": pairs, "ruw": [copy.deepcopy(s) for s in segs]})
    return segs, info


asr.model.transcribe = spy
segments, cov_ids, noise_ids = asr._decode(audio, cfg.language, word_timestamps=True)
rep["aanroepen"] = []
for k, c in enumerate(calls):
    soort = ["hoofdpass", "hervatten/dekking"][min(k, 1)]
    rel = [p for p in (c["clips"] or []) if in_win(p[0], p[1])]
    rep["aanroepen"].append({"nr": k, "soort": soort, "aantal_clips": len(c["clips"] or []),
                             "clips_in_venster": rel,
                             "ruw_in_venster": [seg_dict(s) for s in c["ruw"] if in_win(s.start, s.end)]})
rep["na_refine_in_venster"] = [dict(seg_dict(s), coverage=id(s) in cov_ids, likely_noise=id(s) in noise_ids)
                               for s in segments if in_win(s.start, s.end)]
# transcribe_full-deel + keuring (identiek aan rebuild_channel_transcript)
from whisperlivekit.simul_whisper.segment_split import split_on_word_gaps  # noqa: E402
final = []
for s in segments:
    if not in_win(s.start, s.end) or not (s.text or "").strip():
        continue
    for txt, a, b in (split_on_word_gaps(s.words) or [(s.text.strip(), s.start, s.end)]):
        d = {"text": txt, "start": a, "end": b, "avg_logprob": s.avg_logprob,
             "compression_ratio": s.compression_ratio, "no_speech_prob": s.no_speech_prob,
             "coverage": id(s) in cov_ids, "likely_noise": id(s) in noise_ids}
        d = B.mark_unreliable(d)
        ok, why = B.gate_batch_sentence(d)
        final.append({"start_ms": int(round(a * 1000)), "end_ms": int(round(b * 1000)), "text": d["text"],
                      "geaccepteerd": ok, "reden": why})
rep["definitief_in_venster"] = final
asr.model.transcribe = orig

# ---------- 4. kaal faster-whisper, zelfde model + decodeerinstellingen ----------
base = dict(language=cfg.language, beam_size=cfg.batch_beam_size,
            condition_on_previous_text=cfg.batch_condition_on_previous_text,
            temperature=cfg.batch_temperature, initial_prompt=cfg.batch_initial_prompt or None,
            word_timestamps=True)


def bare(name, a, offset=0.0, **kw):
    segs, _ = orig(a, **{**base, **kw})
    out = []
    for s in segs:
        if in_win(s.start + offset, s.end + offset):
            d = seg_dict(s)
            d["start"], d["end"] = r(s.start + offset), r(s.end + offset)
            for wd in d["words"]:
                wd["start"], wd["end"] = r(wd["start"] + offset), r(wd["end"] + offset)
            out.append(d)
    rep.setdefault("kaal", {})[name] = out


cs = [c for c in rep["aanroepen"][1:] for p in c["clips_in_venster"] if p[0] <= 203.0 <= p[1]]
kijk_clip = next((p for c in rep["aanroepen"][1:] for p in c["clips_in_venster"] if p[0] <= 203.0 <= p[1]), None)
rep["clip_kijk_hier"] = kijk_clip
# A: heel bestand, geen VAD, geen clips (het kale model zoals het uit de doos komt)
bare("A_heel_bestand_zonder_vad", audio, vad_filter=False)
# B: heel bestand met faster-whisper's eigen VAD (standaardinstelling)
bare("B_heel_bestand_eigen_vad", audio, vad_filter=True)
# C: alleen het fragment 198-208 s
bare("C_fragment_198_208", audio[198 * SR:208 * SR], offset=198.0, vad_filter=False)
# D: zelfde clipbegin als de dekkingsclip, maar clip tot 206 s (test: knipt het clipeinde de zin af?)
if kijk_clip:
    bare("D_dekkingsclip_verlengd_tot_206", audio, clip_timestamps=[kijk_clip[0], 206.0], vad_filter=False,
         no_speech_threshold=0.9)
    # E: exact de dekkingsclip, kaal (zonder onze refine): toont wat refine verandert
    bare("E_dekkingsclip_exact", audio, clip_timestamps=list(kijk_clip), vad_filter=False, no_speech_threshold=0.9)
# F: fragment 198-208 met de dekkingsclip-instellingen maar begin bij 200.0 (hele uiting in één clip)
bare("F_clip_200_206", audio, clip_timestamps=[200.0, 206.0], vad_filter=False, no_speech_threshold=0.9)

(OUT / "rapport.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
print("klaar", OUT)
