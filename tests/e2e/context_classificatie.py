"""Fase 0 contextcontrole: deterministische indeling van een contextvoorstel (prototype, nog niet in de app).

Uitgangspunt (besluit opdrachtgever 2026-12-22): tekstuele gelijkenis is GEEN reden om een voorstel te
verbergen. Kleine verschillen (korktum/korktun, sorum/sorun) kunnen de betekenis omdraaien. Daarom:

- verborgen ("notatie") alleen als het voorstel na normalisatie niets verandert: hoofdletters, leestekens,
  spaties, schrijfwijze van getallen (nulmeting_score.tokens);
- "kritiek" (geen één-klik-overname) als het verschil een betekenisdragend woorddeel kan raken. Eén
  generieke regel voor woordvormen (zelfde stam, andere uitgang: persoon, ontkenning, bezit, vervoeging) in
  plaats van uitzonderingslijsten per taal, plus drie korte lijsten (ontkenning/ja-nee, voornaamwoorden,
  getallen/datums) en cijfers;
- "naam" als een gewijzigd woord met een hoofdletter geschreven is (niet als eerste woord);
- anders "betekenis".

Talen zonder lijst (ar, fa, ...) vallen vanzelf op de voorzichtige kant: de woordvormregel en cijfers
werken taalonafhankelijk, de rest wordt betekenis of naam, nooit verborgen.

    python tests/e2e/context_classificatie.py      (zelftest, o.a. de vier voorbeelden van de opdrachtgever)
"""
import difflib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nulmeting_score import tokens  # noqa: E402

VERSIE = "context-classificatie-1"

ONTKENNING = {
    "nl": {"niet", "geen", "wel", "nooit", "niets", "niks", "niemand", "nergens", "ja", "nee"},
    "tr": {"değil", "yok", "var", "evet", "hayır", "hiç", "hiçbir"},
}
PERSOON = {
    "nl": {"ik", "jij", "je", "u", "hij", "zij", "ze", "wij", "we", "jullie", "mij", "me", "mijn", "jouw", "uw",
           "zijn", "haar", "hem", "ons", "onze", "hun", "hen"},
    "tr": {"ben", "sen", "o", "biz", "siz", "onlar", "beni", "seni", "onu", "bizi", "sizi", "onları", "benim", "senin",
           "onun", "bizim", "sizin", "onların", "bana", "sana", "ona", "bize", "size", "onlara"},
}
TIJD = {
    "nl": {"januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober",
           "november", "december", "gisteren", "morgen", "vandaag", "jaar", "maand", "week", "dag", "uur"},
    "tr": {"ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim", "kasım",
           "aralık", "dün", "yarın", "bugün", "yıl", "sene", "ay", "hafta", "gün", "saat"},
}
STAM_MIN, UITGANG_MAX = 3, 5  # 5: ontkenning als tussenvoegsel, anla-ma-dım / anla-dım
AANEENSCHRIJVEND = {"tr"}  # uitgangen achter de stam: yok-tu, var-dı (alleen bij ontkenning/ja-nee)


def _norm(t):
    return t.lower().replace("i̇", "i")


def woordvorm(a, b):
    """Zelfde stam, andere uitgang (persoon, ontkenning, bezit, vervoeging): korktum/korktun, gitmedim/gitmedin."""
    a, b = _norm(a), _norm(b)
    if a == b:
        return False
    k = 0
    while k < min(len(a), len(b)) and a[k] == b[k]:
        k += 1
    return k >= STAM_MIN and k * 2 >= min(len(a), len(b)) and len(a) - k <= UITGANG_MAX and len(b) - k <= UITGANG_MAX


def deel_in(tekst, stuk, voorstel):
    """-> nieuwe tekst, of None als het stuk niet precies één keer voorkomt (dan alleen signalering)."""
    if not stuk or tekst.count(stuk) != 1:
        return None
    return tekst.replace(stuk, voorstel if voorstel is not None else stuk, 1)


def indeling(tekst, stuk, voorstel, taal):
    """-> {"toon": bool, "categorie": notatie|kritiek|naam|betekenis|signalering, "soort": [...]}"""
    if voorstel is None:
        return {"toon": True, "categorie": "signalering", "soort": []}
    na = deel_in(tekst, stuk, voorstel)
    if na is None:
        return {"toon": False, "categorie": "niet_te_plaatsen", "soort": []}
    a_tok, b_tok = tokens(tekst, taal), tokens(na, taal)
    a, b = [t[0] for t in a_tok], [t[0] for t in b_tok]
    if a == b:
        return {"toon": False, "categorie": "notatie", "soort": []}
    soort = set()
    naam = False
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        oud, nieuw = a[i1:i2], b[j1:j2]
        zichtbaar = [t[1] for t in a_tok[i1:i2]] + [t[1] for t in b_tok[j1:j2]]
        posities = list(range(i1, i2)) + list(range(j1, j2))
        for w in oud + nieuw:
            n = _norm(w)
            if re.search(r"\d", n):
                soort.add("getal/datum")
            if n in ONTKENNING.get(taal, ()) or (taal in AANEENSCHRIJVEND and any(
                    n.startswith(w) for w in ONTKENNING.get(taal, ()) if len(w) >= 3)):
                soort.add("ontkenning/ja-nee")
            if n in PERSOON.get(taal, ()):
                soort.add("persoon")
            if n in TIJD.get(taal, ()):
                soort.add("getal/datum")
        if len(oud) == len(nieuw) and any(woordvorm(x, y) for x, y in zip(oud, nieuw)):
            soort.add("woordvorm")
        if any(z[:1].isupper() and p > 0 for z, p in zip(zichtbaar, posities)) or any(z.isupper() and len(z) > 1 for z in zichtbaar):
            naam = True
    if soort:
        return {"toon": True, "categorie": "kritiek", "soort": sorted(soort)}
    return {"toon": True, "categorie": "naam" if naam else "betekenis", "soort": []}


def oude_regel(tekst, stuk, voorstel, taal):
    """Ter vergelijking: de regel uit het voorstel van 20c421a (gelijkenis >= 0,8 verbergen tenzij lijst)."""
    i = indeling(tekst, stuk, voorstel, taal)
    if not i["toon"] or voorstel is None:
        return i
    zonder_vorm = [s for s in i["soort"] if s != "woordvorm"]
    if not zonder_vorm and difflib.SequenceMatcher(a=_norm(stuk), b=_norm(voorstel)).ratio() >= 0.8:
        return {"toon": False, "categorie": "spelling", "soort": []}
    return {**i, "categorie": "kritiek" if zonder_vorm else ("naam" if i["categorie"] == "naam" else "betekenis"),
            "soort": zonder_vorm}


if __name__ == "__main__":
    gevallen = [
        ("Çok korktum.", "korktum", "korktun", "tr", "kritiek"),
        ("Benim bir sorum var.", "sorum", "sorun", "tr", "kritiek"),
        ("Oraya gitmedim.", "gitmedim", "gitmedin", "tr", "kritiek"),
        ("Dün geldim.", "geldim", "geldin", "tr", "kritiek"),
        ("Anlamadım.", "Anlamadım", "Anladım", "tr", "kritiek"),
        ("Was u niet boon om aangehouden te worden?", "boon", "bang", "nl", "betekenis"),
        ("Ik ben geboren in Ismeer.", "Ismeer", "Izmir", "nl", "naam"),
        ("Het gaat heel stroberig.", "stroberig", "stroperig", "nl", "betekenis"),
        ("Ik had geen paspoort.", "geen", "een", "nl", "kritiek"),
        ("Pasaportum yoktu.", "yoktu", "vardı", "tr", "kritiek"),
        ("Ik ben in 2019 vertrokken.", "2019", "2018", "nl", "kritiek"),
        ("Ik ben in Ter Apel geweest.", "Ter Apel", "ter Apel", "nl", "notatie"),
        ("Hij zei het.", "zei", None, "nl", "signalering"),
    ]
    fout = 0
    for tekst, stuk, v, taal, verwacht in gevallen:
        uit = indeling(tekst, stuk, v, taal)
        ok = uit["categorie"] == verwacht
        fout += not ok
        print("OK " if ok else "FOUT", f"{stuk} -> {v}: {uit}")
    print(f"{len(gevallen) - fout}/{len(gevallen)} geslaagd")
    sys.exit(1 if fout else 0)
