"""Somalische herkenningsmodellen op dezelfde spraak vergelijken (2027-01-01).

  python somalisch_modellen.py materiaal <map>                 testspraak ophalen (pod; ~2 GB)
  python somalisch_modellen.py hf <map> <naam> <repo>          rechtstreeks met transformers, greedy
  python somalisch_modellen.py fw <map> <naam> <ct2-map>       via faster-whisper, zoals in onze keten, met woordtijden
  python somalisch_modellen.py score <map>                     cijfers (alleen standaardbibliotheek)

Spraak: FLEURS so_so test (voorgelezen, 300 willekeurige opnames, vaste seed) en badrex/afri-voices-somali-speech
(mensen beschrijven een foto, ongescript; alle 500, tot 30 s). Inhoud blijft buiten Git (tests/e2e/results).

Eisen, vastgelegd vóór de meting. "Kansrijk" = op de ONGESCRIPTE spraak alle drie:
  E1 letterfouten (CER) <= 20 %;  E2 hoogstens 5 % van de opnames onbruikbaar (CER > 50 %);
  E3 duidelijk beter dan large-v3 (95 %-interval van het CER-verschil per opname ligt onder 0).
Letterfouten zijn de hoofdmaat: Somalische spelling en woordgrenzen wisselen sterk, woordfouten overdrijven.
"""
import json
import random
import re
import sys
import time
import unicodedata
from pathlib import Path

E1_CER, E2_ONBRUIKBAAR, MAX_S, SEED = 0.20, 0.05, 30.0, 20270101


def materiaal(uit: Path):
    import csv
    import io
    import tarfile

    import pyarrow.parquet as pq
    import soundfile as sf
    from huggingface_hub import hf_hub_download
    (uit / "wav").mkdir(parents=True, exist_ok=True)
    lijst, weg = [], {"fleurs": 0, "ongescript": 0}

    def bewaar(bron, naam, data, tekst, spreker):
        y, sr = sf.read(io.BytesIO(data), dtype="float32")
        y = y.mean(axis=1) if y.ndim > 1 else y
        if sr != 16000:
            import librosa
            y = librosa.resample(y, orig_sr=sr, target_sr=16000)
        if len(y) / 16000 > MAX_S or not tekst.strip():
            weg[bron] += 1
            return
        sf.write(uit / "wav" / f"{naam}.wav", y, 16000, subtype="PCM_16")
        lijst.append({"id": naam, "bron": bron, "duur_s": round(len(y) / 16000, 2), "tekst": tekst, "spreker": spreker})

    haal = lambda repo, f: hf_hub_download(repo, f, repo_type="dataset")  # noqa: E731
    with open(haal("google/fleurs", "data/so_so/test.tsv"), encoding="utf-8") as f:
        rijen = {r[1]: r for r in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)}
    kies = set(random.Random(SEED).sample(sorted(rijen), min(300, len(rijen))))
    with tarfile.open(haal("google/fleurs", "data/so_so/audio/test.tar.gz")) as t:
        for m in t:
            n = Path(m.name).name
            if m.isfile() and n in kies:
                bewaar("fleurs", "f_" + Path(n).stem, t.extractfile(m).read(), rijen[n][2], None)
    i = 0
    for d in range(3):
        tab = pq.read_table(haal("badrex/afri-voices-somali-speech", f"data/train-0000{d}-of-00003.parquet"),
                            columns=["transcription", "speaker_id", "audio"])
        for r in tab.to_pylist():
            bewaar("ongescript", f"a_{i:03d}", r["audio"]["bytes"], r["transcription"] or "", r["speaker_id"])
            i += 1
    (uit / "lijst.json").write_text(json.dumps(lijst, ensure_ascii=False), encoding="utf-8")
    for b in weg:
        x = [q for q in lijst if q["bron"] == b]
        print(b, len(x), "opnames,", round(sum(q["duur_s"] for q in x) / 60, 1), "min,",
              len({q["spreker"] for q in x}), "sprekers; weggelaten (te lang/leeg):", weg[b])


def _lijst(uit, n=None):
    lijst = json.loads((uit / "lijst.json").read_text(encoding="utf-8"))
    return sorted(lijst, key=lambda x: x["duur_s"])[:n]


def _schrijf(uit, naam, regels, duur, **extra):
    (uit / f"uit_{naam}.json").write_text(json.dumps({"naam": naam, "duur_s": round(duur, 1), **extra, "uit": regels},
                                                    ensure_ascii=False), encoding="utf-8")
    print(naam, len(regels), "opnames in", round(duur), "s")


def hf(uit: Path, naam: str, repo: str, batch=16):
    import soundfile as sf
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor
    proc = WhisperProcessor.from_pretrained(repo)
    model = WhisperForConditionalGeneration.from_pretrained(repo, torch_dtype=torch.float16).to("cuda").eval()
    # BuzzASR heeft de taal ingebakken en eigen decodeerinstellingen op de modelkaart
    kw = {"no_repeat_ngram_size": 3, "repetition_penalty": 1.2} if "BuzzASR" in repo else {"language": "so", "task": "transcribe"}
    lijst, regels, t0 = _lijst(uit), {}, time.time()
    for i in range(0, len(lijst), batch):
        deel = lijst[i:i + batch]
        y = [sf.read(uit / "wav" / f"{x['id']}.wav", dtype="float32")[0] for x in deel]
        inv = proc(y, sampling_rate=16000, return_tensors="pt", return_attention_mask=True)
        with torch.no_grad():
            ids = model.generate(inv.input_features.to("cuda").half(), attention_mask=inv.attention_mask.to("cuda"),
                                 num_beams=1, do_sample=False, max_new_tokens=220, **kw)
        for x, t in zip(deel, proc.batch_decode(ids, skip_special_tokens=True)):
            regels[x["id"]] = {"tekst": t.strip()}
    _schrijf(uit, naam, regels, time.time() - t0, repo=repo, revisie=getattr(model.config, "_commit_hash", None),
             vram_gb=round(torch.cuda.max_memory_allocated() / 1e9, 1))


def fw(uit: Path, naam: str, pad: str, n=None, apparaat="cuda"):
    import soundfile as sf
    from faster_whisper import WhisperModel
    m = WhisperModel(pad, device=apparaat, compute_type="float16" if apparaat == "cuda" else "int8")
    regels, t0 = {}, time.time()
    for x in _lijst(uit, n):
        segs, _ = m.transcribe(sf.read(uit / "wav" / f"{x['id']}.wav", dtype="float32")[0], language="so", task="transcribe", beam_size=5,
                               condition_on_previous_text=False, word_timestamps=True)
        segs = list(segs)
        regels[x["id"]] = {"tekst": " ".join(s.text.strip() for s in segs),
                           "woorden": [[w.word.strip(), round(w.start, 2), round(w.end, 2)] for s in segs for w in s.words or []]}
    _schrijf(uit, naam, regels, time.time() - t0, repo=pad)


def norm(s: str) -> list:
    s = unicodedata.normalize("NFKC", s).lower().replace("’", "'").replace("`", "'")
    return re.sub(r"[^\w\s']", " ", s).split()


def afstand(a, b) -> int:
    p = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        c = [i]
        for j, y in enumerate(b, 1):
            c.append(min(p[j] + 1, c[-1] + 1, p[j - 1] + (x != y)))
        p = c
    return p[-1]


def herhaalt(w: list) -> bool:
    """Vier keer hetzelfde woord, of drie keer dezelfde 2-4 woorden, direct achter elkaar."""
    return any(all(w[i:i + n] == w[i + k * n:i + (k + 1) * n] for k in range(1, 4 if n == 1 else 3))
               for n in (1, 2, 3, 4) for i in range(len(w) - n * (3 if n == 1 else 2)) if len(w[i:i + n]) == n
               and i + n * (4 if n == 1 else 3) <= len(w))


def meet(ref: str, hyp: str) -> dict:
    r, h = norm(ref), norm(hyp)
    a, b = "".join(r), "".join(h)   # zonder spaties: woordgrenzen wisselen in het Somalisch
    return {"we": afstand(r, h), "w": len(r), "ce": afstand(a, b), "c": len(a), "leeg": not h, "lus": herhaalt(h),
            "half": len(b) < 0.5 * len(a), "dubbel": len(b) > 1.5 * len(a)}


def _interval(paren, n=1000):
    rnd, uit = random.Random(SEED), []
    for _ in range(n):
        s = [paren[rnd.randrange(len(paren))] for _ in paren]
        uit.append(sum(x[0] - x[1] for x in s) / sum(x[2] for x in s))
    uit.sort()
    return uit[int(.025 * n)], uit[int(.975 * n)]


def score(uit: Path):
    lijst = _lijst(uit)
    runs = {p.stem[4:]: json.loads(p.read_text(encoding="utf-8")) for p in sorted(uit.glob("uit_*.json"))}
    res = {}
    for bron in ("fleurs", "ongescript"):
        xs = [x for x in lijst if x["bron"] == bron]
        print(f"\n== {bron}: {len(xs)} opnames")
        m = {n: {x["id"]: meet(x["tekst"], r["uit"][x["id"]]["tekst"]) for x in xs if x["id"] in r["uit"]} for n, r in runs.items()}
        for n, d in m.items():
            v = list(d.values())
            if not v:
                continue
            c = {"n": len(v), "wer": sum(q["we"] for q in v) / sum(q["w"] for q in v),
                 "cer": sum(q["ce"] for q in v) / sum(q["c"] for q in v),
                 "onbruikbaar": sum(q["ce"] > .5 * q["c"] for q in v) / len(v),
                 **{k: sum(q[k] for q in v) for k in ("leeg", "lus", "half", "dubbel")}}
            basis = m.get(n.split("_")[0] + "_largev3")
            if basis and not n.endswith("largev3"):
                c["verschil_cer_95"] = _interval([(d[i]["ce"], basis[i]["ce"], d[i]["c"]) for i in d if i in basis])
            if bron == "ongescript" and "verschil_cer_95" in c:
                c["E1"], c["E2"], c["E3"] = c["cer"] <= E1_CER, c["onbruikbaar"] <= E2_ONBRUIKBAAR, c["verschil_cer_95"][1] < 0
            res[f"{bron}/{n}"] = c
            print(f"{n:14s}", {k: (round(q, 3) if isinstance(q, float) else q if not isinstance(q, tuple) else
                                   [round(z, 3) for z in q]) for k, q in c.items()})
    (uit / "score.json").write_text(json.dumps(res, indent=1), encoding="utf-8")


if __name__ == "__main__":
    wat, map_ = sys.argv[1], Path(sys.argv[2])
    {"materiaal": materiaal, "hf": hf, "fw": fw, "score": score}[wat](map_, *sys.argv[3:])
