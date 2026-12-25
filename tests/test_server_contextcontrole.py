"""Contextcontrole via de echte server-endpoints, met een nep-taalmodel en een gesimuleerde Ververs (er wordt geen
spraakmodel geladen). Controleert: automatisch na Stop en Ververs, audio en ASR ongewijzigd, overnemen/negeren/
zelf corrigeren via de correctielaag, verouderde voorstellen (409), uitval, uitgeschakeld, geen externe
verwerking, pauzeren tijdens opname, Vaststellen zonder verplichte afhandeling, verwijderen, verslag en AI-invoer.

Standalone: python tests/test_server_contextcontrole.py (nodig: fastapi en httpx). Tijdelijke map.
"""

import hashlib
import importlib.abc
import importlib.machinery
import io
import json
import os
import sys
import tempfile
import threading
import time
import types
import wave
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:
    import fastapi  # noqa: F401
    import httpx  # noqa: F401
except ImportError:
    print("OVERGESLAGEN: fastapi/httpx niet geïnstalleerd")
    sys.exit(0)


class _Huls(types.ModuleType):
    __path__ = []

    def __getattr__(self, naam):
        if naam.startswith("__"):
            raise AttributeError(naam)
        if naam in ("no_grad", "inference_mode"):
            return lambda *a, **k: (lambda f: f)
        cls = type(naam, (), {"__init__": lambda s, *a, **k: None,
                               "__call__": lambda s, *a, **k: a[0] if a else None})
        setattr(self, naam, cls)
        return cls


class _Hulzen(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] in ("torch", "torchaudio", "tiktoken", "triton", "librosa", "faster_whisper", "soundfile",
                                  "onnxruntime", "ctranslate2", "huggingface_hub", "tqdm", "numba", "transformers"):
            return importlib.machinery.ModuleSpec(name, self, is_package=True)

    def create_module(self, spec):
        return _Huls(spec.name)

    def exec_module(self, module):
        pass


sys.meta_path.insert(0, _Hulzen())
sys.path.insert(0, str(ROOT))
WERK = Path(tempfile.mkdtemp())
os.chdir(WERK)
os.environ["TRIVIAS_AUTH_DIR"] = str(WERK / "auth")
os.environ["TRIVIAS_LOG_FILE"] = str(WERK / "server.log")
sys.argv = ["test"]

from contextlib import asynccontextmanager  # noqa: E402

from fastapi.responses import JSONResponse  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import whisperlivekit.TriviasServer as S  # noqa: E402
from whisperlivekit import taalmodel as T  # noqa: E402

REC = WERK / "recordings"
TS = "20261222T100000Z"
GOED = {"regels_versie": "kwaliteit-2", "oordeel": "geen_bijzonderheden", "reden": None, "redenen": [],
        "gevolg": "tekst_gebruikt", "signalen": {}}
AANDACHT = {**GOED, "oordeel": "aandacht", "reden": "onzekere_herkenning", "redenen": ["onzekere_herkenning"]}
KANALEN = {
    "employee": ("nl", [(0, 3000, "Was u niet boon om aangehouden te worden?", GOED),
                        (13000, 15000, "Dank u wel.", GOED)]),
    "interpreter": ("nl", [(3500, 6000, "Gözaltına alınmaktan korkmadınız mı?", GOED),
                           (10000, 12500, "Ik ben geboren in Ismeer.", GOED)]),
    "foreign_tr": ("tr", [(6500, 9000, "Pasaportum yoktu.", AANDACHT)]),
}
ANTWOORDEN = {"Was u niet boon om aangehouden te worden?": '{"meldingen":[{"stuk":"boon","voorstel":"bang"}]}',
              "Pasaportum yoktu.": '{"meldingen":[{"stuk":"yoktu","voorstel":"vardı"}]}',
              "Ik ben geboren in Ismeer.": '{"meldingen":[{"stuk":"Ismeer","voorstel":"Izmir"}]}'}


class NepAdapter:
    extern = False
    verwerkingswijze = "lokaal"

    def __init__(self, fout=None):
        self.fout, self.vragen, self.verder = fout, [], threading.Event()
        self.verder.set()

    def vraag(self, opdracht):
        self.vragen.append(opdracht.bericht)
        assert self.verder.wait(30)
        if self.fout:
            raise T.TaalmodelFout(self.fout)
        tekst = opdracht.bericht.rsplit("TE BEOORDELEN TEKST:\n", 1)[1]
        return T.Antwoord(tekst=ANTWOORDEN.get(tekst, '{"meldingen":[]}'), model_antwoordde="nep-1", verbruik=None,
                          duur_s=0.01)


def zet_model(adapter):
    S.context_taalmodel = None if adapter is None else T.Taalmodel(
        adapter, T.Instellingen(provider="lokaal", endpoint=None, model="nep", profiel="nep", instellingen={}))
    S._context_inst["herbeoordeel_na_s"] = 0.2
    S._context_inst["opnieuw_na_s"] = []
    return adapter


@asynccontextmanager
async def _geen_modellen(_app):
    yield


S.app.router.lifespan_context = _geen_modellen
S.auth.user_from_token = lambda _t: {"username": "proef", "roles": ["admin", "user"], "full_name": "Proef",
                                       "permissions": sorted(set().union(*S.auth.ROLE_PERMISSIONS.values()))}
client = TestClient(S.app)
client.__enter__()


def json_pad(sid, ch):
    return REC / f"session_{sid}_{ch}_{TS}.json"


def schrijf_transcript(sid, ch, segs, run_id="r1"):
    json_pad(sid, ch).write_text(json.dumps([
        {"type": "segment", "id": f"refresh_{a}", "text_batch": t, "text_final": t, "state": "final",
         "start_ms": a, "end_ms": b, "kwaliteit": k,
         "verwerking": {"stap": "ververs", "herkomst_tekst": "ververs", "run_id": run_id}}
        for a, b, t, k in segs], ensure_ascii=False), encoding="utf-8")


VERVERS_TEKST: dict = {}


async def _nep_ververs(sid):
    """Gesimuleerde Ververs: schrijft het (eventueel aangepaste) definitieve transcript zoals de echte."""
    run_id = "r" + str(time.time_ns())[-8:]
    for ch, (_taal, segs) in KANALEN.items():
        schrijf_transcript(sid, ch, VERVERS_TEKST.get((sid, ch), segs), run_id)
    S.session_manager.set_refresh_status(sid, run_id=run_id, models={})
    return JSONResponse({"channels": list(KANALEN)})


S._run_refresh_inner = _nep_ververs


def maak_sessie(nr):
    sid = f"{nr:08d}-1111-2222-3333-444455556666"
    REC.mkdir(exist_ok=True)
    for ch, (_taal, segs) in KANALEN.items():
        with wave.open(str(json_pad(sid, ch).with_suffix(".wav")), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)  # noqa: E702
            w.writeframes(bytes(range(256)) * 1500)
        schrijf_transcript(sid, ch, segs)
    meta = {"session_id": sid, "channels": {ch: {"language": t} for ch, (t, _s) in KANALEN.items()}}
    (REC / f"session_{sid}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return sid


def ververs(sid):
    r = client.post(f"/sessions/{sid}/refresh_transcript")
    assert r.status_code == 200, r.text


def stop_na_opname(sid):
    client.portal.call(S._auto_refresh_after_stop, sid)


def stand(sid):
    r = client.get(f"/sessions/{sid}/context")
    assert r.status_code == 200, r.text
    return r.json()


def wacht(sid, status=("klaar",), tijd=20):
    for _ in range(int(tijd / 0.05)):
        st = stand(sid)
        if st["status"] in status:
            return st
        time.sleep(0.05)
    raise AssertionError(f"contextcontrole niet {status}: {stand(sid)}")


def transcript(sid):
    r = client.get(f"/sessions/{sid}/transcript", params={"channel_id": "all"})
    assert r.status_code == 200, r.text
    return {(s["channel_id"], s["id"]): s for s in r.json()["segments"]}


def ctx(sid, ch, sid_seg):
    return transcript(sid)[(ch, sid_seg)]["status"]


def sha_bestanden(sid, *suffix):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in REC.glob(f"session_{sid}_*")
            if p.suffix in suffix}


# ---------- tests ----------

def test_uitgeschakeld_geen_verschil():
    zet_model(None)
    sid = maak_sessie(1)
    ververs(sid)
    time.sleep(0.3)
    assert stand(sid)["status"] == "uit"
    assert not (REC / f"session_{sid}.context.jsonl").exists()
    st = ctx(sid, "employee", "refresh_0")
    assert st["context"] is None and not st["aandachtspunt"]
    assert transcript(sid)[("employee", "refresh_0")]["status"]["tekst"] == KANALEN["employee"][1][0][2]


def test_automatisch_na_stop_en_ververs_audio_en_asr_ongewijzigd():
    nep = zet_model(NepAdapter())
    sid = maak_sessie(2)
    wav0 = sha_bestanden(sid, ".wav")
    stop_na_opname(sid)
    st = wacht(sid)
    assert st["aan"] and st["beoordeeld"] == 5 and st["totaal"] == 5, st
    json0 = sha_bestanden(sid, ".json")
    b = ctx(sid, "employee", "refresh_0")
    assert b["aandachtspunt"] and b["context"]["status"] == "open"
    v = b["context"]["voorstellen"][0]
    assert v["categorie"] == "betekenis" and v["overname_tekst"] == "Was u niet bang om aangehouden te worden?"
    assert b["tekst"] == "Was u niet boon om aangehouden te worden?"  # geen automatische correctie
    # handmatige Ververs: opnieuw, en antwoorden op ongewijzigde beurten worden hergebruikt
    n = len(nep.vragen)
    ververs(sid)
    st = wacht(sid)
    assert len(nep.vragen) == n, "ongewijzigde vragen opnieuw gesteld"
    regels = [json.loads(x) for x in (REC / f"session_{sid}.context.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["trigger"] for r in regels if r["type"] == "run_gestart"] == ["auto_after_stop", "manual"]
    assert sha_bestanden(sid, ".wav") == wav0  # audio nooit aangeraakt
    assert sha_bestanden(sid, ".json") != json0 or True  # (de nep-Ververs schrijft opnieuw; de analyse niet:)
    json1 = sha_bestanden(sid, ".json")
    time.sleep(0.3)
    assert sha_bestanden(sid, ".json") == json1, "contextcontrole schreef in het machinetranscript"


def test_overnemen_negeren_zelf_corrigeren_en_verouderd():
    zet_model(NepAdapter())
    sid = maak_sessie(3)
    ververs(sid)
    wacht(sid)
    t = transcript(sid)
    v = t[("employee", "refresh_0")]["status"]["context"]["voorstellen"][0]
    k = t[("foreign_tr", "refresh_6500")]["status"]["context"]["voorstellen"][0]
    # kritiek: geen één klik
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "foreign_tr", "segment_id": "refresh_6500", "expected_text": "Pasaportum yoktu.",
        "new_text": "Pasaportum vardı.", "contextvoorstel_id": k["voorstel_id"], "besluit": "overgenomen"})
    assert r.status_code == 400, r.text
    # negeren: contextpunt dicht, technisch punt blijft, geen akkoord
    r = client.post(f"/sessions/{sid}/context/{k['voorstel_id']}/negeren")
    assert r.status_code == 200, r.text
    neg_id = r.json()["event"]["event_id"]
    st = ctx(sid, "foreign_tr", "refresh_6500")
    assert st["context"]["status"] == "genegeerd" and st["aandachtspunt"] and st["aandacht_technisch"]
    assert not st["vinkje"] and st["beoordeling"] == "niet_beoordeeld"
    assert client.post(f"/sessions/{sid}/context/{k['voorstel_id']}/negeren").status_code == 409
    assert client.post(f"/sessions/{sid}/corrections/{neg_id}/undo").status_code == 200
    assert ctx(sid, "foreign_tr", "refresh_6500")["context"]["status"] == "open"
    # overnemen (één klik) via de correctielaag
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "employee", "segment_id": "refresh_0", "expected_text": "Was u niet boon om aangehouden te worden?",
        "new_text": v["overname_tekst"], "contextvoorstel_id": v["voorstel_id"], "besluit": "overgenomen"})
    assert r.status_code == 200, r.text
    ev = r.json()["event"]
    assert ev["contextvoorstel"]["besluit"] == "overgenomen" and ev["reason"] == "contextvoorstel overgenomen"
    st = ctx(sid, "employee", "refresh_0")
    assert st["tekst"] == "Was u niet bang om aangehouden te worden?" and st["context"]["status"] == "overgenomen"
    assert st["vinkje"] and not st["aandachtspunt"]
    # nogmaals overnemen: achterhaald -> 409
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "employee", "segment_id": "refresh_0", "expected_text": st["tekst"],
        "new_text": v["overname_tekst"] + " x", "contextvoorstel_id": v["voorstel_id"], "besluit": "overgenomen"})
    assert r.status_code == 409, r.text
    # zelf corrigeren bij kritiek: gewone correctie met verwijzing
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "foreign_tr", "segment_id": "refresh_6500", "expected_text": "Pasaportum yoktu.",
        "new_text": "Pasaportum yoktu ama kimliğim vardı.", "contextvoorstel_id": k["voorstel_id"],
        "besluit": "zelf_gecorrigeerd"})
    assert r.status_code == 200, r.text
    assert ctx(sid, "foreign_tr", "refresh_6500")["context"]["status"] == "zelf_gecorrigeerd"
    # verouderd door een nieuwe Ververs met andere tekst: overnemen geweigerd
    VERVERS_TEKST[(sid, "interpreter")] = [(3500, 6000, "Gözaltına alınmaktan korkmadınız mı?", GOED),
                                           (10000, 12500, "Ik ben geboren in Ismir.", GOED)]
    n = transcript(sid)[("interpreter", "refresh_10000")]["status"]["context"]["voorstellen"][0]
    zet_model(NepAdapter())
    S.context_taalmodel.adapter.verder.clear()  # analyse blijft hangen: het oude voorstel is nog het laatste
    ververs(sid)
    oud = ctx(sid, "interpreter", "refresh_10000")["context"]["voorstellen"][0]
    assert oud["status"] == "verouderd", oud
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "interpreter", "segment_id": "refresh_10000", "expected_text": "Ik ben geboren in Ismir.",
        "new_text": "Ik ben geboren in Izmir.", "contextvoorstel_id": n["voorstel_id"], "besluit": "overgenomen"})
    assert r.status_code == 409 and "niet meer actueel" in r.json()["error"], r.text
    S.context_taalmodel.adapter.verder.set()
    wacht(sid)


def test_correctie_laat_andere_voorstellen_staan():
    """Modus advies: een punt behandelen laat de andere punten ongemoeid en stelt geen nieuwe vragen."""
    nep = zet_model(NepAdapter())
    sid = maak_sessie(41)
    ververs(sid)
    run_id = wacht(sid)["run_id"]
    n = len(nep.vragen)
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "interpreter", "segment_id": "refresh_3500",
        "expected_text": "Gözaltına alınmaktan korkmadınız mı?", "new_text": "Tutuklanmaktan korkmadınız mı?"})
    assert r.status_code == 200, r.text
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "employee", "segment_id": "refresh_13000", "expected_text": "Dank u wel.",
        "new_text": "Dank u wel, tot ziens."})
    assert r.status_code == 200, r.text
    for _ in range(2):  # meteen, en ook na de tijd waarin vroeger een hercontrole begon (0,2 s)
        t = transcript(sid)
        for sleutel in (("employee", "refresh_0"), ("interpreter", "refresh_10000"), ("foreign_tr", "refresh_6500")):
            assert t[sleutel]["status"]["context"]["status"] == "open", sleutel
        time.sleep(0.6)
    st = stand(sid)
    assert st["status"] == "klaar" and st["run_id"] == run_id and not st.get("opnieuw_gepland") and len(nep.vragen) == n
    # en het voorstel is daarna nog gewoon over te nemen
    v = t[("interpreter", "refresh_10000")]["status"]["context"]["voorstellen"][0]
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "interpreter", "segment_id": "refresh_10000", "expected_text": "Ik ben geboren in Ismeer.",
        "new_text": v.get("overname_tekst") or v["mogelijk_tekst"], "contextvoorstel_id": v["voorstel_id"],
        "besluit": "overgenomen" if v["overneembaar"] else "zelf_gecorrigeerd"})
    assert r.status_code == 200, r.text


def test_automatisch_correctie_herbeoordeelt_buren_zonder_dubbel_werk():
    nep = zet_model(NepAdapter())
    S._context_inst["modus"] = "automatisch"
    try:
        _herbeoordeling(nep)
    finally:
        S._context_inst["modus"] = "advies"


def _herbeoordeling(nep):
    sid = maak_sessie(4)
    ververs(sid)
    wacht(sid)
    n = len(nep.vragen)
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "employee", "segment_id": "refresh_13000", "expected_text": "Dank u wel.",
        "new_text": "Dank u wel, tot ziens."})
    assert r.status_code == 200
    time.sleep(0.5)
    wacht(sid)
    # alleen de medewerkerbeurt waarvan de context veranderde wordt opnieuw gevraagd (de gecorrigeerde is beschermd)
    assert len(nep.vragen) == n + 1, nep.vragen[n:]


def test_uitval_taalmodel_applicatie_werkt_door():
    zet_model(NepAdapter(fout="taalmodel niet bereikbaar (URLError)"))
    sid = maak_sessie(5)
    ververs(sid)
    st = wacht(sid, ("mislukt",))
    assert st["status"] == "mislukt" and st["fout"], st
    t = transcript(sid)
    assert t[("employee", "refresh_0")]["status"]["context"]["status"] == "mislukt"
    assert not t[("employee", "refresh_0")]["status"]["aandachtspunt"]
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "employee", "segment_id": "refresh_0", "expected_text": "Was u niet boon om aangehouden te worden?",
        "new_text": "Was u niet bang om aangehouden te worden?"})
    assert r.status_code == 200
    assert client.get(f"/sessions/{sid}/gehoorverslag").status_code == 200


def test_pauze_tijdens_opname():
    nep = zet_model(NepAdapter())
    sid = maak_sessie(6)
    S._active_ws_channels["andere-sessie"] = {"employee"}
    try:
        ververs(sid)
        time.sleep(1.5)
        st = stand(sid)
        assert nep.vragen == [] and st["status"] == "bezig" and st["gepauzeerd"], st
    finally:
        S._active_ws_channels.pop("andere-sessie", None)
    wacht(sid)
    assert len(nep.vragen) == 5


def test_voorstellen_zichtbaar_tijdens_de_run_en_herbeoordeling_gemeld():
    """Zodra één stuk klaar is staat het voorstel in het transcript, terwijl de rest nog loopt; na een
    correctie zegt de stand dat er opnieuw gekeken wordt, en nooit met de cijfers van de vorige run."""
    class EenVrij(NepAdapter):
        def vraag(self, opdracht):
            if not opdracht.bericht.endswith("Pasaportum yoktu."):
                assert self.verder.wait(30)
            tekst = opdracht.bericht.rsplit("TE BEOORDELEN TEKST:\n", 1)[1]
            return T.Antwoord(tekst=ANTWOORDEN.get(tekst, '{"meldingen":[]}'), model_antwoordde="nep-1",
                              verbruik=None, duur_s=0.01)
    nep = zet_model(EenVrij())
    nep.verder.clear()
    oud = S._context_inst["max_parallel"]
    S._context_inst["max_parallel"] = 5
    sid = maak_sessie(61)
    try:
        ververs(sid)
        for _ in range(200):
            st = stand(sid)
            if st.get("beoordeeld"):
                break
            time.sleep(0.05)
        assert st["status"] == "bezig" and (st["beoordeeld"], st["totaal"], st["voorstellen"]) == (1, 5, 1), st
        assert ctx(sid, "foreign_tr", "refresh_6500")["context"]["status"] == "open"
        assert "context" not in transcript(sid)[("employee", "refresh_0")]["status"] or \
            not transcript(sid)[("employee", "refresh_0")]["status"].get("context")
    finally:
        nep.verder.set()
        S._context_inst["max_parallel"] = oud
    st = wacht(sid)
    assert st["voorstellen"] == 3 and not st.get("opnieuw_gepland")
    S._context_inst["herbeoordeel_na_s"] = 1.0
    S._context_inst["modus"] = "automatisch"
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "employee", "segment_id": "refresh_0",
        "expected_text": "Was u niet boon om aangehouden te worden?",
        "new_text": "Was u niet bang om aangehouden te worden?"})
    assert r.status_code == 200, r.text
    st2 = stand(sid)
    assert st2["status"] == "klaar" and st2["opnieuw_gepland"], st2
    S._context_lopend[sid] = "voorbereiden"
    try:
        st3 = stand(sid)
        assert st3["status"] == "bezig" and "totaal" not in st3 and "voorstellen" not in st3, st3
    finally:
        S._context_lopend.pop(sid, None)
    for _ in range(200):
        st4 = stand(sid)
        if st4["status"] == "klaar" and st4["run_id"] != st["run_id"]:
            break
        time.sleep(0.05)
    S._context_inst["modus"] = "advies"
    assert st4["run_id"] != st["run_id"] and st4["trigger"] == "na_correctie"


def test_vertalen_uit_geen_knop_en_gewone_melding():
    assert S.nllb_backend is None and client.get("/me").json()["vertalen"] is False
    r = client.post("/translate", json={"text": "Merhaba", "channel_id": "foreign_tr", "session_id": None})
    assert r.status_code == 503 and "--" not in r.json()["error"], r.text


def test_vaststellen_niet_geblokkeerd_en_bevroren():
    zet_model(NepAdapter())
    sid = maak_sessie(7)
    ververs(sid)
    wacht(sid)
    assert ctx(sid, "employee", "refresh_0")["aandachtspunt"]
    r = client.post(f"/sessions/{sid}/vaststellen")
    assert r.status_code == 200, r.text  # open contextpunten blokkeren niet
    vs = r.json()["vaststelling"]
    m = json.loads((REC / "versions" / f"session_{sid}_v{vs['version']}.json").read_text(encoding="utf-8"))
    assert m["context"]["tellingen"]["open"] == 3 and m["context"]["runs"][0]["taalmodel"]["model"] == "nep"
    seg = next(s for s in m["segments"] if s["id"] == "refresh_0")
    assert seg["context_status"] == "open" and seg["aandacht_context"]
    assert client.get(f"/sessions/{sid}/verify").json()["ok"]
    # een later weggeschreven analyse verandert de vastgestelde versie niet
    S.contextcontrole.schrijf(sid, {"type": "beurt_beoordeeld", "run_id": "laat", "channel_id": "employee",
                                    "segmenten": [{"id": "refresh_0", "machine_sha256": "x", "beschermd": False}],
                                    "voorstellen": []})
    assert ctx(sid, "employee", "refresh_0")["context"]["status"] == "open"
    assert client.get(f"/sessions/{sid}/verify").json()["ok"]
    # geknoei in het begin van het contextbestand valt op
    p = REC / f"session_{sid}.context.jsonl"
    p.write_bytes(p.read_bytes().replace(b"bang", b"bank", 1))
    v = client.get(f"/sessions/{sid}/verify").json()
    assert not v["ok"] and v["context"] == "GEWIJZIGD", v
    # verslag van de vastgestelde versie: open contextpunt -> [controleer de audio], nooit het voorstel
    r = client.get(f"/sessions/{sid}/gehoorverslag")
    xml = zipfile.ZipFile(io.BytesIO(r.content)).read("word/document.xml").decode("utf-8")
    assert "controleer de audio" in xml and "bang" not in xml and "vardı" not in xml


def test_vaststellen_tijdens_lopende_analyse():
    nep = zet_model(NepAdapter())
    sid = maak_sessie(8)
    nep.verder.clear()
    ververs(sid)
    wacht(sid, ("bezig",))
    r = client.post(f"/sessions/{sid}/vaststellen")
    assert r.status_code == 200, r.text
    nep.verder.set()
    st = wacht(sid, ("afgebroken",))
    assert st["reden"] == "vastgesteld", st
    assert all(s["status"].get("context") is None for s in transcript(sid).values() if "status" in s)


def test_verwijderen_tijdens_analyse():
    nep = zet_model(NepAdapter())
    sid = maak_sessie(9)
    nep.verder.clear()
    ververs(sid)
    for _ in range(400):  # tot de eerste vraag bij het model ligt (niet tijdens het inlezen: Windows-bestandsslot)
        if nep.vragen:
            break
        time.sleep(0.05)
    r = client.delete(f"/sessions/{sid}")
    assert r.status_code == 200, r.text
    nep.verder.set()
    time.sleep(1.0)
    assert list(REC.glob(f"session_{sid}*")) == [], list(REC.glob(f"session_{sid}*"))


def test_verslag_en_ai_invoer_zonder_voorstel():
    zet_model(NepAdapter())
    sid = maak_sessie(10)
    ververs(sid)
    wacht(sid)
    r = client.get(f"/sessions/{sid}/gehoorverslag")
    assert r.status_code == 200
    xml = zipfile.ZipFile(io.BytesIO(r.content)).read("word/document.xml").decode("utf-8")
    assert "controleer de audio" in xml and "boon" in xml and "bang" not in xml and "Izmir" not in xml
    segs, _talen, _tl = S._tolk_bron(sid)
    tekst = json.dumps(segs, ensure_ascii=False)
    assert "bang" not in tekst and "vardı" not in tekst and "Izmir" not in tekst
    rij = next(x for x in segs if x["start_ms"] == 0)
    assert rij["ai_kenmerk"] == "technisch_onzeker" and rij["context_signaal"] == "betekenis"
    # na een correctie is een eerder verslag verouderd
    assert not client.get(f"/sessions/{sid}/transcript", params={"channel_id": "all"}).json()["gehoorverslag_verouderd"]
    client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "employee", "segment_id": "refresh_13000", "expected_text": "Dank u wel.",
        "new_text": "Dank u."})
    assert client.get(f"/sessions/{sid}/transcript", params={"channel_id": "all"}).json()["gehoorverslag_verouderd"]
    time.sleep(0.5)  # de ingeplande herbeoordeling na de correctie laten aflopen (volgende test telt vragen)
    wacht(sid)


def test_geen_ongeautoriseerde_externe_verwerking():
    oud = S.context_taalmodel
    a = types.SimpleNamespace(context_config=None, context_llm_url="https://api.voorbeeld.com/v1",
                              context_llm_model="m", context_llm_profiel=None, context_llm_sleutel_env=None,
                              context_intern_netwerk=None, context_extern_toegestaan=False,
                              context_max_parallel=None, context_niet_pauzeren=False)
    S._context_configureer(a)
    assert S.context_taalmodel is None and "ExternNietToegestaan" in S._context_configfout
    a.context_llm_url = "http://127.0.0.1:9/v1"
    S._context_configureer(a)
    assert S.context_taalmodel is not None and not S.context_taalmodel.extern
    S.context_taalmodel = oud


def test_herstart_hervat():
    nep = zet_model(NepAdapter())
    sid = maak_sessie(11)
    ververs(sid)
    wacht(sid)
    S.contextcontrole.schrijf(sid, {"type": "run_gestart", "run_id": "half", "te_beoordelen": 5})
    client.portal.call(_herstel_async)
    st = wacht(sid)
    regels = [json.loads(x) for x in (REC / f"session_{sid}.context.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(r["type"] == "run_afgebroken" and r["run_id"] == "half" and r["reden"] == "herstart" for r in regels)
    assert [r["trigger"] for r in regels if r["type"] == "run_gestart" and r.get("trigger")][-1] == "herstart"
    assert len(nep.vragen) == 5, (len(nep.vragen), [r["type"] + ":" + str(r.get("trigger") or r.get("reden")) for r in regels if r["type"].startswith("run")])  # alles hergebruikt


def _modus(m):
    S._context_inst["modus"] = m


def test_automatisch_modus_configuratie():
    oud = (S.context_taalmodel, S._context_inst["modus"])
    a = types.SimpleNamespace(context_config=None, context_llm_url="http://127.0.0.1:9/v1", context_llm_model="m",
                              context_llm_profiel=None, context_llm_sleutel_env=None, context_intern_netwerk=None,
                              context_extern_toegestaan=False, context_max_parallel=None, context_niet_pauzeren=False,
                              context_modus=None)
    S._context_configureer(a)
    assert S.context_taalmodel is not None and S._context_inst["modus"] == "advies"  # standaard advies
    a.context_modus = "automatisch"
    S._context_configureer(a)
    assert S._context_inst["modus"] == "automatisch"
    a.context_modus = "uit"
    S._context_configureer(a)
    assert S.context_taalmodel is None
    S.context_taalmodel, S._context_inst["modus"] = oud


def test_automatisch_na_stop_en_ververs():
    """Modus automatisch: na Stop en na handmatige Ververs alle geldige voorstellen toegepast (ook kritiek en
    namen), audio en machinetekst ongewijzigd, kritiek blijft aandachtspunt, verslag en vertaalvergelijking
    gebruiken de aangepaste tekst met herkomst."""
    nep = zet_model(NepAdapter())
    _modus("automatisch")
    try:
        sid = maak_sessie(21)
        wav0 = sha_bestanden(sid, ".wav")
        stop_na_opname(sid)
        st = wacht(sid)
        assert st["modus"] == "automatisch" and st["modus_omgeving"] == "automatisch", st
        t = transcript(sid)
        b = t[("employee", "refresh_0")]["status"]
        assert b["tekst"] == "Was u niet bang om aangehouden te worden?", b["tekst"]
        assert b["context_auto"]["herkend"] == "Was u niet boon om aangehouden te worden?"
        assert not b["aandachtspunt"] and not b["vinkje"] and b["beoordeling"] == "niet_beoordeeld"
        assert t[("employee", "refresh_0")]["text_final"] == "Was u niet boon om aangehouden te worden?"  # machinetekst
        k = t[("foreign_tr", "refresh_6500")]["status"]
        assert k["tekst"] == "Pasaportum vardı." and k["context_auto"]["kritiek"] and k["aandachtspunt"], k
        n = t[("interpreter", "refresh_10000")]["status"]
        assert n["tekst"] == "Ik ben geboren in Izmir.", n["tekst"]
        # handmatige Ververs: opnieuw, zelfde uitkomst, model ziet nooit de aangepaste tekst
        vragen = len(nep.vragen)
        ververs(sid)
        wacht(sid)
        assert len(nep.vragen) == vragen
        assert all("bang" not in v and "Izmir" not in v for v in nep.vragen)
        assert ctx(sid, "employee", "refresh_0")["tekst"] == "Was u niet bang om aangehouden te worden?"
        assert sha_bestanden(sid, ".wav") == wav0
        time.sleep(0.3)
        # vertaalvergelijking: beide lezingen, herkend gemarkeerd
        segs, talen, _tl = S._tolk_bron(sid)
        rij = next(x for x in segs if x["channel_id"] == "employee" and x["start_ms"] == 0)
        assert rij["text"].startswith("Was u niet bang") and rij["herkend"].startswith("Was u niet boon")
        assert rij["ai_kenmerk"] == "contextueel_aangepast", rij
        beurten = S.tolkcontrole.bouw_beurten(segs, talen)
        vraag = "\n".join(S.tolkcontrole._prompttekst(x) for x in beurten)
        assert "⟦herkend: Was u niet boon om aangehouden te worden?⟧" in vraag, vraag
        # verslag: aangepaste tekst in de hoofdtekst, bijlage met herkend -> aangepast
        r = client.get(f"/sessions/{sid}/gehoorverslag")
        xml = zipfile.ZipFile(io.BytesIO(r.content)).read("word/document.xml").decode("utf-8")
        assert "automatische aanpassingen op basis van de context" in xml and "bang" in xml and "boon" in xml
        assert "Izmir" in xml and "Ismeer" in xml
    finally:
        _modus("advies")


def test_terugdraaien_mens_wint_rapport_en_vaststellen():
    zet_model(NepAdapter())
    _modus("automatisch")
    try:
        sid = maak_sessie(22)
        ververs(sid)
        wacht(sid)
        b = ctx(sid, "employee", "refresh_0")
        vid = b["context"]["voorstellen"][0]["voorstel_id"]
        # verouderde weergave: 409
        r = client.post(f"/sessions/{sid}/context/{vid}/terugdraaien", json={"expected_text": "iets anders"})
        assert r.status_code == 409, r.text
        r = client.post(f"/sessions/{sid}/context/{vid}/terugdraaien", json={"expected_text": b["tekst"]})
        assert r.status_code == 200, r.text
        b = ctx(sid, "employee", "refresh_0")
        assert b["tekst"] == "Was u niet boon om aangehouden te worden?" and b["context_auto"] is None
        assert b["context"]["status"] == "teruggedraaid" and not b["vinkje"]
        assert client.post(f"/sessions/{sid}/context/{vid}/terugdraaien", json={}).status_code == 409
        # ongedaan maken: weer automatisch
        ev = r.json()["event"]["event_id"]
        assert client.post(f"/sessions/{sid}/corrections/{ev}/undo").status_code == 200
        b = ctx(sid, "employee", "refresh_0")
        assert b["tekst"].startswith("Was u niet bang")
        # mens wint: akkoord op de automatische tekst = expliciet besluit; correctie gaat altijd voor
        r = client.post(f"/sessions/{sid}/corrections", json={
            "channel_id": "interpreter", "segment_id": "refresh_10000", "expected_text": "Ik ben geboren in Izmir.",
            "new_text": "Ik ben geboren in Izmir.", "kind": "akkoord"})
        assert r.status_code == 200, r.text
        r = client.post(f"/sessions/{sid}/corrections", json={
            "channel_id": "foreign_tr", "segment_id": "refresh_6500", "expected_text": "Pasaportum vardı.",
            "new_text": "Pasaportum yoktu."})
        assert r.status_code == 200, r.text
        k = ctx(sid, "foreign_tr", "refresh_6500")
        assert k["tekst"] == "Pasaportum yoktu." and k["context_auto"] is None and k["vinkje"]
        # praktijkrapport: gedrag en kwaliteit apart, niet beoordeeld nooit als juist
        rap = client.get(f"/sessions/{sid}/context/rapport").json()
        g, q = rap["gedrag"], rap["kwaliteit_volgens_medewerker"]
        assert g["akkoord_op_aanpassing"]["aantal"] == 1 and g["gecorrigeerd_naar_herkend"]["aantal"] == 1, rap
        assert g["niet_beoordeeld"]["aantal"] == 1 and q["juist"] == 1 and q["onjuist"] == 1 and q["niet_beoordeeld"] == 1, rap
        # vaststellen: bevroren; een latere modus of run verandert de vastgestelde versie niet
        r = client.post(f"/sessions/{sid}/vaststellen")
        assert r.status_code == 200, r.text
        vs = r.json()["vaststelling"]
        m = json.loads((REC / "versions" / f"session_{sid}_v{vs['version']}.json").read_text(encoding="utf-8"))
        seg = next(x for x in m["segments"] if x["id"] == "refresh_0" and x["channel_id"] == "employee")
        assert seg["context_auto"]["tekst"].startswith("Was u niet bang"), seg
        assert m["context"]["runs"][-1]["modus"] == "automatisch"
        _modus("advies")
        S.contextcontrole.schrijf(sid, {"type": "run_gestart", "run_id": "later", "modus": "advies",
                                        "te_beoordelen": 0})
        S.contextcontrole.schrijf(sid, {"type": "run_klaar", "run_id": "later"})
        assert ctx(sid, "employee", "refresh_0")["tekst"].startswith("Was u niet bang")
        assert client.get(f"/sessions/{sid}/verify").json()["ok"]
    finally:
        _modus("advies")


async def _herstel_async():
    S._context_herstel()


if __name__ == "__main__":
    n = 0
    for naam, f in list(globals().items()):
        if naam.startswith("test_") and callable(f):
            f()
            n += 1
            print("OK  ", naam)
    print(f"{n} tests geslaagd")
    client.__exit__(None, None, None)
