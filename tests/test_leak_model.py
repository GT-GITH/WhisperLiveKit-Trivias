"""Standalone: python tests/test_leak_model.py. Kunstmatige sprekers (ruis in lettergrepen)."""
import importlib.util
from pathlib import Path

import numpy as np

spec = importlib.util.spec_from_file_location(
    "leak_model", Path(__file__).resolve().parent.parent / "whisperlivekit" / "leak_model.py")
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)
SR = 16000


def db(x):
    return 10 ** (x / 20)


def speaker(seed, turns, total_s, level=-20):
    """Spreekt in de opgegeven beurten (start, eind in s)."""
    rng = np.random.default_rng(seed)
    out = np.zeros(total_s * SR)
    for a, b in turns:
        t = int(a * SR)
        while t < b * SR:
            n = int(rng.uniform(0.1, 0.3) * SR)
            n = min(n, int(b * SR) - t)
            out[t:t + n] = rng.standard_normal(n) * np.hanning(n) * db(level + rng.uniform(-8, 4))
            t += n + int(rng.uniform(0.02, 0.1) * SR)
    return out


def noise(n, seed, level=-65):
    return np.random.default_rng(seed).standard_normal(n) * db(level)


def own_lost(mask, clean):
    return float(np.mean(~mask[np.abs(clean) > db(-40)]))


def turns(first, total_s, step=20, dur=8):
    return [(t, t + dur) for t in range(first, total_s - dur, step)]


def test_lek_weg_eigen_spraak_blijft():
    a, b = speaker(1, turns(1, 120), 120), speaker(2, turns(11, 120), 120)
    mics = {"a": a + b * db(-15) + noise(len(a), 3), "b": (b + a * db(-15) + noise(len(a), 4))[SR // 2:]}
    m = L.leak_masks(mics)
    assert own_lost(m["a"], a) < 0.005 and own_lost(m["b"], b[SR // 2:]) < 0.005
    assert np.mean(m["a"][np.abs(b * db(-15)) > db(-45)]) < 0.05


def test_zachte_spreker_door_luide_heen_blijft():
    """6 dB zachter, de helft van de tijd door de ander heen: niets weg. Bekende grens: bij
    12 dB zachter (en lek op -18 dB) valt ~2% van de energie weg."""
    a, b = speaker(1, turns(1, 120), 120), speaker(2, turns(5, 120), 120, level=-26)
    m = L.leak_masks({"a": a + b * db(-18) + noise(len(a), 3), "b": b + a * db(-18) + noise(len(a), 4)})
    assert np.mean(~m["b"][np.abs(b) > db(-46)]) < 0.001


def test_zonder_lek_niets_weg():
    """De regelmatige beurten geven toch een toevallige uitlijning (score 1,5)."""
    a, b = speaker(1, turns(1, 120), 120), speaker(2, turns(5, 120), 120)
    m = L.leak_masks({"a": a + noise(len(a), 3), "b": b + noise(len(a), 4)})
    assert m["a"].all() and m["b"].all()


def test_zelfde_geluid_op_twee_kanalen_niets_weg():
    a = speaker(1, turns(1, 120, 12), 120)
    m = L.leak_masks({"a": a + noise(len(a), 3), "b": a * 0.8 + noise(len(a), 4)})
    assert m["a"].all() and m["b"].all()


def test_een_kort_antwoord_van_stille_spreker_blijft():
    a, b = speaker(1, turns(1, 120), 120), speaker(2, [(57, 57.4)], 120)
    m = L.leak_masks({"a": a + b * db(-15) + noise(len(a), 3), "b": b + a * db(-15) + noise(len(a), 4)})
    assert own_lost(m["b"], b) < 0.01


def test_lang_gehoor_met_uiteenlopende_klokken():
    """50 ppm verschil: na 40 minuten 120 ms uit elkaar."""
    n_s = 2400
    a, b = speaker(1, turns(1, n_s), n_s), speaker(2, turns(11, n_s), n_s)
    mic_b = b + a * db(-15) + noise(len(a), 4)
    idx = np.arange(len(a)) * (1 + 50e-6)
    grid = np.arange(len(a))
    m = L.leak_masks({"a": a + b * db(-15) + noise(len(a), 3), "b": np.interp(idx, grid, mic_b)})
    late = slice(1900 * SR, 2390 * SR)
    leak = np.abs(np.interp(idx, grid, a) * db(-15)) > db(-45)
    assert np.mean(m["b"][late][leak[late]]) < 0.05
    assert own_lost(m["b"], np.interp(idx, grid, b)) < 0.005


def test_ongelijke_lengte_leeg_en_invoer_ongewijzigd():
    a = speaker(1, turns(1, 60), 60)
    mics = {"a": a, "b": a[:10 * SR] * 0.1, "c": np.zeros(0), "d": np.zeros(30 * SR)}
    before = {c: x.copy() for c, x in mics.items()}
    m = L.leak_masks(mics)
    assert all(len(m[c]) == len(mics[c]) and np.array_equal(mics[c], before[c]) for c in mics)
    assert L.leak_masks({}) == {}


def test_beschrijving_herleidbaar():
    """Provenance (ADR-001 invariant 6): naam, versie en de instellingen die het masker maakten."""
    import hashlib
    import json
    b = L.beschrijving()
    assert b["model"] == "leak_model" and len(b["versie"]) == 16, b
    assert b["instellingen"]["MAX_GAIN_DB"] == -7.0 and b["instellingen"]["TOLERANCE_DB"] == 4.0, b
    assert b["instellingen"]["BAND_TOLERANCE_DB"] == 7.0 and set(b["instellingen"]) == set(L.INSTELLINGEN), b
    json.dumps(b)  # past in meta.json
    bron = Path(L.__file__).read_bytes()
    lf = bron.replace(b"\r\n", b"\n")   # zelfde versie op Windows (CRLF) en Linux (LF)
    assert b["versie"] == hashlib.sha256(lf).hexdigest()[:16]
    assert L.beschrijving() == b   # deterministisch
    print("OK   test_beschrijving_herleidbaar")


if __name__ == "__main__":
    bad = 0
    tests = [(n, f) for n, f in list(globals().items()) if n.startswith("test_")]
    for n, f in tests:
        try:
            f()
        except AssertionError:
            import traceback
            bad += 1
            print("FOUT", n, traceback.format_exc().strip().splitlines()[-2:])
    print(f"{len(tests) - bad} van {len(tests)} tests geslaagd")
    raise SystemExit(bool(bad))
