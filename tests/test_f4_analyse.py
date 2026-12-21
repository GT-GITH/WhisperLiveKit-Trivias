"""F4-analyse (scripts/tijdlijn_f4/analyse.py) tegen de simulator met bekende waarheid.

python tests/test_f4_analyse.py

De gesimuleerde microfoons 'horen' de klikken van scripts/tijdlijn_f4/klikgenerator.py op hun ware
UTC-tijd. Verloop: twee kanalen; tolk: storing + pagina ververst (audio ontbreekt, gemarkeerd); pauze
voor beide; daarna verschuift de inhoud van de tolk 10 ms (zoals de buffer van de browser die een blok
laat vallen, onzichtbaar voor de tijdlijn). De analyse moet: absolute fout ≈ 0, geen 'niet gevonden'
klikken buiten de onderbrekingen, en precies die ene sprong van 10 ms vinden.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import wave
from pathlib import Path

import numpy as np

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))
import test_tijdlijn as T  # noqa: E402

SIM = T.SIM
S = 1000.0
SR = 16000


def _laad(naam):
    spec = importlib.util.spec_from_file_location(naam, HIER.parent / "scripts" / "tijdlijn_f4" / f"{naam}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


KG, AN = _laad("klikgenerator"), _laad("analyse")


def test_analyse_tegen_simulator():
    w = T.wereld()
    begin_utc = w.T + w.d_utc + 2000
    sch, t = [], begin_utc
    for d in KG.intervallen(200):
        sch.append(t)
        t += d * 1000
    sch = np.array(sch)
    klik = KG.klik(SR)                       # 5 ms, als op 16 kHz opgenomen
    huidig = [None]
    orig = SIM.Kanaal.neem_frame_op

    def neem(self):
        huidig[0] = self
        return orig(self)
    SIM.Kanaal.neem_frame_op = neem

    def pcm(_zaad, k, n):
        kn = huidig[0]
        t0 = kn.T_opname(k) + w.d_utc
        utc = t0 + np.arange(n) * 1000.0 / SR * (1 + kn.eps) + getattr(kn, "_verschuif", 0.0)
        x = np.zeros(n, dtype=np.float32)
        i = np.searchsorted(sch, utc[0] - 6)
        while i < len(sch) and sch[i] <= utc[-1]:
            idx = np.round((utc - sch[i]) * SR / 1000).astype(int)
            ok = (idx >= 0) & (idx < len(klik))
            x[ok] += klik[idx[ok]]
            i += 1
        return (x * 32767).astype("<i2").tobytes()
    SIM.pcm_voor = pcm
    try:
        a, b = T.kanaal(w, "employee"), T.kanaal(w, "interpreter")
        a.start()
        w.T += 37.0
        b.start()
        w.loop_tot(w.T + 30 * S)
        b.verbreek()
        w.loop_tot(w.T + 15 * S)
        b.neemt_op = False
        b.nieuwe_pagina()
        b.start()
        w.loop_tot(w.T + 10 * S)
        for k in (a, b):
            k.pauze("start")
        w.loop_tot(w.T + 20 * S)
        for k in (a, b):
            k.pauze("eind")
        w.loop_tot(w.T + 10 * S)
        b._verschuif = 10.0                  # buffer van de browser laat 10 ms vallen
        w.loop_tot(w.T + 15 * S)
        for k in (a, b):
            k.stop("stop")
        w.loop_tot(w.T + 1 * S)
    finally:
        SIM.Kanaal.neem_frame_op = orig
    root = w._map
    sid = w.sid
    for ch in w.kanalen:
        with wave.open(str(root / f"session_{sid}_{ch}_20261221T100000Z.wav"), "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(SR)  # noqa: E702
            f.writeframes(bytes(w.wav[ch]))
    kl = root / "klikken.jsonl"
    kl.write_text("".join(json.dumps({"t": "klik", "i": i, "utc_ms": float(u)}) + "\n" for i, u in enumerate(sch)),
                  encoding="utf-8")
    r = AN.analyseer(root, sid, str(kl), {"employee": 0.0, "interpreter": 0.0})
    e, t_ = r["kanalen"]["employee"], r["kanalen"]["interpreter"]
    assert e["absoluut"]["max_abs_ms"] <= 2.5, e["absoluut"]
    assert e["absoluut"]["n"] >= 35, e["absoluut"]
    assert not e["doorlopendheid_sprongen"], e["doorlopendheid_sprongen"]
    assert not e["klikken_niet_gevonden_sessie_ms"], e["klikken_niet_gevonden_sessie_ms"]
    assert not t_["klikken_niet_gevonden_sessie_ms"], t_["klikken_niet_gevonden_sessie_ms"]
    sp = t_["doorlopendheid_sprongen"]
    assert len(sp) == 1 and abs(abs(sp[0]["verschuiving_ms"]) - 10) < 1.0, sp
    # na de verschuiving staat de tolk ~10 ms naast de waarheid: absoluut en relatief zien dat
    assert 8 < t_["absoluut"]["max_abs_ms"] < 12.5, t_["absoluut"]
    rel = r["relatief"]["interpreter-employee"]
    assert 8 < rel["max_abs_ms"] < 13 and rel["n"] >= 15, rel
    soorten = [v["soort"] for v in t_["vakken"]]
    assert "pauze" in soorten and "gestopt_en_hervat" in soorten or "ontbreekt" in soorten, soorten
    print(f"OK   F4-analyse tegen simulator: absoluut max {e['absoluut']['max_abs_ms']} ms, "
          f"sprong {sp[0]['verschuiving_ms']} ms gevonden, geen valse 'niet gevonden'")


def test_transienten_klap_en_klik():
    x = np.random.default_rng(1).normal(0, 0.003, SR * 3).astype(np.float32)
    k = KG.klik(SR)
    for ms in (500.0, 1700.25):
        i = int(round(ms * SR / 1000))
        x[i:i + len(k)] += k
    gev = AN.transienten_ms(x, (1500, 2500))
    vorm = int(np.argmax(np.abs(k) > 0.5 * np.abs(k).max())) * 1000 / SR
    assert len(gev) == 2 and all(abs(g - (m + vorm)) < 0.5 for g, m in zip(gev, (500.0, 1700.25))), (gev, vorm)
    print("OK   F4-analyse: klikken op ±0,5 ms gevonden in ruis")


if __name__ == "__main__":
    test_transienten_klap_en_klik()
    test_analyse_tegen_simulator()
