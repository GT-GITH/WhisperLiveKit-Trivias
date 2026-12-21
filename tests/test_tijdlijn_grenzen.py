"""Grenzen bij het omzetten kanaaltijd <-> sessietijd (F3, aandachtspunt 1).

Standalone: python tests/test_tijdlijn_grenzen.py. Geen server, geen model.

Op een naad is kanaaltijd T zowel het einde van het stuk ervoor als het begin van het stuk
erna. Een segment dat op T EINDIGT hoort vóór de onderbreking, een segment dat op T BEGINT
erna. Getoetst met een vaste tijdlijn (het voorbeeld uit de opdracht: 30 s storing op
kanaaltijd 10.000 ms) en met de simulator bij storing (exact verlies), pauze en reekswissel.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_tijdlijn as T  # noqa: E402  (scenario-hulpjes en de simulator)

TJ = T.TJ
S = T.S


def vaste_tijdlijn():
    return {"kanalen": {"a": {
        "stukken": [
            {"kanaal_van_ms": 0.0, "kanaal_tot_ms": 10000.0, "sessie_van_ms": 0.0, "sessie_tot_ms": 10000.0,
             "onzekerheid_ms": 10.0, "bron": "gemeten", "reeks": 1},
            {"kanaal_van_ms": 10000.0, "kanaal_tot_ms": 20000.0, "sessie_van_ms": 40000.0, "sessie_tot_ms": 50000.0,
             "onzekerheid_ms": 12.0, "bron": "gemeten", "reeks": 1},
        ],
        "onderbrekingen": [{"soort": "ontbreekt", "nauwkeurigheid": "exact", "kanaal_ms": 10000.0,
                            "sessie_van_ms": 10000.0, "sessie_tot_ms": 40000.0, "duur_ms": 30000.0}],
    }}}


def test_voorbeeld_opdracht():
    tl = vaste_tijdlijn()
    k2s = TJ.kanaal_naar_sessie
    assert k2s(tl, "a", 9999) == (9999.0, 10.0)
    assert k2s(tl, "a", 10000) == (40000.0, 12.0)                  # eerste sample na de onderbreking
    assert k2s(tl, "a", 10000, grens="eind") == (10000.0, 10.0)    # segment dat op de naad eindigt
    assert k2s(tl, "a", 10001, grens="eind")[0] == 40001.0
    assert k2s(tl, "a", 0, grens="eind")[0] == 0.0                 # begin van de opname
    assert k2s(tl, "a", 20000)[0] == 50000.0 and k2s(tl, "a", 20000, grens="eind")[0] == 50000.0
    assert k2s(tl, "a", 20001) == (None, None)                     # buiten de WAV
    try:
        k2s(tl, "a", 5, grens="midden")
        raise AssertionError("onbekende grens geaccepteerd")
    except ValueError:
        pass
    iv = TJ.kanaal_interval_naar_sessie
    r = iv(tl, "a", 5000, 10000)
    assert (r["sessie_van_ms"], r["sessie_tot_ms"], r["over_onderbreking"]) == (5000.0, 10000.0, []), r
    r = iv(tl, "a", 10000, 12000)
    assert (r["sessie_van_ms"], r["sessie_tot_ms"], r["over_onderbreking"]) == (40000.0, 42000.0, []), r
    r = iv(tl, "a", 9000, 11000)          # over de naad: nooit gladgestreken
    assert (r["sessie_van_ms"], r["sessie_tot_ms"], r["over_onderbreking"]) == (9000.0, 41000.0, ["ontbreekt"]), r
    r = iv(tl, "a", 10000, 10000)         # markering op de naad = punt: hoort erna
    assert r["sessie_van_ms"] == 40000.0 == r["sessie_tot_ms"], r
    s2k = TJ.sessie_naar_kanaal
    assert s2k(tl, "a", 9999.0) == {"kanaal_ms": 9999.0}
    assert s2k(tl, "a", 10000.0) == {"onderbreking": "ontbreekt"}
    assert s2k(tl, "a", 10000.0, grens="eind") == {"kanaal_ms": 10000.0}
    assert s2k(tl, "a", 25000.0) == {"onderbreking": "ontbreekt"}
    assert s2k(tl, "a", 40000.0) == {"kanaal_ms": 10000.0}
    assert s2k(tl, "a", 60000.0) == {"onderbreking": "buiten"}
    stukken = TJ.sessie_interval_naar_kanaal(tl, "a", 5000, 45000)
    assert [(p["kanaal_van_ms"], p["kanaal_tot_ms"]) for p in stukken] == [(5000.0, 10000.0), (10000.0, 15000.0)], stukken
    vak = TJ.tijdas(tl, "a")["vakken"]
    assert [(v["soort"], v["sessie_van_ms"], v["sessie_tot_ms"]) for v in vak] == [
        ("opgenomen", 0.0, 10000.0), ("ontbreekt", 10000.0, 40000.0), ("opgenomen", 40000.0, 50000.0)], vak
    print("OK   voorbeeld uit de opdracht (30 s storing op 10.000 ms)")


def _controleer_naden(tl, naam):
    """Voor elke naad op elk kanaal: einde-grens = einde stuk ervoor, begin-grens = begin
    stuk erna; een segment dat op de naad eindigt ligt in sessietijd vóór de onderbreking."""
    getoetst = 0
    for ch, kan in tl["kanalen"].items():
        st = kan["stukken"]
        for p, q in zip(st[:-1], st[1:]):
            naad = q["kanaal_van_ms"]
            assert p["kanaal_tot_ms"] == naad, (naam, ch, p, q)
            if p["sessie_tot_ms"] is None or q["sessie_van_ms"] is None:
                continue
            eind, _ = TJ.kanaal_naar_sessie(tl, ch, naad, grens="eind")
            begin, _ = TJ.kanaal_naar_sessie(tl, ch, naad, grens="begin")
            assert eind == round(p["sessie_tot_ms"], 1), (naam, ch, eind, p["sessie_tot_ms"])
            assert begin == round(q["sessie_van_ms"], 1), (naam, ch, begin, q["sessie_van_ms"])
            seg_voor = TJ.kanaal_interval_naar_sessie(tl, ch, naad - 2000, naad)
            seg_na = TJ.kanaal_interval_naar_sessie(tl, ch, naad, naad + 1000)
            assert seg_voor["over_onderbreking"] == [] and seg_na["over_onderbreking"] == []
            assert seg_voor["sessie_tot_ms"] <= seg_na["sessie_van_ms"], (naam, ch, seg_voor, seg_na)
            over = TJ.kanaal_interval_naar_sessie(tl, ch, naad - 500, naad + 500)
            assert over["over_onderbreking"], (naam, ch, "segment over de naad niet gemeld", over)
            getoetst += 1
    assert getoetst, f"{naam}: geen naad getoetst"
    return getoetst


def test_storing_exact():
    w = T.wereld()
    a, b = T.twee_kanalen(w)
    b.buffer_max = 10 * 16000
    w.loop_tot(w.T + 30 * S)
    b.verbreek()
    w.loop_tot(w.T + 30 * S)
    b.verbind()
    w.loop_tot(w.T + 30 * S)
    tl = w.tijdlijn()
    assert tl["kanalen"]["interpreter"]["onderbrekingen"][0]["soort"] == "ontbreekt"
    print(f"OK   storing (exact verlies): {_controleer_naden(tl, 'storing')} naad")


def test_pauze():
    w = T.wereld()
    a, b = T.twee_kanalen(w)
    w.loop_tot(w.T + 30 * S)
    for k in (a, b):
        k.pauze("start")
    w.loop_tot(w.T + 40 * S)
    for k in (a, b):
        k.pauze("eind")
    w.loop_tot(w.T + 30 * S)
    tl = w.tijdlijn()
    assert {o["soort"] for c in tl["kanalen"].values() for o in c["onderbrekingen"]} == {"pauze"}
    print(f"OK   pauze: {_controleer_naden(tl, 'pauze')} naden")


def test_reekswissel():
    w = T.wereld()
    a, b = T.twee_kanalen(w)
    w.loop_tot(w.T + 30 * S)
    b.verbreek()
    w.loop_tot(w.T + 30 * S)
    b.neemt_op = False
    b.nieuwe_pagina()
    b.start()
    w.loop_tot(w.T + 30 * S)
    tl = w.tijdlijn()
    o = tl["kanalen"]["interpreter"]["onderbrekingen"][0]
    assert o["soort"] == "ontbreekt" and o.get("reeks_wissel"), o
    print(f"OK   reekswissel (pagina ververst): {_controleer_naden(tl, 'reekswissel')} naad")


def test_tijdas_sluitend():
    """De tijdas van een kanaal heeft geen gaten en geen overlap (binnen de onzekerheid)."""
    w = T.wereld()
    a, b = T.twee_kanalen(w)
    w.loop_tot(w.T + 20 * S)
    for k in (a, b):
        k.pauze("start")
    w.loop_tot(w.T + 10 * S)
    for k in (a, b):
        k.pauze("eind")
    w.loop_tot(w.T + 20 * S)
    b.verbreek()
    w.loop_tot(w.T + 20 * S)
    b.neemt_op = False
    b.nieuwe_pagina()
    b.start()
    w.loop_tot(w.T + 20 * S)
    tl = w.tijdlijn()
    for ch in tl["kanalen"]:
        v = TJ.tijdas(tl, ch)["vakken"]
        for x, y in zip(v[:-1], v[1:]):
            assert abs(x["sessie_tot_ms"] - y["sessie_van_ms"]) <= 0.2, (ch, x, y)
    print("OK   tijdas zonder gaten of overlap (pauze + storing + verversen)")


if __name__ == "__main__":
    test_voorbeeld_opdracht()
    test_storing_exact()
    test_pauze()
    test_reekswissel()
    test_tijdas_sluitend()
