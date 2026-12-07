"""Tests voor whisperlivekit/simul_whisper/chunked_vad.py (zonder model: nep-kansen).

Draai: `python tests/test_chunked_vad.py`.
"""

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parent.parent / "whisperlivekit" / "simul_whisper" / "chunked_vad.py"
_spec = importlib.util.spec_from_file_location("chunked_vad", _PATH)
cv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cv)

SR = 16000


class FakeAudio:
    """Alleen len() en slicing nodig; de nep-kansfunctie kijkt naar de offset."""
    def __init__(self, seconds):
        self.n = int(seconds * SR)
        self.offset = 0

    def __len__(self):
        return self.n

    def __getitem__(self, sl):
        a = FakeAudio(0)
        a.offset = sl.start or 0
        a.n = min(self.n, sl.stop) - a.offset
        return a


def make_probs(truth, deaf_after_s=None, cold_s=0.0):
    """truth: echte spraak [(s,e)] in absolute seconden -> kans 0.9 binnen, 0 erbuiten.
    deaf_after_s: spraak later dan dit na het BEGIN van het stuk wordt niet gezien
    (verdoving na lange muziek). cold_s: spraak binnen deze tijd na het begin van het
    stuk wordt niet gezien (koude toestand)."""
    def probs(chunk):
        out = []
        for i in range(-(-chunk.n // cv.FRAME)):
            rel = i * cv.FRAME / SR
            t = chunk.offset / SR + rel
            heard = rel >= cold_s and (deaf_after_s is None or rel <= deaf_after_s)
            out.append(0.9 if heard and any(s <= t < e for s, e in truth) else 0.0)
        return out
    return probs


def near(got, want, tol=0.04):
    return len(got) == len(want) and all(
        abs(a - c) <= tol and abs(b - d) <= tol for (a, b), (c, d) in zip(got, want))


def test_merge_intervals():
    assert cv.merge_intervals([(5, 6), (1, 2), (2.5, 3)], max_gap=1.0) == [(1, 3), (5, 6)]
    assert cv.merge_intervals([(1, 2), (1.5, 4)]) == [(1, 4)]
    assert cv.merge_intervals([(3, 3)]) == []


def test_intervals_with_padding():
    got = cv.speech_intervals(FakeAudio(60), probs_fn=make_probs([(12.0, 18.0), (40.0, 41.0)]))
    assert near(got, [(11.6, 18.4), (39.6, 41.4)]), got


def test_deafness_beyond_context_is_recovered_by_short_chunks():
    # Spraak op 305-316 s na 300 s "muziek": hoort elk stuk alleen de eerste 6 s goed,
    # dan wordt alles toch gevonden dankzij stukken van 10 s die 5 s opschuiven.
    got = cv.speech_intervals(FakeAudio(330), probs_fn=make_probs([(305.0, 316.0)], deaf_after_s=6.0))
    assert near(got, [(304.6, 316.4)]), got


def test_speech_only_heard_at_end_of_chunk_is_kept():
    # Sessie 1f31af74: spraak vanaf 93.2 s werd alleen gezien door het stuk dat rond 95 s
    # eindigt (het volgende stuk was nog koud) en viel weg. Moet bewaard blijven.
    got = cv.speech_intervals(FakeAudio(120), probs_fn=make_probs([(80.0, 91.0), (93.4, 110.0)], cold_s=8.7))
    assert near(got, [(79.6, 91.4), (93.0, 110.4)]), got


def test_first_clip_near_start_snaps_to_zero():
    # VAD mist het eerste woord (spraak vanaf 0, pas gedetecteerd op 1.2 s): de clip
    # moet vanaf 0 beginnen, anders slaat Whisper het hele eerste stuk over.
    clips = cv.clips_from_speech(cv.speech_intervals(FakeAudio(16), probs_fn=make_probs([(1.2, 15.7)])))
    assert clips[0][0] == 0.0, clips


def test_uncovered_tails():
    clips = [(0.0, 20.73), (30.0, 40.0), (50.0, 55.0)]
    speech = [(0.0, 3.0), (3.5, 20.73), (30.0, 39.8), (50.0, 55.0)]
    # clip 1: tekst tot 2.76, daarna nog 17 s spraak -> staart; clip 2: gedekt tot 39.5
    # (0.3 s spraak over); clip 3: helemaal geen tekst -> geen staart
    spans = [(0.0, 2.76), (30.5, 39.5)]
    assert cv.uncovered_tails(clips, spans, speech) == [(2.76, 20.73)]
    assert cv.uncovered_tails(clips, spans + [(3.86, 20.5)], speech) == []


def test_tail_of_silence_is_not_resumed():
    # Clip loopt door tot 20 s (samengevoegde pauze), maar de spraak stopt op 18.4 s
    # (laatste woord 18.0 + VAD-marge): stilte decoderen gaf hallucinaties -> niet hervatten.
    clips = [(0.0, 20.0)]
    speech = [(0.0, 9.0), (10.5, 18.4), (19.6, 20.0)]
    assert cv.uncovered_tails(clips, [(0.0, 18.16)], speech) == []


def test_no_false_speech_at_chunk_boundary():
    # Spraak stopt < 2 s voor een stukgrens (~20 s): het einde moet het echte einde zijn.
    got = cv.speech_intervals(FakeAudio(40), probs_fn=make_probs([(11.3, 18.66)]))
    assert near(got, [(10.9, 19.06)]), got


def test_speech_until_end_of_audio_is_kept():
    got = cv.speech_intervals(FakeAudio(20), probs_fn=make_probs([(16.0, 20.0)]))
    assert near(got, [(15.6, 20.0)]), got


def test_pause_is_not_speech_but_stays_one_clip():
    got = cv.speech_intervals(FakeAudio(10), probs_fn=make_probs([(1.0, 3.0), (4.5, 6.0)]))
    assert near(got, [(0.6, 3.4), (4.1, 6.4)]), got
    assert near(cv.clips_from_speech(got), [(0.0, 6.4)]), got


def test_low_threshold_hysteresis():
    # Tussen lage en hoge drempel: houdt lopende spraak vast, start geen nieuwe.
    n = lambda sec: int(sec / 0.032)
    probs = [0.4] * n(3) + [0.6] * n(1) + [0.4] * n(3) + [0.0] * n(4)
    assert near(cv.intervals_from_probs(probs, len(probs) * 0.032), [(2.6, 7.4)], tol=0.1)
    assert near(cv.intervals_from_probs(probs, len(probs) * 0.032, threshold=0.35), [(0.0, 7.4)], tol=0.1)


def test_uncovered_regions_begin_middle_tail():
    evidence = [(0.0, 20.0)]
    spans = [(4.8, 7.6), (12.0, 14.0)]  # tekst dekt 4.5-7.9 en 11.7-14.3 (tol 0.3)
    got = cv.uncovered_regions(evidence, spans)
    assert [(round(a, 2), round(b, 2)) for a, b in got] == [(0.0, 4.5), (7.9, 11.7), (14.3, 20.0)], got


def test_uncovered_regions_ignores_short_and_covered():
    evidence = [(10.0, 10.5), (20.0, 23.0)]   # 0.5 s < min 0.6 s; tweede helemaal gedekt
    assert cv.uncovered_regions(evidence, [(19.9, 23.1)]) == []


def test_coverage_clip_runs_up_to_neighbouring_text():
    text = [(96.34, 97.20), (98.64, 100.5)]
    regions = cv.uncovered_regions([(90.0, 109.0)], text, min_s=0.6)
    assert (97.5, 98.34) in [(round(a, 2), round(b, 2)) for a, b in regions]
    (a, b), = cv.coverage_clips([(97.5, 98.34)], text, 120.0)
    assert abs(a - 97.2) < 1e-6 and abs(b - 98.64) < 1e-6
    (a, b), = cv.coverage_clips([(50.0, 51.0)], text, 120.0)  # los stuk: gewone marge
    assert abs(a - 49.8) < 1e-6 and abs(b - 51.2) < 1e-6


def test_word_tail_is_not_a_region():
    # "Stop" uitgeschreven tot 332.48; VAD incl. marge tot 333.4, echte spraak tot 332.8.
    ev, text = [(331.6, 333.4)], [(331.7, 332.48)]
    assert cv.uncovered_regions(ev, text, voiced=[(332.0, 332.8)]) == []
    # Echt gemist woord direct na de tekst: wel.
    assert len(cv.uncovered_regions(ev, text, voiced=[(332.0, 333.2)])) == 1
    # Los kort woord zonder tekst in de buurt: altijd.
    assert cv.uncovered_regions([(216.4, 217.5)], text, voiced=[(216.8, 217.1)]) == [(216.4, 217.5)]


def test_uncovered_regions_no_text_at_all():
    # Standaard-VAD vond niets, ruimere VAD wel: het hele stuk is onbedekt.
    assert cv.uncovered_regions([(212.5, 213.9)], []) == [(212.5, 213.9)]


def test_to_clip_timestamps():
    assert cv.to_clip_timestamps([(1.0, 2.5), (4.0, 5.0)]) == [1.0, 2.5, 4.0, 5.0]
    assert cv.to_clip_timestamps([]) == []


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"OK  {t.__name__}")
    print(f"{len(tests)} tests geslaagd")
