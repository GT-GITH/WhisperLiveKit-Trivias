"""Tests virtuele gehoorkamer (G1). Synthetisch: geen corpus, geen ASR, geen GPU.

Draaien: python tests/test_gehoorkamer.py  (fysieke modus alleen als pyroomacoustics geïnstalleerd is)
Controleert: A1 determinisme, A2 superpositie, A5 zuiverheid van de selectie + bruikbaarheidsrapport,
A6 synthetische gevallen exact (orakelmasker, O1, parametrisch lek), dynamiek, voorvallen, toewijzing,
betekenisfouten, en dat gehoorkamer/ het pakket whisperlivekit niet importeert.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gehoorkamer import antilek, meten  # noqa: E402
from gehoorkamer.bron import Gesprek, Interval, selecteer, bruikbaarheid_totaal  # noqa: E402
from gehoorkamer.scenario import Scenario, Spreker, Microfoon, Ruis, Wijziging, Voorval, standaardopstelling  # noqa: E402
from gehoorkamer.simuleer import render, int16, vensters  # noqa: E402

SR = 16000


def _toon(f, dur, sr=SR, amp=0.3):
    t = np.arange(int(dur * sr)) / sr
    return amp * np.sin(2 * np.pi * f * t)


def _gesprek(categorie="zuiver_volgens_annotatie"):
    """Gemengde opname, 12 s: A 0.5-3.0, B 3.5-6.0, overlap A/B 7.0-8.5 en 8.0-9.0, onbekend 10.3-10.6,
    A onverstaanbaar 10.8-11.5, B kort antwoord 'ja' 9.6-9.95."""
    mix = np.zeros(12 * SR)
    for f, a, b in ((300, .5, 3.0), (500, 3.5, 6.0), (300, 7.0, 8.5), (500, 8.0, 9.0), (500, 9.6, 9.95)):
        mix[int(a * SR):int(a * SR) + int((b - a) * SR)] += _toon(f, b - a)
    iv = [Interval("A", .5, 3.0, "ik heb dat niet gezien", [(.5, 1.0, "ik"), (1.0, 1.6, "heb"), (1.6, 2.0, "dat"),
                                                             (2.0, 2.4, "niet"), (2.4, 3.0, "gezien")]),
          Interval("B", 3.5, 6.0, "waar was u op 12 maart", None),
          Interval("A", 7.0, 8.5, "toen kwam Ahmed binnen", None),
          Interval("B", 8.0, 9.0, "wacht even", None),
          Interval("B", 9.6, 9.95, "ja", None),
          Interval("onbekend", 10.3, 10.6, "hm", None),
          Interval("A", 10.8, 11.5, "xxx", None)]
    return Gesprek("t1", "nl", "spontaan", categorie, {"*": "mix.wav"}, iv, 12.0), {"mix.wav": mix}


def test_selectie_en_bruikbaarheid():
    g, _ = _gesprek()
    s = selecteer(g, met_hash=False)
    ids = [(f.spreker, f.begin_s) for f in s.fragmenten]
    assert ids == [("A", .5), ("B", 3.5), ("B", 9.6)], ids
    redenen = s.bruikbaarheid["redenen"]
    assert redenen["overlap"]["aantal"] == 2 and redenen["onverstaanbaar"]["aantal"] == 1, redenen
    zones = [(z.reden, z.begin_s, z.eind_s) for z in s.verwijderd]
    assert ("verwijderde_overlap", 7.0, 9.0) in zones and ("onverstaanbaar", 10.8, 11.5) in zones, zones
    assert 0 < s.bruikbaarheid["bruikbaar_aandeel_tijd"] < 1
    assert s.fragmenten[0].tekst == "ik heb dat niet gezien"           # R ongewijzigd
    tot = bruikbaarheid_totaal([s, s])
    assert tot["gesprekken"] == 2 and tot["redenen"]["bruikbaar"]["aantal"] == 6
    # eigen kanaal: echte overlap blijft
    g2, _ = _gesprek("eigen_kanaal")
    assert len(selecteer(g2, met_hash=False).fragmenten) == 5
    try:
        Gesprek("x", "nl", "s", "gescheiden_door_model", {}, [], 1.0)
        raise AssertionError("scheidingsmodel als bron had geweigerd moeten worden")
    except ValueError:
        pass


def _param_scenario(gain=-20.0, vertr=3.0, **kw):
    sc = Scenario("p", 7, "parametrisch",
                  sprekers={"A": Spreker([0, 0, 0]), "B": Spreker([1, 0, 0])},
                  microfoons={"mA": Microfoon("A", [0, 0, 0], eigenruis_db=-200),
                              "mB": Microfoon("B", [1, 0, 0], eigenruis_db=-200)},
                  parametrisch={"A->mB": {"gain_db": gain, "vertraging_ms": vertr},
                                "B->mA": {"gain_db": gain, "vertraging_ms": vertr}},
                  ruis=[Ruis("wit", 200.0)], **kw)
    return sc


def test_superpositie_en_determinisme():
    g, audio = _gesprek()
    s = selecteer(g, met_hash=False)
    sc = _param_scenario()
    r1, r2 = render(s, sc, audio.__getitem__), render(s, sc, audio.__getitem__)
    assert r1.sha256 == r2.sha256                                      # A1
    for m in r1.mics:
        som = r1.eigen[m] + sum(r1.lek[m].values()) + r1.ruis[m]
        assert np.max(np.abs(int16(som).astype(int) - int16(r1.mengsel[m]).astype(int))) <= 1   # A2
    # parametrisch lek exact: B op mA = -20 dB en 3 ms later
    lek = r1.lek["mA"]["B"]
    eigen_b = r1.eigen["mB"]
    d = int(0.003 * SR)
    assert np.allclose(lek[d:], eigen_b[:-d] * 10 ** (-20 / 20), atol=1e-6)
    sc2 = _param_scenario()
    sc2.zaad = 8
    sc2.ruis = [Ruis("wit", 20.0)]
    assert render(s, sc2, audio.__getitem__).sha256 != r1.sha256


def test_orakel_O1_L1():
    g, audio = _gesprek()
    s = selecteer(g, met_hash=False)
    r = render(s, _param_scenario(), audio.__getitem__)
    orakel = {m: r.actief[r.eigenaar[m]] | False for m in r.mics}
    res = meten.signaal(r, orakel, "L1")
    for m in r.mics:
        assert res[m]["eigen_verwijderd"] < 1e-6, res[m]
        assert res[m]["lek_onderdrukt_eigen_stil"] > 0.999, res[m]
        assert res[m]["eigen_fragmenten_aangetast"] == 0
    alles_weg = {m: np.zeros(len(r.mengsel[m]), bool) for m in r.mics}
    o1 = meten.signaal(r, alles_weg, "O1")
    assert all(o1[m]["eigen_verwijderd"] > 0.999 and "lek_onderdrukt" not in o1[m] for m in r.mics)
    assert o1["mB"]["korte_antwoorden_aangetast"] == 1                # 'ja' van B
    geen = antilek.Geen().maskers(r.conditie("O"), SR)
    assert meten.signaal(r, geen, "O1")["mA"]["eigen_verwijderd"] == 0
    assert np.allclose(r.conditie("O")["mA"], r.eigen["mA"] + r.ruis["mA"])


def test_dynamiek_en_voorvallen():
    w = vensters([0, 2, 5, 8], 8 * SR, SR, 50)
    assert len(w) == 3 and np.allclose(sum(w), 1.0)
    g, audio = _gesprek()
    s = selecteer(g, met_hash=False)
    sc = _param_scenario(wijzigingen=[Wijziging(3.0, "sprekers.B.niveau_db", -12.0),
                                      Wijziging(6.5, "parametrisch.B->mA.gain_db", -6.0)])
    r = render(s, sc, audio.__getitem__)
    e = r.eigen["mB"]
    rms = lambda a, b: float(np.sqrt(np.mean(e[int(a * SR):int(b * SR)] ** 2)))
    assert abs(20 * np.log10(rms(4, 5.5) / (0.3 / np.sqrt(2) * r.schaal)) + 12) < 0.1
    l = r.lek["mA"]["B"]
    assert abs(20 * np.log10(np.sqrt(np.mean(l[int(9.65 * SR):int(9.9 * SR)] ** 2)) /
                             np.sqrt(np.mean(e[int(9.65 * SR):int(9.9 * SR)] ** 2))) + 6) < 0.1
    # voorvallen
    ja = [f for f in s.fragmenten if f.tekst == "ja"][0]
    eerste = s.fragmenten[0]
    sc.voorvallen = [Voorval("kort_antwoord", ja.id, tijd_s=1.2), Voorval("onderbreking", s.fragmenten[1].id, eerder_ms=800)]
    r2 = render(s, sc, audio.__getitem__)
    ins = [f for f in r2.fragmenten if f.ingevoegd and f.ingevoegd.startswith("kort")]
    assert len(ins) == 1 and ins[0].begin_s == 1.2 and ins[0].tekst == "ja"
    ond = [f for f in r2.fragmenten if f.ingevoegd and f.ingevoegd.startswith("onderbreking")][0]
    assert ond.begin_s == 2.7 and ond.begin_s < eerste.eind_s
    assert r2.actief["B"][int(1.3 * SR)]


def test_toewijzing_en_betekenis():
    g, audio = _gesprek()
    s = selecteer(g, met_hash=False)
    r = render(s, _param_scenario(), audio.__getitem__)
    hyp = {"mA": [{"start": .5, "end": 3.0, "text": "ik heb dat gezien"},
                  {"start": 3.5, "end": 6.0, "text": "waar was u op 12 maart"}],
           "mB": [{"start": 3.5, "end": 6.0, "text": "waar was u op 13 maart"}]}
    t = meten.toewijzing(r, hyp, "nl")
    assert t["mA"]["ander"] == 6 and t["mA"]["eigen"] == 4 and t["mB"]["ander"] == 0, t
    b = meten.betekenis(r, hyp, "nl")
    assert b["mA"]["ontkenning"] == {"in_referentie": 1, "fout": 1}, b["mA"]
    assert b["mB"]["getal"]["fout"] == 1 and b["mB"]["kort_antwoord"]["fout"] == 1, b["mB"]


def test_standaardopstelling_en_scenario_json(tmp=Path(__file__).parent):
    sc = standaardopstelling("std")
    assert set(sc.sprekers) == {"medewerker", "aanvrager", "tolk"} and len(sc.microfoons) == 3
    p = np.array([s.positie for s in sc.sprekers.values()])
    d = np.linalg.norm(p[0] - p[1])
    assert abs(d - 1.2) < 0.01, d
    import json, tempfile, os
    fd, pad = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    sc.wijzigingen = [Wijziging(5.0, "kamer.rt60_s", 0.8)]
    sc.opslaan(pad)
    terug = Scenario.laden(pad)
    os.remove(pad)
    assert terug.sha256() == sc.sha256() and terug.toestand_op(6).kamer["rt60_s"] == 0.8


def test_fysiek():
    try:
        import pyroomacoustics  # noqa: F401
    except ImportError:
        print("  (overgeslagen: pyroomacoustics niet geïnstalleerd)")
        return
    sc = standaardopstelling("std", rollen=("A", "B", "C"))
    sc.ruis = [Ruis("roze", 40.0)]
    g, audio = _gesprek()
    s = selecteer(g, met_hash=False)
    r = render(s, sc, audio.__getitem__)
    e, l = r.eigen["mic_A"], r.lek["mic_A"]["B"]
    a, b = int(4 * SR), int(5.5 * SR)
    lekdb = 20 * np.log10(np.sqrt(np.mean(l[a:b] ** 2)) / np.sqrt(np.mean(r.eigen["mic_B"][a:b] ** 2)))
    assert -40 < lekdb < -5, lekdb                                     # plausibel bij 1,2 m / 5 cm
    for m in r.mics:
        som = r.eigen[m] + sum(r.lek[m].values()) + r.ruis[m]
        assert np.max(np.abs(int16(som).astype(int) - int16(r.mengsel[m]).astype(int))) <= 1
    assert render(s, sc, audio.__getitem__).sha256 == r.sha256
    print(f"  fysiek: lek B->mic_A {lekdb:.1f} dB")


def test_los_van_app():
    for p in (ROOT / "gehoorkamer").glob("*.py"):
        tekst = p.read_text(encoding="utf-8")
        assert "import whisperlivekit" not in tekst and "from whisperlivekit" not in tekst, p
    assert "whisperlivekit" not in sys.modules or "whisperlivekit.audio_processor" not in sys.modules


def test_trivias_lekmodel_laadbaar():
    try:
        m = antilek.TriviasLekmodel()
    except ImportError as e:
        print(f"  (overgeslagen: {e})")
        return
    g, audio = _gesprek()
    r = render(selecteer(g, met_hash=False), _param_scenario(), audio.__getitem__)
    mk = m.maskers(r.conditie("L1"), SR)
    res = meten.signaal(r, mk, "L1")
    assert "whisperlivekit" not in sys.modules
    print(f"  leak_model {m.versie}: lek weg (eigen stil) mA {res['mA']['lek_onderdrukt_eigen_stil']:.2f}, "
          f"eigen weg {res['mA']['eigen_verwijderd']:.3f}")


def test_export_naar_benchmark():
    import tempfile
    from benchmark.manifest import Selectie as BS, laad_referenties, controleer_audio
    from gehoorkamer.naar_benchmark import exporteer
    g, audio = _gesprek()
    s = selecteer(g, met_hash=False)
    sc = _param_scenario()
    r = render(s, sc, audio.__getitem__)
    with tempfile.TemporaryDirectory() as d:
        paden = exporteer(r, s, sc, "gk_test", data=d, sets_map=Path(d) / "sets")
        assert [p.name for p in paden] == ["gk_test_O.json", "gk_test_L.json"]
        for p in paden:
            b = BS.laden(p)
            refs = laad_referenties(b, d)
            wavs = controleer_audio(b, d)
            assert {o.groep for o in b.opnames} == {f"p_{p.stem[-1]}"} and {o.kanaal for o in b.opnames} == {"mA", "mB"}
            assert all(o.negeer == [[7.0, 9.0], [10.8, 11.5]] for o in b.opnames), b.opnames[0].negeer
            mA = [u for u in b.uitingen if u.opname.endswith("mA")]
            assert [refs[u.id].tekst for u in mA] == ["ik heb dat niet gezien"]
            assert (Path(d) / b.naam / "p" / "waarheid.json").exists() and len(wavs) == 2
        # O bevat geen lek, L wel
        from benchmark.run import lees_wav
        o = lees_wav(Path(d) / "gk_test_O" / "p" / "mA.wav")
        l = lees_wav(Path(d) / "gk_test_L" / "p" / "mA.wav")
        b_deel = slice(int(4 * SR), int(5.5 * SR))
        assert np.abs(o[b_deel]).max() < 1e-3 < np.abs(l[b_deel]).max()


def test_microfoonkarakteristiek():
    g, audio = _gesprek()
    audio = {"mix.wav": audio["mix.wav"] + np.concatenate([_toon(50, 12.0, amp=0.1)])}
    s = selecteer(g, met_hash=False)
    vlak, hp = _param_scenario(), _param_scenario()
    vlak.microfoons["mA"].hoogdoorlaat_hz = None
    hp.microfoons["mA"].hoogdoorlaat_hz = 200.0
    a, b = int(1 * SR), int(2.5 * SR)
    spec = lambda x, f: abs(np.fft.rfft(x[a:b])[int(f * (b - a) / SR)])
    rv, rh = render(s, vlak, audio.__getitem__), render(s, hp, audio.__getitem__)
    assert spec(rh.eigen["mA"], 50) / spec(rv.eigen["mA"], 50) < 0.1        # 50 Hz sterk gedempt
    assert spec(rh.eigen["mA"], 300) / spec(rv.eigen["mA"], 300) > 0.6
    for m in rh.mics:
        som = rh.eigen[m] + sum(rh.lek[m].values()) + rh.ruis[m]
        assert np.max(np.abs(int16(som).astype(int) - int16(rh.mengsel[m]).astype(int))) <= 1


def test_ijking_bekend_lek():
    from gehoorkamer import ijking
    rng = np.random.default_rng(1)
    n = 40 * SR
    a, b = np.zeros(n), np.zeros(n)
    wa, wb = [], []
    for k in range(8):                                  # om en om 2 s praten, 0,5 s stilte ertussen
        s = 1.0 + k * 4.5
        a[int(s * SR):int((s + 2) * SR)] = rng.standard_normal(2 * SR) * 0.1
        wa.append((s, s + 2, "x"))
        t = s + 2.5
        b[int(t * SR):int((t + 1.5) * SR)] = rng.standard_normal(int(1.5 * SR)) * 0.1
        wb.append((t, t + 1.5, "y"))
    d = int(0.003 * SR)
    ruis = lambda: rng.standard_normal(n) * 1e-4
    mic_a = a + np.concatenate([np.zeros(d), b[:-d]]) * 0.1 + ruis()      # B lekt -20 dB, 3 ms later op mic A
    mic_b = b + np.concatenate([np.zeros(d), a[:-d]]) * 0.1 + ruis()
    r = ijking.overspraak({"A": mic_a, "B": mic_b}, {"A": wa, "B": wb})
    for paar in ("B->A", "A->B"):
        p_ = r["paren"][paar]
        assert abs(p_["mediaan"] + 20) < 0.5, p_
        assert abs(p_["vertraging_ms"]["mediaan"] - 3.0) < 0.2, p_["vertraging_ms"]
    # orakelmasker: lek weg, eigen blijft
    m = {k: ijking.activiteit(w, n // ijking.HOP).repeat(ijking.HOP) for k, w in (("A", wa), ("B", wb))}
    e = ijking.antilek_echt({"A": mic_a, "B": mic_b}, {"A": wa, "B": wb}, m)
    assert e["A"]["eigen_alles"]["weg"] == 0 and e["A"]["lek_1_ander"]["weg"] == 1.0, e["A"]


if __name__ == "__main__":
    fout = 0
    for naam, f in list(globals().items()):
        if naam.startswith("test_") and callable(f):
            try:
                f()
                print("OK  ", naam)
            except Exception as e:  # noqa: BLE001
                fout += 1
                import traceback
                traceback.print_exc()
                print("FOUT", naam, e)
    sys.exit(1 if fout else 0)
