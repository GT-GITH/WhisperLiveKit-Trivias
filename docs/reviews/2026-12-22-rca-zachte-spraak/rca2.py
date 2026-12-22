"""RCA deel 2: (a) hele sessie f880180d: wat hoort kaal Whisper (zonder VAD) dat de Trivias-keten
niet heeft? (b) akoestische kenmerken + Silero-gedrag van deze opname vs. goed werkende opnames."""
import glob
import json
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, "/workspace/WhisperLiveKit-Trivias")
from whisperlivekit.simul_whisper import chunked_vad as CV  # noqa: E402

SR = 16000
REC = Path("/workspace/WhisperLiveKit-Trivias/recordings")
OUT = Path("/workspace/rca/uit")


def load(p):
    with wave.open(str(p), "rb") as wf:
        assert wf.getframerate() == SR and wf.getnchannels() == 1
        return np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def kenmerken(a):
    fr = 512
    n = len(a) // fr
    x = a[:n * fr].reshape(n, fr)
    X = np.abs(np.fft.rfft(x * np.hanning(fr), axis=1)) ** 2
    f = np.fft.rfftfreq(fr, 1 / SR)
    band = X[:, (f >= 300) & (f < 3400)].sum(1)
    low = X[:, f < 300].sum(1)
    band_db = 10 * np.log10(band / fr ** 2 + 1e-12)
    probs = np.array(CV.frame_probs(a))[:n]
    # spraakframes volgens spraakband-energie (bovenste 20%) en ruis (onderste 20%)
    hi, lo = np.percentile(band_db, 80), np.percentile(band_db, 20)
    return {
        "duur_s": round(len(a) / SR, 1),
        "breedband_p50_db": round(float(np.percentile(10 * np.log10((x ** 2).mean(1) + 1e-12), 50)), 1),
        "spraakband_p90_db": round(float(np.percentile(band_db, 90)), 1),
        "spraakband_p20_db_ruisvloer": round(float(lo), 1),
        "spraakband_snr_p90_min_p20_db": round(float(np.percentile(band_db, 90) - lo), 1),
        "aandeel_energie_lt300Hz": round(float(np.median(low / (low + band + 1e-12))), 2),
        "silero_frames_ge_0_5": round(float((probs >= 0.5).mean()), 3),
        "silero_frames_ge_0_35": round(float((probs >= 0.35).mean()), 3),
        "silero_p95_in_luidste_20pct": round(float(np.percentile(probs[band_db >= hi], 95)), 3),
        "silero_mediaan_in_luidste_20pct": round(float(np.median(probs[band_db >= hi])), 3),
    }


res = {}
doel = sorted(REC.glob("session_f880180d*_employee_*.wav"))[0]
res["kenmerken"] = {"DEZE_opname_f880180d_employee": kenmerken(load(doel))}
vgl = {
    "e2e_nl_basis_tts": sorted(REC.glob("session_eb942a10*_employee_*.wav")),
    "e2e_gehoor_3kanaal_employee_tts": sorted(REC.glob("session_774ce90c*_employee_*.wav")),
    "echte_turkse_spraak_live_tr_youtube": [Path("/workspace/WhisperLiveKit-Trivias/tests/e2e/scenarios/live_tr_youtube/foreign_tr.wav")],
}
for ami in sorted(glob.glob("/workspace/ami/*Lapel*.wav") + glob.glob("/workspace/ami/**/*Lapel*.wav", recursive=True))[:1]:
    vgl["ami_lapel_echte_vergadering_600s"] = [Path(ami)]
for k, ps in vgl.items():
    ps = [p for p in ps if Path(p).exists()]
    if ps:
        a = load(ps[0]) if k != "ami_lapel_echte_vergadering_600s" else None
        if a is None:
            import soundfile as sf
            a, sr = sf.read(str(ps[0]), dtype="float32", frames=600 * 16000)
            if a.ndim > 1:
                a = a[:, 0]
            assert sr == SR, sr
        res["kenmerken"][k] = kenmerken(a)
        res["kenmerken"][k]["bestand"] = Path(ps[0]).name

# (a) hele sessie: kaal Whisper zonder VAD vs. Trivias definitief
from faster_whisper import WhisperModel  # noqa: E402
m = WhisperModel("large-v3", device="cuda", compute_type="float16")
a = load(doel)
segs, _ = m.transcribe(a, language="nl", beam_size=7, condition_on_previous_text=False, temperature=[0.0],
                       word_timestamps=True, vad_filter=False)
kaal = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip(),
         "avg_logprob": round(s.avg_logprob, 3), "no_speech_prob": round(s.no_speech_prob, 3),
         "words": [(w.word, round(w.start, 2), round(w.end, 2), round(w.probability, 3)) for w in s.words]}
        for s in segs]
triv = json.loads(next(REC.glob("session_f880180d*_employee_*.json")).read_text())
tspans = [(s["start_ms"] / 1000, s["end_ms"] / 1000) for s in triv]
probs = CV.frame_probs(a)
clips = CV.clips_from_speech(CV.intervals_from_probs(probs, len(a) / SR))
cov = CV.intervals_from_probs(probs, len(a) / SR, CV.COVERAGE_VAD_THRESHOLD, CV.SPEECH_PAD_S)


def binnen(t, spans):
    return any(s <= t <= e for s, e in spans)


woorden = [w for s in kaal for w in s["words"]]
mid = [(w, (w[1] + w[2]) / 2) for w in woorden]
res["hele_sessie"] = {
    "kaal_woorden": len(woorden),
    "trivias_woorden": sum(len((s.get("text_final") or "").split()) for s in triv),
    "kaal_woorden_in_standaard_clip": sum(binnen(t, clips) for _, t in mid),
    "kaal_woorden_alleen_in_dekking": sum((not binnen(t, clips)) and binnen(t, cov) for _, t in mid),
    "kaal_woorden_buiten_elke_vad": sum((not binnen(t, clips)) and not binnen(t, cov) for _, t in mid),
    "kaal_woorden_zonder_trivias_tekst_binnen_0_5s": sum(
        not any(s - 0.5 <= t <= e + 0.5 for s, e in tspans) for _, t in mid),
    "standaard_clips_s": round(sum(e - s for s, e in clips), 1),
}
# stukken kaal-tekst zonder Trivias-tekst (voor beoordeling door de gebruiker: echt gezegd of verzonnen?)
gaten = []
for s in kaal:
    ws = [w for w in s["words"] if not any(a0 - 0.5 <= (w[1] + w[2]) / 2 <= b0 + 0.5 for a0, b0 in tspans)]
    if ws:
        gaten.append({"start": ws[0][1], "end": ws[-1][2], "tekst": " ".join(w[0].strip() for w in ws),
                      "p_mediaan": round(float(np.median([w[3] for w in ws])), 2),
                      "seg_no_speech": s["no_speech_prob"], "seg_logprob": s["avg_logprob"],
                      "in_standaard_clip": any(binnen((w[1] + w[2]) / 2, clips) for w in ws)})
res["kaal_tekst_zonder_trivias_tekst"] = gaten
res["kaal_alle_segmenten"] = [{k: v for k, v in s.items() if k != "words"} for s in kaal]
res["trivias_alle_segmenten"] = [{"start": s["start_ms"] / 1000, "end": s["end_ms"] / 1000, "text": s.get("text_final"),
                                  "oordeel": (s.get("kwaliteit") or {}).get("oordeel"),
                                  "reden": (s.get("kwaliteit") or {}).get("reden")} for s in triv]
(OUT / "rapport2.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
print("klaar")
