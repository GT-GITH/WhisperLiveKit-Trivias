"""Vat de uitvoer van fase_a.sh samen en toets aan de criteria (features/tolk-kwaliteit.md).

Gebruik: python scripts/tolkcontrole/samenvatting.py <fase_a-map met per model een submap> [asr_beurten.json]

Elke melding buiten de geplante fouten telt als vals (streng). Op Whisper-tekst staat erbij hoeveel daarvan
in een beurtpaar met een herkenningsfout vallen (Whisper-tekst wijkt af van wat er gezegd is): die kunnen
een terecht "luister zelf"-signaal zijn, maar dat beoordeelt een mens; ze worden daarom ook opgesomd.
"""
import glob
import json
import os
import re
import statistics
import sys

from meting_gehoor import laad, variant

RECEPTEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tests", "e2e", "recipes")
D, B = "gehoor_tr_alevitisch", "gehoor_tr_ontslagen_leraar"
# Duur van de gebouwde gehoren in seconden (build_scenarios.py / schoon_recept.py, 2026-12-10).
DUUR_S = {(D, "fout"): 473.3, (D, "schoon"): 487.8, (B, "fout"): 403.1, (B, "schoon"): 427.5}


def woorden(t):
    return re.sub(r"[^\w\s]", " ", t.lower()).split()


def p90(xs):
    xs = sorted(xs)
    return xs[max(0, int(round(0.9 * len(xs))) - 1)]


def regels(pad):
    return [json.loads(x) for x in open(pad, encoding="utf-8")][1:]


def gehoor_bestanden(mmap, sub):
    for pad in sorted(glob.glob(os.path.join(mmap, sub, "gehoor_*.jsonl"))):
        naam = os.path.basename(pad)
        rec = D if D in naam else B
        yield rec, ("asr" if "_asr_" in naam else "script"), regels(pad)


def main():
    fmap = sys.argv[1]
    asr = json.load(open(sys.argv[2], encoding="utf-8")) if len(sys.argv) > 2 else {}
    beurten = {r: laad(os.path.join(RECEPTEN, f"{r}.json")) for r in (D, B)}
    F = {r: {b["n"]: b["err"]["id"] for b in bs if b["err"]} for r, bs in beurten.items()}

    def herkenningsfout(rec, v, n):
        if not asr:
            return False
        script = {b["n"]: b["text"] for b in variant(beurten[rec], rec, v, None)}
        bron = {b["n"]: b.get("src") for b in beurten[rec]}
        return any(woorden(script[x]) != woorden(asr[rec][v][str(x)]) for x in (n, bron[n]) if x)

    def tel(rec, v, tekst, meldingen):
        hit = {F[rec][m["tolk_beurt"]] for m in meldingen if v == "fout" and m["tolk_beurt"] in F[rec]}
        overig = [m for m in meldingen if v == "schoon" or m["tolk_beurt"] not in F[rec]]
        herk = [m for m in overig if tekst == "asr" and herkenningsfout(rec, v, m["tolk_beurt"])]
        return hit, overig, herk

    for mmap in sorted(glob.glob(os.path.join(fmap, "*/"))):
        model = os.path.basename(mmap.rstrip("/\\"))
        print(f"\n######## {model}")

        print("\n== Live (beurt voor beurt), vertraging per tolkbeurt in seconden")
        live = {}
        for conf, subs in (("1 gehoor", ["live1"]), ("4 tegelijk", ["live4_*"]), ("8 tegelijk", ["live8_*"])):
            vert, rijen = [], []
            for sub in subs:
                for d in sorted(glob.glob(os.path.join(mmap, sub))):
                    for rec, tekst, rs in gehoor_bestanden(mmap, os.path.basename(d)):
                        for r in rs:
                            if r["methode"] != "live":
                                continue
                            vert += r["vertraging"]
                            hit, vals, herk = tel(rec, r["variant"], tekst, r["meldingen"])
                            a = live.setdefault(tekst, [0, 0.0])
                            a[0] += len(vals)
                            a[1] += DUUR_S[(rec, r["variant"])] / 3600
                            rijen.append(f"   {rec[10:]:16} {tekst:6} {r['variant']:6} gevonden {len(hit)}/8 "
                                         f"vals {len(vals)} (in beurt met herkenningsfout {len(herk)})")
            if vert:
                print(f"{conf:11} mediaan {statistics.median(vert):5.1f}  p90 {p90(vert):5.1f}  max {max(vert):5.1f}"
                      f"  (n={len(vert)})")
                print("\n".join(rijen))

        print("\n== Achteraf (hele gehoor), na stap 3")
        per = {}
        for d in sorted(glob.glob(os.path.join(mmap, "achteraf*"))):
            for rec, tekst, rs in gehoor_bestanden(mmap, os.path.basename(d)):
                for r in rs:
                    if r["methode"] == "oordeel":
                        per.setdefault((rec, tekst), []).append((r["variant"], *tel(rec, r["variant"], tekst,
                                                                                     r["meldingen"])))
        achteraf = {}
        for (rec, tekst), xs in sorted(per.items()):
            gev = [len(h) for v, h, _, _ in xs if v == "fout"]
            vals = sum(len(vl) for _, _, vl, _ in xs)
            herk = sum(len(hk) for _, _, _, hk in xs)
            uur = sum(DUUR_S[(rec, v)] for v, *_ in xs) / 3600
            a = achteraf.setdefault(tekst, [0, 0.0])
            a[0] += vals
            a[1] += uur
            print(f"   {rec[10:]:16} {tekst:6} gevonden per run {gev} (gem {statistics.mean(gev):.1f}/8)"
                  f"  vals {vals} in {uur:.2f} u (in beurt met herkenningsfout {herk})")
            for v, _, vl, hk in xs:
                for m in vl:
                    print(f"      VALS ({v}{', herkenningsfout' if m in hk else ''}) beurt {m['tolk_beurt']}: "
                          f"{m['wat'][:110]}")

        print("\n== Paren (dev), aandeel gevonden na stap 3 per run")
        cel = {}
        for pad in sorted(glob.glob(os.path.join(mmap, "paren*", "paren_*.jsonl"))):
            for r in regels(pad):
                cel.setdefault((r["richting"], r["soort"]), []).append(bool(r["meldingen"]))
        for (richting, soort), xs in sorted(cel.items()):
            print(f"   {richting:6} {soort:17} n={len(xs):4}  {sum(xs) / len(xs):5.0%}")

        print("\n== Criteria")
        blind = [len(h) for v, h, _, _ in per.get((B, "asr"), []) if v == "fout"]
        paren_ok = all(sum(x) / len(x) >= 0.8 for (_, s), x in cel.items() if s != "schoon") if cel else None
        print(f"   gevonden per soort fout (paren) >= 80%      : {paren_ok}")
        print(f"   blind gehoor (Whisper-tekst) gem >= 6/8     : {statistics.mean(blind) if blind else '-'}")
        for soort, (vals, uur) in [(f"achteraf {t}", x) for t, x in sorted(achteraf.items())] +                 [(f"live {t}", x) for t, x in sorted(live.items())]:
            if uur:
                print(f"   vals per uur ({soort:15}) <= 1     : {vals / uur:.1f} ({vals} in {uur:.2f} u)")
        print("   vertraging p90 <= 30 s                      : zie Live")


if __name__ == "__main__":
    main()
