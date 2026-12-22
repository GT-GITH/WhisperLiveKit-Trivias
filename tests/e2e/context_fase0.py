"""Fase 0 contextcontrole: bestaande antwoorden (Claude en Gemma 31B) herrekenen met de nieuwe criteria en de
deterministische indeling (context_classificatie.py). Geen modelaanroepen.

    python tests/e2e/context_fase0.py --uit docs/reviews/nulmeting-2026-12-20/fase0-cijfers.json

Telregels als context_vergelijk.py (zelfde referentie, zelfde oordelen over juist/nieuwe fout), met één
verschil: wat de medewerker te zien krijgt, bepaalt nu de regel in plaats van de handmatige categorie.
Alleen variant omgeving. Begrippen (besluit opdrachtgever):
- gesignaleerd: ernstige afwijking met ten minste één getoond punt in die uiting;
- theoretisch gemist = ernstig - gesignaleerd (alleen bij perfecte afhandeling; geen gerealiseerde winst);
- potentieel herstelbaar: na overnemen van de getoonde voorstellen klopt de betekenis weer; apart wat met één
  klik kan (geen kritiek) en wat handwerk vraagt (kritiek);
- daadwerkelijk hersteld: alleen te meten met een medewerker (fase 4).
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))
from context_classificatie import VERSIE, deel_in, indeling, oude_regel  # noqa: E402
from context_experiment import antwoord_json, foutplekken, meet  # noqa: E402
from context_vergelijk import ERNSTIG, UREN, zet_in  # noqa: E402

R = HIER / "results"
L = R / "contextlokaal"
G = L / "l40s/uit/g31-4bit"
RONDES = {"claude-r1": L / "claude-r1.jsonl", "claude-r2": R / "claude-r2/antwoorden.jsonl",
          "claude-r3": R / "claude-r3/antwoorden.jsonl", "gemma31-r1": G / "denk-ja-r1.jsonl",
          "gemma31-r2": G / "denk-ja-r2.jsonl", "gemma31-r3": G / "denk-ja-r3.jsonl"}
DELEN = {"alles": lambda u: True, "nl": lambda u: u["taal"] == "nl", "tr": lambda u: u["taal"] == "tr",
         "medewerker": lambda u: u["kanaal"] == "employee",
         "tolk nl": lambda u: u["kanaal"] == "interpreter" and u["taal"] == "nl",
         "tolk tr": lambda u: u["kanaal"] == "interpreter" and u["taal"] == "tr",
         "aanvrager": lambda u: u["kanaal"].startswith("foreign")}
BELANGRIJK = {"betekenis", "kritiek"}  # handmatige categorie: inhoudelijk relevant
GEVOELIG = {"ontkenning", "ja/nee", "persoon", "getal"}  # soort onterecht: moet kritiek zijn


def laad():
    ref = {int(k): v for k, v in json.loads((L / "referentie.json").read_text(encoding="utf-8")).items()}
    vast = json.loads((HIER / "context_voorstellen.json").read_text(encoding="utf-8"))
    sleutel = lambda k: tuple(k.split("|"))  # noqa: E731
    cat = {sleutel(k): c for c, ks in vast.get("categorie_auto", {}).items() if c != "uitleg" for k in ks}
    cat.update({sleutel(k): c for c, ks in vast["categorie"].items() for k in ks})
    oordeel = {}
    for p in (HIER.parents[1] / "docs/reviews/nulmeting-2026-12-20").glob("oordelen-*.json"):
        oordeel.update({(v["was"], v["werd"]): v["oordeel"] for v in json.loads(p.read_text(encoding="utf-8")).values()})
    basis = {}
    for i, u in ref.items():
        basis[i] = meet(u["ref"], u["herkend"], u["taal"])
        for a in basis[i]:
            a["oordeel"] = oordeel.get((a["was"], a["werd"]), "onbekend")
    # technische status per uiting uit de nulmeting (vink = automatisch geaccepteerd woord)
    an = {(u["set"], u["kanaal"], u["n"]): u for u in json.loads(
        (R / "nulmeting-2026-12-20/eind/analyse.json").read_text(encoding="utf-8"))["uitingen"]}
    techn = {i: not all((an.get((u["set"], u["kanaal"], u["n"])) or {}).get("vink") or [True]) for i, u in ref.items()}
    # jouw beoordeling van 15 Turkse fragmenten: (uiting, voorstel-tekst) -> wat je hoorde
    sl = json.loads((L / "turks_oordeel_gebruiker.json").read_text(encoding="utf-8"))
    gehoord = {}
    for f in sl:
        i = int(f["id"].split("-")[1])
        gehoord[(i, " ".join(f["voorstel"].split()))] = f["gehoord"]
    return ref, vast, cat, basis, techn, gehoord


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uit", type=Path)
    args = ap.parse_args()
    ref, vast, cat, basis, techn, gehoord = laad()
    ok = {tuple(k.split("|")) for k in vast["naar_betekenis_juist"]}
    fout_nieuw = {tuple(k.split("|")) for k in vast["nieuwe_betekenisfout"]}
    soort_ont = {tuple(k.split("|")): s for s, ks in vast.get("soort_onterecht", {}).items() for k in ks}
    hersteld_door = set(vast["uiting_hersteld_door"])
    gehoor = [i for i in ref if ref[i].get("soort", "gehoor") == "gehoor"]
    controle = [i for i in ref if ref[i].get("soort", "gehoor") != "gehoor"]
    ernstig = {i for i in gehoor if any(a["oordeel"] in ERNSTIG for a in basis[i])}

    def lees(i, antwoord, regel):
        try:
            ms = [m for m in antwoord_json(antwoord) if m["stuk"]]
            assert all(isinstance(m["stuk"], str) and (m["voorstel"] is None or isinstance(m["voorstel"], str)) for m in ms)
        except Exception:  # noqa: BLE001
            return None
        u, uit = ref[i], []
        for m in ms:
            t, v = u["herkend"], m["voorstel"]
            ind = regel(t, m["stuk"], v, u["taal"])
            s = (str(i), m["stuk"], v)
            x = {"stuk": m["stuk"], "voorstel": v, **ind, "handcat": cat.get(s), "goed": False, "fout": False, "na": None,
                 "soort_onterecht": soort_ont.get(s)}
            na = deel_in(t, m["stuk"], v) if v is not None else None
            if na is not None and ind["categorie"] != "notatie":
                x["na"] = " ".join(na.split())
                n_, voor = foutplekken(meet(u["ref"], na, u["taal"])), foutplekken(basis[i])
                streng = bool(voor - n_) and not n_ - voor
                x["goed"] = s in ok or (streng and s not in fout_nieuw)
                x["fout"] = s in fout_nieuw
            x["audio"] = gehoord.get((i, x["na"])) if x["na"] else None
            uit.append(x)
        return uit

    def hersteld(i, ms):
        over = meet(ref[i]["ref"], zet_in(ref[i]["herkend"], ms), ref[i]["taal"])
        erg = {p for a in basis[i] if a["oordeel"] in ERNSTIG for p in (a["ref_i"] or [("extra", a["werd"])])}
        streng = not {p for a in over for p in (a["ref_i"] or [("extra", a["werd"])])} & erg
        return streng or any(f"{i}|{x['stuk']}|{x['voorstel']}" in hersteld_door for x in ms)

    uitvoer, per_uiting = {}, defaultdict(dict)
    for regelnaam, regel in (("nieuw", indeling), ("oud", oude_regel)):
        for naam, pad in RONDES.items():
            antw = {a["id"]: a for a in map(json.loads, pad.read_text(encoding="utf-8").splitlines()) if a["variant"] == "omgeving"}
            res = {i: (None if a.get("einde", "stop") != "stop" else lees(i, a["antwoord"], regel)) for i, a in antw.items()}
            rij = {}
            for deel, kies in DELEN.items():
                t = Counter()
                for i in gehoor:
                    if not kies(ref[i]) or i not in res:
                        continue
                    ms = res[i] or []
                    toon = [x for x in ms if x["toon"]]
                    t["uitingen"] += 1
                    t["mislukt"] += res[i] is None
                    t["getoond_uitingen"] += bool(toon)
                    t["getoond_extra_boven_techn"] += bool(toon) and not techn[i]
                    t["techn_aandacht_uitingen"] += techn[i]
                    for x in ms:
                        if x["voorstel"] is None:
                            t["signalering_zonder_voorstel"] += x["toon"]
                            continue
                        if x["na"] is None:
                            continue
                        hc = x["handcat"] or "onbekend"
                        t[f"voorstel_{hc}"] += 1
                        if x["toon"]:
                            t["getoond"] += 1
                            t[f"getoond_{x['categorie']}"] += 1
                            t[f"getoond_{x['categorie']}_juist"] += x["goed"]
                            t["getoond_juist"] += x["goed"]
                            t[f"getoond_hand_{hc}"] += 1
                            t["nieuwe_fout_getoond"] += x["fout"]
                            t[f"nieuwe_fout_{x['categorie']}"] += x["fout"]
                            if x["audio"]:
                                t[f"turks_beoordeeld_{x['audio']}"] += 1
                        else:
                            t[f"verborgen_hand_{hc}"] += 1
                            t["verborgen_relevant"] += hc in BELANGRIJK or x["goed"] and i in ernstig
                    if i in ernstig:
                        t["ernstig"] += 1
                        t["gesignaleerd"] += bool(toon)
                        # strenger: het getoonde punt is zelf inhoudelijk (geen toevallige spellingsmelding elders in de zin)
                        t["gesignaleerd_inhoudelijk"] += any(x["voorstel"] is None or x["goed"] or x["handcat"] in BELANGRIJK for x in toon)
                        mv = [x for x in toon if x["na"]]
                        een_klik = [x for x in mv if x["categorie"] != "kritiek"]
                        t["potentieel_herstelbaar"] += bool(mv) and hersteld(i, mv)
                        t["herstelbaar_een_klik"] += bool(een_klik) and hersteld(i, een_klik)
                        if deel == "alles":
                            per_uiting[f"{regelnaam}:{naam}"][i] = bool(toon)
                    else:
                        t["nieuw_ernstig_bij_overnemen"] += any(x["fout"] for x in toon)
                rij[deel] = dict(t)
            for s in ("onverwacht", "tegenstrijdig", "alles"):
                t = Counter()
                for i in controle:
                    if s not in ("alles", ref[i]["soort"]) or i not in res:
                        continue
                    toon = [x for x in (res[i] or []) if x["toon"]]
                    t["uitingen"] += 1
                    t["gemeld"] += bool(toon)
                    t["gewijzigd"] += any(x["na"] for x in toon)
                    for x in toon:
                        if x["na"]:
                            t["onterecht_voorstel"] += 1
                            t[f"onterecht_{x['categorie']}"] += 1
                            if (x["soort_onterecht"] or "overig") in GEVOELIG:
                                t["gevoelig"] += 1
                                t["gevoelig_kritiek"] += x["categorie"] == "kritiek"
                rij["controle " + s] = dict(t)
            # gevoelige onterechte voorstellen in het gehoor zelf
            g = Counter()
            for i in gehoor:
                for x in (res.get(i) or []):
                    if x["toon"] and x["fout"] and (x["soort_onterecht"] or "overig") in GEVOELIG:
                        g["gevoelig"] += 1
                        g["gevoelig_kritiek"] += x["categorie"] == "kritiek"
            rij["gehoor gevoelig onterecht"] = dict(g)
            uitvoer.setdefault(regelnaam, {})[naam] = rij
    # herhaalbaarheid (nieuwe regel): zelfde gesignaleerd per ernstige uiting in 3 rondes
    herh = {}
    for model in ("claude", "gemma31"):
        rs = [per_uiting[f"nieuw:{model}-r{k}"] for k in (1, 2, 3)]
        herh[model] = {"gelijk": sum(1 for i in ernstig if len({r.get(i) for r in rs}) == 1), "van": len(ernstig)}
    uitvoer["herhaalbaarheid_gesignaleerd"] = herh
    uitvoer["meta"] = {"classificatie": VERSIE, "uren_gehoor": UREN, "uitingen_gehoor": len(gehoor),
                       "ernstig": len(ernstig), "controle": len(controle)}
    for regelnaam in ("nieuw", "oud"):
        print(f"\n== regel {regelnaam}")
        for naam, rij in uitvoer[regelnaam].items():
            a, c = Counter(rij["alles"]), Counter(rij["controle alles"])
            print(f"  {naam:11} gesign {a['gesignaleerd']}/{a['ernstig']} (inh {a['gesignaleerd_inhoudelijk']}) herstelb {a['potentieel_herstelbaar']} (1 klik {a['herstelbaar_een_klik']})"
                  f" getoond {a['getoond']} juist {a['getoond_juist']} nieuwe fout {a['nieuwe_fout_getoond']}"
                  f" verborgen relevant {a['verborgen_relevant']} punten {a['getoond_uitingen']} (+{a['getoond_extra_boven_techn']} boven techn)"
                  f" controle gewijzigd {c['gewijzigd']} gevoelig {c['gevoelig_kritiek']}/{c['gevoelig']} kritiek")
    print("\nherhaalbaarheid", herh)
    if args.uit:
        args.uit.write_text(json.dumps(uitvoer, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
