"""Tests voor language_turns.py (zonder model). Draai: `python tests/test_language_turns.py`."""
import importlib.util
from pathlib import Path

_P = Path(__file__).resolve().parent.parent / "whisperlivekit" / "simul_whisper" / "language_turns.py"
_s = importlib.util.spec_from_file_location("language_turns", _P)
lt = importlib.util.module_from_spec(_s)
_s.loader.exec_module(lt)

U = [(0, 5), (5.4, 10), (12, 14)]
assert lt.assign_languages([], []) == []
assert lt.assign_languages(U, [.99, .01, .99]) == [0, 1, 0], "duidelijke wissel, ook met korte pauze"
assert lt.assign_languages([(0, 5), (5.4, 5.8), (6.2, 10)], [.99, .2, .99]) == [0, 0, 0], "twijfelachtig kort stukje volgt buren"
assert lt.assign_languages([(0, 5), (7, 7.8), (10, 15)], [.01, .99, .01]) == [1, 0, 1], "kort antwoord na pauze, duidelijk"
z = lt.language_zones(U, [0, 1, 1], 20)
assert z == [(0.0, 5.2, 0), (5.2, 20, 1)], z
assert lt.split_spans([(0, 14)], z) == [(0, 5.2, 0), (5.2, 14, 1)]
assert lt.split_spans([(6, 6.2)], z) == [(6, 6.2, 1)], "bestaand kort stuk blijft"
assert lt.split_spans([(0, 5.3)], z) == [(0, 5.2, 0)], "restje pauze valt af"
print("OK")
