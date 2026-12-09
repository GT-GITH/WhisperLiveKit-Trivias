"""Ondersteunde talen: server en UI-keuzelijst lopen gelijk.
Draai: `python tests/test_supported_languages.py`."""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "supported_languages", ROOT / "whisperlivekit" / "supported_languages.py")
sl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sl)


def test_ui_list_equals_server_set():
    js = (ROOT / "whisperlivekit" / "web_trivias" / "app.js").read_text(encoding="utf-8")
    block = re.search(r"const LANGUAGES = \[(.*?)\];", js, re.S).group(1)
    ui = set(re.findall(r'code:\s*"([^"]+)"', block))
    assert ui == set(sl.SUPPORTED), (ui, set(sl.SUPPORTED))


def test_is_supported():
    assert sl.is_supported("nl") and sl.is_supported("en") and sl.is_supported("ar_ma")
    assert sl.is_supported(None) and sl.is_supported("")   # serverstandaard
    for code in ("ti", "ku", "so", "ru", "auto", "xx"):
        assert not sl.is_supported(code), code


if __name__ == "__main__":
    test_ui_list_equals_server_set()
    test_is_supported()
    print("OK")
