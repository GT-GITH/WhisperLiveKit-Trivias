"""F4: automatische analyse van een proefsessie met referentieklikken of handklappen.

    python scripts/tijdlijn_f4/analyse.py --map recordings --sessie <id> --klikken klikken.jsonl \
        --afstand employee=1.00 interpreter=2.50 [--uitvoer-correctie-ms 0] [--json uit.json]
    python scripts/tijdlijn_f4/analyse.py --map recordings --sessie <id> --klappen      # zonder klikgenerator

Wat het doet (alleen lezen; de WAV's en het logboek worden niet aangeraakt):
1. Tijdlijn opnieuw berekenen uit het logboek + de WAV-lengtes (whisperlivekit/tijdlijn.py, los geladen).
2. Per kanaal de klikken (2 kHz-band) of klappen (breedband) in de WAV vinden, op kanaaltijd (±0,1 ms).
3. Omrekenen naar sessietijd en kloktijd (begin_utc_ms + sessietijd).
4. ABSOLUUT (alleen met --klikken): fout = kloktijd - (UTC van de klik bij de DA-omzetter
   + uitvoercorrectie + afstand/343 m/s). Dit meet de klokketen inclusief alle vertraging in de
   browser die de ankers niet zien.
5. RELATIEF (altijd): dezelfde klik/klap op twee kanalen; verschil op sessietijd, gecorrigeerd voor het
   verschil in afstand (alleen bij klikken uit één luidspreker; bij klappen onbekend, dan ongecorrigeerd).
   Dit meet de onderlinge synchronisatie, los van de systeemklok.
6. DOORLOPENDHEID (met --klikken): binnen één stuk moet de afstand tussen twee klikken op kanaaltijd
   gelijk zijn aan die in het klikschema (± 2 ms). Afwijking = audio weg of dubbel zonder dat de
   tijdlijn een onderbreking ziet (bijv. de buffer van de browser tussen spoor en WebAudio).
7. ONTBREKEND: klikken die volgens het schema hoorbaar hadden moeten zijn terwijl het kanaal opnam,
   maar niet in de WAV staan -- en of ze in een gemarkeerde onderbreking vallen.
8. Indeling: de tijdas per kanaal (opgenomen / pauze / ontbreekt / ...) om naast het draaiboek te leggen.
Criteria (vooraf vastgelegd, zie het F4-protocol): (a) |fout| ≤ 50 ms bij ≥ 99 % en nergens > 100 ms;
(b) ≥ 95 % binnen de opgegeven onzekerheid; (c) geen sprongen in de doorlopendheid; (d) handmatig.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
GELUID_M_S = 343.0


def laad_tijdlijn():
    spec = importlib.util.spec_from_file_location("tijdlijn_los", ROOT / "whisperlivekit" / "tijdlijn.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def lees_wav(pad):
    with wave.open(str(pad)) as w:
        assert w.getframerate() == 16000 and w.getsampwidth() == 2 and w.getnchannels() == 1, pad
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768


def transienten_ms(x, band=None, min_afstand_ms=300.0, sr=16000):
    """Begin van korte, luide gebeurtenissen (klik of klap) in ms. band=(lo, hi) Hz: eerst filteren."""
    if band:
        from scipy.signal import butter, sosfiltfilt
        x = sosfiltfilt(butter(4, band, btype="bandpass", fs=sr, output="sos"), x)
    env = np.abs(x)
    n = len(env) // 16
    if n == 0:
        return []
    blok = env[:n * 16].reshape(n, 16).max(axis=1)          # 1 ms-blokken
    vloer = np.median(blok) + 1e-6
    drempel = max(vloer * 8, 0.25 * np.percentile(blok, 99.9))
    uit, i, rust = [], 0, int(min_afstand_ms)
    while i < n:
        if blok[i] > drempel:
            s = max(0, i * 16 - 32)
            seg = env[s:(i + 2) * 16]
            k = int(np.argmax(seg > 0.5 * blok[i:i + 6].max())) + s     # halve-hoogte op sample
            uit.append(k * 1000.0 / sr)
            i += rust
        i += 1
    return uit


def analyseer(map_, sessie, klikken=None, afstand=None, uitvoer_correctie_ms=0.0, klappen=False):
    T = laad_tijdlijn()
    map_ = Path(map_)
    regels = [json.loads(r) for r in (map_ / f"session_{sessie}.tijdlijn.jsonl").read_text("utf-8").splitlines() if r.strip()]
    kanalen = sorted({r["ch"] for r in regels if r.get("ch")})
    wavs = {}
    for ch in kanalen:
        kand = sorted(map_.glob(f"session_{sessie}_{ch}_*.wav"))
        if kand:
            wavs[ch] = kand[-1]
    data = {ch: lees_wav(p) for ch, p in wavs.items()}
    tl = T.bereken(regels, {ch: len(x) for ch, x in data.items()}, [])
    begin = tl.get("begin_utc_ms")
    band = None if klappen else (1500, 2500)
    uit = {"sessie": sessie, "tijdlijn_sha256": tl.get("tijdlijn_sha256"), "begin_utc_ms": begin,
           "waarschuwingen": tl.get("waarschuwingen"), "kanalen": {}}

    gebeurt = {}
    for ch, x in data.items():
        lijst = []
        for k in transienten_ms(x, band):
            s, onz = T.kanaal_naar_sessie(tl, ch, k)
            lijst.append({"kanaal_ms": k, "sessie_ms": s, "onz_ms": onz,
                          "klok_ms": None if (s is None or begin is None) else begin + s})
        gebeurt[ch] = lijst
        uit["kanalen"][ch] = {"vakken": [{k: v for k, v in vak.items() if k in ("soort", "sessie_van_ms", "sessie_tot_ms",
                                                                                "duur_ms", "nauwkeurigheid")}
                                         for vak in T.tijdas(tl, ch)["vakken"]],
                              "gebeurtenissen": len(lijst)}

    schema = None
    if klikken:
        kl = [json.loads(r) for r in Path(klikken).read_text("utf-8").splitlines() if r.strip()]
        start = next((m for m in kl if m.get("t") == "start"), {})
        # de detectie meet het punt op halve hoogte van de klik, het schema het begin: dat verschil
        # volgt uit de vorm van de klik (5 ms toon in een Hann-venster, zie klikgenerator.py)
        kms, khz = start.get("klik_ms", 5), start.get("klik_hz", 2000)
        n = int(16000 * kms / 1000)
        kv = np.sin(2 * np.pi * khz * np.arange(n) / 16000) * np.hanning(n)
        vorm_ms = int(np.argmax(np.abs(kv) > 0.5 * np.abs(kv).max())) * 1000 / 16000
        uit["klikvorm_ms"] = vorm_ms
        schema = sorted(m["utc_ms"] + uitvoer_correctie_ms + vorm_ms for m in kl if m.get("t") == "klik")
    afstand = afstand or {}

    # ---- absoluut + ontbrekend + doorlopendheid
    if schema:
        sch = np.array(schema)
        for ch, lijst in gebeurt.items():
            vertraging = afstand.get(ch, 0.0) / GELUID_M_S * 1000
            fouten, binnen, gekoppeld = [], 0, []
            for g in lijst:
                if g["klok_ms"] is None:
                    continue
                j = int(np.argmin(np.abs(sch + vertraging - g["klok_ms"])))
                f = g["klok_ms"] - (sch[j] + vertraging)
                if abs(f) < 700:            # klikken liggen ≥ 1,5 s uit elkaar
                    fouten.append(f)
                    binnen += abs(f) <= (g["onz_ms"] or 0)
                    gekoppeld.append((j, g))
            r = uit["kanalen"][ch]
            if fouten:
                a = np.abs(fouten)
                r["absoluut"] = {"n": len(fouten), "mediaan_ms": round(statistics.median(fouten), 1),
                                 "p99_abs_ms": round(float(np.percentile(a, 99)), 1), "max_abs_ms": round(float(a.max()), 1),
                                 "aandeel_le_50ms": round(float((a <= 50).mean()), 4),
                                 "aandeel_binnen_onzekerheid": round(binnen / len(fouten), 4)}
            # doorlopendheid: opeenvolgende gekoppelde klikken in hetzelfde stuk
            sprongen = []
            stukken = tl["kanalen"][ch]["stukken"]

            def stuk_van(k):
                return next((i for i, st in enumerate(stukken) if st["kanaal_van_ms"] <= k < st["kanaal_tot_ms"]), None)
            for (j1, g1), (j2, g2) in zip(gekoppeld, gekoppeld[1:]):
                if stuk_van(g1["kanaal_ms"]) != stuk_van(g2["kanaal_ms"]):
                    continue
                d = (g2["kanaal_ms"] - g1["kanaal_ms"]) - (sch[j2] - sch[j1])
                if abs(d) > 2.0:
                    sprongen.append({"kanaal_ms": round(g2["kanaal_ms"], 1), "verschuiving_ms": round(d, 1)})
            r["doorlopendheid_sprongen"] = sprongen
            # ontbrekend: klik in schema tijdens een 'opgenomen'-vak, maar niet gevonden
            gevonden = {j for j, _g in gekoppeld}
            opgenomen = [(v["sessie_van_ms"], v["sessie_tot_ms"]) for v in T.tijdas(tl, ch)["vakken"]
                         if v["soort"] == "opgenomen" and v["sessie_van_ms"] is not None]
            missend = []
            if begin is not None:
                for j, t in enumerate(sch):
                    s = t + vertraging - begin
                    if j not in gevonden and any(a + 50 <= s <= b - 50 for a, b in opgenomen):
                        missend.append(round(s))
            r["klikken_niet_gevonden_sessie_ms"] = missend

    # ---- relatief
    rel = {}
    for i, a in enumerate(kanalen):
        for b in kanalen[i + 1:]:
            sb = np.array([g["sessie_ms"] for g in gebeurt.get(b, []) if g["sessie_ms"] is not None])
            corr = 0.0 if not schema else (afstand.get(b, 0.0) - afstand.get(a, 0.0)) / GELUID_M_S * 1000
            vers, buiten = [], 0
            gb = [g for g in gebeurt.get(b, []) if g["sessie_ms"] is not None]
            for g in gebeurt.get(a, []):
                if g["sessie_ms"] is None or not len(sb):
                    continue
                j = int(np.argmin(np.abs(sb - g["sessie_ms"])))
                d = sb[j] - g["sessie_ms"] - corr
                if abs(d) < 200:
                    vers.append(d)
                    buiten += abs(d) > (g["onz_ms"] or 0) + (gb[j]["onz_ms"] or 0)
            if vers:
                rel[f"{b}-{a}"] = {"n": len(vers), "mediaan_ms": round(statistics.median(vers), 1),
                                   "max_abs_ms": round(max(abs(v) for v in vers), 1),
                                   "aandeel_le_50ms": round(sum(abs(v) <= 50 for v in vers) / len(vers), 4),
                                   "buiten_onzekerheid": buiten,
                                   "afstand_gecorrigeerd": bool(schema)}
    uit["relatief"] = rel

    # ---- criteria
    oordeel = []
    for ch, r in uit["kanalen"].items():
        a = r.get("absoluut")
        if a:
            oordeel.append((f"(a) {ch}: ≤ 50 ms bij ≥ 99 % en max ≤ 100 ms",
                            a["aandeel_le_50ms"] >= 0.99 and a["max_abs_ms"] <= 100))
            oordeel.append((f"(b) {ch}: ≥ 95 % binnen de opgegeven onzekerheid", a["aandeel_binnen_onzekerheid"] >= 0.95))
        if "doorlopendheid_sprongen" in r:
            oordeel.append((f"(c) {ch}: geen sprongen binnen een stuk", not r["doorlopendheid_sprongen"]))
    for paar, r in rel.items():
        oordeel.append((f"(a) relatief {paar}: ≤ 50 ms bij ≥ 99 % en max ≤ 100 ms",
                        r["aandeel_le_50ms"] >= 0.99 and r["max_abs_ms"] <= 100))
    uit["criteria"] = [{"criterium": c, "gehaald": bool(g)} for c, g in oordeel]
    return uit


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--map", required=True)
    p.add_argument("--sessie", required=True)
    p.add_argument("--klikken")
    p.add_argument("--klappen", action="store_true", help="breedband (handklappen) i.p.v. 2 kHz-klikken")
    p.add_argument("--afstand", nargs="*", default=[], help="kanaal=meters tot de luidspreker")
    p.add_argument("--uitvoer-correctie-ms", type=float, default=0.0)
    p.add_argument("--json")
    a = p.parse_args()
    afstand = {k: float(v) for k, v in (x.split("=") for x in a.afstand)}
    r = analyseer(a.map, a.sessie, a.klikken, afstand, a.uitvoer_correctie_ms, a.klappen)
    if a.json:
        Path(a.json).write_text(json.dumps(r, indent=1, ensure_ascii=False), encoding="utf-8")
    for ch, k in r["kanalen"].items():
        print(f"{ch}: {k['gebeurtenissen']} gebeurtenissen; absoluut {k.get('absoluut')}; "
              f"sprongen {k.get('doorlopendheid_sprongen')}; niet gevonden {k.get('klikken_niet_gevonden_sessie_ms')}")
    for paar, v in r["relatief"].items():
        print(f"relatief {paar}: {v}")
    for c in r["criteria"]:
        print(("GEHAALD     " if c["gehaald"] else "NIET GEHAALD"), c["criterium"])
    return 0 if all(c["gehaald"] for c in r["criteria"]) else 1


if __name__ == "__main__":
    sys.exit(main())
