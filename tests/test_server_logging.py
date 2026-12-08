"""Draait los: python tests/test_server_logging.py"""
import ast
import importlib.util
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "whisperlivekit"

# Niet gebruikt door TriviasServer
SKIP = ("whisper/", "web/", "web_trivias/", "basic_server.py", "test_client.py", "diarization/")
TEXT_NAMES = {"text", "hallucination_text", "as_text", "decode", "buffer_text", "live_text",
              "batch_txt", "final_txt", "accepted_txt", "word", "text_final", "text_batch"}


def child():
    spec = importlib.util.spec_from_file_location("server_logging", PKG / "server_logging.py")
    sl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sl)

    sl.RotatingFileHandler = type("Slow", (sl.RotatingFileHandler,), {
        "emit": lambda self, r: (time.sleep(0.005), super(sl.RotatingFileHandler, self).emit(r))[1]})
    sl.configure()
    sl.configure()  # tweede keer: geen dubbele regels
    own = logging.getLogger("module")
    own.setLevel(logging.DEBUG)  # zoals audio_processor doet
    t0 = time.perf_counter()
    for i in range(100):
        own.info("regel %d", i)
    assert time.perf_counter() - t0 < 0.1, "aanroeper wacht op de schijf"
    own.debug("detailregel")
    own.warning("zin: %s", sl.spoken("geheime zin"))
    t = threading.Thread(target=lambda: 1 / 0)
    t.start()
    t.join()


def run(debug: str) -> str:
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "t.log"
        p = subprocess.run([sys.executable, __file__, "child"], capture_output=True, text=True,
                           env={**os.environ, "TRIVIAS_DEBUG_LOG": debug, "TRIVIAS_LOG_FILE": str(f)})
        assert p.returncode == 0 and not p.stdout and not p.stderr, p.stderr
        return f.read_text(encoding="utf-8")


def text_leaks():
    """Logregels vanaf INFO die gesproken tekst noemen buiten spoken() of len()."""
    found = []

    def mentions(node) -> bool:
        if isinstance(node, ast.Call):
            fn = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if fn in ("spoken", "len"):
                return False
        if isinstance(node, ast.Name) and node.id in TEXT_NAMES:
            return True
        if isinstance(node, ast.Attribute) and node.attr in TEXT_NAMES:
            return True
        if isinstance(node, ast.Constant) and node.value in TEXT_NAMES:
            return True
        return any(mentions(c) for c in ast.iter_child_nodes(node))

    for f in sorted(PKG.rglob("*.py")):
        rel = f.relative_to(PKG).as_posix()
        if rel.startswith(SKIP):
            continue
        for c in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if not isinstance(c, ast.Call):
                continue
            is_log = (isinstance(c.func, ast.Attribute) and "log" in ast.unparse(c.func.value).lower()
                      and c.func.attr in ("info", "warning", "error", "exception", "critical"))
            is_print = isinstance(c.func, ast.Name) and c.func.id == "print"
            if (is_log or is_print) and any(mentions(a) for a in c.args):
                found.append(f"{rel}:{c.lineno} {ast.unparse(c)[:150]}")
    return found


if __name__ == "__main__":
    if "child" in sys.argv:
        child()
        sys.exit()
    out = run("0")
    assert [l.rsplit(" - ", 1)[1] for l in out.splitlines()[:100]] == [f"regel {i}" for i in range(100)], out[:300]
    assert "geheim" not in out and "<11 tekens>" in out and "detailregel" not in out, out[-600:]
    assert out.count("ZeroDivisionError") == 1, out[-600:]
    out = run("1")
    assert "geheime zin" in out and "detailregel" in out and "staat AAN" in out, out[-600:]
    leaks = text_leaks()
    assert not leaks, "gesproken tekst in gewone logregels:\n" + "\n".join(leaks)
    print("OK: niet wachten, niets kwijt, geen gesproken tekst zonder schakelaar")
