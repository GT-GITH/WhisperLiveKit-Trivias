"""Namenbank: bij een verschil tussen spreker en tolk de kandidaat-namen zoeken die verkeerd verstaan kunnen zijn.

Zoals named entity correction elders: kandidaten op klank uit een naslaglijst (plaatsnamen, GeoNames; plus namen uit de
sessie, zoals de hoormedewerker). Twee waarborgen tegen het gelijktrekken van een echte tolkfout:
- een kandidaat telt alleen als de ANDERE kant die naam noemt (het verschil moet erdoor verdwijnen), en
- de kandidaat wordt nooit overgenomen: hij gaat als alternatief naar de audiozeef, die beslist.
Vergelijken zonder accenten en hoofdletters (Diyarbakir = Diyarbakır).
"""
import difflib
import re
import unicodedata
from pathlib import Path

HIER = Path(__file__).resolve().parent
MIN_GELIJK = 0.75   # klankovereenkomst (difflib, op letters zonder accenten)
MIN_IN_WOORD = 4    # naam als deel van een aan elkaar geschreven woord ("Halavarto" -> "hala Varto"): minimaal zo lang


def vouw(s):
    s = unicodedata.normalize("NFKD", s.replace("ı", "i").replace("İ", "I"))
    return re.sub(r"[^a-z0-9 ]", "", "".join(c for c in s if not unicodedata.combining(c)).lower())


def plaatsnamen(pad=HIER / "plaatsnamen_tr.txt"):
    return [r for r in pad.read_text(encoding="utf-8").splitlines() if r and not r.startswith("#")]


def _noemt(tekst, naam):
    return re.search(rf"(^| ){re.escape(vouw(naam))}", vouw(tekst)) is not None


def kandidaat_tekst(tekst, andere, namen):
    """tekst met elke herkende naam vervangen door de best passende naam die de andere kant noemt; None als er niets
    te vervangen is. Werkt op 1 of 2 woorden (achtervoegsel na een apostrof blijft staan: Varta'da -> Varto'da)."""
    namen = [n for n in namen if len(vouw(n).replace(" ", "")) >= 3 and _noemt(andere, n)]
    woorden, uit, i, veranderd = tekst.split(), [], 0, False
    while i < len(woorden):
        best = None
        for k in (2, 1):
            stuk = woorden[i:i + k]
            if len(stuk) < k:
                continue
            kaal = " ".join(stuk).rstrip(".,;:?!")
            leesteken = " ".join(stuk)[len(kaal):]
            kern, _, achter = kaal.partition("'")
            v = vouw(kern).replace(" ", "")
            for n in namen:
                vn = vouw(n).replace(" ", "")
                if v == vn or (k == 2 and " " not in n):
                    continue  # staat er al (alleen accenten/hoofdletters anders); 2 woorden alleen voor namen van 2 woorden
                score = difflib.SequenceMatcher(None, v, vn).ratio()
                nieuw = n
                if score < MIN_GELIJK and len(vn) >= MIN_IN_WOORD and vn in v and v.endswith(vn):
                    score, nieuw = 0.99, kern[:len(kern) - len(vn)].rstrip() + " " + n  # Halavarto -> Hala Varto
                if score >= MIN_GELIJK and (best is None or score > best[0]):
                    best = (score, k, nieuw + ("'" + achter if achter else "") + leesteken)
        if best:
            uit.append(best[2])
            i += best[1]
            veranderd = True
        else:
            uit.append(woorden[i])
            i += 1
    return " ".join(uit) if veranderd else None
