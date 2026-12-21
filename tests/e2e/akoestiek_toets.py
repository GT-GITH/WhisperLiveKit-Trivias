"""Akoestische toets: steunt de opname het voorstel of de herkende tekst?

    stap 1 (venv met piper-tts):    python akoestiek_toets.py knip gevallen.json <wavmap> <scenariomap>
    stap 2 (venv met transformers): python akoestiek_toets.py score gevallen.json <wavmap> scores.json [--model openai/whisper-large-v3]

Score per geval: d = [logkans(alt) - logkans(herkend)] op de opname, min hetzelfde verschil op ruis
van dezelfde lengte (zo telt alleen wat het geluid toevoegt, niet hoe 'gewoon' een tekst is).
d > 0: de opname past beter bij het voorstel. Grenzen worden pas daarna op de dev-helft gekozen.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

SR = 16000
MARGE = 0.3


def knip(gevallen, wavmap, scenmap):
    import soundfile as sf
    sys.path.insert(0, str(Path(scenmap).parent))
    from build_scenarios import load_tts
    wavmap.mkdir(parents=True, exist_ok=True)
    cache = {}
    for g in gevallen:
        uit = wavmap / f"{g['id']}.wav"
        if uit.exists():
            continue
        a = g["audio"]
        if "scenario" in a:
            k = (a["scenario"], a["kanaal"])
            if k not in cache:
                cache[k], sr = sf.read(Path(scenmap) / a["scenario"] / f"{a['kanaal']}.wav", dtype="float32")
                assert sr == SR
            x = cache[k][max(0, int((a["start_ms"] / 1000 - MARGE) * SR)): int((a["end_ms"] / 1000 + MARGE) * SR)]
        else:
            x, _ = load_tts({"tts": a["tts"], "text": a["tekst"]})
            x = np.concatenate([np.zeros(int(MARGE * SR), np.float32), x, np.zeros(int(MARGE * SR), np.float32)])
        sf.write(uit, x, SR)
    print("geknipt", len(gevallen))


def qwen_lp(model):
    """Qwen3-ASR (transformers >= 5.13): som van de log-kansen van de doeltekst, vast voorvoegsel 'language X<asr_text>'."""
    import torch
    from transformers import AutoProcessor, Qwen3ASRForConditionalGeneration
    proc = AutoProcessor.from_pretrained(model)
    m = Qwen3ASRForConditionalGeneration.from_pretrained(model, dtype=torch.bfloat16).cuda().eval()
    naam = {"nl": "Dutch", "tr": "Turkish"}

    def lp(audio, taal, tekst):
        conv = [{"role": "user", "content": [{"type": "audio", "audio": audio}]},
                {"role": "assistant", "content": [{"type": "text", "text": f"language {naam[taal]}<asr_text>{tekst.strip()}"}]}]
        x = proc.apply_chat_template(conv, tokenize=True, return_dict=True, processor_kwargs={"output_labels": True, "sampling_rate": SR}).to(m.device, m.dtype)
        lab = x.pop("labels")
        with torch.no_grad():
            l = torch.log_softmax(m(**x).logits.float(), -1)[0, :-1]
        y = lab[0, 1:]
        keep = y != -100
        return float(l[keep].gather(-1, y[keep].unsqueeze(-1)).sum())
    return lp, torch


def score(gevallen, wavmap, uitpad, model):
    import soundfile as sf
    if "Qwen3-ASR" in model:
        lp, torch = qwen_lp(model)
        return lus(gevallen, wavmap, uitpad, model, lp, torch, sf)
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor
    proc = WhisperProcessor.from_pretrained(model)
    m = WhisperForConditionalGeneration.from_pretrained(model, torch_dtype=torch.float16).cuda().eval()
    tok = proc.tokenizer

    def lp(audio, taal, tekst):
        with torch.no_grad():
            f = proc(audio, sampling_rate=SR, return_tensors="pt").input_features.half().cuda()
            tok.set_prefix_tokens(language=taal, task="transcribe", predict_timestamps=False)
            ids = torch.tensor([tok(" " + tekst.strip()).input_ids]).cuda()
            l = torch.log_softmax(m(input_features=f, decoder_input_ids=ids[:, :-1]).logits.float(), -1)
            return float(l.gather(-1, ids[:, 1:].unsqueeze(-1)).squeeze()[3:].sum())

    return lus(gevallen, wavmap, uitpad, model, lp, torch, sf)


def lus(gevallen, wavmap, uitpad, model, lp, torch, sf):
    rng = np.random.default_rng(0)
    uit, t0 = [], time.time()
    for g in gevallen:
        x, _ = sf.read(wavmap / f"{g['id']}.wav", dtype="float32")
        ruis = (rng.standard_normal(len(x)) * 0.01).astype(np.float32)
        s = {k: lp(x, g["taal"], g[k]) for k in ("herkend", "alt")}
        n = {k: lp(ruis, g["taal"], g[k]) for k in ("herkend", "alt")}
        uit.append({"id": g["id"], "opname": s, "ruis": n, "d": (s["alt"] - s["herkend"]) - (n["alt"] - n["herkend"])})
    Path(uitpad).write_text(json.dumps({"model": model, "torch": torch.__version__, "gpu": torch.cuda.get_device_name(),
                                        "s": round(time.time() - t0, 1), "scores": uit}, ensure_ascii=False, indent=0), encoding="utf-8")
    print("gescoord", len(uit), round(time.time() - t0, 1), "s")


if __name__ == "__main__":
    stap, gev, wav = sys.argv[1], json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")), Path(sys.argv[3])
    if stap == "knip":
        knip(gev, wav, sys.argv[4])
    else:
        score(gev, wav, sys.argv[4], sys.argv[6] if len(sys.argv) > 6 and sys.argv[5] == "--model" else "openai/whisper-large-v3")
