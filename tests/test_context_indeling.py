"""Tests voor whisperlivekit/context_indeling.py: wat een contextvoorstel is en of het met één klik over te nemen is.

Standalone (geen pytest): python tests/test_context_indeling.py
"""

import importlib.util
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_pkg = types.ModuleType("whisperlivekit")
_pkg.__path__ = [str(ROOT / "whisperlivekit")]
sys.modules.setdefault("whisperlivekit", _pkg)
spec = importlib.util.spec_from_file_location("whisperlivekit.context_indeling", ROOT / "whisperlivekit" / "context_indeling.py")
CI = importlib.util.module_from_spec(spec)
sys.modules["whisperlivekit.context_indeling"] = CI
spec.loader.exec_module(CI)

# (tekst, stuk, voorstel, taal, categorie, overneembaar). Regressievoorbeelden fase 0 + opdrachtgever.
GEVALLEN = [
    ("Çok korktum.", "korktum", "korktun", "tr", "kritiek", False),
    ("Benim bir sorum var.", "sorum", "sorun", "tr", "kritiek", False),
    ("Oraya gitmedim.", "gitmedim", "gitmedin", "tr", "kritiek", False),
    ("Dün geldim.", "geldim", "geldin", "tr", "kritiek", False),
    ("Anlamadım.", "Anlamadım", "Anladım", "tr", "kritiek", False),
    ("Pasaportum yoktu.", "yoktu", "vardı", "tr", "kritiek", False),
    ("Hayır, gitmedim.", "Hayır", "Evet", "tr", "kritiek", False),
    ("Was u niet boon om aangehouden te worden?", "boon", "bang", "nl", "betekenis", True),
    ("Ik ben geboren in Ismeer.", "Ismeer", "Izmir", "nl", "naam", True),
    ("Het gaat heel stroberig.", "stroberig", "stroperig", "nl", "betekenis", True),
    ("Ik had geen paspoort.", "geen", "een", "nl", "kritiek", False),
    ("Ik ben in 2019 vertrokken.", "2019", "2018", "nl", "kritiek", False),
    ("Ik ben in maart vertrokken.", "maart", "mei", "nl", "kritiek", False),
    ("Hij heeft mij geslagen.", "mij", "hem", "nl", "kritiek", False),
    ("Ik ben in Ter Apel geweest.", "Ter Apel", "ter Apel", "nl", "notatie", False),
    ("Ik heb twee broers.", "twee", "2", "nl", "notatie", False),
    ("Hij zei het.", "zei", None, "nl", "signalering", False),
    ("Hij zei het, hij zei het.", "zei", "zag", "nl", "niet_te_plaatsen", False),
    # Arabisch en Perzisch: lijsten aanwezig, nog niet gevalideerd -> nooit één klik
    ("لم أذهب إلى هناك", "لم", "لن", "ar", "kritiek", False),
    ("ذهبت إلى السوق", "السوق", "البيت", "ar", "kritiek", False),
    ("من به بازار رفتم", "رفتم", "نرفتم", "fa", "kritiek", False),
    ("من به بازار رفتم", "بازار", "خانه", "fa", "kritiek", False),
    ("Hij kwam gisteren.", "kwam", "ging", None, "kritiek", False),  # taal onbekend: voorzichtig
]


def test_gevallen():
    fout = []
    for tekst, stuk, v, taal, cat, een_klik in GEVALLEN:
        uit = CI.indeling(tekst, stuk, v, taal)
        if uit["categorie"] != cat or uit["overneembaar"] != een_klik:
            fout.append((stuk, v, taal, uit))
    assert not fout, fout


def test_alleen_notatie_verborgen():
    for tekst, stuk, v, taal, cat, _ in GEVALLEN:
        uit = CI.indeling(tekst, stuk, v, taal)
        assert uit["toon"] == (cat not in ("notatie", "niet_te_plaatsen")), (stuk, uit)


def test_gelijkenis_verbergt_niet():
    """Sterk gelijkende woorden met een andere betekenis worden getoond (besluit 2026-12-22)."""
    for a, b in (("korktum", "korktun"), ("sorum", "sorun"), ("gitmedim", "gitmedin"), ("geldim", "geldin")):
        uit = CI.indeling(f"{a}.", a, b, "tr")
        assert uit["toon"] and uit["categorie"] == "kritiek" and "woordvorm" in uit["soort"], (a, uit)


def test_teksten_zonder_scores():
    for cat in ("betekenis", "naam", "kritiek", "signalering"):
        assert CI.KOP[cat] and CI.UITLEG[cat]
        assert "%" not in CI.UITLEG[cat] and "tolk" not in CI.UITLEG[cat].lower()
    assert CI.soort_tekst(["ontkenning", "taal_niet_gevalideerd"]) == "ontkenning"
    assert CI.soort_tekst(["taal_niet_gevalideerd"]) is None


if __name__ == "__main__":
    n = 0
    for naam, f in list(globals().items()):
        if naam.startswith("test_") and callable(f):
            f()
            n += 1
            print("OK  ", naam)
    print(f"{n} tests geslaagd")
