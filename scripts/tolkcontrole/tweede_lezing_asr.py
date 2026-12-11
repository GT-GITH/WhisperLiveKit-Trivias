"""Tweede lezing: Qwen3-ASR schrijft elke beurt van de testgehoren nog eens uit (naast Whisper, asr_naar_beurten.py).

Per beurt geknipt op de tijden uit reference.json (+0,2 s aan elke kant), taal = taal van de beurt. Dat is iets
gunstiger dan Whisper, dat het hele kanaal in één keer kreeg; in het product zou de tweede lezing op de tijden van de
Whisper-segmenten knippen.

Gebruik (pod, venv met het pakket qwen-asr; scenario's gebouwd zoals in de README):
  python scripts/tolkcontrole/tweede_lezing_asr.py scripts/tolkcontrole/asr_beurten.json qwen_beurten.json <naam> [...]
Uit: zelfde vorm als asr_beurten.json ({naam: {"fout": {beurt: tekst}, "schoon": ..., "duur_s": ...}}).
"""
import json
import sys
import time
from pathlib import Path

import soundfile as sf

E2E = Path(__file__).resolve().parents[2] / "tests" / "e2e"
TAAL = {"tr": "Turkish", "nl": "Dutch"}
MARGE = 0.2
SR = 16000


def main():
    import torch
    from qwen_asr import Qwen3ASRModel
    model = Qwen3ASRModel.from_pretrained("Qwen/Qwen3-ASR-1.7B", dtype=torch.bfloat16, device_map="cuda:0")
    whisper = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    uit, t0, n = {}, time.time(), 0
    for naam in sys.argv[3:]:
        uit[naam] = {"duur_s": whisper[naam]["duur_s"]}
        for v, scenario in (("fout", naam), ("schoon", naam + "_schoon")):
            ref = json.loads((E2E / "scenarios" / scenario / "reference.json").read_text(encoding="utf-8"))
            teksten = {}
            for ch, info in ref["channels"].items():
                audio, sr = sf.read(E2E / "scenarios" / scenario / f"{ch}.wav", dtype="float32")
                assert sr == SR
                for u in info["utterances"]:
                    m = u.get("meta") or {}
                    if not m.get("turn"):
                        continue
                    a = audio[max(0, int((u["start_ms"] / 1000 - MARGE) * SR)): int((u["end_ms"] / 1000 + MARGE) * SR)]
                    teksten[str(m["turn"])] = model.transcribe(audio=(a, SR), language=TAAL[m["lang"]])[0].text.strip()
                    n += 1
            uit[naam][v] = teksten
            print(f"{scenario}: {len(teksten)} beurten, {time.time() - t0:.0f}s", flush=True)
    Path(sys.argv[2]).write_text(json.dumps(uit, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"KLAAR {n} beurten in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
