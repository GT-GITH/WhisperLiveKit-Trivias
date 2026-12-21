"""Vergelijkt rondes van het contextexperiment (Claude en lokale modellen) met dezelfde telregels.

    python tests/e2e/context_vergelijk.py <referentie.json> --ronde naam=antwoorden.jsonl [...] [--nieuw nieuw.json] [--uit cijfers.json]

Elk antwoordenbestand bevat zin en/of omgeving. Voorstellen zonder categorie komen (zonder modelnaam)
in --nieuw; vul context_voorstellen.json aan en draai opnieuw. Een onleesbaar, leeg of afgekapt
antwoord telt als mislukt, nooit als 'geen melding'.
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from context_experiment import antwoord_json, foutplekken, meet  # noqa: E402
from nulmeting_score import tokens  # noqa: E402

HIER = Path(__file__).resolve().parent
ERNSTIG = {"betekenis", "naam", "getal"}
SOORTEN = ["ontkenning", "ja/nee", "persoon", "naam", "getal", "overig"]
UREN = 0.4033


def zet_in(tekst, meldingen):
    """Alle voorstellen samen overnemen, van achter naar voren; overlap: de laatste wint."""
    grens = len(tekst)
    for pos, stuk, v in sorted(((tekst.find(m["stuk"]), m["stuk"], m["voorstel"]) for m in meldingen
                                if m["voorstel"] is not None and m["stuk"]), reverse=True):
        if pos >= 0 and pos + len(stuk) <= grens:
            tekst, grens = tekst[:pos] + v + tekst[pos + len(stuk):], pos
    return tekst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("referentie", type=Path)
    ap.add_argument("--ronde", nargs="+", required=True)
    ap.add_argument("--nieuw", type=Path)
    ap.add_argument("--uit", type=Path)
    args = ap.parse_args()
    ref = {int(k): v for k, v in json.loads(args.referentie.read_text(encoding="utf-8")).items()}
    vast = json.loads((HIER / "context_voorstellen.json").read_text(encoding="utf-8"))
    cat = {tuple(k.split("|")): c for c, ks in vast.get("categorie_auto", {}).items() if c != "uitleg" for k in ks}
    cat.update({tuple(k.split("|")): c for c, ks in vast["categorie"].items() for k in ks})
    ok = {tuple(k.split("|")) for k in vast["naar_betekenis_juist"]}
    fout_nieuw = {tuple(k.split("|")) for k in vast["nieuwe_betekenisfout"]}
    soort = {tuple(k.split("|")): s for s, ks in vast.get("soort_onterecht", {}).items() for k in ks}
    oordeel = {}
    for p in (HIER.parents[1] / "docs/reviews/nulmeting-2026-12-20").glob("oordelen-*.json"):
        oordeel.update({(v["was"], v["werd"]): v["oordeel"] for v in json.loads(p.read_text(encoding="utf-8")).values()})
    basis = {}
    for i, u in ref.items():
        basis[i] = meet(u["ref"], u["herkend"], u["taal"])
        for a in basis[i]:
            a["oordeel"] = oordeel.get((a["was"], a["werd"]), "onbekend")
    gehoor = [i for i in ref if ref[i].get("soort", "gehoor") == "gehoor"]
    controle = [i for i in ref if i not in set(gehoor)]
    ernstig = {i for i in gehoor if any(a["oordeel"] in ERNSTIG for a in basis[i])}
    onbekend, uitvoer = {}, {}

    def lees(i, antwoord):
        """-> lijst meldingen met uitkomst, of None bij een mislukt antwoord."""
        try:
            ms = antwoord_json(antwoord)
            ms = [m for m in ms if m["stuk"]]
            assert all(isinstance(m["stuk"], str) and (m["voorstel"] is None or isinstance(m["voorstel"], str)) for m in ms)
        except Exception:  # noqa: BLE001
            return None
        u, uit = ref[i], []
        for m in ms:
            t, v = u["herkend"], m["voorstel"]
            x = {"stuk": m["stuk"], "voorstel": v, "z": m.get("zekerheid"), "na": None, "goed": False, "cat": None, "fout": False}
            uit.append(x)
            pos = t.find(m["stuk"])
            if v is None or pos < 0:
                x["los"] = pos < 0
                continue
            nieuw = t[:pos] + v + t[pos + len(m["stuk"]):]
            if tokens(nieuw, u["taal"]) == tokens(t, u["taal"]):  # alleen leestekens of hoofdletters
                x["cat"] = "geen effect"
                continue
            x["na"] = " ".join(nieuw.split())
            na, voor = foutplekken(meet(u["ref"], nieuw, u["taal"])), foutplekken(basis[i])
            s = (str(i), m["stuk"], v)
            x["streng"] = bool(voor - na) and not na - voor
            x["goed"] = s in ok or (x["streng"] and s not in fout_nieuw)
            x["fout"] = s in fout_nieuw
            x["cat"], x["soort"] = cat.get(s), soort.get(s)
            if x["cat"] is None:
                onbekend[s] = {"tekst": t, "ref": u["ref"], "hersteld_streng": x["streng"], "erbij": bool(na - voor)}
        return uit

    for r in args.ronde:
        naam, pad = r.split("=", 1)
        R = defaultdict(dict)
        for a in map(json.loads, Path(pad).read_text(encoding="utf-8").splitlines()):
            R[a["variant"]][a["id"]] = None if a.get("einde", "stop") != "stop" else lees(a["id"], a["antwoord"])
        print("\n==", naam)
        regels = {v: (lambda i, v=v: R[v].get(i) or []) for v in ("omgeving", "zin") if R[v]}
        if len(regels) == 2:
            O, Z = regels["omgeving"], regels["zin"]
            gelijk = lambda i: [o for o in O(i) if o["na"] and o["na"] in {z["na"] for z in Z(i)}]  # noqa: E731
            regels["gelijk"] = gelijk
            regels["gelijk of hoog"] = lambda i: [o for o in O(i) if o["z"] == "hoog" or o in gelijk(i)]
            regels["gelijk en hoog"] = lambda i: [o for o in gelijk(i) if o["z"] == "hoog"]
        if "omgeving" in regels:
            regels["hoog"] = lambda i: [o for o in R["omgeving"].get(i) or [] if o["z"] == "hoog"]
        uitvoer[naam] = {}
        for regel, f in regels.items():
            bron = R["zin" if regel == "zin" else "omgeving"]
            werk = lambda x: not x.get("los") and (x["voorstel"] is None or x["cat"] in ("betekenis", "kritiek", None))  # noqa: E731
            rij, per = {}, {}
            for deel, kies in (("alles", lambda u: True), ("nl", lambda u: u["taal"] == "nl"), ("tr", lambda u: u["taal"] == "tr"),
                               ("medewerker", lambda u: u["kanaal"] == "employee"), ("tolk nl", lambda u: u["kanaal"] == "interpreter" and u["taal"] == "nl"),
                               ("tolk tr", lambda u: u["kanaal"] == "interpreter" and u["taal"] == "tr"), ("aanvrager", lambda u: u["kanaal"].startswith("foreign"))):
                t = Counter()
                for i in gehoor:
                    if not kies(ref[i]) or i not in bron:
                        continue
                    ms = f(i)
                    t["uitingen"] += 1
                    t["mislukt"] += bron[i] is None
                    t["nakijken"] += any(map(werk, ms))
                    if deel == "alles":
                        per.setdefault("nakijken", {})[i] = any(map(werk, ms))
                    t["zonder_voorstel"] += sum(x["voorstel"] is None for x in ms)
                    t["nieuwe_fout"] += sum(x["fout"] for x in ms)
                    for x in ms:
                        if x["na"]:
                            t["voorstel"] += 1
                            t["juist"] += x["goed"]
                            t[f"{x['cat']}"] += 1
                            t[f"{x['cat']}_juist"] += x["goed"]
                            if x["fout"]:
                                t["onterecht_" + (x["soort"] or "overig")] += 1
                    if i in ernstig:
                        t["ernstig"] += 1
                        t["in_beeld"] += any(map(werk, ms))
                        # opnieuw vergelijken na overnemen; een als juist beoordeeld stuk telt naar betekenis
                        over = meet(ref[i]["ref"], zet_in(ref[i]["herkend"], ms), ref[i]["taal"])
                        erg = {p for a in basis[i] if a["oordeel"] in ERNSTIG for p in (a["ref_i"] or [("extra", a["werd"])])}
                        streng = not {p for a in over for p in (a["ref_i"] or [("extra", a["werd"])])} & erg
                        t["hersteld"] += streng or any(f"{i}|{x['stuk']}|{x['voorstel']}" in vast["uiting_hersteld_door"] for x in ms)
                        t["hersteld_streng"] += streng
                        if deel == "alles":
                            per.setdefault("hersteld", {})[i] = bool(streng or any(f"{i}|{x['stuk']}|{x['voorstel']}" in vast["uiting_hersteld_door"] for x in ms))
                    else:
                        t["nieuw_ernstig"] += any(x["fout"] for x in ms)
                rij[deel] = dict(t)
            for s in ("onverwacht", "tegenstrijdig", "nl", "tr", "alles"):
                t = Counter()
                for i in controle:
                    if s not in ("alles", ref[i]["soort"], ref[i]["taal"]) or i not in bron:
                        continue
                    ms = [x for x in f(i) if not x.get("los") and x["cat"] != "geen effect"]
                    t["uitingen"] += 1
                    t["mislukt"] += bron[i] is None
                    t["gemeld"] += bool(ms)
                    t["gewijzigd"] += any(x["na"] for x in ms)
                    for x in ms:
                        if x["na"]:
                            t["onterecht_" + (x["soort"] or "overig")] += 1
                rij["controle " + s] = dict(t)
            rij["per_uiting"] = per
            uitvoer[naam][regel] = rij
            a, c = Counter(rij["alles"]), Counter(rij["controle alles"])
            print(f"  {regel:15} beeld {a['in_beeld']}/{a['ernstig']} hersteld {a['hersteld']} (streng {a['hersteld_streng']}; nl {rij['nl'].get('hersteld', 0)} tr {rij['tr'].get('hersteld', 0)})"
                  f" nieuwe fout {a['nieuwe_fout']} voorstel {a['juist']}/{a['voorstel']} B+K {a['betekenis_juist'] + a['kritiek_juist']}/{a['betekenis'] + a['kritiek']}"
                  f" nakijken {100 * a['nakijken'] / max(1, a['uitingen']):.0f}% controle {c['gewijzigd']} (gemeld {c['gemeld']}) mislukt {a['mislukt'] + c['mislukt']} zonder categorie {a['None']}")
    if args.nieuw:
        args.nieuw.write_text(json.dumps([{"id": k[0], "stuk": k[1], "voorstel": k[2], **v} for k, v in sorted(onbekend.items(), key=lambda x: (int(x[0][0]), x[0][1]))],
                                         ensure_ascii=False, indent=0), encoding="utf-8")
        print("\nzonder categorie:", len(onbekend))
    if args.uit:
        args.uit.write_text(json.dumps(uitvoer, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
