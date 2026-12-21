"""Gepaard vergelijken van twee varianten (uit dezelfde of twee runs) op dezelfde uitingen.

    python -m benchmark.vergelijk <run_map_A>/<variant> <run_map_B>/<variant> --set benchmark/sets/x.json

Verschil in WER (B − A) met 95 %-interval via bootstrap over sprekers, gepaard: dezelfde sprekers in beide.
Alleen geldig als beide runs dezelfde selectie (hash) en normalisatie gebruikten; anders weigert het script.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from .manifest import Selectie


def gepaard(a: dict, b: dict, uitingen, bootstrap: int = 2000, zaad: int = 20261221) -> dict:
    per_spreker = {}
    for u in uitingen:
        x, y = a[u.id], b[u.id]
        s = per_spreker.setdefault(u.spreker, [0, 0, 0])
        s[0] += x["ref"]
        s[1] += x["sub"] + x["del"] + x["ins"]
        s[2] += y["sub"] + y["del"] + y["ins"]
    sp = sorted(per_spreker)
    tot = [sum(per_spreker[s][i] for s in sp) for i in range(3)]
    d = (tot[2] - tot[1]) / tot[0] if tot[0] else None
    rnd, w = random.Random(zaad), []
    for _ in range(bootstrap if len(sp) > 1 else 0):
        t = [per_spreker[rnd.choice(sp)] for _ in sp]
        r = sum(x[0] for x in t)
        if r:
            w.append((sum(x[2] for x in t) - sum(x[1] for x in t)) / r)
    w.sort()
    return {"wer_a": tot[1] / tot[0] if tot[0] else None, "wer_b": tot[2] / tot[0] if tot[0] else None,
            "verschil": d, "verschil_95": [w[int(0.025 * len(w))], w[int(0.975 * len(w)) - 1]] if w else None,
            "sprekers": len(sp), "woorden": tot[0],
            "gemist_a": sum(1 for u in uitingen if a[u.id].get("gemist")),
            "gemist_b": sum(1 for u in uitingen if b[u.id].get("gemist"))}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("a", type=Path)
    p.add_argument("b", type=Path)
    p.add_argument("--set", required=True, type=Path)
    x = p.parse_args()
    ra, rb = (json.loads((v.parent / "run.json").read_text(encoding="utf-8")) for v in (x.a, x.b))
    sel = Selectie.laden(x.set)
    for r in (ra, rb):
        if r["set_sha256"] != sel.sha256() or r["normalisatie"] != ra["normalisatie"]:
            raise SystemExit("runs gebruikten een andere selectie of normalisatie: niet vergelijkbaar")
    a, b = (json.loads((v / "per_uiting.json").read_text(encoding="utf-8")) for v in (x.a, x.b))
    r = gepaard(a, b, sel.uitingen)
    print(json.dumps(r, indent=1))
    if r["gemist_b"] > r["gemist_a"]:
        print(f"LET OP: B mist {r['gemist_b'] - r['gemist_a']} uiting(en) meer dan A (harde grens uit het meetplan)")


if __name__ == "__main__":
    main()
