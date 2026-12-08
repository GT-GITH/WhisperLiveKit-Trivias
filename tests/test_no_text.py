"""Tests voor no_text.py. Draai: `python tests/test_no_text.py`."""
import importlib.util
from pathlib import Path

_P = Path(__file__).resolve().parent.parent / "whisperlivekit" / "no_text.py"
_s = importlib.util.spec_from_file_location("no_text", _P)
nt = importlib.util.module_from_spec(_s)
_s.loader.exec_module(nt)

K = {"nl", "tr"}
assert nt.is_marker(nt.marker("ti")) and nt.is_marker(nt.marker("xx")) and not nt.is_marker("Ja.") and not nt.is_marker(None)
assert nt.order_pair("nl", "ti", K) == ("nl", "ti")
assert nt.order_pair("ti", "nl", K) == ("nl", "ti"), "bekende taal voorop"
assert nt.order_pair("tr", "nl", K) == ("tr", "nl"), "twee bekende talen: volgorde blijft"
assert nt.order_pair("ti", "ku", K) is None and nt.order_pair("nl", None, K) is None and nt.order_pair("nl", "nl", K) is None
assert nt.order_pair("auto", "ti", K) is None
assert nt.p_known(0.0) == 0 and nt.p_known(1.0) == 1 and nt.p_known(0.3) > 0.5 > nt.p_known(0.1)
print("OK")
