"""Eenmalig evaluatiescript, GEEN onderdeel van de reguliere pijplijn.

Doel: kiezen welk spraakmodel de batch (de definitieve tekst) voor Turks gebruikt.
Aanleiding 2026-12-09: large-v3 verstond op het tolkkanaal "takip" i.p.v. "terk" en maakte
het niet-bestaande woord "Yiğitmemenin"; woordzekerheid wees die fouten niet aan.

Kandidaten (alle open licentie): large-v3 (huidig), Turkse Whisper-fine-tunes
(Bitig Large, BuzzASR/turkish, turkmedstt general) en Qwen3-ASR-1.7B. Cijfers op
modelkaarten zijn van de makers zelf, dus hier eigen meting.

Testsets, alleen echte stemmen (TTS-gehoren zijn ongeschikt om modellen te vergelijken):
  fleurs     FLEURS tr_tr test (voorgelezen, alle fragmenten)
  cv         Common Voice 17 tr test (max 4 per spreker; kopie fsicoli/common_voice_17_0, CC0)
  nonspeech  ESC-50-geluiden + instrumentale muziek (FMA): hoort GEEN tekst op te leveren
Let op: fine-tunes zijn vaak op de train-delen van FLEURS en Common Voice getraind; de
test-delen zijn wel apart, maar het blijft hun "eigen soort" audio. Daarom (prep-gesprek)
ook spontane spraak waar de fine-tunes niet op trainden:
  worldspeech  Turks parlement, WorldSpeech tr_tr test (disco-eth/WorldSpeech, CC-BY-NC;
               menselijke transcriptie; max 100 per sessie)
  mediaspeech  Turks nieuws/media, MediaSpeech tr (ymoslem/MediaSpeech, CC-BY-4.0)
  piper_kaal / piper_tolk  (2026-12-11) dezelfde FLEURS-zinnen uitgesproken door de Piper-stem van de
               testgehoren: kaal (= vreemdeling) en +2 halve tonen, iets sneller (= tolk). Score vergelijkt
               ze met de echte stemmen op precies dezelfde zinnen: komen herkenningsfouten door de computerstem?
"zonder cijfers" in de score laat fragmenten weg waar referentie of een model cijfers
schrijft: MediaSpeech schrijft getallen uit, large-v3 niet; dat is geen verstaanfout.

Gebruik op de pod (server-venv; Qwen in een eigen venv, zie --help):
  python scripts/eval_turkish_asr_models.py prep
  python scripts/eval_turkish_asr_models.py prep-gesprek   (voegt worldspeech/mediaspeech toe)
  e2e-venv/bin/python scripts/eval_turkish_asr_models.py prep-piper --n 200   (Piper zit in de e2e-venv)
  python scripts/eval_turkish_asr_models.py run  --name large-v3 --model large-v3
  python scripts/eval_turkish_asr_models.py run  --name bitig --model /workspace/models/tr-bitig/ct2
  python scripts/eval_turkish_asr_models.py run  --name qwen3-asr --qwen Qwen/Qwen3-ASR-1.7B
  python scripts/eval_turkish_asr_models.py score
Decodeerinstellingen gelijk aan de batch: float16, beam 7, temperatuur 0, geen eerdere tekst.
"""
import argparse
import collections
import io
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_ENABLE_HF_TRANSFER", "0")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests" / "e2e"))
from scoring import edit_distance, normalize  # noqa: E402  zelfde telling als de e2e-suite

OUT = Path(os.environ.get("TR_EVAL_DIR", "/workspace/eval_tr"))
SR = 16000
CV_REPO = "fsicoli/common_voice_17_0"
FMA_REPO = "benjamin-paine/free-music-archive-commercial-16khz-full"


def _write(audio, path):
    import soundfile as sf
    sf.write(path, audio, SR, subtype="PCM_16")


def _decode(raw: bytes):
    import librosa
    import soundfile as sf
    try:
        audio, sr = sf.read(io.BytesIO(raw), dtype="float32")
    except Exception:
        audio, sr = librosa.load(io.BytesIO(raw), sr=None, mono=True)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != SR:
        audio = librosa.resample(audio, orig_sr=sr, target_sr=SR)
    return audio


def prep(args):
    import csv
    import tarfile
    from datasets import Audio, load_dataset
    from huggingface_hub import hf_hub_download
    (OUT / "wav").mkdir(parents=True, exist_ok=True)
    rows = []

    ds = load_dataset("google/fleurs", "tr_tr", split="test").cast_column("audio", Audio(decode=False))
    for i, x in enumerate(ds):
        p = OUT / "wav" / f"fleurs_{i}.wav"
        _write(_decode(x["audio"]["bytes"]), p)
        rows.append(dict(id=f"fleurs_{i}", set="fleurs", wav=str(p), ref=x["raw_transcription"]))
    print("fleurs", sum(r["set"] == "fleurs" for r in rows), flush=True)

    tsv = hf_hub_download(CV_REPO, "transcript/tr/test.tsv", repo_type="dataset")
    want = {r["path"]: r for r in csv.DictReader(open(tsv, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE)}
    per_spk, n = collections.Counter(), 0
    for shard in range(10):
        try:
            tar = tarfile.open(hf_hub_download(CV_REPO, f"audio/tr/test/tr_test_{shard}.tar", repo_type="dataset"))
        except Exception:
            break
        for m in tar:
            r = want.get(m.name.split("/")[-1])
            if not r or n >= args.cv_n or per_spk[r["client_id"]] >= 4:
                continue
            per_spk[r["client_id"]] += 1
            p = OUT / "wav" / f"cv_{n}.wav"
            _write(_decode(tar.extractfile(m).read()), p)
            rows.append(dict(id=f"cv_{n}", set="cv", wav=str(p), ref=r["sentence"], spk=r["client_id"][:12]))
            n += 1
        if n >= args.cv_n:
            break
    print("cv", n, "sprekers", len(per_spk), flush=True)

    k = 0
    for x in load_dataset("ashraq/esc50", split="train", streaming=True).cast_column("audio", Audio(decode=False)):
        if k >= 40:
            break
        p = OUT / "wav" / f"esc_{k}.wav"
        _write(_decode(x["audio"]["bytes"]), p)
        rows.append(dict(id=f"esc_{k}", set="nonspeech", wav=str(p), ref="", kind=x.get("category")))
        k += 1
    m = 0
    for x in load_dataset(FMA_REPO, split="train", streaming=True).cast_column("audio", Audio(decode=False)):
        if m >= 20:
            break
        audio = _decode(x["audio"]["bytes"])[: 30 * SR]
        if len(audio) < 10 * SR:
            continue
        p = OUT / "wav" / f"music_{m}.wav"
        _write(audio, p)
        rows.append(dict(id=f"music_{m}", set="nonspeech", wav=str(p), ref="", kind="music"))
        m += 1
    print("nonspeech", k + m, flush=True)

    with open(OUT / "manifest.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("KLAAR", len(rows))


def prep_gesprek(args):
    """Parlement (WorldSpeech) en media (MediaSpeech) toevoegen aan manifest.jsonl."""
    import pyarrow.parquet as pq
    from huggingface_hub import HfApi, hf_hub_download
    (OUT / "wav").mkdir(parents=True, exist_ok=True)
    rows = []
    files = sorted(f for f in HfApi().list_repo_files("disco-eth/WorldSpeech", repo_type="dataset")
                   if f.startswith("data/tr_tr/test-"))
    per_session = collections.Counter()
    for f in files:
        for x in pq.read_table(hf_hub_download("disco-eth/WorldSpeech", f, repo_type="dataset")).to_pylist():
            if per_session[x["session_date"]] >= args.per_session or not (x["human_transcript"] or "").strip():
                continue
            per_session[x["session_date"]] += 1
            i = sum(per_session.values()) - 1
            p = OUT / "wav" / f"ws_{i}.wav"
            _write(_decode(x["audio"]["bytes"]), p)
            rows.append(dict(id=f"ws_{i}", set="worldspeech", wav=str(p), ref=x["human_transcript"],
                             session=x["session_date"]))
    print("worldspeech", len(rows), "sessies", len(per_session), flush=True)
    n = 0
    for f in ("tr/train-00000-of-00002.parquet", "tr/train-00001-of-00002.parquet"):
        for x in pq.read_table(hf_hub_download("ymoslem/MediaSpeech", f, repo_type="dataset")).to_pylist():
            if n >= args.ms_n:
                break
            p = OUT / "wav" / f"ms_{n}.wav"
            _write(_decode(x["audio"]["bytes"]), p)
            rows.append(dict(id=f"ms_{n}", set="mediaspeech", wav=str(p), ref=x["sentence"]))
            n += 1
    print("mediaspeech", n, flush=True)
    with open(OUT / "manifest.jsonl", "a", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("KLAAR", len(rows))


def prep_piper(args):
    """Eerste --n FLEURS-zinnen (manifest) opnieuw uitspreken met de Turkse Piper-stem van de testgehoren."""
    from build_scenarios import load_tts
    from script_to_recipe import VOICES
    rows = [json.loads(line) for line in open(OUT / "manifest.jsonl", encoding="utf-8")]
    have = {r["id"] for r in rows}
    stemmen = {"piper_kaal": VOICES[("V", "tr")], "piper_tolk": VOICES[("T", "tr")]}
    new = []
    for r in rows:
        if r["set"] != "fleurs" or int(r["id"].split("_")[1]) >= args.n:
            continue
        for naam, stem in stemmen.items():
            i = f"{naam}_{r['id'].split('_')[1]}"
            if i in have:
                continue
            audio, _ = load_tts(dict(stem, text=r["ref"]))
            p = OUT / "wav" / f"{i}.wav"
            _write(audio, p)
            new.append(dict(id=i, set=naam, wav=str(p), ref=r["ref"]))
    with open(OUT / "manifest.jsonl", "a", encoding="utf-8") as fh:
        for r in new:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("KLAAR", len(new))


def run(args):
    import soundfile as sf
    rows = [json.loads(line) for line in open(OUT / "manifest.jsonl", encoding="utf-8")]
    if args.limit:
        rows = [r for r in rows if r["set"] != "fleurs" or int(r["id"].split("_")[1]) < args.limit]
    (OUT / "hyp").mkdir(exist_ok=True)
    if args.qwen:
        import torch
        from qwen_asr import Qwen3ASRModel
        model = Qwen3ASRModel.from_pretrained(args.qwen, dtype=torch.bfloat16, device_map="cuda:0")

        def transcribe(audio):
            return model.transcribe(audio=(audio, SR), language="Turkish")[0].text
    else:
        from faster_whisper import WhisperModel
        model = WhisperModel(args.model, device="cuda", compute_type="float16")

        def transcribe(audio):
            segs, _ = model.transcribe(audio, language="tr", beam_size=7, temperature=[0.0],
                                       condition_on_previous_text=False, vad_filter=False)
            return " ".join(s.text.strip() for s in segs).strip()

    t0 = time.time()
    path = OUT / "hyp" / f"{args.name}.jsonl"
    done = {json.loads(l)["id"] for l in open(path, encoding="utf-8")} if path.exists() else set()
    with open(path, "a", encoding="utf-8", buffering=1) as f:  # per regel weg: hervatbaar na afbreken
        for i, r in enumerate(rows):
            if r["id"] in done:
                continue
            audio, _ = sf.read(r["wav"], dtype="float32")
            f.write(json.dumps(dict(id=r["id"], hyp=transcribe(audio)), ensure_ascii=False) + "\n")
            if i % 100 == 0:
                print(f"{args.name} {i}/{len(rows)} {time.time() - t0:.0f}s", flush=True)
    print(f"KLAAR {args.name} {len(rows)} in {time.time() - t0:.0f}s")


def score(args):
    rows = {r["id"]: r for r in (json.loads(l) for l in open(OUT / "manifest.jsonl", encoding="utf-8"))}
    names = sorted(p.stem for p in (OUT / "hyp").glob("*.jsonl"))
    hyps = {n: {h["id"]: h["hyp"] for h in (json.loads(l) for l in open(OUT / "hyp" / f"{n}.jsonl", encoding="utf-8"))}
            for n in names}
    sets = list(dict.fromkeys(r["set"] for r in rows.values() if r["set"] != "nonspeech"))
    has_digit = lambda t: any(c.isdigit() for c in t)
    no_digits = {i for i, r in rows.items()
                 if not has_digit(r["ref"]) and not any(has_digit(hyps[n].get(i, "")) for n in names)}

    def _wer(n, ids):
        we = sum(edit_distance(normalize(rows[i]["ref"]).split(), normalize(hyps[n][i]).split()) for i in ids)
        return we / max(1, sum(len(normalize(rows[i]["ref"]).split()) for i in ids))

    print(f"{'model':16} {'set':12} {'n':>5} {'WER':>7} {'CER':>7}  {'zonder cijfers (n)':>20}   nonspeech: fragm. met tekst / woorden")
    for n in names:
        for s in sets:
            ids = [i for i, r in rows.items() if r["set"] == s and i in hyps[n]]
            if not ids:
                continue
            ce = sum(edit_distance(normalize(rows[i]["ref"]).replace(" ", ""), normalize(hyps[n][i]).replace(" ", "")) for i in ids)
            cn = sum(len(normalize(rows[i]["ref"]).replace(" ", "")) for i in ids)
            nd = [i for i in ids if i in no_digits]
            fout = sum(normalize(rows[i]["ref"]) != normalize(hyps[n][i]) for i in nd)
            print(f"{n:16} {s:12} {len(ids):5} {_wer(n, ids):7.1%} {ce / cn:7.1%}  {_wer(n, nd):12.1%} ({len(nd)})"
                  f"  zinnen met afwijking {fout / max(1, len(nd)):.0%}")
            if s.startswith("piper_"):  # zelfde zinnen, echte stem
                echt = [f"fleurs_{i.rsplit('_', 1)[1]}" for i in nd]
                echt = [i for i in echt if i in hyps[n]]
                fout = sum(normalize(rows[i]["ref"]) != normalize(hyps[n][i]) for i in echt)
                print(f"{n:16} {'  echt, idem':12} {len(echt):5} {'':15}  {_wer(n, echt):12.1%} ({len(echt)})"
                      f"  zinnen met afwijking {fout / max(1, len(echt)):.0%}")
        ns = [i for i, r in rows.items() if r["set"] == "nonspeech" and i in hyps[n]]
        if ns:
            words = [len(normalize(hyps[n][i]).split()) for i in ns]
            print(f"{n:16} {'nonspeech':12} {len(ns):5}   {sum(w > 0 for w in words)} met tekst, {sum(words)} woorden")
    if args.examples and len(names) > 1:
        print(f"\nVoorbeelden waar de modellen verschillen (max {args.examples}):")
        shown = 0
        for i, r in rows.items():
            if r["set"] == "nonspeech" or not all(i in hyps[n] for n in names):
                continue
            outs = {n: normalize(hyps[n][i]) for n in names}
            if len(set(outs.values())) > 1:
                print(f"\n[{i}] REF: {r['ref']}")
                for n in names:
                    mark = "=" if outs[n] == normalize(r["ref"]) else " "
                    print(f"  {mark} {n:14} {hyps[n][i]}")
                shown += 1
                if shown >= args.examples:
                    break


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prep")
    p.add_argument("--cv-n", type=int, default=400)
    g = sub.add_parser("prep-gesprek")
    g.add_argument("--per-session", type=int, default=100)
    g.add_argument("--ms-n", type=int, default=1000)
    q = sub.add_parser("prep-piper")
    q.add_argument("--n", type=int, default=200)
    r = sub.add_parser("run")
    r.add_argument("--name", required=True)
    r.add_argument("--model", help="faster-whisper: modelnaam of CT2-map")
    r.add_argument("--qwen", help="Qwen3-ASR-repo; draai dan in de venv met het pakket qwen-asr")
    r.add_argument("--limit", type=int, default=0, help="alleen de eerste N FLEURS-fragmenten (snelle proef)")
    s = sub.add_parser("score")
    s.add_argument("--examples", type=int, default=25)
    a = ap.parse_args()
    {"prep": prep, "prep-gesprek": prep_gesprek, "prep-piper": prep_piper, "run": run, "score": score}[a.cmd](a)


if __name__ == "__main__":
    main()
