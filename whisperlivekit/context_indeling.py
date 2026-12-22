"""Deterministische indeling van een contextvoorstel (contextcontrole, fase 0 -> app).

Het taalmodel noemt een letterlijk stuk uit de tekst en een vervanging (of null). Wat de medewerker daarvan
ziet, en of het met één klik over te nemen is, bepaalt deze code, niet het model: herhaalbaar en toetsbaar.

Besluiten (opdrachtgever 2026-12-22, gemeten in fase 0: docs/reviews/2026-12-22-contextcontrole-fase0.md):

- Tekstuele gelijkenis is GEEN reden om te verbergen: korktum/korktun, sorum/sorun, gitmedim/gitmedin,
  geldim/geldin lijken sterk op elkaar en draaien de betekenis om.
- Verborgen ("notatie") alleen als het voorstel na normalisatie niets verandert (hoofdletters, leestekens,
  spaties, schrijfwijze van getallen: tekstvorm.tokens).
- "kritiek" (geen één-klik-overname; het alternatief heet "Mogelijk gezegd") als een gewijzigd woord een
  betekenisdragend deel kan raken: een cijfer, een woord van de korte lijsten (ontkenning/ja-nee,
  voornaamwoord, datum/tijd) of een WOORDVORM van hetzelfde woord (zelfde stam, andere uitgang: persoon,
  ontkenning, bezit, vervoeging). Eén taalonafhankelijke regel in plaats van uitzonderingen per taal.
- "naam" als een gewijzigd woord met hoofdletter staat (niet als eerste woord) of een afkorting is.
- anders "betekenis".
- Talen waarvoor de lijsten nog niet door een moedertaalspreker zijn gecontroleerd (GEVALIDEERD): elk
  getoond voorstel is kritiek, dus nooit met één klik over te nemen. Arabisch en Perzisch hebben lijsten,
  maar staan nog niet in GEVALIDEERD; daar ontkent bovendien vaak een voorvoegsel (fa: raftam / naraftam),
  wat de woordvormregel (uitgang) niet ziet.

Nieuwe taal = drie korte lijsten hieronder + een meting; daarna pas in GEVALIDEERD.

Puur Python: tests/test_context_indeling.py.
"""

from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Optional

from whisperlivekit.tekstvorm import tokens, woord

VERSIE = "context-indeling-1"

NOTATIE, KRITIEK, NAAM, BETEKENIS, SIGNALERING, NIET_TE_PLAATSEN = (
    "notatie", "kritiek", "naam", "betekenis", "signalering", "niet_te_plaatsen")

# Soorten bij kritiek (de UI toont er een korte aanduiding bij).
ONTKENNING, PERSOON, GETAL_DATUM, WOORDVORM, TAAL_NIET_GEVALIDEERD = (
    "ontkenning", "persoon", "getal_datum", "woordvorm", "taal_niet_gevalideerd")

# Talen waarvan de lijsten en regels zijn gemeten (fase 0). Andere talen: geen één-klik-overname.
GEVALIDEERD = frozenset({"nl", "tr"})

_ONTKENNING = {
    "nl": "niet geen wel nooit niets niks niemand nergens ja nee",
    "tr": "değil yok var evet hayır hiç hiçbir",
    # nog te controleren door een moedertaalspreker (niet in GEVALIDEERD)
    "ar": "لا لم لن ما ليس ليست لست لسنا غير نعم كلا أبدا ابدا ولا",
    "fa": "نه نخیر بله آره آری هیچ هرگز نیست نیستم نیستند نبود نبودم",
}
_PERSOON = {
    "nl": "ik jij je u hij zij ze wij we jullie mij me mijn jouw uw zijn haar hem ons onze hun hen",
    "tr": "ben sen o biz siz onlar beni seni onu bizi sizi onları benim senin onun bizim sizin onların bana sana "
          "ona bize size onlara",
    "ar": "أنا انا أنت انت هو هي نحن أنتم انتم هم هن لي لك له لها لنا لكم لهم",
    "fa": "من تو او ما شما آنها ایشان انها مرا ترا اورا",
}
_TIJD = {
    "nl": "januari februari maart april mei juni juli augustus september oktober november december gisteren "
          "morgen vandaag jaar maand week dag uur",
    "tr": "ocak şubat mart nisan mayıs haziran temmuz ağustos eylül ekim kasım aralık dün yarın bugün yıl sene "
          "ay hafta gün saat",
    "ar": "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر كانون شباط آذار نيسان "
          "أيار حزيران تموز آب أيلول تشرين أمس غدا اليوم سنة عام شهر أسبوع يوم ساعة",
    "fa": "فروردین اردیبهشت خرداد تیر مرداد شهریور مهر آبان آذر دی بهمن اسفند دیروز فردا امروز سال ماه هفته "
          "روز ساعت",
}
STAM_MIN, UITGANG_MAX = 3, 5  # 5: ontkenning als tussenvoegsel, anla-ma-dım / anla-dım
AANEENSCHRIJVEND = frozenset({"tr"})  # uitgang achter de stam: yok-tu, var-dı (alleen ontkenning/ja-nee)

_PERZISCH = str.maketrans({"ي": "ی", "ك": "ک"})


def _norm(w: str) -> str:
    """Vergelijkvorm van één woord: tekstvorm.woord + Arabische/Perzische letters gelijk."""
    return woord(w).translate(_PERZISCH)


def _lijst(bron: Dict[str, str]) -> Dict[str, frozenset]:
    return {t: frozenset(_norm(w) for w in s.split()) for t, s in bron.items()}


ONTKENNING_WOORDEN, PERSOON_WOORDEN, TIJD_WOORDEN = _lijst(_ONTKENNING), _lijst(_PERSOON), _lijst(_TIJD)


def woordvorm(a: str, b: str) -> bool:
    """Zelfde stam, andere uitgang (persoon, ontkenning, bezit, vervoeging): korktum/korktun, gitmedim/gitmedin."""
    a, b = _norm(a), _norm(b)
    if a == b:
        return False
    k = 0
    while k < min(len(a), len(b)) and a[k] == b[k]:
        k += 1
    return k >= STAM_MIN and k * 2 >= min(len(a), len(b)) and len(a) - k <= UITGANG_MAX and len(b) - k <= UITGANG_MAX


def deel_in(tekst: str, stuk: str, voorstel: Optional[str]) -> Optional[str]:
    """-> nieuwe tekst, of None als het stuk niet precies één keer voorkomt."""
    if not stuk or tekst.count(stuk) != 1:
        return None
    return tekst.replace(stuk, voorstel if voorstel is not None else stuk, 1)


def _taal(taal: Optional[str]) -> str:
    return (taal or "").split("_")[0].split("-")[0].lower()


def indeling(tekst: str, stuk: str, voorstel: Optional[str], taal: Optional[str]) -> Dict[str, Any]:
    """-> {"toon": bool, "categorie": ..., "soort": [...], "overneembaar": bool}.

    overneembaar = met één klik over te nemen (alleen betekenis/naam in een gevalideerde taal)."""
    t = _taal(taal)
    if voorstel is None:
        return {"toon": True, "categorie": SIGNALERING, "soort": [], "overneembaar": False}
    na = deel_in(tekst, stuk, voorstel)
    if na is None:
        return {"toon": False, "categorie": NIET_TE_PLAATSEN, "soort": [], "overneembaar": False}
    a_tok, b_tok = tokens(tekst, t), tokens(na, t)
    a = [x[0].translate(_PERZISCH) for x in a_tok]
    b = [x[0].translate(_PERZISCH) for x in b_tok]
    if a == b:
        return {"toon": False, "categorie": NOTATIE, "soort": [], "overneembaar": False}
    soort: set = set()
    naam = False
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        oud, nieuw = a[i1:i2], b[j1:j2]
        zichtbaar = [x[1] for x in a_tok[i1:i2]] + [x[1] for x in b_tok[j1:j2]]
        posities = list(range(i1, i2)) + list(range(j1, j2))
        for w in oud + nieuw:
            if re.search(r"\d", w):
                soort.add(GETAL_DATUM)
            ontk = ONTKENNING_WOORDEN.get(t, frozenset())
            if w in ontk or (t in AANEENSCHRIJVEND and any(w.startswith(o) for o in ontk if len(o) >= 3)):
                soort.add(ONTKENNING)
            if w in PERSOON_WOORDEN.get(t, ()):
                soort.add(PERSOON)
            if w in TIJD_WOORDEN.get(t, ()):
                soort.add(GETAL_DATUM)
        if len(oud) == len(nieuw) and any(woordvorm(x, y) for x, y in zip(oud, nieuw)):
            soort.add(WOORDVORM)
        if any(z[:1].isupper() and p > 0 for z, p in zip(zichtbaar, posities)) or \
                any(z.isupper() and len(z) > 1 for z in zichtbaar):
            naam = True
    if t not in GEVALIDEERD:
        soort.add(TAAL_NIET_GEVALIDEERD)
    if soort:
        return {"toon": True, "categorie": KRITIEK, "soort": sorted(soort), "overneembaar": False}
    return {"toon": True, "categorie": NAAM if naam else BETEKENIS, "soort": [], "overneembaar": True}


# Wat de medewerker ziet (functioneel; geen scores, nooit een persoon als oorzaak).
KOP = {
    BETEKENIS: "Mogelijke herkenningsfout",
    NAAM: "Mogelijke fout in naam of plaats",
    KRITIEK: "Controleer deze passage",
    SIGNALERING: "Mogelijke herkenningsfout",
}
UITLEG = {
    BETEKENIS: "De gesprekscontext geeft aanleiding om dit woord te controleren.",
    NAAM: "De gesprekscontext geeft aanleiding deze naam of plaats te controleren.",
    KRITIEK: "Hier staat mogelijk iets anders dan er is gezegd. Luister de opname terug voordat u iets wijzigt.",
    SIGNALERING: "De gesprekscontext geeft aanleiding deze passage te controleren.",
}
SOORT_TEKST = {ONTKENNING: "ontkenning", PERSOON: "persoon", GETAL_DATUM: "getal of datum",
               WOORDVORM: "woordvorm", TAAL_NIET_GEVALIDEERD: None}


def soort_tekst(soort: List[str]) -> Optional[str]:
    delen = [SOORT_TEKST.get(s) for s in soort if SOORT_TEKST.get(s)]
    return ", ".join(delen) or None
