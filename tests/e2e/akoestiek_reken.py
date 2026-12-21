"""Telt de akoestische toets. Grenzen alleen op de dev-helft gekozen, gemeten op de toets-helft.

    python tests/e2e/akoestiek_reken.py gevallen.json scores.json [--uit cijfers.json]

Grens 'steunt voorstel' (t_hoog): zo laag mogelijk, met hoogstens 2% van de onjuiste alternatieven erboven (dev).
Grens 'steunt herkende tekst' (t_laag): zo hoog mogelijk, met hoogstens 5% van de juiste voorstellen eronder (dev).
Daartussen: onbeslist (standaard).
"""
import argparse
import json
from collections import Counter
from pathlib import Path


def oordeel(d, lo, hi):
    return "voorstel" if d > hi else "herkend" if d < lo else "onbeslist"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gevallen", type=Path)
    ap.add_argument("scores", type=Path)
    ap.add_argument("--uit", type=Path)
    a = ap.parse_args()
    g = {x["id"]: x for x in json.loads(a.gevallen.read_text(encoding="utf-8"))}
    sc = json.loads(a.scores.read_text(encoding="utf-8"))
    for s in sc["scores"]:
        g[s["id"]]["d"] = s["d"]
    dev = [x for x in g.values() if x["helft"] == "dev"]
    fout = sorted(x["d"] for x in dev if x["verwacht"] == "herkend")
    goed = sorted(x["d"] for x in dev if x["verwacht"] == "alt")
    hi = fout[min(len(fout) - 1, int(len(fout) * 0.98))]
    lo = goed[int(len(goed) * 0.05)] if goed else 0.0
    lo = min(lo, hi)
    uit = {"model": sc["model"], "s": sc["s"], "t_laag": lo, "t_hoog": hi, "dev_n": len(dev)}
    print(f"{sc['model']}: t_laag {lo:.2f} t_hoog {hi:.2f} (dev {len(fout)} onjuist, {len(goed)} juist; {sc['s']} s voor {len(g)} gevallen)")
    for helft in ("dev", "toets"):
        for groep in ("alles", "voorstel", "controle", "paar", "nl", "tr"):
            xs = [x for x in g.values() if x["helft"] == helft and groep in ("alles", x["groep"], x["taal"])]
            t = Counter((x["verwacht"], oordeel(x["d"], lo, hi)) for x in xs)
            nf, ng = sum(v for (e, _), v in t.items() if e == "herkend"), sum(v for (e, _), v in t.items() if e == "alt")
            r = {"onjuist_n": nf, "onjuist_steunt_voorstel": t["herkend", "voorstel"], "onjuist_steunt_herkend": t["herkend", "herkend"],
                 "juist_n": ng, "juist_steunt_voorstel": t["alt", "voorstel"], "juist_steunt_herkend": t["alt", "herkend"],
                 "onbeslist": t["herkend", "onbeslist"] + t["alt", "onbeslist"], "n": len(xs)}
            uit[f"{helft} {groep}"] = r
            pc = lambda k, n: f"{100 * r[k] / n:.0f}%" if n else "-"  # noqa: E731
            print(f"  {helft:5} {groep:9} onjuist {nf:3}: steunt voorstel {pc('onjuist_steunt_voorstel', nf):>4} steunt herkend {pc('onjuist_steunt_herkend', nf):>4} | "
                  f"juist {ng:3}: steunt voorstel {pc('juist_steunt_voorstel', ng):>4} steunt herkend {pc('juist_steunt_herkend', ng):>4} | onbeslist {pc('onbeslist', len(xs))}")
    if a.uit:
        a.uit.write_text(json.dumps(uit, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
