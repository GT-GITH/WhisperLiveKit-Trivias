"""Koppel Whisper-segmenten (uitvoer van tests/e2e/offline_refresh.py) aan de beurten van een testgehoor.

Elk segment gaat naar de beurt op hetzelfde kanaal waarmee het in de tijd het meest overlapt; segmenten
zonder overlap (verzonnen tekst in stilte) tellen apart. De tekst is wat de gebruiker in het transcript ziet
(text_final, ook onbevestigde segmenten).

Gebruik: python scripts/tolkcontrole/asr_naar_beurten.py <offline_refresh.json> <uit.json> <naam> [<naam> ...]
Uit: {naam: {"fout": {beurt: tekst}, "schoon": {beurt: tekst}, "duur_s": {"fout": s, "schoon": s}}} (schoon uit
scenario <naam>_schoon).
"""
import json
import sys
from pathlib import Path

E2E = Path(__file__).resolve().parents[2] / "tests" / "e2e"


def beurten(asr, scenario):
    ref = json.loads((E2E / "scenarios" / scenario / "reference.json").read_text(encoding="utf-8"))
    teksten, los, leeg = {}, 0, []
    for ch, info in ref["channels"].items():
        utts = [u for u in info["utterances"] if (u.get("meta") or {}).get("turn")]
        delen = {u["meta"]["turn"]: [] for u in utts}
        for seg in asr[f"{scenario}/{ch}"]["segments"]:
            best = max(utts, key=lambda u: min(u["end_ms"], seg["end_ms"]) - max(u["start_ms"], seg["start_ms"]),
                       default=None)
            if best is None or min(best["end_ms"], seg["end_ms"]) <= max(best["start_ms"], seg["start_ms"]):
                los += 1
                continue
            delen[best["meta"]["turn"]].append(seg["text_final"].strip())
        for n, d in delen.items():
            teksten[n] = " ".join(d)
            if not d:
                leeg.append(n)
    print(f"{scenario}: {len(teksten)} beurten, zonder tekst {sorted(leeg)}, losse segmenten {los}")
    duur = max(u["end_ms"] for info in ref["channels"].values() for u in info["utterances"]) / 1000
    return teksten, duur


def main():
    asr = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    uit = {}
    for n in sys.argv[3:]:
        (fout, duur_f), (schoon, duur_s) = beurten(asr, n), beurten(asr, n + "_schoon")
        uit[n] = {"fout": fout, "schoon": schoon, "duur_s": {"fout": duur_f, "schoon": duur_s}}
    Path(sys.argv[2]).write_text(json.dumps(uit, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
