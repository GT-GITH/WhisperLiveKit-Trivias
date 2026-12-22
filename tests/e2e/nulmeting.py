"""Nulmeting (stap A van het meetplan): draait de vaste testsets door de ECHTE Ververs-route.

Gebruikt TranscriptionEngine, leak_masks en rebuild_channel_transcript zoals de server, zonder iets
aan de applicatie te wijzigen; de scores en woorden die de applicatie weggooit worden onderweg
meegelezen. Legt ook alles vast om de meting te herhalen (omgeving.json). Rekent niets uit:
dat doet nulmeting_score.py, zonder GPU.

    cd <projectmap> && .venv/bin/python tests/e2e/nulmeting.py --out /workspace/nulmeting/run1 [--only tolk_tr,...]

De blinde testset staat niet in SETS en wordt ook geweigerd als iemand hem opgeeft.
"""

import argparse
import hashlib
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import time
import wave
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

ap = argparse.ArgumentParser()
ap.add_argument("--out", type=Path, required=True)
ap.add_argument("--data", type=Path, default=HERE, help="map met scenarios/ en stress/")
ap.add_argument("--ami", type=Path, default=Path("/workspace/ami"))
ap.add_argument("--only")
opts = ap.parse_args()

BLIND = "bedreigde_vrouw"
HEARINGS = ("gehoor_tr_alevitisch", "gehoor_tr_dienstweigeraar", "gehoor_tr_ontslagen_leraar")
SCENARIOS = HEARINGS + ("gehoor_tr_3kanaal", "tolk_tr", "tolk_ar", "tolk_fa", "nl_basis", "nl_lange_pauze",
                        "muziek_tr", "muziek_zacht_tr", "ar_ma_routering")
STRESS = [f"{c}/{lg}" for c in ("schoon", "ruis_10dB", "ruis_0dB", "geluiden", "alleen_geluid", "alleen_geluid_2")
          for lg in ("nl", "tr", "ar", "fa")] + \
         [f"{c}/kort_{lg}" for c in ("schoon", "geluiden") for lg in ("nl", "tr", "ar", "fa")]
AMI = [f"{m}.{k}" for m in ("ES2004a", "IS1008a") for k in ("Lapel", "Headset")]
AMI_SECONDS = 600
# Echte Turkse spraak, maar de meegeleverde tekst komt van het systeem zelf: alleen om automatische acceptatie te tellen.
ZONDER_REF = [f"live_tr_youtube{n}" for n in ("", "2", "3", "4", "5")]
SETS = [f"scenario:{s}" for s in SCENARIOS] + [f"stress:{s}" for s in STRESS] + [f"ami:{s}" for s in AMI] + \
       [f"zonder_ref:{s}" for s in ZONDER_REF]

todo = SETS if not opts.only else [s for s in SETS if s.split(":", 1)[1] in opts.only.split(",")]
if BLIND in (opts.only or "") or any(BLIND in s for s in SETS):
    sys.exit("geweigerd: blinde testset")

# Serverinstellingen van scripts/init.sh --start (standaardwaarden).
SERVER_ARGS = ["--model", "large-v3", "--language", "nl", "--frame-threshold", "40", "--audio-min-len", "0.0",
               "--audio-max-len", "30.0", "--beams", "1", "--pcm-input",
               "--batch-model-registry", str(ROOT / "batch_model_registry.json")]

OUT = opts.out.resolve()
DATA = opts.data.resolve()
if OUT.exists():
    sys.exit(f"{OUT} bestaat al: een meting wordt nooit overschreven")
(OUT / "werk" / "recordings").mkdir(parents=True)
os.environ["TRIVIAS_AUTH_DIR"] = str(OUT / "werk" / "auth")
os.environ["TRIVIAS_LOG_FILE"] = str(OUT / "werk" / "server.log")
sys.path[:0] = [str(HERE), str(ROOT)]
os.chdir(OUT / "werk")  # recordings/ is relatief: raakt nooit echte sessies
sys.argv = ["nulmeting", *SERVER_ARGS]

import numpy as np  # noqa: E402

import stress_test  # noqa: E402
import whisperlivekit.TriviasServer as S  # noqa: E402
from whisperlivekit.leak_model import leak_masks  # noqa: E402
from whisperlivekit.simul_whisper import backend  # noqa: E402

stress_test.BASE = DATA / "stress"
handler = logging.FileHandler(OUT / "asr.log", encoding="utf-8")
handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(message)s"))
for naam in ("whisperlivekit.simul_whisper", "whisperlivekit.leak_model", "nulmeting"):
    lg = logging.getLogger(naam)
    lg.addHandler(handler)
    lg.setLevel(logging.DEBUG)
log = logging.getLogger("nulmeting")

captured = {}
_decode, _full = backend.BatchFasterWhisperASR._decode, backend.BatchFasterWhisperASR.transcribe_full


def decode_spy(self, *a, **k):
    segs, cov, noise = _decode(self, *a, **k)
    captured["words"] = [[w.word, round(w.start, 3), round(w.end, 3), round(w.probability, 4)]
                         for s in segs for w in (s.words or [])]
    return segs, cov, noise


def full_spy(self, *a, **k):
    captured["full"] = _full(self, *a, **k)
    return captured["full"]


backend.BatchFasterWhisperASR._decode = decode_spy
backend.BatchFasterWhisperASR.transcribe_full = full_spy


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 22):
            h.update(chunk)
    return h.hexdigest()


def cmd(*a):
    try:
        return subprocess.run(a, capture_output=True, text=True, timeout=60, cwd=ROOT).stdout.strip()
    except Exception as e:  # noqa: BLE001
        return f"niet beschikbaar: {e}"


def omgeving(engine):
    import ctranslate2
    from faster_whisper.utils import download_model
    asrs = {"standaard": engine.batch_asr, **engine._batch_asr_registry}
    modellen = {}
    for naam, asr in asrs.items():
        map_ = Path(asr.model_name) if Path(asr.model_name).is_dir() else Path(download_model(asr.model_name, local_files_only=True))
        modellen[naam] = {"model": asr.model_name, "map": str(map_.resolve()),
                          "instellingen": {k: getattr(asr, k) for k in ("language", "beam_size", "temperature",
                                           "condition_on_previous_text", "initial_prompt", "device", "compute_type")},
                          "sha256": {p.name: sha(p) for p in sorted(map_.iterdir()) if p.is_file()}}
    from whisperlivekit import leak_model
    from whisperlivekit.simul_whisper import chunked_vad, language_turns, segment_split
    const = {m.__name__.split(".")[-1]: {k: v for k, v in vars(m).items() if k.isupper() and isinstance(v, (int, float, str, bool, tuple))}
             for m in (backend, chunked_vad, language_turns, leak_model, segment_split)}
    cpu = [r.split(":")[1].strip() for r in Path("/proc/cpuinfo").read_text().splitlines() if r.startswith("model name")]
    code = sorted(p for p in (ROOT / "whisperlivekit").rglob("*") if p.suffix in (".py", ".onnx", ".pt", ".jit"))
    return {"commit": os.environ.get("NULMETING_COMMIT") or cmd("git", "rev-parse", "HEAD"),
            "code_sha256": hashlib.sha256("".join(f"{p.relative_to(ROOT)}{sha(p)}" for p in code).encode()).hexdigest(),
            "meetscript_sha256": sha(__file__), "server_args": SERVER_ARGS,
            "python": sys.version, "os": platform.platform(), "cpu": cpu[:1], "cpu_kernen": len(cpu),
            "gpu": cmd("nvidia-smi", "--query-gpu=name,driver_version,memory.total,vbios_version", "--format=csv,noheader"),
            "nvidia_smi": cmd("nvidia-smi").splitlines()[:4], "ctranslate2": ctranslate2.__version__,
            "ct2_compute_types": sorted(ctranslate2.get_supported_compute_types("cuda")),
            "env": {k: v for k, v in sorted(os.environ.items()) if k.startswith(("TRIVIAS_", "CT2_", "OMP_", "CUDA", "HF_HOME"))},
            "pakketten": cmd(sys.executable, "-m", "pip", "freeze").splitlines(),
            "modellen": modellen, "constanten": const}


def write_wav(path, f32_or_bytes):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(f32_or_bytes if isinstance(f32_or_bytes, bytes)
                      else (np.clip(f32_or_bytes, -1, 1) * 32767).astype(np.int16).tobytes())


def laad_set(item, rec):
    """-> ({kanaal: wav}, {kanaal: (lang, lang2)}, {kanaal: uitingen}); zet de audio als sessie klaar."""
    soort, naam = item.split(":", 1)
    ts = "20261220T000000Z"
    sid = "%08x-0000-0000-0000-000000000000" % zlib.crc32(item.encode())
    wavs, talen, utts = {}, {}, {}
    if soort in ("scenario", "zonder_ref"):
        ref = json.loads((DATA / "scenarios" / naam / "reference.json").read_text(encoding="utf-8"))
        for ch, info in ref["channels"].items():
            wavs[ch] = rec / f"session_{sid}_{ch}_{ts}.wav"
            shutil.copyfile(DATA / "scenarios" / naam / f"{ch}.wav", wavs[ch])
            talen[ch], utts[ch] = (info["lang"], info.get("lang2")), info["utterances"] if soort == "scenario" else []
    elif soort == "stress":
        cond, lang = naam.split("/")
        clip = stress_test.CONDITIONS[cond](stress_test.Clip(lang, zlib.crc32(naam.encode())))
        kaal = lang.split("_")[-1]
        ch = "employee" if kaal == "nl" else f"foreign_{kaal}"
        wavs[ch] = rec / f"session_{sid}_{ch}_{ts}.wav"
        write_wav(wavs[ch], clip.audio)
        talen[ch], utts[ch] = (kaal, None), clip.utts
    else:
        from ami_test import words
        meeting = naam.split(".")[0]
        for i, ch in enumerate(("employee", "lawyer", "interpreter", "default")):
            wavs[ch] = rec / f"session_{sid}_{ch}_{ts}.wav"
            with wave.open(str(opts.ami / f"{naam}-{i}.wav")) as w:
                write_wav(wavs[ch], w.readframes(AMI_SECONDS * 16000))
            talen[ch] = ("en", None)
            utts[ch] = [{"start_ms": int(a * 1000), "end_ms": int(b * 1000), "text": t}
                        for a, b, t in words(opts.ami, meeting, "ABCD"[i], AMI_SECONDS)]
    return sid, wavs, talen, utts


def main():
    t0 = time.time()
    engine = S.TranscriptionEngine(**vars(S.args))
    engine.get_batch_asr_for_channel("foreign_ar_ma")
    (OUT / "omgeving.json").write_text(json.dumps(
        {**omgeving(engine), "gestart": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)), "sets": todo,
         "uitgesloten": [BLIND]}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    rec = OUT / "werk" / "recordings"
    uit = {}
    for item in todo:
        sid, wavs, talen, utts = laad_set(item, rec)
        for ch, (l1, l2) in talen.items():
            S.session_manager.create_or_update(sid, None, {}, None, ch, l1, l2)
        audio = {ch: S._load_wav_f32(p) for ch, p in wavs.items()}
        log.info("### %s", item)
        masks = leak_masks(audio, 16000, session_id=sid) if len(audio) > 1 else {}
        uit[item] = {}
        for ch, p in wavs.items():
            log.info("### %s %s", item, ch)
            captured.clear()
            t = time.monotonic()
            entries, prov = S.rebuild_channel_transcript(sid, ch, p, engine, audio[ch], masks.get(ch))
            sec = time.monotonic() - t
            assert len(entries) == len(captured["full"]), (item, ch)
            for e, f in zip(entries, captured["full"]):
                ok, reden = backend.gate_batch_sentence(backend.mark_unreliable(f))
                assert ok == (e["kwaliteit"]["oordeel"] == "geen_bijzonderheden") and e["start_ms"] == int(round(f["start"] * 1000)), (item, ch)
                e.update({k: f[k] for k in ("avg_logprob", "compression_ratio", "no_speech_prob", "coverage", "likely_noise")},
                         reden=None if ok else reden, ruwe_tekst=f["text"])
            uit[item][ch] = {"taal": talen[ch], "duur_s": len(audio[ch]) / 16000, "reken_s": round(sec, 2),
                             "audio_sha256": sha(p), "uitingen": utts[ch], "regels": entries,
                             "woorden": captured["words"], "herkomst": prov}
            print(f"{item} {ch}: {len(entries)} regels, {prov['accepted']} automatisch geaccepteerd, {sec:.1f}s", flush=True)
            p.unlink()
        (OUT / "ruw.json").write_text(json.dumps(uit, ensure_ascii=False, default=float), encoding="utf-8")
    # Vingerafdruk van de inhoud: tijden, tekst en de automatische keuring. Zelfde vorm als vóór
    # 2026-12-22 (toen stond de geaccepteerde tekst in text_batch, anders None), zodat oude en
    # nieuwe runs op dezelfde invoer dezelfde hash geven.
    inhoud = {k: {c: [(r["start_ms"], r["end_ms"], r["text_final"],
                       r["text_final"] if r["kwaliteit"]["oordeel"] == "geen_bijzonderheden" else None)
                      for r in v["regels"]] for c, v in x.items()}
              for k, x in uit.items()}
    h = hashlib.sha256(json.dumps(inhoud, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    (OUT / "klaar.json").write_text(json.dumps({"inhoud_sha256": h, "duur_s": round(time.time() - t0, 1),
                                                "gpu_geheugen": cmd("nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader")}))
    print("KLAAR", h, flush=True)


if __name__ == "__main__":
    main()
