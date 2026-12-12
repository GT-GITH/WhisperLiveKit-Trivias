"""Tests voor whisperlivekit/tolkcontrole.py (beurten, vraag, antwoord lezen, opslag).

Standalone (geen pytest), zoals de andere tests: python tests/test_tolkcontrole.py
Laadt de module los van het pakket; het taalmodel is een nep-object (geen netwerk).
"""

import importlib.util
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("tolkcontrole", ROOT / "whisperlivekit" / "tolkcontrole.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)

SID = "0000aaaa-1111-2222-3333-444455556666"
TALEN = {"employee": "nl", "interpreter": "nl", "foreign_tr": "tr"}


def seg(ch, start, end, text):
    return {"channel_id": ch, "start_ms": start, "end_ms": end, "text": text}


GEHOOR = [
    seg("employee", 0, 3000, "Goedemorgen, mijn naam is Van Dijk."),
    seg("employee", 3100, 5000, "Kunt u de tolk verstaan?"),
    seg("interpreter", 5500, 9000, "Günaydın, benim adım Van Dijk. Tercümanı anlıyor musunuz?"),
    seg("foreign_tr", 9500, 11000, "Evet, anlıyorum."),
    seg("interpreter", 11500, 12500, "Ja, ik versta u."),
    seg("employee", 13000, 14000, ""),  # leeg segment telt niet
]


class NepLLM:
    def __init__(self, tekst=None, fout=None):
        self.tekst, self.fout, self.vragen = tekst, fout, []

    def beschrijving(self):
        return {"aanbieder": "test", "model": "nep", "extern": False, "effort": None}

    def vraag(self, prompt):
        self.vragen.append(prompt)
        if self.fout:
            raise self.fout
        return {"tekst": self.tekst, "model_antwoordde": "nep-1", "verbruik": None}


def test_beurten():
    b = T.bouw_beurten(GEHOOR, TALEN)
    assert [x["rol"] for x in b] == ["employee", "interpreter", "foreign", "interpreter"], b
    assert b[0]["text"] == "Goedemorgen, mijn naam is Van Dijk. Kunt u de tolk verstaan?"
    assert (b[0]["start_ms"], b[0]["end_ms"]) == (0, 5000)
    assert b[1]["bron"] == 1 and b[1]["taal"] == "tr"
    assert b[3]["bron"] == 3 and b[3]["taal"] == "nl"


def test_prompt():
    p = T.maak_prompt(T.bouw_beurten(GEHOOR, TALEN))
    assert "de hoormedewerker (Nederlands), de vreemdeling (Turks) en de tolk" in p, p[:400]
    assert "[beurt 2] tolk (Turks), vertaalt beurt 1: Günaydın" in p
    assert "[beurt 3] vreemdeling (Turks): Evet, anlıyorum." in p
    assert "minstens 4 woorden" in p


def test_lees_antwoord():
    b = T.bouw_beurten(GEHOOR, TALEN)
    tekst = ("Hier is wat ik vond:\n"
             "| Tolkbeurt | Soort | Stuk | Uitleg |\n|---|---|---|---|\n"
             "| 2 | weglating | Kunt u de tolk verstaan | vraag ontbreekt deels |\n"
             "beurt 4 | **Toevoeging** | ik versta u goed genoeg | extra\n"
             "3 | weglating | iets | 3 is geen tolkbeurt\n")
    m = T.lees_antwoord(tekst, b)
    assert [(x["tolkbeurt"], x["soort"]) for x in m] == [(2, "weglating"), (4, "toevoeging"), (3, "weglating")], m
    assert m[0]["spreker"]["n"] == 1 and m[0]["tolk"]["channel_id"] == "interpreter"
    assert m[0]["spreker"]["start_ms"] == 0 and m[0]["tolk"]["end_ms"] == 9000
    assert m[2]["beurt_onbekend"] and m[2]["spreker"] is None
    assert T.lees_antwoord("geen", b) == []
    assert T.lees_antwoord("Geen.", b) == []
    # echt antwoord van Claude op een schoon gehoor (2026-12-12): "geen" bovenaan, lange uitleg erna
    assert T.lees_antwoord("**geen**\n\nIn geen enkele tolkbeurt ontbreekt een stuk. " + "Uitleg. " * 60, b) == []
    for slecht in ["", "Ik heb het gehoor bekeken en het viel me op dat de tolk goed werk deed. " * 8,
                   "Ik zie geen grote problemen, maar beurt 4 mist misschien iets."]:
        try:
            T.lees_antwoord(slecht, b)
        except T.OnleesbaarAntwoord:
            continue
        raise AssertionError(f"onleesbaar antwoord geaccepteerd: {slecht[:40]!r}")


def test_run_en_beoordeling():
    T.RECORDINGS_DIR = Path(tempfile.mkdtemp())
    assert T.stand(SID) == {"status": "geen"}
    llm = NepLLM("2 | weglating | Kunt u de tolk verstaan | ontbreekt")
    uit = T.voer_uit(SID, GEHOOR, TALEN, llm, user="hm1")
    assert uit["type"] == "run_klaar", uit
    st = T.stand(SID)
    assert st["status"] == "klaar" and st["open"] == 1 and st["model"] == "nep" and st["model_antwoordde"] == "nep-1"
    assert st["prompt_versie"] == T.PROMPT_VERSIE and len(st["transcript_sha256"]) == 64
    mid = st["meldingen"][0]["melding_id"]
    for fout in [("onzin", None), ("opnieuw_gevraagd", None)]:
        try:
            T.beoordeel(SID, st["run_id"], mid, fout[0], "hm1", opnieuw_om_ms=fout[1])
        except ValueError:
            continue
        raise AssertionError(f"fout oordeel geaccepteerd: {fout}")
    T.beoordeel(SID, st["run_id"], mid, "terecht", "hm1")
    T.beoordeel(SID, st["run_id"], mid, "opnieuw_gevraagd", "hm2", opnieuw_om_ms=61000, toelichting=" vraag herhaald ")
    st = T.stand(SID)
    bo = st["meldingen"][0]["beoordeling"]
    assert st["open"] == 0 and bo["oordeel"] == "opnieuw_gevraagd" and bo["opnieuw_om_ms"] == 61000
    assert bo["user"] == "hm2" and bo["toelichting"] == "vraag herhaald"
    # geschiedenis blijft: beide beoordelingen staan in het bestand
    assert sum(1 for g in T.laad(SID) if g["type"] == "beoordeling") == 2
    # een nieuwe run maakt oordelen over de oude run ongeldig
    T.voer_uit(SID, GEHOOR, TALEN, NepLLM("geen"), user="hm1")
    try:
        T.beoordeel(SID, st["run_id"], mid, "terecht", "hm1")
    except LookupError:
        pass
    else:
        raise AssertionError("oordeel op een oude run geaccepteerd")
    assert T.stand(SID)["meldingen"] == []


def test_mislukt_en_afgebroken():
    T.RECORDINGS_DIR = Path(tempfile.mkdtemp())
    uit = T.voer_uit(SID, GEHOOR, TALEN, NepLLM(fout=RuntimeError("time-out")), user="hm1")
    assert uit["type"] == "run_mislukt" and uit["fout"] == "time-out"
    assert T.stand(SID)["status"] == "mislukt"
    uit = T.voer_uit(SID, GEHOOR, TALEN, NepLLM("Ik weet het niet goed, het is lastig. " * 20), user="hm1")
    assert uit["type"] == "run_mislukt" and uit["antwoord"], uit
    # zonder tolkbeurten: geen vraag aan het model
    llm = NepLLM("geen")
    uit = T.voer_uit(SID, [seg("employee", 0, 1000, "Hallo")], TALEN, llm, user="hm1")
    assert uit["type"] == "run_mislukt" and not llm.vragen
    # gestart zonder einde: bezig als hij loopt, anders afgebroken (serverherstart)
    T.schrijf(SID, {"type": "run_gestart", "run_id": "x1"})
    assert T.stand(SID)["status"] == "afgebroken"
    assert T.stand(SID, lopend=True)["status"] == "bezig"


def test_bouw_llm_cloud_alleen_met_opt_in():
    class A:
        llm_provider, llm_model, llm_backend_url, llm_api_key, llm_extern, llm_effort = (
            "anthropic", None, None, None, False, None)
    assert T.bouw_llm(A()) is None
    A.llm_provider = "openai"
    assert T.bouw_llm(A()) is None  # niets ingesteld


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"OK   {name}")
            except Exception as e:  # noqa: BLE001
                fails += 1
                print(f"FAIL {name}: {e!r}")
    sys.exit(1 if fails else 0)
