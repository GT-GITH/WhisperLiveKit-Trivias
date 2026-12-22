"""Tijdlijn via het echte /asr-eindpunt: frames met opnamenummer, kloksynchronisatie,
herverbinden met nasturen, nieuwe opnamereeks, naden voor live én Ververs.

Standalone: python tests/test_server_tijdlijn.py (nodig: fastapi en httpx). Geen spraakmodel:
modelbibliotheken zijn lege hulsels en de AudioProcessor is een nep-object dat alleen
bijhoudt wat de server doorgeeft (de echte WAV-schrijver is ongewijzigd). Tijdelijke map.
"""

import asyncio
import importlib.abc
import importlib.machinery
import json
import os
import sys
import tempfile
import time
import types
import uuid
import wave
from pathlib import Path

import numpy as np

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
from starlette.websockets import WebSocketDisconnect  # noqa: E402

import whisperlivekit.TriviasServer as S  # noqa: E402
from whisperlivekit.opname_ontvangst import maak_frame  # noqa: E402

REC = WERK / "recordings"
REC.mkdir(exist_ok=True)
PROCS = []


class NepProcessor:
    """Doet wat de server van een AudioProcessor ziet; schrijft een echte WAV."""

    def __init__(self, session_id, channel_id, resume_wav_path=None, **_kw):
        self.sid, self.ch = session_id, channel_id
        self.pcm = bytearray()
        self.naden, self.seams, self.getoond = [], [], []
        self.is_stopping = False
        self._resume_samples = 0
        self._wav_path = REC / f"session_{session_id}_{channel_id}_20261221T100000Z.wav"
        if resume_wav_path:
            with wave.open(resume_wav_path, "rb") as w:
                self.pcm.extend(w.readframes(w.getnframes()))
            self._resume_samples = len(self.pcm) // 2
        self._klaar = asyncio.Event()
        PROCS.append(self)

    def schrijf_wav(self):
        with wave.open(str(self._wav_path), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)  # noqa: E702
            w.writeframes(bytes(self.pcm))

    async def process_audio(self, m):
        if not m:
            self.is_stopping = True
            self.schrijf_wav()
            self._klaar.set()
            return
        if len(m) > 1:
            self.pcm.extend(m[1:])
            self.schrijf_wav()

    async def mark_discontinuity(self, reden):
        self.naden.append(len(self.pcm) // 32)

    def add_seam(self, ms):
        self.seams.append(ms)

    async def emit_segment_update(self, u):
        self.getoond.append(u)

    async def _gen(self):
        await self._klaar.wait()
        if False:
            yield None

    async def create_tasks(self):
        return self._gen()

    def results_formatter(self):
        return self._gen()

    async def cleanup(self):
        pass


@asynccontextmanager
async def _geen_modellen(_app):
    yield


S.app.router.lifespan_context = _geen_modellen
S.auth.user_from_token = lambda _t: {"username": "proef", "roles": ["admin", "user"], "full_name": "Proef",
                                       "permissions": sorted(set().union(*S.auth.ROLE_PERMISSIONS.values()))}
S.args.pcm_input = True
S.AudioProcessor = NepProcessor
S.transcription_engine = object()
S.AUTO_REFRESH_AFTER_STOP = False
client = TestClient(S.app)
client.__enter__()

SID = str(uuid.uuid4())


def pcm(k, n, zaad=1):
    idx = np.arange(k, k + n, dtype=np.int64)
    return (((idx * 2654435761 + zaad) >> 7) % 65536 - 32768).astype("<i2").tobytes()


def url(reeks, pagina, resume=False, ch="employee"):
    u = f"/asr?session_id={SID}&channel_id={ch}&lang=nl&gate_framed=1&reeks={reeks}&pagina={pagina}&ctx_rate=48000"
    return u + ("&resume=1" if resume else "")


def anker(rnr, nr, pagina, breuk=False):
    return json.dumps({"type": "anker", "reeks_nr": rnr, "nr": float(nr), "pagina_id": pagina, "ctx_frame": nr * 3,
                       "ctx_rate": 48000, "ots_ctx": 0.0, "ots_perf": 0.0, "out_lat_ms": 20.0, "in_lat_ms": None,
                       "perf_ontvangst": 1000.0 + nr / 16.0, "blok_ms": 2.7, "breuk": breuk})


def test_weigert_zonder_reeks():
    try:
        with client.websocket_connect(f"/asr?session_id={SID}&channel_id=employee&lang=nl&gate_framed=1") as ws:
            ws.receive_json()
        raise AssertionError("verbinding zonder reeks werd geaccepteerd")
    except WebSocketDisconnect as e:
        assert e.code == 4400, e.code


def test_opname_storing_en_nieuwe_reeks():
    r1, p1 = str(uuid.uuid4()), str(uuid.uuid4())
    with client.websocket_connect(url(r1, p1)) as ws:
        cfg = ws.receive_json()
        assert cfg["reeks_nr"] == 1 and cfg["volgend_nr"] == 0, cfg
        ws.send_text(json.dumps({"type": "klok_ping", "b": 12.5}))
        pong = ws.receive_json()
        assert pong["type"] == "klok_pong" and pong["b"] == 12.5 and "s_mono_ms" in pong, pong
        ws.send_text(json.dumps({"type": "klok", "pagina_id": p1, "b_verzonden": 12.5, "b_ontvangen": 14.5,
                                 "s_mono_ms_pong": pong["s_mono_ms"], "server_id_pong": pong["server_id"]}))
        ws.send_text(anker(1, 0, p1))
        for k in range(0, 16000, 1600):
            ws.send_bytes(maak_frame(1, 1, k, pcm(k, 1600)))
        # vol gelopen buffer: 8000 samples nooit verstuurd, dan verder
        ws.send_bytes(maak_frame(1, 1, 24000, pcm(24000, 1600)))
        ws.send_text(anker(1, 25600, p1))
    proc = PROCS[-1]
    assert bytes(proc.pcm) == pcm(0, 16000) + pcm(24000, 1600)
    assert proc.naden == [1000], proc.naden
    assert proc.getoond and "0.5 s audio ontbreekt" in proc.getoond[0].text_final, proc.getoond
    # herverbinden: server meldt tot waar hij heeft; browser stuurt (deels dubbel) na
    with client.websocket_connect(url(r1, p1, resume=True)) as ws:
        cfg = ws.receive_json()
        assert cfg["reeks_nr"] == 1 and cfg["volgend_nr"] == 25600 and cfg["resumed"], cfg
        ws.send_bytes(maak_frame(1, 1, 24800, pcm(24800, 1600)))  # 800 dubbel + 800 nieuw
        ws.send_bytes(maak_frame(1, 1, 26400, pcm(26400, 1600)))
    assert PROCS[-1] is proc, "zelfde processor hoort opnieuw aangehaakt te worden"
    assert bytes(proc.pcm) == pcm(0, 16000) + pcm(24000, 4000)
    # verversen: nieuwe pagina, nieuwe reeks, pauze daarin (breuk), dan Stop
    r2, p2 = str(uuid.uuid4()), str(uuid.uuid4())
    with client.websocket_connect(url(r2, p2, resume=True)) as ws:
        cfg = ws.receive_json()
        assert cfg["reeks_nr"] == 2 and cfg["volgend_nr"] == 0, cfg
        ws.send_text(anker(2, 0, p2))
        ws.send_bytes(maak_frame(1, 2, 0, pcm(0, 3200, zaad=2)))
        ws.send_text(json.dumps({"type": "pauze", "fase": "start", "perf_ms": 5000.0, "pagina_id": p2}))
        ws.send_bytes(bytes([2]))
        ws.send_text(json.dumps({"type": "pauze", "fase": "eind", "perf_ms": 9000.0, "pagina_id": p2}))
        ws.send_text(anker(2, 3200, p2, breuk=True))
        ws.send_bytes(maak_frame(1, 2, 3200, pcm(3200, 1600, zaad=2)))
        ws.send_text(json.dumps({"type": "kanaal_stop", "reden": "stop", "perf_ms": 9500.0, "pagina_id": p2}))
        ws.send_bytes(b"")
        assert ws.receive_json()["type"] == "ready_to_stop"
    proc = PROCS[-1]
    lengte = 16000 + 4000
    assert PROCS[-1] is proc, "verversen binnen de wachttijd: zelfde processor, nieuwe reeks"
    assert proc.naden == [1000, lengte // 16], proc.naden      # gat, nieuwe reeks
    assert proc.seams == [(lengte + 3200) // 16], proc.seams    # naad bij de pauze
    assert bytes(proc.pcm)[lengte * 2:] == pcm(0, 4800, zaad=2)
    regels, waarsch = S.tijdlijn_log.lees(SID)
    soorten = [r["t"] for r in regels]
    for s in ("reeks", "stuk", "klok", "anker", "pauze", "kanaal_stop", "dubbel", "verbinding"):
        assert s in soorten, (s, soorten)
    # naden voor Ververs uit de tijdlijn: gat, nieuwe reeks, pauze
    naden = S._tijdlijn_naden_ms(SID, "employee")
    assert naden == [1000.0, lengte / 16, (lengte + 3200) / 16], naden
    print("OK   test_opname_storing_en_nieuwe_reeks")


class NepBatch:
    def __init__(self):
        self.delen = []

    def transcribe_full(self, audio, **_kw):
        # Eén "zin" over het hele deel dat het model krijgt: als er over een naad heen
        # gedecodeerd zou worden, zou deze zin die naad overspannen.
        self.delen.append(len(audio))
        return [{"text": f"zin {len(self.delen)}", "start": 0.0, "end": len(audio) / 16000,
                 "avg_logprob": -0.2, "compression_ratio": 1.2, "no_speech_prob": 0.01,
                 "coverage": True, "likely_noise": False}]

    def usable_pair(self, pair):
        return pair


class NepEngine:
    def __init__(self):
        self.batch = NepBatch()

    def get_batch_asr_for_channel(self, ch):
        return self.batch


def test_ververs_knipt_op_naden():
    """Ververs decodeert elk deel tussen twee naden apart: geen zin over een gat of pauze."""
    eng = NepEngine()
    wav = REC / f"session_{SID}_employee_20261221T100000Z.wav"
    entries, _prov = S.rebuild_channel_transcript(SID, "employee", wav, eng)
    assert eng.batch.delen == [16000, 4000, 3200, 1600], eng.batch.delen
    naden = S._tijdlijn_naden_ms(SID, "employee")
    zinnen = [e for e in entries if not e["id"].startswith("gap_")]
    for z in zinnen:   # geen enkele zin loopt over ontbrekende audio, een reekswissel of een pauze
        assert not any(z["start_ms"] < n < z["end_ms"] for n in naden), (z, naden)
    gaten = [e for e in entries if e["id"].startswith("gap_")]
    assert [g["start_ms"] for g in gaten] == [1000, 1250], gaten    # beide onderbrekingen zichtbaar
    assert "0.5 s audio ontbreekt" in gaten[0]["text_final"], gaten[0]  # exact verlies binnen de reeks
    # nieuwe reeks zonder kloksynchronisatie van die pagina: duur niet te bepalen, en dat staat er
    assert "duur onbekend" in gaten[1]["text_final"], gaten[1]
    print("OK   test_ververs_knipt_op_naden")


def test_serverherstart_hervat_vanaf_schijf():
    """Nieuw serverproces: stand uit logboek + WAV; de browser hoort waar hij verder moet."""
    S._detached_processors.clear()
    S._attached_connections.clear()
    S.tijdlijn_log._gecontroleerd.clear()
    S.tijdlijn_log.SERVER_ID = uuid.uuid4().hex
    regels, _ = S.tijdlijn_log.lees(SID)
    r2 = [r for r in regels if r["t"] == "reeks" and r["reeks_nr"] == 2][0]
    p2 = r2["pagina_id"]
    with client.websocket_connect(url(r2["reeks_id"], p2, resume=True)) as ws:
        cfg = ws.receive_json()
        assert cfg["reeks_nr"] == 2 and cfg["volgend_nr"] == 4800, cfg
        ws.send_bytes(maak_frame(1, 2, 4800, pcm(4800, 1600, zaad=2)))
        ws.send_bytes(b"")
        assert ws.receive_json()["type"] == "ready_to_stop"
    proc = PROCS[-1]
    assert proc._resume_samples == 16000 + 4000 + 4800 and proc.naden == [], (proc._resume_samples, proc.naden)
    assert bytes(proc.pcm)[(16000 + 4000) * 2:] == pcm(0, 6400, zaad=2)
    print("OK   test_serverherstart_hervat_vanaf_schijf")


def _schrijf_wav(pad, x):
    with wave.open(str(pad), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def test_ververs_herkomst_lekmodel():
    """Provenance per kanaal: welk lekmodel (naam, versie, instellingen) of waarom niet toegepast.
    Alleen vastleggen: de transcriptieketen krijgt exact dezelfde audio en hetzelfde masker."""
    import whisperlivekit.leak_model as LM
    gezien = {}
    echt_rebuild, echt_engine, echt_masks = S.rebuild_channel_transcript, S.transcription_engine, S.leak_masks

    runs = set()

    def nep_rebuild(sid, ch, wav, eng, audio=None, mask=None, anti_leak=None, run_id=None):
        gezien[ch] = anti_leak
        runs.add(run_id)
        return [], {"segments": 1, "anti_leak": anti_leak}

    class E:
        batch_asr = object()

    S.rebuild_channel_transcript, S.transcription_engine = nep_rebuild, E()
    try:
        rng = np.random.default_rng(1)
        sid1, sid2 = str(uuid.uuid4()), str(uuid.uuid4())
        _schrijf_wav(REC / f"session_{sid1}_employee_20261221T100000Z.wav", rng.standard_normal(32000) * 0.01)
        for ch in ("employee", "interpreter"):
            _schrijf_wav(REC / f"session_{sid2}_{ch}_20261221T100000Z.wav", rng.standard_normal(32000) * 0.01)
        asyncio.run(S._run_refresh_inner(sid1))
        assert gezien["employee"] == {"toegepast": False, "reden": "één kanaal, niets gedempt"}, gezien
        # één Ververs = één run_id voor alle kanalen (herkomst van de tekst, segment_status.py)
        assert len(runs) == 1 and next(iter(runs)).startswith("r"), runs
        runs.clear()
        gezien.clear()
        asyncio.run(S._run_refresh_inner(sid2))
        for ch in ("employee", "interpreter"):
            a = gezien[ch]
            assert a["toegepast"] is True and a["model"] == "leak_model", a
            assert a["versie"] == LM.beschrijving()["versie"] and a["instellingen"]["MAX_GAIN_DB"] == -7.0, a
            assert isinstance(a["gedempt"], bool), a
        gezien.clear()

        def kapot(*_a, **_k):
            raise RuntimeError("test")
        S.leak_masks = kapot
        asyncio.run(S._run_refresh_inner(sid2))
        assert gezien["employee"] == {"toegepast": False, "reden": "mislukt (RuntimeError), niets gedempt"}, gezien
    finally:
        S.rebuild_channel_transcript, S.transcription_engine, S.leak_masks = echt_rebuild, echt_engine, echt_masks
    # zonder aanroeper (los gebruik) staat er expliciet dat het lekmodel niet is aangeroepen
    _e, prov = S.rebuild_channel_transcript(SID, "employee", REC / f"session_{SID}_employee_20261221T100000Z.wav",
                                            NepEngine())
    assert prov["anti_leak"] == {"toegepast": False, "reden": "niet aangeroepen"}, prov
    print("OK   test_ververs_herkomst_lekmodel")


if __name__ == "__main__":
    test_weigert_zonder_reeks()
    print("OK   test_weigert_zonder_reeks")
    test_opname_storing_en_nieuwe_reeks()
    test_ververs_knipt_op_naden()
    test_serverherstart_hervat_vanaf_schijf()
    test_ververs_herkomst_lekmodel()
