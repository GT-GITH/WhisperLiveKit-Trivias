"""Microfoons kiezen in de echte UI, in een echte (headless) Chrome met nepmicrofoons.

    python tests/test_microfoonkeuze.py        (± 20 s; geen GPU, geen spraakmodel)

Zonder toestemming kent de browser de microfoons niet. Configuratie openen vraagt erom en vult de lijst;
weigeren geeft een melding; alsnog toestaan vult de lijst zonder herladen.
"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

HIER = Path(__file__).resolve().parent
CHROME = next((p for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                           r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                           "/usr/bin/google-chrome") if os.path.exists(p)), None)
POORT, DBG = 8791, 9791
URL = f"http://127.0.0.1:{POORT}/"
STAND = """(() => ({
  opties: [...document.querySelector('.ch-mic').options].map(o => [o.value, o.textContent]),
  melding: document.getElementById('micToestemming').classList.contains('hidden')
    ? '' : document.getElementById('micToestemming').textContent,
  open: window.__sporen.filter(t => t.readyState === 'live').length, gevraagd: window.__sporen.length }))()"""
SPOREN = """window.__sporen = []; const g = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia = async c => { const s = await g(c); window.__sporen.push(...s.getTracks()); return s; };"""


def wacht_op(url, s=40):
    for _ in range(s * 4):
        try:
            return urllib.request.urlopen(url, timeout=2).read()
        except OSError:
            time.sleep(0.25)
    raise RuntimeError(f"{url} niet bereikbaar")


async def scenario(toestemming):
    tabs = json.loads(wacht_op(f"http://127.0.0.1:{DBG}/json"))
    ws_url = next(t for t in tabs if t["type"] == "page")["webSocketDebuggerUrl"]
    async with websockets.connect(ws_url, max_size=None) as ws:
        n = 0

        async def cdp(m, **p):
            nonlocal n
            n += 1
            await ws.send(json.dumps({"id": n, "method": m, "params": p}))
            while True:
                r = json.loads(await ws.recv())
                if r.get("id") == n:
                    assert "error" not in r, r
                    return r["result"]

        async def js(code):
            r = await cdp("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True)
            assert "exceptionDetails" not in r, r
            return r["result"].get("value")

        async def zet(waarde):
            await cdp("Browser.setPermission", permission={"name": "microphone"}, setting=waarde, origin=URL[:-1])

        async def tot(voorwaarde, wat):
            for _ in range(40):
                st = await js(STAND)
                if voorwaarde(st):
                    return st
                await asyncio.sleep(0.1)
            raise AssertionError(f"{wat}: {st}")

        await cdp("Page.enable")
        await cdp("Page.addScriptToEvaluateOnNewDocument", source=SPOREN)
        await zet(toestemming)
        await cdp("Page.navigate", url=URL)
        for _ in range(100):
            if await js("!!document.querySelector('.ch-mic') && !!window.__sporen"):
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.3)
        st = await js(STAND)
        assert len(st["opties"]) == 1 and st["gevraagd"] == 0, f"vóór Configuratie niets vragen: {st}"
        await js("document.querySelector('.tab-btn[data-tab=\"config\"]').click()")

        if toestemming == "denied":
            st = await tot(lambda s: s["melding"], "melding bij weigeren")
            assert "Sta de microfoon toe" in st["melding"] and len(st["opties"]) == 1, st
            await zet("granted")
        st = await tot(lambda s: len(s["opties"]) > 2 and not s["melding"] and s["open"] == 0, "lijst gevuld")
        ids = [v for v, _ in st["opties"]]
        assert "default" not in ids and "communications" not in ids, st
        assert all(label for _v, label in st["opties"]) and len(set(ids)) == len(ids), st
        print(f"  {toestemming}: {[l for _v, l in st['opties']]}")


def main():
    if not CHROME:
        sys.exit("Chrome niet gevonden")
    srv = subprocess.Popen([sys.executable, str(HIER / "browser_context_server.py"), str(POORT)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wacht_op(URL)
        for toestemming in ("prompt", "denied"):
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profiel:
                extra = ["--use-fake-ui-for-media-stream"] if toestemming == "prompt" else []
                br = subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={DBG}",
                                       f"--user-data-dir={profiel}", "--no-first-run",
                                       "--use-fake-device-for-media-stream", *extra, "about:blank"],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    asyncio.run(asyncio.wait_for(scenario(toestemming), 30))
                finally:
                    br.terminate()
                    br.wait(10)
                    time.sleep(1)
    finally:
        srv.terminate()
        srv.wait(10)
    print("test_microfoonkeuze OK")


if __name__ == "__main__":
    main()
