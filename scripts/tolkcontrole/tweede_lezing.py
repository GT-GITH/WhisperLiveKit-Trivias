"""Voeg de controle op twee lezingen samen (Whisper = tekst 'asr', Qwen3-ASR = tekst 'qwen', zelfde run).

Een tolkbeurt met een melding op BEIDE lezingen wordt "mogelijke tolkfout" (tekst 'beide'); een melding op maar één
lezing wordt "mogelijk verkeerd verstaan" (tekst 'een'): dan hoort waarschijnlijk één herkenner iets anders dan er
gezegd is. Vertraging per tolkbeurt = de langzaamste van de twee (ze draaien tegelijk).

Gebruik: python scripts/tolkcontrole/tweede_lezing.py <toets-map>   (daarna samenvatting.py op dezelfde map)
"""
import glob
import json
import os
import sys


def lees(pad):
    kop, *rs = [json.loads(x) for x in open(pad, encoding="utf-8")]
    return kop, {(r["methode"], r["variant"]): r for r in rs}


def main():
    for pad in sorted(glob.glob(os.path.join(sys.argv[1], "*", "run*", "gehoor_*_asr_*.jsonl"))):
        ander = pad.replace("_asr_", "_qwen_")
        if not os.path.exists(ander):
            print("geen tweede lezing:", ander)
            continue
        (kop, a), (_, b) = lees(pad), lees(ander)
        uit = {"beide": [], "een": []}
        for k, ra in a.items():
            if k not in b or ra["methode"] != "live":
                continue
            rb = b[k]
            sa, sb = {m["tolk_beurt"] for m in ra["meldingen"]}, {m["tolk_beurt"] for m in rb["meldingen"]}
            gem = {"methode": ra["methode"], "variant": ra["variant"],
                   "afgebroken": ra["afgebroken"] + rb["afgebroken"],
                   "vertraging": [max(x, y) for x, y in zip(ra["vertraging"], rb["vertraging"])]}
            uit["beide"].append(dict(gem, meldingen=[m for m in ra["meldingen"] if m["tolk_beurt"] in sb]))
            uit["een"].append(dict(gem, meldingen=[m for m in ra["meldingen"] if m["tolk_beurt"] not in sb]
                                   + [m for m in rb["meldingen"] if m["tolk_beurt"] not in sa]))
        for soort, rs in uit.items():
            k = dict(kop, herkomst=dict(kop["herkomst"], tekst=soort))
            with open(pad.replace("_asr_", f"_{soort}_"), "w", encoding="utf-8") as f:
                for r in [k] + rs:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print("samengevoegd:", os.path.relpath(pad, sys.argv[1]))


if __name__ == "__main__":
    main()
