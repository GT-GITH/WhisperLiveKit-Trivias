"""Tests voor whisperlivekit/tolkcontrole.py (beurten, vraag, antwoord lezen, alsnog vertaald, opslag).

Standalone (geen pytest), zoals de andere tests: python tests/test_tolkcontrole.py
Laadt de module los van het pakket; het taalmodel is een nep-object (geen netwerk).
"""

import importlib.util
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# leeg pakket-omhulsel: whisperlivekit.segment_status laden zonder whisperlivekit/__init__.py (torch)
_pkg = types.ModuleType("whisperlivekit")
_pkg.__path__ = [str(ROOT / "whisperlivekit")]
sys.modules.setdefault("whisperlivekit", _pkg)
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
    assert "minstens 4 woorden" in p and "vijfde kolom" in p


def test_lees_antwoord():
    b = T.bouw_beurten(GEHOOR, TALEN)
    tekst = ("Hier is wat ik vond:\n"
             "| Tolkbeurt | Soort | Stuk | Uitleg |\n|---|---|---|---|\n"
             "| 2 | weglating | Kunt u de tolk verstaan | vraag ontbreekt deels |\n"
             "beurt 4 | **Toevoeging** | ik versta u goed genoeg | extra\n"
             "3 | weglating | iets | 3 is geen tolkbeurt\n")
    m = T.lees_antwoord(tekst, b)
    assert [(x["tolkbeurt"], x["soort"]) for x in m][:3] == [(2, "weglating"), (4, "toevoeging"), (3, "weglating")], m
    assert m[0]["uitleg"] == "vraag ontbreekt deels" and all(x["alsnog"] is None for x in m)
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


def test_run_en_alsnog():
    T.RECORDINGS_DIR = Path(tempfile.mkdtemp())
    assert T.stand(SID) == {"status": "geen", "aantal": 0}
    llm = NepLLM("2 | weglating | Kunt u de tolk verstaan | ontbreekt |")
    uit = T.voer_uit(SID, GEHOOR, TALEN, llm, user="hm1")
    assert uit["type"] == "run_klaar", uit
    st = T.stand(SID)
    assert st["status"] == "klaar" and st["open"] == 1 and st["model"] == "nep" and st["model_antwoordde"] == "nep-1"
    assert st["prompt_versie"] == T.PROMPT_VERSIE and len(st["transcript_sha256"]) == 64
    assert st["meldingen"][0]["alsnog"] is None
    # volgende vergelijking: het stuk kwam later terug in tolkbeurt 4 -> alsnog vertaald, niet meer open
    T.voer_uit(SID, GEHOOR, TALEN, NepLLM("2 | weglating | Kunt u de tolk verstaan | ontbrak | 4"), user="hm1")
    st = T.stand(SID)
    m = st["meldingen"][0]
    assert st["open"] == 0 and m["alsnog"]["n"] == 4 and m["alsnog"]["start_ms"] == 11500, m
    # vroegere run blijft in het bestand
    assert sum(1 for g in T.laad(SID) if g["type"] == "run_klaar") == 2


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


def huidig(segs=GEHOOR, talen=TALEN):
    return T.Huidig(segs, talen)


def gecorrigeerd():
    return [dict(s, text="Evet, anlamıyorum.") if s["text"] == "Evet, anlıyorum." else s for s in GEHOOR]


def test_verouderd_per_wijziging():
    T.RECORDINGS_DIR = Path(tempfile.mkdtemp())
    T.voer_uit(SID, GEHOOR, TALEN, NepLLM("2 | weglating | Kunt u de tolk verstaan | x |"), user="hm1")
    v = lambda h: T.stand(SID, huidig=h)["verouderd"]
    assert v(huidig()) is None
    # zelfde inhoud, andere volgorde op schijf en andere witruimte: geldt nog
    assert v(huidig([dict(s, text=s["text"].replace(" ", "  ")) for s in reversed(GEHOOR)])) is None
    assert v(huidig(talen={**TALEN, "lawyer": "nl"})) is None  # kanaal zonder tekst telt niet
    assert v(huidig(gecorrigeerd())) == "gewijzigd"
    assert v(huidig(GEHOOR[:-2])) == "gewijzigd"  # tekst verdwenen
    assert v(huidig([dict(s, end_ms=s["end_ms"] + 400) for s in GEHOOR])) == "gewijzigd"  # ander audiofragment
    assert v(huidig(talen={**TALEN, "foreign_tr": "ar"})) == "gewijzigd"  # andere taal
    assert v(huidig(GEHOOR + [seg("employee", 15000, 16000, "Waar woont u?")])) == "aangevuld"  # hervat
    assert v(huidig([], {})) == "gewijzigd"  # transcript weg
    # de wijziging terugdraaien maakt hem weer geldig; de signalering is er steeds nog
    st = T.stand(SID, huidig=huidig())
    assert st["verouderd"] is None and len(st["meldingen"]) == 1 and st["status"] == "klaar"


def test_verouderd_bestaande_sessies():
    """Vergelijkingen van vóór bron_sha256: op de beurten in de opgeslagen vraag, ook als
    de opdracht erboven intussen anders luidt."""
    T.RECORDINGS_DIR = Path(tempfile.mkdtemp())
    prompt = "Een oudere opdracht.\n\n" + T._gehoordeel(T.maak_prompt(T.bouw_beurten(GEHOOR, TALEN))) + "\n"
    T.schrijf(SID, {"type": "run_gestart", "run_id": "oud", "prompt_versie": "x", "transcript_sha256": "y", "prompt": prompt})
    T.schrijf(SID, {"type": "run_klaar", "run_id": "oud", "meldingen": [{"melding_id": "m1"}]})
    T.schrijf(SID, {"type": "beoordeling", "run_id": "oud", "melding_id": "m1", "oordeel": "terecht"})  # v1-formaat
    assert T.stand(SID, huidig=huidig())["verouderd"] is None
    assert T.stand(SID, huidig=huidig(gecorrigeerd()))["verouderd"] == "gewijzigd"
    assert T.stand(SID, huidig=huidig(GEHOOR + [seg("employee", 15000, 16000, "Waar woont u?")]))["verouderd"] == "aangevuld"
    T.schrijf(SID, {"type": "run_gestart", "run_id": "kaal"})
    assert T.stand(SID, huidig=huidig())["verouderd"] == "onbekend"


def test_historie():
    T.RECORDINGS_DIR = Path(tempfile.mkdtemp())
    T.voer_uit(SID, GEHOOR, TALEN, NepLLM("2 | weglating | Kunt u de tolk verstaan | x |"), user="hm1")
    voor = T.pad(SID).read_bytes()
    T.voer_uit(SID, gecorrigeerd(), TALEN, NepLLM("geen"), user="hm2")
    T.voer_uit(SID, gecorrigeerd(), TALEN, NepLLM(fout=RuntimeError("time-out")), user="hm2")
    assert T.pad(SID).read_bytes().startswith(voor), "eerdere vergelijking is aangeraakt"
    v = T.vergelijkingen(SID, huidig=huidig(gecorrigeerd()))
    assert [x["status"] for x in v] == ["mislukt", "klaar", "klaar"]
    assert [x["verouderd"] for x in v] == [None, None, "gewijzigd"]
    assert v[2]["user"] == "hm1" and len(v[2]["meldingen"]) == 1
    assert T.stand(SID)["aantal"] == 3
    # alleen de laatste kan bezig zijn; een oudere zonder einde is afgebroken
    T.schrijf(SID, {"type": "run_gestart", "run_id": "a"})
    T.schrijf(SID, {"type": "run_gestart", "run_id": "b"})
    assert [x["status"] for x in T.vergelijkingen(SID, lopend=True)][:2] == ["bezig", "afgebroken"]


def sseg(ch, start, end, text, sessie, onz=10.0):
    """Segment met een plek op sessietijd (tijdlijn); start/end = kanaaltijd."""
    return {**seg(ch, start, end, text), "sessie_start_ms": sessie, "tijd_onzekerheid_ms": onz}


def test_sessietijd_bepaalt_volgorde():
    """Na een onderbreking op het tolkkanaal lopen de kanaaltijden uiteen: de volgorde komt
    van de sessietijd, niet van start_ms."""
    g = [sseg("employee", 0, 3000, "Waar bent u geboren?", 0),
         sseg("interpreter", 1000, 3000, "Nerede doğdunuz?", 33000),   # kanaal 1000, sessie 33000
         sseg("foreign_tr", 34000, 36000, "İzmir'de doğdum.", 34000),
         sseg("interpreter", 4000, 5000, "In Izmir.", 36000)]
    b = T.bouw_beurten(g, TALEN)
    assert [x["rol"] for x in b] == ["employee", "interpreter", "foreign", "interpreter"], b
    assert b[1]["bron"] == 1 and b[3]["bron"] == 3
    assert not any(x["volgorde_onzeker"] or x.get("bron_onzeker") for x in b), b


def test_onzekere_volgorde_niet_als_vaststaand():
    g = [sseg("employee", 0, 3000, "Waar bent u geboren?", 0),
         sseg("foreign_tr", 3000, 5000, "İzmir'de.", 3000, onz=2000.0),      # systeemklok: ±2 s
         sseg("interpreter", 3500, 5000, "Nerede doğdunuz?", 3500),
         sseg("interpreter", 9000, 10000, "In Izmir.", 9000)]
    b = T.bouw_beurten(g, TALEN)
    tolk = b[2]
    assert tolk["volgorde_onzeker"] and tolk["bron_onzeker"], tolk
    p = T.maak_prompt(b)
    assert "volgorde t.o.v. de vorige beurt niet zeker" in p, p
    m = T.lees_antwoord("3 | weglating | Waar bent u geboren | x |", b)[0]
    assert m["volgorde_onzeker"] is True, m
    # 'alsnog vertaald' alleen als 'later' zeker is. Twee tolkkanalen (zeldzaam): tussen
    # kanalen beslist de sessietijd met haar onzekerheid.
    talen2 = {**TALEN, "interpreter2": "nl"}
    b2 = T.bouw_beurten([sseg("employee", 0, 3000, "Waar bent u geboren en wanneer?", 0),
                         sseg("interpreter", 3500, 5000, "Nerede doğdunuz?", 3500),
                         sseg("foreign_tr", 5100, 5200, "Evet.", 5100),
                         sseg("interpreter2", 5300, 6000, "Ne zaman?", 5300, onz=2000.0)], talen2)
    b2[3]["rol"] = "interpreter"
    m = T.lees_antwoord("2 | weglating | en wanneer | x | 4", b2)[0]
    assert m["alsnog"] is None and m["alsnog_onzeker"]["n"] == 4, m
    # zelfde tolkkanaal: volgorde in één WAV staat vast, ook met grote onzekerheid op sessietijd
    b4 = T.bouw_beurten([sseg("employee", 0, 3000, "Waar bent u geboren en wanneer?", 0),
                         sseg("interpreter", 3500, 5000, "Nerede doğdunuz?", 3500, onz=2000.0),
                         sseg("foreign_tr", 9100, 9200, "Evet.", 9100),
                         sseg("interpreter", 5300, 6000, "Ne zaman?", 9500, onz=2000.0)], TALEN)
    m = T.lees_antwoord("2 | weglating | en wanneer | x | 4", b4)[0]
    assert m["alsnog"]["n"] == 4 and m["alsnog_onzeker"] is None, m
    b3 = T.bouw_beurten([sseg("employee", 0, 3000, "Waar bent u geboren en wanneer?", 0),
                         sseg("interpreter", 3500, 5000, "Nerede doğdunuz?", 3500),
                         sseg("employee", 6000, 6500, "Ja.", 6000),
                         sseg("interpreter", 7000, 8000, "Ne zaman?", 7000)], TALEN)
    m = T.lees_antwoord("2 | weglating | en wanneer | x | 4", b3)[0]
    assert m["alsnog"]["n"] == 4 and m["alsnog_onzeker"] is None and not m["volgorde_onzeker"], m


def test_tijd_onbekend_doet_niet_mee():
    g = [sseg("employee", 0, 3000, "Waar bent u geboren?", 0),
         {**sseg("interpreter", 0, 2000, "Nerede doğdunuz?", None), "tijd_onbekend": True},
         sseg("foreign_tr", 4000, 6000, "İzmir'de.", 4000)]
    b = T.bouw_beurten(g, TALEN)
    assert [x["rol"] for x in b] == ["employee", "foreign"], b
    T.RECORDINGS_DIR = Path(tempfile.mkdtemp())
    T.voer_uit(SID, g, TALEN, NepLLM("geen"), user="hm1", tijdlijn_sha256="abc")
    gestart = [r for r in T.laad(SID) if r["type"] == "run_gestart"][0]
    assert gestart["weggelaten_tijd_onbekend"] == 1 and gestart["tijdlijn_sha256"] == "abc", gestart


def test_verouderd_door_tijdlijn():
    """Zelfde tekst, maar de tijdlijn legt de beurten anders: verouderd ("tijdlijn"). Een
    kleine verschuiving die volgorde en koppeling niet raakt: niet verouderd."""
    T.RECORDINGS_DIR = Path(tempfile.mkdtemp())
    g = [sseg("employee", 0, 3000, "Waar bent u geboren?", 0),
         sseg("interpreter", 3500, 5000, "Nerede doğdunuz?", 3500),
         sseg("foreign_tr", 5500, 7000, "İzmir'de.", 5500),
         sseg("interpreter", 7500, 8000, "In Izmir.", 7500)]
    T.voer_uit(SID, g, TALEN, NepLLM("geen"), user="hm1", tijdlijn_sha256="v1")
    v = lambda segs: T.stand(SID, huidig=T.Huidig(segs, TALEN, "v2"))["verouderd"]
    assert v(g) is None
    assert v([dict(x, sessie_start_ms=x["sessie_start_ms"] + 3) for x in g]) is None
    anders = [dict(x) for x in g]
    anders[2]["sessie_start_ms"] = 8000          # vreemdeling nu na de tweede tolkbeurt
    assert v(anders) == "tijdlijn"
    onzeker = [dict(x) for x in g]
    onzeker[2]["tijd_onzekerheid_ms"] = 2000.0
    assert v(onzeker) == "tijdlijn"


def test_bouw_llm_cloud_alleen_met_opt_in():
    class A:
        llm_provider, llm_model, llm_backend_url, llm_api_key, llm_extern, llm_effort = (
            "anthropic", None, None, None, False, None)
    assert T.bouw_llm(A()) is None
    A.llm_provider = "openai"
    assert T.bouw_llm(A()) is None  # niets ingesteld


def test_onzekere_tekst_herkenbaar_niet_weggelaten():
    """Technische onzekerheid gaat gestructureerd mee: de tekst blijft in de vraag (niet
    uitgesloten), herkenbaar tussen ⟦ ⟧; een markering als ⟦onverstaanbaar⟧; een melding die op
    onzekere tekst steunt, zegt dat zelf (bepaald door ons, niet door het model)."""
    g = [dict(seg("employee", 0, 3000, "Waar bent u geboren?"), ai_kenmerk="technisch_ongemarkeerd"),
         dict(seg("interpreter", 3500, 6000, "Nerede doğdunuz?"), ai_kenmerk="technisch_onzeker"),
         dict(seg("foreign_tr", 6500, 8000, "İzmir'de."), ai_kenmerk="kwaliteit_onbekend"),
         dict(seg("interpreter", 8500, 9000, "[geen betrouwbare tekst]"), ai_kenmerk="technisch_onzeker",
              markering=True),
         dict(seg("employee", 9500, 11000, "Dank u wel voor het antwoord."), ai_kenmerk="menselijk_bevestigd")]
    b = T.bouw_beurten(g, TALEN)
    assert [x["onzeker"] for x in b] == [False, True, True, True, False], b
    p = T.maak_prompt(b)
    assert "⟦Nerede doğdunuz?⟧" in p and "⟦İzmir'de.⟧" in p and T.ONVERSTAANBAAR in p
    assert "[geen betrouwbare tekst]" not in p
    assert "Waar bent u geboren?" in p and "⟦Waar" not in p
    assert T.ONZEKER_UITLEG.strip() in p
    m = T.lees_antwoord("2 | weglating | Waar bent u geboren | ontbreekt |", b)
    assert m[0]["transcriptie_onzeker"] == ["tolkbeurt"], m
    # menselijk gecorrigeerd/bevestigd is niet onzeker; zonder onzekere tekst geen uitleg in de vraag
    schoon = [dict(x, ai_kenmerk="menselijk_gecorrigeerd") for x in GEHOOR]
    p2 = T.maak_prompt(T.bouw_beurten(schoon, TALEN))
    assert T.ONZEKER_UITLEG.strip() not in p2 and "⟦" not in p2
    m2 = T.lees_antwoord("2 | weglating | Kunt u de tolk verstaan | ontbreekt |", T.bouw_beurten(schoon, TALEN))
    assert m2[0]["transcriptie_onzeker"] == []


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
