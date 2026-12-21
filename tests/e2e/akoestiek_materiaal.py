"""Materiaal voor de akoestische toets: herkende tekst tegenover een alternatief, met de juiste uitkomst.

    python tests/e2e/akoestiek_materiaal.py <map contextlokaal> <claude-ronde ...> --uit gevallen.json

Groepen:
- voorstel:  voorstellen van Claude (omgeving, ronde 1) op de gehoren; audio = de echte opname.
             verwacht 'alt' als het voorstel juist is, anders 'herkend'.
- controle:  onterechte voorstellen op de controleset (alle varianten en rondes); audio = dezelfde
             Piper-stem die de tekst inspreekt. verwacht 'herkend'.
- paar:      zinnen die één woord verschillen, in beide richtingen ingesproken.
Helft 'dev' (grenzen kiezen) en 'toets' (alleen meten) ligt vast op id.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from context_experiment import antwoord_json  # noqa: E402

STEM = {("interpreter", "nl"): "nl_NL-pim-medium", ("interpreter", "tr"): "tr_TR-dfki-medium",
        ("foreign_tr", "tr"): "tr_TR-dfki-medium", ("employee", "nl"): "nl_NL-ronnie-medium"}
PAREN = {
    "nl": [("Ik had geen paspoort.", "Ik had een paspoort."), ("Ik ben wel naar mijn eenheid gegaan.", "Ik ben niet naar mijn eenheid gegaan."),
           ("Ik heb drie maanden vastgezeten.", "Ik heb drie weken vastgezeten."), ("Mijn vader is ziek.", "Mijn broer is ziek."),
           ("Dat was in maart tweeduizend eenentwintig.", "Dat was in maart tweeduizend tweeëntwintig."), ("Ja, dat klopt.", "Nee, dat klopt."),
           ("Ik ben bang om terug te gaan.", "Ik ben blij om terug te gaan."), ("Ze hebben mij geslagen.", "Ze hebben mij gevraagd."),
           ("Ik woonde in Van.", "Ik woonde in Varto."), ("We waren met zeventien mensen in de boot.", "We waren met zeventig mensen in de boot."),
           ("Mijn vrouw heeft ook een uitreisverbod.", "Mijn vrouw heeft geen uitreisverbod."), ("Hij heeft mij bedreigd.", "Zij heeft mij bedreigd."),
           ("Ik ben twee keer opgepakt.", "Ik ben vier keer opgepakt."), ("Ik heb het formulier ondertekend.", "Ik heb het formulier niet ondertekend."),
           ("Ik kwam via Griekenland.", "Ik kwam via Bulgarije.")],
    "tr": [("Pasaportum vardı.", "Pasaportum yoktu."), ("Askerlik şubesine gitmedim.", "Askerlik şubesine gittim."), ("Anladım.", "Anlamadım."),
           ("Babam öldü.", "Annem öldü."), ("Üç ay cezaevinde kaldım.", "Üç yıl cezaevinde kaldım."), ("İki kez gözaltına alındım.", "Dört kez gözaltına alındım."),
           ("Partiye üyeyim.", "Partiye üye değilim."), ("Çok korktum.", "Çok korktun."), ("Eskişehir'de doğdum.", "Eskişehir'de doğdu."),
           ("Kardeşim Varto'da yaşıyor.", "Kardeşim Van'da yaşıyor."), ("Ekim ayında çıktım.", "Eylül ayında çıktım."), ("Bana çay verdiler.", "Bana ceza verdiler."),
           ("Evime geldiler.", "İşime geldiler."), ("Polise söyledim.", "Polise söylemedim."), ("Botta on yedi kişiydik.", "Botta on yedi kişiydiler.")],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("map", type=Path)
    ap.add_argument("rondes", type=Path, nargs="+")
    ap.add_argument("--uit", type=Path, required=True)
    a = ap.parse_args()
    ref = {int(k): v for k, v in json.loads((a.map / "referentie.json").read_text(encoding="utf-8")).items()}
    vast = json.loads((Path(__file__).parent / "context_voorstellen.json").read_text(encoding="utf-8"))
    cat = {tuple(k.split("|")): c for c, ks in vast["categorie"].items() for k in ks}
    uitkomst = {}
    for m in ("contextproef", "contextvolledig"):
        for d in json.loads((a.map.parent / m / "uitkomst.json").read_text(encoding="utf-8"))["detail"]:
            if d.get("voorstel") and d["variant"] == "omgeving":
                uitkomst[(str(d["id"]), d["stuk"], d["voorstel"])] = d["uitkomst"].startswith("hersteld")
    ok = {tuple(k.split("|")) for k in vast["naar_betekenis_juist"]}
    gev, gezien = [], set()
    for pad in a.rondes:
        for r in map(json.loads, pad.read_text(encoding="utf-8").splitlines()):
            u, i = ref[r["id"]], r["id"]
            for m in antwoord_json(r["antwoord"]):
                s = (str(i), m["stuk"], m["voorstel"])
                if not m["voorstel"] or m["stuk"] not in u["herkend"] or s in gezien or cat.get(s) in (None, "spelling"):
                    continue
                alt = u["herkend"].replace(m["stuk"], m["voorstel"], 1)
                if u.get("soort", "gehoor") == "gehoor":
                    if r["variant"] != "omgeving" or "r1" not in pad.name or s not in uitkomst:
                        continue
                    groep, verwacht = "voorstel", "alt" if (uitkomst[s] or s in ok) else "herkend"
                    audio = {"scenario": u["set"].split(":")[1], "kanaal": u["kanaal"], "start_ms": u["start_ms"], "end_ms": u["end_ms"]}
                else:
                    groep, verwacht = "controle", "herkend"
                    audio = {"tts": STEM[u["kanaal"], u["taal"]], "tekst": u["herkend"]}
                gezien.add(s)
                gev.append({"id": f"{groep}-{i}-{len(gev)}", "groep": groep, "taal": u["taal"], "categorie": cat[s], "audio": audio,
                            "herkend": u["herkend"], "alt": alt, "verwacht": verwacht, "helft": "dev" if i % 2 else "toets"})
    for taal, paren in PAREN.items():
        stem = STEM["interpreter", taal]
        for n, (x, y) in enumerate(paren):
            for k, (gesproken, ander) in enumerate(((x, y), (y, x))):
                gev.append({"id": f"paar-{taal}{n}-{k}", "groep": "paar", "taal": taal, "categorie": "kritiek", "audio": {"tts": stem, "tekst": gesproken},
                            "herkend": gesproken, "alt": ander, "verwacht": "herkend", "helft": "dev" if n % 2 else "toets"})
    a.uit.write_text(json.dumps(gev, ensure_ascii=False, indent=0), encoding="utf-8")
    from collections import Counter
    print(len(gev), Counter((g["groep"], g["verwacht"], g["helft"]) for g in gev))


if __name__ == "__main__":
    main()
