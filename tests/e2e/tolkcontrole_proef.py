"""Proef tolkcontrole op een testgehoor: start de controle via de echte server en legt de meldingen naast
de scriptbeurten (op tijd gekoppeld, want de beurtnummering in Trivias kan afwijken van het script).

Gebruik (pod, naast de server; account uit TRIVIAS_E2E_USER/PASSWORD):
    python tests/e2e/tolkcontrole_proef.py <scenario> <session_id>
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_e2e import _OPENER, login  # noqa: E402

import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

SERVER = "http://127.0.0.1:8000"


def vraag(method, pad):
    req = urllib.request.Request(SERVER + pad, method=method, data=b"{}" if method == "POST" else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with _OPENER.open(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def scriptbeurt(ref, ch, ms):
    utts = [u for u in ref["channels"][ch]["utterances"] if (u.get("meta") or {}).get("turn")]
    best = max(utts, key=lambda u: min(u["end_ms"], ms[1]) - max(u["start_ms"], ms[0]))
    return best["meta"]["turn"]


def main():
    scen, sid = sys.argv[1], sys.argv[2]
    ref = json.loads((Path(__file__).parent / "scenarios" / scen / "reference.json").read_text(encoding="utf-8"))
    login(SERVER)
    st, r = vraag("POST", f"/sessions/{sid}/tolkcontrole")
    print("start:", st, r)
    t0 = time.time()
    while True:
        time.sleep(5)
        st, r = vraag("GET", f"/sessions/{sid}/tolkcontrole")
        if r.get("status") != "bezig":
            break
    print(f"status={r.get('status')} na {time.time() - t0:.0f}s, model={r.get('model')} "
          f"antwoord_van={r.get('model_antwoordde')} fout={r.get('fout')}")
    for m in r.get("meldingen") or []:
        t = m.get("tolk")
        sb = scriptbeurt(ref, t["channel_id"], (t["start_ms"], t["end_ms"])) if t else None
        print(f"- trivias-beurt {m['tolkbeurt']} = scriptbeurt {sb} | {m['soort']} | {m['stuk']} | {m['uitleg']}"
              + (f" | ALSNOG in tolkbeurt {m['alsnog']['n']}" if m.get("alsnog") else ""))


if __name__ == "__main__":
    main()
