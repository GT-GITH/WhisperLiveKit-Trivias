"""Draait los: python tests/test_async_logging.py"""
import importlib.util
import logging
import subprocess
import sys
import time
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "whisperlivekit" / "async_logging.py"


def child():
    spec = importlib.util.spec_from_file_location("async_logging", PATH)
    al = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(al)

    class Slow(logging.StreamHandler):
        def emit(self, record):
            time.sleep(0.005)
            super().emit(record)

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.addHandler(Slow(sys.stdout))
    al.enable(root)
    al.enable(root)  # tweede keer (module dubbel geladen): geen dubbele regels
    t0 = time.perf_counter()
    for i in range(100):
        logging.debug("regel %d", i)
    assert time.perf_counter() - t0 < 0.1, "aanroeper wacht op de schijf"
    try:
        1 / 0
    except ZeroDivisionError:
        logging.exception("fout")


if __name__ == "__main__":
    if "child" in sys.argv:
        child()
    else:
        out = subprocess.run([sys.executable, __file__, "child"], capture_output=True, text=True, check=True).stdout
        lines = out.splitlines()
        assert lines[:101] == [f"regel {i}" for i in range(100)] + ["fout"], lines[:5]
        assert out.count("ZeroDivisionError") == 1, out[-500:]
        print("OK: niet wachten, niets kwijt, goede volgorde, traceback compleet")
