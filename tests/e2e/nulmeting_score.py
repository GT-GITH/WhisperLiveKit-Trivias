"""Rekent een nulmeting door (zonder GPU): per transcriptregel én per vaste referentie-uiting.

    python tests/e2e/nulmeting_score.py <ruw.json> --out <map> [--oordelen oordelen.json ...]

Elk herkend woord wordt op volgorde en tijd naast de bekende tekst gelegd. Verschillen worden
"afwijkingen": een stukje bekende tekst met wat er herkend is. Het oordeel (schrijfwijze, klein,
betekenis, naam, getal) hangt aan de afwijking, niet aan de regel. Zo blijven oordelen bruikbaar
en blijft de telling per uiting gelijk als de app regels later anders knipt.

Een oordeel staat in oordelen.json: {sleutel: {"oordeel": ..., "opmerking": ...}}.
"""

import argparse
import hashlib
import json
import math
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scoring import technisch_geaccepteerd  # noqa: E402  (automatisch, nooit menselijk)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
MARKER = "[geen betrouwbare tekst]"
TOL_MS = 1000           # een woord hoort bij een uiting als het er hooguit zo ver buiten valt
ERNST = {"schrijfwijze": 0, "klein": 1, "naam": 2, "getal": 2, "betekenis": 2}

# ---------- woorden gelijk schrijven ----------

TR_EEN = dict(zip("bir iki üç dört beş altı yedi sekiz dokuz".split(), range(1, 10)))
TR_TIEN = dict(zip("on yirmi otuz kırk elli altmış yetmiş seksen doksan".split(), range(10, 100, 10)))
NL_KLEIN = dict(zip(("nul een twee drie vier vijf zes zeven acht negen tien elf twaalf dertien veertien vijftien zestien "
                     "zeventien achttien negentien").split(), range(20)))
NL_TIEN = dict(zip("twintig dertig veertig vijftig zestig zeventig tachtig negentig".split(), range(20, 100, 10)))
TR_UITGANG = re.compile(r"^(['’]?)(te|ta|de|da|ten|tan|den|dan|e|a|ye|ya|i|ı|u|ü|yi|yı|yu|yü|in|ın|un|ün|nin|nın|nci|ncı|ncu|ncü|inci|ıncı|uncu|üncü|si|sı|sini|sında|sinde)$")


def woord(w):
    """Vorm waarin twee woorden vergeleken worden: hoofdletters, leestekens, i/ı en â tellen niet."""
    w = unicodedata.normalize("NFKC", w).replace("İ", "i").replace("I", "i").lower().replace("ı", "i")
    w = w.replace("\u200c", "").replace("\u0307", "")
    w = w.translate(str.maketrans("âîûéèëáóïêô", "aiueeeaoieo"))
    w = "".join(c for c in w if unicodedata.category(c)[0] in "LNM")
    return re.sub("[\u064b-\u0652\u0640]", "", w).translate(str.maketrans("أإآىة", "ااايه"))


def nl_getal(w):
    if w in NL_KLEIN or w in NL_TIEN:
        return NL_KLEIN.get(w, NL_TIEN.get(w))
    m = re.fullmatch(r"(.+?)[eë]n(" + "|".join(NL_TIEN) + ")", w)
    if m and m.group(1) in NL_KLEIN:
        return NL_KLEIN[m.group(1)] + NL_TIEN[m.group(2)]
    m = re.fullmatch(r"(.*)(duizend|honderd)(.*)", w)
    if m:
        a, b = nl_getal(m.group(1)) if m.group(1) else 1, nl_getal(m.group(3)) if m.group(3) else 0
        if a is not None and b is not None:
            return a * (1000 if m.group(2) == "duizend" else 100) + b
    m = re.fullmatch("(" + "|".join(NL_KLEIN) + ")(" + "|".join(k for k, v in NL_KLEIN.items() if v > 9) + "|" + "|".join(NL_TIEN) + ")", w)
    return None


def tokens(tekst, taal):
    """[(vergelijkvorm, zichtbaar)]. Uitgeschreven getallen worden cijfers, met een losse uitgang."""
    ruw = [t for t in re.split(r"\s+", re.sub(r"[-–—/]|(?<=\d)[.:](?=\d)", " ", re.sub(r"(?<=\d)[.,](?=\d{3}\b)", "", tekst or ""))) if woord(t)]
    uit, i = [], 0
    while i < len(ruw):
        t = ruw[i]
        if taal == "tr":
            tot, deel, j, uitgang, schaal_ok = 0, 0, i, "", False
            while j < len(ruw):
                k = ruw[j].lower().replace("i̇", "i").strip(".,;:!?\"“”")
                vond = None
                for stam in sorted([*TR_EEN, *TR_TIEN, "yüz", "bin"], key=len, reverse=True):
                    rest = k[len(stam):]
                    if k.startswith(stam) and (not rest or TR_UITGANG.match(rest)):
                        vond = (stam, rest)
                        break
                if not vond or (vond[1] and j == i and vond[0] in TR_EEN):
                    break
                s, rest = vond
                if (s in TR_EEN and deel % 10) or (s in TR_TIEN and deel % 100):
                    break  # "on bir otuz beş" = 11 35, niet 46
                if s == "bin":
                    tot, deel = tot + max(deel, 1) * 1000, 0
                elif s == "yüz":
                    deel = max(deel, 1) * 100
                else:
                    deel += TR_EEN.get(s, TR_TIEN.get(s))
                j += 1
                schaal_ok = schaal_ok or s not in TR_EEN
                if rest:
                    uitgang = rest
                    break
            if j - i == 1 and uitgang and vond and vond[0] in ("on", "bin"):
                schaal_ok = False  # "ona" (aan hem), "binde": meestal geen getal
            if j == i + 1 and not uitgang and tot + deel > 1:
                schaal_ok = True  # losse "iki" = 2
            if schaal_ok:  # losse "bir" e.d. blijven woorden
                uit.append((str(tot + deel), " ".join(ruw[i:j])))
                if uitgang:
                    uit.append((woord(uitgang), ""))
                i = j
                continue
        if taal == "nl":
            n = nl_getal(woord(t))
            if n is not None and n > 1:
                uit.append((str(n), t))
                i += 1
                continue
        m = re.fullmatch(r"\W*(\d+)['’.]?([^\W\d]*)\W*", t)
        if m:
            uit.append((m.group(1), t))
            if m.group(2):
                uit.append((woord(m.group(2)), ""))
        else:
            uit.append((woord(t), t))
        i += 1
    return uit


# ---------- naast elkaar leggen ----------

def hyp_woorden(kanaal, taal):
    """Alle herkende woorden met tijd, regelnummer en of de regel technisch geaccepteerd is. De tijd komt van Whisper; waar de
    woorden niet op de regel passen, wordt de regelduur gelijk verdeeld."""
    uit = []
    for n, r in enumerate(kanaal["regels"]):
        if r["text_final"] == MARKER:
            continue
        ts = tokens(r["text_final"], taal if taal else ("nl" if re.search(r"\b(de|het|een|ik|en|van|dat)\b", r["text_final"].lower()) else "tr"))
        eigen = [w for w in kanaal["woorden"] if r["start_ms"] - 20 <= w[1] * 1000 and w[2] * 1000 <= r["end_ms"] + 20 and woord(w[0])]
        for k, (vorm, zicht) in enumerate(ts):
            if len(eigen) == len(ts):
                a, b = eigen[k][1] * 1000, eigen[k][2] * 1000
            else:
                duur = (r["end_ms"] - r["start_ms"]) / max(len(ts), 1)
                a, b = r["start_ms"] + k * duur, r["start_ms"] + (k + 1) * duur
            uit.append({"w": vorm, "zicht": zicht, "mid": (a + b) / 2, "regel": n, "geaccepteerd": technisch_geaccepteerd(r)})
    return uit


def leg_naast(ref, hyp):
    """Uitlijning op volgorde + tijd. ref: [{w, uiting}], hyp: zie boven. -> [(ref_i|None, hyp_j|None)]"""
    n, m = len(ref), len(hyp)
    INF = 10 ** 9
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        d[i][0] = i * 10
    for j in range(1, m + 1):
        d[0][j] = j * 10

    def kost(i, j):
        r, h = ref[i], hyp[j]
        if not r["a"] - TOL_MS <= h["mid"] <= r["b"] + TOL_MS:
            return INF
        if r["w"] == h["w"]:
            return 0
        pre = len([1 for x, y in zip(r["w"], h["w"]) if x == y])
        return 14 - 4 * pre / max(len(r["w"]), len(h["w"]))  # liever lijkende woorden tegenover elkaar
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j - 1] + kost(i - 1, j - 1), d[i - 1][j] + 10, d[i][j - 1] + 10)
    i, j, pad = n, m, []
    while i or j:
        if i and j and d[i][j] == d[i - 1][j - 1] + kost(i - 1, j - 1):
            i, j = i - 1, j - 1
            pad.append((i, j))
        elif i and d[i][j] == d[i - 1][j] + 10:
            i -= 1
            pad.append((i, None))
        else:
            j -= 1
            pad.append((None, j))
    return pad[::-1]


def analyseer(setnaam, kan, kanaal):
    """-> (uitingen, regels, afwijkingen) voor één kanaal."""
    l1, l2 = kanaal["taal"]
    uits = sorted(kanaal["uitingen"], key=lambda u: u["start_ms"])
    ref = []
    for n, u in enumerate(uits):
        taal = (u.get("meta") or {}).get("lang") or (l1 if not l2 else None) or "nl"
        u["taal"] = taal
        ref += [{"w": v, "zicht": z, "u": n, "a": u["start_ms"], "b": u["end_ms"]} for v, z in tokens(u["text"], taal)]
    hyp = hyp_woorden(kanaal, l1 if not l2 else None)

    def uiting_van(t):  # dichtstbijzijnde uiting, of None als er niets in de buurt gezegd is
        best = min(range(len(uits)), key=lambda n: max(uits[n]["start_ms"] - t, t - uits[n]["end_ms"], 0), default=None)
        if best is None or max(uits[best]["start_ms"] - t, t - uits[best]["end_ms"], 0) > TOL_MS:
            return None
        return best

    stappen = []
    for i, j in leg_naast(ref, hyp):
        u = ref[i]["u"] if i is not None else uiting_van(hyp[j]["mid"])
        stappen.append((u, i, j))
    U = [{"set": setnaam, "kanaal": kan, "taal": u["taal"], "n": n, "start_ms": u["start_ms"], "end_ms": u["end_ms"],
          "ref": u["text"], "woorden": 0, "goed": 0, "weg": 0, "fout": 0, "extra": 0, "geaccepteerd": [], "regels": [], "afw": []}
         for n, u in enumerate(uits)]
    R = [{"set": setnaam, "kanaal": kan, "n": n, "start_ms": r["start_ms"], "end_ms": r["end_ms"], "tekst": r["text_final"],
          "geaccepteerd": technisch_geaccepteerd(r), "marker": r["text_final"] == MARKER, "reden": r.get("reden"), "uitingen": [],
          "afw": [], "buiten": 0, "woorden": 0, "logprob": r["avg_logprob"]} for n, r in enumerate(kanaal["regels"])]
    blok, blokken = [], []
    for u, i, j in stappen:
        if j is not None:
            R[hyp[j]["regel"]]["woorden"] += 1
            if u is None:
                R[hyp[j]["regel"]]["buiten"] += 1
            else:
                R[hyp[j]["regel"]]["uitingen"].append(u)
                U[u]["regels"].append(hyp[j]["regel"])
                U[u]["geaccepteerd"].append(hyp[j]["geaccepteerd"])
        if u is not None and i is not None:
            U[u]["woorden"] += 1
        gelijk = i is not None and j is not None and ref[i]["w"] == hyp[j]["w"]
        if gelijk:
            U[u]["goed"] += 1
        if gelijk or u is None or (blok and blok[-1][0] != u):
            if blok:
                blokken.append(blok)
            blok = []
        if not gelijk and u is not None:
            blok.append((u, i, j))
    if blok:
        blokken.append(blok)
    A = []
    for b in blokken:
        u, ri, hj = b[0][0], [x[1] for x in b if x[1] is not None], [x[2] for x in b if x[2] is not None]
        if "".join(ref[i]["w"] for i in ri) == "".join(hyp[j]["w"] for j in hj):
            U[u]["goed"] += len(ri)  # alleen anders aan elkaar geschreven
            continue
        s = sum(1 for x in b if x[1] is not None and x[2] is not None)
        U[u]["fout"] += s
        U[u]["weg"] += len(ri) - s
        U[u]["extra"] += len(hj) - s
        was = " ".join(ref[i]["zicht"] for i in ri if ref[i]["zicht"]) or " ".join(ref[i]["w"] for i in ri)
        werd = " ".join(hyp[j]["zicht"] for j in hj if hyp[j]["zicht"]) or " ".join(hyp[j]["w"] for j in hj)
        voor = ref[ri[0]]["w"] if ri else ""
        sleutel = hashlib.sha256(json.dumps([uits[u]["text"], [ref[i]["w"] for i in ri], [hyp[j]["w"] for j in hj], voor]).encode()).hexdigest()[:12]
        regels = sorted({hyp[j]["regel"] for j in hj})
        if not regels and U[u]["regels"]:
            # weggevallen woorden horen bij de regel(s) eromheen binnen dezelfde uiting
            k = stappen.index(b[0])
            buren = [hyp[x[2]]["regel"] for x in (stappen[k - 1] if k else (None, None, None), stappen[k + len(b)] if k + len(b) < len(stappen) else (None, None, None))
                     if x[0] == u and x[2] is not None]
            regels = sorted(set(buren[:1] if len(set(buren)) > 1 else buren))
        a = {"sleutel": sleutel, "set": setnaam, "kanaal": kan, "taal": uits[u]["taal"], "uiting": u, "was": was, "werd": werd,
             "regels": regels, "ref_i": ri, "hyp_j": hj}
        A.append(a)
        U[u]["afw"].append(sleutel)
        for r in regels:
            R[r]["afw"].append(sleutel)
    for u in U:
        u["regels"] = sorted(set(u["regels"]))
        u["herkend"] = " ".join(kanaal["regels"][r]["text_final"] for r in u["regels"])
    return U, R, A


def tekst_taal(tekst):
    """Grove taal van een herkende regel, alleen om de taalkeuze op het tolkkanaal te tellen."""
    if re.search("[\u0600-\u06ff]", tekst):
        return "fa" if re.search("[پچژگک]|\\b(است|این|که|را)\\b", tekst) else "ar"
    w = set(tekst.lower().replace(",", " ").replace(".", " ").replace("?", " ").split())
    nl = len(w & set("de het een ik en van dat u is in op was we wij mijn niet ja nee te naar heb heeft bent wat waar mij hij zij".split()))
    tr = len(w & set("bir ve bu evet hayır ne ben beni siz için de da çok var yok mi mı".split())) + len(re.findall("[ğşıİ]", tekst))
    return None if nl == tr else "nl" if nl > tr else "tr"


NEG = {"nl": set("niet geen nooit niemand niets niks nergens nee zonder".split()),
       "tr": set(woord(x) for x in "değil yok hayır hiç asla değildi değilim yoktu".split())}
TR_NEG_WW = re.compile("(m[aeiuü]d[iu]|m[iuü]yor|m[ae]z|m[ae]m|m[ae]y[ae]|m[ae]d[ae]n|m[ae]m[iu]s)")


def feiten(U, R):
    """Namen, getallen en ontkenningen uit de bekende tekst: hoeveel staan er letterlijk terug?

    Automatisch geteld: ook een naam die alleen anders gespeld is telt hier als niet letterlijk."""
    uit = {k: [0, 0] for k in ("getallen", "namen", "ontkenningen")}
    for u in U:
        rt = tokens(u["ref"], u["taal"])
        ht = [x[0] for x in tokens(u["herkend"], u["taal"])]
        aan_een = " ".join(ht)
        for i, (v, zicht) in enumerate(rt):
            kaal = zicht.strip("\"'“”‘’(")
            eerder = rt[i - 1][1].strip()[-1:] if i else "."
            if v.isdigit():
                s = "getallen"
            elif v in NEG.get(u["taal"], ()) or (u["taal"] == "tr" and TR_NEG_WW.search(v)):
                s = "ontkenningen"
            elif kaal[:1].isupper() and eerder not in ".?!:" and u["taal"] in ("nl", "tr"):
                s = "namen"
            else:
                continue
            uit[s][1] += 1
            uit[s][0] += v in ht if s != "namen" else v in aan_een
    return {k: deel(g, n) for k, (g, n) in uit.items()}


# ---------- tellen ----------

def wilson(k, n):
    if not n:
        return [None, None]
    z, p = 1.96, k / n
    c, h, q = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)), 1 + z * z / n
    return [round(max(0, (c - h) / q), 4), round(min(1, (c + h) / q), 4)]


def deel(k, n):
    return {"aantal": k, "van": n, "deel": round(k / n, 4) if n else None, "marge95": wilson(k, n)}


def ernst(sleutels, oordelen):
    """-> "goed"|"klein"|"ernstig"|"onbeoordeeld" voor een regel of uiting."""
    vals = [(oordelen.get(s) or {}).get("oordeel") for s in sleutels]
    hoogste = max([ERNST[v] for v in vals if v in ERNST], default=0)
    if hoogste == 2:
        return "ernstig"
    if any(v not in ERNST for v in vals):
        return "onbeoordeeld"
    return "klein" if hoogste else "goed"


def tel(U, R, duur_s, oordelen):
    echte = [r for r in R if not r["marker"]]
    klasse = {}
    for r in echte:
        klasse[id(r)] = "verzonnen" if r["woorden"] and r["buiten"] > r["woorden"] / 2 else ernst(r["afw"], oordelen)
    geacc = [r for r in echte if r["geaccepteerd"]]
    zonder = [r for r in R if not r["geaccepteerd"]]

    def n(groep, *k):
        return sum(klasse[id(r)] in k for r in groep)
    uk = {}
    for u in U:
        uk[id(u)] = "gemist" if not u["regels"] or (u["woorden"] and u["weg"] / u["woorden"] > 0.5 and u["goed"] == 0) else ernst(u["afw"], oordelen)
        if uk[id(u)] != "gemist" and u["woorden"] and u["weg"] > u["woorden"] / 2:
            uk[id(u)] = "grotendeels_gemist"
    al = [u for u in U if u["geaccepteerd"] and all(u["geaccepteerd"])]
    woorden = sum(u["woorden"] for u in U)
    uur = duur_s / 3600
    return {
        "duur_min": round(duur_s / 60, 1),
        "regel": {"totaal": len(R), "technisch_geaccepteerd": deel(len(geacc), len(R)), "technisch_aandacht_per_uur": round(len(zonder) / uur, 1) if uur else None,
                  "bij_geaccepteerd": {k: deel(n(geacc, k), len(geacc)) for k in ("goed", "klein", "ernstig", "verzonnen", "onbeoordeeld")},
                  "onterecht_afgekeurd": deel(n([r for r in echte if not r["geaccepteerd"]], "goed", "klein"), n(echte, "goed", "klein")),
                  "vangst_ernstig": deel(n([r for r in echte if not r["geaccepteerd"]], "ernstig", "verzonnen"), n(echte, "ernstig", "verzonnen")),
                  "redenen": {k: sum(r["reden"] == k for r in zonder) for k in sorted({str(r["reden"]) for r in zonder})}},
        "uiting": {"totaal": len(U), "uitkomst": {k: deel(sum(uk[id(u)] == k for u in U), len(U))
                                                  for k in ("goed", "klein", "ernstig", "gemist", "grotendeels_gemist", "onbeoordeeld")},
                   "volledig_geaccepteerd": deel(len(al), len(U)),
                   "bij_geaccepteerd": {k: deel(sum(uk[id(u)] == k for u in al), len(al)) for k in ("goed", "klein", "ernstig", "grotendeels_gemist", "onbeoordeeld")},
                   "afwijkend": deel(sum(bool(u["afw"]) for u in U), len(U)),
                   "gemist": [f"{u['set']} {u['kanaal']} {u['start_ms']} ms: {u['ref'][:60]}" for u in U if uk[id(u)] in ("gemist", "grotendeels_gemist")]},
        "letterlijk_terug": feiten(U, R),
        "woord": {"totaal": woorden, **{k: deel(sum(u[k] for u in U), woorden) for k in ("weg", "fout", "extra")},
                  "woordfout": round(sum(u["weg"] + u["fout"] + u["extra"] for u in U) / woorden, 4) if woorden else None},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ruw", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--oordelen", type=Path, nargs="*", default=[])
    args = ap.parse_args()
    ruw = json.loads(args.ruw.read_text(encoding="utf-8"))
    oordelen = {}
    for p in args.oordelen:
        oordelen.update(json.loads(p.read_text(encoding="utf-8")))
    alles = {"uitingen": [], "regels": [], "afwijkingen": []}
    duur = {}
    for setnaam, kanalen in ruw.items():
        if not setnaam.startswith(("scenario:", "stress:")):
            continue  # los geteld: alleen de vraag van wie de regel is
        assert "bedreigde" not in setnaam
        for kan, kanaal in kanalen.items():
            U, R, A = analyseer(setnaam, kan, kanaal)
            alles["uitingen"] += U
            alles["regels"] += R
            alles["afwijkingen"] += A
            duur[setnaam, kan] = kanaal["duur_s"]
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "analyse.json").write_text(json.dumps(alles, ensure_ascii=False, indent=1), encoding="utf-8")

    def groep(naam, test):
        U = [u for u in alles["uitingen"] if test(u["set"], u["kanaal"], u["taal"])]
        # een regel krijgt de taal van de uitingen waar hij bij hoort
        taal = {(u["set"], u["kanaal"], u["n"]): u["taal"] for u in alles["uitingen"]}
        R = []
        for r in alles["regels"]:
            tl = [taal[r["set"], r["kanaal"], x] for x in r["uitingen"]]
            if not tl:  # geen enkele uiting: dichtstbijzijnde uiting van het kanaal bepaalt de groep
                k = [u for u in alles["uitingen"] if (u["set"], u["kanaal"]) == (r["set"], r["kanaal"])]
                tl = [min(k, key=lambda u: abs(u["start_ms"] - r["start_ms"]))["taal"]] if k else ["-"]
            if test(r["set"], r["kanaal"], max(set(tl), key=tl.count)):
                R.append(r)
        d = {k: v for k, v in duur.items() if any(test(k[0], k[1], t) for t in ("nl", "tr", "ar", "fa", "ar_ma", "-"))}
        return naam, tel(U, R, sum(d.values()), oordelen)
    G = ("gehoor_tr_alevitisch", "gehoor_tr_dienstweigeraar", "gehoor_tr_ontslagen_leraar")

    def is_gehoor(s):
        return s.split(":")[1] in G
    cijfers = dict([
        groep("gehoren, alles", lambda s, k, t: is_gehoor(s)),
        groep("gehoren, medewerker NL", lambda s, k, t: is_gehoor(s) and k == "employee"),
        groep("gehoren, tolk NL", lambda s, k, t: is_gehoor(s) and k == "interpreter" and t == "nl"),
        groep("gehoren, tolk TR", lambda s, k, t: is_gehoor(s) and k == "interpreter" and t == "tr"),
        groep("gehoren, vreemdeling TR", lambda s, k, t: is_gehoor(s) and k.startswith("foreign")),
        *[groep(f"gehoor {g[10:]}", lambda s, k, t, g=g: s == "scenario:" + g) for g in G],
        *[groep(f"tolk {lg} (echte stemmen), {t2}", lambda s, k, t, lg=lg, t2=t2: s == f"scenario:tolk_{lg}" and t == t2)
          for lg in ("tr", "ar", "fa") for t2 in (lg, "nl")],
        groep("Nederlands, echte stemmen", lambda s, k, t: s in ("scenario:nl_basis", "scenario:nl_lange_pauze")),
        groep("Turks met muziek", lambda s, k, t: "muziek" in s),
        groep("Marokkaans", lambda s, k, t: k == "foreign_ar_ma"),
        *[groep(f"{c}, {lg}", lambda s, k, t, c=c, lg=lg: s == f"stress:{c}/{lg}")
          for c in ("schoon", "ruis_10dB", "ruis_0dB", "geluiden", "alleen_geluid", "alleen_geluid_2") for lg in ("nl", "tr", "ar", "fa")],
        *[groep(f"korte antwoorden {c}, {lg}", lambda s, k, t, c=c, lg=lg: s == f"stress:{c}/kort_{lg}")
          for c in ("schoon", "geluiden") for lg in ("nl", "tr", "ar", "fa")],
    ])
    # Een gehoor duurt zo lang als de langste opname, niet als de kanalen bij elkaar.
    for naam, c in cijfers.items():
        if naam.startswith("gehoor ") or naam == "gehoren, alles":
            s = [x for x in duur if is_gehoor(x[0]) and (naam == "gehoren, alles" or x[0].endswith(naam[7:]))]
            per = sum(max(duur[y] for y in s if y[0] == x) for x in {y[0] for y in s})
            if not per:
                continue
            c["duur_min"] = round(per / 60, 1)
            c["regel"]["technisch_aandacht_per_uur"] = round((c["regel"]["totaal"] - c["regel"]["technisch_geaccepteerd"]["aantal"]) / per * 3600, 1)
    # Taalkeuze op het tolkkanaal: regels waarvan de herkende taal niet die van de uiting is.
    taalvan = {(u["set"], u["kanaal"], u["n"]): u for u in alles["uitingen"]}
    keuze, fout = {}, []
    for r in alles["regels"]:
        if not ruw[r["set"]][r["kanaal"]]["taal"][1] or r["marker"] or not r["uitingen"]:
            continue
        us = [taalvan[r["set"], r["kanaal"], x] for x in set(r["uitingen"])]
        tt = tekst_taal(r["tekst"])
        c = keuze.setdefault(r["set"], {"regels": 0, "verkeerd": 0, "onbepaald": 0, "over_taalwissel": 0})
        c["regels"] += 1
        if len({u["taal"] for u in us}) > 1:
            c["over_taalwissel"] += 1
        elif tt is None:
            c["onbepaald"] += 1
        elif tt != us[0]["taal"]:
            c["verkeerd"] += 1
            fout.append({"set": r["set"], "start_ms": r["start_ms"], "ref": us[0]["ref"], "herkend": r["tekst"], "geaccepteerd": r["geaccepteerd"]})
    cijfers["_taalkeuze_tolkkanaal"] = {"per_set": keuze, "verkeerd": fout}
    # AMI (echte vergaderingen, Engels): staat een regel bij iemand die toen niets zei?
    ami = {}
    for s, kanalen in ruw.items():
        if not s.startswith("ami:"):
            continue
        n = {"regels": 0, "technisch_geaccepteerd": 0, "van_ander": 0, "van_ander_geaccepteerd": 0, "woorden": 0, "woorden_zonder_regel": 0}
        for k in kanalen.values():
            for r in k["regels"]:
                eigen = any(u["start_ms"] < r["end_ms"] + 300 and u["end_ms"] > r["start_ms"] - 300 for u in k["uitingen"])
                n["regels"] += 1
                n["technisch_geaccepteerd"] += technisch_geaccepteerd(r)
                n["van_ander"] += not eigen
                n["van_ander_geaccepteerd"] += not eigen and technisch_geaccepteerd(r)
            n["woorden"] += len(k["uitingen"])
            n["woorden_zonder_regel"] += sum(not any(r["start_ms"] - 300 <= (u["start_ms"] + u["end_ms"]) / 2 <= r["end_ms"] + 300
                                                     for r in k["regels"]) for u in k["uitingen"])
        ami[s] = n
    cijfers["_ami"] = ami
    cijfers["_acceptatie_echte_opnames"] = {}
    for s, kanalen in ruw.items():
        if s.startswith(("ami:", "zonder_ref:")):
            alle = [r for k in kanalen.values() for r in k["regels"]]
            uur = max(k["duur_s"] for k in kanalen.values()) / 3600
            n = sum(technisch_geaccepteerd(r) for r in alle)
            cijfers["_acceptatie_echte_opnames"][s] = {"kanalen": len(kanalen), "duur_min": round(uur * 60, 1), "technisch_geaccepteerd": deel(n, len(alle)),
                                                       "technisch_aandacht_per_uur": round((len(alle) - n) / uur, 1)}
    (args.out / "cijfers.json").write_text(json.dumps(cijfers, ensure_ascii=False, indent=1), encoding="utf-8")
    print("taalkeuze", keuze)
    print("ami", json.dumps(ami, indent=1))
    for naam, c in cijfers.items():
        if naam.startswith("_"):
            continue
        r, u, w = c["regel"], c["uiting"], c["woord"]
        print(f"{naam:38} regels {r['totaal']:4} geacc {r['technisch_geaccepteerd']['deel'] or 0:6.1%} aandacht/u {r['technisch_aandacht_per_uur'] or 0:6.1f} "
              f"| uit {u['totaal']:3} afw {u['afwijkend']['aantal']:3} gemist {len(u['gemist'])} | wer {w['woordfout'] or 0:6.1%} "
              f"| geacc: ernstig {r['bij_geaccepteerd']['ernstig']['aantal']} verz {r['bij_geaccepteerd']['verzonnen']['aantal']} onb {r['bij_geaccepteerd']['onbeoordeeld']['aantal']}")


if __name__ == "__main__":
    main()
