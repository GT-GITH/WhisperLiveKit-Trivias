"""RCA deel 3 (alleen meten, geen wijziging): reageert Silero op een afgeleide kopie (hoogdoorlaat,
versterking)? Op deze opname (fragment + heel bestand) en als tegenproef op opnames die nu goed gaan
en op stille stukken (geen valse spraak erbij?). Plus: woorden binnen standaardclips Trivias vs. kaal."""
import glob
import json
import sys
import wave
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

sys.path.insert(0, "/workspace/WhisperLiveKit-Trivias")
from whisperlivekit.simul_whisper import chunked_vad as CV  # noqa: E402

SR = 16000
REC = Path("/workspace/WhisperLiveKit-Trivias/recordings")


def load(p):
    with wave.open(str(p), "rb") as wf:
        return np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def hp(a, fc):
    return sosfilt(butter(4, fc, "highpass", fs=SR, output="sos"), a).astype(np.float32)


def gain_db(a, db):
    return np.clip(a * 10 ** (db / 20), -1, 1).astype(np.float32)


def stats(a, name, win=None):
    p = np.array(CV.frame_probs(a))
    d = len(a) / SR
    std = CV.intervals_from_probs(p, d)
    out = {"variant": name, "frac_ge_0_5": round(float((p >= 0.5).mean()), 3),
           "spraak_s": round(sum(e - s for s, e in std), 1)}
    if win:
        i0, i1 = int(win[0] * SR / 512), int(win[1] * SR / 512)
        out["venster_max_p"] = round(float(p[i0:i1].max()), 3)
        out["venster_frames_ge_0_5"] = int((p[i0:i1] >= 0.5).sum())
        out["venster_spraak"] = [(round(s, 2), round(e, 2)) for s, e in std if e > win[0] and s < win[1]]
    return out


res = {}
doel = load(sorted(REC.glob("session_f880180d*_employee_*.wav"))[0])
variants = {
    "origineel": doel,
    "hp80": hp(doel, 80), "hp150": hp(doel, 150), "hp300": hp(doel, 300),
    "+12dB": gain_db(doel, 12), "+20dB": gain_db(doel, 20),
    "hp150+12dB": gain_db(hp(doel, 150), 12), "hp150+20dB": gain_db(hp(doel, 150), 20),
}
res["deze_opname"] = [stats(a, k, (193.0, 206.0)) for k, a in variants.items()]

# tegenproef: opnames die nu goed gaan + puur ruis/geluid (mag geen spraak bijkomen)
tegen = {
    "ami_lapel": sorted(glob.glob("/workspace/ami/ES2004a.Lapel-0.wav")),
    "yt_tr": ["/workspace/WhisperLiveKit-Trivias/tests/e2e/scenarios/live_tr_youtube/foreign_tr.wav"],
    "muziek_tr": ["/workspace/WhisperLiveKit-Trivias/tests/e2e/scenarios/muziek_tr/foreign_tr.wav"],
}
for st in sorted(glob.glob("/workspace/WhisperLiveKit-Trivias/tests/e2e/stress/alleen_geluid*/nl/*.wav"))[:2]:
    tegen["stress_" + Path(st).parent.parent.name] = [st]
res["tegenproef"] = {}
for k, ps in tegen.items():
    if not ps or not Path(ps[0]).exists():
        continue
    import soundfile as sf
    a, sr = sf.read(ps[0], dtype="float32", frames=600 * SR)
    if a.ndim > 1:
        a = a[:, 0]
    if sr != SR:
        continue
    res["tegenproef"][k] = [stats(a, "origineel"), stats(hp(a, 150), "hp150"), stats(gain_db(hp(a, 150), 12), "hp150+12dB")]

# woorden binnen standaardclips: Trivias vs. kaal (uit rapport2)
r2 = json.loads(Path("/workspace/rca/uit/rapport2.json").read_text())
p = CV.frame_probs(doel)
clips = CV.clips_from_speech(CV.intervals_from_probs(p, len(doel) / SR))
rij = []
for s, e in clips:
    k = " ".join(x["text"] for x in r2["kaal_alle_segmenten"] if x["end"] > s and x["start"] < e)
    t = " ".join((x["text"] or "") for x in r2["trivias_alle_segmenten"] if x["end"] > s and x["start"] < e)
    rij.append({"clip": (round(s, 1), round(e, 1)), "kaal_woorden": len(k.split()), "trivias_woorden": len(t.split())})
res["per_clip"] = rij
Path("/workspace/rca/uit/rapport3.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
print("klaar")
