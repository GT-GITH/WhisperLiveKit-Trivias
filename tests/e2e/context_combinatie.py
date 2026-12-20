"""Aanvullende analyse: wat levert overeenstemming tussen 'zin' en 'omgeving' op? Geen modelaanroepen.

Twee voorstellen zijn gelijk als ze dezelfde tekst opleveren (takip->terk = takip ettiniz->terk ettiniz).

    python tests/e2e/context_combinatie.py <map proef> <map volledig> [--uit cijfers.json]
"""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

ERNSTIG = {"betekenis", "naam", "getal"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mappen", nargs=2, type=Path)
    ap.add_argument("--uit", type=Path)
    args = ap.parse_args()
    vast = json.loads((Path(__file__).parent / "context_voorstellen.json").read_text(encoding="utf-8"))
    cat = {tuple(k.split("|")): c for c, ks in vast["categorie"].items() for k in ks}
    ok = {tuple(k.split("|")) for k in vast["naar_betekenis_juist"]}
    ref, per = {}, defaultdict(list)
    for m in args.mappen:
        ref.update({int(k): v for k, v in json.loads((m / "referentie.json").read_text(encoding="utf-8")).items()})
        for d in json.loads((m / "uitkomst.json").read_text(encoding="utf-8"))["detail"]:
            per[d["id"], d["variant"]].append(d)

    def meldingen(i, v):
        uit = []
        for x in per[i, v]:
            if "stuk" not in x:
                continue
            s, t = (str(i), x["stuk"], x["voorstel"]), ref[i]["herkend"]
            uit.append({"s": s, "na": x["voorstel"] is not None and " ".join(t.replace(x["stuk"], x["voorstel"], 1).split()),
                        "bk": x["voorstel"] is None or cat[s] in ("betekenis", "kritiek"), "z": x["zekerheid"],
                        "goed": x["voorstel"] is not None and (x["uitkomst"].startswith("hersteld") or s in ok)})
        return uit

    ernstig = {i for i in ref if any("afwijking" in x and x["oordeel"] in ERNSTIG for x in per[i, "zin"])}
    gehoor = [i for i in ref if ref[i].get("soort", "gehoor") == "gehoor"]
    controle = [i for i in ref if i not in gehoor]
    Z, O = ({i: meldingen(i, v) for i in ref} for v in ("zin", "omgeving"))
    gelijk = {i: [o for o in O[i] if o["na"] and o["na"] in {z["na"] for z in Z[i]}] for i in ref}
    t = Counter()
    for i in gehoor:
        t["zin"] += sum(bool(z["na"]) for z in Z[i])
        t["omgeving"] += sum(bool(o["na"]) for o in O[i])
        t["gelijk"] += len(gelijk[i])
        t["gelijk_juist"] += sum(o["goed"] for o in gelijk[i])
        t["gelijk_bk"] += sum(o["bk"] for o in gelijk[i])
        t["gelijk_bk_juist"] += sum(o["bk"] and o["goed"] for o in gelijk[i])
    print(dict(t))
    regels = {
        "alleen zin": lambda i: Z[i],
        "alleen omgeving": lambda i: O[i],
        "gelijk in beide": lambda i: gelijk[i],
        "omgeving + hoog": lambda i: [o for o in O[i] if o["z"] == "hoog"],
        "gelijk EN hoog (omgeving)": lambda i: [o for o in gelijk[i] if o["z"] == "hoog"],
        "gelijk OF hoog (omgeving)": lambda i: [o for o in O[i] if o in gelijk[i] or o["z"] == "hoog"],
        "een van beide": lambda i: O[i] + [z for z in Z[i] if z["na"] not in {o["na"] for o in O[i]}],
    }
    uit = {}
    for naam, f in regels.items():
        m = {i: [x for x in f(i) if x["bk"]] for i in ref}
        raak = {i for i in ernstig if m[i]}
        fout = sorted(i for i in controle if any(x["na"] for x in m[i]))
        vst = [x for i in gehoor for x in m[i] if x["na"]]
        uit[naam] = {"uitingen_na_te_kijken": sum(bool(m[i]) for i in gehoor), "ernstig_geraakt": len(raak), "ernstig_buiten_beeld": len(ernstig - raak),
                     "ernstig_met_juist_voorstel": sum(any(x["goed"] for x in m[i]) for i in ernstig),
                     "voorstellen": len(vst), "juist": sum(x["goed"] for x in vst), "controle_gewijzigd": len(fout), "controle_gemeld": sum(bool(m[i]) for i in controle)}
        print(f"{naam:28}", uit[naam])
        print("      buiten beeld:", [(i, [x["s"][1:] for x in O[i]][:2]) for i in sorted(ernstig - raak)], "controle:", fout)
    if args.uit:
        args.uit.write_text(json.dumps({"overlap": t, "regels": uit}, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
