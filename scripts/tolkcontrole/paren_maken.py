"""Maak een set korte testparen (bronbeurt + tolkbeurt) met gecontroleerd aangebrachte tolkfouten.

Bron: FLEURS (google/fleurs, CC-BY 4.0): dezelfde zinnen professioneel vertaald in het Turks en Nederlands,
met uitgeschreven getallen zoals in gesproken taal. Twee à drie opeenvolgende zinnen vormen één beurt.
Elk paar krijgt precies één soort:
  schoon           : tolkbeurt ongewijzigd (elke melding is vals)
  weglating_zin    : één zin uit de tolkbeurt weggelaten
  weglating_bijzin : een deel tussen komma's (minstens 4 woorden) weggelaten
  getal            : één getal in de tolkbeurt vervangen door een ander
Richting tr>nl (vreemdeling spreekt Turks, tolk Nederlands) en nl>tr (hoormedewerker spreekt, tolk Turks).
Deel 'dev' komt uit de FLEURS-train-split (mag op bijgesteld worden), deel 'toets' uit dev+test (blind).

Gebruik: python scripts/tolkcontrole/paren_maken.py [--uit paren_tr.jsonl] [--cache MAP]
De set wordt niet in git gezet: zelfde script = zelfde set (vaste seed).
"""
import argparse
import csv
import json
import os
import random
import re
import urllib.request

URL = "https://huggingface.co/datasets/google/fleurs/resolve/main/data/{taal}/{split}.tsv"
FLEURS = {"tr": "tr_tr", "nl": "nl_nl"}
# Alleen woorden die ondubbelzinnig een getal zijn (Turks 'bir' = ook 'een', 'altı' = ook 'eronder', 'yüz' = ook 'gezicht').
GETALLEN = {"nl": [["twee", "drie", "vier", "vijf", "zes", "zeven", "acht", "negen"],
                   ["tien", "elf", "twaalf", "dertien", "veertien", "vijftien", "zestien", "zeventien", "achttien",
                    "negentien"],
                   ["twintig", "dertig", "veertig", "vijftig", "zestig", "zeventig", "tachtig", "negentig"]],
            "tr": [["iki", "üç", "dört", "beş", "yedi", "sekiz", "dokuz"],
                   ["on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]]}
ROL = {"tr": "vreemdeling", "nl": "hoormedewerker"}


def zinnen(taal, split, cache):
    pad = os.path.join(cache, f"{FLEURS[taal]}_{split}.tsv")
    if not os.path.exists(pad):
        os.makedirs(cache, exist_ok=True)
        urllib.request.urlretrieve(URL.format(taal=FLEURS[taal], split=split), pad)
    out = {}
    for rij in csv.reader(open(pad, encoding="utf-8"), delimiter="\t", quoting=csv.QUOTE_NONE):
        out.setdefault(int(rij[0]), rij[2].strip())
    return out


def groepen(tr, nl, rnd):
    """FLEURS-zinnen met bijna opeenvolgende nummers (zelfde bronartikel) in groepjes van 2-3, zonder overlap."""
    ids = sorted(set(tr) & set(nl))
    out, i = [], 0
    while i < len(ids):
        n = rnd.choice([2, 3])
        g = ids[i:i + n]
        if len(g) >= 2 and g[-1] - g[0] <= len(g) + 1:
            out.append(g)
            i += len(g)
        else:
            i += 1
    return out


def weglating_zin(zin, taal, rnd):
    k = rnd.randrange(len(zin))
    return zin[:k] + zin[k + 1:], f"zin weggelaten: {zin[k]}"


def weglating_bijzin(zin, taal, rnd):
    opties = []
    for k, z in enumerate(zin):
        for m in re.finditer(r",[^,.!?]+(?=[,.!?])", z):
            if len(m.group().split()) >= 4:
                opties.append((k, m))
    if not opties:
        return None
    k, m = rnd.choice(opties)
    z = zin[k]
    nieuw = z[:m.start()] + z[m.end():]
    return zin[:k] + [re.sub(r",\s*([.!?])$", r"\1", nieuw)] + zin[k + 1:], f"weggelaten: {m.group()[1:].strip()}"


def getal(zin, taal, rnd):
    opties = []
    for k, z in enumerate(zin):
        for m in re.finditer(r"\b\w+\b", z):
            w = m.group()
            if w.isdigit():
                opties.append((k, m, str(int(w) + rnd.choice([-3, -2, -1, 1, 2, 3])) if len(w) == 4
                               else str(int(w) * 2 + 1)))
            for reeks in GETALLEN[taal]:
                if w.lower() in reeks:
                    ander = rnd.choice([x for x in reeks if x != w.lower()])
                    opties.append((k, m, ander.capitalize() if w[0].isupper() else ander))
    if not opties:
        return None
    k, m, nieuw = rnd.choice(opties)
    z = zin[k]
    return zin[:k] + [z[:m.start()] + nieuw + z[m.end():]] + zin[k + 1:], f"getal {m.group()} -> {nieuw}"


SOORTEN = {"weglating_zin": weglating_zin, "weglating_bijzin": weglating_bijzin, "getal": getal}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uit", default="paren_tr.jsonl")
    ap.add_argument("--cache", default=".")
    a = ap.parse_args()
    rnd = random.Random(20261210)
    paren = []
    for deel, splits in (("dev", ("train",)), ("toets", ("dev", "test"))):
        tr, nl = {}, {}
        for split in splits:
            tr |= zinnen("tr", split, a.cache)
            nl |= zinnen("nl", split, a.cache)
        tel = {}
        for g in groepen(tr, nl, rnd):
            richting = rnd.choice(["tr>nl", "nl>tr"])
            bron, doel = richting.split(">")
            bz, dz = [{"tr": tr, "nl": nl}[bron][i] for i in g], [{"tr": tr, "nl": nl}[doel][i] for i in g]
            # Kies de soort waarvan deze richting er nog het minst heeft en die bij dit paar kan.
            kans = {"schoon": (dz, "")}
            for s, fn in SOORTEN.items():
                r = fn(dz, doel, random.Random(rnd.random()))
                if r:
                    kans[s] = r
            s = min(kans, key=lambda x: (tel.get((richting, x), 0), rnd.random()))
            tel[(richting, s)] = tel.get((richting, s), 0) + 1
            tolk, wijziging = kans[s]
            paren.append({"id": f"{deel}-{g[0]}", "deel": deel, "richting": richting, "soort": s,
                          "bron": {"lang": bron, "role": ROL[bron], "text": " ".join(bz)},
                          "tolk": {"lang": doel, "text": " ".join(tolk)}, "wijziging": wijziging})
        print(deel, len([p for p in paren if p["deel"] == deel]), dict(sorted(tel.items())))
    with open(a.uit, "w", encoding="utf-8") as f:
        for p in paren:
            f.write(json.dumps(p, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
