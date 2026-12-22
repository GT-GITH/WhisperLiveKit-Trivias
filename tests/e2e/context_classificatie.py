"""Fase 0 contextcontrole: deterministische indeling van een contextvoorstel (prototype, nog niet in de app).

Uitgangspunt (besluit opdrachtgever 2026-12-22): tekstuele gelijkenis is GEEN reden om een voorstel te
verbergen. Kleine verschillen (korktum/korktun, sorum/sorun) kunnen de betekenis omdraaien. Daarom:

- verborgen ("notatie") alleen als het voorstel na normalisatie niets verandert: hoofdletters, leestekens,
  spaties, schrijfwijze van getallen (whisperlivekit/tekstvorm.tokens);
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
import importlib.util
import sys
import types
from pathlib import Path

# De indeling zelf staat in de app (whisperlivekit/context_indeling.py); dit script meet met precies die
# code. Pakket als lege module laden: whisperlivekit/__init__ trekt torch mee.
_ROOT = Path(__file__).resolve().parents[2]
_pkg = types.ModuleType("whisperlivekit")
_pkg.__path__ = [str(_ROOT / "whisperlivekit")]
sys.modules.setdefault("whisperlivekit", _pkg)
_spec = importlib.util.spec_from_file_location("whisperlivekit.context_indeling",
                                               _ROOT / "whisperlivekit" / "context_indeling.py")
CI = importlib.util.module_from_spec(_spec)
sys.modules["whisperlivekit.context_indeling"] = CI
_spec.loader.exec_module(CI)

VERSIE, deel_in, woordvorm = CI.VERSIE, CI.deel_in, CI.woordvorm


def _norm(t):
    """Zoals de oude regel (20c421a) vergeleek: alleen kleine letters."""
    return t.lower().replace("i̇", "i")


def indeling(tekst, stuk, voorstel, taal):
    return CI.indeling(tekst, stuk, voorstel, taal)


def oude_regel(tekst, stuk, voorstel, taal):
    """Ter vergelijking: de regel uit het voorstel van 20c421a (gelijkenis >= 0,8 verbergen tenzij lijst)."""
    i = indeling(tekst, stuk, voorstel, taal)
    if not i["toon"] or voorstel is None:
        return i
    zonder_vorm = [s for s in i["soort"] if s != CI.WOORDVORM]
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
