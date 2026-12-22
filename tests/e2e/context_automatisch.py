"""Welke contextvoorstellen zouden automatisch toegepast kunnen worden? Herrekening op bestaande antwoorden
(Gemma 4 31B nadenken r1-r3, Claude r1; varianten 'zin' en 'omgeving'). Geen modelaanroepen.

    python tests/e2e/context_automatisch.py --uit docs/reviews/nulmeting-2026-12-20/automatisch-cijfers.json

Zelfde referentie, oordelen en telregels als context_fase0.py. Per kandidaatregel voor categorie A
(automatisch toepassen) per ronde: hoeveel voorstellen automatisch, hoeveel juist, nieuwe betekenisfouten
(waarvan gevoelig), ernstige uitingen die door A alleen al hersteld zijn, onterechte wijzigingen in de
controleset (onverwachte/tegenstrijdige uitspraken die juist moeten blijven), resterende aandachtspunten.
Vergelijkt: ASR (niets), volledig automatisch (elk voorstel), en selectieve regels.

Alleen-lezen op de gitignored resultaten in tests/e2e/results; de uitvoer bevat alleen tellingen.
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))
from context_classificatie import deel_in, indeling  # noqa: E402
from context_experiment import antwoord_json, foutplekken, meet  # noqa: E402
from context_fase0 import DELEN, GEVOELIG, RONDES, laad  # noqa: E402
from context_vergelijk import ERNSTIG, zet_in  # noqa: E402

sys.path.insert(0, str(HIER.parents[1]))
import importlib.util  # noqa: E402
import types  # noqa: E402

_pkg = types.ModuleType("whisperlivekit")
_pkg.__path__ = [str(HIER.parents[1] / "whisperlivekit")]
sys.modules.setdefault("whisperlivekit", _pkg)
_spec = importlib.util.spec_from_file_location("whisperlivekit.tekstvorm", HIER.parents[1] / "whisperlivekit" / "tekstvorm.py")
TV = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(TV)

# Voorlopige risicowoorden (opdracht 2026-12-22 §2): juridische begrippen, nationaliteit, etniciteit, religie,
# groepsidentiteit, ja/nee. Alleen nl/tr; stammen (voorvoegsel). Nog te controleren; zie het voorstel.
RISICO = {
    "nl": ("ja", "nee", "asiel", "vlucht", "vervolg", "gevangen", "arrest", "politie", "leger", "dienstplicht",
           "deserte", "marteling", "gemarteld", "verkracht", "bedreig", "gedood", "vermoord", "paspoort", "visum",
           "smokkel", "moslim", "christen", "jezide", "alevi", "soenn", "sjiiet", "koerd", "turk", "arab", "syri",
           "iran", "irak", "afghan", "eritre", "religie", "geloof", "bekeerd", "homo", "lesb", "partij", "lid"),
    "tr": ("evet", "hayır", "iltica", "sığınma", "polis", "asker", "gözaltı", "tutuklan", "hapis", "işkence",
           "tecavüz", "tehdit", "öldür", "pasaport", "vize", "kaçakçı", "müslüman", "hristiyan", "ezidi", "alevi",
           "sünni", "şii", "kürt", "türk", "arap", "suriye", "iran", "irak", "afgan", "eritre", "din", "inanç",
           "parti", "üye"),
}


def risicowoord(stuk, voorstel, taal):
    w = [TV.woord(x) for x in (f"{stuk} {voorstel or ''}").split()]
    return any(x.startswith(r) for x in w if x for r in RISICO.get(taal, ()))


def gelijkenis(a, b):
    a, b = " ".join(TV.woord(x) for x in a.split()), " ".join(TV.woord(x) for x in (b or "").split())
    return SequenceMatcher(None, a, b).ratio()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uit", type=Path)
    ap.add_argument("--details", action="store_true", help="ook voorbeelden met tekst (niet in Git zetten)")
    args = ap.parse_args()
    ref, vast, cat, basis, techn, gehoord = laad()
    ok = {tuple(k.split("|")) for k in vast["naar_betekenis_juist"]}
    fout_nieuw = {tuple(k.split("|")) for k in vast["nieuwe_betekenisfout"]}
    soort_ont = {tuple(k.split("|")): s for s, ks in vast.get("soort_onterecht", {}).items() for k in ks}
    hersteld_door = set(vast["uiting_hersteld_door"])
    gehoor = [i for i in ref if ref[i].get("soort", "gehoor") == "gehoor"]
    controle = [i for i in ref if ref[i].get("soort", "gehoor") != "gehoor"]
    ernstig = {i for i in gehoor if any(a["oordeel"] in ERNSTIG for a in basis[i])}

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
            x = {"stuk": m["stuk"], "voorstel": v, "z": m.get("zekerheid"), **ind, "goed": False, "fout": False,
                 "na": None, "soort_ont": soort_ont.get(s), "s": s}
            if na is not None and ind["categorie"] != "notatie":
                x["na"] = " ".join(na.split())
                n_, voor = foutplekken(meet(u["ref"], na, u["taal"])), foutplekken(basis[i])
                x["goed"] = s in ok or (bool(voor - n_) and not n_ - voor and s not in fout_nieuw)
                x["fout"] = s in fout_nieuw
                x["gel"] = gelijkenis(m["stuk"], v)
                x["woorden"] = max(len(m["stuk"].split()), len(v.split()))
                x["risico"] = risicowoord(m["stuk"], v, u["taal"])
                x["audio"] = gehoord.get((i, x["na"]))
            uit.append(x)
        return uit

    def hersteld(i, ms):
        over = meet(ref[i]["ref"], zet_in(ref[i]["herkend"], ms), ref[i]["taal"])
        erg = {p for a in basis[i] if a["oordeel"] in ERNSTIG for p in (a["ref_i"] or [("extra", a["werd"])])}
        streng = not {p for a in over for p in (a["ref_i"] or [("extra", a["werd"])])} & erg
        return streng or any(f"{i}|{x['stuk']}|{x['voorstel']}" in hersteld_door for x in ms)

    def laad_ronde(pad):
        antw = defaultdict(dict)
        for a in map(json.loads, pad.read_text(encoding="utf-8").splitlines()):
            antw[a["variant"]][a["id"]] = a
        return {v: {i: (None if a.get("einde", "stop") != "stop" else lees(i, a["antwoord"])) for i, a in d.items()}
                for v, d in antw.items()}

    rondes = {n: laad_ronde(p) for n, p in RONDES.items() if n in ("gemma31-r1", "gemma31-r2", "gemma31-r3", "claude-r1")}
    # stabiliteit: dezelfde tekst-na-voorstel in alle drie Gemma-rondes (variant omgeving)
    stabiel = defaultdict(int)
    for n in ("gemma31-r1", "gemma31-r2", "gemma31-r3"):
        for i, ms in rondes[n]["omgeving"].items():
            for na in {x["na"] for x in (ms or []) if x["na"]}:
                stabiel[(i, na)] += 1

    def kandidaat(x):
        return x["na"] is not None and x["toon"]

    REGELS = {
        "volledig automatisch (elk voorstel)": lambda x, zin, i: True,
        "betekenis (geen kritiek/naam)": lambda x, zin, i: x["categorie"] == "betekenis",
        "betekenis + zin=omgeving": lambda x, zin, i: x["categorie"] == "betekenis" and x["na"] in zin,
        "betekenis + zin=omgeving + geen risicowoord": lambda x, zin, i:
            x["categorie"] == "betekenis" and x["na"] in zin and not x["risico"],
        "A: betekenis + zin=omgeving + geen risicowoord + 1 woord + gelijkenis>=0,5": lambda x, zin, i:
            x["categorie"] == "betekenis" and x["na"] in zin and not x["risico"] and x["woorden"] == 1 and x["gel"] >= 0.5,
        "A + model 'hoog'": lambda x, zin, i:
            x["categorie"] == "betekenis" and x["na"] in zin and not x["risico"] and x["woorden"] == 1
            and x["gel"] >= 0.5 and x["z"] == "hoog",
        "A + stabiel in 3 rondes (ter info; kost 3 vragen)": lambda x, zin, i:
            x["categorie"] == "betekenis" and x["na"] in zin and not x["risico"] and x["woorden"] == 1
            and x["gel"] >= 0.5 and stabiel[(i, x["na"])] == 3,
    }

    uitvoer = {"meta": {"uitingen_gehoor": len(gehoor), "ernstig": len(ernstig), "controle": len(controle),
                        "risicolijst": "voorlopig, nl/tr, in dit script"}, "regels": {}, "voorbeelden": {}}
    for rnaam, regel in REGELS.items():
        uitvoer["regels"][rnaam] = {}
        for ronde, res in rondes.items():
            O, Z = res["omgeving"], res.get("zin", {})
            rij = {}
            for deel, kies in DELEN.items():
                t = Counter()
                for i in gehoor:
                    if not kies(ref[i]) or i not in O:
                        continue
                    ms = O[i] or []
                    zin = {z["na"] for z in (Z.get(i) or []) if z["na"]}
                    auto = [x for x in ms if kandidaat(x) and regel(x, zin, i)]
                    rest = [x for x in ms if x["toon"] and x not in auto]
                    t["uitingen"] += 1
                    t["auto"] += len(auto)
                    t["auto_juist"] += sum(x["goed"] for x in auto)
                    t["auto_nieuwe_fout"] += sum(x["fout"] for x in auto)
                    t["auto_nieuwe_fout_gevoelig"] += sum(x["fout"] and (x["soort_ont"] or "") in GEVOELIG for x in auto)
                    t["auto_zonder_effect"] += sum(not x["goed"] and not x["fout"] for x in auto)
                    t["auto_in_correcte_uiting"] += sum(i not in ernstig and not x["goed"] for x in auto)
                    t["aandachtspunten_over"] += bool(rest) or techn[i]
                    t["aandachtspunten_context_over"] += bool(rest)
                    t["handelingen_bespaard"] += len(auto)
                    for x in auto:
                        if x["audio"]:
                            t[f"turks_gehoord_{x['audio']}"] += 1
                            if x["audio"] == "herkend" and deel == "alles" and ronde.startswith("gemma"):
                                uitvoer.setdefault("audio_bevestigt_asr", {}).setdefault(rnaam, []).append(
                                    {"ronde": ronde, "id": i, "stuk": x["stuk"], "voorstel": x["voorstel"]})
                    if i in ernstig:
                        t["ernstig"] += 1
                        t["ernstig_hersteld_door_auto"] += bool(auto) and hersteld(i, auto)
                rij[deel] = dict(t)
            c = Counter()
            for i in controle:
                if i not in O:
                    continue
                zin = {z["na"] for z in (Z.get(i) or []) if z["na"]}
                auto = [x for x in (O[i] or []) if kandidaat(x) and regel(x, zin, i)]
                c["uitingen"] += 1
                c["onterecht_gewijzigd"] += bool(auto)
                c["onterecht_gevoelig"] += sum((x["soort_ont"] or "") in GEVOELIG for x in auto)
                if ronde.startswith("gemma"):
                    for x in auto:
                        uitvoer.setdefault("controle_gewijzigd", {}).setdefault(rnaam, []).append(
                            {"ronde": ronde, "id": i, "soort": ref[i]["soort"], "stuk": x["stuk"], "voorstel": x["voorstel"]})
            rij["controle"] = dict(c)
            uitvoer["regels"][rnaam][ronde] = rij
            if rnaam.startswith("A: ") and ronde.startswith("gemma"):
                uitvoer["voorbeelden"].setdefault(ronde, [])
                for i in gehoor:
                    zin = {z["na"] for z in (Z.get(i) or []) if z["na"]}
                    for x in (O.get(i) or []):
                        if kandidaat(x) and regel(x, zin, i):
                            uitvoer["voorbeelden"][ronde].append(
                                {"id": i, "taal": ref[i]["taal"], "stuk": x["stuk"], "voorstel": x["voorstel"],
                                 "juist": x["goed"], "nieuwe_fout": x["fout"], "gel": round(x["gel"], 2)})
    print(f"ernstig {len(ernstig)}, gehoor {len(gehoor)}, controle {len(controle)}")
    for rnaam, per in uitvoer["regels"].items():
        print(f"\n== {rnaam}")
        for ronde, rij in per.items():
            a, c = Counter(rij["alles"]), Counter(rij["controle"])
            print(f"  {ronde:11} auto {a['auto']:3} juist {a['auto_juist']:3} nieuwe fout {a['auto_nieuwe_fout']} "
                  f"(gevoelig {a['auto_nieuwe_fout_gevoelig']}) zonder effect {a['auto_zonder_effect']:2} "
                  f"ernstig hersteld {a['ernstig_hersteld_door_auto']}/{a['ernstig']} punten over {a['aandachtspunten_over']} "
                  f"(context {a['aandachtspunten_context_over']}) controle gewijzigd {c['onterecht_gewijzigd']}/{c['uitingen']} "
                  f"turks: herkend {a['turks_gehoord_herkend']} voorstel {a['turks_gehoord_voorstel']}")
    if args.uit:  # alleen tellingen; voorbeelden (tekst uit de testset) alleen met --details, buiten Git houden
        if not args.details:
            for k in ("voorbeelden", "controle_gewijzigd", "audio_bevestigt_asr"):
                uitvoer.pop(k, None)
        args.uit.write_text(json.dumps(uitvoer, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
