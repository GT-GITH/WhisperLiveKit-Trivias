"""Claude Opus 5.5 tegenover Gemma 4 31B (nadenken) met dezelfde beslisregels en dezelfde beoordeling, op de
bestaande antwoorden. Geen modelaanroepen.

    python tests/e2e/context_modellen.py --uit docs/reviews/nulmeting-2026-12-20/modellen-cijfers.json

Per regel en ronde: ernstige uitingen hersteld / blijvend, nieuwe betekenisfouten, correcte uitspraken ten onrechte
veranderd (controleset + niet-ernstige uitingen met een wijziging zonder herstel), en per hersteld Turks fragment
dat jij hebt beluisterd: klopt het herstel met de audio of alleen met het script.
Verliesuitsplitsing (waterval): van 41 ernstig -> niet gesignaleerd door het model -> wel gesignaleerd maar geen
herstellend voorstel -> verlies per veiligheidsregel, in vaste volgorde, plus 'alleen deze regel weg'.
Alleen tellingen in de uitvoer (testsetinhoud blijft buiten Git).
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))
from context_automatisch import gelijkenis, risicowoord  # noqa: E402
from context_classificatie import deel_in, indeling  # noqa: E402
from context_experiment import antwoord_json, foutplekken, meet  # noqa: E402
from context_fase0 import RONDES, laad  # noqa: E402
from context_vergelijk import ERNSTIG, zet_in  # noqa: E402

# Veiligheidsregels als losse eisen; de regels hieronder zijn combinaties.
EISEN = {
    "zin_gelijk": lambda x: x["zin_gelijk"],
    "geen_kritiek": lambda x: x["categorie"] != "kritiek",
    "geen_naam": lambda x: x["categorie"] != "naam",
    "geen_risicowoord": lambda x: not x["risico"],
    "een_woord_gelijkenis": lambda x: x["woorden"] == 1 and x["gel"] >= 0.5,
    "geen_ontkenning_persoon_getal": lambda x: not set(x["soort"] or []) & {"ontkenning", "persoon", "getal_datum"},
    # Tussenweg (verkennend, 2026-12-22): woordvorm alleen als de uitgang gelijk blijft (verschil zit in de stam,
    # dus klank/spelling en geen andere persoon, ontkenning of tijd); naam alleen als hij elders in hetzelfde
    # gehoor al zo in de herkende tekst staat.
    "tussenweg": lambda x: (x["categorie"] == "betekenis"
                            or (x["categorie"] == "naam" and x["naam_elders"])
                            or (x["categorie"] == "kritiek" and set(x["soort"]) == {"woordvorm"} and x["uitgang_gelijk"])),
}
REGELS = {
    "1 alles automatisch": [],
    "2 alleen zin = omgeving (alle categorieën)": ["zin_gelijk"],
    "3 ruimer: zin = omgeving, geen kritiek (namen mogen)": ["zin_gelijk", "geen_kritiek"],
    "4 ruimer: betekenis + zin = omgeving (voorstel §11.4)": ["zin_gelijk", "geen_kritiek", "geen_naam"],
    "5 strenge regel A": ["zin_gelijk", "geen_kritiek", "geen_naam", "geen_risicowoord", "een_woord_gelijkenis"],
    "6 alleen kritiek uitsluiten (geen zin-eis)": ["geen_kritiek"],
    "7 zin = omgeving, alleen ontkenning/persoon/getal uitgesloten (woordvorm en namen mogen)":
        ["zin_gelijk", "geen_ontkenning_persoon_getal"],
    "8 tussenweg + zin = omgeving": ["zin_gelijk", "tussenweg"],
    "9 tussenweg + zin = omgeving + geen risicowoord": ["zin_gelijk", "tussenweg", "geen_risicowoord"],
    "10 tussenweg zonder zin-eis": ["tussenweg"],
}
WATERVAL = ["zin_gelijk", "geen_kritiek", "geen_naam", "geen_risicowoord", "een_woord_gelijkenis"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uit", type=Path)
    ap.add_argument("--details", action="store_true")
    args = ap.parse_args()
    ref, vast, cat, basis, techn, gehoord = laad()
    ok = {tuple(k.split("|")) for k in vast["naar_betekenis_juist"]}
    fout_nieuw = {tuple(k.split("|")) for k in vast["nieuwe_betekenisfout"]}
    hersteld_door = set(vast["uiting_hersteld_door"])
    gehoor = [i for i in ref if ref[i].get("soort", "gehoor") == "gehoor"]
    controle = [i for i in ref if i not in gehoor]
    ernstig = {i for i in gehoor if any(a["oordeel"] in ERNSTIG for a in basis[i])}
    beluisterd = {i for (i, _na) in gehoord}
    per_gehoor = defaultdict(list)
    for j, u in ref.items():
        per_gehoor[u.get("set")].append((j, u["herkend"].lower()))

    def naam_elders(i, v):
        w = [z for z in (v or "").split() if z[:1].isupper()]
        return bool(w) and all(any(z.lower().strip(".,?!'") in t for j, t in per_gehoor[ref[i].get("set")] if j != i)
                               for z in w)

    def uitgang_gelijk(a, b):
        a, b = a.split(), (b or "").split()
        return len(a) == len(b) and all(x == y or x.lower()[-3:] == y.lower()[-3:] for x, y in zip(a, b))

    def lees(i, antwoord):
        try:
            ms = [m for m in antwoord_json(antwoord) if m["stuk"]]
        except Exception:  # noqa: BLE001
            return None
        u, uit = ref[i], []
        for m in ms:
            t, v = u["herkend"], m["voorstel"]
            ind = indeling(t, m["stuk"], v, u["taal"])
            s = (str(i), m["stuk"], v)
            na = deel_in(t, m["stuk"], v) if v is not None else None
            if na is None or ind["categorie"] == "notatie":
                continue
            na = " ".join(na.split())
            n_, voor = foutplekken(meet(u["ref"], na, u["taal"])), foutplekken(basis[i])
            uit.append({"stuk": m["stuk"], "voorstel": v, "na": na, **ind, "s": s,
                        "goed": s in ok or (bool(voor - n_) and not n_ - voor and s not in fout_nieuw),
                        "fout": s in fout_nieuw, "gel": gelijkenis(m["stuk"], v),
                        "woorden": max(len(m["stuk"].split()), len(v.split())),
                        "risico": risicowoord(m["stuk"], v, u["taal"]), "audio": gehoord.get((i, na)),
                        "uitgang_gelijk": uitgang_gelijk(m["stuk"], v),
                        "naam_elders": naam_elders(i, v)})
        return uit

    def hersteld(i, ms):
        if not ms:
            return False
        over = meet(ref[i]["ref"], zet_in(ref[i]["herkend"], ms), ref[i]["taal"])
        erg = {p for a in basis[i] if a["oordeel"] in ERNSTIG for p in (a["ref_i"] or [("extra", a["werd"])])}
        streng = not {p for a in over for p in (a["ref_i"] or [("extra", a["werd"])])} & erg
        return streng or any(f"{i}|{x['stuk']}|{x['voorstel']}" in hersteld_door for x in ms)

    def laad_ronde(pad):
        antw = defaultdict(dict)
        for a in map(json.loads, pad.read_text(encoding="utf-8").splitlines()):
            antw[a["variant"]][a["id"]] = a
        uit = {v: {i: (None if a.get("einde", "stop") != "stop" else lees(i, a["antwoord"])) for i, a in d.items()}
               for v, d in antw.items()}
        for i, ms in uit["omgeving"].items():
            zin = {z["na"] for z in ((uit.get("zin") or {}).get(i) or [])}
            for x in ms or []:
                x["zin_gelijk"] = x["na"] in zin if "zin" in uit else None
        return uit

    rondes = {n: laad_ronde(p) for n, p in RONDES.items()}
    uitvoer = {"meta": {"ernstig": len(ernstig), "gehoor": len(gehoor), "controle": len(controle),
                        "turks_beluisterd_uitingen": len(beluisterd),
                        "turks_beluisterd_ernstig": len(beluisterd & ernstig)},
               "regels": {}, "waterval": {}, "alleen_deze_regel_weg": {}, "details": {}}

    def toepassen(O, eisen):
        return {i: [x for x in (O.get(i) or []) if all(EISEN[e](x) for e in eisen)] for i in O}

    def tel(O, auto):
        t = Counter()
        for i in gehoor:
            if i not in O:
                continue
            a = auto[i]
            t["voorstellen_auto"] += len(a)
            t["voorstellen_juist_script"] += sum(x["goed"] for x in a)
            t["nieuwe_betekenisfout"] += sum(x["fout"] for x in a)
            if i in ernstig:
                h = hersteld(i, a)
                t["ernstig_hersteld"] += h
                if h and i in beluisterd:
                    oordelen = {x["audio"] for x in a if x["audio"]}
                    t["hersteld_audio_voorstel" if oordelen == {"voorstel"} else
                      "hersteld_audio_herkend" if "herkend" in oordelen else "hersteld_audio_onbekend"] += 1
                elif h:
                    t["hersteld_niet_beluisterd"] += 1
            elif any(not x["goed"] for x in a):
                t["correcte_uiting_onnodig_gewijzigd"] += 1
            for x in a:
                if x["audio"] == "herkend":
                    t["toegepast_tegen_audio"] += 1
        t["ernstig_blijft"] = len(ernstig) - t["ernstig_hersteld"]
        for i in controle:
            if i in O and auto[i]:
                t["controle_gewijzigd"] += 1
        t["correct_ten_onrechte_veranderd"] = t["controle_gewijzigd"] + t["correcte_uiting_onnodig_gewijzigd"]
        return dict(t)

    for rnaam, eisen in REGELS.items():
        uitvoer["regels"][rnaam] = {}
        for ronde, res in rondes.items():
            O = res["omgeving"]
            if "zin_gelijk" in eisen and "zin" not in res:
                continue
            uitvoer["regels"][rnaam][ronde] = tel(O, toepassen(O, eisen))

    for ronde, res in rondes.items():
        if "zin" not in res:
            continue
        O = res["omgeving"]
        w = {"ernstig": len(ernstig)}
        w["gesignaleerd"] = sum(1 for i in ernstig if O.get(i) is not None and len(O[i] or []) > 0 or
                                i in O and any(True for _ in []))
        # gesignaleerd = er is een getoond punt (ook signalering zonder voorstel); uit het ruwe antwoord
        w["gesignaleerd"] = sum(1 for i in ernstig if i in O and O[i] is not None and len(O[i]) > 0)
        w["hersteld_alles_automatisch"] = sum(hersteld(i, O[i] or []) for i in ernstig if i in O)
        eisen, vorige = [], w["hersteld_alles_automatisch"]
        stappen = {}
        for e in WATERVAL:
            eisen.append(e)
            auto = toepassen(O, eisen)
            n = sum(hersteld(i, auto[i]) for i in ernstig if i in O)
            stappen[e] = {"verlies": vorige - n, "over": n}
            vorige = n
        w["stappen"] = stappen
        uitvoer["waterval"][ronde] = w
        alleen = {}
        for e in WATERVAL:
            rest = [x for x in WATERVAL if x != e]
            auto = toepassen(O, rest)
            alleen[e] = sum(hersteld(i, auto[i]) for i in ernstig if i in O)
        uitvoer["alleen_deze_regel_weg"][ronde] = alleen
        # waarom valt een door 'alles automatisch' herstelde ernstige uiting af bij A: eerste eis die faalt
        reden = Counter()
        for i in ernstig:
            if i not in O or not hersteld(i, O[i] or []):
                continue
            if hersteld(i, toepassen(O, WATERVAL)[i]):
                continue
            herst = [x for x in O[i] or [] if x["goed"]]
            for x in herst[:1]:
                for e in WATERVAL:
                    if not EISEN[e](x):
                        reden[e if e != "geen_kritiek" else "kritiek: " + ",".join(x["soort"] or ["?"])] += 1
                        break
        w["reden_afval_eerste_herstellende_voorstel"] = dict(reden)
        if args.details:
            uitvoer["details"][ronde] = {
                str(i): [{k: x[k] for k in ("stuk", "voorstel", "categorie", "soort", "zin_gelijk", "goed", "audio")}
                         for x in (O.get(i) or [])] for i in sorted(ernstig)}

    for rnaam, per in uitvoer["regels"].items():
        print(f"\n== {rnaam}")
        for ronde, t in per.items():
            print(f"  {ronde:11} hersteld {t.get('ernstig_hersteld',0):2}/41 blijft {t['ernstig_blijft']:2} "
                  f"nieuw {t.get('nieuwe_betekenisfout',0)} onterecht veranderd {t.get('correct_ten_onrechte_veranderd',0)} "
                  f"(controle {t.get('controle_gewijzigd',0)}) auto {t.get('voorstellen_auto',0)} juist {t.get('voorstellen_juist_script',0)} "
                  f"| audio: voorstel {t.get('hersteld_audio_voorstel',0)} herkend {t.get('hersteld_audio_herkend',0)} "
                  f"onbekend {t.get('hersteld_audio_onbekend',0)} niet-beluisterd {t.get('hersteld_niet_beluisterd',0)} "
                  f"tegen-audio-toegepast {t.get('toegepast_tegen_audio',0)}")
    print("\nwaterval", json.dumps(uitvoer["waterval"], ensure_ascii=False, indent=1))
    print("\nalleen deze regel weg", json.dumps(uitvoer["alleen_deze_regel_weg"], ensure_ascii=False))
    print("meta", uitvoer["meta"])
    if args.uit:
        if not args.details:
            uitvoer.pop("details")
        args.uit.write_text(json.dumps(uitvoer, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
