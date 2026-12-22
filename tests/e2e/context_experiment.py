"""Offline experiment: kan een taalmodel uit de context afleiden welk woord verkeerd herkend is?

Werkt alleen op de uitkomst van de nulmeting (verzonnen gehoren) en raakt de applicatie niet.
Elke beoordeling is een losse `claude -p`-sessie in een lege map: zonder tools, instellingen,
geheugen, projectbestanden of referentietekst. Het model ziet alleen herkende tekst van ÉÉN kanaal;
spreker en tolk staan dus nooit in elkaars context.

    python tests/e2e/context_experiment.py kies    <analyse.json> <map> --aantal 30
    python tests/e2e/context_experiment.py rest    <analyse.json> <map> --proef <map van kies>   (overige uitingen + controleset)
    python tests/e2e/context_experiment.py domein  <map>
    python tests/e2e/context_experiment.py draai   <map> [--max N]
    python tests/e2e/context_experiment.py reken   <map> --oordelen a.json b.json

Varianten: zin | omgeving (3 beurten ervoor en erna) | volledig (hele kanaal) | domein (omgeving +
domeinkennis). Volledig en domein worden allebei met omgeving vergeleken: zo is elke toevoeging apart te meten.
"""

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nulmeting_score import ERNST, analyseer, deel, tokens  # noqa: E402

MODEL, EFFORT = "claude-opus-5-5", "medium"
VARIANTEN = ("zin", "omgeving", "volledig", "domein")
GEHOREN = ("gehoor_tr_alevitisch", "gehoor_tr_dienstweigeraar", "gehoor_tr_ontslagen_leraar")
TAAL = {"nl": "Nederlands", "tr": "Turks"}

SYSTEEM = """Je controleert een automatisch gemaakt transcript van een gesprek. De spraakherkenning kan woorden verkeerd hebben verstaan. Dat gebeurt ook als het herkende woord bestaat en op zichzelf aannemelijk klinkt. Doe wat een aandachtige luisteraar doet: leid uit grammatica, zinsbouw en beschikbare context af of een woord waarschijnlijk anders bedoeld was.

Regels:
- Beoordeel alleen de TE BEOORDELEN TEKST, niet de context.
- Meld alleen een stuk waarvan je denkt dat het verkeerd verstaan is. Veel teksten zijn helemaal goed; meld dan niets.
- Meld geen verschil in spelling, hoofdletters, leestekens of notatie van getallen, en geen stijl. Iemand mag onhandig, onlogisch of onvolledig praten.
- Vertaal niets. Een voorstel staat in de taal van de tekst.
- Weet je dat er iets niet klopt maar niet wat het moet zijn, geef dan voorstel null.

Antwoord met alleen JSON, zonder uitleg eromheen:
{"meldingen":[{"stuk":"<letterlijk uit de tekst, zo kort mogelijk>","voorstel":"<vervanging voor precies dat stuk, of null>","zekerheid":"hoog|midden|laag"}]}
Geen meldingen: {"meldingen":[]}"""

DOMEIN_VRAAG = """Stel een beknopte naslaglijst op (maximaal 700 woorden) voor iemand die transcripten controleert van Nederlandse asielgehoren met Turkssprekende aanvragers. Alleen algemene kennis: gangbare begrippen en instanties in de procedure, Turkse termen over politie, justitie, dienstplicht, politieke en religieuze groeperingen en vervolging, alle Turkse provincies, en plaatsen en landen op gangbare reisroutes. Geef Turkse termen met korte Nederlandse betekenis. Geen voorbeelden van herkenningsfouten. Alleen de lijst."""


def vraag(systeem, tekst, model=MODEL):
    """Eén losse sessie. -> (antwoord, verbruik)"""
    # niets erven van de sessie die dit script start (instellingen, identiteit)
    schoon = {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLAUDE", "ANTHROPIC"))}
    with tempfile.TemporaryDirectory(prefix="ctx_") as leeg, tempfile.TemporaryDirectory(prefix="ctxs_") as los:
        # als bestand: via claude.cmd breekt Windows een argument af bij de eerste regelovergang
        (Path(los) / "s.txt").write_text(systeem, encoding="utf-8")
        p = subprocess.run([shutil.which("claude"), "-p", "--model", model, "--effort", EFFORT, "--tools", "", "--setting-sources", "",
                            "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
                            "--system-prompt-file", str(Path(los) / "s.txt"), "--output-format", "json"],
                           input=tekst, capture_output=True, text=True, encoding="utf-8", cwd=leeg, timeout=300, env=schoon)
    uit = json.loads(p.stdout)
    if uit.get("is_error"):
        raise RuntimeError(uit.get("result"))
    return uit["result"], {"sessie": uit["session_id"], "usage": uit["usage"], "per_model": uit.get("modelUsage"),
                           "kosten_usd": uit["total_cost_usd"], "ms": uit["duration_ms"]}


def kies(args):
    data = json.loads(args.analyse.read_text(encoding="utf-8"))
    alles = [u for u in data["uitingen"] if u["set"].split(":")[1] in GEHOREN and u["herkend"]]
    for u in alles:
        u["groep"] = (u["kanaal"].split("_")[0], u["taal"])
    rng = random.Random(args.zaad)
    gekozen = []
    groepen = sorted({u["groep"] for u in alles})
    for fout in (True, False):  # helft met, helft zonder afwijking; gelijk verdeeld over kanaal + taal
        potten = {g: rng.sample(x, len(x)) for g in groepen for x in [[u for u in alles if u["groep"] == g and bool(u["afw"]) == fout]]}
        n, i = args.aantal // 2, 0
        while n and any(potten.values()):
            g = groepen[i % len(groepen)]
            i += 1
            if potten[g]:
                gekozen.append(potten[g].pop())
                n -= 1
    rng.shuffle(gekozen)
    schrijf(args.map, list(enumerate(gekozen, 1)), alles)
    print("populatie", len(alles), "met afwijking", sum(bool(u["afw"]) for u in alles))


def rest(args):
    """De overige uitingen, plus de controleset: juiste maar onverwachte of tegenstrijdige uitspraken,
    op de plek van een bestaande beurt in het gehoor. Elk voorstel daarop is onterecht."""
    data = json.loads(args.analyse.read_text(encoding="utf-8"))
    alles = [u for u in data["uitingen"] if u["set"].split(":")[1] in GEHOREN and u["herkend"]]
    for u in alles:
        u["groep"] = (u["kanaal"].split("_")[0], u["taal"])
    gedaan = {(r["set"], r["kanaal"], r["n"]) for r in json.loads((args.proef / "referentie.json").read_text(encoding="utf-8")).values()}
    over = [u for u in alles if (u["set"], u["kanaal"], u["n"]) not in gedaan]
    controle = []
    for n, c in enumerate(json.loads((Path(__file__).parent / "context_controleset.json").read_text(encoding="utf-8"))["uitingen"], 1001):
        kanaal = "foreign_tr" if c["taal"] == "tr" else "interpreter"
        rij = sorted((u for u in alles if u["set"].endswith(c["gehoor"]) and u["kanaal"] == kanaal and u["taal"] == c["taal"]), key=lambda u: u["start_ms"])
        controle.append((n, {**rij[c["beurt"]], "ref": c["tekst"], "herkend": c["tekst"], "afw": [], "soort": c["soort"], "strijdig_met": c.get("strijdig_met")}))
    schrijf(args.map, list(enumerate(over, 101)) + controle, alles)
    shutil.copyfile(args.proef / "domein.txt", args.map / "domein.txt")


def schrijf(map_, gekozen, alles):
    items, geheim = [], {}
    for k, u in gekozen:
        rij = sorted((x for x in alles if x["set"] == u["set"] and x["kanaal"] == u["kanaal"]), key=lambda x: x["start_ms"])
        p = next(i for i, x in enumerate(rij) if x["n"] == u["n"])
        items.append({"id": k, "rol": {"employee": "medewerker die de vragen stelt", "interpreter": "tolk", "foreign": "aanvrager"}[u["groep"][0]],
                      "taal": u["taal"], "tekst": u["herkend"], "voor": [x["herkend"] for x in rij[:p]], "na": [x["herkend"] for x in rij[p + 1:]]})
        geheim[k] = {x: u[x] for x in ("set", "kanaal", "taal", "n", "ref", "herkend", "afw", "start_ms", "end_ms")} | {"soort": u.get("soort", "gehoor")}
    map_.mkdir(parents=True, exist_ok=True)
    (map_ / "items.json").write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    (map_ / "referentie.json").write_text(json.dumps(geheim, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(items), Counter((i["rol"], i["taal"], bool(geheim[i["id"]]["afw"])) for i in items))


def bericht(item, variant, domein):
    n = {"zin": 0, "omgeving": 3, "domein": 3, "volledig": 10 ** 6}[variant]
    voor, na = (item["voor"][-n:], item["na"][:n]) if n else ([], [])
    delen = [f"Spreker: {item['rol']}. Taal van de te beoordelen tekst: {TAAL[item['taal']]}."]
    if variant == "domein":
        delen.append("ACHTERGRONDKENNIS:\n" + domein)
    if n:
        delen.append("CONTEXT (andere beurten van dezelfde spreker, ook automatisch herkend, dus er kunnen fouten in staan):")
        delen.append("Ervoor:\n" + ("\n".join("- " + x for x in voor) or "(niets)"))
        delen.append("Erna:\n" + ("\n".join("- " + x for x in na) or "(niets)"))
    delen.append("TE BEOORDELEN TEKST:\n" + item["tekst"])
    return "\n\n".join(delen)


def draai(args):
    items = json.loads((args.map / "items.json").read_text(encoding="utf-8"))
    domein = (args.map / "domein.txt").read_text(encoding="utf-8")
    uit = args.map / "antwoorden.jsonl"
    klaar = {(r["id"], r["variant"]) for r in map(json.loads, uit.read_text(encoding="utf-8").splitlines())} if uit.exists() else set()
    taken = [(i, v) for i in items for v in args.varianten if (i["id"], v) not in klaar]
    random.Random(1).shuffle(taken)
    taken = taken[:args.max]

    def een(taak):
        item, variant = taak
        tekst = bericht(item, variant, domein)
        antwoord, verbruik = vraag(SYSTEEM, tekst)
        return {"id": item["id"], "variant": variant, "antwoord": antwoord, **verbruik, "tijd": time.time(),
                "vraag_sha": hashlib.sha256((SYSTEEM + tekst).encode()).hexdigest()[:16], "model": MODEL, "effort": EFFORT}
    with cf.ThreadPoolExecutor(6) as pool, uit.open("a", encoding="utf-8") as f:
        toekomst = [pool.submit(een, t) for t in taken]
        for n, x in enumerate(cf.as_completed(toekomst), 1):
            try:
                f.write(json.dumps(x.result(), ensure_ascii=False) + "\n")
                f.flush()
            except Exception as e:  # noqa: BLE001  bij een limiet of storing: stoppen, niet blijven proberen
                pool.shutdown(wait=False, cancel_futures=True)
                sys.exit(f"gestopt na {n - 1}: {e}")
    print("klaar", len(taken))


def meet(ref, tekst, taal):
    """-> (afwijkingen, aantal tokens) van een tekst tegenover de bekende tekst."""
    kan = {"taal": [taal, None], "uitingen": [{"start_ms": 0, "end_ms": 1000, "text": ref, "meta": {"lang": taal}}], "woorden": [],
           "regels": [{"start_ms": 0, "end_ms": 1000, "text_final": tekst, "text_batch": tekst,
                       "kwaliteit": {"oordeel": "geen_bijzonderheden"}, "avg_logprob": 0}]}
    return analyseer("x", "x", kan)[2]


def foutplekken(afw):
    """Plaatsen in de bekende tekst die niet kloppen, plus toegevoegde woorden."""
    return Counter(("ref", i) for a in afw for i in a["ref_i"]) + Counter(("extra", a["werd"]) for a in afw if not a["ref_i"])


def antwoord_json(s):
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0))["meldingen"]


def reken(args):
    ref = {int(k): v for k, v in json.loads((args.map / "referentie.json").read_text(encoding="utf-8")).items()}
    oordelen = {}
    for p in args.oordelen:
        oordelen.update(json.loads(p.read_text(encoding="utf-8")))
    per_paar = {(v["was"], v["werd"]): v["oordeel"] for v in oordelen.values()}
    tel = {v: Counter() for v in VARIANTEN}
    detail = []
    for r in map(json.loads, (args.map / "antwoorden.jsonl").read_text(encoding="utf-8").splitlines()):
        u, t = ref[r["id"]], tel[r["variant"]]
        tekst, taal = u["herkend"], u["taal"]
        basis = meet(u["ref"], tekst, taal)
        for a in basis:
            a["oordeel"] = per_paar.get((a["was"], a["werd"]), "onbekend")
        echt = [a for a in basis if a["oordeel"] != "schrijfwijze"]
        t["beoordeeld"] += 1
        t["fouten"] += len(echt)
        t["ernstig"] += sum(ERNST.get(a["oordeel"], 2) == 2 for a in echt)
        t["goede_teksten"] += not echt
        geraakt, hersteld, vals_hier = set(), set(), 0
        try:
            meldingen = antwoord_json(r["antwoord"])
        except Exception:  # noqa: BLE001
            t["onleesbaar"] += 1
            continue
        for m in meldingen:
            pos = tekst.find(m["stuk"])
            d = {"id": r["id"], "variant": r["variant"], "stuk": m["stuk"], "voorstel": m["voorstel"], "zekerheid": m.get("zekerheid")}
            detail.append(d)
            if pos < 0 or not m["stuk"]:
                t["stuk_niet_gevonden"] += 1
                d["uitkomst"] = "stuk niet gevonden"
                continue
            a0 = len(tokens(tekst[:pos], taal))
            plek = set(range(a0, a0 + max(1, len(tokens(m["stuk"], taal)))))
            raak = []
            for k, a in enumerate(basis):
                buren = set(a["hyp_j"]) if a["hyp_j"] else set()
                if not buren:  # weggevallen woord: de woorden ernaast tellen als de plek
                    j = sum(1 for i in range(min(a["ref_i"])) if not any(i in b["ref_i"] and not b["hyp_j"] for b in basis))
                    buren = {j - 1, j}
                if buren & plek:
                    raak.append(k)
            echte = [k for k in raak if basis[k]["oordeel"] != "schrijfwijze"]
            geraakt |= set(echte)
            if not raak:
                t["vals_gemeld"] += 1
                vals_hier = 1
            elif not echte:
                t["alleen_schrijfwijze"] += 1
            if m["voorstel"] is None:
                t["zonder_voorstel"] += 1
                d["uitkomst"] = ("fout gevonden" if echte else "schrijfwijze" if raak else "vals") + ", geen voorstel"
                continue
            nieuw = meet(u["ref"], tekst[:pos] + m["voorstel"] + tekst[pos + len(m["stuk"]):], taal)
            voor, na = foutplekken(basis), foutplekken(nieuw)
            goed = [k for k in echte if not any(("ref", i) in na for i in basis[k]["ref_i"]) and (basis[k]["ref_i"] or ("extra", basis[k]["werd"]) not in na)]
            erbij = na - voor
            t["voorstellen"] += 1
            if goed:
                hersteld |= set(goed)
                t["juist_voorstel"] += 1
            if erbij:
                t["maakt_iets_stuk"] += 1
            if not echte and na == voor:
                t["voorstel_zonder_effect"] += 1
            if not raak and erbij:
                t["goede_tekst_gewijzigd"] += 1
            d["uitkomst"] = " + ".join(x for x in ("hersteld" if goed else "fout gevonden, voorstel onjuist" if echte else "schrijfwijze" if raak else "vals",
                                                   "wijzigt goede woorden" if erbij else "") if x)
            d["ref"], d["tekst"] = u["ref"], tekst
            d["nieuw"] = [(a["was"], a["werd"]) for a in nieuw]
        # Hele uiting: alle voorstellen samen overnemen (van achter naar voren), dan opnieuw vergelijken.
        samen, grens = tekst, len(tekst)
        for pos, stuk, voorstel in sorted(((tekst.find(m["stuk"]), m["stuk"], m["voorstel"]) for m in meldingen
                                           if m["voorstel"] is not None and m["stuk"]), reverse=True):
            if pos >= 0 and pos + len(stuk) <= grens:
                samen, grens = samen[:pos] + voorstel + samen[pos + len(stuk):], pos
        na = meet(u["ref"], samen, taal)
        erg = [i for a in basis if ERNST.get(a["oordeel"], 2) == 2 for i in (a["ref_i"] or [("extra", a["werd"])])]
        over = {i for a in na for i in (a["ref_i"] or [("extra", a["werd"])])}
        t["uitingen_ernstig"] += bool(erg)
        t["uitingen_ernstig_hersteld"] += bool(erg) and not over & set(erg)
        t["uitingen_nieuw_afwijkend"] += bool(foutplekken(na) - foutplekken(basis))
        t["gevonden"] += len(geraakt)
        t["gevonden_ernstig"] += sum(ERNST.get(basis[k]["oordeel"], 2) == 2 for k in geraakt)
        t["hersteld"] += len(hersteld)
        t["hersteld_ernstig"] += sum(ERNST.get(basis[k]["oordeel"], 2) == 2 for k in hersteld)
        t["goede_tekst_met_vals"] += bool(vals_hier and not echt)
        for k, a in enumerate(basis):
            detail.append({"id": r["id"], "variant": r["variant"], "afwijking": [a["was"], a["werd"]], "oordeel": a["oordeel"],
                           "gevonden": k in geraakt, "hersteld": k in hersteld})
    uit = {v: {**{k: t[k] for k in sorted(t)}, "deel_gevonden": deel(t["gevonden"], t["fouten"]), "deel_hersteld": deel(t["hersteld"], t["fouten"]),
               "vals_op_goede_teksten": deel(t["goede_tekst_met_vals"], t["goede_teksten"])} for v, t in tel.items()}
    (args.map / "uitkomst.json").write_text(json.dumps({"per_variant": uit, "detail": detail}, ensure_ascii=False, indent=1), encoding="utf-8")
    for v, x in uit.items():
        print(v, json.dumps({k: y if not isinstance(y, dict) else f"{y['aantal']}/{y['van']}" for k, y in x.items()}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="wat", required=True)
    k = sub.add_parser("kies")
    k.add_argument("analyse", type=Path)
    k.add_argument("map", type=Path)
    k.add_argument("--aantal", type=int, default=30)
    k.add_argument("--zaad", type=int, default=20261220)
    o = sub.add_parser("rest")
    o.add_argument("analyse", type=Path)
    o.add_argument("map", type=Path)
    o.add_argument("--proef", type=Path, required=True)
    sub.add_parser("domein").add_argument("map", type=Path)
    d = sub.add_parser("draai")
    d.add_argument("map", type=Path)
    d.add_argument("--max", type=int, default=10 ** 6)
    d.add_argument("--varianten", nargs="+", choices=VARIANTEN, default=VARIANTEN)
    r = sub.add_parser("reken")
    r.add_argument("map", type=Path)
    r.add_argument("--oordelen", type=Path, nargs="+", required=True)
    args = ap.parse_args()
    if args.wat == "domein":
        tekst, verbruik = vraag("Je bent een zorgvuldige naslagschrijver.", DOMEIN_VRAAG)
        (args.map / "domein.txt").write_text(tekst, encoding="utf-8")
        (args.map / "domein_verbruik.json").write_text(json.dumps(verbruik, indent=1), encoding="utf-8")
        print(tekst)
    else:
        {"kies": kies, "rest": rest, "draai": draai, "reken": reken}[args.wat](args)


if __name__ == "__main__":
    main()
