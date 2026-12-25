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


def test_word_before_pause_stays_with_its_speech():
    # Gemeten (opname d5b5a0c2): "Goedemorgen" klinkt 7,2-7,9 s, dan een pauze, dan "ik ben de".
    out = wt.refine([(8.56, 9.12), (9.12, 9.68), (9.68, 9.96)], [(0.0, 7.23), (7.97, 9.7)], closes=[True, False, False])
    assert abs(out[0][0] - 7.18) < 0.01 and abs(out[0][1] - 8.02) < 0.01 and abs(out[1][0] - 9.65) < 0.01, out
    # "thuis ontvangen. | Askerlik | celbini evde"
    out = wt.refine([(135.5, 136.02), (136.02, 136.42), (137.89, 139.29), (139.29, 140.69), (140.69, 142.49)],
                    [(136.7, 137.6), (138.5, 140.35)], closes=[False, True, False, False, False])
    assert abs(out[2][0] - 137.55) < 0.01 and abs(out[2][1] - 138.55) < 0.01 and out[3][0] >= 140.29, out


def test_missed_speech_stays_visible():
    # 4 s spraak zonder tekst is geen "Ja": niet eroverheen leggen, de dekkingscontrole moet hem zien.
    out = wt.refine([(6.2, 6.6), (8.0, 8.5)], [(0.0, 1.0), (5.0, 7.9)])
    assert out[0][0] > 5.0, out
    # Spraak die al tekst heeft, krijgt er geen woord bij.
    out = wt.refine([(1.0, 1.7), (2.6, 3.0), (3.9, 4.5)], [(0.0, 1.1), (1.9, 3.8)])
    assert out[1][0] > 1.9, out


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("OK ", t.__name__)
    print(len(tests), "tests geslaagd")
