"""Woordvorm voor vergelijken: hoofdletters, leestekens, i/ı, accenten en de schrijfwijze van getallen tellen
niet ("twee" = "2", "otuz beş" = "35"). Gedeeld door de contextcontrole (context_indeling.py: wat alleen
notatie verandert, wordt niet getoond) en de meetscripts in tests/e2e (nulmeting_score.py).

Puur Python.
"""

import re
import unicodedata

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
