"""Tolkcontrole meten op de korte testparen van paren_maken.py: per soort fout hoeveel er gevonden worden,
en op schone paren hoe vaak er (vals) gemeld wordt.

Gebruik: python scripts/tolkcontrole/meting_paren.py <paren.jsonl> <model> [--deel dev|toets] [--max N]
         [--tegelijk 8] [--uit MAP] [--url http://localhost:11434] [--parallel N] [--ctx N] [--api ollama|openai]
Hervatbaar per paar. Uitvoer: <MAP>/paren_<deel>_<model>.jsonl (eerste regel = herkomst).
"""
import argparse
import json
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from controle import PROMPT_VERSIE, Controle


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paren")
    ap.add_argument("model")
    ap.add_argument("--deel", default="dev")
    ap.add_argument("--methode", choices=["driestaps", "tweestaps"], default="tweestaps")
    ap.add_argument("--richting", choices=["tr>nl", "nl>tr"], help="alleen deze richting")
    ap.add_argument("--max", type=int, default=0, help="alleen de eerste N paren (0 = alle)")
    ap.add_argument("--uit", default=".")
    ap.add_argument("--url", default="http://localhost:11434")
    ap.add_argument("--parallel", type=int, default=1, help="vragen tegelijk (Ollama: OLLAMA_NUM_PARALLEL)")
    ap.add_argument("--ctx", type=int, default=16384, help="contextgrootte; moet het hele gehoor bevatten")
    ap.add_argument("--api", choices=["ollama", "openai"], default="ollama", help="openai = bijv. vLLM")
    ap.add_argument("--engels", choices=["nee", "naast"], default="nee", help="Engelse hulpvertaling erbij")
    ap.add_argument("--tegelijk", type=int, default=8, help="paren tegelijk ('sec' per paar is dan onder belasting)")
    a = ap.parse_args()

    paren = [p for p in map(json.loads, open(a.paren, encoding="utf-8")) if p["deel"] == a.deel
             and a.richting in (None, p["richting"])]
    if a.max:
        paren = paren[:a.max]
    uit = os.path.join(a.uit, f"paren_{a.deel}_{re.sub(r'[^\w.-]', '_', a.model)}.jsonl")
    regels = [json.loads(x) for x in open(uit, encoding="utf-8")] if os.path.exists(uit) else []
    if not regels:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
        regels = [{"herkomst": {"model": a.model, "prompt_versie": PROMPT_VERSIE, "commit": commit, "engels": a.engels,
                                "methode": a.methode}}]
        open(uit, "w", encoding="utf-8").write(json.dumps(regels[0], ensure_ascii=False) + "\n")
    elif regels[0]["herkomst"]["prompt_versie"] != PROMPT_VERSIE:
        raise SystemExit(f"{uit} is gemaakt met andere prompts; verwijder het bestand of kies een andere --uit")
    klaar = {r["id"]: r for r in regels[1:]}

    ctl = Controle(a.model, a.url, ctx=a.ctx, parallel=a.parallel, api=a.api, engels=a.engels)
    lock = threading.Lock()
    todo = [p for p in paren if p["id"] not in klaar]

    def meet(p):
        beurten = [{"n": 1, "role": p["bron"]["role"], "lang": p["bron"]["lang"], "text": p["bron"]["text"]},
                   {"n": 2, "role": "tolk", "lang": p["tolk"]["lang"], "text": p["tolk"]["text"], "src": 1}]
        t0 = time.time()
        tweestaps = a.methode == "tweestaps"
        kand = ctl.verschillen(beurten) if tweestaps else ctl.kandidaten(beurten)
        r = {"id": p["id"], "richting": p["richting"], "soort": p["soort"], "kandidaten": kand,
             "meldingen": ctl.wegen(beurten, kand) if tweestaps else ctl.oordeel(beurten, kand), "sec": round(time.time() - t0, 1),
             "engels": {b["n"]: ctl.vertaald[b["text"]] for b in beurten if b["text"] in ctl.vertaald}}
        with lock:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            klaar[p["id"]] = r
            print(f"{len(klaar)}/{len(paren)} {p['id']} {p['soort']}: {len(r['meldingen'])} melding(en)", flush=True)

    with open(uit, "a", encoding="utf-8") as f, ThreadPoolExecutor(a.tegelijk) as ex:
        list(ex.map(meet, todo))

    ids = {p["id"] for p in paren}
    rs = [r for r in klaar.values() if r["id"] in ids]
    d = sorted(r["sec"] for r in rs)
    print(f"\ntijd per paar: mediaan {d[len(d) // 2]}s, p90 {d[int(0.9 * len(d)) - 1]}s ({a.tegelijk} tegelijk), "
          f"afgebroken {ctl.afgebroken}, zonder citaat {ctl.zonder_citaat}, opnieuw gevraagd {ctl.opnieuw}")
    print(f"{a.deel}  model {a.model}  prompts {PROMPT_VERSIE}  paren {len(rs)}")
    print(f"{'richting':8} {'soort':17} {'n':>4} {'na stap 2':>10} {'na stap 3':>10}")
    for richting in ("tr>nl", "nl>tr"):
        for soort in ("weglating_zin", "weglating_bijzin", "getal", "schoon"):
            g = [r for r in rs if r["richting"] == richting and r["soort"] == soort]
            if g:
                k = sum(bool(r["kandidaten"]) for r in g) / len(g)
                m = sum(bool(r["meldingen"]) for r in g) / len(g)
                print(f"{richting:8} {soort:17} {len(g):4} {k:10.0%} {m:10.0%}")
    print("(bij 'schoon' = aandeel paren met een valse melding; anders = aandeel gevonden)")


if __name__ == "__main__":
    main()
