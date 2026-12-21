"""End-to-end testrunner (laag 1): stuurt gebouwde scenario's door de echte server.

Doet per scenario precies wat de browser-frontend doet: per kanaal een eigen
WebSocket (/asr, gedeelde session_id, gate_framed=1), 16 kHz s16le PCM in
realtime-tempo, daarna een leeg bericht = Stop. Dan worden twee transcriptpaden
gescoord tegen de referentie:
  - incremental: het tijdens de sessie opgebouwde, opgeslagen transcript
    (GET /sessions/{id}/transcript?channel_id=...)
  - refresh: "Ververs Transcriptie" (POST /sessions/{id}/refresh_transcript),
    de volledige batch-herbouw vanaf de WAV.

Alleen stdlib + `websockets` (al een projectdependency). Draai op de pod,
naast de server:
    python tests/e2e/run_e2e.py                       # alle scenario's
    python tests/e2e/run_e2e.py nl_basis --speed 1    # één scenario
    python tests/e2e/run_e2e.py --save-baseline       # huidige uitkomst = nieuwe basislijn

Uitvoer: tests/e2e/results/<tijdstempel>/report.json + report.md (+ ruwe
server-berichten per kanaal). Exitcode 1 bij fouten of regressie t.o.v.
tests/e2e/baseline.json.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import struct
import sys
import time
import urllib.request
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scoring import LIVE_LAG_FAIL_S, LIVE_STALL_FAIL_S, score_batch_latency, score_channel, score_live  # noqa: E402

# Serverlog-patronen die tijdens een run als FOUT tellen. Les van 2026-11-15: de
# live-decoder faalde met exceptions/time-outs terwijl het rapport "Fouten: geen" zei,
# omdat alleen de WebSocket werd bekeken.
SERVER_LOG_ERROR_PATTERNS = {
    "Traceback": "Traceback",
    "live-time-out": "[LIVE][TIMEOUT]",
    "live-abort": "[LIVE][ABORT]",
    "lusbeveiliging": "[Loop Detection]",
    "transcriptie-exception": "Exception in transcription_processor",
    # batch-venster mislukt (bv. CUDA OOM) -- gemist op 2026-11-18 omdat dit niet telde
    "batch-fout": "[BATCH][WORKER] error",
    "batch-venster-definitief-mislukt": "[BATCH][FAILED]",
}
# Geen fouten, wel meetwaarden voor het live-buffer-onderzoek (2026-11-17).
SERVER_LOG_INFO_PATTERNS = {
    "live_rewinds": "[rewind detected]",
    "live_rewind_hard_resets": "HARD RESET LIVE SEGMENT",
    "live_nospeech_stops": "no speech, stop",
    "live_reanchors": "[LIVE][ANCHOR]",
}
LIVE_GAP_REGRESSION_S = 3.0


def server_log_offset(path: str | None) -> int:
    try:
        return Path(path).stat().st_size if path else -1
    except OSError:
        return -1


def server_log_errors(path: str | None, offset: int, patterns: dict = SERVER_LOG_ERROR_PATTERNS) -> dict:
    """Tel foutpatronen in het deel van de serverlog dat tijdens deze run is bijgeschreven."""
    if not path or offset < 0:
        return {}
    try:
        data = Path(path).read_bytes()
        if len(data) < offset:  # logboek is tussendoor doorgerold naar <path>.1
            data = Path(path + ".1").read_bytes()[offset:] + data
        else:
            data = data[offset:]
        text = data.decode("utf-8", errors="replace")
    except OSError:
        return {}
    counts = {name: text.count(pat) for name, pat in patterns.items()}
    return {k: v for k, v in counts.items() if v}

HERE = Path(__file__).resolve().parent
SCENARIOS = HERE / "scenarios"
RESULTS = HERE / "results"
BASELINE = HERE / "baseline.json"
SR = 16000

# Regressiedrempels t.o.v. de basislijn (absolute toename).
WER_REGRESSION = 0.03
COUNT_REGRESSION = 0  # missed/spurious/live_fallback: elke toename telt
TS_REGRESSION_MS = 300


# Inloggen zoals de browser (de server zet alles achter inloggen, zie whisperlivekit/auth.py):
# één cookie-jar voor alle HTTP-aanroepen; de WebSockets krijgen dezelfde cookie mee.
# Account: TRIVIAS_E2E_USER / TRIVIAS_E2E_PASSWORD (aanmaken: wlk-user add e2e --role hoormedewerker).
import http.cookiejar  # noqa: E402
import urllib.error  # noqa: E402
import urllib.parse  # noqa: E402

_COOKIES = http.cookiejar.CookieJar()
_OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_COOKIES))


def http_json(method: str, url: str, timeout: float = 600) -> dict:
    req = urllib.request.Request(url, method=method, data=b"" if method == "POST" else None)
    with _OPENER.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def login(server: str) -> None:
    user, pw = os.environ.get("TRIVIAS_E2E_USER"), os.environ.get("TRIVIAS_E2E_PASSWORD")
    if not user or not pw:
        raise SystemExit("Zet TRIVIAS_E2E_USER en TRIVIAS_E2E_PASSWORD (account voor de testrunner).")
    data = urllib.parse.urlencode({"username": user, "password": pw}).encode()
    req = urllib.request.Request(f"{server}/login", data=data, method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        _OPENER.open(req, timeout=30).read()
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Inloggen mislukt voor {user}: HTTP {e.code}")
    if not any(c.name == "trivias_session" for c in _COOKIES):
        raise SystemExit(f"Inloggen mislukt voor {user}: geen sessiecookie ontvangen")


def ws_headers() -> dict:
    return {"Cookie": "; ".join(f"{c.name}={c.value}" for c in _COOKIES)}


# Nabootsing van de client-gate in web_trivias/pcm_worklet.js: per AudioWorklet-frame
# (128 samples @ 48 kHz = 2.67 ms ~ 43 samples @ 16 kHz) RMS >= drempel -> open,
# daarna ~300 ms nahouden (113 frames). Elk frame is in de browser een eigen
# WS-bericht met eigen vlag (recorder_worker.js), dus hier ook.
GATE_FRAME_SAMPLES = 43
GATE_HOLD_FRAMES = 113


def client_gate_frames(pcm: bytes, threshold: float) -> list:
    """[(vlag, pcm-bytes)] per worklet-frame, zoals de browser ze verstuurt."""
    import array
    samples = array.array("h")
    samples.frombytes(pcm)
    out, hold, n = [], 0, GATE_FRAME_SAMPLES
    for i in range(0, len(samples), n):
        frame = samples[i:i + n]
        rms = (sum((x / 32768.0) ** 2 for x in frame) / max(1, len(frame))) ** 0.5
        if rms >= threshold:
            hold = GATE_HOLD_FRAMES
            gate = True
        elif hold > 0:
            hold -= 1
            gate = True
        else:
            gate = False
        out.append((1 if gate else 0, frame.tobytes()))
    return out


def read_pcm(path: Path) -> bytes:
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2, path
        return w.readframes(w.getnframes())


RESEND_RETAIN_SAMPLES = 120 * SR  # = app.js: laatste 2 min verstuurde audio bewaren
ANKER_ELKE = 5 * SR                # = recorder_worker.js: elke 5 s een tijdanker
KLOK_ELKE_S = 15.0                 # = app.js: elke 15 s kloksynchronisatie


def _frame(vlag: int, reeks_nr: int, nr: int, payload: bytes) -> bytes:
    """[vlag][uint16 reeks_nr][uint32 opnamenummer][s16le PCM] = app.js recorderWorker.onmessage."""
    return struct.pack("<BHI", vlag, reeks_nr, nr) + payload


async def stream_channel(ws_base: str, session_id: str, channel_id: str, cfg: dict, pcm: bytes,
                         start_evt: asyncio.Event, t0_holder: dict, speed: float, chunk_ms: int,
                         stop_timeout: float, client_gate: float | None = None,
                         drop_at_s: float | None = None, drop_for_s: float = 0.0,
                         drop_restart: bool = False) -> dict:
    """Streamt één kanaal zoals de browser (app.js) het doet, met het tijdlijnprotocol
    (2026-12-21): elk frame draagt zijn opnamenummer (samples sinds de start van de
    opnamereeks), tijdankers elke 5 s en kloksynchronisatie elke 15 s. drop_at_s = audiotijd
    waarop de verbinding hard wegvalt (geen close-handshake, zoals bij een netwerkstoring);
    drop_for_s later wordt opnieuw verbonden met resume=1 en vanaf het door de server
    gemelde volgend_nr nagestuurd (tussentijdse audio gebufferd). drop_restart: de pagina
    is ververst -- nieuwe pagina, nieuwe opnamereeks, de audio uit de storing is weg. Na
    Stop sluit -- net als de browser -- de runner de verbinding NIET zelf; de server moet
    dat doen (anders: fout)."""
    params = {"session_id": session_id, "channel_id": channel_id, "lang": cfg["lang"],
              "gate_framed": "1", "gate_threshold": str(client_gate or 0)}
    if cfg.get("lang2"):
        params["lang2"] = cfg["lang2"]
    base_url = f"{ws_base}/asr?{urlencode(params)}"
    messages, errors, events = [], [], []
    got_ready = asyncio.Event()
    state = {"ws": None, "recv": None, "connected": False, "closed_by_server": asyncio.Event(),
             "reeks": str(uuid.uuid4()), "pagina": str(uuid.uuid4()), "reeks_nr": 0,
             "nr": 0, "volgend_anker": 0, "laatste_klok": 0.0}
    wachtrij: list = []   # [(nr, frame-bytes, samples, verstuurd) | ("tekst", json, verstuurd)]
    perf0 = time.monotonic()

    def perf_ms() -> float:   # 'performance.now()' van deze nep-pagina
        return (time.monotonic() - perf0) * 1000.0

    async def receiver(ws):
        try:
            async for raw in ws:
                msg = json.loads(raw) if isinstance(raw, str) else {"_binary": len(raw)}
                if msg.get("type") == "klok_pong":
                    if ws is state["ws"] and state["connected"]:
                        await ws.send(json.dumps({
                            "type": "klok", "pagina_id": state["pagina"], "b_verzonden": msg["b"],
                            "b_ontvangen": perf_ms(), "s_mono_ms_pong": msg["s_mono_ms"],
                            "server_id_pong": msg["server_id"]}))
                    continue
                messages.append({"t": round(time.monotonic() - t0_holder.get("t0", time.monotonic()), 3),
                                 "msg": msg})
                if msg.get("type") == "ready_to_stop":
                    got_ready.set()
                if msg.get("error"):
                    errors.append(str(msg.get("error")))
        except websockets.ConnectionClosed:
            pass
        if ws is state["ws"]:
            state["closed_by_server"].set()

    async def klok_sync():
        for _ in range(3):
            if state["connected"]:
                try:
                    await state["ws"].send(json.dumps({"type": "klok_ping", "b": perf_ms()}))
                except websockets.ConnectionClosed:
                    state["connected"] = False
            await asyncio.sleep(0.15)
        state["laatste_klok"] = time.monotonic()

    async def connect(resume: bool, live: bool = True):
        u = (base_url + f"&reeks={state['reeks']}&pagina={state['pagina']}&ctx_rate={SR}"
             + ("&resume=1" if resume else ""))
        ws = await websockets.connect(u, max_size=None, open_timeout=30, additional_headers=ws_headers())
        first = json.loads(await ws.recv())  # config-bericht
        state["ws"], state["connected"] = ws, live
        state["reeks_nr"] = int(first.get("reeks_nr") or 0)
        state["closed_by_server"] = asyncio.Event()
        state["recv"] = asyncio.create_task(receiver(ws))
        if live:
            asyncio.create_task(klok_sync())
        return first

    async def send_raw(data, ook_offline: bool = False):
        if not state["connected"] and not ook_offline:
            return False
        try:
            await state["ws"].send(data)
            return True
        except websockets.ConnectionClosed:
            state["connected"] = False
            return False

    async def send_frame(vlag: int, payload: bytes):
        nr, n = state["nr"], len(payload) // 2
        state["nr"] += n
        if nr >= state["volgend_anker"]:
            # Anker zoals de browser het maakt, met de contextklok = opnamenummer bij 16 kHz;
            # de 'opnametijd' is het moment waarop dit frame wordt verstuurd.
            nu = perf_ms()
            anker = json.dumps({"type": "anker", "reeks_nr": state["reeks_nr"], "nr": float(nr),
                                "pagina_id": state["pagina"], "ctx_frame": nr, "ctx_rate": SR,
                                "ots_ctx": nr / SR, "ots_perf": nu, "out_lat_ms": 0.0, "base_lat_ms": 0.0,
                                "in_lat_ms": 0.0, "perf_ontvangst": nu, "blok_ms": chunk_ms, "breuk": False})
            state["volgend_anker"] = nr + ANKER_ELKE
            if not (drop_restart and not state["connected"]):
                wachtrij.append(("tekst", anker, await send_raw(anker)))
        if drop_restart and not state["connected"]:
            return  # pagina 'ververst' tijdens de storing: deze audio is weg
        frame = _frame(vlag, state["reeks_nr"], nr, payload)
        wachtrij.append((nr, frame, n, await send_raw(frame)))
        grens = state["nr"] - RESEND_RETAIN_SAMPLES
        while wachtrij and wachtrij[0][0] != "tekst" and wachtrij[0][3] and wachtrij[0][0] + wachtrij[0][2] < grens:
            wachtrij.pop(0)
        if state["connected"] and time.monotonic() - state["laatste_klok"] > KLOK_ELKE_S:
            state["laatste_klok"] = time.monotonic()
            asyncio.create_task(klok_sync())

    async def drop_and_reconnect():
        ws = state["ws"]
        state["connected"] = False
        events.append({"drop_at_wall": round(time.monotonic() - t0_holder["t0"], 2)})
        try:
            ws.transport.abort()  # hard weg, geen close-frame (netwerkstoring)
        except Exception:
            await ws.close()
        await asyncio.sleep(drop_for_s)
        if drop_restart:
            # Verse pagina ("Doorgaan met deze sessie"): nieuwe pagina, nieuwe opnamereeks,
            # geen buffer. Hoe lang de onderbreking duurde, volgt uit de tijdlijn.
            wachtrij.clear()
            state.update(reeks=str(uuid.uuid4()), pagina=str(uuid.uuid4()), nr=0, volgend_anker=0)
            perf0_nieuw = time.monotonic()
            nonlocal perf0
            perf0 = perf0_nieuw
            cfg_msg = await connect(resume=True)
            events.append({"reconnected": cfg_msg.get("resumed"), "reeks_nr": cfg_msg.get("reeks_nr"),
                           "restart": True})
            return
        # Zoals app.js tryReconnect: eerst alles nasturen, pas daarna weer live (in de browser
        # kan er niets tussendoor; hier blijven nieuwe frames tot dan in de wachtrij).
        cfg_msg = await connect(resume=True, live=False)
        volgend = int(cfg_msg.get("volgend_nr", 0))
        oudste = next((m[0] for m in wachtrij if m[0] != "tekst"), state["nr"])
        if volgend < oudste:
            errors.append(f"herverbinding: server mist {volgend}..{oudste} en dat zit niet meer in de buffer")
        resent, i = 0, 0
        while i < len(wachtrij):               # lengte kan groeien terwijl we nasturen
            m = wachtrij[i]
            i += 1
            if m[0] == "tekst":
                await send_raw(m[1], ook_offline=True)   # ankers altijd opnieuw; de server negeert dubbele
                continue
            nr, frame, n, _ = m
            wachtrij[i - 1] = (nr, frame, n, True)
            if nr + n <= volgend:
                continue
            if nr < volgend:
                skip = volgend - nr
                frame = _frame(frame[0], state["reeks_nr"], volgend, frame[7 + skip * 2:])
            await send_raw(frame, ook_offline=True)
            resent += (len(frame) - 7) // 2
        state["connected"] = True
        asyncio.create_task(klok_sync())
        events.append({"reconnected": cfg_msg.get("resumed"), "volgend_nr": volgend,
                       "resent_s": round(resent / SR, 2)})
        if not cfg_msg.get("resumed"):
            errors.append(f"herverbinding niet als hervatting bevestigd: {cfg_msg}")

    await connect(resume=False)
    await start_evt.wait()
    t0 = t0_holder["t0"]
    if client_gate:
        frames = list(client_gate_frames(pcm, client_gate))
        per_batch = max(1, int(SR * chunk_ms / 1000 / GATE_FRAME_SAMPLES))
        batch_dur = per_batch * GATE_FRAME_SAMPLES / SR
    else:
        step = int(SR * 2 * chunk_ms / 1000)
        frames = [(1, pcm[off:off + step]) for off in range(0, len(pcm), step)]  # vlag 1 = naar ASR
        per_batch, batch_dur = 1, chunk_ms / 1000
    reconnect_task = None
    for b, i in enumerate(range(0, len(frames), per_batch)):
        audio_t = b * batch_dur
        target = t0 + audio_t / speed
        delay = target - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        if drop_at_s is not None and reconnect_task is None and audio_t >= drop_at_s:
            reconnect_task = asyncio.create_task(drop_and_reconnect())
            await asyncio.sleep(0)
        for vlag, data in frames[i:i + per_batch]:
            await send_frame(vlag, data)
    if reconnect_task is not None:
        await reconnect_task
    await state["ws"].send(b"")  # leeg bericht = Stop (zie audio_processor.process_audio)
    try:
        await asyncio.wait_for(got_ready.wait(), timeout=stop_timeout)
    except asyncio.TimeoutError:
        errors.append(f"geen ready_to_stop binnen {stop_timeout}s na Stop")
    # Zoals de browser: niet zelf sluiten, de server hoort dat na ready_to_stop te doen.
    try:
        await asyncio.wait_for(state["closed_by_server"].wait(), timeout=15)
    except asyncio.TimeoutError:
        errors.append("server sloot de verbinding niet na ready_to_stop (geen opruiming/automatisch Ververs)")
        await state["ws"].close()
    try:
        await asyncio.wait_for(state["recv"], timeout=10)
    except Exception:
        pass
    return {"messages": messages, "errors": errors, "events": events,
            "sent_pcm_bytes": state["nr"] * 2}


async def wait_auto_refresh(server: str, session_id: str, start_timeout_s: float = 20.0,
                            done_timeout_s: float = 900.0):
    """Wacht op het automatische Ververs na Stop. None = niet gestart binnen
    start_timeout_s (bv. TRIVIAS_AUTO_REFRESH=0); anders de eindstatus."""
    t0 = time.monotonic()
    started = False
    while time.monotonic() - t0 < done_timeout_s:
        try:
            st = http_json("GET", f"{server}/sessions/{session_id}/refresh_status")
        except Exception:
            st = {}
        if st.get("trigger") == "auto_after_stop" or st.get("status") == "running":
            started = True
            if st.get("status") in ("done", "failed"):
                return st
        elif not started and time.monotonic() - t0 > start_timeout_s:
            return None
        await asyncio.sleep(1.0)
    return {"status": "timeout"}


async def run_scenario(name: str, server: str, speed: float, chunk_ms: int, do_refresh: bool,
                       out_dir: Path, client_gate: float | None = None,
                       server_log: str | None = None,
                       drop_at_s: float | None = None, drop_for_s: float = 0.0,
                       drop_restart: bool = False) -> dict:
    sdir = SCENARIOS / name
    ref = json.loads((sdir / "reference.json").read_text(encoding="utf-8"))
    session_id = str(uuid.uuid4())
    ws_base = server.replace("http://", "ws://").replace("https://", "wss://")
    print(f"[{name}] session={session_id} duur={ref['duration_ms'] / 1000:.0f}s speed={speed}")

    log_offset = server_log_offset(server_log)
    start_evt, t0_holder = asyncio.Event(), {}
    tasks = {
        ch: asyncio.create_task(stream_channel(
            ws_base, session_id, ch, cfg, read_pcm(sdir / f"{ch}.wav"), start_evt, t0_holder,
            speed, chunk_ms, stop_timeout=180 + ref["duration_ms"] / 1000, client_gate=client_gate,
            drop_at_s=drop_at_s, drop_for_s=drop_for_s, drop_restart=drop_restart))
        for ch, cfg in ref["channels"].items()
    }
    await asyncio.sleep(2.0)  # alle kanalen verbonden voor de gezamenlijke start
    t0_holder["t0"] = time.monotonic()
    start_evt.set()
    streamed = {}
    for ch, task in tasks.items():
        try:
            streamed[ch] = await task
        except Exception as e:
            streamed[ch] = {"messages": [], "errors": [f"{type(e).__name__}: {e}"]}
    wall = time.monotonic() - t0_holder["t0"]

    (out_dir / f"{name}.messages.json").write_text(
        json.dumps({ch: s["messages"] for ch, s in streamed.items()}, ensure_ascii=False), encoding="utf-8")

    result = {"scenario": name, "session_id": session_id, "wall_s": round(wall, 1),
              "errors": {ch: s["errors"] for ch, s in streamed.items() if s["errors"]}, "paths": {}}
    if drop_at_s is not None:
        result["connection_events"] = {ch: s.get("events") for ch, s in streamed.items()}

    # Sinds 2026-11-18 draait Ververs automatisch na Stop (server). Wacht daarop, dan
    # het incrementele transcript (bewaard vóór de refresh) en het definitieve lezen.
    auto = await wait_auto_refresh(server, session_id)
    if auto is None and do_refresh:
        result["errors"].setdefault("_refresh", []).append(
            "geen automatisch Ververs na Stop gestart (binnen 20 s) -- handmatig uitgevoerd")
    elif auto is not None:
        result["refresh_auto"] = auto
        if auto.get("status") != "done":
            result["errors"].setdefault("_refresh", []).append(f"automatisch Ververs: {auto}")

    incremental = {}
    for ch in ref["channels"]:
        try:
            q = urlencode({'channel_id': ch, 'version': 'incremental'})
            data = http_json("GET", f"{server}/sessions/{session_id}/transcript?{q}")
            incremental[ch] = data.get("segments", [])
            # Audio compleet? De WAV moet precies alles bevatten wat de client verstuurde --
            # ook na een storing (audio is het bewijs; 2026-11-18).
            sent_ms = streamed.get(ch, {}).get("sent_pcm_bytes", 0) / (SR * 2) * 1000
            wav_ms = data.get("duration_ms") or 0
            result.setdefault("wav_vs_sent_ms", {})[ch] = (round(wav_ms), round(sent_ms))
            if sent_ms and abs(wav_ms - sent_ms) > 100:
                result["errors"].setdefault(ch, []).append(
                    f"WAV {wav_ms / 1000:.2f}s != verstuurd {sent_ms / 1000:.2f}s (audio ontbreekt of dubbel)")
        except Exception as e:
            result["errors"].setdefault(ch, []).append(f"transcript ophalen: {e}")
            incremental[ch] = []
    result["paths"]["incremental"] = {
        ch: score_channel(ref["channels"][ch]["utterances"], incremental[ch]) for ch in ref["channels"]}

    if do_refresh:
        try:
            if auto is not None and auto.get("status") == "done":
                result["refresh_s"] = auto.get("duration_s")
                data = http_json("GET", f"{server}/sessions/{session_id}/transcript?channel_id=all")
            else:
                t = time.monotonic()
                data = http_json("POST", f"{server}/sessions/{session_id}/refresh_transcript")
                result["refresh_s"] = round(time.monotonic() - t, 1)
            by_ch = {ch: [s for s in data.get("segments", []) if s.get("channel_id") == ch] for ch in ref["channels"]}
            if drop_restart:
                # Audio uit de storing ontbreekt: dan MOET er een zichtbare markering staan.
                for ch in ref["channels"]:
                    if not any(str(s.get("id", "")).startswith("gap_") for s in by_ch[ch]):
                        result["errors"].setdefault(ch, []).append(
                            "geen markering '[opname onderbroken ...]' in het definitieve transcript")
                # De WAV mist de storing bewust (geen kunstmatige stilte), dus na het gat
                # verschuift de tijdas t.o.v. de referentie: scoren op tijd is dan zinloos.
                # Deze test controleert markering + WAV-volledigheid, niet de WER.
                result["note_restart"] = "geen WER/gemist-score: tijdas verschoven door bewust ontbrekende audio"
                result["paths"] = {}
            else:
                result["paths"]["refresh"] = {
                    ch: score_channel(ref["channels"][ch]["utterances"], by_ch[ch]) for ch in ref["channels"]}
        except Exception as e:
            result["errors"].setdefault("_refresh", []).append(str(e))

    # Live: beweegt live mee tijdens echte spraak? Een live-stilte langer dan
    # LIVE_STALL_FAIL_S binnen spraak is een fout (live-stilstand, 2026-11-15).
    result["live"] = {ch: score_live(ref["channels"][ch]["utterances"], streamed[ch]["messages"])
                      for ch in ref["channels"]}
    # Wachttijd tot definitief: hoe snel verschijnt de batch-tekst na het einde van een uiting.
    for ch in ref["channels"]:
        result["live"][ch].update(score_batch_latency(ref["channels"][ch]["utterances"], streamed[ch]["messages"]))
    if speed != 1.0:
        result["live_note"] = "speed != 1: live-timing niet vergelijkbaar met audiotijd"
    elif drop_at_s is not None:
        # Na een storing komt de gebufferde audio in één keer binnen en moet live die
        # inhalen: achterstand/stilstand rond de storing is dan verwacht, geen fout.
        result["live_note"] = "storingstest: live-achterstand/-stilte rond de storing verwacht, niet als fout geteld"
    else:
        for ch, lm in result["live"].items():
            if lm["live_max_gap_s"] > LIVE_STALL_FAIL_S:
                result["errors"].setdefault(f"{ch}/live", []).append(
                    f"live stil tijdens spraak: {lm['live_max_gap_s']}s (bij {lm['live_max_gap_at_s']})")
            if lm["live_lag_p90_s"] is not None and lm["live_lag_p90_s"] > LIVE_LAG_FAIL_S:
                result["errors"].setdefault(f"{ch}/live", []).append(
                    f"live-tijdstempels lopen achter: p90 {lm['live_lag_p90_s']}s (mediaan {lm['live_lag_median_s']}s)")
    # Definitieve tekst: ELKE gemiste uiting is een fout, ongeacht de basislijn --
    # voor de doelgroep (gehoren/zittingen) is een ontbrekende zin onacceptabel (2026-11-15).
    for pad, per_ch in result["paths"].items():
        for ch, m in per_ch.items():
            if m["missed"] > 0:
                result["errors"].setdefault(f"{ch}/{pad}", []).append(
                    f"{m['missed']}/{m['n_ref_utterances']} uiting(en) ontbreken in de definitieve tekst "
                    f"(waarvan {m.get('missed_marked', 0)} zichtbaar als '[geen betrouwbare tekst]', "
                    f"{m['missed'] - m.get('missed_marked', 0)} onzichtbaar)")
    # Serverlog: exceptions/time-outs tijdens deze run zijn fouten.
    result["server_log"] = server_log_errors(server_log, log_offset)
    result["server_log_info"] = server_log_errors(server_log, log_offset, SERVER_LOG_INFO_PATTERNS)
    if result["server_log"]:
        result["errors"].setdefault("_serverlog", []).extend(f"{k}: {v}x" for k, v in result["server_log"].items())
    return result


def compare(results: list, baseline: dict) -> list:
    """Regressies t.o.v. de basislijn, als leesbare regels."""
    regressions = []
    base = {r["scenario"]: r for r in baseline.get("results", [])}
    for r in results:
        b = base.get(r["scenario"])
        if not b:
            continue
        for path, chans in r["paths"].items():
            for ch, m in chans.items():
                bm = b.get("paths", {}).get(path, {}).get(ch)
                if not bm:
                    continue
                tag = f"{r['scenario']}/{path}/{ch}"
                if m["wer"] is not None and bm["wer"] is not None and m["wer"] - bm["wer"] > WER_REGRESSION:
                    regressions.append(f"{tag}: WER {bm['wer']:.3f} -> {m['wer']:.3f}")
                for k in ("missed", "spurious", "live_fallback"):
                    if m[k] - bm[k] > COUNT_REGRESSION:
                        regressions.append(f"{tag}: {k} {bm[k]} -> {m[k]}")
                if m["ts_max_ms"] is not None and bm["ts_max_ms"] is not None \
                        and m["ts_max_ms"] - bm["ts_max_ms"] > TS_REGRESSION_MS:
                    regressions.append(f"{tag}: ts_max {bm['ts_max_ms']} -> {m['ts_max_ms']} ms")
        for ch, lm in r.get("live", {}).items():
            blm = b.get("live", {}).get(ch)
            if not blm:
                continue
            tag = f"{r['scenario']}/live/{ch}"
            if lm["live_missed"] > blm["live_missed"]:
                regressions.append(f"{tag}: live_missed {blm['live_missed']} -> {lm['live_missed']}")
            if lm["live_max_gap_s"] - blm["live_max_gap_s"] > LIVE_GAP_REGRESSION_S:
                regressions.append(f"{tag}: live_max_gap {blm['live_max_gap_s']} -> {lm['live_max_gap_s']} s")
    return regressions


def fmt(v, pct=False):
    if v is None:
        return "-"
    return f"{v * 100:.1f}%" if pct else str(v)


def write_markdown(md_path: Path, results: list, regressions: list, health: dict) -> None:
    lines = [f"# E2E-rapport {datetime.now(timezone.utc).isoformat(timespec='seconds')}", "",
             f"Server: model={health.get('model', '?')} ", ""]
    lines += ["| scenario | pad | kanaal | WER | CER | gemist | spurious | live-fallback | ts med/max ms |",
              "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        for path, chans in r["paths"].items():
            for ch, m in chans.items():
                lines.append(f"| {r['scenario']} | {path} | {ch} | {fmt(m['wer'], True)} | {fmt(m['cer'], True)} | "
                             f"{m['missed']}/{m['n_ref_utterances']} | {m['spurious']} | {m['live_fallback']} | "
                             f"{fmt(m['ts_median_ms'])}/{fmt(m['ts_max_ms'])} |")
    lines += ["", "## Live en wachttijd tot definitief", "",
              "| scenario | kanaal | live gemist | langste live-stilte | live-achterstand med/p90 | live-tekst WER | definitief na (med/p90/max) | niet binnen sessie |",
              "|---|---|---|---|---|---|---|---|"]
    for r in results:
        for ch, lm in r.get("live", {}).items():
            lines.append(f"| {r['scenario']} | {ch} | {lm['live_missed']} | {lm['live_max_gap_s']} s "
                         f"(bij {lm['live_max_gap_at_s']}) | {lm['live_lag_median_s']}/{lm['live_lag_p90_s']} s | "
                         f"{lm.get('live_text_wer')} | "
                         f"{lm.get('batch_latency_median_s')}/{lm.get('batch_latency_p90_s')}/{lm.get('batch_latency_max_s')} s | "
                         f"{lm.get('batch_not_in_session')} |")
    lines += ["", "Live-decoder (serverlog, per scenario): " + "; ".join(
        f"{r['scenario']}: {r.get('server_log_info') or {}}" for r in results)]
    errs = [(r["scenario"], ch, e) for r in results for ch, es in r["errors"].items() for e in es]
    lines += ["", "## Fouten", ""] + ([f"- {s}/{c}: {e}" for s, c, e in errs] or ["Geen."])
    lines += ["", "## Regressies t.o.v. basislijn", ""] + ([f"- {x}" for x in regressions] or ["Geen."])
    for r in results:
        for path, chans in r["paths"].items():
            for ch, m in chans.items():
                if m["spurious_segments"] or m["missed_utterances"]:
                    lines += ["", f"### {r['scenario']} / {path} / {ch}"]
                    lines += [f"- spurious @{s['start_ms']}ms: {s['text']}" for s in m["spurious_segments"]]
                    lines += [f"- gemist: {t}" for t in m["missed_utterances"]]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenarios", nargs="*", help="namen; leeg = alle gebouwde scenario's")
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--speed", type=float, default=1.0, help="1.0 = realtime (zoals een echte microfoon)")
    ap.add_argument("--chunk-ms", type=int, default=100)
    ap.add_argument("--no-refresh", action="store_true")
    ap.add_argument("--save-baseline", action="store_true")
    ap.add_argument("--server-log", default="/workspace/trivias.log",
                    help="serverlog om foutpatronen in te tellen (leeg = overslaan)")
    ap.add_argument("--client-gate", type=float, default=None,
                    help="boots de browser-gate na met deze RMS-drempel (bv. 0.015); standaard altijd open")
    ap.add_argument("--drop-at", type=float, default=None,
                    help="laat de verbinding op deze audiotijd (s) hard wegvallen, zoals een netwerkstoring")
    ap.add_argument("--drop-for", type=float, default=20.0,
                    help="duur van de storing (s); daarna opnieuw verbinden met resume=1 en nasturen")
    ap.add_argument("--drop-restart", action="store_true",
                    help="na de storing als verse pagina hervatten (nieuwe opnamereeks): audio uit de "
                         "storing is weg, server moet een zichtbare markering plaatsen")
    args = ap.parse_args()

    try:
        health = http_json("GET", f"{args.server}/health", timeout=10)
    except Exception as e:
        print(f"Server niet bereikbaar op {args.server}: {e}")
        return 2
    login(args.server)

    names = args.scenarios or sorted(p.name for p in SCENARIOS.iterdir() if (p / "reference.json").exists())
    if not names:
        print("Geen scenario's gevonden -- eerst: python tests/e2e/build_scenarios.py")
        return 2

    out_dir = RESULTS / datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for name in names:
        try:
            results.append(asyncio.run(run_scenario(name, args.server, args.speed, args.chunk_ms,
                                                    not args.no_refresh, out_dir, args.client_gate,
                                                    args.server_log or None,
                                                    args.drop_at, args.drop_for, args.drop_restart)))
        except Exception as e:
            results.append({"scenario": name, "errors": {"_run": [f"{type(e).__name__}: {e}"]}, "paths": {}})

    baseline = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    regressions = compare(results, baseline)
    report = {"health": health, "args": vars(args), "results": results, "regressions": regressions}
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    write_markdown(out_dir / "report.md", results, regressions, health)
    print((out_dir / "report.md").read_text(encoding="utf-8"))
    if args.save_baseline:
        BASELINE.write_text(json.dumps({"saved": out_dir.name, "results": results}, ensure_ascii=False, indent=1),
                            encoding="utf-8")
        print(f"Basislijn opgeslagen: {BASELINE}")

    has_errors = any(r["errors"] for r in results)
    return 1 if (has_errors or regressions) else 0


if __name__ == "__main__":
    sys.exit(main())
