"""De proef van de user in ChatGPT (2026-12-11) zo exact mogelijk nagedaan met een on-prem model.

Eén gesprek, net als in ChatGPT: (1) de herstelopdracht met het hele gehoor (Whisper-tekst), vrij antwoord; (2) in hetzelfde
gesprek de tolkcontrole, vrij antwoord; (3) alleen om te kunnen tellen: dezelfde meldingen als JSON. De opdrachten staan
woordelijk zoals ze in ChatGPT geplakt zijn. Bij een denkmodel gaat het denkdeel niet mee in het gesprek (aanbeveling Qwen).

Gebruik (pod, vLLM): python3 chatgpt_opzet.py <recept.json> <model> --tekst asr_beurten.json --uit MAP [--url ...]
Uitvoer: MAP/gehoor_<recept>_asr_<model>.jsonl, zelfde vorm als meting_gehoor.py (methode 'chatgpt'), plus de drie
antwoorden letterlijk.
"""
import argparse
import json
import os
import re
import subprocess
import time
import urllib.request

from meting_gehoor import laad, variant

STAP1 = """Hieronder staat de automatische spraakherkenning (Whisper) van een fictief asielgehoor bij de IND. Er spreken drie mensen: de hoormedewerker (Nederlands), de vreemdeling (Turks) en de tolk (vertaalt elke beurt naar de andere taal). De spraakherkenning verstaat soms woorden verkeerd: een ander woord dat er op lijkt, een verkeerd gespelde naam, een woord dat in de zin geen betekenis heeft.

Opdracht: corrigeer alleen herkenningsfouten. Regels:
- Corrigeer elke spreker alleen op grond van wat die spreker zelf zegt, het onderwerp van het gehoor en gewone taalkennis.
- Gebruik NIET wat de andere spreker zei om de tolk "goed" te maken. Als de tolk iets anders zegt dan de spreker, maar het is een normale, zinnige zin, laat het staan: dat kan een echte tolkfout zijn en die moet zichtbaar blijven.
- Geef per gecorrigeerde beurt: beurtnummer, oude tekst, nieuwe tekst, en waarom.
- Twijfel je, verbeter dan niet maar zet er "twijfel" bij.

"""
STAP2 = ("Vergelijk nu met de gecorrigeerde tekst elke tolkbeurt met de beurt die hij vertaalt. Meld alleen inhoudelijke "
         "verschillen: iets weggelaten, toegevoegd, verzacht, versterkt, of een ander feit (getal, plaats, persoon, tijd). "
         "Geen stijl of woordkeus. Geef per melding: tolkbeurt, wat de spreker zei, wat de tolk zei, wat er anders is.")
STAP3 = ('Zet nu precies de meldingen uit je vorige antwoord (niet meer, niet minder) in dit JSON-formaat, zonder verdere '
         'tekst: {"meldingen": [{"tolkbeurt": <nummer>, "verschil": "<wat er anders is>"}]}')
TAAL = {"tr": "Turks", "nl": "Nederlands"}


def vraag(url, model, berichten, seed=1):
    body = {"model": model, "messages": berichten, "temperature": 0.6, "top_p": 0.95, "seed": seed, "max_tokens": 24000}
    req = urllib.request.Request(url + "/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    tekst = json.load(urllib.request.urlopen(req, timeout=7200))["choices"][0]["message"]["content"] or ""
    return tekst.rsplit("</think>", 1)[-1].strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("recept")
    ap.add_argument("model")
    ap.add_argument("--tekst", required=True)
    ap.add_argument("--varianten", nargs="+", default=["fout", "schoon"])
    ap.add_argument("--uit", required=True)
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--seed", type=int, default=1, help="andere seed per run: anders is run 2 gelijk aan run 1")
    a = ap.parse_args()
    naam = os.path.basename(a.recept).removesuffix(".json")
    asr = json.load(open(a.tekst, encoding="utf-8"))[naam]
    beurten = laad(a.recept)
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                            cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
    os.makedirs(a.uit, exist_ok=True)
    uit = os.path.join(a.uit, f"gehoor_{naam}_asr_{re.sub(r'[^\w.-]', '_', a.model)}.jsonl")
    with open(uit, "w", encoding="utf-8") as f:
        f.write(json.dumps({"herkomst": {"model": a.model, "prompt_versie": "chatgpt_opzet", "commit": commit,
                                         "recept": naam, "tekst": "asr", "seed": a.seed}}, ensure_ascii=False) + "\n")
        for v in a.varianten:
            ts = variant(beurten, naam, v, asr)
            gehoor = "\n".join(f"{b['n']}. {b['role']} ({TAAL[b['lang']]}): {b['text']}" for b in ts)
            t0, berichten, antwoorden, meldingen, afgebroken = time.time(), [], [], [], 0
            try:
                for stap in (STAP1 + gehoor, STAP2, STAP3):
                    berichten.append({"role": "user", "content": stap})
                    antwoorden.append(vraag(a.url, a.model, berichten, a.seed))
                    berichten.append({"role": "assistant", "content": antwoorden[-1]})
                j = antwoorden[-1]
                tolk = {b["n"] for b in ts if b["role"] == "tolk"}
                meldingen = [{"tolk_beurt": int(m["tolkbeurt"]), "wat": m["verschil"]}
                             for m in json.loads(j[j.find("{"): j.rfind("}") + 1])["meldingen"]
                             if int(m["tolkbeurt"]) in tolk]
            except Exception as e:  # noqa: BLE001 -- meetscript: fout vastleggen, niet stil laten vallen
                afgebroken, antwoorden = 1, antwoorden + [f"FOUT: {e!r}"]
            f.write(json.dumps({"methode": "chatgpt", "variant": v, "sec": round(time.time() - t0), "meldingen": meldingen,
                                "afgebroken": afgebroken, "antwoorden": antwoorden}, ensure_ascii=False) + "\n")
            f.flush()
            print(naam, v, f"{time.time() - t0:.0f}s", "meldingen", sorted({m["tolk_beurt"] for m in meldingen}), flush=True)


if __name__ == "__main__":
    main()
