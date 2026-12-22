"""Stresstest: hoeveel kosten tempo, lawaai, galm, afstand en door elkaar praten?

Zet ongunstige omstandigheden op schone spraak met bekende tekst (stress_build.py) en
scoort het Ververs-pad, zonder server of microfoon. Deterministisch per conditie en taal.

    .venv/bin/python tests/e2e/stress_test.py --out /tmp/stress.json
    ... --langs nl,tr --only snel_1.5,ruis_10dB
    ... --langs kort_nl,kort_tr,kort_ar,kort_fa        (korte antwoorden, TTS)

Grenzen: alleen het Ververs-pad, één kanaal; versnelde spraak is geen echt snel gesproken
spraak (geen ingeslikte klanken), dus de tempocijfers zijn eerder te gunstig.
"""

import argparse
import json
import subprocess
import sys
import tempfile
import wave
import zlib
from pathlib import Path

import numpy as np
from scipy.signal import butter, fftconvolve, sosfilt

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent.parent)]

from scoring import UNRELIABLE_TEXT_MARKER, normalize, score_channel, technisch_geaccepteerd  # noqa: E402

SR = 16000
BASE = HERE / "stress"


def db(x):
    return 10 ** (x / 20)


def rms(a):
    return float(np.sqrt(np.mean(a ** 2))) + 1e-9


def read(path):
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


class Clip:
    """Audio + referentie; elke bewerking geeft zichzelf terug zodat ze te stapelen zijn."""

    def __init__(self, lang, seed):
        self.lang, self.rng = lang, np.random.default_rng(seed)
        self.audio = read(BASE / f"{lang}.wav").copy()
        self.utts = json.loads((BASE / f"{lang}.json").read_text(encoding="utf-8"))
        self.level = rms(np.concatenate([self.audio[u["start_ms"] * 16:u["end_ms"] * 16] for u in self.utts]))

    def tempo(self, f):
        out = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                              "-af", f"rubberband=tempo={f}", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-"],
                             input=self.audio.tobytes(), capture_output=True, check=True).stdout
        self.audio = np.frombuffer(out, np.float32).copy()
        self.utts = [{**u, "start_ms": int(u["start_ms"] / f), "end_ms": int(u["end_ms"] / f)} for u in self.utts]
        return self

    def _add(self, noise, snr):
        self.audio = self.audio + noise * (self.level * db(-snr) / rms(noise))
        return self

    def ruis(self, snr):  # roze ruis: ventilatie, verkeer
        n = len(self.audio)
        spec = np.fft.rfft(self.rng.standard_normal(n))
        spec /= np.sqrt(np.maximum(np.fft.rfftfreq(n, 1 / SR), 50))
        return self._add(np.fft.irfft(spec, n).astype(np.float32), snr)

    def _other_voice(self, lang):
        a = read(BASE / f"{lang}.wav")
        a = np.concatenate([a[u["start_ms"] * 16:u["end_ms"] * 16]
                            for u in json.loads((BASE / f"{lang}.json").read_text(encoding="utf-8"))])
        return np.resize(np.roll(a, int(self.rng.integers(len(a)))), len(self.audio))

    def stemmen(self, snr):  # geroezemoes: zes stemmen tegelijk
        others = [l for l in ("nl", "tr", "ar", "fa") if l != self.lang.split("_")[-1]]
        return self._add(sum(self._other_voice(l) for l in others * 2), snr)

    def tweede_spreker(self, snr):  # één verstaanbare andere spreker door alles heen
        return self._add(self._other_voice("tr" if self.lang.endswith("nl") else "nl"), snr)

    def geluiden(self, level_db, every_s=4.0):  # deur, voetstappen, hoest..., ook in de pauzes
        files = sorted((BASE / "geluiden").glob("*.wav"))
        pos = 0.5
        while pos < len(self.audio) / SR - 1:
            s = read(files[int(self.rng.integers(len(files)))])[:2 * SR]
            i = int(pos * SR)
            s = s[:len(self.audio) - i]
            self.audio[i:i + len(s)] += s * (self.level * db(level_db) / rms(s))
            pos += every_s * float(self.rng.uniform(0.6, 1.4))
        return self

    def galm(self, rt60, direct_db):  # direct_db: direct geluid t.o.v. de galm (laag = ver weg)
        n = int(rt60 * SR)
        tail = self.rng.standard_normal(n) * 10 ** (-3 * np.arange(n) / n)
        tail[:int(0.005 * SR)] = 0
        tail *= db(-direct_db) / np.sqrt(np.sum(tail ** 2))
        tail[0] = 1.0
        wet = fftconvolve(self.audio, tail)[:len(self.audio)].astype(np.float32)
        self.audio = wet * (rms(self.audio) / rms(wet))
        return self

    def volume(self, gain_db):
        self.audio, self.level = self.audio * db(gain_db), self.level * db(gain_db)
        return self

    def telefoon(self):
        sos = butter(6, [300, 3400], "bandpass", fs=SR, output="sos")
        self.audio = sosfilt(sos, self.audio).astype(np.float32)
        return self

    def alleen_geluid(self):
        self.audio, self.utts = np.zeros_like(self.audio), []
        return self.ruis(35).geluiden(0)


CONDITIONS = {
    "schoon": lambda c: c,
    "snel_1.25": lambda c: c.tempo(1.25),
    "snel_1.5": lambda c: c.tempo(1.5),
    "snel_1.75": lambda c: c.tempo(1.75),
    "ruis_20dB": lambda c: c.ruis(20),
    "ruis_10dB": lambda c: c.ruis(10),
    "ruis_5dB": lambda c: c.ruis(5),
    "ruis_0dB": lambda c: c.ruis(0),
    "stemmen_10dB": lambda c: c.stemmen(10),
    "stemmen_5dB": lambda c: c.stemmen(5),
    "tweede_spreker_15dB": lambda c: c.tweede_spreker(15),
    "tweede_spreker_6dB": lambda c: c.tweede_spreker(6),
    "geluiden": lambda c: c.ruis(35).geluiden(-6),
    "geluiden_hard": lambda c: c.ruis(35).geluiden(3),
    "galm": lambda c: c.galm(0.6, 0),
    "mic_ver_weg": lambda c: c.galm(0.7, -6).ruis(15).volume(-18),
    "zacht_-30dB": lambda c: c.volume(-30),
    "overstuurd": lambda c: c.volume(20),
    "telefoon": lambda c: c.telefoon(),
    "snel_1.5+ruis_10dB": lambda c: c.tempo(1.5).ruis(10),
    "snel_1.5+geluiden": lambda c: c.tempo(1.5).ruis(35).geluiden(-6),
    "snel_1.5+mic_ver_weg": lambda c: c.tempo(1.5).galm(0.7, -6).ruis(15).volume(-18),
    "alleen_geluid": lambda c: c.alleen_geluid(),
    "alleen_geluid_2": lambda c: c.alleen_geluid(),  # andere volgorde: ander startgetal
}


def align(ref, hyp):
    """-> (weggevallen, vervangen, extra) woorden."""
    n, m = len(ref), len(hyp)
    d = [[i + j if not i or not j else 0 for j in range(m + 1)] for i in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]), d[i - 1][j] + 1, d[i][j - 1] + 1)
    i, j, dele, sub, ins = n, m, 0, 0, 0
    while i or j:
        if i and j and d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            sub += ref[i - 1] != hyp[j - 1]
            i, j = i - 1, j - 1
        elif i and d[i][j] == d[i - 1][j] + 1:
            dele, i = dele + 1, i - 1
        else:
            ins, j = ins + 1, j - 1
    return dele, sub, ins


def score(utts, rows):
    m = score_channel(utts, rows)
    ref, hyp = (normalize(m[k]).split() for k in ("ref_text", "hyp_text"))
    dele, sub, ins = align(ref, hyp)
    starts = {s["start_ms"] for s in m["spurious_segments"]}
    return {"woorden": len(ref), "weg": dele, "fout": sub, "extra": ins, "gemist": m["missed"],
            "verzonnen": m["spurious"],
            "verzonnen_geaccepteerd": sum(technisch_geaccepteerd(r) for r in rows if r["start_ms"] in starts
                                    and r["text_final"] != UNRELIABLE_TEXT_MARKER),
            "regels": len(rows), "technisch_aandacht": sum(not technisch_geaccepteerd(r) for r in rows)}


def write_wav(path, audio):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--langs", default="nl,tr,ar,fa")
    ap.add_argument("--only", help="condities, komma-gescheiden")
    ap.add_argument("--keep", help="map om de gemaakte WAV's te bewaren (terugluisteren)")
    ap.add_argument("--temperature", default="0.0")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    from offline_refresh import decode
    from whisperlivekit.simul_whisper import backend
    asr = backend.BatchFasterWhisperASR(model="large-v3", language="nl", beam_size=7)
    asr.temperature = [float(t) for t in args.temperature.split(",")]
    asr.condition_on_previous_text, asr.initial_prompt = False, None

    result = {}
    tmp = Path(args.keep or tempfile.mkdtemp())
    tmp.mkdir(parents=True, exist_ok=True)
    for cond in (args.only.split(",") if args.only else CONDITIONS):
        for lang in args.langs.split(","):
            clip = CONDITIONS[cond](Clip(lang, zlib.crc32(f"{cond}/{lang}".encode())))
            path = tmp / f"{cond}_{lang}.wav"
            write_wav(path, clip.audio)
            rows = decode(asr, path, lang.split("_")[-1], False)
            if not args.keep:
                path.unlink()
            sc = score(clip.utts, rows)
            result[f"{cond}/{lang}"] = {"score": sc, "utterances": clip.utts, "segments": rows}
            print(f"{cond}/{lang}", sc, flush=True)
            Path(args.out).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    print("KLAAR")


if __name__ == "__main__":
    main()
