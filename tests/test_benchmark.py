"""Trivias ASR Benchmark (benchmark/): zonder GPU, zonder downloads.

    python tests/test_benchmark.py            # alles met een nagemaakt model (seconden)
    python tests/test_benchmark.py echt       # + rooktest met het echte tiny-model als dat lokaal al staat

Wat getoetst wordt:
1. selectie: opslaan/laden, hash van audio en tekst, blinde set geweigerd (en vastgelegd bij openen);
2. dev/blind-splitsing: geen spreker in beide sets;
3. normalisatie v1 (getallen nl/tr);
4. bron-adapters op nagemaakte bestanden in het formaat van de bron (FLEURS, Common Voice, CGN-TextGrid);
5. TROUW: laag L3 geeft exact hetzelfde als de echte Ververs-functie van de server
   (TriviasServer.rebuild_channel_transcript), en alle uitgezette stappen staan na afloop terug;
6. L1, L2 en L3 gebruiken identieke decodeerinstellingen; elke stap is los uit te zetten en doet wat hij moet;
7. scoring: vervangen/weglaten/invoegen, volledig gemiste uiting, verzinsel buiten de spraak, markeringen,
   negeer-zones, bootstrap-interval deterministisch;
8. een complete run (run.py) met het nagemaakte model, met samenvatting en toerekening.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from benchmark import lagen as L  # noqa: E402
from benchmark import manifest as M  # noqa: E402
from benchmark import normaliseer as N  # noqa: E402
from benchmark import score as S  # noqa: E402

SR = 16000
B = L.laad_backend()


# ------------------------------------------------------------------ nagemaakt model
class Woord(SimpleNamespace):
    pass


class NepModel:
    """Herkent 'spraak' (amplitude > 0,002) en geeft per gebied een segment met een woord per 0,4 s.
    Woordnaam = volgnummer binnen het gebied: hetzelfde stuk spraak geeft dezelfde tekst, ook uitgeknipt (L1)."""
    supported_languages = ["nl", "tr"]

    def __init__(self):
        self.aanroepen = []

    def transcribe(self, audio, clip_timestamps=None, **opts):
        self.aanroepen.append({"clip_timestamps": clip_timestamps, **opts})
        dur = len(audio) / SR
        clips = [(0.0, dur)]
        if clip_timestamps:
            ts = list(clip_timestamps) if not isinstance(clip_timestamps, str) else [float(x) for x in clip_timestamps.split(",")]
            clips = list(zip(ts[0::2], ts[1::2]))
        segs = []
        for a, b in clips:
            x = np.abs(audio[int(a * SR):int(b * SR)]) > 0.002
            i, n = 0, len(x)
            while i < n:
                if x[i]:
                    j = i
                    while j < n and (x[j:j + 1600].any()):
                        j += 1600
                    s0, s1 = a + i / SR, a + min(j, n) / SR
                    ws, t = [], s0
                    while t < s1 - 0.05:
                        ws.append(Woord(start=t, end=min(t + 0.35, s1), word=f" w{len(ws)}", probability=0.9))
                        t += 0.4
                    tekst = "".join(w.word for w in ws)
                    if (opts.get("initial_prompt") or "") == "HALLU" and s0 < 0.5:
                        tekst = " Bedankt voor het kijken."
                    segs.append(SimpleNamespace(start=s0, end=s1, text=tekst, words=ws, avg_logprob=-0.2,
                                                compression_ratio=1.2, no_speech_prob=0.1, seek=int(s0 * 100)))
                    i = j
                i += 160
        return segs, SimpleNamespace(language=opts.get("language"))

    def detect_language(self, audio=None):
        return "nl", 1.0, [("nl", 0.9), ("tr", 0.1)]


def nep_asr(prompt=None):
    asr = object.__new__(B.BatchFasterWhisperASR)
    asr.language, asr.beam_size, asr.condition_on_previous_text = "nl", 7, False
    asr.temperature, asr.initial_prompt, asr.model_name = [0.0], prompt, "nep"
    asr.device, asr.compute_type, asr.model = "cpu", "float32", NepModel()
    return asr


def energie_vad():
    """Silero hoort sinussen niet als spraak; voor de test een energiedetector op de 32 ms-frames."""
    def probs(audio, *a, **k):
        uit = []
        for i in range(0, len(audio), 512):
            a = np.abs(audio[i:i + 512]).max(initial=0)
            uit.append(1.0 if a > 0.01 else 0.4 if a > 0.002 else 0.0)   # 0,4: alleen de dekkingscontrole ziet het
        return uit
    return probs


def toon(stukken, dur):
    x = np.zeros(int(dur * SR), np.float32)
    for a, b, amp in stukken:
        t = np.arange(int(a * SR), int(b * SR))
        x[t] = amp * np.sin(2 * np.pi * 220 * t / SR)
    return x


def schrijf_wav(pad, x):
    pad.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(pad), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)  # noqa: E702
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


# ------------------------------------------------------------------ 1-3
def test_selectie_hashes_en_blind():
    d = Path(tempfile.mkdtemp())
    try:
        sel = M.Selectie("x_dev", "1", "dev", {"naam": "t"}, "v1",
                         [M.Opname("o1", "audio/o1.wav", "", 1.0)],
                         [M.Uiting("u1", "o1", 0.0, 1.0, "s1", "nl", "spontaan", M.sha256_tekst("hallo"))])
        schrijf_wav(d / "x_dev" / "audio" / "o1.wav", toon([(0, 1, 0.1)], 1))
        sel.opnames[0].audio_sha256 = M.sha256_bestand(d / "x_dev" / "audio" / "o1.wav")
        M.schrijf_lokaal(sel, {"u1": M.Referentie("hallo")}, str(d))
        sel.opslaan(d / "x_dev.json")
        s2 = M.Selectie.laden(d / "x_dev.json")
        assert s2.sha256() == sel.sha256()
        assert M.laad_referenties(s2, str(d))["u1"].tekst == "hallo"
        M.controleer_audio(s2, str(d))
        (d / "x_dev" / "referenties.jsonl").write_text('{"id": "u1", "tekst": "hallo!"}\n', encoding="utf-8")
        try:
            M.laad_referenties(s2, str(d))
            raise AssertionError("gewijzigde referentie niet opgemerkt")
        except ValueError:
            pass
        schrijf_wav(d / "x_dev" / "audio" / "o1.wav", toon([(0, 1, 0.2)], 1))
        try:
            M.controleer_audio(s2, str(d))
            raise AssertionError("gewijzigde audio niet opgemerkt")
        except ValueError:
            pass
        s2.split = "blind"
        try:
            M.weiger_blind(s2, None)
            raise AssertionError("blinde set niet geweigerd")
        except M.BlindeSetGeweigerd:
            pass
        M.weiger_blind(s2, "slotmeting na akkoord", d / "log.jsonl")
        assert json.loads((d / "log.jsonl").read_text())["reden"] == "slotmeting na akkoord"
        assert "hallo" not in (d / "x_dev.json").read_text(encoding="utf-8"), "tekst hoort niet in de selectie (git)"
        print("OK   selectie: hashes van audio en tekst, tekst buiten de selectie, blinde set geweigerd en open gelogd")
    finally:
        shutil.rmtree(d)


def test_splitsing_zonder_gedeelde_sprekers():
    from benchmark.bronnen import splits
    os_ = {f"o{i}": {f"s{i % 7}", f"s{(i * 3) % 11}"} for i in range(60)}
    s = splits(os_, 0.3, "zaad")
    dev = {sp for o, k in s.items() if k == "dev" for sp in os_[o]}
    blind = {sp for o, k in s.items() if k == "blind" for sp in os_[o]}
    assert not dev & blind, dev & blind
    assert s == splits(os_, 0.3, "zaad")
    los = {f"o{i}": {f"s{i}"} for i in range(200)}
    n = sum(v == "blind" for v in splits(los, 0.3, "z").values())
    assert 40 < n < 80, n
    print(f"OK   splitsing dev/blind: geen spreker in beide, herhaalbaar ({n}/200 blind bij 30 %)")


def test_normalisatie():
    assert N.woorden("Bin dokuz yüz seksen üç'te geldim.", "tr")[:2] == ["1983", "te"], N.woorden("Bin dokuz yüz seksen üç'te geldim.", "tr")
    assert N.woorden("Drieëntwintig, NIET!", "nl") == ["23", "niet"], N.woorden("Drieëntwintig, NIET!", "nl")
    assert N.VERSIE == "v1" and len(N.vingerafdruk()) == 16
    print("OK   normalisatie v1: getallen nl/tr, hoofdletters en leestekens")


# ------------------------------------------------------------------ 4 adapters
def test_adapters():
    from benchmark import bronnen as BR
    d = Path(tempfile.mkdtemp())
    try:
        bron, data, sets = d / "bron", str(d / "data"), d / "sets"
        sets.mkdir()
        for i in range(6):
            schrijf_wav(bron / "fl" / f"{i}.wav", toon([(0.2, 0.8, 0.1)], 1))
        (bron / "fl.tsv").write_text("".join(f"{i // 2}\t{i}.wav\tZin {i}.\tzin {i}\tz i n\t16000\tMALE\n" for i in range(6)),
                                     encoding="utf-8")
        p = BR.fleurs(bron / "fl.tsv", bron / "fl", "nl", "fl_nl", data, sets, blind_fractie=0.5)
        sels = [M.Selectie.laden(x) for x in p]
        assert sum(len(s.uitingen) for s in sels) == 6
        for s in sels:
            M.controleer_audio(s, data)
            M.laad_referenties(s, data)
        zinnen = [{u.spreker for u in s.uitingen} for s in sels]
        assert len(zinnen) < 2 or not zinnen[0] & zinnen[1]
        for i in range(3):
            schrijf_wav(bron / "cv" / f"c{i}.wav", toon([(0.1, 0.5, 0.1)], 0.7))
        (bron / "cv.tsv").write_text("client_id\tpath\tsentence\n" + "".join(f"spk{i % 2}\tc{i}.wav\tHallo {i}\n" for i in range(3)),
                                     encoding="utf-8")
        p = BR.commonvoice(bron / "cv.tsv", bron / "cv", "tr", "cv_tr", data, sets, "Scripted 25.0")
        assert sum(len(M.Selectie.laden(x).uitingen) for x in p) == 3
        (bron / "sps" / "audios").mkdir(parents=True)
        for i in range(4):
            schrijf_wav(bron / "sps" / "audios" / f"spontaneous-speech-tr-{i}.wav", toon([(0.1, 2.0, 0.1)], 2.2))
        kop = "client_id\taudio_id\taudio_file\tduration_ms\tprompt_id\tprompt\ttranscription\tvotes\tsplit\n"
        rijen = [("a", "Ben [disfluency] Kayseri'de doğdum.", "test"), ("b", "Evet.", "dev"),
                 ("a", "Nog niet gevalideerd.", "unassigned"), ("c", "[noise]", "train")]
        (bron / "sps" / "ss-corpus-tr.tsv").write_text(kop + "".join(
            f"{c}\t{i}\tspontaneous-speech-tr-{i}.wav\t2200\tp\tNereden?\t{t}\t2\t{sp}\n"
            for i, (c, t, sp) in enumerate(rijen)), encoding="utf-8")
        p = BR.commonvoice(bron / "sps" / "ss-corpus-tr.tsv", bron / "sps" / "audios", "tr", "sps_tr", data, sets,
                           "Spontaneous Speech 3.0")
        sels = [M.Selectie.laden(x) for x in p]
        alle = [u for s in sels for u in s.uitingen]
        assert len(alle) == 2 and {u.soort for u in alle} == {"spontaan"}
        teksten = sorted(r.tekst for s in sels for r in M.laad_referenties(s, data).values())
        assert teksten == ["Ben Kayseri'de doğdum.", "Evet."], teksten
        assert sels[0].bron["annotaties_verwijderd"] == "2" and sels[0].bron["rijen_overgeslagen"] == "2"
        tg = '''File type = "ooTextFile"
Object class = "TextGrid"
xmin = 0
xmax = 6
tiers? <exists>
size = 2
item []:
    item [1]:
        class = "IntervalTier"
        name = "N01001"
        xmin = 0
        xmax = 6
        intervals: size = 3
        intervals [1]:
            xmin = 0
            xmax = 1.5
            text = "ja dat is goed*a ggg"
        intervals [2]:
            xmin = 1.5
            xmax = 3
            text = "en toen xxx"
        intervals [3]:
            xmin = 3
            xmax = 6
            text = "wij gaan naar Utrecht"
    item [2]:
        class = "IntervalTier"
        name = "N01002"
        xmin = 0
        xmax = 6
        intervals: size = 2
        intervals [1]:
            xmin = 0
            xmax = 4.5
            text = ""
        intervals [2]:
            xmin = 5.5
            xmax = 6
            text = "oké"
'''
        (bron / "cgn" / "comp-a" / "nl").mkdir(parents=True)
        (bron / "cgn" / "comp-a" / "nl" / "fn000001.ort").write_bytes(tg.encode("latin-1"))
        schrijf_wav(bron / "cgnwav" / "fn000001.wav", toon([(0, 6, 0.1)], 6))
        p = BR.cgn([bron / "cgn" / "comp-a" / "nl" / "fn000001.ort"], bron / "cgnwav", "cgn_nl", data, sets,
                   blind_fractie=0.0)
        s = M.Selectie.laden(p[0])
        refs = M.laad_referenties(s, data)
        teksten = [refs[u.id].tekst for u in s.uitingen]
        assert teksten == ["ja dat is goed"], teksten   # *a weg, ggg weg; xxx en overlap -> negeer
        assert s.opnames[0].negeer == [[1.5, 3.0], [3.0, 6.0], [5.5, 6.0]], s.opnames[0].negeer
        assert s.uitingen[0].soort == "spontaan" and s.uitingen[0].dialect == "nl"
        ei = bron / "eigen"
        schrijf_wav(ei / "g1_medewerker.wav", toon([(0, 4, 0.1)], 5))
        schrijf_wav(ei / "g1_aanvrager.wav", toon([(1, 5, 0.1)], 5))
        (ei / "opnames.tsv").write_text("bestand\treferentie\ttaal\tsoort\tgroep\tkanaal\n"
                                        "g1_medewerker.wav\tg1_medewerker.tsv\tnl\tspontaan\tg1\temployee\n"
                                        "g1_aanvrager.wav\tg1_aanvrager.tsv\ttr\tspontaan\tg1\tforeign\n", encoding="utf-8")
        (ei / "g1_medewerker.tsv").write_text("begin_s\teind_s\tspreker\ttekst\tmarkeringen\n"
                                              "0.0\t2.0\tM\tWaar woont u?\t\n2.5\t4.0\tM\tIn welke stad xxx\t\n", encoding="utf-8")
        (ei / "g1_aanvrager.tsv").write_text("begin_s\teind_s\tspreker\ttekst\tmarkeringen\n"
                                             "1.0\t5.0\tA\tKayseri'de 1983'ten beri.\tplaats:Kayseri|getal:1983\n", encoding="utf-8")
        p = BR.eigen(ei, "eigen_test", data, sets, blind_fractie=0.5)
        sels = [M.Selectie.laden(x) for x in p]
        assert len(sels) == 1, "opnames van één gesprek (groep) horen bij elkaar in dev óf blind"
        s = sels[0]
        assert {o.kanaal for o in s.opnames} == {"employee", "foreign"} and {o.groep for o in s.opnames} == {"g1"}
        r = M.laad_referenties(s, data)
        assert sorted(x.tekst for x in r.values()) == ["Kayseri'de 1983'ten beri.", "Waar woont u?"]
        assert [m["soort"] for x in r.values() for m in x.markeringen] == ["plaats", "getal"]
        assert [o.negeer for o in s.opnames if o.kanaal == "employee"] == [[[2.5, 4.0]]]
        print("OK   adapters: FLEURS, Common Voice voorgelezen + spontaan (alleen gevalideerd, [tags] eruit), CGN-TextGrid, eigen opnames (twee kanalen, markeringen, xxx en "
              "door elkaar -> niet scoren)")
    finally:
        shutil.rmtree(d)


# ------------------------------------------------------------------ 5-6 lagen
def _server_module():
    tmp = tempfile.mkdtemp()
    os.environ.setdefault("TRIVIAS_AUTH_DIR", tmp)
    os.environ.setdefault("TRIVIAS_LOG_FILE", str(Path(tmp) / "log.txt"))
    import whisperlivekit.TriviasServer as TS
    return TS


def test_trouw_aan_server():
    TS = _server_module()
    oud_vad = B.frame_probs
    B.frame_probs = energie_vad()
    oud = {n: getattr(TS, n) for n in ("_resolve_channel_language", "_tijdlijn_naden_ms", "_gap_marker_entries")}
    oud_l2 = TS.session_manager.get_channel_language2
    try:
        TS._resolve_channel_language = lambda ch, session_id=None: "nl"
        TS._tijdlijn_naden_ms = lambda sid, ch: []
        TS._gap_marker_entries = lambda sid, ch: []
        TS.session_manager.get_channel_language2 = lambda sid, ch: None
        for prompt in (None, "HALLU"):
            x = toon([(0.1, 1.3, 0.2), (2.5, 2.9, 0.2), (4.0, 7.5, 0.2), (9.0, 9.4, 0.004)], 10)
            asr = nep_asr(prompt)
            eng = SimpleNamespace(batch_asr=asr)
            mask = np.ones(len(x), bool)
            mask[int(4.5 * SR):int(5.0 * SR)] = False
            for m in (None, mask):
                res = TS.rebuild_channel_transcript("s", "employee", Path("x.wav"), eng, audio_f32=x, gate_mask=m)
                entries = res[0] if isinstance(res, tuple) else res
                srv = [(e["start_ms"], e["text_final"], e["kwaliteit"]["oordeel"] == "geen_bijzonderheden") for e in entries]
                bm = [(int(round(s["start"] * 1000)), s["text"], s["geaccepteerd"]) for s in L.laag3(asr, x, "nl", (), m)]
                assert srv == sorted(bm, key=lambda r: r[0]), (srv, bm)
        print(f"OK   trouw: laag L3 = Ververs van de server (rebuild_channel_transcript), ook met hallucinatie en lekmasker "
              f"({len(srv)} regels)")
    finally:
        for n, v in oud.items():
            setattr(TS, n, v)
        TS.session_manager.get_channel_language2 = oud_l2
        B.frame_probs = oud_vad


def test_stappen_los_en_terug():
    oud_vad = B.frame_probs
    B.frame_probs = energie_vad()
    try:
        x = toon([(0.2, 1.2, 0.2), (1.25, 2.4, 0.2), (3.0, 3.3, 0.2), (5.0, 6.0, 0.004)], 7)
        voor = {n: getattr(B, n) for n in ("clips_from_speech", "MAX_RESUME_ROUNDS", "COVERAGE_ENABLED",
                                           "refine_segments", "split_on_word_gaps")}
        asr = nep_asr()
        u = [M.Uiting("u1", "o", 0.2, 2.4, "s", "nl", "spontaan", ""), M.Uiting("u2", "o", 3.0, 3.3, "s", "nl", "spontaan", "")]
        r1 = L.laag1(asr, x, u, "nl")
        r2 = L.laag2(asr, x, "nl")
        r3 = L.laag3(asr, x, "nl")
        opts = [{k: v for k, v in c.items() if k not in ("clip_timestamps",)} for c in asr.model.aanroepen]
        assert all(o == opts[0] for o in opts), "decodeerinstellingen verschillen tussen lagen"
        assert opts[0]["beam_size"] == 7 and opts[0]["temperature"] == [0.0] and opts[0]["vad_filter"] is False
        assert [s["uiting"] for s in r1] == ["u1", "u2"] and all(s["geaccepteerd"] is None for s in r1 + r2)
        for stap in L.STAPPEN:
            asr.model.aanroepen.clear()
            L.laag3(asr, x, "nl", (stap,))
            assert {n: getattr(B, n) for n in voor} == voor, f"{stap}: niet teruggezet"
        asr.model.aanroepen.clear()
        L.laag3(asr, x, "nl", ("vad",))
        eerste = asr.model.aanroepen[0]["clip_timestamps"]
        assert list(eerste)[:2] == [0.0, 7.0], eerste
        alles_aan = L.laag3(asr, x, "nl")
        zonder_dekking = L.laag3(asr, x, "nl", ("dekking",))
        assert any(s["dekking"] for s in alles_aan) and not any(s["dekking"] for s in zonder_dekking)
        assert all(not s["geaccepteerd"] for s in alles_aan if s["dekking"]), "dekkingstekst mag geen vinkje hebben"
        alles_uit = L.laag3(asr, x, "nl", [s for s in L.STAPPEN])
        assert [s["text"] for s in alles_uit] == [s["text"] for s in r2], "trap0 (alles uit) hoort gelijk aan L2 te zijn"
        try:
            L.laag3(asr, x, "nl", ("bestaatniet",))
            raise AssertionError
        except ValueError:
            pass
        v = L.varianten("alles", met_lek=False)
        assert [n for n, *_ in v][:3] == ["L1", "L2", "L3"] and "L3-zonder-lek" not in [n for n, *_ in v]
        assert len([n for n, *_ in v if n.startswith("trap")]) == 6
        print("OK   lagen: identieke decodeerinstellingen; elke stap los uit en daarna terug; alles uit = L2; "
              "dekkingstekst nooit met vinkje")
    finally:
        B.frame_probs = oud_vad


# ------------------------------------------------------------------ 7 scoring
def test_scoring():
    us = [M.Uiting("a", "o", 0.0, 2.0, "s1", "nl", "spontaan", ""),
          M.Uiting("b", "o", 2.2, 4.0, "s2", "nl", "spontaan", ""),
          M.Uiting("c", "o", 10.0, 11.0, "s1", "nl", "spontaan", ""),
          M.Uiting("d", "o", 20.0, 21.0, "s2", "nl", "spontaan", "")]
    refs = {"a": M.Referentie("ik woon niet in Utrecht", [{"soort": "plaats", "tekst": "Utrecht"}]),
            "b": M.Referentie("op twaalf maart", [{"soort": "datum", "tekst": "twaalf maart"}]),
            "c": M.Referentie("dat klopt"), "d": M.Referentie("geen idee")}
    hyp = [{"start": 0.0, "end": 2.0, "text": "Ik woon in Utrecht.", "geaccepteerd": True},
           {"start": 2.2, "end": 4.0, "text": "op 12 maart", "geaccepteerd": True},
           {"start": 15.0, "end": 16.0, "text": "Bedankt voor het kijken", "geaccepteerd": True},
           {"start": 20.0, "end": 21.0, "text": S.MARKER, "geaccepteerd": False},
           {"start": 30.0, "end": 31.0, "text": "genegeerd", "geaccepteerd": True}]
    sc = S.scoor_opname(us, refs, hyp, "nl", negeer=[[29.0, 32.0]])
    pu = sc["per_uiting"]
    assert pu["a"]["del"] == 1 and pu["a"]["ontkenning"] == 1, pu["a"]
    assert pu["b"]["sub"] + pu["b"]["del"] + pu["b"]["ins"] == 0, pu["b"]
    assert pu["c"]["gemist"] and pu["d"]["gemist"] and not pu["a"]["gemist"]
    assert [m["goed"] for m in pu["a"]["markeringen"]] == [True] and [m["goed"] for m in pu["b"]["markeringen"]] == [True]
    assert len(sc["verzonnen"]) == 1 and sc["verzonnen"][0]["woorden"] == 4 and sc["markers"] == 1
    sam = S.samenvatten(us, {"o": sc}, 3600.0, 60.0)
    assert sam["woorden_ref"] == 12 and sam["weggelaten"] == 5 and abs(sam["wer"] - 5 / 12) < 1e-9, sam
    assert sam["uitingen_volledig_gemist"] == 2 and sam["verzonnen_met_vinkje"] == 1
    assert sam["realtime_factor"] == 60.0 and sam["zonder_vinkje_per_uur"] == 1.0
    assert sam == S.samenvatten(us, {"o": sc}, 3600.0, 60.0), "bootstrap niet herhaalbaar"
    lo, hi = sam["wer_95"]
    assert lo <= sam["wer"] <= hi or lo <= hi
    sleutels = {a["sleutel"] for a in sc["afwijkingen"]}
    assert sleutels == {a["sleutel"] for a in S.scoor_opname(us, refs, hyp, "nl", [[29.0, 32.0]])["afwijkingen"]}
    print("OK   scoring: fouten, volledig gemiste uitingen, verzinsel buiten spraak, markering, negeer-zone, "
          "vaste beoordelingssleutels")


# ------------------------------------------------------------------ 8 complete run
def _maak_set(d: Path, naam="mini_dev", zacht=False):
    lengte = 11 if zacht else 8
    x = toon([(0.5, 2.0, 0.2), (3.0, 4.2, 0.2), (6.0, 6.4, 0.2)], lengte)
    if zacht:
        x = x + toon([(8.6, 9.4, 0.005)], lengte)   # zachte uiting: alleen de dekkingscontrole hoort die
    schrijf_wav(d / "data" / naam / "audio" / "o1.wav", x)
    us = [M.Uiting("u1", "o1", 0.5, 2.0, "s1", "nl", "spontaan", ""),
          M.Uiting("u2", "o1", 3.0, 4.2, "s2", "nl", "spontaan", "")]
    refs = {"u1": M.Referentie("w0 w1 w2 w3"), "u2": M.Referentie("w0 w1 w2")}
    if zacht:
        us.append(M.Uiting("u3", "o1", 8.6, 9.4, "s3", "nl", "spontaan", ""))
        refs["u3"] = M.Referentie("w0 w1")
    for u in us:
        u.ref_sha256 = M.sha256_tekst(refs[u.id].tekst)
    sel = M.Selectie(naam, "1", "dev", {"naam": "test"}, "v1",
                     [M.Opname("o1", "audio/o1.wav", M.sha256_bestand(d / "data" / naam / "audio" / "o1.wav"), float(lengte))], us)
    M.schrijf_lokaal(sel, refs, str(d / "data"))
    sel.opslaan(d / f"{naam}.json")
    return d / f"{naam}.json"


def test_complete_run():
    from benchmark import run as R
    oud_vad = B.frame_probs
    B.frame_probs = energie_vad()
    d = Path(tempfile.mkdtemp())
    try:
        pad = _maak_set(d, zacht=True)
        uit = R.draai(pad, "nep", "alles", d / "res", str(d / "data"), asr=nep_asr())
        sam = json.loads((uit / "samenvatting.json").read_text(encoding="utf-8"))
        run = json.loads((uit / "run.json").read_text(encoding="utf-8"))
        assert sam["L1"]["totaal"]["wer"] == 0.0, sam["L1"]["totaal"]
        assert sam["L3"]["totaal"]["verzonnen_segmenten"] >= 1   # 6,0-6,4 s staat niet in de referentie
        assert {"L3-zonder-dekking", "trap0:niets"} <= set(sam)
        assert run["decodeeropties"]["beam_size"] == 7 and run["normalisatie"]["versie"] == "v1"
        md = (uit / "samenvatting.md").read_text(encoding="utf-8")
        assert "Toerekening" in md and "Per stap" in md and "soort spraak" in md
        st = run["stappen"]
        assert set(st) == set(L.STAPPEN) - {"lek"}, st.keys()          # geen lek zonder meer kanalen
        for stap, m in st.items():
            assert "zonder" in m and "trap" in m and m["oordeel_wer"] and m["oordeel_gemist"], (stap, m)
        # de dekkingsstap haalt de zachte spraak terug: zonder dekking mist L3 meer, in beide metingen
        assert st["dekking"]["zonder"]["gemist_verschil"] > 0 and st["dekking"]["trap"]["gemist_verschil"] > 0, st["dekking"]
        assert st["dekking"]["oordeel_gemist"] == "stap voorkomt gemiste uitingen"
        from benchmark import beoordelingsblad as BB
        n = BB.maak(uit, "L3-zonder-dekking", pad, d / "blad", str(d / "data"), audio=True)  # mist u3
        csvt = (d / "blad" / "beoordelen.csv").read_text(encoding="utf-8-sig")
        assert n >= 1 and "betekenis_anders" in csvt and "geaccepteerd" not in csvt, (n, csvt[:300])
        assert len(list((d / "blad" / "audio").glob("*.opus"))) == n
        gemengd = M.Selectie.laden(pad)
        gemengd.uitingen[0].soort = "voorgelezen"
        gemengd.opslaan(d / "gemengd.json")
        try:
            R.draai(d / "gemengd.json", "nep", "basis", d / "res", str(d / "data"), asr=nep_asr())
            raise AssertionError("voorgelezen en spontaan samen gedraaid")
        except ValueError as e:
            assert "soort spraak" in str(e)
        assert (uit / "L3" / "beoordelen.jsonl").exists()
        assert not any("geaccepteerd" in json.loads(r) for r in (uit / "L3" / "beoordelen.jsonl").read_text(encoding="utf-8").splitlines())
        sel = M.Selectie.laden(pad)
        sel.split = "blind"
        sel.naam = "mini_dev"
        sel.opslaan(d / "blind.json")
        try:
            R.draai(d / "blind.json", "nep", "basis", d / "res", str(d / "data"), asr=nep_asr())
            raise AssertionError("blinde set gedraaid")
        except M.BlindeSetGeweigerd:
            pass
        print(f"OK   complete run: {len(sam)} varianten, toerekening, oordeel per stap uit 'zonder' + 'trap' "
              f"(dekking: {st['dekking']['oordeel_gemist']}), beoordelingsblad met audio, voorgelezen+spontaan samen geweigerd, "
              f"beoordelingsbestand zonder vinkje, blinde set geweigerd")
    finally:
        B.frame_probs = oud_vad
        shutil.rmtree(d)


def test_echt_tiny():
    """Rooktest met het echte faster-whisper tiny-model en de echte Silero-VAD, alleen als het model al lokaal staat."""
    from benchmark import run as R
    try:
        from faster_whisper.utils import download_model
        download_model("tiny", local_files_only=True)
    except Exception:
        print("OVERGESLAGEN echte rooktest: tiny-model staat niet lokaal (er wordt niets gedownload)")
        return
    try:
        from faster_whisper.vad import get_vad_model
        get_vad_model()(np.zeros(512 * 64, np.float32))
    except AssertionError:
        import faster_whisper
        print(f"OVERGESLAGEN echte rooktest: de lokale faster-whisper {faster_whisper.__version__} wil 2D-invoer voor "
              "Silero, de app (chunked_vad._silero_probs) geeft 1D. Versieverschil met de pod; zie het fase-0-rapport.")
        return
    wav = ROOT / "tests" / "e2e" / "scenarios" / "gehoor_tr_dienstweigeraar" / "employee.wav"
    if not wav.exists():
        print("OVERGESLAGEN echte rooktest: geen lokale testopname")
        return
    d = Path(tempfile.mkdtemp())
    try:
        with wave.open(str(wav)) as w:
            x = np.frombuffer(w.readframes(min(w.getnframes(), 60 * SR)), np.int16)
        schrijf_wav(d / "data" / "rook_dev" / "audio" / "o1.wav", x.astype(np.float32) / 32768)
        refs = {"u1": M.Referentie("rooktest zonder echte referentie")}
        sel = M.Selectie("rook_dev", "1", "dev", {"naam": "synthetisch, alleen rooktest"}, "v1",
                         [M.Opname("o1", "audio/o1.wav", M.sha256_bestand(d / "data" / "rook_dev" / "audio" / "o1.wav"), 60.0)],
                         [M.Uiting("u1", "o1", 0.0, 60.0, "s", "nl", "synthetisch", M.sha256_tekst(refs["u1"].tekst))])
        M.schrijf_lokaal(sel, refs, str(d / "data"))
        sel.opslaan(d / "rook.json")
        uit = R.draai(d / "rook.json", "tiny", "zonder", d / "res", str(d / "data"))
        sam = json.loads((uit / "samenvatting.json").read_text(encoding="utf-8"))
        run = json.loads((uit / "run.json").read_text(encoding="utf-8"))
        assert run["model"].get("sha256") and sam["L3"]["totaal"]["segmenten"] > 0
        print(f"OK   echte rooktest (tiny, CPU, 60 s synthetisch): {len(sam)} varianten, "
              f"L3 {sam['L3']['totaal']['rekentijd_s']} s rekentijd; model-hash vastgelegd")
    finally:
        shutil.rmtree(d)



def test_haal_open_sets():
    """Ophalen zonder netwerk: _haal kopieert lokale bestanden. Toetst grootte-grens, veilig uitpakken,
    herkomst en dat de selectie gemaakt wordt; plus de vaste deelverzameling."""
    import io
    import tarfile
    from benchmark import haal_open_sets as H
    d = Path(tempfile.mkdtemp())
    oud = (os.environ.get("TRIVIAS_BENCH_DATA"), H.SETS, H._haal)
    try:
        os.environ["TRIVIAS_BENCH_DATA"] = str(d / "data")
        H.SETS = d / "sets"
        bron = d / "bron"
        bron.mkdir()
        (bron / "test.tsv").write_text("".join(f"{i}\t{i}.wav\tZin {i}.\tzin {i}\tz\t16000\tMALE\n" for i in range(4)),
                                       encoding="utf-8")
        with tarfile.open(bron / "test.tar.gz", "w:gz") as t:
            for i in range(4):
                schrijf_wav(bron / f"{i}.wav", toon([(0.1, 0.8, 0.1)], 1))
                t.add(bron / f"{i}.wav", arcname=f"test/{i}.wav")
            kwaad = tarfile.TarInfo("../buiten.txt")
            kwaad.size = 3
            t.addfile(kwaad, io.BytesIO(b"xyz"))

        def nep_haal(url, doel, max_bytes, headers=None):
            src = bron / Path(url).name
            if src.stat().st_size > max_bytes:
                raise SystemExit("groter dan de grens")
            shutil.copy(src, doel)
            return {"url": url, "bytes": src.stat().st_size, "sha256": M.sha256_bestand(doel)}
        H._haal = nep_haal
        try:
            H.fleurs("nl", 1.0)
            raise AssertionError("archief met '..' uitgepakt")
        except tarfile.TarError:
            pass
        shutil.rmtree(d / "data" / "_bron")
        with tarfile.open(bron / "test.tar.gz", "w:gz") as t:
            for i in range(4):
                t.add(bron / f"{i}.wav", arcname=f"test/{i}.wav")
        try:
            H.fleurs("nl", 1e-9)
            raise AssertionError("grens genegeerd")
        except SystemExit:
            pass
        shutil.rmtree(d / "data" / "_bron")
        H.fleurs("nl", 1.0)
        sels = [M.Selectie.laden(p) for p in (d / "sets").glob("*.json")]
        assert sum(len(s.uitingen) for s in sels) == 4
        assert json.loads((d / "data" / "_bron" / "fleurs_nl" / "herkomst.json").read_text())["licentie"] == "CC BY 4.0"
        assert not (d / "data" / "_bron" / "fleurs_nl" / "test.tar.gz").exists()
        from benchmark import controleer_set as C
        import contextlib
        with contextlib.redirect_stdout(io.StringIO()):
            r = C.controleer(next((d / "sets").glob("*.json")))
        assert r["fouten"] == [] and r["soort"] == ["voorgelezen"], r
        try:
            H.fleurs("nl", 1.0)
            raise AssertionError("niet-lege bronmap overschreven")
        except SystemExit:
            pass
        tsv = d / "ss.tsv"
        tsv.write_text("client_id\taudio_file\ttranscription\tsplit\n" + "".join(
            f"c{i}\ta{i}.mp3\tt {i}\t{'test' if i % 2 else 'train'}\n" for i in range(20)), encoding="utf-8")
        a, b = H._deel(tsv, 5, "audio_file", "test"), H._deel(tsv, 5, "audio_file", "test")
        assert a.read_text() == b.read_text() and a.read_text().count("\ttest") == 5
        print("OK   ophalen (zonder netwerk): grootte-grens, '..' in archief geweigerd, herkomst, controle op de echte bestanden, niet-lege map "
              "niet overschreven, vaste deelverzameling uit de test-split")
    finally:
        if oud[0] is None:
            os.environ.pop("TRIVIAS_BENCH_DATA", None)
        else:
            os.environ["TRIVIAS_BENCH_DATA"] = oud[0]
        H.SETS, H._haal = oud[1], oud[2]

if __name__ == "__main__":
    ECHT = "echt" in sys.argv[1:]
    del sys.argv[1:]          # TriviasServer leest bij import de opdrachtregel
    test_selectie_hashes_en_blind()
    test_splitsing_zonder_gedeelde_sprekers()
    test_normalisatie()
    test_adapters()
    test_stappen_los_en_terug()
    test_scoring()
    test_complete_run()
    test_trouw_aan_server()
    test_haal_open_sets()
    if ECHT:
        test_echt_tiny()
