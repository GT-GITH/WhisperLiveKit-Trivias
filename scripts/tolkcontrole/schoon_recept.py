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

# Volledige schone tekst van een beurt: waar het antwoord pas klopt als ook de vraag goed getolkt was, of waar de
# Correct-tekst in het recept niet de hele beurt is.
SCHOON_EXTRA = {"gehoor_tr_alevitisch": {55: "Hayır, hiç mahkûm olmadım. Hakkımda dava hâlâ açılmadı.",
                                         56: "Nee, ik ben nooit veroordeeld. Er is nog geen zaak tegen mij gestart."},
                "gehoor_tr_dienstweigeraar": {
                    36: "Ja. De eerste oproep kreeg ik in maart 2020. Ik ben niet gegaan. Daarna werd ik als "
                        "dienstontduiker geregistreerd.",
                    44: "Ja, drie keer. De laatste keer in oktober 2023, bij een identiteitscontrole op het busstation.",
                    48: "De politie nam me mee naar het bureau. Een agent sloeg mij in het gezicht en nam mijn telefoon "
                        "in beslag. De volgende dag hebben ze me overgedragen aan het rekruteringsbureau.",
                    52: "Ze lieten me een document tekenen. Ik moest me binnen vijftien dagen bij mijn eenheid melden. Ze "
                        "zeiden dat ze mij anders in de gevangenis zouden zetten.",
                    56: "Ik had het geld niet om dat te betalen. Maar ook als ik het had, zou ik niet betalen. Ook de "
                        "afkoop is een deel van het dienstplichtsysteem, er hoort nog steeds een wapentraining bij. Dat "
                        "is niet te verenigen met mijn geweten.",
                    64: "Ik had een paspoort, dat had ik eerder aangevraagd. In november 2023 ben ik vanuit Istanbul met "
                        "het vliegtuig naar Sarajevo gegaan. Vandaar ben ik met een smokkelaar over land naar Europa "
                        "gereisd.",
                    76: "Ik word op het vliegveld opgepakt. Ik word naar mijn eenheid gebracht of voor een militaire "
                        "rechtbank berecht. Als ik weer weiger, krijg ik steeds opnieuw straf. Dit houdt nooit op."}}


def schone_tekst(naam, beurt, tekst, fout):
    """Tekst van een beurt in de schone variant; 'fout' = meta.interp_error van die beurt (of None)."""
    extra = SCHOON_EXTRA.get(naam, {}).get(beurt)
    return extra or (re.search(r'Correct:\s*"(.+?)"', fout["note"]).group(1) if fout else tekst)


def schoon(recept):
    r = copy.deepcopy(recept)
    r["name"] += "_schoon"
    r["description"] = "Schone versie (geplante tolkfouten hersteld) van " + recept["name"]
    for item in r["timeline"]:
        meta = item.get("meta") or {}
        if "text" in item["source"]:
            item["source"]["text"] = schone_tekst(recept["name"], meta.get("turn"), item["source"]["text"],
                                                  meta.pop("interp_error", None))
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
