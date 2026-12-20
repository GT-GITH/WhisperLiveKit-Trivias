"""Rapport over het contextexperiment: proef (30) + overige uitingen (206) + controleset (40).

Leest alleen bestanden; stelt geen vragen. De categorie per voorstel en de correcties op de strenge
telling staan in context_voorstellen.json (voorlopig ingedeeld door Claude).

    python tests/e2e/context_rapport.py <map proef> <map volledig> --uren 0.4033 [--uit cijfers.json]
"""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

VARIANTEN = ["zin", "omgeving", "volledig", "domein"]
ERNSTIG = {"betekenis", "naam", "getal"}
CATS = ["spelling", "grammatica", "betekenis", "kritiek"]


def sleutel(x):
    return (str(x["id"]), x["stuk"], x["voorstel"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mappen", nargs=2, type=Path)
    ap.add_argument("--uren", type=float, required=True, help="duur van de drie gehoren")
    ap.add_argument("--uit", type=Path)
    args = ap.parse_args()
    vast = json.loads((Path(__file__).parent / "context_voorstellen.json").read_text(encoding="utf-8"))
    cat = {tuple(k.split("|")): c for c, ks in vast["categorie"].items() for k in ks}
    naar_betekenis_juist = {tuple(k.split("|")) for k in vast["naar_betekenis_juist"]}
    nieuw_fout = {tuple(k.split("|")) for k in vast["nieuwe_betekenisfout"]}
    ref, per = {}, defaultdict(list)
    for m in args.mappen:
        ref.update({int(k): v for k, v in json.loads((m / "referentie.json").read_text(encoding="utf-8")).items()})
        for d in json.loads((m / "uitkomst.json").read_text(encoding="utf-8"))["detail"]:
            per[d["id"], d["variant"]].append(d)
    ontbreekt = {sleutel(d) for r in per.values() for d in r if d.get("voorstel")} - set(cat)
    assert not ontbreekt, ontbreekt

    def groepen(i):
        u = ref[i]
        if u.get("soort", "gehoor") != "gehoor":
            return ["controle", "controle " + u["soort"], "controle " + u["taal"]]
        rol = {"employee": "medewerker", "interpreter": "tolk", "foreign_tr": "aanvrager"}[u["kanaal"]]
        return ["alle 236", "proef 30" if i <= 100 else "overige 206", {"nl": "Nederlands", "tr": "Turks"}[u["taal"]], f"{rol} {u['taal']}"]

    def werk(x):  # komt onder ogen van wie alleen betekenis en kritiek nakijkt
        return x["voorstel"] is None or cat[sleutel(x)] in ("betekenis", "kritiek")

    T, ids = defaultdict(Counter), defaultdict(list)
    for i in ref:
        for g in groepen(i):
            ids[g].append(i)
    for v in VARIANTEN:
        for i in ref:
            vst = [x for x in per[i, v] if "stuk" in x]
            ernstig = [x for x in per[i, v] if "afwijking" in x and x["oordeel"] in ERNSTIG]
            fout = sum(sleutel(x) in nieuw_fout for x in vst if x["voorstel"])
            for g in groepen(i):
                t = T[g, v]
                t["uitingen"] += 1
                if ernstig:
                    t["ernstig"] += 1
                    t["ernstig_hersteld"] += all(x["hersteld"] or f"{i}|{v}" in vast["uiting_naar_betekenis_hersteld"] for x in ernstig)
                    t["ernstig_hersteld_streng"] += all(x["hersteld"] for x in ernstig)
                    t["ernstig_in_werkvoorraad"] += any(map(werk, vst))
                else:
                    t["nieuw_ernstig"] += bool(fout)
                t["nieuwe_betekenisfouten"] += fout
                t["zonder_voorstel"] += sum(x["voorstel"] is None for x in vst)
                t["uiting_met_melding"] += bool(vst)
                t["uiting_in_werkvoorraad"] += any(map(werk, vst))
                for x in vst:
                    if x["voorstel"] is None:
                        continue
                    streng = x["uitkomst"].startswith("hersteld")
                    goed = streng or sleutel(x) in naar_betekenis_juist
                    c = cat[sleutel(x)]
                    t["juist_streng"] += streng
                    for k in ["voorstellen", c] + ([f"bk_{x['zekerheid']}"] if werk(x) else []):
                        t[k] += 1
                        t[k + "_juist"] += goed
    for g in ids:
        print("==", g, len(ids[g]))
        for v in VARIANTEN:
            t = T[g, v]
            p = " ".join(f"{c[:4]} {t[c + '_juist']}/{t[c]}" for c in CATS)
            rest = t["ernstig"] - t["ernstig_hersteld"]
            print(f"  {v:9} ernstig {t['ernstig']} hersteld {t['ernstig_hersteld']} (streng {t['ernstig_hersteld_streng']}) rest {rest}"
                  f" nieuw-uiting {t['nieuw_ernstig']} nieuwe-fout {t['nieuwe_betekenisfouten']} eind {rest + t['nieuw_ernstig']}"
                  f" | voorstel {t['voorstellen_juist']}/{t['voorstellen']} (streng {t['juist_streng']}) {p} zonder {t['zonder_voorstel']}"
                  f" | melding {t['uiting_met_melding']} werkvoorraad {t['uiting_in_werkvoorraad']} vangt {t['ernstig_in_werkvoorraad']}")
    print("== per uur (alle 236)")
    for v in VARIANTEN:
        t = T["alle 236", v]
        print(" ", v, {c: round(t[c] / args.uren) for c in CATS + ["voorstellen", "zonder_voorstel", "uiting_in_werkvoorraad"]})
    print("== zekerheid, betekenis + kritiek (juist/totaal)")
    for g in ("alle 236", "controle"):
        for v in VARIANTEN:
            print(" ", g, v, {z: f"{T[g, v][f'bk_{z}_juist']}/{T[g, v][f'bk_{z}']}" for z in ("hoog", "midden", "laag")})
    if args.uit:
        args.uit.write_text(json.dumps({g: {v: dict(T[g, v]) for v in VARIANTEN} for g in ids}, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
