"""Echte browser (Chrome en Edge, headless) tegen de echte server, zonder GPU en zonder spraakmodel.

    python tests/test_browser_echt.py                        # alle combinaties, parallel
    python tests/test_browser_echt.py chrome 48000 8811 [apparaat|generator]   # één combinatie

Wat echt is: de pagina zoals de server hem uitlevert, AudioContext + AudioWorklet + recorder-worker
van de browser, WebSocket /ws, de ontvangst (opname_ontvangst), het tijdlijnlogboek, de echte
AudioProcessor met zijn WAV-schrijver, de REST-eindpunten, de terugluister-UI en de speler.
Wat nagebootst is:
- de microfoon: een toon van 1 kHz die volgens een vast pseudowillekeurig patroon per 200 ms aan of
  uit gaat, voor alle kanalen uit dezelfde bron (zo is de ware onderlinge tijd bekend);
- de ASR: transcriptie staat uit; een hulpje schrijft per 2 s kanaalaudio een regel "toon i",
  zodat de sessie in de UI te openen is;
- de bemonsteringsfrequentie: de AudioContext van de pagina krijgt 44,1 of 48 kHz opgelegd.

Scenario (± 40 s): start met 2 kanalen → pauze 3 s → verbinding tolk verbroken (herstel + nasturen)
→ pagina verversen tijdens de opname → wachttijd server voorbij → sessie openen → "Doorgaan" →
Stop → terugluisteren met beide kanalen en met één kanaal.

Controles (vooraf vastgelegd):
1. geen JavaScript-fout in de pagina;
2. tijdlijn: precies één pauze, even lang als tussen de twee kliktijden op de pagina (± 50 ms), een "gestopt en hervat" op elk kanaal, geen
   ontbrekende audio (nasturen werkte); "opname onderbroken" alleen ≤ 100 ms (opstartsprong, gemeld);
3. geen audio dubbel of zoek in onze keten: de WAV is per reeks byte-gelijk aan de PCM die de
   recorder-worker van de pagina afgaf (transport, nasturen, ontvangst, WAV-schrijver); verschuift
   de inhoud binnen een doorlopend stuk toch (flank naast het 200 ms-raster), dan gebeurde dat vóór
   de worklet, in de browser: gemeld als BEKEND;
4. relatieve synchronisatie (alleen bron generator: dezelfde inhoud op beide kanalen): dezelfde flank
   ligt op beide kanalen ≤ 100 ms uit elkaar op sessietijd (fout); boven 50 ms en buiten de opgegeven
   onzekerheid wordt gemeld als BEKEND (buffer van de browser, zie het rapport; norm in F4);
5. UI: markeringen voor pauze en gestopt-en-hervat in het transcript, grijze/rode banen;
6. afspelen met één kanaal: een sprong over de onderbreking en de pauze noemt die in de melding;
   met beide kanalen: de pauze wordt met melding overgeslagen.
Absolute tijd (kloktijd van een flank tegen de klok van de toongenerator) wordt gemeten en
gerapporteerd; dat is browser-intern (zonder microfoon en luidspreker), het echte criterium is F4.
"""

import asyncio
import importlib.util
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import types
import urllib.request
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
BROWSERS = {
    "chrome": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
               r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
               "/usr/bin/google-chrome", "/usr/bin/chromium"],
    "edge": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
             r"C:\Program Files\Microsoft\Edge\Application\msedge.exe", "/usr/bin/microsoft-edge"],
}
# (browser, frequentie van de AudioContext, bron). Bron "apparaat": Chrome's eigen nepmicrofoon speelt
# een patroonbestand af (de echte opnameweg van de browser); beide kanalen krijgen hetzelfde apparaat,
# dus dezelfde inhoud op hetzelfde moment. Bron "generator": een toon uit een eigen AudioContext van
# de pagina; daarvan is de wandkloktijd van elke flank bekend (absolute tijd, browser-intern).
COMBINATIES = [("chrome", 48000, "apparaat"), ("chrome", 44100, "apparaat"), ("edge", 48000, "apparaat"),
               ("edge", 44100, "apparaat"), ("chrome", 48000, "generator")]
SLOT_MS = 200
GRACE_S = 3


def browser_pad(naam):
    return next((p for p in BROWSERS[naam] if os.path.exists(p)), None)


# ============================================================================ alle combinaties
def alles():
    try:
        import websockets  # noqa: F401
    except ImportError:
        print("OVERGESLAGEN: python-pakket websockets ontbreekt")
        return 0
    procs = []
    # De tijdmeting (generator) eerst alleen: onder de belasting van vijf browsers tegelijk schommelt
    # de buffer van de browser meer en is de meting minder betrouwbaar. De rest daarna tegelijk.
    for i, (br, rate, bron) in sorted(enumerate(COMBINATIES), key=lambda x: x[1][2] != "generator"):
        if procs and procs[-1][0][1].endswith("generator") and bron != "generator":
            procs[-1][1].wait()
        if not browser_pad(br):
            print(f"OVERGESLAGEN {br} {rate}: browser niet gevonden")
            continue
        procs.append(((br, f"{rate} {bron}"), subprocess.Popen(
            [sys.executable, __file__, br, str(rate), str(8811 + 10 * i), bron],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONIOENCODING": "utf-8"})))
    fout = 0
    for (br, rate), p in procs:
        try:
            uit, _ = p.communicate(timeout=240)
        except subprocess.TimeoutExpired:
            p.kill()
            uit, _ = p.communicate()
            print(f"FOUT {br} {rate}: duurde langer dan 4 min")
            fout += 1
        regels = uit.decode("utf-8", "replace").splitlines()
        for r in regels:
            if r.startswith(("OK", "FOUT", "MEET", "INFO", "BEKEND", "OVERGESLAGEN")) or "Error" in r or "Traceback" in r:
                print(f"[{br} {rate}] {r}")
        if p.returncode != 0:
            fout += 1
            if not any(r.startswith("FOUT") for r in regels):
                print("\n".join(regels[-30:]))
    print(f"\n{len(procs) - fout}/{len(procs)} combinaties geslaagd")
    return 1 if fout else 0


# ============================================================================ één combinatie
def een(browser, rate, poort, bron="apparaat"):
    exe = browser_pad(browser)
    if not exe:
        print(f"OVERGESLAGEN: {browser} niet gevonden")
        return 0
    werk = Path(tempfile.mkdtemp(prefix="trivias_browser_"))
    os.chdir(werk)
    os.environ.update({"TRIVIAS_AUTH_DIR": str(werk / "auth"), "TRIVIAS_LOG_FILE": str(werk / "server.log"),
                       "TRIVIAS_RECONNECT_GRACE_S": str(GRACE_S)})
    sys.argv = ["test"]
    _hulzen_voor_ontbrekende_modules()
    sys.path.insert(0, str(ROOT))
    S = _server(werk)

    import uvicorn
    srv = uvicorn.Server(uvicorn.Config(S.app, host="127.0.0.1", port=poort, log_level="warning", lifespan="off"))
    threading.Thread(target=srv.run, daemon=True).start()
    stop_asr = threading.Event()
    threading.Thread(target=_nep_asr, args=(werk / "recordings", stop_asr), daemon=True).start()
    profiel = werk / "profiel"
    dbg = poort + 1000
    extra = []
    if bron == "apparaat":
        patroon = werk / "patroon.wav"
        _schrijf_patroon(patroon)
        extra = ["--use-fake-device-for-media-stream", f"--use-file-for-fake-audio-capture={patroon}"]
    br = subprocess.Popen([exe, "--headless=new", f"--remote-debugging-port={dbg}", f"--user-data-dir={profiel}",
                           "--no-first-run", "--no-default-browser-check", "--autoplay-policy=no-user-gesture-required",
                           "--use-fake-ui-for-media-stream", "--mute-audio", "--disable-background-timer-throttling",
                           "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
                           *extra, "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return asyncio.run(_scenario(S, f"http://127.0.0.1:{poort}", dbg, rate, browser, werk, bron))
    finally:
        stop_asr.set()
        br.terminate()
        try:
            br.wait(10)
        except subprocess.TimeoutExpired:
            br.kill()
        _stop_browser_met_profiel(profiel)
        srv.should_exit = True
        shutil.rmtree(profiel, ignore_errors=True)


def _stop_browser_met_profiel(profiel):
    """Edge (en soms Chrome) laat op Windows na terminate() processen draaien die de debugpoort
    bezet houden; de volgende run krijgt dan "browser niet bereikbaar". Stop alleen de processen
    met DIT testprofiel."""
    if os.name != "nt":
        return
    filt = str(profiel).replace("'", "''")
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe' OR Name='chrome.exe'\" | "
                    f"Where-Object {{ $_.CommandLine -like '*{filt}*' }} | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)


def _hulzen_voor_ontbrekende_modules():
    """Modelbibliotheken die op deze machine ontbreken (torch e.d.) als lege hulzen: de server
    importeert ze, maar zonder transcriptie worden ze niet gebruikt."""
    import importlib.abc
    import importlib.machinery

    namen = [n for n in ("torch", "torchaudio", "tiktoken", "triton", "numba", "transformers")
             if importlib.util.find_spec(n) is None]

    class Huls(types.ModuleType):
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

    class Hulzen(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, name, path, target=None):
            if name.split(".")[0] in namen:
                return importlib.machinery.ModuleSpec(name, self, is_package=True)

        def create_module(self, spec):
            return Huls(spec.name)

        def exec_module(self, module):
            pass

    sys.meta_path.insert(0, Hulzen())


def _server(werk):
    from contextlib import asynccontextmanager

    import whisperlivekit.TriviasServer as S
    from whisperlivekit.audio_processor import AudioProcessor
    from whisperlivekit.core import TranscriptionEngine

    (werk / "recordings").mkdir(exist_ok=True)

    @asynccontextmanager
    async def geen_modellen(_app):
        yield

    S.app.router.lifespan_context = geen_modellen
    S.auth.user_from_token = lambda _t: {"username": "proef", "roles": ["admin", "user"], "full_name": "Proef",
                                           "permissions": sorted(set().union(*S.auth.ROLE_PERMISSIONS.values()))}
    S.args.pcm_input = True
    S.AUTO_REFRESH_AFTER_STOP = False
    eng = TranscriptionEngine(no_transcription=True, no_vac=True, pcm_input=True)
    eng.batch_asr = None              # zonder transcriptie zet de engine dit niet
    eng._batch_asr_registry = {}
    S.transcription_engine = eng
    class EchteProcessor(AudioProcessor):
        """De echte AudioProcessor (ontvangst, buffer, WAV-schrijver ongewijzigd). Alleen: zonder
        transcriptie wacht hij na elke 0,1 s audio 0,1 s (upstream-rem voor 'alleen sprekerherkenning',
        audio_processor.handle_pcm_data). Dan kan ontvangen hooguit realtime en loopt het onder belasting
        seconden achter -- in productie (transcriptie aan) bestaat die rem niet. Na het opstarten wordt
        args.transcription alleen nog daar gelezen; een eigen kopie met True schakelt alleen de rem uit."""

        def __init__(self, **kw):
            super().__init__(**kw)
            import copy
            self.args = copy.copy(self.args)
            self.args.transcription = True

    S.AudioProcessor = EchteProcessor
    return S


def _patroon_bits(n):
    """Dezelfde reeks als de generator in INIT_JS: per slot van 200 ms aan (1) of uit (0)."""
    x, uit = 20261221, []
    for _ in range(n):
        x = (x * 1103515245 + 12345) & 0xFFFFFFFF
        uit.append((x >> 16) & 1)
    return uit


def _schrijf_patroon(pad, rate=48000, seconden=300):
    bits = _patroon_bits(seconden * 1000 // SLOT_MS)
    per = rate * SLOT_MS // 1000
    t = np.arange(len(bits) * per) / rate
    env = np.repeat(np.array(bits, dtype=np.float32), per)
    x = (0.3 * np.sin(2 * np.pi * 1000 * t) * env * 32767).astype("<i2")
    with wave.open(str(pad), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)  # noqa: E702
        w.writeframes(x.tobytes())


def _ververs_status(n):
    """verwerking + kwaliteit zoals Ververs ze schrijft (segment_status.py); elke 3e regel vraagt
    aandacht van de automatische controle."""
    aandacht = n % 3 == 1
    return {"verwerking": {"stap": "ververs", "run_id": "rtest", "herkomst_tekst": "ververs"},
            "kwaliteit": {"regels_versie": "kwaliteit-1", "oordeel": "aandacht" if aandacht else "geen_bijzonderheden",
                          "reden": "onzekere_herkenning" if aandacht else None,
                          "redenen": ["onzekere_herkenning"] if aandacht else [], "gevolg": "tekst_gebruikt",
                          "signalen": {}}}


def _nep_asr(rec, stop):
    """Nagebootste ASR: per WAV een transcript met een regel per 2 s kanaalaudio."""
    while not stop.wait(1.0):
        for w in rec.glob("session_*.wav"):
            try:
                n = w.stat().st_size // 32 - 1
                ch = w.stem.split("_")[2]
                segs = [{"id": f"refresh_{a}", "type": "segment_update", "state": "FINAL", "start_ms": a,
                         "end_ms": min(a + 1500, n), "text_final": f"{ch} toon {a // 2000}",
                         "text_batch": f"{ch} toon {a // 2000}", **_ververs_status(a // 2000)}
                        for a in range(0, max(0, n - 1500), 2000)]
                tmp = w.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(segs), encoding="utf-8")
                os.replace(tmp, w.with_suffix(".json"))
            except OSError:
                pass


# ============================================================================ pagina-injectie
INIT_JS = r"""
(() => {
  const RATE = %RATE%;
  const GENERATOR = %GENERATOR%;
  localStorage.setItem("trivias_channel_config", JSON.stringify([
    { uid: "ch_a", roleId: "employee", deviceId: "", language: "nl", language2: null },
    { uid: "ch_b", roleId: "interpreter", deviceId: "", language: "nl", language2: null }]));
  window.confirm = () => true;
  window.__meldingen = [];
  window.alert = (m) => window.__meldingen.push(String(m));
  const Echt = window.AudioContext;
  window.AudioContext = class extends Echt { constructor(o) { super({ ...(o || {}), sampleRate: RATE }); } };
  window.webkitAudioContext = window.AudioContext;
  // Gedeelde bron: 1 kHz, per slot van 200 ms aan of uit volgens een vaste reeks.
  let bron = null;
  async function maakBron() {
    const ctx = new Echt({ sampleRate: RATE });
    await ctx.resume();
    const osc = ctx.createOscillator(); osc.frequency.value = 1000;
    const gain = ctx.createGain(); gain.gain.value = 0;
    osc.connect(gain); osc.start();
    const t0 = Math.ceil(ctx.currentTime) + 0.5;
    let x = 20261221, vorig = 0;
    const flanken = [];
    for (let i = 0; i < 5 * 60 * 5; i++) {          // 5 min
      x = (Math.imul(x, 1103515245) + 12345) >>> 0;
      const aan = (x >>> 16) & 1;
      if (aan !== vorig) gain.gain.setValueAtTime(aan ? 0.3 : 0, t0 + i * 0.2);
      if (aan && !vorig) flanken.push(t0 + i * 0.2);
      vorig = aan;
    }
    const klok = [];
    const meet = () => { const ts = ctx.getOutputTimestamp();
      klok.push([ts.contextTime, ts.performanceTime + performance.timeOrigin, ctx.currentTime,
                 performance.now() + performance.timeOrigin, (ctx.outputLatency || 0) + (ctx.baseLatency || 0)]); };
    meet(); setInterval(meet, 2000);
    bron = { ctx, gain, flanken, klok, t0 };
    window.__bron = { flanken, klok, t0, rate: ctx.sampleRate };
    return bron;
  }
  if (GENERATOR) {
    navigator.mediaDevices.getUserMedia = async (c) => {
      const b = bron || await maakBron();
      const dest = b.ctx.createMediaStreamDestination();
      b.gain.connect(dest);
      return dest.stream;
    };
    navigator.mediaDevices.enumerateDevices = async () => [
      { deviceId: "", kind: "audioinput", label: "Toongenerator", groupId: "s" }];
  }
  // Wat de recorder-worker aan het transport geeft (opnamenummer + PCM), per worker, naar de test
  // (CDP-binding __pcmUit, gebundeld per 50 ms en bij het verlaten van de pagina): de WAV op de server moet hier byte-gelijk aan zijn.
  const EchteWorker = window.Worker;
  const paginaId = Math.random().toString(36).slice(2, 8);
  let nWorker = 0;
  window.Worker = function (url, opts) {
    const w = new EchteWorker(url, opts);
    const id = paginaId + "-" + (nWorker++);
    let rij = [], recent = [];   // recent: pakketten van de laatste 0,5 s (een binding-aanroep vlak
                                 // vóór het verversen komt soms niet meer aan)
    const leeg = () => {
      if (!rij.length || !window.__pcmUit) return;
      window.__pcmUit(JSON.stringify({ w: id, d: rij }));
      recent.push([performance.now(), rij]); rij = [];
      while (recent.length && performance.now() - recent[0][0] > 500) recent.shift();
    };
    setInterval(leeg, 50);
    // Bij verversen komt een laatste binding-aanroep niet altijd meer door: synchroon in
    // sessionStorage (overleeft het verversen) en na het herladen alsnog doorsturen.
    window.addEventListener("pagehide", () => {
      const d = recent.flatMap((r) => r[1]).concat(rij);
      if (!d.length) return;
      const oud = JSON.parse(sessionStorage.getItem("__pcmRest") || "[]");
      oud.push({ w: id, d }); rij = [];
      sessionStorage.setItem("__pcmRest", JSON.stringify(oud));
    });
    w.addEventListener("message", (e) => {
      const d = e.data;
      if (!d || !d.buffer || d.nr === undefined) return;
      const b = new Uint8Array(d.buffer);
      let s = ""; for (let i = 0; i < b.length; i++) s += String.fromCharCode(b[i]);
      rij.push([d.nr, btoa(s)]);
    });
    return w;
  };
  window.Worker.prototype = EchteWorker.prototype;
  const stuurRest = () => {
    const rest = sessionStorage.getItem("__pcmRest");
    if (!rest) return;
    if (!window.__pcmUit) { setTimeout(stuurRest, 20); return; }   // binding nog niet geïnstalleerd
    for (const m of JSON.parse(rest)) window.__pcmUit(JSON.stringify(m));
    sessionStorage.removeItem("__pcmRest");
  };
  stuurRest();
  const EchteWS = window.WebSocket;
  window.__ws = [];
  window.WebSocket = function (url, p) {
    const ws = p === undefined ? new EchteWS(url) : new EchteWS(url, p);
    window.__ws.push(ws);
    return ws;
  };
  window.WebSocket.prototype = EchteWS.prototype;
  Object.assign(window.WebSocket, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });
})();
"""


class CDP:
    """Minimale Chrome DevTools Protocol-client (alleen wat deze test nodig heeft)."""

    def __init__(self, ws):
        self.ws, self.n, self.wacht, self.fouten, self.console = ws, 0, {}, [], []
        self.pcm = {}  # worker-id -> {nr: bytes}
        self.lezer = asyncio.create_task(self._lees())

    @classmethod
    async def open(cls, dbg):
        import websockets
        for _ in range(100):
            try:
                lijst = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{dbg}/json/list", timeout=2).read())
                pag = next(t for t in lijst if t.get("type") == "page")
                break
            except Exception:
                await asyncio.sleep(0.2)
        else:
            raise RuntimeError("browser niet bereikbaar")
        return cls(await websockets.connect(pag["webSocketDebuggerUrl"], max_size=None))

    async def _lees(self):
        async for m in self.ws:
            d = json.loads(m)
            if "id" in d and d["id"] in self.wacht:
                self.wacht.pop(d["id"]).set_result(d)
            elif d.get("method") == "Runtime.exceptionThrown":
                e = d["params"]["exceptionDetails"]
                self.fouten.append((e.get("exception") or {}).get("description") or e.get("text"))
            elif d.get("method") == "Runtime.bindingCalled" and d["params"]["name"] == "__pcmUit":
                import base64
                m = json.loads(d["params"]["payload"])
                blokken = self.pcm.setdefault(m["w"], {})
                for nr, b64 in m["d"]:
                    blokken[nr] = base64.b64decode(b64)
            elif d.get("method") == "Runtime.consoleAPICalled":
                p = d["params"]
                self.console.append(f"{p['type']}: " + " ".join(str(a.get("value", a.get("description", "")))
                                                               for a in p.get("args", [])))

    async def __call__(self, method, **params):
        self.n += 1
        f = asyncio.get_running_loop().create_future()
        self.wacht[self.n] = f
        await self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        d = await asyncio.wait_for(f, 30)
        if "error" in d:
            raise RuntimeError(f"{method}: {d['error']}")
        return d.get("result", {})

    async def js(self, expr):
        r = await self("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(f"js-fout in {expr[:60]}: {r['exceptionDetails']}")
        return r.get("result", {}).get("value")

    async def tot(self, expr, max_s=15.0, stap=0.2):
        eind = time.monotonic() + max_s
        while time.monotonic() < eind:
            v = await self.js(expr)
            if v:
                return v
            await asyncio.sleep(stap)
        raise AssertionError(f"niet gehaald binnen {max_s} s: {expr}")


async def _scenario(S, url, dbg, rate, browser, werk, bron):
    cdp = await CDP.open(dbg)
    try:
        return await _scenario_in(cdp, S, url, rate, browser, werk, bron)
    except Exception:
        print("INFO console van de pagina (laatste 25):")
        for c in cdp.console[-25:]:
            print("INFO   ", c[:300])
        print("INFO JavaScript-fouten:", cdp.fouten, "meldingen:", await cdp.js("window.__meldingen"))
        raise


async def _scenario_in(cdp, S, url, rate, browser, werk, bron):
    await cdp("Page.enable")
    await cdp("Runtime.enable")
    await cdp("Runtime.addBinding", name="__pcmUit")
    await cdp("Page.addScriptToEvaluateOnNewDocument", source=INIT_JS.replace("%RATE%", str(rate))
              .replace("%GENERATOR%", "true" if bron == "generator" else "false"))
    await cdp("Page.navigate", url=url + "/")
    await cdp.tot("document.readyState === 'complete'")
    open_ws = "window.__ws.filter(w => w.readyState === 1 && w.url.includes('/ws?')).length"

    # ---- start, pauze, verbinding weg
    await cdp.js("document.getElementById('recordButton').click()")
    await cdp.tot(f"{open_ws} >= 2", 20)
    sid = await cdp.js("new URL(window.__ws.find(w => w.url.includes('/ws?')).url).searchParams.get('session_id')")
    werkelijke_rate = await cdp.js("(() => { const c = new AudioContext(); const r = c.sampleRate; c.close(); return r; })()")
    await asyncio.sleep(5)
    t_pauze = await cdp.js("(() => { document.getElementById('pauseButton').click(); return performance.now(); })()")
    await asyncio.sleep(3)
    t_hervat = await cdp.js("(() => { document.getElementById('pauseButton').click(); return performance.now(); })()")
    await asyncio.sleep(3)
    await cdp.js("window.__ws.find(w => w.readyState === 1 && w.url.includes('channel_id=interpreter')).close()")
    await asyncio.sleep(1)
    await cdp.tot(f"{open_ws} >= 2", 15)
    await asyncio.sleep(3)
    bron1 = await cdp.js("JSON.stringify(window.__bron || null)")

    # ---- pagina verversen tijdens de opname; wachttijd server voorbij; Doorgaan
    await cdp("Page.reload")
    await cdp.tot("document.readyState === 'complete'")
    # wachten tot de server beide kanalen echt heeft opgegeven (geen vaste wachttijd: onder belasting
    # komt "Doorgaan" anders binnen de wachttijd, en dan is het terecht "ontbreekt")
    logpad = werk / "recordings" / f"session_{sid}.tijdlijn.jsonl"
    eind = time.monotonic() + 30
    while time.monotonic() < eind:
        regels = [json.loads(r) for r in logpad.read_text("utf-8").splitlines() if r.strip()]
        if len({r["ch"] for r in regels if r["t"] == "kanaal_stop" and r.get("reden") == "geen_herverbinding"}) == 2:
            break
        await asyncio.sleep(0.5)
    else:
        raise AssertionError("server gaf de kanalen niet op na het verversen")
    await cdp.tot("document.querySelectorAll('.session-item').length > 0", 10)
    await cdp.js("document.querySelector('.session-item').click()")
    await cdp.tot("!document.getElementById('resumeSessionButton').classList.contains('hidden')", 15)
    await cdp.js("document.getElementById('resumeSessionButton').click()")
    await cdp.tot(f"{open_ws} >= 2", 20)
    await asyncio.sleep(5)
    bron2 = await cdp.js("JSON.stringify(window.__bron || null)")
    await cdp.js("document.getElementById('stopButton').click()")
    await cdp.tot("window.__ws.filter(w => w.url.includes('/ws?') && w.readyState === 1).length === 0", 20)
    await asyncio.sleep(2)

    # ---- tijdlijn en audio op de server
    resultaat = {"browser": browser, "rate": werkelijke_rate, "bron": bron}
    fouten = []
    tl = S._tijdlijn_van_sessie(sid)
    ov = S._tijdlijn_overzicht(tl)
    kanalen = sorted(ov["kanalen"])
    if kanalen != ["employee", "interpreter"]:
        fouten.append(f"kanalen {kanalen}")
    if ov["waarschuwingen"]:
        print("INFO waarschuwingen tijdlijn:", ov["waarschuwingen"])
    pz = ov["pauzes"]
    # pauzeduur tegen de kliktijden op de pagina (± 50 ms: blokken, ankers, klokrooster)
    klik_ms = t_hervat - t_pauze
    if len(pz) != 1 or abs((pz[0]["sessie_tot_ms"] - pz[0]["sessie_van_ms"]) - klik_ms) > 50:
        fouten.append(f"pauze: {pz}, geklikt {klik_ms:.0f} ms")
    else:
        resultaat["pauze_ms"] = [round(pz[0]["sessie_tot_ms"] - pz[0]["sessie_van_ms"]), round(klik_ms)]
    sprongen = []
    for ch in kanalen:
        soorten = [(v["soort"], v.get("nauwkeurigheid"), v.get("duur_ms")) for v in ov["kanalen"][ch]["vakken"]
                   if v["soort"] not in ("opgenomen", "pauze")]
        if not any(s == "gestopt_en_hervat" for s, _n, _d in soorten):
            fouten.append(f"{ch}: geen gestopt_en_hervat ({soorten})")
        for s, n, d in soorten:
            if s == "ontbreekt":
                fouten.append(f"{ch}: ontbrekende audio {d} ms ({n}) -- nasturen werkte niet")
            if s == "opname_onderbroken":
                sprongen.append((ch, d))
                if d is None or d > 100:
                    fouten.append(f"{ch}: opname onderbroken {d} ms (> 100 ms)")
        if ov["kanalen"][ch].get("tijd_onbekend"):
            fouten.append(f"{ch}: tijd onbekend {ov['kanalen'][ch]['tijd_onbekend']}")
    resultaat["opstartsprongen"] = sprongen

    # ---- integriteit van onze keten: WAV per reeks byte-gelijk aan wat de recorder-worker afgaf
    integ = _integriteit(S, sid, werk, cdp.pcm, kanalen)
    resultaat["integriteit"] = integ["samenvatting"]
    fouten += integ["fouten"]

    # ---- flanken: inhoud binnen stukken, relatieve en absolute tijd
    flanken = {}
    for ch in kanalen:
        pad = S._find_wav_path(sid, ch)
        flanken[ch] = _flanken_ms(pad)
        for st in tl["kanalen"][ch]["stukken"]:
            # het begin van een stuk (audio begint midden in een aan-slot) telt niet als flank
            binnen = [f for f in flanken[ch] if st["kanaal_van_ms"] + 100 < f < st["kanaal_tot_ms"] - 5]
            afw = _raster_afwijkingen(binnen)
            # Een verschuiving van de INHOUD terwijl contextpositie, opnamenummers en bytes (hierboven)
            # aaneengesloten zijn, ontstaat vóór de worklet: in de buffer van de browser tussen spoor en
            # WebAudio. Gemeld (BEKEND), niet als fout van deze keten; F4 meet het met echte microfoons.
            if afw:
                print(f"BEKEND {ch}: inhoud binnen een doorlopend stuk {sorted(set(afw))} ms verschoven "
                      f"({len(afw)} van {len(binnen)} flanken) -- buffer van de browser, vóór de worklet")
            resultaat.setdefault("inhoud_verschoven_ms", {}).setdefault(ch, []).extend(sorted(set(afw)))
    from whisperlivekit import tijdlijn as T
    def na_stukbegin(ch, f):  # het begin van de audio midden in een aan-slot is geen flank
        return all(not (st["kanaal_van_ms"] - 1 <= f < st["kanaal_van_ms"] + 100) for st in tl["kanalen"][ch]["stukken"])
    sessie = {ch: [T.kanaal_naar_sessie(tl, ch, f) for f in flanken[ch] if na_stukbegin(ch, f)] for ch in kanalen}
    a, b = ([(s, o) for s, o in sessie[ch] if s is not None] for ch in kanalen)
    verschil, buiten, per_stuk, groot = [], 0, {}, []
    bs = np.array([s for s, _o in b])
    stukken_a = tl["kanalen"][kanalen[0]]["stukken"]
    for s, o in a:
        if not len(bs):
            break
        j = int(np.argmin(np.abs(bs - s)))
        d = bs[j] - s
        if abs(d) < SLOT_MS / 2:
            verschil.append(d)
            k = next((i for i, st in enumerate(stukken_a) if st["sessie_van_ms"] is not None
                      and st["sessie_van_ms"] <= s <= st["sessie_tot_ms"]), None)
            per_stuk.setdefault(k, []).append(d)
            if abs(d) > 20:
                groot.append((s, d, stukken_a[k]["sessie_van_ms"] if k is not None else None))
            if abs(d) > o + b[j][1]:
                buiten += 1
    if bron == "generator":
        resultaat["relatief_per_stuk_ms"] = {str(k): [round(min(v), 1), round(max(v), 1)] for k, v in per_stuk.items()}
    if bron != "generator":
        resultaat["relatief"] = "n.v.t.: elk kanaal opent het nepapparaat apart (eigen beginpunt in het bestand)"
    elif len(verschil) < 15:
        fouten.append(f"te weinig gekoppelde flanken ({len(verschil)})")
    else:
        resultaat["relatief_groot"] = [(round(s - (st_van or 0)), round(d, 1)) for s, d, st_van in groot]
        resultaat["relatief_mediaan_ms"] = round(statistics.median(verschil), 2)
        resultaat["relatief_max_ms"] = round(max(abs(v) for v in verschil), 2)
        resultaat["relatief_buiten_onzekerheid"] = buiten
        resultaat["flanken"] = len(verschil)
        # > 100 ms: onze keten (ankers, tijdlijn) klopt niet. 50-100 ms: de buffer van de browser tussen
        # spoor en WebAudio (in deze proef 0-49 ms gemeten, per run anders): gemeld; de norm van 50 ms
        # wordt met echte microfoons getoetst in F4.
        if resultaat["relatief_max_ms"] > 100:
            fouten.append(f"relatieve synchronisatie {resultaat['relatief_max_ms']} ms > 100 ms")
        elif resultaat["relatief_max_ms"] > 50:
            print(f"BEKEND relatieve synchronisatie {resultaat['relatief_max_ms']} ms > 50 ms (buffer van de browser)")
        if buiten:
            # Bekende beperking (rapport F4-voorbereiding): de buffer tussen spoor en WebAudio valt buiten
            # de ankers en dus buiten de opgegeven onzekerheid. Gemeld, F4 meet het met echte microfoons.
            print(f"BEKEND {buiten} van {len(verschil)} flanken liggen onderling verder uit elkaar dan de opgegeven "
                  "onzekerheid (buffer spoor -> WebAudio niet gemeten)")
    resultaat["absoluut_ms (tijdlijn - generator, browser-intern)"] = _absoluut(tl, sessie, json.loads(bron1), json.loads(bron2))
    onz = sorted({round(s["onzekerheid_ms"], 1) for ch in kanalen for s in tl["kanalen"][ch]["stukken"]
                  if s.get("onzekerheid_ms") is not None})
    resultaat["onzekerheid_ms"] = onz

    # ---- UI: terugluisteren
    ui = await _ui(cdp, url, sid)
    resultaat["ui"] = ui
    for k, v in ui.items():
        if v is False:
            fouten.append(f"UI: {k}")
    fouten += [f"JavaScript-fout: {f}" for f in cdp.fouten]
    print("MEET", json.dumps(resultaat, ensure_ascii=False))
    for f in fouten:
        print("FOUT", f)
    if not fouten:
        print(f"OK   {browser} {werkelijke_rate} Hz: hele keten, tijdlijn, integriteit, synchronisatie en UI")
    await cdp.ws.close()
    return 1 if fouten else 0


async def _ui(cdp, url, sid):
    uit = {}
    await cdp("Page.navigate", url=url + "/")
    await cdp.tot("document.readyState === 'complete'")
    await cdp.tot("document.querySelectorAll('.session-item').length > 0", 15)
    await cdp.js("document.querySelector('.session-item').click()")
    await cdp.tot("document.querySelectorAll('.tijdlijn-markering').length > 0", 15)
    mark = await cdp.js("[...document.querySelectorAll('.tijdlijn-markering')].map(e => e.textContent)")
    # Beoordeling (segment_status.py): geen vinkje zonder menselijke handeling; aandachtspunten
    # alleen bij regels die de automatische controle aanmerkte; teller = aantal lijnen.
    await cdp.tot("document.querySelectorAll('.seg-clickable').length > 0", 15)
    uit["geen_vinkje_zonder_mens"] = await cdp.js("document.querySelectorAll('.seg-human-check').length === 0")
    n_aandacht = await cdp.js("document.querySelectorAll('.seg-aandacht').length")
    teller = await cdp.js("document.getElementById('aandachtAantal').textContent")
    uit["aandachtspunten_zichtbaar"] = n_aandacht > 0 and teller.startswith(str(n_aandacht) + " ")
    uit["aandacht_alleen_bij_keuring"] = await cdp.js(
        "[...document.querySelectorAll('.seg-aandacht .seg-text')].every(e => +e.textContent.trim().split(' ').pop() % 3 === 1)")
    # volgende-knop opent het detailvenster bij het eerste aandachtspunt; "Tekst klopt" geeft
    # een grijs vinkje, haalt het aandachtspunt weg en gaat door naar het volgende
    await cdp.js("document.getElementById('aandachtVolgende').click()")
    await cdp.tot("!!document.querySelector('.seg-aandacht .seg-detail')", 10)
    uit["detail_via_navigatie"] = True
    sleutel = "(e => e ? e.dataset.channel + '/' + e.dataset.id : null)(document.querySelector('.seg-detail') && document.querySelector('.seg-detail').closest('.seg'))"
    eerste = await cdp.js(sleutel)
    heeft_klopt = await cdp.js("!!document.querySelector('.seg-detail [data-act=confirm]')")
    if heeft_klopt:
        await cdp.js("document.querySelector('.seg-detail [data-act=confirm]').click()")
        try:
            await cdp.tot("document.querySelectorAll('.seg-human-check').length === 1", 10)
        except AssertionError:
            uit["akkoord_geeft_vinkje"] = False
            uit["akkoord_fout"] = await cdp.js("(document.querySelector('.seg-editor-error')||{}).textContent || '(geen melding)'")
            uit["akkoord_api"] = await cdp.js(
                f"fetch(location.origin + '/sessions/{sid}/transcript?channel_id=all').then(r => r.json())"
                f".then(d => JSON.stringify([(d.segments.find(x => x.channel_id + '/' + x.id === {json.dumps(eerste)}) || {{}}).status, d.unmatched_corrections]))")
            uit["akkoord_dom"] = await cdp.js("JSON.stringify([document.querySelectorAll('.seg-human-check').length, document.querySelectorAll('.seg-aandacht').length, !!document.querySelector('.seg-detail')])")
            return uit
        uit["akkoord_geeft_vinkje"] = await cdp.js(f"document.querySelectorAll('.seg-aandacht').length === {n_aandacht - 1}")
        volgende = await cdp.js(sleutel)
        uit["na_akkoord_naar_volgende"] = n_aandacht < 2 or (volgende and volgende != eerste)
        await cdp.js("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
        await cdp.js("document.querySelector('.seg-detail [data-act=close]') && document.querySelector('.seg-detail [data-act=close]').click()")
    else:
        uit["akkoord_geeft_vinkje"] = "geen rechten"
    uit["markering_pauze"] = any("Pauze" in m for m in mark)
    uit["markering_gestopt_en_hervat"] = any("gestopt en later hervat" in m for m in mark)
    uit["baan_pauze"] = await cdp.js("document.querySelectorAll('.vak-pauze').length > 0")
    uit["baan_gestopt"] = await cdp.js("document.querySelectorAll('.vak-gestopt_en_hervat').length > 0")
    melding = "(document.getElementById('playbackTijdMelding')||{}).textContent || ''"
    speler = "document.querySelector('audio')"
    # beide kanalen: afspelen vlak voor de pauze -> pauze overgeslagen met melding
    pz = await cdp.js("fetch(location.origin + '/sessions/" + sid + "/transcript?channel_id=all')"
                      ".then(r => r.json()).then(d => d.tijdlijn && d.tijdlijn.pauzes)")
    if pz:
        van = pz[0]["sessie_van_ms"]
        await cdp.js(f"(() => {{ const r = [...document.querySelectorAll('.seg-clickable[data-start-ms]')]"
                     f".filter(e => +e.dataset.startMs <= {van}).pop(); r && r.click(); }})()")
        try:
            await cdp.tot(f"{melding}.includes('Pauze')", 15)
            uit["afspelen_beide_pauze_melding"] = True
        except AssertionError:
            uit["afspelen_beide_pauze_melding"] = False
            uit["melding_was"] = await cdp.js(melding)
        await cdp.js(f"{speler} && {speler}.pause()")
    # alleen de tolk: een sprong noemt de technische onderbreking en de pauze
    vinkjes = await cdp.js("[...document.querySelectorAll('input[type=checkbox][data-channel=employee]')]"
                           ".map(c => { c.click(); return true; }).length")
    uit["kanaal_uitgezet"] = bool(vinkjes)
    await asyncio.sleep(1)  # spraakstukken van het gekozen kanaal ophalen
    await cdp.js("(() => { const r = document.querySelector('.seg-clickable[data-start-ms]'); r && r.click(); })()")
    try:
        await cdp.tot(f"{melding}.includes('Overgeslagen') && {melding}.includes('gestopt en later hervat')", 20)
        uit["afspelen_een_kanaal_meldt_onderbreking"] = True
    except AssertionError:
        uit["afspelen_een_kanaal_meldt_onderbreking"] = False
        uit["melding_was"] = await cdp.js(melding)
    return uit


def _integriteit(S, sid, werk, pcm, kanalen):
    """Per kanaal en reeks: de WAV-samples van die reeks (startpunt uit de stuk-regels van het
    logboek) tegen de aaneengesloten PCM die één recorder-worker afgaf. Byte-gelijk over de hele
    overlap; de overlap is de hele reeks, behalve het nog niet verzonden staartje bij verversen."""
    regels = [json.loads(r) for r in (werk / "recordings" / f"session_{sid}.tijdlijn.jsonl").read_text("utf-8").splitlines()
              if r.strip()]
    stromen = []
    for wid, blokken in pcm.items():
        nrs = sorted(blokken)
        data, verwacht = bytearray(), None
        for nr in nrs:
            if verwacht is not None and abs(nr - verwacht) > 1e-6:
                return {"fouten": [f"pagina: worker {wid} gaf niet-aaneengesloten opnamenummers ({verwacht} -> {nr})"],
                        "samenvatting": None}
            data += blokken[nr]
            verwacht = nr + len(blokken[nr]) / 2
        if nrs and nrs[0] == 0:
            stromen.append((wid, bytes(data)))
            (werk / f"pagina_{wid}.pcm").write_bytes(bytes(data))  # voor nazoeken bij een fout
    fouten, samenvatting = [], {}
    gebruikt = set()
    for ch in kanalen:
        with wave.open(str(S._find_wav_path(sid, ch))) as w:
            wav = w.readframes(w.getnframes())
        starts = sorted({(r["reeks_nr"], r["wav"]) for r in regels
                         if r["t"] == "stuk" and r.get("ch") == ch and r.get("nr") == 0}, key=lambda x: x[1])
        for i, (rn, w0) in enumerate(starts):
            w1 = starts[i + 1][1] if i + 1 < len(starts) else len(wav) // 2
            deel = wav[w0 * 2:w1 * 2]
            treffer = None
            for wid, data in stromen:
                n = min(len(deel), len(data))
                if wid not in gebruikt and n > 32000 and deel[:n] == data[:n]:
                    treffer = (wid, n, len(data))
                    break
            if not treffer:
                fouten.append(f"{ch} reeks {rn}: WAV ({len(deel) // 2} samples) is niet byte-gelijk aan wat de pagina "
                              f"verstuurde -- audio dubbel, zoek of veranderd in transport/ontvangst/WAV-schrijver")
                continue
            gebruikt.add(treffer[0])
            wid, n, n_pagina = treffer
            if len(deel) > n_pagina:
                fouten.append(f"{ch} reeks {rn}: WAV heeft {(len(deel) - n_pagina) // 2} samples meer dan de pagina afgaf")
            staart = (n_pagina - len(deel)) // 2
            samenvatting[f"{ch}/{rn}"] = {"samples": len(deel) // 2, "niet_verzonden_staart": staart}
            # alleen de reeks die door verversen afbrak mag een staartje missen (nog niet verstuurd, < 1 s)
            if staart > 16000:
                fouten.append(f"{ch} reeks {rn}: {staart} samples van de pagina niet in de WAV")
    return {"fouten": fouten, "samenvatting": samenvatting}


def _raster_afwijkingen(flanken, tol=3.0):
    """Flanken binnen één doorlopend stuk horen op een veelvoud van 200 ms van elkaar te liggen. De
    meest voorkomende fase is de referentie; terug: de verschuivingen (ms, afgerond) van de rest."""
    if len(flanken) < 2:
        return []
    fasen = [f % SLOT_MS for f in flanken]

    def afstand(a, b):
        d = abs(a - b) % SLOT_MS
        return min(d, SLOT_MS - d)
    ref = max(fasen, key=lambda c: sum(afstand(c, f) <= tol for f in fasen))
    uit = []
    for f in fasen:
        if afstand(ref, f) > tol:
            d = (f - ref) % SLOT_MS
            uit.append(round(d if d <= SLOT_MS / 2 else d - SLOT_MS, 1))
    return uit


def _flanken_ms(pad):
    """Aan-flanken van de toon in kanaaltijd (ms), op 2 ms-vensters."""
    with wave.open(str(pad)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
    n = len(x) // 32
    rms = np.sqrt((x[:n * 32].reshape(n, 32) ** 2).mean(axis=1))
    aan = rms > 0.1
    uit = []
    i = 3
    while i < n:
        if aan[i] and not aan[i - 3:i].any():
            # verfijnen op sample: eerste sample boven de halve amplitude
            s = i * 32 - 64
            seg = np.abs(x[max(0, s):i * 32 + 32])
            k = int(np.argmax(seg > 0.15)) + max(0, s)
            uit.append(k / 16.0)
            i += 5
        i += 1
    return uit


def _absoluut(tl, sessie, *bronnen):
    """Kloktijd van elke flank volgens de tijdlijn min de wandkloktijd waarop de toongenerator
    hem maakte (getOutputTimestamp van die context). Browser-intern: zonder microfoon/luidspreker."""
    begin = tl.get("begin_utc_ms")
    if begin is None:
        return None
    uit = {}
    for b in bronnen:
        if not b or not b.get("klok"):
            continue
        k = b["klok"][-1]
        if not k[0]:
            continue
        # getOutputTimestamp geeft het moment van AFSPELEN door de generatorcontext; de flank gaat
        # al bij het renderen de MediaStream in: dus min de uitvoer- en basisvertraging van die context.
        wand = [k[1] + (f - k[0]) * 1000 - k[4] * 1000 for f in b["flanken"]]
        for ch, lijst in sessie.items():
            for s, _o in lijst:
                if s is None:
                    continue
                t = begin + s
                j = min(range(len(wand)), key=lambda i: abs(wand[i] - t))
                if abs(wand[j] - t) < SLOT_MS / 2:
                    uit.setdefault(ch, []).append(t - wand[j])
    return {ch: {"mediaan": round(statistics.median(v), 1), "min": round(min(v), 1), "max": round(max(v), 1)}
            for ch, v in uit.items() if v} or None


if __name__ == "__main__":
    if len(sys.argv) >= 4:
        sys.exit(een(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), *(sys.argv[4:5])))
    sys.exit(alles())
