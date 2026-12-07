"""Tests voor whisperlivekit/simul_whisper/word_times.py. Standalone: python tests/test_word_times.py"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("wt", ROOT / "whisperlivekit" / "simul_whisper" / "word_times.py")
wt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wt)


def test_pause_goes_before_short_first_word():
    # "... now | I think": pauze 43.01-43.49, "I" begint pas daarna.
    out = wt.refine([(42.2, 42.59), (42.59, 43.3), (43.3, 43.8)], [(43.01, 43.49)], closes=[True, False, False])
    assert abs(out[0][1] - 43.06) < 0.01 and abs(out[1][0] - 43.44) < 0.01, out


def test_without_pause_only_the_fixed_shift():
    out = wt.refine([(1.0, 1.4), (1.4, 2.0)], [])
    assert np.allclose(out, [(1.15, 1.55), (1.55, 2.15)])


def test_order_kept_and_no_negative_words():
    rng = np.random.default_rng(1)
    for _ in range(300):
        t = np.cumsum(rng.uniform(0, 0.5, 30))
        q = [(a, a + rng.uniform(0.16, 1.5)) for a in np.arange(0.5, 14, 2) + rng.uniform(0, 0.4)]
        out = wt.refine(list(zip(t, t[1:])), q, closes=rng.random(29) < 0.2)
        assert len(out) == 29 and all(b >= a for a, b in out), out
        starts = [a for a, _ in out]
        assert starts == sorted(starts), starts


def test_loud_stretch_is_not_a_pause():
    audio = np.random.default_rng(0).standard_normal(16000 * 4).astype(np.float32) * 0.1
    probs = np.ones(125)
    probs[50:70] = 0.0
    assert wt.pauses(probs, audio) == []
    audio[50 * 512:70 * 512] *= 0.01
    assert len(wt.pauses(probs, audio)) == 1


def test_segments_updated_in_place():
    w = [NS(word=" Ja.", start=1.0, end=1.3), NS(word=" Nee", start=1.3, end=1.9)]
    segs = [NS(words=w[:1], start=1.0, end=1.3), NS(words=w[1:], start=1.3, end=1.9), NS(words=None, start=5, end=6)]
    wt.refine_segments(segs, [(1.5, 1.8)], 2.0)
    assert segs[0].end == 1.55 and segs[1].start == 1.75 and segs[1].end == 2.0 and segs[2].start == 5


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("OK ", t.__name__)
    print(len(tests), "tests geslaagd")
