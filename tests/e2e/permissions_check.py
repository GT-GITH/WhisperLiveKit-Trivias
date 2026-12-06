"""Rechtencontrole per rol tegen de echte server (admin / user / external).

Wijzigt niets aan opnames: verwijderen wordt getest op een niet-bestaand
sessie-id (rechtencheck komt vóór het zoeken), correcties/vaststellen worden
geweigerd vóór er iets gebeurt. Wel: zet test-extern in meta.shared_with van de
opgegeven gedeelde testsessie (dat is precies wat "delen" straks doet).

    .venv/bin/python tests/e2e/permissions_check.py <gedeelde_sessie> <niet_gedeelde_sessie>
Wachtwoorden: /workspace/.pw_test-admin, /workspace/.pw_test-extern, TRIVIAS_E2E_*.
"""

from __future__ import annotations

import asyncio
import http.cookiejar
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import websockets

SERVER = "http://127.0.0.1:8000"
FAKE = "00000000-0000-0000-0000-000000000000"
failures = 0


class Client:
    def __init__(self, user, pw):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        data = urllib.parse.urlencode({"username": user, "password": pw}).encode()
        self.op.open(urllib.request.Request(SERVER + "/login", data=data, method="POST")).read()
        assert any(c.name == "trivias_session" for c in self.jar), f"login {user} mislukt"
        self.name = user

    def status(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else (b"" if method in ("POST", "DELETE") else None)
        req = urllib.request.Request(SERVER + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if body is not None else {})
        try:
            with self.op.open(req, timeout=120) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    async def ws_close_code(self, sid):
        cookie = "; ".join(f"{c.name}={c.value}" for c in self.jar)
        url = SERVER.replace("http", "ws") + f"/asr?session_id={sid}&channel_id=employee&lang=nl"
        try:
            async with websockets.connect(url, additional_headers={"Cookie": cookie}, open_timeout=10) as ws:
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=10)
                    return f"open ({str(msg)[:30]})"
                except websockets.ConnectionClosed as e:
                    return e.rcvd.code if e.rcvd else None
        except websockets.ConnectionClosed as e:
            return e.rcvd.code if e.rcvd else None
        except Exception as e:
            # Sluiten vóór accept() = de server weigert de handshake (HTTP 403).
            return 4403 if "HTTP 403" in str(e) else f"fout: {e}"


def expect(client, label, got, want):
    global failures
    ok = got in want if isinstance(want, (tuple, list, set)) else got == want
    failures += 0 if ok else 1
    print(f"{'OK  ' if ok else 'FOUT'} {client.name:12} {label:48} -> {got}")


def main():
    shared, unshared = sys.argv[1], sys.argv[2]
    meta_path = Path("recordings") / f"session_{shared}.meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["shared_with"] = sorted(set(meta.get("shared_with") or []) | {"test-extern"})
    meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    admin = Client("test-admin", Path("/workspace/.pw_test-admin").read_text().strip())
    user = Client(os.environ["TRIVIAS_E2E_USER"], os.environ["TRIVIAS_E2E_PASSWORD"])
    ext = Client("test-extern", Path("/workspace/.pw_test-extern").read_text().strip())
    corr = {"channel_id": "employee", "segment_id": "x", "expected_text": "x", "new_text": "y"}

    # Beheerder: inzien en verwijderen, niet opnemen/corrigeren/vaststellen/Ververs/verslag
    expect(admin, "sessielijst", admin.status("GET", "/sessions/list")[0], 200)
    expect(admin, "transcript bekijken", admin.status("GET", f"/sessions/{unshared}/transcript?channel_id=all")[0], 200)
    expect(admin, "verwijderen (recht ok, sessie bestaat niet)", admin.status("DELETE", f"/sessions/{FAKE}")[0], 404)
    expect(admin, "corrigeren", admin.status("POST", f"/sessions/{unshared}/corrections", corr)[0], 403)
    expect(admin, "vaststellen", admin.status("POST", f"/sessions/{unshared}/vaststellen")[0], 403)
    expect(admin, "Ververs", admin.status("POST", f"/sessions/{unshared}/refresh_transcript")[0], 403)
    expect(admin, "gehoorverslag", admin.status("GET", f"/sessions/{unshared}/gehoorverslag")[0], 403)
    expect(admin, "opnemen (WebSocket)", asyncio.run(admin.ws_close_code(FAKE)), 4403)

    # Hoormedewerker: alles rond het gehoor, niet verwijderen
    expect(user, "sessielijst", user.status("GET", "/sessions/list")[0], 200)
    expect(user, "verwijderen", user.status("DELETE", f"/sessions/{FAKE}")[0], 403)
    expect(user, "corrigeren (recht ok, segment bestaat niet)",
           user.status("POST", f"/sessions/{unshared}/corrections", corr)[0], (409,))
    expect(user, "gehoorverslag", user.status("GET", f"/sessions/{unshared}/gehoorverslag")[0], 200)

    # Extern: alleen de gedeelde sessie, alleen lezen
    st, body = ext.status("GET", "/sessions/list")
    ids = [s["session_id"] for s in json.loads(body)["sessions"]]
    expect(ext, "sessielijst toont alleen de gedeelde sessie", ids, [[shared]])
    expect(ext, "gedeelde sessie bekijken", ext.status("GET", f"/sessions/{shared}/transcript?channel_id=all")[0], 200)
    expect(ext, "gedeelde sessie beluisteren", ext.status("GET", f"/audio-mix/{shared}?channels=employee&start_ms=0&end_ms=1000")[0], 200)
    expect(ext, "verslag gedeelde vastgestelde sessie", ext.status("GET", f"/sessions/{shared}/gehoorverslag")[0], 200)
    expect(ext, "NIET gedeelde sessie bekijken", ext.status("GET", f"/sessions/{unshared}/transcript?channel_id=all")[0], 403)
    expect(ext, "NIET gedeelde sessie beluisteren", ext.status("GET", f"/audio-mix/{unshared}?channels=employee")[0], 403)
    expect(ext, "corrigeren op gedeelde sessie", ext.status("POST", f"/sessions/{shared}/corrections", corr)[0], 403)
    expect(ext, "heropenen gedeelde sessie", ext.status("POST", f"/sessions/{shared}/heropenen", {"reason": "abc"})[0], 403)
    expect(ext, "vertalen", ext.status("POST", "/translate", {"text": "a", "channel_id": "x"})[0], 403)
    expect(ext, "opnemen (WebSocket)", asyncio.run(ext.ws_close_code(FAKE)), 4403)

    print(f"\n{'Alles geslaagd.' if not failures else f'{failures} FOUT(EN)'}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
