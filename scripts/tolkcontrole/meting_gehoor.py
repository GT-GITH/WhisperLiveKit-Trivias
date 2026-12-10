"""Tolkcontrole meten op een heel testgehoor (recept uit tests/e2e/recipes), met en zonder geplante tolkfouten.

Varianten: 'fout' = het script met fouten F1..Fn; 'schoon' = elke fout vervangen door zijn Correct-tekst,
dus elke melding op 'schoon' is vals.

Gebruik:
  python scripts/tolkcontrole/meting_gehoor.py <recept.json> <model> [leesronde|kandidaten|oordeel ...]
         [--uit MAP] [--url http://localhost:11434] [--parallel N] [--ctx N] [--api ollama|openai]
'oordeel' gebruikt de opgeslagen 'kandidaten' van dezelfde run. Hervatbaar: klare onderdelen worden overgeslagen.
Uitvoer: <MAP>/gehoor_<recept>_<model>.jsonl (eerste regel = herkomst: model, promptversie, commit).
"""
import argparse
import json
import os
import re
import subprocess
import time

from controle import PROMPT_VERSIE, Controle

# Beurten waarvan het antwoord pas klopt als ook de vraag goed getolkt was (schone variant).
SCHOON_EXTRA = {"gehoor_tr_alevitisch": {55: "Hayır, hiç mahkûm olmadım. Hakkımda dava hâlâ açılmadı.",
                                         56: "Nee, ik ben nooit veroordeeld. Er is nog geen zaak tegen mij gestart."}}


def laad(recept):
    rec = json.load(open(recept, encoding="utf-8"))
    return [{"n": e["meta"]["turn"], "role": e["meta"]["role"], "lang": e["meta"]["lang"], "text": e["source"]["text"],
             "src": e["meta"].get("translates_turn"), "err": e["meta"].get("interp_error")} for e in rec["timeline"]]


def variant(beurten, naam, v):
    out = []
    for b in beurten:
        b = dict(b)
        if v == "schoon":
            if b["err"]:
                b["text"] = re.search(r'Correct:\s*"(.+?)"', b["err"]["note"]).group(1)
            b["text"] = SCHOON_EXTRA.get(naam, {}).get(b["n"], b["text"])
        out.append(b)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("recept")
    ap.add_argument("model")
    ap.add_argument("methoden", nargs="*", default=["kandidaten", "oordeel"])
    ap.add_argument("--uit", default=".")
    ap.add_argument("--url", default="http://localhost:11434")
    ap.add_argument("--parallel", type=int, default=1, help="vragen tegelijk (Ollama: OLLAMA_NUM_PARALLEL)")
    ap.add_argument("--ctx", type=int, default=16384, help="contextgrootte; moet het hele gehoor bevatten")
    ap.add_argument("--api", choices=["ollama", "openai"], default="ollama", help="openai = bijv. vLLM")
    a = ap.parse_args()

    naam = os.path.basename(a.recept).removesuffix(".json")
    uit = os.path.join(a.uit, f"gehoor_{naam}_{re.sub(r'[^\w.-]', '_', a.model)}.jsonl")
    beurten = laad(a.recept)
    F = {b["n"]: b["err"]["id"] for b in beurten if b["err"]}
    ctl = Controle(a.model, a.url, ctx=a.ctx, parallel=a.parallel, api=a.api)

    regels = [json.loads(x) for x in open(uit, encoding="utf-8")] if os.path.exists(uit) else []
    if not regels:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
        regels = [{"herkomst": {"model": a.model, "prompt_versie": PROMPT_VERSIE, "commit": commit, "recept": naam}}]
        open(uit, "w", encoding="utf-8").write(json.dumps(regels[0], ensure_ascii=False) + "\n")
    elif regels[0]["herkomst"]["prompt_versie"] != PROMPT_VERSIE:
        raise SystemExit(f"{uit} is gemaakt met andere prompts; verwijder het bestand of kies een andere --uit")
    klaar = {(r["methode"], r["variant"]): r for r in regels[1:]}

    with open(uit, "a", encoding="utf-8") as f:
        for m in a.methoden:
            for v in ("fout", "schoon"):
                if (m, v) in klaar:
                    continue
                ts = variant(beurten, naam, v)
                t0, ctl.afgebroken, ctl.zonder_citaat = time.time(), 0, 0
                if m == "oordeel":
                    if ("kandidaten", v) not in klaar:
                        raise SystemExit("eerst 'kandidaten' draaien")
                    res = ctl.oordeel(ts, klaar[("kandidaten", v)]["meldingen"])
                else:
                    res = {"leesronde": ctl.leesronde, "kandidaten": ctl.kandidaten}[m](ts)
                r = {"methode": m, "variant": v, "sec": round(time.time() - t0), "meldingen": res,
                     "afgebroken": ctl.afgebroken, "zonder_citaat": ctl.zonder_citaat}
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
                klaar[(m, v)] = r

    print(f"{naam}  model {a.model}  prompts {PROMPT_VERSIE}  geplante fouten: {len(F)}")
    for (m, v), r in klaar.items():
        if m not in a.methoden:
            continue
        hit = sorted({F[x["tolk_beurt"]] for x in r["meldingen"] if v == "fout" and x["tolk_beurt"] in F},
                     key=lambda x: int(x[1:]))
        vals = [x for x in r["meldingen"] if v == "schoon" or x["tolk_beurt"] not in F]
        print(f"{m:10} {v:6} {r['sec']:5}s  gevonden {len(hit)}/{len(F)} {hit}  vals {len(vals)}"
              f"  (afgebroken {r['afgebroken']})")
        for x in vals:
            print(f"     beurt {x['tolk_beurt']}: {x['wat'][:150]}")


if __name__ == "__main__":
    main()
