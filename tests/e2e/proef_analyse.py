"""Analyse van de podproef automatische contextcorrectie (lokaal, zonder GPU).

    python tests/e2e/proef_analyse.py tests/e2e/results/proef-automatisch/compact.json \
        tests/e2e/results/contextlokaal/turks_oordeel_gebruiker.json

compact.json (van de pod, niet in Git): per gehoor de segmenten [kanaal, start, eind, machinetekst, automatische tekst,
categorieën, kritiek, aandachtspunt, contextstatus] en de scriptregels per kanaal.

1. Tegen het SCRIPT, per kanaal over de hele tekst uitgelijnd (woordfouten). Per automatische aanpassing: hoeveel
   woordfouten erbij of eraf als alleen die regel wordt aangepast. Een aanwijzing, geen oordeel: de computerstem
   wijkt soms af van het script (ADR-003: maatstaf is de audio).
2. Tegen de AUDIO: alleen de 15 fragmenten die de gebruiker zelf beluisterde. De audio is opnieuw gebouwd (Piper
   heeft ruis), dus eerst wordt gekeken of de herkenning hetzelfde uitviel.
Drukt alleen tellingen af; met --tekst ook de aanpassingen zelf (niet voor Git).
"""

import difflib
import json
import re
import sys
import unicodedata


def tokens(t):
    t = unicodedata.normalize("NFKC", t or "").replace("İ", "i").replace("I", "i").replace("ı", "i").casefold()
    return re.findall(r"\w+", t)


def fouten(hyp, ref):
    sm = difflib.SequenceMatcher(a=ref, b=hyp, autojunk=False)
    return sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal")


def gelijkenis(a, b):
    return difflib.SequenceMatcher(a=tokens(a), b=tokens(b), autojunk=False).ratio()


def main():
    data = json.load(open(sys.argv[1], encoding="utf-8"))
    oordeel = json.load(open(sys.argv[2], encoding="utf-8")) if len(sys.argv) > 2 else []
    toon = "--tekst" in sys.argv
    totaal = {"woorden": 0, "fouten_machine": 0, "fouten_automatisch": 0, "aanpassingen": 0, "hersteld": 0,
              "nieuwe_afwijking": 0, "neutraal": 0, "kritiek_aangepast": 0, "kritiek_blijft_aandachtspunt": 0}
    per_cat = {}
    rijen = []
    for g, d in data.items():
        for ch, refs in d["ref"].items():
            ref = [w for _a, _b, t in sorted(refs) for w in tokens(t)]
            segs = sorted([s for s in d["segs"] if s[0] == ch], key=lambda s: s[1])
            mach = [tokens(s[3]) for s in segs]
            e0 = fouten([w for m in mach for w in m], ref)
            auto = [tokens(s[4]) if s[4] else mach[i] for i, s in enumerate(segs)]
            e1 = fouten([w for a in auto for w in a], ref)
            totaal["woorden"] += len(ref)
            totaal["fouten_machine"] += e0
            totaal["fouten_automatisch"] += e1
            for i, s in enumerate(segs):
                if not s[4]:
                    continue
                proef = mach[:i] + [auto[i]] + mach[i + 1:]
                delta = fouten([w for p in proef for w in p], ref) - e0
                soort = "hersteld" if delta < 0 else "nieuwe_afwijking" if delta > 0 else "neutraal"
                totaal["aanpassingen"] += 1
                totaal[soort] += 1
                if s[6]:
                    totaal["kritiek_aangepast"] += 1
                    totaal["kritiek_blijft_aandachtspunt"] += bool(s[7])
                for c in set(s[5]) or {"?"}:
                    pc = per_cat.setdefault(c, {"hersteld": 0, "nieuwe_afwijking": 0, "neutraal": 0})
                    pc[soort] += 1
                rijen.append({"gehoor": g, "kanaal": ch, "start": s[1], "delta": delta, "soort": soort,
                              "cat": s[5], "kritiek": s[6], "herkend": s[3], "aangepast": s[4]})
    print("TEGEN HET SCRIPT (aanwijzing)")
    print(json.dumps(totaal, indent=1))
    print("per categorie:", json.dumps(per_cat))
    # beluisterde fragmenten
    alle = [(g, s) for g, d in data.items() for s in d["segs"]]
    uit = {}
    for o in oordeel:
        best = max(alle, key=lambda x: gelijkenis(x[1][3], o["herkend"]) + 0.5 * gelijkenis(x[1][3], o["voorstel"]))
        g, s = best
        zelfde_herkenning = gelijkenis(s[3], o["herkend"]) >= 0.9
        al_goed = gelijkenis(s[3], o["voorstel"]) >= 0.95
        toegepast = bool(s[4])
        naar_voorstel = toegepast and gelijkenis(s[4], o["voorstel"]) >= 0.95
        if not zelfde_herkenning and not al_goed:
            u = "anders_herkend"
        elif al_goed:
            u = "herkenning_nu_als_voorstel"
        elif naar_voorstel:
            u = "hersteld" if o["gehoord"] == "voorstel" else "nieuwe_fout"
        elif toegepast:
            u = "anders_aangepast"
        else:
            u = "blijft_fout" if o["gehoord"] == "voorstel" else "blijft_juist"
        uit[o["fragment"]] = u
        if toon:
            print(o["fragment"], o["gehoord"], u, "|", s[3], "->", s[4])
    tel = {}
    for u in uit.values():
        tel[u] = tel.get(u, 0) + 1
    print("BELUISTERDE FRAGMENTEN (tegen de audio):", json.dumps(tel))
    if toon:
        for r in rijen:
            print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
