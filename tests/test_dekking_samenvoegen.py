"""Dekkingsstukken samenvoegen + beveiliging (Ververs, 2026-12-22). Zonder model.

    python tests/test_dekking_samenvoegen.py

Rapport: docs/reviews/2026-12-22-rca-validatie-variant2.md.
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from whisperlivekit import segment_status as S  # noqa: E402
from whisperlivekit.simul_whisper import chunked_vad as CV  # noqa: E402
from whisperlivekit.simul_whisper.backend import (UNRELIABLE_TEXT_MARKER, BatchFasterWhisperASR,  # noqa: E402
                                                  gate_batch_sentence)

SR = 16000


def seg(start, end, text):
    return SimpleNamespace(start=start, end=end, text=text, words=None)


def tone(sec, hz, db):
    t = np.arange(int(sec * SR)) / SR
    return (10 ** (db / 20) * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def test_spraakbereik_activiteit():
    rng = np.random.default_rng(1)
    audio = (rng.standard_normal(SR * 40) * 10 ** (-70 / 20)).astype(np.float32)
    audio[SR * 10:SR * 12] += tone(2, 1000, -30)       # in het spraakbereik
    audio[SR * 20:SR * 25] += tone(5, 60, -10)         # brom: onder het spraakbereik
    act = CV.speech_band_activity(audio)
    assert len(act) == 1, act
    s, e = act[0]
    assert 9.6 < s < 10.2 and 11.8 < e < 12.4, act


def test_verlengen_en_samenvoegen_zonder_tekst_te_raken():
    text = [(0.0, 5.0), (20.0, 25.0)]
    regions = [(7.0, 8.0), (9.0, 9.8)]
    activity = [(6.0, 11.0)]
    clips = CV.merged_coverage_clips(regions, text, 30.0, activity)
    assert len(clips) == 1, clips
    s, e = clips[0]
    assert s >= 5.0 + CV.COVERAGE_TEXT_MARGIN_S - 1e-9 and s <= 6.0, clips   # niet in de tekst
    assert 10.9 <= e <= 11.0 + CV.COVERAGE_PAD_S + 1e-9, clips               # loopt door op energie (+ marge)
    # max 3 s verlengen
    far = CV.merged_coverage_clips([(12.0, 12.5)], [], 30.0, [(12.0, 19.0)])
    assert far[0][1] <= 12.5 + CV.COVERAGE_EXTEND_MAX_S + CV.COVERAGE_PAD_S + 1e-9, far


def test_nooit_samenvoegen_over_tekst_heen():
    clips = CV.merged_coverage_clips([(7.0, 7.8), (8.6, 9.2)], [(7.9, 8.5)], 30.0, [])
    assert len(clips) == 2, clips


def test_onafgedekt_ongeacht_duur():
    regions = [(3.9, 5.0)]
    voiced = [(4.37, 4.5)]                               # kort "nee" (0,13 s)
    assert CV.unresolved_coverage(regions, [(6.3, 7.7)], voiced) == [(3.9, 5.0)]
    assert CV.unresolved_coverage(regions, [(3.93, 4.65)], voiced) == []


class FakeRun:
    def __init__(self, uitkomst):
        self.uitkomst, self.calls = uitkomst, []

    def __call__(self, clips):
        self.calls.append(clips)
        return [s for s in self.uitkomst if any(a - 0.5 <= s.start <= b for a, b in clips)]


def guard(run, segments, new, regions, voiced):
    ph, st = [], {}
    out = BatchFasterWhisperASR._guard_merged_coverage(run, segments, new, regions, voiced, 37.0, False, ph, st)
    return out, ph, st


def test_kort_woord_weggevallen_bij_samenvoegen_wordt_apart_gedecodeerd():
    regions, voiced = [(3.98, 4.98), (6.86, 8.21)], [(4.37, 4.5), (7.0, 7.8)]
    new = [seg(6.32, 7.72, "درسته")]                      # samengevoegd: "nee" weg
    run = FakeRun([seg(3.93, 4.65, "نه")])
    out, ph, st = guard(run, [], new, regions, voiced)
    assert [s.text for s in out] == ["نه", "درسته"], out
    assert ph == [] and st["apart_tekst"] == 1 and len(run.calls) == 1


def test_apart_niets_bruikbaars_geeft_aandachtspunt():
    regions, voiced = [(3.98, 4.98)], [(4.37, 4.5)]
    out, ph, st = guard(FakeRun([seg(4.0, 4.5, " ... ")]), [], [], regions, voiced)
    assert out == [] and ph == [(3.98, 4.98)] and st["aandachtspunten"] == 1, (out, ph, st)


def test_geen_dubbele_tekst():
    regions, voiced = [(10.0, 11.0)], [(10.2, 10.8)]
    bestaand = [seg(11.4, 12.5, "kijk je mee")]          # samengevoegd, maar tijden net ernaast
    out, ph, st = guard(FakeRun([seg(10.1, 10.9, "kijk je")]), [], bestaand, regions, voiced)
    assert [s.text for s in out] == ["kijk je mee"] and st["apart_dubbel"] == 1, (out, st)
    # het stuk is dan nog steeds niet afgedekt: aandachtspunt, geen stil verlies
    assert ph == [(10.0, 11.0)], ph


def test_alles_afgedekt_doet_niets_extra():
    regions, voiced = [(1.0, 2.0)], [(1.2, 1.8)]
    run = FakeRun([])
    out, ph, st = guard(run, [], [seg(0.9, 2.1, "hallo")], regions, voiced)
    assert len(out) == 1 and ph == [] and run.calls == [] and st["na_samenvoegen_onbedekt"] == 0


def test_aandachtspunt_in_kwaliteitsmodel():
    zin = {"text": UNRELIABLE_TEXT_MARKER, "hallucination_text": "", "start": 3.98, "end": 4.98,
           "coverage": True, "unreliable": True, "placeholder": True}
    ok, reden = gate_batch_sentence(zin)
    assert not ok and reden.startswith("speech_without_text"), reden
    k = S.kwaliteit_uit_keuring(ok, reden, zin)
    assert k["oordeel"] == "aandacht" and k["reden"] == "spraak_zonder_tekst" and k["regels_versie"] == "kwaliteit-2"
    assert S.ruwe_tekst(zin) == ""                       # het model gaf niets
    sg = {"id": "refresh_3980", "text_final": UNRELIABLE_TEXT_MARKER, "text_batch": "",
          "verwerking": {"stap": "ververs", "herkomst_tekst": "markering"}, "kwaliteit": k}
    st = S.segment_status(sg)
    assert st["aandachtspunt"] and st["markering"] and not st["vinkje"], st
    assert st["uitleg"] == S.UITLEG["spraak_zonder_tekst"]
    assert S.ai_kenmerk(st) == S.AI_ONZEKER


def test_alleen_definitieve_verwerking_en_beide_routes():
    """Samenvoegen alleen in het definitieve transcript: één aanroep met merge_coverage=True, in
    rebuild_channel_transcript; automatisch na Stop en handmatig Ververs lopen daar allebei
    doorheen (_run_refresh -> _run_refresh_inner); het live/incrementele pad nooit."""
    import re
    root = Path(__file__).resolve().parent.parent / "whisperlivekit"
    server = (root / "TriviasServer.py").read_text(encoding="utf-8")
    assert server.count("merge_coverage=True") == 1
    rebuild = server[server.index("def rebuild_channel_transcript("):server.index("INCREMENTAL_TRANSCRIPT_DIR =")]
    assert "merge_coverage=True" in rebuild
    assert re.search(r'_run_refresh\(session_id, trigger="manual"', server)
    assert re.search(r'_run_refresh\(session_id, trigger="auto_after_stop"', server)
    inner = server[server.index("async def _run_refresh_inner("):]
    assert "rebuild_channel_transcript, session_id" in inner[:6000]
    for p in root.rglob("*.py"):
        if p.name not in ("TriviasServer.py", "backend.py"):
            assert "merge_coverage" not in p.read_text(encoding="utf-8"), p
    assert "transcribe_full" not in (root / "audio_processor.py").read_text(encoding="utf-8")


def test_instellingen_voor_herkomst():
    inst = CV.coverage_merge_settings()
    assert inst["versie"] and inst["beveiliging"] is True and inst["verleng_max_s"] == CV.COVERAGE_EXTEND_MAX_S


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("OK", t.__name__)
    print(f"{len(tests)}/{len(tests)} geslaagd")
