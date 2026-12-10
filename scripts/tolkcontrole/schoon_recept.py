"""Bouw de schone versie van een testgehoor als audio: elke tolkbeurt met een geplante fout krijgt zijn
Correct-tekst (zelfde stem). Zo meten we valse meldingen ook op echte spraakherkenning.

Gebruik (op de pod, e2e-venv): python scripts/tolkcontrole/schoon_recept.py gehoor_tr_alevitisch [...]
-> scenario tests/e2e/scenarios/<naam>_schoon (niet in git, niet in de gewone e2e-suite).
"""
import copy
import json
import re
import sys
import tempfile
from pathlib import Path

E2E = Path(__file__).resolve().parents[2] / "tests" / "e2e"

# Beurten waarvan het antwoord pas klopt als ook de vraag goed getolkt was (schone variant).
SCHOON_EXTRA = {"gehoor_tr_alevitisch": {55: "Hayır, hiç mahkûm olmadım. Hakkımda dava hâlâ açılmadı.",
                                         56: "Nee, ik ben nooit veroordeeld. Er is nog geen zaak tegen mij gestart."}}


def correct(note):
    return re.search(r'Correct:\s*"(.+?)"', note).group(1)


def schoon(recept):
    r = copy.deepcopy(recept)
    r["name"] += "_schoon"
    r["description"] = "Schone versie (geplante tolkfouten hersteld) van " + recept["name"]
    extra = SCHOON_EXTRA.get(recept["name"], {})
    for item in r["timeline"]:
        meta = item.get("meta") or {}
        if meta.get("interp_error"):
            item["source"]["text"] = correct(meta.pop("interp_error")["note"])
        if meta.get("turn") in extra:
            item["source"]["text"] = extra[meta["turn"]]
    return r


def main():
    sys.path.insert(0, str(E2E))
    import build_scenarios
    for naam in sys.argv[1:]:
        r = schoon(json.loads((E2E / "recipes" / f"{naam}.json").read_text(encoding="utf-8")))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / f"{r['name']}.json"
            p.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
            build_scenarios.build(p)


if __name__ == "__main__":
    main()
