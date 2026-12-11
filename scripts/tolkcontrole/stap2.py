"""Stap 2 (controle) van verschillende motoren vergelijken op precies dezelfde vragen.

Aanleiding (2026-12-11): Qwen3-30B vond via Ollama 8/8 geplante fouten op het dev-gehoor, onder vLLM 1/8; stap 2
zei daar "ja" met een citaat dat het punt niet dekt. Door alle motoren dezelfde vragen te stellen valt stap 1 weg
als verschil.

  vragen    <recept> <model> --uit vragen.json   stap 1 op de tolkbeurten met een geplante fout (variant fout)
  antwoord  <vragen.json> <model> --uit antw.json  dezelfde vragen aan een motor
  vergelijk <vragen.json> <antw.json> ...         per vraag de oordelen naast elkaar; per fout: komt hij door stap 2?

Opties: --url, --api ollama|openai, --parallel, --ctx (zoals meting_gehoor.py).
"""
import argparse
import json

from controle import PROMPT_VERSIE, Controle
from meting_gehoor import laad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("actie", choices=["vragen", "antwoord", "vergelijk"])
    ap.add_argument("bestanden", nargs="+")
    ap.add_argument("--uit")
    ap.add_argument("--url", default="http://localhost:11434")
    ap.add_argument("--api", choices=["ollama", "openai"], default="ollama")
    ap.add_argument("--parallel", type=int, default=8)
    ap.add_argument("--ctx", type=int, default=16384)
    a = ap.parse_args()

    if a.actie == "vergelijk":
        vr = json.load(open(a.bestanden[0], encoding="utf-8"))
        antw = [json.load(open(f, encoding="utf-8")) for f in a.bestanden[1:]]
        namen = [x["herkomst"]["motor"] for x in antw]
        print("prompts", {x["herkomst"]["prompt_versie"] for x in [vr] + antw}, "| vragen van", vr["herkomst"]["model"])
        print("F    richting     " + " | ".join(f"{n:>12}" for n in namen) + "  punt")
        for i, v in enumerate(vr["vragen"]):
            oo = [x["antwoorden"][i]["oordeel"] for x in antw]
            teken = " " if len(set(oo)) == 1 else "*"
            print(f"{v['F']:4} {v['richting']:12}" + " | ".join(f"{o:>12}" for o in oo) + f" {teken} {v['punt'][:70]}")
            if teken == "*":
                for n, x in zip(namen, antw):
                    print(f"{'':18}{n}: citaat \"{x['antwoorden'][i].get('citaat', '')[:90]}\"")
        print("\nDoor stap 2 (minstens één punt niet 'ja'):")
        F = sorted({v["F"] for v in vr["vragen"]}, key=lambda x: int(x[1:]))
        for n, x in zip(namen, antw):
            door = [f for f in F if any(v["F"] == f and x["antwoorden"][i]["oordeel"] != "ja"
                                        for i, v in enumerate(vr["vragen"]))]
            print(f"  {n:14} {len(door)}/{len(F)} {door}")
        return

    ctl = Controle(a.bestanden[1], a.url, ctx=a.ctx, parallel=a.parallel, api=a.api)
    if a.actie == "vragen":
        beurten = laad(a.bestanden[0])
        by = {b["n"]: b for b in beurten}
        taken = [(by[t["src"]], t, r) for t in beurten if t["err"] for r in ("weglating?", "toevoeging?")]
        per = ctl._samen(lambda x: ctl.punten(x[0] if x[2] == "weglating?" else x[1]), taken)
        vragen = [{"F": t["err"]["id"], "richting": r, "s": s, "t": t, "punt": p}
                  for (s, t, r), ps in zip(taken, per) for p in ps]
        uit = {"herkomst": {"model": a.bestanden[1], "prompt_versie": PROMPT_VERSIE, "afgebroken": ctl.afgebroken},
               "vragen": vragen}
    else:
        vr = json.load(open(a.bestanden[0], encoding="utf-8"))

        def taak(v):
            try:
                return ctl.controleer(v["s"], v["t"], v["richting"] == "weglating?", v["punt"])
            except json.JSONDecodeError:
                return {"oordeel": "afgekapt", "citaat": ""}

        uit = {"herkomst": {"motor": a.bestanden[1], "api": a.api, "prompt_versie": PROMPT_VERSIE},
               "antwoorden": ctl._samen(taak, vr["vragen"])}
    json.dump(uit, open(a.uit, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(a.actie, len(uit.get("vragen", uit.get("antwoorden"))), "->", a.uit)


if __name__ == "__main__":
    main()
