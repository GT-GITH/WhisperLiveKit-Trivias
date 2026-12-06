"""Levenscyclustest correctielaag + vaststellen tegen de echte server.

Op een bestaande (test)sessie met een definitief transcript:
  corrigeren -> conflict bij verouderde tekst (409) -> keten -> ongedaan maken ->
  Ververs (correctie blijft staan) -> vaststellen -> alles bevroren (409's) ->
  integriteit -> gehoorverslag (versie + bijlage) -> heropenen (reden verplicht) ->
  opnieuw vaststellen = versie 2.

LET OP: wijzigt de sessie (correcties + versies). Alleen op testsessies draaien.

    TRIVIAS_E2E_USER=... TRIVIAS_E2E_PASSWORD=... \
      .venv/bin/python tests/e2e/lifecycle_corrections.py <session_id>
(het account moet de rol hoormedewerker hebben)
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from run_e2e import _OPENER, login  # noqa: E402

SERVER = "http://127.0.0.1:8000"


def call(method: str, path: str, body=None, raw=False):
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(SERVER + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if body is not None else {})
    try:
        with _OPENER.open(req, timeout=600) as r:
            payload = r.read()
            return r.status, (payload if raw else json.loads(payload or b"{}")), dict(r.headers)
    except urllib.error.HTTPError as e:
        payload = e.read()
        try:
            return e.code, json.loads(payload or b"{}"), dict(e.headers)
        except Exception:
            return e.code, {"raw": payload[:200]}, dict(e.headers)


def check(cond, label):
    print(("OK   " if cond else "FOUT ") + label)
    if not cond:
        raise SystemExit(1)


def text_segments(sid):
    _, t, _ = call("GET", f"/sessions/{sid}/transcript?channel_id=all")
    return t, [s for s in t["segments"] if (s.get("text_batch") or s.get("text_final")) and not str(s["id"]).startswith("gap_")]


def effective(s):
    c = s.get("correction") or {}
    return s["text_corrected"] if c.get("status") == "toegepast" else (s.get("text_batch") or s.get("text_final")).strip()


def main():
    global SERVER
    ap = argparse.ArgumentParser()
    ap.add_argument("session_id")
    ap.add_argument("--server", default=SERVER)
    args = ap.parse_args()
    SERVER = args.server
    sid = args.session_id
    login(SERVER)

    t, segs = text_segments(sid)
    check(t.get("vaststelling", {}).get("status") != "vastgesteld", "sessie is niet vastgesteld bij de start")
    # een segment zonder eerdere correctie (de test kan herhaald worden op dezelfde sessie)
    seg = next(x for x in segs if not x.get("correction"))
    orig = effective(seg)
    print(f"     segment {seg['id']} ({seg['channel_id']}): {orig[:70]}")
    base = {"channel_id": seg["channel_id"], "segment_id": seg["id"]}

    st, r, _ = call("POST", f"/sessions/{sid}/corrections", {**base, "expected_text": "iets anders", "new_text": "X"})
    check(st == 409 and "current_text" in r, "verouderde tekst -> 409 met de huidige tekst")

    st, r, _ = call("POST", f"/sessions/{sid}/corrections",
                    {**base, "expected_text": orig, "new_text": orig + " (A)", "reason": "test A"})
    check(st == 200, "correctie A opgeslagen")
    ev_a = r["event"]["event_id"]
    _, segs = text_segments(sid)
    s = next(x for x in segs if x["id"] == seg["id"])
    check(s["correction"]["status"] == "toegepast" and effective(s) == orig + " (A)", "correctie A toegepast")
    check((s.get("text_batch") or s.get("text_final")).strip() == orig, "machinetekst ongewijzigd")

    st, r, _ = call("POST", f"/sessions/{sid}/corrections", {**base, "expected_text": orig + " (A)", "new_text": orig + " (B)"})
    check(st == 200, "correctie B (keten) opgeslagen")
    ev_b = r["event"]["event_id"]
    st, _, _ = call("POST", f"/sessions/{sid}/corrections/{ev_a}/undo")
    check(st == 409, "alleen de geldende correctie kan ongedaan worden (A niet meer)")
    st, _, _ = call("POST", f"/sessions/{sid}/corrections/{ev_b}/undo")
    check(st == 200, "B ongedaan gemaakt")
    _, segs = text_segments(sid)
    s = next(x for x in segs if x["id"] == seg["id"])
    check(effective(s) == orig + " (A)", "na ongedaan maken geldt A weer")

    st, r, _ = call("POST", f"/sessions/{sid}/refresh_transcript")
    check(st == 200, "Ververs gelukt")
    _, segs = text_segments(sid)
    corrected = [x for x in segs if (x.get("correction") or {}).get("event_id") == ev_a]
    check(len(corrected) == 1 and corrected[0]["correction"]["status"] == "toegepast",
          "correctie A overleeft de Ververs (opnieuw gekoppeld op tijd + tekst)")

    st, r, _ = call("POST", f"/sessions/{sid}/heropenen", {"reason": "test"})
    check(st == 409, "heropenen van een niet-vastgestelde sessie -> 409")
    st, r, _ = call("POST", f"/sessions/{sid}/vaststellen")
    check(st == 200 and r["vaststelling"]["status"] == "vastgesteld", "vastgesteld")
    v1 = r["vaststelling"]["version"]
    print(f"     versie {v1}, manifest {r['vaststelling']['manifest_sha256'][:16]}…")

    st, _, _ = call("POST", f"/sessions/{sid}/corrections", {**base, "expected_text": orig + " (A)", "new_text": "Y"})
    check(st == 409, "correctie na vaststellen -> 409")
    st, _, _ = call("POST", f"/sessions/{sid}/refresh_transcript")
    check(st == 409, "Ververs na vaststellen -> 409")
    st, _, _ = call("POST", f"/sessions/{sid}/vaststellen")
    check(st == 409, "nogmaals vaststellen -> 409")

    st, r, _ = call("GET", f"/sessions/{sid}/verify")
    check(st == 200 and r["ok"], f"integriteit in orde ({r.get('audio')})")

    st, docx, headers = call("GET", f"/sessions/{sid}/gehoorverslag", raw=True)
    check(st == 200, "gehoorverslag gegenereerd")
    check(f"_v{v1}.docx" in headers.get("content-disposition", headers.get("Content-Disposition", "")),
          "bestandsnaam bevat het versienummer")
    xml = zipfile.ZipFile(io.BytesIO(docx)).read("word/document.xml").decode("utf-8")
    check(f"Vastgestelde versie {v1}" in xml, "voorblad noemt de vastgestelde versie")
    check("[gecorrigeerd]" in xml and "Bijlage: correcties" in xml, "correctie gemarkeerd + bijlage met correcties")
    check("CONCEPT" not in xml, "geen CONCEPT-markering na vaststellen")

    st, _, _ = call("POST", f"/sessions/{sid}/heropenen", {"reason": " "})
    check(st == 400, "heropenen zonder reden -> 400")
    st, r, _ = call("POST", f"/sessions/{sid}/heropenen", {"reason": "levenscyclustest: C&A verwerken"})
    check(st == 200 and r["vaststelling"]["status"] == "heropend", "heropend met reden")
    st, docx, headers = call("GET", f"/sessions/{sid}/gehoorverslag", raw=True)
    xml = zipfile.ZipFile(io.BytesIO(docx)).read("word/document.xml").decode("utf-8")
    check("CONCEPT" in xml, "na heropenen is het verslag weer CONCEPT")

    st, r, _ = call("POST", f"/sessions/{sid}/vaststellen")
    check(st == 200 and r["vaststelling"]["version"] == v1 + 1, f"opnieuw vastgesteld = versie {v1 + 1}")
    st, r, _ = call("GET", f"/sessions/{sid}/versions")
    check(len(r["versions"]) >= 2 and r["versions"][-1]["reopen_reason"] == "levenscyclustest: C&A verwerken",
          "beide versies bewaard, reden van heropenen in versie 2")
    print("\nAlles geslaagd.")


if __name__ == "__main__":
    main()
