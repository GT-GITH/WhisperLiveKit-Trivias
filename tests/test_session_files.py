"""Tests voor whisperlivekit/session_files.py: verwijderen vindt álle sessiebestanden.
Standalone: python tests/test_session_files.py"""

import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / "whisperlivekit" / "session_files.py"
spec = importlib.util.spec_from_file_location("session_files", MOD)
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)

A = "0000aaaa-1111-2222-3333-444455556666"
B = A + "-7"  # begint met dezelfde tekens: mag nooit meegaan
C = "0000cccc-1111-2222-3333-444455556666"


def files_of(sid):
    return [f"session_{sid}_employee_20261220T100000Z.wav", f"session_{sid}_employee_20261220T100000Z.json",
            f"session_{sid}.meta.json", f"session_{sid}.corrections.jsonl", f"session_{sid}.tolkcontrole.jsonl",
            f"session_{sid}.iets_nieuws.jsonl", f"incremental/session_{sid}_employee_20261220T100000Z.json",
            f"versions/session_{sid}_v1.json", f"versions/session_{sid}_v2.json.tmp"]


def make(names):
    root = Path(tempfile.mkdtemp())
    for n in names:
        (root / n).parent.mkdir(exist_ok=True)
        (root / n).write_text("x", encoding="utf-8")
    return root


def rel(root, paths):
    return sorted(p.relative_to(root).as_posix() for p in paths)


def test_all_files_of_this_session_only():
    root = make(files_of(A) + files_of(B) + ["los.txt"])
    assert rel(root, F.session_files(A, root)) == sorted(files_of(A))
    assert F.session_files("ffffffff", root) == []


def test_leftovers_read_only():
    root = make(files_of(A) + [f"session_{C}.tolkcontrole.jsonl", f"session_{B}.meta.json"])
    voor = sorted(root.rglob("*"))
    over = F.leftovers(root)
    assert {k: rel(root, v) for k, v in over.items()} == {
        C: [f"session_{C}.tolkcontrole.jsonl"], B: [f"session_{B}.meta.json"]}, over
    r = subprocess.run([sys.executable, str(MOD), str(root)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and f"session_{C}.tolkcontrole.jsonl" in r.stdout and A + "\n" not in r.stdout, r
    assert sorted(root.rglob("*")) == voor


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"OK   {name}")
            except Exception as e:  # noqa: BLE001
                fails += 1
                print(f"FAIL {name}: {e!r}")
    sys.exit(1 if fails else 0)
