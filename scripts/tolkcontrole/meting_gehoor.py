"""Tolkcontrole meten op een heel testgehoor (recept uit tests/e2e/recipes), met en zonder geplante tolkfouten.

Varianten: 'fout' = het gehoor met fouten F1..Fn; 'schoon' = elke fout vervangen door zijn Correct-tekst,
dus elke melding op 'schoon' is vals.
Tekst: standaard de scripttekst; met --tekst de Whisper-tekst per beurt (asr_naar_beurten.py), zoals de
controleur hem in werkelijkheid krijgt.

Methoden:
  leesronde, verschillen, wegen  : achteraf over het hele gehoor ('wegen' gebruikt de opgeslagen 'verschillen')
  herstel, herstel_heel          : achteraf: eerst verkeerd verstane woorden herstellen (controle.herstel; per spreker of
                                   met het hele gehoor), dan het hele gehoor in één vraag (controle.geheel)
  live                           : zoals tijdens het gehoor: tolkbeurt na tolkbeurt, verschillen van dat beurtpaar,
                                   wegen met het gehoor tot en met die beurt; meet de vertraging per tolkbeurt

Gebruik:
  python scripts/tolkcontrole/meting_gehoor.py <recept.json> <model> [--methoden live ...] [--tekst asr_beurten.json]
         [--varianten fout schoon] [--uit MAP] [--url http://localhost:11434] [--parallel N] [--ctx N] [--api ollama|openai]
Hervatbaar: klare onderdelen worden overgeslagen.
Uitvoer: <MAP>/gehoor_<recept>_<script|asr>_<model>.jsonl (eerste regel = herkomst: model, promptversie, commit).
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import time

from controle import PROMPT_VERSIE, Controle
from schoon_recept import schone_tekst


def laad(recept):
    rec = json.load(open(recept, encoding="utf-8"))
    return [{"n": e["meta"]["turn"], "role": e["meta"]["role"], "lang": e["meta"]["lang"], "text": e["source"]["text"],
             "src": e["meta"].get("translates_turn"), "err": e["meta"].get("interp_error")} for e in rec["timeline"]]


def variant(beurten, naam, v, asr):
    out = []
    for b in beurten:
        b = dict(b)
        if asr:
            b["text"] = asr[v][str(b["n"])]
        elif v == "schoon":
            b["text"] = schone_tekst(naam, b["n"], b["text"], b["err"])
        out.append(b)
    return out


def live(ctl, ts, wegen=True):
    """Tolkbeurt na tolkbeurt, zoals tijdens het gehoor. Vertraging = rekentijd na het einde van de tolkbeurt.
    wegen=False: alleen stap 1 (genoeg voor de live-regel controle.duidelijk)."""
    by = {b["n"]: b for b in ts}
    meldingen, vertraging = [], []
    for i, t in enumerate(ts):
        if t["role"] != "tolk" or t.get("src") not in by:
            continue
        t0 = time.time()
        v = ctl.verschillen([by[t["src"]], t])
        meldingen += ctl.wegen(ts[:i + 1], v) if wegen else v
        vertraging.append(round(time.time() - t0, 1))
    return meldingen, vertraging


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("recept")
    ap.add_argument("model")
    ap.add_argument("--methoden", nargs="+", default=["verschillen", "wegen"],
                    choices=["leesronde", "verschillen", "wegen", "live", "live_stap1", "herstel", "herstel_heel"])
    ap.add_argument("--tekst", help="Whisper-tekst per beurt (asr_naar_beurten.py) in plaats van de scripttekst")
    ap.add_argument("--varianten", nargs="+", default=["fout", "schoon"], choices=["fout", "schoon"])
    ap.add_argument("--uit", default=".")
    ap.add_argument("--url", default="http://localhost:11434")
    ap.add_argument("--parallel", type=int, default=1, help="vragen tegelijk (Ollama: OLLAMA_NUM_PARALLEL)")
    ap.add_argument("--ctx", type=int, default=16384, help="contextgrootte; moet het hele gehoor bevatten")
    ap.add_argument("--api", choices=["ollama", "openai"], default="ollama", help="openai = bijv. vLLM")
    ap.add_argument("--denk", action="store_true", help="denkmodel (gpt-oss, Qwen3-Thinking), alleen met --api openai")
    a = ap.parse_args()

    naam = os.path.basename(a.recept).removesuffix(".json")
    asr = json.load(open(a.tekst, encoding="utf-8"))[naam] if a.tekst else None
    # asr_beurten.json -> 'asr' (Whisper), qwen_beurten.json -> 'qwen' (tweede lezing), anders de scripttekst
    bron = os.path.basename(a.tekst).removesuffix(".json").removesuffix("_beurten") if asr else "script"
    uit = os.path.join(a.uit, f"gehoor_{naam}_{bron}_{re.sub(r'[^\w.-]', '_', a.model)}.jsonl")
    beurten = laad(a.recept)
    F = {b["n"]: b["err"]["id"] for b in beurten if b["err"]}
    ctl = Controle(a.model, a.url, ctx=a.ctx, parallel=a.parallel, api=a.api, denk=a.denk)

    regels = [json.loads(x) for x in open(uit, encoding="utf-8")] if os.path.exists(uit) else []
    if not regels:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
        regels = [{"herkomst": {"model": a.model, "prompt_versie": PROMPT_VERSIE, "commit": commit, "recept": naam,
                                "tekst": bron, "parallel": a.parallel, "api": a.api}}]
        open(uit, "w", encoding="utf-8").write(json.dumps(regels[0], ensure_ascii=False) + "\n")
    elif regels[0]["herkomst"]["prompt_versie"] != PROMPT_VERSIE:
        raise SystemExit(f"{uit} is gemaakt met andere prompts; verwijder het bestand of kies een andere --uit")
    klaar = {(r["methode"], r["variant"]): r for r in regels[1:]}

    with open(uit, "a", encoding="utf-8") as f:
        for m in a.methoden:
            for v in a.varianten:
                if (m, v) in klaar:
                    continue
                ts = variant(beurten, naam, v, asr)
                t0, ctl.afgebroken = time.time(), 0
                r = {"methode": m, "variant": v}
                if m == "wegen":
                    if ("verschillen", v) not in klaar:
                        raise SystemExit("eerst 'verschillen' draaien")
                    res = ctl.wegen(ts, klaar[("verschillen", v)]["meldingen"])
                elif m in ("herstel", "herstel_heel"):
                    # Eerst verkeerd verstane woorden herstellen, dan controleren (achteraf, het hele gehoor).
                    hersteld, r["correcties"] = ctl.herstel(ts, per_spreker=m == "herstel")
                    res = ctl.geheel(hersteld)
                elif m in ("live", "live_stap1"):
                    res, r["vertraging"] = live(ctl, ts, wegen=m == "live")
                else:
                    res = {"leesronde": ctl.leesronde, "verschillen": ctl.verschillen}[m](ts)
                r.update({"sec": round(time.time() - t0), "meldingen": res,
                          "afgebroken": ctl.afgebroken})
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
                klaar[(m, v)] = r

    print(f"{naam}  tekst {bron}  model {a.model}  prompts {PROMPT_VERSIE}  geplante fouten: {len(F)}")
    for (m, v), r in klaar.items():
        if m not in a.methoden or v not in a.varianten:
            continue
        hit = sorted({F[x["tolk_beurt"]] for x in r["meldingen"] if v == "fout" and x["tolk_beurt"] in F},
                     key=lambda x: int(x[1:]))
        vals = [x for x in r["meldingen"] if v == "schoon" or x["tolk_beurt"] not in F]
        lat = ""
        if r.get("vertraging"):
            d = sorted(r["vertraging"])
            lat = f"  vertraging per tolkbeurt: mediaan {statistics.median(d)}s, p90 {d[int(0.9 * len(d)) - 1]}s"
        print(f"{m:10} {v:6} {r['sec']:5}s  gevonden {len(hit)}/{len(F)} {hit}  vals {len(vals)}"
              f"  (afgebroken {r['afgebroken']}){lat}")
        for x in vals:
            print(f"     beurt {x['tolk_beurt']}: {x['wat'][:150]}")


if __name__ == "__main__":
    main()
