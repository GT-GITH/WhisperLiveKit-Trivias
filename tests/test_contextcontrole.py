"""Tests voor whisperlivekit/contextcontrole.py met een nep-taalmodel: beurten, vraag, validatie, koppeling,
opslag, hergebruik, pauzeren/afbreken, afgeleide status en de gevolgen in segment_status.

Standalone: python tests/test_contextcontrole.py  (draait in een tijdelijke map)
"""

import json
import os
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_pkg = types.ModuleType("whisperlivekit")
_pkg.__path__ = [str(ROOT / "whisperlivekit")]
sys.modules.setdefault("whisperlivekit", _pkg)
os.chdir(tempfile.mkdtemp())

from whisperlivekit import contextcontrole as C  # noqa: E402
from whisperlivekit import segment_status as S  # noqa: E402
from whisperlivekit import corrections  # noqa: E402
from whisperlivekit import taalmodel as T  # noqa: E402

GOED = {"regels_versie": "kwaliteit-2", "oordeel": "geen_bijzonderheden", "reden": None, "redenen": [],
        "gevolg": "tekst_gebruikt", "signalen": {}}
AANDACHT = {**GOED, "oordeel": "aandacht", "reden": "onzekere_herkenning", "redenen": ["onzekere_herkenning"]}
TALEN = {"employee": "nl", "interpreter": "nl", "foreign_tr": "tr"}


def seg(ch, start, tekst, kwaliteit=GOED):
    return {"id": f"refresh_{start}", "channel_id": ch, "start_ms": start, "end_ms": start + 2000,
            "text_final": tekst, "text_batch": tekst, "kwaliteit": dict(kwaliteit),
            "verwerking": {"stap": "ververs", "herkomst_tekst": "ververs", "run_id": "r1"}}


def gehoor():
    return [seg("employee", 0, "Goedemiddag, ik stel u vragen."),
            seg("employee", 2500, "Was u niet boon om aangehouden te worden?"),
            seg("interpreter", 5000, "Gözaltına alınmaktan korkmadınız mı?"),
            seg("foreign_tr", 8000, "Pasaportum yoktu.", AANDACHT),
            seg("interpreter", 11000, "Ik ben geboren in Ismeer."),
            seg("employee", 14000, "Dank u wel."),
            {**seg("foreign_tr", 16000, "[geen betrouwbare tekst]"),
             "verwerking": {"stap": "ververs", "herkomst_tekst": "markering", "run_id": "r1"}}]


ANTWOORDEN = {
    "Goedemiddag, ik stel u vragen. Was u niet boon om aangehouden te worden?":
        '{"meldingen":[{"stuk":"boon","voorstel":"bang","zekerheid":"hoog"}]}',
    "Pasaportum yoktu.": 'Hier is het: {"meldingen":[{"stuk":"yoktu","voorstel":"vardı","zekerheid":"midden"}]}',
    "Ik ben geboren in Ismeer.": '{"meldingen":[{"stuk":"Ismeer","voorstel":"Izmir"}]}',
}


class NepAdapter:
    extern = False
    verwerkingswijze = "lokaal"

    def __init__(self, antwoorden=None, fout=None, wacht=None):
        self.antwoorden, self.fout, self.wacht = dict(antwoorden or ANTWOORDEN), fout, wacht
        self.vragen = []
        self.lock = threading.Lock()

    def vraag(self, opdracht):
        tekst = opdracht.bericht.rsplit("TE BEOORDELEN TEKST:\n", 1)[1]
        with self.lock:
            self.vragen.append(opdracht)
        if self.wacht is not None:
            assert self.wacht.wait(20)
        if self.fout:
            raise T.TaalmodelFout(self.fout)
        return T.Antwoord(tekst=self.antwoorden.get(tekst, '{"meldingen":[]}'), model_antwoordde="nep-1",
                          verbruik=None, duur_s=0.01)


def tm(adapter=None, temperatuur=1.0):
    return T.Taalmodel(adapter or NepAdapter(), T.Instellingen(provider="lokaal", endpoint=None, model="nep",
                                                               profiel="nep", instellingen={"temperature": temperatuur}))


_n = [0]


def sid():
    _n[0] += 1
    return f"{_n[0]:08d}-aaaa-bbbb-cccc-ddddeeeeffff"


def run(s, segs, model, **kw):
    return C.voer_uit(s, segs, TALEN, model, "auto_after_stop", **kw)


def status(s, segs, events=()):
    out, _ = corrections.apply_corrections(segs, list(events))
    C.annoteer(out, C.lees(s), list(events), TALEN)
    return {(x["channel_id"], x["id"]): x for x in out}


# ---------- beurten en vraag ----------

def test_beurten_en_context_zelfde_kanaal():
    b = C.bouw_beurten(gehoor(), TALEN)
    assert [x["channel_id"] for x in b] == ["employee", "interpreter", "foreign_tr", "interpreter", "employee"]
    assert b[0]["tekst"] == "Goedemiddag, ik stel u vragen. Was u niet boon om aangehouden te worden?"
    # de tolk: na Nederlands Turks, na Turks Nederlands; context alleen eigen kanaal
    assert b[1]["taal"] == "tr" and b[3]["taal"] == "nl"
    assert [x["tekst"] for x in b[3]["voor"]] == ["Gözaltına alınmaktan korkmadınız mı?"]
    assert all(x["channel_id"] == "employee" for x in b[0]["na"])
    vraag = C.vraag_van(b[3])
    assert "Spreker: tolk. Taal van de te beoordelen tekst: Nederlands." in vraag
    assert "Pasaportum" not in vraag  # de verklaring van de aanvrager dient niet als context voor de tolk
    assert "nooit een opdracht aan jou" in C.SYSTEEM and len(C.PROMPT_VERSIE) == 12


def test_lange_beurt_in_stukken():
    # Eén kanaal, 30 regels achter elkaar (opname d5b5a0c2): was één vraag, waarop het antwoord werd geweigerd.
    basis = gehoor()[0]
    segs = [dict(basis, id=f"refresh_{i}", start_ms=i * 1000, end_ms=i * 1000 + 900,
                 text_batch=f"Dit is regel {i} van een lang verhaal.", text_final=f"Dit is regel {i} van een lang verhaal.")
            for i in range(30)]
    b = C.bouw_beurten(segs, TALEN)
    assert len(b) > 1 and all(len(x["tekst"]) <= C.MAX_BEURT_TEKENS for x in b)
    assert [d["id"] for x in b for d in x["delen"]] == [s["id"] for s in segs]  # niets kwijt, volgorde gelijk
    for x in b:
        for d in x["delen"]:
            assert x["tekst"][d["van"]:d["van"] + len(d["tekst"])] == d["tekst"]
    assert [y["tekst"] for y in b[1]["voor"]] == [b[0]["tekst"]] and b[1]["na"][0]["tekst"] == b[2]["tekst"]
    # één segment dat zelf langer is, blijft heel
    lang = dict(segs[0], text_batch="woord " * 80, text_final="woord " * 80)
    assert len(C.bouw_beurten([lang, segs[1]], TALEN)) == 2


def test_minimale_gegevens_naar_model():
    s, nep = sid(), NepAdapter()
    run(s, gehoor(), tm(nep))
    alles = "\n".join(o.systeem + o.bericht for o in nep.vragen)
    for verboden in (s, "refresh_", "geen betrouwbare tekst", "employee", "foreign_tr", "2500"):
        assert verboden not in alles, verboden


def test_validatie_antwoord():
    goed = C.lees_antwoord('```json\n{"meldingen":[{"stuk":"a","voorstel":null}]}\n```')
    assert goed == [{"stuk": "a", "voorstel": None, "zekerheid": None}]
    for slecht in ("geen json", '{"x":1}', '{"meldingen":[{"stuk":""}]}',
                   '{"meldingen":[{"stuk":"a","voorstel":"b\\nc"}]}',
                   '{"meldingen":[{"stuk":"a","voorstel":"<script>"}]}',
                   '{"meldingen":[{"stuk":"a","voorstel":"' + "x" * 50 + '"}]}',
                   '{"meldingen":[' + ",".join(['{"stuk":"a","voorstel":"b"}'] * 6) + "]}"):
        try:
            C.lees_antwoord(slecht)
            raise AssertionError(slecht)
        except C.OngeldigAntwoord:
            pass


# ---------- run ----------

def test_run_koppeling_en_categorieen():
    s, nep = sid(), NepAdapter()
    eind = run(s, gehoor(), tm(nep))
    assert eind["type"] == "run_klaar" and eind["beoordeeld"] == 5 and eind["getoond"] == 3, eind
    st = status(s, gehoor())
    a = st[("employee", "refresh_2500")]["context"]["voorstellen"][0]
    assert a["categorie"] == "betekenis" and a["overneembaar"] and a["status"] == "open"
    assert a["overname_tekst"] == "Was u niet bang om aangehouden te worden?"
    assert a["stuk"] == {"tekst": "boon", "van": 11, "tot": 15}
    k = st[("foreign_tr", "refresh_8000")]["context"]["voorstellen"][0]
    assert k["categorie"] == "kritiek" and not k["overneembaar"] and "overname_tekst" not in k
    assert k["voorstel"] == "vardı" and k["kop"] == "Controleer deze passage"
    assert st[("interpreter", "refresh_11000")]["context"]["voorstellen"][0]["categorie"] == "naam"
    assert st[("employee", "refresh_0")]["context"]["status"] == "geen"
    assert "context" not in st[("foreign_tr", "refresh_16000")]  # markering niet beoordeeld
    regels = [json.loads(x) for x in C.pad(s).read_text(encoding="utf-8").splitlines()]
    gestart = regels[0]
    assert gestart["type"] == "run_gestart" and gestart["taalmodel"]["model"] == "nep"
    assert gestart["prompt_versie"] == C.PROMPT_VERSIE and gestart["variant"]["beurten_voor"] == 3
    beurt = next(r for r in regels if r["type"] == "beurt_beoordeeld" and r["voorstellen"])
    for veld in ("vraag_sleutel", "beurt_sha256", "context", "segmenten", "antwoord", "duur_s", "ts"):
        assert veld in beurt, veld


def test_niet_te_plaatsen_grens_beschermd_notatie():
    s = sid()
    segs = [seg("employee", 0, "Ik zag hem."), seg("employee", 2000, "Hij zag mij."),
            seg("employee", 4000, "Ik woon in Ter Apel.")]
    antwoorden = {"Ik zag hem. Hij zag mij. Ik woon in Ter Apel.":
                  '{"meldingen":[{"stuk":"zag","voorstel":"zei"},{"stuk":"hem. Hij","voorstel":"hem, hij"},'
                  '{"stuk":"Ter Apel","voorstel":"ter Apel"},{"stuk":"Amsterdam","voorstel":"Rotterdam"}]}'}
    eind = run(s, segs, tm(NepAdapter(antwoorden)))
    assert eind["onderdrukt"] == {"niet_te_plaatsen": 2, "notatie": 1}, eind
    st = status(s, segs)
    v = st[("employee", "refresh_0")]["context"]["voorstellen"]
    assert len(v) == 1 and v[0]["categorie"] == "signalering" and v[0]["voorstel"] is None  # over de grens
    assert st[("employee", "refresh_4000")]["context"]["status"] == "geen"


def test_beschermd_segment_niet_beoordeeld():
    s = sid()
    segs = gehoor()
    ev = corrections.append_event(s, {"type": "correction", "channel_id": "foreign_tr", "start_ms": 8000,
                                      "end_ms": 10000, "segment_id": "refresh_8000",
                                      "original_text": "Pasaportum yoktu.", "new_text": "Pasaportum yoktu.",
                                      "kind": "akkoord"})
    out, _ = corrections.apply_corrections(segs, [ev])
    nep = NepAdapter()
    eind = run(s, out, tm(nep))
    assert eind["beoordeeld"] == 4 and not any("Pasaportum" in o.bericht.rsplit("TE BEOORDELEN", 1)[1]
                                                for o in nep.vragen)


def test_hergebruik_alleen_bij_gelijke_invoer_en_instellingen():
    s, nep = sid(), NepAdapter()
    run(s, gehoor(), tm(nep))
    assert len(nep.vragen) == 5
    nep2 = NepAdapter()
    eind = run(s, gehoor(), tm(nep2))
    assert len(nep2.vragen) == 0 and eind["hergebruikt"] == 5, eind  # alles gelijk: niets opnieuw gevraagd
    segs = gehoor()
    segs[5]["text_final"] = "Dank u wel, tot ziens."  # context van de medewerker verandert
    nep3 = NepAdapter()
    run(s, segs, tm(nep3))
    assert len(nep3.vragen) == 2, [o.bericht[-60:] for o in nep3.vragen]  # beide medewerkerbeurten
    nep4 = NepAdapter()
    run(s, gehoor(), tm(nep4, temperatuur=0.5))
    assert len(nep4.vragen) == 5  # andere modelinstelling: nooit een oud antwoord


def test_mislukt_nooit_als_geen_melding():
    s = sid()
    eind = run(s, gehoor(), tm(NepAdapter(fout="taalmodel niet bereikbaar (URLError)")))
    assert eind["type"] == "run_mislukt" and eind["mislukt"] == 5
    st = status(s, gehoor())
    assert st[("employee", "refresh_2500")]["context"]["status"] == "mislukt"
    assert not S.segment_status(st[("employee", "refresh_2500")])["aandachtspunt"]
    s2 = sid()
    run(s2, gehoor(), tm(NepAdapter({"Pasaportum yoktu.": "Ik denk dat het klopt."})))
    regels = [json.loads(x) for x in C.pad(s2).read_text(encoding="utf-8").splitlines()]
    m = [r for r in regels if r["type"] == "beurt_mislukt"]
    assert len(m) == 1 and "onleesbaar" in m[0]["reden"] and m[0]["antwoord"]


def test_pauze_en_afbreken():
    s, wacht = sid(), threading.Event()
    nep = NepAdapter(wacht=wacht)
    pauze = {"aan": True}
    stop = {"reden": None}
    uit = {}
    t = threading.Thread(target=lambda: uit.update(run(s, gehoor(), tm(nep), pauze=lambda: pauze["aan"],
                                                       stop=lambda: stop["reden"], max_parallel=2)))
    t.start()
    time.sleep(1.2)
    assert nep.vragen == [], "vraag gesteld tijdens pauze"
    pauze["aan"] = False
    for _ in range(50):
        if nep.vragen:
            break
        time.sleep(0.05)
    assert len(nep.vragen) == 2  # max_parallel
    stop["reden"] = "nieuwe_ververs"
    wacht.set()
    t.join(10)
    assert uit["type"] == "run_afgebroken" and uit["reden"] == "nieuwe_ververs", uit
    regels = [json.loads(x) for x in C.pad(s).read_text(encoding="utf-8").splitlines()]
    assert regels[-1]["type"] == "run_afgebroken" and not any(r["type"] == "beurt_beoordeeld" for r in regels)
    assert C.open_runs(s) == []


def test_voortgang_schatting_en_hergebruik_eerst():
    """Voorstellen tellen mee zodra een stuk klaar is; een schatting pas na drie echte antwoorden; wat al
    beantwoord was komt bij een volgende run als eerste terug."""
    s = sid()
    gezien = []
    orig = C.schrijf

    def schrijf(session_id, ev):
        uit = orig(session_id, ev)
        gezien.append((ev["type"], bool(ev.get("hergebruikt_van")), C.stand(session_id)))
        return uit
    C.schrijf = schrijf
    try:
        run(s, gehoor(), tm(), max_parallel=1)
        eerste = [st for t, _h, st in gezien if t == "beurt_beoordeeld"]
        assert [st["beoordeeld"] for st in eerste] == [1, 2, 3, 4, 5]
        assert eerste[0]["status"] == "bezig" and max(st["voorstellen"] for st in eerste[:-1]) > 0
        assert [st["nog_ongeveer_s"] is None for st in eerste] == [True, True, False, False, True]
        gezien.clear()
        anders = gehoor()
        anders[0]["text_final"] = anders[0]["text_batch"] = "Een heel andere eerste zin van de medewerker."
        run(s, anders, tm(), max_parallel=1)
        hergebruikt = [h for t, h, _st in gezien if t == "beurt_beoordeeld"]
        assert any(hergebruikt) and not all(hergebruikt)
        assert hergebruikt == sorted(hergebruikt, reverse=True), hergebruikt
    finally:
        C.schrijf = orig
    assert C._nog_ongeveer_s({"max_parallel": 10}, [{"duur_s": 60.0}] * 3, 103) == 660
    assert C._nog_ongeveer_s({}, [{"duur_s": 0.0, "hergebruikt_van": "x"}] * 9, 20) is None


def test_verwijderd_schrijft_niets_meer():
    s, wacht = sid(), threading.Event()
    nep = NepAdapter(wacht=wacht)
    uit = {}
    t = threading.Thread(target=lambda: uit.update(run(s, gehoor(), tm(nep))))
    t.start()
    for _ in range(50):
        if nep.vragen:
            break
        time.sleep(0.05)
    C.blokkeer(s)
    C.pad(s).unlink()
    wacht.set()
    t.join(10)
    assert not C.pad(s).exists() and uit["reden"] == "verwijderd", uit


# ---------- afgeleide status ----------

def _corr(s, segment, nieuw, kind=None, **extra):
    return corrections.append_event(s, {"type": "correction", "channel_id": segment["channel_id"],
                                        "start_ms": segment["start_ms"], "end_ms": segment["end_ms"],
                                        "segment_id": segment["id"], "original_text": segment["text_final"],
                                        "new_text": nieuw, "kind": kind, **extra})


def test_verouderd_per_toets_en_besluiten():
    s = sid()
    run(s, gehoor(), tm())
    vid = status(s, gehoor())[("employee", "refresh_2500")]["context"]["voorstellen"][0]["voorstel_id"]
    # tekst: een nieuwe Ververs gaf andere tekst op dezelfde plek
    segs = gehoor()
    segs[1]["text_final"] = "Was u niet bang om aangehouden te worden?"
    v = status(s, segs)[("employee", "refresh_2500")]["context"]["voorstellen"][0]
    assert v["status"] == "verouderd" and "herkende tekst" in v["verouderd"][0], v
    # context: een buurbeurt van dezelfde spreker is gecorrigeerd -> een advies blijft gewoon staan
    ev = _corr(s, gehoor()[5], "Dank u wel, tot ziens.")
    x = status(s, gehoor(), [ev])[("employee", "refresh_2500")]
    assert x["context"]["voorstellen"][0]["status"] == "open" and S.segment_status(x)["aandachtspunt"], x["context"]
    # ... ook als de regel ernaast in DEZELFDE beurt is verbeterd
    zelfde = gehoor()[0]
    assert zelfde["channel_id"] == "employee"
    ev = _corr(s, zelfde, "Een verbeterde eerste regel.")
    assert status(s, gehoor(), [ev])[("employee", "refresh_2500")]["context"]["status"] == "open"
    # ... maar in modus automatisch niet: daar wordt niets toegepast op grond van oude context
    s2 = sid()
    run(s2, gehoor(), tm(), modus=C.MODUS_AUTOMATISCH)
    ev = _corr(s2, gehoor()[5], "Dank u wel, tot ziens.")
    v = status(s2, gehoor(), [ev])[("employee", "refresh_2500")]["context"]["voorstellen"][0]
    assert v["status"] == "verouderd" and any("omliggende" in r for r in v["verouderd"]), v
    # taal
    talen = dict(TALEN, employee="en")
    out, _ = corrections.apply_corrections(gehoor(), [])
    C.annoteer(out, C.lees(s), [], talen)
    assert out[1]["context"]["voorstellen"][0]["status"] == "verouderd"
    # menselijk: akkoord op het segment zelf
    ev = _corr(s, gehoor()[1], gehoor()[1]["text_final"], kind="akkoord")
    assert status(s, gehoor(), [ev])[("employee", "refresh_2500")]["context"]["voorstellen"][0]["status"] == "verouderd"
    # overgenomen
    ev = _corr(s, gehoor()[1], "Was u niet bang om aangehouden te worden?",
               contextvoorstel={"voorstel_id": vid, "context_run_id": "x", "besluit": "overgenomen"})
    x = status(s, gehoor(), [ev])[("employee", "refresh_2500")]
    assert x["context"]["status"] == "overgenomen" and S.segment_status(x)["vinkje"]
    # genegeerd, en ongedaan maken zet het weer open
    neg = corrections.append_event(s, {"type": "contextvoorstel", "besluit": "genegeerd", "voorstel_id": vid})
    assert status(s, gehoor(), [neg])[("employee", "refresh_2500")]["context"]["status"] == "genegeerd"
    undo = corrections.append_event(s, {"type": "undo", "target": neg["event_id"]})
    assert status(s, gehoor(), [neg, undo])[("employee", "refresh_2500")]["context"]["status"] == "open"


def test_twee_voorstellen_op_een_regel():
    """Eén van de twee behandelen laat het andere staan, geplaatst op de verbeterde tekst; ongedaan maken klopt."""
    regel = "Met wie woon je nu in Eskiseer?"
    segs = lambda: [seg("employee", 0, regel)]  # noqa: E731
    s = sid()
    run(s, segs(), tm(NepAdapter({regel: '{"meldingen":[{"stuk":"woon je nu","voorstel":"woonde u toen"},'
                                         '{"stuk":"Eskiseer","voorstel":"Eskişehir"}]}'})))
    k = ("employee", "refresh_0")
    een, twee = status(s, segs())[k]["context"]["voorstellen"]
    ref = lambda v, b="overgenomen": {"voorstel_id": v["voorstel_id"], "context_run_id": "x", "besluit": b}  # noqa: E731
    e1 = _corr(s, segs()[0], "Met wie woonde u toen in Eskiseer?", contextvoorstel=ref(een))
    x = status(s, segs(), [e1])[k]
    v1, v2 = x["context"]["voorstellen"]
    assert (v1["status"], v2["status"], x["context"]["status"]) == ("overgenomen", "open", "open"), x["context"]
    tekst = "Met wie woonde u toen in Eskiseer?"
    assert tekst[v2["stuk"]["van"]:v2["stuk"]["tot"]] == "Eskiseer"
    assert (v2.get("overname_tekst") or v2.get("mogelijk_tekst")) == "Met wie woonde u toen in Eskişehir?"
    st = S.segment_status(x)
    assert st["aandachtspunt"] and st["aandacht_context"] and not st["vinkje"] and st["tekst"] == tekst
    assert S.ai_kenmerk(st) == S.AI_ONZEKER
    # het tweede ook: klaar, beide als overgenomen herleidbaar
    e2 = _corr(s, segs()[0], "Met wie woonde u toen in Eskişehir?", contextvoorstel=ref(twee), supersedes=e1["event_id"])
    x = status(s, segs(), [e1, e2])[k]
    assert [v["status"] for v in x["context"]["voorstellen"]] == ["overgenomen", "overgenomen"]
    assert S.segment_status(x)["vinkje"] and not S.segment_status(x)["aandachtspunt"]
    # de tweede ongedaan maken: het tweede voorstel staat weer open, het eerste blijft overgenomen
    undo = corrections.append_event(s, {"type": "undo", "target": e2["event_id"]})
    x = status(s, segs(), [e1, e2, undo])[k]
    assert [v["status"] for v in x["context"]["voorstellen"]] == ["overgenomen", "open"]
    # het tweede negeren sluit de regel ook
    neg = corrections.append_event(s, {"type": "contextvoorstel", "besluit": "genegeerd", "voorstel_id": twee["voorstel_id"]})
    st = S.segment_status(status(s, segs(), [e1, neg])[k])
    assert st["vinkje"] and not st["aandachtspunt"]
    # zelf beide tegelijk verbeterd, "tekst klopt" en "geen spraak": niets blijft open
    beide = _corr(s, segs()[0], "Met wie woonde u in Eskişehir?", contextvoorstel=ref(een, "zelf_gecorrigeerd"))
    akk = _corr(s, segs()[0], regel, kind="akkoord")
    stil = _corr(s, segs()[0], "", kind="geen_spraak")
    for e in (beide, akk, stil):
        x = status(s, segs(), [e])[k]
        assert "open" not in [v["status"] for v in x["context"]["voorstellen"]], (e["kind"], x["context"])
        assert S.segment_status(x)["vinkje"]
    # staat het stuk er na de verbetering twee keer (of als deel van een ander woord), dan niet te plaatsen
    for t in ("Eskiseer, ik bedoel Eskiseer?", "Woonde u in Eskiseeroord?"):
        x = status(s, segs(), [_corr(s, segs()[0], t)])[k]
        assert x["context"]["voorstellen"][1]["status"] == "verouderd", t


def test_negeren_blijft_na_nieuwe_run_en_is_geen_akkoord():
    s = sid()
    run(s, gehoor(), tm())
    k = status(s, gehoor())[("foreign_tr", "refresh_8000")]
    vid = k["context"]["voorstellen"][0]["voorstel_id"]
    neg = corrections.append_event(s, {"type": "contextvoorstel", "besluit": "genegeerd", "voorstel_id": vid})
    run(s, gehoor(), tm())  # nieuwe run, zelfde voorstel: zelfde id, beslissing blijft
    k = status(s, gehoor(), [neg])[("foreign_tr", "refresh_8000")]
    st = S.segment_status(k)
    assert k["context"]["status"] == "genegeerd"
    # technisch aandachtspunt blijft open; geen vinkje, geen akkoord
    assert st["aandachtspunt"] and st["aandacht_technisch"] and not st["aandacht_context"] and not st["vinkje"]
    assert st["beoordeling"] == "niet_beoordeeld"


def test_een_aandachtspunt_en_ai_zonder_alternatief():
    s = sid()
    run(s, gehoor(), tm())
    st = status(s, gehoor())
    k = S.segment_status(st[("foreign_tr", "refresh_8000")])
    assert k["aandachtspunt"] and k["aandacht_technisch"] and k["aandacht_context"]  # één punt, twee redenen
    alleen_ctx = S.segment_status(st[("employee", "refresh_2500")])
    assert alleen_ctx["aandachtspunt"] and not alleen_ctx["aandacht_technisch"]
    ai = S.ai_invoer(list(st.values()))
    rij = next(r for r in ai if r["start_ms"] == 2500)
    assert rij["ai_kenmerk"] == "technisch_onzeker" and rij["context_signaal"] == "betekenis"
    assert rij["text"] == "Was u niet boon om aangehouden te worden?"
    assert "bang" not in json.dumps(ai, ensure_ascii=False) and "vardı" not in json.dumps(ai, ensure_ascii=False)
    assert S.tel([S.segment_status(x) for x in st.values() if S.is_text_segment(x)])["context_open"] == 3


def test_momentopname():
    s = sid()
    run(s, gehoor(), tm())
    m = C.momentopname(s)
    assert C.momentopname_klopt(s, m) == "ok"
    C.schrijf(s, {"type": "run_gestart", "run_id": "later"})  # aangroeien mag
    assert C.momentopname_klopt(s, m) == "ok" and len(C.lees(s, m["bytes"])) < len(C.lees(s))
    data = C.pad(s).read_bytes()
    C.pad(s).write_bytes(data.replace(b"bang", b"bank", 1))
    assert C.momentopname_klopt(s, m) == "GEWIJZIGD"


# ---------- modus automatisch (ADR-003, 2026-12-22) ----------

def test_automatisch_past_alle_geldige_voorstellen_toe():
    s = sid()
    run(s, gehoor(), tm(), modus=C.MODUS_AUTOMATISCH)
    gestart = C.lees(s)[0]
    assert gestart["modus"] == "automatisch" and gestart["auto_versie"] == C.AUTO_VERSIE
    st = status(s, gehoor())
    gewoon = st[("employee", "refresh_2500")]
    g = S.segment_status(gewoon)
    # tekst aangepast, machinetekst ongemoeid, geen aandachtspunt, geen vinkje, geen menselijke beoordeling
    assert g["tekst"] == "Was u niet bang om aangehouden te worden?"
    assert gewoon["text_final"] == "Was u niet boon om aangehouden te worden?"
    assert not g["aandachtspunt"] and not g["vinkje"] and g["beoordeling"] == "niet_beoordeeld"
    assert g["context_auto"]["herkend"] == "Was u niet boon om aangehouden te worden?"
    assert g["context_auto"]["wijzigingen"][0]["herkend"] == "boon"
    assert gewoon["context"]["status"] == "automatisch" and gewoon["context"]["modus"] == "automatisch"
    # kritiek (vardı) en naam (Izmir) ook toegepast; kritiek blijft een aandachtspunt
    k = S.segment_status(st[("foreign_tr", "refresh_8000")])
    assert k["tekst"] == "Pasaportum vardı." and k["aandacht_context"] and k["context_auto"]["kritiek"]
    n = S.segment_status(st[("interpreter", "refresh_11000")])
    assert n["tekst"] == "Ik ben geboren in Izmir." and not n["aandachtspunt"]
    assert "overname_tekst" not in gewoon["context"]["voorstellen"][0]
    # AI krijgt altijd de herkende tekst mee
    ai = {r["start_ms"]: r for r in S.ai_invoer(list(st.values()))}
    assert ai[11000]["ai_kenmerk"] == "contextueel_aangepast" and ai[11000]["herkend"] == "Ik ben geboren in Ismeer."
    assert ai[8000]["ai_kenmerk"] == "technisch_onzeker" and ai[8000]["herkend"] == "Pasaportum yoktu."
    assert ai[0].get("herkend") is None
    assert S.tel([S.segment_status(x) for x in st.values() if S.is_text_segment(x)])["context_automatisch"] == 3


def test_advies_blijft_gelijk_en_modus_geldt_per_run():
    s = sid()
    run(s, gehoor(), tm())  # standaard advies
    st = status(s, gehoor())
    assert all("context_auto" not in x for x in st.values())
    assert st[("employee", "refresh_2500")]["context"]["status"] == "open"
    # een latere run in automatisch verandert alleen vanaf die run; ook omgekeerd blijft een run wat hij was
    run(s, gehoor(), tm(), modus=C.MODUS_AUTOMATISCH)
    assert S.effective_text(status(s, gehoor())[("employee", "refresh_2500")]).endswith("bang om aangehouden te worden?")
    bytes_na_auto = C.momentopname(s)["bytes"]
    run(s, gehoor(), tm())  # weer advies
    assert "context_auto" not in status(s, gehoor())[("employee", "refresh_2500")]
    out, _ = corrections.apply_corrections(gehoor(), [])
    C.annoteer(out, C.lees(s, bytes_na_auto), [], TALEN)  # bevroren begin (Vaststellen): blijft automatisch
    assert out[1]["context_auto"]["tekst"] == "Was u niet bang om aangehouden te worden?"


def test_model_ziet_nooit_automatische_tekst():
    s, nep = sid(), NepAdapter()
    run(s, gehoor(), tm(), modus=C.MODUS_AUTOMATISCH)
    out, _ = corrections.apply_corrections(gehoor(), [])
    C.annoteer(out, C.lees(s), [], TALEN)
    run(s, out, tm(nep), modus=C.MODUS_AUTOMATISCH)  # tweede run krijgt geannoteerde segmenten
    # precies dezelfde vragen als de eerste run (alles hergebruikt): de aanpassingen zaten niet in de invoer
    assert nep.vragen == []
    tweede = [e for e in C.lees(s) if e.get("type") == "beurt_beoordeeld"][5:]
    assert len(tweede) == 5 and all(e.get("hergebruikt_van") for e in tweede)
    assert status(s, gehoor())[("employee", "refresh_2500")]["context"]["status"] == "automatisch"  # geen verouderd


def test_terugdraaien_mens_wint_en_ongedaan_maken():
    s = sid()
    run(s, gehoor(), tm(), modus=C.MODUS_AUTOMATISCH)
    x = status(s, gehoor())[("employee", "refresh_2500")]
    vid = x["context"]["voorstellen"][0]["voorstel_id"]
    terug = corrections.append_event(s, {
        "type": "contextvoorstel", "besluit": "teruggedraaid", "voorstel_id": vid, "channel_id": "employee",
        "segment_id": "refresh_2500", "original_text": x["text_final"], "context_auto": x["context_auto"]})
    y = status(s, gehoor(), [terug])[("employee", "refresh_2500")]
    sy = S.segment_status(y)
    assert sy["tekst"] == x["text_final"] and sy["context_auto"] is None and not sy["aandachtspunt"]
    assert y["context"]["status"] == "teruggedraaid" and not sy["vinkje"]
    run(s, gehoor(), tm(), modus=C.MODUS_AUTOMATISCH)  # nieuwe run: blijft teruggedraaid
    assert S.effective_text(status(s, gehoor(), [terug])[("employee", "refresh_2500")]) == x["text_final"]
    undo = corrections.append_event(s, {"type": "undo", "target": terug["event_id"]})
    assert S.effective_text(status(s, gehoor(), [terug, undo])[("employee", "refresh_2500")]).endswith("bang om aangehouden te worden?")
    # akkoord op de automatisch aangepaste tekst: menselijk, tekst blijft de aangepaste
    ak = _corr(s, gehoor()[1], "Was u niet bang om aangehouden te worden?", kind="akkoord")
    z = S.segment_status(status(s, gehoor(), [ak])[("employee", "refresh_2500")])
    assert z["tekst"] == "Was u niet bang om aangehouden te worden?" and z["vinkje"] and z["context_auto"] is None
    # een eigen correctie wint
    eigen = _corr(s, gehoor()[1], "Was u niet bezorgd?")
    assert S.segment_status(status(s, gehoor(), [eigen])[("employee", "refresh_2500")])["tekst"] == "Was u niet bezorgd?"


def test_overlappende_voorstellen_een_toegepast():
    s = sid()
    antw = dict(ANTWOORDEN)
    antw["Ik ben geboren in Ismeer."] = ('{"meldingen":[{"stuk":"in Ismeer","voorstel":"in Izmir"},'
                                         '{"stuk":"Ismeer","voorstel":"Izmir"},{"stuk":"ben","voorstel":"was"}]}')
    run(s, gehoor(), tm(NepAdapter(antw)), modus=C.MODUS_AUTOMATISCH)
    x = status(s, gehoor())[("interpreter", "refresh_11000")]
    assert S.effective_text(x) == "Ik was geboren in Izmir."
    st = {v["stuk"]["tekst"]: v["status"] for v in x["context"]["voorstellen"]}
    assert st == {"in Ismeer": "automatisch", "Ismeer": "open", "ben": "automatisch"}, st
    assert x["context"]["status"] == "open"  # het overlappende voorstel blijft een gewoon voorstel


def test_praktijkrapport_gedrag_en_kwaliteit_apart():
    s = sid()
    run(s, gehoor(), tm(), modus=C.MODUS_AUTOMATISCH)
    st = status(s, gehoor())
    a = st[("employee", "refresh_2500")]
    terug = corrections.append_event(s, {
        "type": "contextvoorstel", "besluit": "teruggedraaid", "voorstel_id": a["context_auto"]["voorstellen"][0],
        "channel_id": "employee", "segment_id": "refresh_2500", "original_text": a["text_final"],
        "context_auto": a["context_auto"]})
    n = st[("interpreter", "refresh_11000")]
    ak = _corr(s, gehoor()[4], "Ik ben geboren in Izmir.", kind="akkoord",
               bij_beoordeling={"context_auto": S.segment_status(n)["context_auto"]})
    events = [terug, ak]
    st = status(s, gehoor(), events)
    r = C.praktijkrapport([S.segment_status(x) for x in st.values() if S.is_text_segment(x)], events)
    assert r["gedrag"]["teruggedraaid"]["aantal"] == 1 and r["gedrag"]["akkoord_op_aanpassing"]["aantal"] == 1
    assert r["gedrag"]["niet_beoordeeld"]["aantal"] == 1  # vardı: staat er nog, niemand heeft iets gedaan
    k = r["kwaliteit_volgens_medewerker"]
    assert (k["juist"], k["onjuist"], k["niet_beoordeeld"]) == (1, 1, 1)  # niet beoordeeld telt nooit als juist
    assert r["aandachtspunten"]["automatisch_kritiek"] == 1


if __name__ == "__main__":
    n = 0
    for naam, f in list(globals().items()):
        if naam.startswith("test_") and callable(f):
            f()
            n += 1
            print("OK  ", naam)
    print(f"{n} tests geslaagd")
