"""Verwijderen en verouderde vertaalvergelijkingen via de echte server-endpoints.

Standalone: python tests/test_server_tolkcontrole.py (nodig: fastapi en httpx). Er wordt geen
spraakmodel geladen: de modelbibliotheken worden vervangen door lege hulsels, het taalmodel is
een nep-object. Draait in een tijdelijke map, raakt nooit echte opnames aan.
"""

import importlib.abc
import importlib.machinery
import json
import os
import sys
import tempfile
import threading
import time
import types
import wave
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

from fastapi.testclient import TestClient  # noqa: E402

import whisperlivekit.TriviasServer as S  # noqa: E402

REC = WERK / "recordings"
TS = "20261220T100000Z"
KANALEN = {"employee": ("nl", [(0, 3000, "Kunt u mij vertellen waar u woonde?")]),
           "interpreter": ("nl", [(3500, 6000, "Nerede oturuyordunuz?"), (9000, 11000, "Ik woonde in Konya.")]),
           "foreign_tr": ("tr", [(6500, 8500, "Konya'da annemle birlikte oturuyordum.")])}


class NepLLM:
    def __init__(self, tekst="4 | weglating | annemle birlikte oturuyordum o zaman | met mijn moeder |"):
        self.tekst, self.vragen, self.verder = tekst, 0, threading.Event()
        self.verder.set()

    def beschrijving(self):
        return {"aanbieder": "test", "model": "nep", "extern": False, "effort": None}

    def vraag(self, prompt):
        self.vragen += 1
        assert self.verder.wait(20)
        return {"tekst": self.tekst, "model_antwoordde": "nep-1", "verbruik": None}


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


def zet_tekst(sid, ch, segs):
    json_pad(sid, ch).write_text(json.dumps([
        {"type": "segment", "id": f"refresh_{a}", "text_batch": t, "text_final": t, "state": "final",
         "start_ms": a, "end_ms": b} for a, b, t in segs]), encoding="utf-8")


def ververst(sid):
    S.session_manager.set_refresh_status(sid, status="done", finished_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))


def maak_sessie(nr):
    sid = f"{nr:08d}-1111-2222-3333-444455556666"
    REC.mkdir(exist_ok=True)
    for ch, (taal, segs) in KANALEN.items():
        with wave.open(str(json_pad(sid, ch).with_suffix(".wav")), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)  # noqa: E702
            w.writeframes(b"\0\0" * 16000 * 12)
        zet_tekst(sid, ch, segs)
    meta = {"session_id": sid, "channels": {ch: {"language": t} for ch, (t, _s) in KANALEN.items()}}
    (REC / f"session_{sid}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    ververst(sid)
    return sid


def get(sid, pad=""):
    r = client.get(f"/sessions/{sid}/tolkcontrole{pad}")
    assert r.status_code == 200, r.text
    return r.json()


def wacht(sid):
    for _ in range(200):
        st = get(sid)
        if st["status"] != "bezig":
            return st
        time.sleep(0.02)
    raise AssertionError("vergelijking werd niet klaar")


def vergelijk(sid, llm):
    S.tolk_llm = llm
    r = client.post(f"/sessions/{sid}/tolkcontrole")
    assert r.status_code == 200, r.text


def corrigeer(sid, tekst="Konya'da babamla birlikte oturuyordum."):
    r = client.post(f"/sessions/{sid}/corrections", json={
        "channel_id": "foreign_tr", "segment_id": "refresh_6500", "new_text": tekst,
        "expected_text": KANALEN["foreign_tr"][1][0][2]})
    assert r.status_code == 200, r.text
    return r.json()


def test_correctie_en_ongedaan_maken():
    sid, llm = maak_sessie(1), NepLLM()
    vergelijk(sid, llm)
    st = wacht(sid)
    assert st["status"] == "klaar" and st["verouderd"] is None and len(st["meldingen"]) == 1, st
    ev = corrigeer(sid)
    st = get(sid)
    assert st["verouderd"] == "gewijzigd" and len(st["meldingen"]) == 1, st
    assert client.post(f"/sessions/{sid}/corrections/{ev['event']['event_id']}/undo").status_code == 200
    assert get(sid)["verouderd"] is None
    assert llm.vragen == 1, "er is zonder verzoek opnieuw vergeleken"


def test_ververs_hervatten_en_taal():
    sid, llm = maak_sessie(2), NepLLM()
    vergelijk(sid, llm)
    wacht(sid)
    zet_tekst(sid, "foreign_tr", KANALEN["foreign_tr"][1])  # Ververs met dezelfde uitkomst
    ververst(sid)
    assert get(sid)["verouderd"] is None
    S.session_manager._sessions.clear()  # serverherstart
    assert get(sid)["verouderd"] is None
    zet_tekst(sid, "employee", KANALEN["employee"][1] + [(12000, 13000, "Met wie?")])
    assert get(sid)["verouderd"] == "aangevuld"
    zet_tekst(sid, "employee", [(0, 3000, "Waar woonde u precies in die tijd?")])
    assert get(sid)["verouderd"] == "gewijzigd"
    zet_tekst(sid, "employee", KANALEN["employee"][1])
    S.session_manager._sessions[sid]["channels"]["foreign_tr"]["language"] = "ar"
    assert get(sid)["verouderd"] == "gewijzigd"
    assert llm.vragen == 1


def test_wijziging_tijdens_lopende_vergelijking():
    sid, llm = maak_sessie(3), NepLLM()
    llm.verder.clear()
    vergelijk(sid, llm)
    assert client.post(f"/sessions/{sid}/tolkcontrole").status_code == 409  # geen tweede ernaast
    corrigeer(sid)
    st = get(sid)
    assert st["status"] == "bezig" and st["verouderd"] == "gewijzigd", st
    llm.verder.set()
    st = wacht(sid)
    assert st["status"] == "klaar" and st["verouderd"] == "gewijzigd" and llm.vragen == 1, st
    # pas op verzoek een nieuwe; de oude blijft in de historie
    vergelijk(sid, llm)
    assert wacht(sid)["verouderd"] is None
    h = get(sid, "/historie")["vergelijkingen"]
    assert [v["verouderd"] for v in h] == [None, "gewijzigd"] and all(len(v["meldingen"]) == 1 for v in h), h
    assert "prompt" not in h[0]


def test_wijziging_tijdens_het_starten():
    """Verdwijnt of verandert het transcript tijdens het inlezen, dan gaat er geen vraag uit."""
    sid, llm = maak_sessie(4), NepLLM()
    echt = S._tolk_bron

    def traag(s):
        uit = echt(s)
        S.session_manager.set_refresh_status(s, status="running")
        return uit

    S.tolk_llm, S._tolk_bron = llm, traag
    try:
        assert client.post(f"/sessions/{sid}/tolkcontrole").status_code == 409
    finally:
        S._tolk_bron = echt
    assert llm.vragen == 0 and get(sid)["status"] == "geen"


def test_verwijderen_is_volledig():
    sid, ander, llm = maak_sessie(5), maak_sessie(6), NepLLM()
    for s in (sid, ander):
        vergelijk(s, llm)
        wacht(s)
    corrigeer(sid)
    (REC / "versions").mkdir(exist_ok=True)
    (REC / "incremental").mkdir(exist_ok=True)
    (REC / "versions" / f"session_{sid}_v1.json").write_text("{}")
    (REC / "incremental" / json_pad(sid, "employee").name).write_text("[]")
    andere = sorted(p for p in REC.rglob("*") if ander in p.name)
    r = client.delete(f"/sessions/{sid}")
    assert r.status_code == 200 and not r.json()["errors"], r.text
    assert [p for p in REC.rglob("*") if sid in p.name] == []
    assert sorted(p for p in REC.rglob("*") if ander in p.name) == andere
    assert client.delete(f"/sessions/{sid}").status_code == 404


def test_niet_verwijderen_tijdens_vergelijking_of_ververs():
    """Anders schrijft de afronding de tekst na het verwijderen opnieuw weg."""
    sid, llm = maak_sessie(7), NepLLM()
    llm.verder.clear()
    vergelijk(sid, llm)
    r = client.delete(f"/sessions/{sid}")
    assert r.status_code == 409 and "vertaalvergelijking" in r.json()["error"], r.text
    assert json_pad(sid, "employee").exists()
    llm.verder.set()
    wacht(sid)
    S._active_ws_channels[sid] = {"employee"}
    assert client.delete(f"/sessions/{sid}").status_code == 409
    del S._active_ws_channels[sid]
    assert client.delete(f"/sessions/{sid}").status_code == 200
    time.sleep(0.2)
    assert [p for p in REC.rglob("*") if sid in p.name] == []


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
    sys.stdout.flush()
    os._exit(1 if fails else 0)  # geen hangende serverthreads
