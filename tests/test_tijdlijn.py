"""Tijdlijn (F1 ontvangst + F2 rekenen): scenario's met een virtuele browser en ware klok.

Standalone: python tests/test_tijdlijn.py. Geen server, geen model, geen netwerk.
Per scenario wordt gecontroleerd:
- WAV: elk frame staat precies één keer op de plek die de tijdlijn aangeeft, byte-identiek;
  wat er niet staat, is door de browser zelf verloren (buffer vol / verversen); geen extra bytes;
- tijd: berekende sessietijd vs ware tijd, binnen de opgegeven onzekerheid (en <= 50 ms waar
  de klokken gemeten zijn);
- volgorde: voor willekeurige paren beurten nooit een verkeerde volgorde; 'onzeker' telt apart;
- onderbrekingen: soort en nauwkeurigheid zoals verwacht.
"""

from __future__ import annotations

import random
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tijdlijn_sim as SIM  # noqa: E402

TJ, OO, TL = SIM.TJ, SIM.OO, SIM.TL
S = 1000.0
MIN = 60 * S
UITSLAG = []


def controleer(w: SIM.Wereld, naam: str, max_fout_ms=50.0, verwacht=None, toets_tijd=True):
    tl = w.tijdlijn()
    wav = {ch: bytes(b) for ch, b in w.wav.items()}
    # --- WAV-integriteit
    gevonden_totaal = {ch: 0 for ch in w.kanalen}
    punten = []
    for ch, k in w.kanalen.items():
        o = w.ontvangst.get(ch) or w.ontv(ch)
        stukken = tl["kanalen"].get(ch, {}).get("stukken", [])
        for reeks_id, nr, T_cap, L in k.waarheid:
            rnr = o.reeksen[reeks_id]
            st = [s for s in stukken if s["reeks"] == rnr and s["nr_van"] <= nr < s["nr_tot"]]
            if not st:
                assert (reeks_id, nr) in k.verloren, f"{naam}/{ch}: frame {nr} ontbreekt maar is niet door de browser verloren"
                continue
            s = st[0]
            assert nr + L <= s["nr_tot"] or any(s2["reeks"] == rnr and s2["nr_van"] == s["nr_tot"] for s2 in stukken), \
                f"{naam}/{ch}: frame {nr} loopt over een stukgrens"
            wav_pos = int(round(s["kanaal_van_ms"] * 16)) + (nr - s["nr_van"])
            echt = wav[ch][wav_pos * 2:(wav_pos + L) * 2]
            verwacht_pcm = SIM.pcm_voor(k._zaden[reeks_id], nr, L)
            assert echt == verwacht_pcm, f"{naam}/{ch}: audio op kanaaltijd {wav_pos / 16:.1f} ms wijkt af"
            assert (reeks_id, nr) not in k.verloren, f"{naam}/{ch}: verloren frame staat toch in de WAV"
            gevonden_totaal[ch] += L
            punten.append((ch, T_cap, wav_pos / 16.0))
    for ch in w.kanalen:
        assert gevonden_totaal[ch] * 2 == len(wav.get(ch, b"")), \
            f"{naam}/{ch}: WAV heeft {len(wav.get(ch, b'')) // 2} samples, frames verklaren er {gevonden_totaal[ch]}"
    # --- tijd
    max_fout, max_onz = 0.0, 0.0
    T0 = min(p[1] for p in punten)
    est = []
    for ch, T_cap, kms in punten[::7]:
        s_ms, onz = TJ.kanaal_naar_sessie(tl, ch, kms)
        est.append((ch, T_cap, s_ms, onz))
        if not toets_tijd or s_ms is None:
            continue
        fout = abs(s_ms - (T_cap - T0))
        eerste = max(st["onzekerheid_ms"] or 0 for c in tl["kanalen"].values() for st in c["stukken"][:1])
        assert fout <= onz + eerste + 1.0, f"{naam}/{ch}: fout {fout:.1f} ms > onzekerheid {onz}+{eerste}"
        max_fout, max_onz = max(max_fout, fout), max(max_onz, onz)
    if max_fout_ms is not None and toets_tijd:
        assert max_fout <= max_fout_ms, f"{naam}: grootste tijdfout {max_fout:.1f} ms > {max_fout_ms}"
    # --- volgorde
    rnd = random.Random(5)
    fout_volg = onzeker = 0
    for _ in range(3000):
        a, b = rnd.choice(est), rnd.choice(est)
        if a[0] == b[0] or abs(a[1] - b[1]) < 300:
            continue
        v = TJ.volgorde((a[2], a[3]), (b[2], b[3]))
        if v == "onzeker":
            onzeker += 1
        elif (v == "voor") != (a[1] < b[1]):
            fout_volg += 1
    assert fout_volg == 0, f"{naam}: {fout_volg} paren in verkeerde volgorde"
    # --- onderbrekingen
    ob = {ch: [(o["soort"], o["nauwkeurigheid"]) for o in c["onderbrekingen"]] for ch, c in tl["kanalen"].items()}
    if verwacht is not None:
        for ch, lijst in verwacht.items():
            assert ob.get(ch) == lijst, f"{naam}/{ch}: onderbrekingen {ob.get(ch)} != {lijst}"
    UITSLAG.append((naam, max_fout, max_onz, onzeker, ob, tl["waarschuwingen"]))
    return tl


def wereld(**kw):
    d = Path(tempfile.mkdtemp())
    w = SIM.Wereld(d, **kw)
    w._map = d
    return w


def kanaal(w, ch, **kw):
    k = SIM.Kanaal(w, ch, **kw)
    k._zaden = {}
    oud = k.start

    def start(nieuwe_pagina=True):
        oud(nieuwe_pagina)
        k._zaden[k.reeks_id] = k.zaad
    k.start = start
    return k


def twee_kanalen(w, **kw):
    a, b = kanaal(w, "employee", **kw), kanaal(w, "interpreter", **kw)
    a.start()
    w.T += 37.0
    b.start(nieuwe_pagina=False) if False else b.start()
    return a, b


# ====================================================================== scenario's
def scenario_storing_zonder_verlies(duur_s):
    w = wereld()
    a, b = twee_kanalen(w)
    w.loop_tot(w.T + 60 * S)
    b.verbreek()
    w.loop_tot(w.T + duur_s * S)
    b.verbind()
    w.loop_tot(w.T + 60 * S)
    controleer(w, f"storing {duur_s:g} s, alles nagestuurd", verwacht={"employee": [], "interpreter": []})


def scenario_refresh(duur_s):
    w = wereld()
    a, b = twee_kanalen(w)
    w.loop_tot(w.T + 60 * S)
    b.verbreek()
    w.loop_tot(w.T + duur_s * S)
    b.neemt_op = False
    b.nieuwe_pagina()
    b.start()
    w.loop_tot(w.T + 60 * S)
    controleer(w, f"verversen na {duur_s:g} s storing", verwacht={"employee": [],
                                                                    "interpreter": [("ontbreekt", "berekend")]})


def scenario_buffer_vol():
    w = wereld()
    a, b = twee_kanalen(w)
    b.buffer_max = 10 * 16000
    w.loop_tot(w.T + 30 * S)
    b.verbreek()
    w.loop_tot(w.T + 30 * S)
    b.verbind()
    w.loop_tot(w.T + 30 * S)
    tl = controleer(w, "buffer vol (10 s buffer, 30 s storing)",
                    verwacht={"employee": [], "interpreter": [("ontbreekt", "exact")]})
    o = tl["kanalen"]["interpreter"]["onderbrekingen"][0]
    assert abs(o["duur_ms"] - 20000) <= 100, o


def scenario_meerdere_storingen():
    w = wereld()
    a, b = twee_kanalen(w)
    b.buffer_max = 5 * 16000
    for duur in (8, 12, 20):
        w.loop_tot(w.T + 20 * S)
        b.verbreek()
        w.loop_tot(w.T + duur * S)
        b.verbind()
    w.loop_tot(w.T + 20 * S)
    controleer(w, "drie storingen na elkaar (buffer 5 s)",
               verwacht={"employee": [], "interpreter": [("ontbreekt", "exact")] * 3})


def scenario_overlappende_storingen():
    w = wereld()
    a, b = twee_kanalen(w)
    c = kanaal(w, "foreign_tr")
    c.start()
    a.buffer_max = b.buffer_max = 6 * 16000
    w.loop_tot(w.T + 30 * S)
    a.verbreek()
    w.loop_tot(w.T + 10 * S)
    b.verbreek()
    w.loop_tot(w.T + 10 * S)
    a.verbind()
    w.loop_tot(w.T + 10 * S)
    b.neemt_op = False
    b.nieuwe_pagina()
    b.start()
    w.loop_tot(w.T + 30 * S)
    controleer(w, "overlappende storingen op twee kanalen",
               verwacht={"employee": [("ontbreekt", "exact")], "interpreter": [("ontbreekt", "berekend")],
                         "foreign_tr": []})


def scenario_serverherstart():
    w = wereld()
    a, b = twee_kanalen(w)
    w.loop_tot(w.T + 60 * S)
    w.server_herstart(verlies_ms=300)
    w.loop_tot(w.T + 15 * S)
    a.verbind()
    b.verbind()
    w.loop_tot(w.T + 60 * S)
    controleer(w, "serverherstart (300 ms WAV-staart niet weggeschreven)",
               verwacht={"employee": [], "interpreter": []})


def scenario_herstart_en_verversen():
    """Server én pagina tegelijk opnieuw: alleen de systeemklok verbindt de twee helften."""
    w = wereld()
    a, b = twee_kanalen(w)
    w.loop_tot(w.T + 60 * S)
    w.server_herstart()
    w.loop_tot(w.T + 20 * S)
    for k in (a, b):
        k.neemt_op = False
        k.nieuwe_pagina()
    a.start()
    b.start(nieuwe_pagina=True)
    w.loop_tot(w.T + 60 * S)
    tl = controleer(w, "serverherstart + verversen tegelijk", max_fout_ms=None,
                    verwacht={"employee": [("ontbreekt", "systeemklok")], "interpreter": [("ontbreekt", "systeemklok")]})
    assert all(s["onzekerheid_ms"] >= TJ.SYSTEEMKLOK_MS for s in tl["kanalen"]["employee"]["stukken"][1:])


def scenario_pauze_tijdens_storing():
    w = wereld()
    a, b = twee_kanalen(w)
    w.loop_tot(w.T + 30 * S)
    b.verbreek()
    w.loop_tot(w.T + 5 * S)
    for k in (a, b):
        k.pauze("start")
    w.loop_tot(w.T + 40 * S)
    for k in (a, b):
        k.pauze("eind")
    w.loop_tot(w.T + 5 * S)
    b.verbind()
    w.loop_tot(w.T + 30 * S)
    controleer(w, "pauze tijdens storing", verwacht={"employee": [("pauze", "berekend")],
                                                      "interpreter": [("pauze", "berekend")]})
    assert w.pauze_naden.get("interpreter") and w.pauze_naden.get("employee"), w.pauze_naden


def scenario_lange_pauze():
    w = wereld()
    a, b = twee_kanalen(w)
    w.loop_tot(w.T + 60 * S)
    for k in (a, b):
        k.pauze("start")
    w.loop_tot(w.T + 30 * MIN)
    for k in (a, b):
        k.pauze("eind")
    w.loop_tot(w.T + 60 * S)
    tl = controleer(w, "pauze van 30 min", verwacht={"employee": [("pauze", "berekend")],
                                                     "interpreter": [("pauze", "berekend")]})
    o = tl["kanalen"]["employee"]["onderbrekingen"][0]
    assert abs(o["duur_ms"] - 30 * MIN) < 150, o  # opname stopt/start op een framegrens (100 ms)


def scenario_laat_en_vroeg():
    w = wereld()
    a = kanaal(w, "employee")
    a.start()
    w.loop_tot(w.T + 120 * S)
    b = kanaal(w, "interpreter")
    b.start()
    w.loop_tot(w.T + 120 * S)
    b.stop("gebruiker")
    w.loop_tot(w.T + 60 * S)
    tl = controleer(w, "kanaal stapt later in en stopt eerder",
                    verwacht={"employee": [], "interpreter": [("nog_niet_gestart", "berekend"), ("gestopt", "berekend")]})
    o = tl["kanalen"]["interpreter"]["onderbrekingen"]
    assert abs(o[0]["duur_ms"] - 120 * S) < 50 and o[1]["reden"] == "gebruiker", o


def scenario_drift():
    w = wereld()
    a = kanaal(w, "employee", drift_ppm=+200, pagina_ppm=30, frame=8000)
    b = kanaal(w, "interpreter", drift_ppm=-200, pagina_ppm=30, frame=8000)
    a.start()
    b.start()
    w.loop_tot(w.T + 120 * MIN)
    controleer(w, "klokdrift +-200 ppm, 2 uur", verwacht={"employee": [], "interpreter": []})


def scenario_systeemklok_springt():
    w = wereld()
    a, b = twee_kanalen(w)
    w.loop_tot(w.T + 60 * S)
    w.d_utc += 3600 * S
    w.loop_tot(w.T + 30 * S)
    w.d_utc -= 2 * S
    w.loop_tot(w.T + 30 * S)
    tl = controleer(w, "systeemklok server springt +1 uur en -2 s", verwacht={"employee": [], "interpreter": []})
    assert any("systeemklok" in x for x in tl["waarschuwingen"]), tl["waarschuwingen"]


def scenario_onbekende_latentie():
    w = wereld()
    a, b = twee_kanalen(w, in_lat_bekend=False)
    w.loop_tot(w.T + 60 * S)
    tl = controleer(w, "invoerlatentie onbekend (marge telt mee)", max_fout_ms=None)
    assert all(s["onzekerheid_ms"] >= TJ.LATENTIE_MARGE_MS for c in tl["kanalen"].values() for s in c["stukken"])


def scenario_zonder_ankers():
    """Reeks zonder bruikbare ankers: tijd onbekend, nooit een verzonnen volgorde."""
    w = wereld()
    a, b = twee_kanalen(w)
    w.loop_tot(w.T + 30 * S)
    b.verbreek()
    w.loop_tot(w.T + 10 * S)
    b.neemt_op = False
    b.nieuwe_pagina()
    b.zonder_ankers = True
    b.start()
    w.loop_tot(w.T + 30 * S)
    tl = controleer(w, "nieuwe reeks zonder ankers", toets_tijd=False,
                    verwacht={"employee": [], "interpreter": [("ontbreekt", "onbekend")]})
    st = tl["kanalen"]["interpreter"]["stukken"][-1]
    assert st["sessie_van_ms"] is None and st["bron"] == "onbekend", st


def scenario_kleine_frames():
    """Zoals de echte browser: 43 samples per frame (128 bij 48 kHz), storing met nasturen."""
    w = wereld()
    a, b = twee_kanalen(w, frame=43)
    w.loop_tot(w.T + 10 * S)
    b.verbreek()
    w.loop_tot(w.T + 3 * S)
    b.verbind()
    w.loop_tot(w.T + 10 * S)
    controleer(w, "frames van 43 samples, storing 3 s", verwacht={"employee": [], "interpreter": []})


# ====================================================================== integriteit van frames
def _ontvangst():
    d = Path(tempfile.mkdtemp())
    TL.serverklok = lambda: {"s_mono_ms": 0.0, "s_utc_ms": 0.0, "server_id": "x"}
    o = OO.KanaalOntvangst("int-1", "employee", root=d)
    rnr, _ = o.registreer_reeks("reeks-a")
    return o, rnr, d


def _schrijf(o, acties, wav):
    for s, v in acties:
        if s == "audio" and len(v) > 1:
            wav.extend(v[1:])


def _regels(d, soort):
    return [r for r in TL.lees("int-1", d)[0] if r["t"] == soort]


def test_frames():
    P = lambda k, n, z=1: SIM.pcm_voor(z, k, n)  # noqa: E731
    # volledig dubbel
    o, r, d = _ontvangst()
    wav = bytearray()
    _schrijf(o, o.ontvang_frame(OO.maak_frame(1, r, 0, P(0, 100))), wav)
    _schrijf(o, o.ontvang_frame(OO.maak_frame(1, r, 0, P(0, 100))), wav)
    o.sluit()
    assert bytes(wav) == P(0, 100) and _regels(d, "dubbel")[0]["vergeleken"] == 100
    # gedeeltelijk overlappend
    _schrijf(o, o.ontvang_frame(OO.maak_frame(1, r, 50, P(50, 100))), wav)
    o.sluit()
    assert bytes(wav) == P(0, 150), "overlap: alleen het nieuwe deel"
    # zelfde positie, andere inhoud -> conflict apart, WAV ongewijzigd
    _schrijf(o, o.ontvang_frame(OO.maak_frame(1, r, 100, P(100, 50, z=9))), wav)
    o.sluit()
    assert bytes(wav) == P(0, 150)
    c = [a for a in _regels(d, "apart") if a["soort"] == "conflict"]
    assert c and c[0]["nr"] == 100 and c[0]["samples"] == 50 and c[0]["wav"] == 100
    apart = TL.apart_pad("int-1", "employee", d).read_bytes()
    assert apart[c[0]["apart_byte"]:c[0]["apart_byte"] + 100] == P(100, 50, z=9)
    # gat, daarna vertraagd frame dat in het gat valt -> apart 'laat', niet in de WAV
    acts = o.ontvang_frame(OO.maak_frame(1, r, 300, P(300, 100)))
    assert acts[0] == ("naad", 150 * 1000 // 16000), acts
    _schrijf(o, acts, wav)
    _schrijf(o, o.ontvang_frame(OO.maak_frame(1, r, 150, P(150, 100))), wav)
    o.sluit()
    assert bytes(wav) == P(0, 150) + P(300, 100)
    laat = [a for a in _regels(d, "apart") if a["soort"] == "laat"]
    assert laat and laat[0]["nr"] == 150 and laat[0]["samples"] == 100
    gat = [s for s in _regels(d, "stuk") if s.get("gat_samples")]
    assert gat and gat[0]["gat_samples"] == 150
    # frame dat half in het gat en half op geschreven audio valt
    _schrijf(o, o.ontvang_frame(OO.maak_frame(1, r, 280, P(280, 40))), wav)
    o.sluit()
    assert bytes(wav) == P(0, 150) + P(300, 100)
    # nieuwe reeks; daarna een frame van de vorige reeks -> apart 'oude_reeks'
    r2, volgend = o.registreer_reeks("reeks-b")
    assert (r2, volgend) == (2, 0) and o.registreer_reeks("reeks-a") == (1, 400)
    acts = o.ontvang_frame(OO.maak_frame(1, r2, 0, P(0, 80, z=2)))
    assert acts[0][0] == "naad"
    _schrijf(o, acts, wav)
    _schrijf(o, o.ontvang_frame(OO.maak_frame(1, r, 400, P(400, 60))), wav)
    o.sluit()
    assert bytes(wav) == P(0, 150) + P(300, 100) + P(0, 80, z=2)
    assert [a for a in _regels(d, "apart") if a["soort"] == "oude_reeks"][0]["nr"] == 400
    # onbekende reeks
    _schrijf(o, o.ontvang_frame(OO.maak_frame(1, 77, 0, P(0, 10))), wav)
    o.sluit()
    assert [a for a in _regels(d, "apart") if a["soort"] == "onbekende_reeks"]
    assert len(wav) == (150 + 100 + 80) * 2
    # stuurbericht gaat ongewijzigd door
    assert o.ontvang_frame(bytes([2])) == [("audio", bytes([2]))]
    UITSLAG.append(("frames: dubbel, overlap, conflict, laat, oude/onbekende reeks", 0, 0, 0, {}, []))


def test_crash_tussen_wav_en_logboek():
    P = lambda k, n: SIM.pcm_voor(1, k, n)  # noqa: E731
    o, r, d = _ontvangst()
    wav = bytearray()
    _schrijf(o, o.ontvang_frame(OO.maak_frame(1, r, 0, P(0, 100))), wav)
    # gat: logregel 'stuk' wordt geschreven (write-ahead) ... en dan crasht het proces
    # voordat de audio in de WAV staat.
    o.ontvang_frame(OO.maak_frame(1, r, 200, P(200, 100)))  # acties niet uitgevoerd = crash
    # afgebroken laatste logregel erbij
    with open(TL.log_pad("int-1", d), "ab") as f:
        f.write(b'{"v":1,"t":"anker","ch":"employee","nr":3')
    TL._gecontroleerd.clear()  # nieuw proces
    o2 = OO.KanaalOntvangst("int-1", "employee", wav_samples=len(wav) // 2, root=d)
    assert o2.waarschuwingen and "onleesbaar" in o2.waarschuwingen[0], o2.waarschuwingen
    herstel = _regels(d, "herstel")
    assert herstel and herstel[0]["vervallen_stukken"][0]["nr"] == 200, herstel
    assert o2.registreer_reeks("reeks-a") == (1, 100), "browser moet vanaf 100 nasturen"
    _schrijf(o2, o2.ontvang_frame(OO.maak_frame(1, r, 200, P(200, 100))), wav)
    o2.sluit()
    regels, w = TL.lees("int-1", d)
    tl = TJ.bereken(regels, {"employee": len(wav) // 2}, w)
    st = tl["kanalen"]["employee"]["stukken"]
    assert [(s["nr_van"], s["nr_tot"]) for s in st] == [(0, 100), (200, 300)], st
    assert any("onleesbaar" in x for x in tl["waarschuwingen"])
    # omgekeerd: WAV langer dan het logboek weet (audio na laatste stuk) = gewoon doorlopend
    o3 = OO.KanaalOntvangst("int-1", "employee", wav_samples=len(wav) // 2 + 50, root=d)
    assert o3.registreer_reeks("reeks-a") == (1, 350)
    UITSLAG.append(("crash tussen logboek en WAV, afgebroken logregel", 0, 0, 0, {}, []))


def test_herhaalbaar():
    w = wereld(zaad=3)
    twee_kanalen(w)
    w.loop_tot(w.T + 30 * S)
    a = w.tijdlijn()
    b = w.tijdlijn()
    assert a["tijdlijn_sha256"] == b["tijdlijn_sha256"] and a["versie"] == TJ.VERSIE
    UITSLAG.append(("zelfde logboek -> zelfde tijdlijnhash", 0, 0, 0, {}, []))


ALLE = [
    lambda: scenario_storing_zonder_verlies(2), lambda: scenario_storing_zonder_verlies(30),
    lambda: scenario_storing_zonder_verlies(300),
    lambda: scenario_refresh(2), lambda: scenario_refresh(30), lambda: scenario_refresh(300),
    scenario_buffer_vol, scenario_meerdere_storingen, scenario_overlappende_storingen,
    scenario_serverherstart, scenario_herstart_en_verversen, scenario_pauze_tijdens_storing,
    scenario_lange_pauze, scenario_laat_en_vroeg, scenario_drift, scenario_systeemklok_springt,
    scenario_onbekende_latentie, scenario_zonder_ankers, scenario_kleine_frames,
    test_frames, test_crash_tussen_wav_en_logboek, test_herhaalbaar,
]

if __name__ == "__main__":
    # Optioneel deel i/n (bv. "1/3"), om de scenario's verdeeld over processen tegelijk te draaien.
    deel = sys.argv[1] if len(sys.argv) > 1 else "1/1"
    i, n = (int(x) for x in deel.split("/"))
    fouten = 0
    for f in ALLE[i - 1::n]:
        try:
            f()
        except AssertionError as e:
            fouten += 1
            print("FOUT", e)
    for naam, fout, onz, onzeker, ob, w in UITSLAG:
        print(f"OK   {naam:58s} max.fout {fout:6.1f} ms  max.onz {onz:7.1f} ms  onzeker {onzeker:4d}")
    print("\n%d fout(en)" % fouten)
    sys.exit(1 if fouten else 0)
