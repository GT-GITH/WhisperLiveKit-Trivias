"""Tests voor whisperlivekit/taalmodel: generieke interface, lokale adapter, poort voor externe verwerking.

Geen echt taalmodel: de lokale adapter praat met een nep-endpoint op 127.0.0.1 (http.server).
Standalone: python tests/test_taalmodel.py
"""

import importlib.util
import json
import os
import socket
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_pkg = types.ModuleType("whisperlivekit")
_pkg.__path__ = [str(ROOT / "whisperlivekit")]
sys.modules.setdefault("whisperlivekit", _pkg)
for naam, bestand in (("whisperlivekit.taalmodel", "taalmodel/__init__.py"),
                      ("whisperlivekit.taalmodel.lokaal", "taalmodel/lokaal.py")):
    spec = importlib.util.spec_from_file_location(naam, ROOT / "whisperlivekit" / bestand,
                                                  submodule_search_locations=[str(ROOT / "whisperlivekit" / "taalmodel")]
                                                  if bestand.endswith("__init__.py") else None)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[naam] = mod
    spec.loader.exec_module(mod)
T = sys.modules["whisperlivekit.taalmodel"]
L = sys.modules["whisperlivekit.taalmodel.lokaal"]

GEHEIM = "geheim-sleutel-123"


class _Stub(BaseHTTPRequestHandler):
    verzoeken = []
    antwoord = {"model": "nep-model", "choices": [{"message": {"content": "<think>lang nadenken</think>{\"meldingen\":[]}"},
                                                   "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}}

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Stub.verzoeken.append({"pad": self.path, "body": body, "auth": self.headers.get("Authorization")})
        data = json.dumps(_Stub.antwoord).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def _server():
    srv = HTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_soort_endpoint():
    s = L.soort_endpoint
    assert s("http://127.0.0.1:8001/v1", []) == "lokaal"
    assert s("http://127.0.0.5:8001/v1", []) == "lokaal"
    assert s("http://localhost:8001/v1", []) == "lokaal"
    assert s("http://[::1]:8001/v1", []) == "lokaal"
    assert s("http://10.1.2.3:8001/v1", []) == "extern"
    assert s("http://10.1.2.3:8001/v1", ["10.0.0.0/8"]) == "intern"
    assert s("https://llm.intern.example/v1", ["llm.intern.example"]) == "intern"
    assert s("https://api.openai.com/v1", ["10.0.0.0/8"]) == "extern"
    assert s("https://api.anthropic.com", []) == "extern"
    assert s(None, []) == "extern"


def test_extern_standaard_geweigerd_geen_terugval():
    cfg = {"provider": "lokaal", "endpoint": "https://api.voorbeeld.com/v1", "model": "m"}
    try:
        T.bouw(cfg, profielen={})
        raise AssertionError("extern endpoint zonder toestemming werd geaccepteerd")
    except T.ExternNietToegestaan:
        pass
    tm = T.bouw({**cfg, "extern_toegestaan": True}, profielen={})
    assert tm.extern and tm.herkomst()["verwerkingswijze"] == "extern"
    tm.extern_toegestaan = False  # ook later omzeilen kan niet
    try:
        tm.vraag(T.Opdracht("s", "b"))
        raise AssertionError("extern ging toch door")
    except T.ExternNietToegestaan:
        pass
    # externe providers zijn in de MVP niet gebouwd, en er is geen terugval naar iets anders
    for prov in ("anthropic", "openai_extern", "intern_platform"):
        try:
            T.bouw({"provider": prov, "model": "x", "extern_toegestaan": True}, profielen={})
            raise AssertionError(prov)
        except NotImplementedError:
            pass
    assert T.bouw({}, profielen={}) is None and T.bouw({"provider": "uit"}, profielen={}) is None


def test_lokale_adapter_zoals_gemeten_en_geen_geheimen():
    srv = _server()
    os.environ["TEST_CTX_SLEUTEL"] = GEHEIM
    try:
        url = f"http://127.0.0.1:{srv.server_port}/v1"
        tm = T.bouw({"provider": "lokaal", "endpoint": url, "profiel": "gemma-4-31b-nadenken",
                     "sleutel_env": "TEST_CTX_SLEUTEL"})
        a = tm.vraag(T.Opdracht("SYSTEEM", "BERICHT"))
        assert a.tekst == '{"meldingen":[]}' and a.model_antwoordde == "nep-model" and not a.afgekapt, a
        v = _Stub.verzoeken[-1]
        assert v["pad"] == "/v1/chat/completions" and v["auth"] == "Bearer " + GEHEIM
        b = v["body"]
        assert b["messages"] == [{"role": "system", "content": "SYSTEEM"}, {"role": "user", "content": "BERICHT"}]
        assert b["chat_template_kwargs"] == {"enable_thinking": True} and b["max_tokens"] == 7400
        assert (b["temperature"], b["top_p"], b["top_k"]) == (1.0, 0.95, 64)
        h = json.dumps(tm.herkomst())
        assert GEHEIM not in h and url not in h and "127.0.0.1" not in h, h
        assert tm.herkomst()["revisie"] == "52f3f65b" and tm.herkomst()["extern"] is False
        # afgekapt antwoord wordt gemeld
        _Stub.antwoord = {**_Stub.antwoord, "choices": [{"message": {"content": "{"}, "finish_reason": "length"}]}
        assert tm.vraag(T.Opdracht("s", "b")).afgekapt
    finally:
        srv.shutdown()
        os.environ.pop("TEST_CTX_SLEUTEL", None)


def test_onbereikbaar_is_fout_niet_leeg():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    poort = s.getsockname()[1]
    s.close()
    tm = T.bouw({"provider": "lokaal", "endpoint": f"http://127.0.0.1:{poort}/v1", "model": "m", "timeout_s": 2},
                profielen={})
    try:
        tm.vraag(T.Opdracht("s", "b"))
        raise AssertionError("geen fout bij onbereikbaar model")
    except T.TaalmodelFout as e:
        assert "niet bereikbaar" in str(e)


def test_sleutel_hergebruik_hangt_aan_instellingen():
    p = {"a": {"model": "m", "temperature": 1.0}, "b": {"model": "m", "temperature": 0.5}}
    ka = T.bouw({"provider": "lokaal", "endpoint": "http://127.0.0.1:1/v1", "profiel": "a"}, profielen=p).sleutel()
    kb = T.bouw({"provider": "lokaal", "endpoint": "http://127.0.0.1:1/v1", "profiel": "b"}, profielen=p).sleutel()
    ka2 = T.bouw({"provider": "lokaal", "endpoint": "http://127.0.0.1:2/v1", "profiel": "a"}, profielen=p).sleutel()
    sneller = {k: {**v, "max_parallel": 99} for k, v in p.items()}
    assert ka == T.bouw({"provider": "lokaal", "endpoint": "http://127.0.0.1:1/v1", "profiel": "a"},
                        profielen=sneller).sleutel()  # aantal tegelijk verandert geen antwoord
    assert ka != kb and ka == ka2


if __name__ == "__main__":
    n = 0
    for naam, f in list(globals().items()):
        if naam.startswith("test_") and callable(f):
            f()
            n += 1
            print("OK  ", naam)
    print(f"{n} tests geslaagd")
