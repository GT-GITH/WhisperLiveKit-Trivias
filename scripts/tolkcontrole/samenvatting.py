"""Vat de uitvoer van toets.sh samen: gevonden fouten, meldingen buiten de geplante fouten per uur, vertraging.

Gebruik: python scripts/tolkcontrole/samenvatting.py <toets-map> <asr_beurten.json> [--meldingen]

Elke melding buiten de geplante fouten telt als 'overig'. Op Whisper-tekst kan zo'n melding terecht zijn (de herkenning
verandert de betekenis: "luister zelf"); dat beoordeelt een mens. --meldingen toont ze daarom per beurt, met wat er
gezegd is en wat Whisper ervan maakte.
"""
import argparse
import glob
import json
import os
import statistics

from controle import duidelijk
from meting_gehoor import laad, variant

RECEPTEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tests", "e2e", "recipes")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("map")
    ap.add_argument("asr")
    ap.add_argument("--meldingen", action="store_true")
    ap.add_argument("--duidelijk", action="store_true", help="alleen meldingen die de live-regel tonen (controle.duidelijk)")
    a = ap.parse_args()
    asr = json.load(open(a.asr, encoding="utf-8"))

    groepen = {}  # (fase, recept, tekst, methode) -> [(variant, resultaat)]
    for pad in sorted(glob.glob(os.path.join(a.map, "*", "run*", "gehoor_*.jsonl"))):
        kop, *rs = [json.loads(x) for x in open(pad, encoding="utf-8")]
        fase = os.path.basename(os.path.dirname(os.path.dirname(pad))).rsplit("_", 1)[0]
        for r in rs:
            if r["methode"] != "verschillen":
                groepen.setdefault((fase, kop["herkomst"]["recept"], kop["herkomst"]["tekst"], r["methode"]), []).append(
                    (r["variant"], r))

    for (fase, rec, tekst, methode), xs in groepen.items():
        beurten = laad(os.path.join(RECEPTEN, f"{rec}.json"))
        F = {b["n"]: b["err"]["id"] for b in beurten if b["err"]}
        groot = {b["n"] for b in beurten if b["err"] and b["err"]["type"].startswith(("weglating", "toevoeging", "verzachting"))}
        gevonden, gevonden_groot, overig, uur, vertraging = [], [], {}, 0.0, []
        for v, r in xs:
            if a.duidelijk:
                r = {**r, "meldingen": [m for m in r["meldingen"] if duidelijk(m)]}
            uur += asr[rec]["duur_s"][v] / 3600
            vertraging += r.get("vertraging", [])
            if v == "fout":
                gevonden.append(len({m["tolk_beurt"] for m in r["meldingen"]} & set(F)))
                gevonden_groot.append(len({m["tolk_beurt"] for m in r["meldingen"]} & groot))
            for n in {m["tolk_beurt"] for m in r["meldingen"] if v == "schoon" or m["tolk_beurt"] not in F}:
                overig.setdefault((v, n), []).append(next(m["wat"] for m in r["meldingen"] if m["tolk_beurt"] == n))
        n_overig = sum(map(len, overig.values()))
        print(f"\n## {fase} {rec} ({tekst}, {methode}): gevonden {gevonden} van {len(F)}"
              + (f", gem. {statistics.mean(gevonden):.1f}" if gevonden else "")
              + f"; grote fouten (weglating/toevoeging/verzachting) {gevonden_groot} van {len(groot)}"
              + f"; overige beurten met een melding {n_overig} in {uur:.2f} u = {n_overig / uur:.1f} per uur"
              + f"; afgebroken {sum(r['afgebroken'] for _, r in xs)}")
        if any("correcties" in r for _, r in xs):
            # Herstelstap: een correctie op een tolkbeurt met een geplante fout (of op de beurt die hij vertaalt) kan die
            # fout wegpoetsen; die moet een mens zien.
            Fsrc = set(F) | {b["src"] for b in beurten if b["err"]}
            cs = [(v, c) for v, r in xs for c in r.get("correcties", [])]
            print(f"   herstel: {sum(c['toegepast'] for _, c in cs)} correcties toegepast, "
                  f"{sum(not c['toegepast'] for _, c in cs)} niet (geen wijziging of oude tekst niet gevonden)")
            for v, c in cs:
                if v == "fout" and c["toegepast"] and c["beurt"] in Fsrc:
                    print(f"   LET OP correctie op foutbeurt {c['beurt']}: '{c['oud']}' -> '{c['vervang_door']}' ({c['reden']})")
        if vertraging:
            d = sorted(vertraging)
            print(f"   vertraging per tolkbeurt: mediaan {statistics.median(d):.1f}s, p90 {d[int(0.9 * len(d)) - 1]:.1f}s, "
                  f"max {d[-1]:.1f}s, boven 30 s: {sum(x > 30 for x in d)} van {len(d)}")
        if a.meldingen:
            for (v, n), wat in sorted(overig.items()):
                gezegd = {b["n"]: b for b in variant(beurten, rec, v, None)}
                print(f"\n   [{v}] beurt {n}, {len(wat)}x: {wat[0][:400]}")
                for wie, nr in (("spreker", gezegd[n]["src"]), ("tolk", n)):
                    print(f"      {wie} gezegd : {gezegd[nr]['text']}")
                    if tekst == "asr" and asr[rec][v][str(nr)] != gezegd[nr]["text"]:
                        print(f"      {wie} Whisper: {asr[rec][v][str(nr)]}")


if __name__ == "__main__":
    main()
