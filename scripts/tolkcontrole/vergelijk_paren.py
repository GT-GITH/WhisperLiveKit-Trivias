"""Vergelijk varianten van meting_paren.py op dezelfde paren, per soort fout.

Gebruik: python scripts/tolkcontrole/vergelijk_paren.py <map> <basis> <variant> [<variant> ...]
Verwacht <map>/<variant>/run<N>/paren_*.jsonl. 'erbij'/'weg' = paren waar de meerderheid van de runs anders uitkomt
dan bij de basis; p = tweezijdige tekentoets daarop (toeval of echt verschil).
"""
import glob
import json
import math
import sys


def laad(map_, v):
    """{paar: (richting, soort, aandeel runs met een melding)}, aandelen per run"""
    paren, runs = {}, []
    for pad in sorted(glob.glob(f"{map_}/{v}/run*/paren_*.jsonl")):
        rs = [json.loads(x) for x in open(pad, encoding="utf-8")][1:]
        runs.append(rs)
        for r in rs:
            paren.setdefault(r["id"], (r["richting"], r["soort"], []))[2].append(bool(r["meldingen"]))
    return paren, runs


def tekentoets(a, b):
    n = a + b
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(a, b) + 1)) / 2 ** n) if n else 1.0


def main():
    map_, basis, varianten = sys.argv[1], sys.argv[2], sys.argv[3:]
    b, _ = laad(map_, basis)
    for v in [basis] + varianten:
        p, runs = laad(map_, v)
        print(f"\n{v}: {len(runs)} runs, paren per run {[len(r) for r in runs]}")
        for cel in sorted({x[:2] for x in p.values()}):
            ids = [i for i, x in p.items() if x[:2] == cel and i in b]
            per_run = []
            for rs in runs:
                xs = [bool(r["meldingen"]) for r in rs if (r["richting"], r["soort"]) == cel]
                per_run.append(f"{sum(xs) / len(xs):.0%}" if xs else "-")
            alle = [m for i in ids for m in p[i][2]]
            def ja(x): return sum(x) * 2 > len(x)
            erbij = sum(ja(p[i][2]) and not ja(b[i][2]) for i in ids)
            weg = sum(ja(b[i][2]) and not ja(p[i][2]) for i in ids)
            print(f"  {cel[0]} {cel[1]:17} n={len(ids):3}  {sum(alle) / len(alle):4.0%}  runs {per_run}"
                  + ("" if v == basis else f"  erbij {erbij} weg {weg} p={tekentoets(erbij, weg):.2f}"))


if __name__ == "__main__":
    main()
