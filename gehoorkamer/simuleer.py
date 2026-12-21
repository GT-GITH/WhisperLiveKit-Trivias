"""Render een scenario: per microfoon de losse onderdelen (eigen spraak, lek per andere spreker, ruis) en hun som.

Superpositie: `mengsel[mic] == eigen[mic] + Σ lek[mic][spreker] + ruis[mic]` (exact, in float). Daardoor is
voor elke milliseconde bekend wat eigen spraak is en wat niet; de metingen in `meten.py` hoeven niets te
schatten.

Dynamiek: de tijd wordt op de wijzigingsmomenten in stukken gedeeld. Elk stuk krijgt zijn eigen toestand
(niveaus, posities, kamer, ruis); de invoer wordt met vensters die samen 1 zijn (lineaire overvloeiing) over de
stukken verdeeld. Elk stuk is lineair en tijdsinvariant; de som blijft exact.

Deterministisch: zelfde scenario + zelfde brongeluid → bit-gelijke uitvoer (A1).
"""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass, field, replace
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
from scipy import signal

from .bron import Fragment, Selectie, Zone
from .scenario import Scenario

FADE_MS = 10.0


@dataclass
class Render:
    scenario: str
    scenario_sha256: str
    sr: int
    mics: List[str]
    eigenaar: Dict[str, str]                       # mic -> spreker
    mengsel: Dict[str, np.ndarray]
    eigen: Dict[str, np.ndarray]
    lek: Dict[str, Dict[str, np.ndarray]]
    ruis: Dict[str, np.ndarray]
    fragmenten: List[Fragment]                     # na voorvallen: de waarheid (R) met eindtijden
    verwijderd: List[Zone]
    actief: Dict[str, np.ndarray]                  # spreker -> bool per sample (droog spoor niet stil)
    schaal: float
    sha256: str = ""
    stukken: List[Tuple[float, float]] = field(default_factory=list)

    def conditie(self, naam: str) -> Dict[str, np.ndarray]:
        """O = zonder overspraak (eigen + ruis); L = met overspraak (mengsel). O1/L1 = idem met anti-lek aan;
        dat is geen ander geluid, maar een andere verwerking (zie meten/naar_benchmark)."""
        if naam in ("O", "O1"):
            return {m: (self.eigen[m] + self.ruis[m]).astype(np.float32) for m in self.mics}
        if naam in ("L0", "L1", "L"):
            return dict(self.mengsel)
        raise ValueError(naam)


def int16(x: np.ndarray) -> np.ndarray:
    return np.clip(np.round(x * 32767.0), -32768, 32767).astype(np.int16)


# --------------------------------------------------------------------------- voorvallen
def pas_voorvallen_toe(frag: List[Fragment], sc: Scenario) -> List[Fragment]:
    uit = [copy.deepcopy(f) for f in frag]
    per_id = {f.id: f for f in uit}
    for k, v in enumerate(sc.voorvallen):
        if v.fragment not in per_id:
            raise KeyError(f"voorval {k}: fragment {v.fragment} bestaat niet")
        f = per_id[v.fragment]
        if v.soort == "kort_antwoord":
            duur = f.eind_s - f.begin_s
            nieuw = replace(copy.deepcopy(f), id=f"{f.id}_kv{k}", begin_s=round(v.tijd_s, 3),
                            eind_s=round(v.tijd_s + duur, 3), ingevoegd=f"kort_antwoord#{k}")
            nieuw.woorden = [(a - f.begin_s + v.tijd_s, b - f.begin_s + v.tijd_s, w) for a, b, w in (f.woorden or [])] or None
            uit.append(nieuw)
        elif v.soort == "onderbreking":
            d = (v.eerder_ms or 0) / 1000
            f.begin_s, f.eind_s = round(f.begin_s - d, 3), round(f.eind_s - d, 3)
            f.woorden = [(a - d, b - d, w) for a, b, w in (f.woorden or [])] or None
            f.ingevoegd = f"onderbreking#{k}"
        else:
            raise ValueError(f"voorval {v.soort!r}")
    return sorted(uit, key=lambda f: (f.begin_s, f.spreker))


# --------------------------------------------------------------------------- droge sporen
def droge_sporen(frag: List[Fragment], laad: Callable[[str], np.ndarray], sprekers: List[str], duur_s: float,
                 sr: int) -> Dict[str, np.ndarray]:
    n = int(round(duur_s * sr))
    sporen = {s: np.zeros(n, np.float64) for s in sprekers}
    bronnen: Dict[str, np.ndarray] = {}
    fade = int(FADE_MS * sr / 1000)
    for f in frag:
        if f.spreker not in sporen:
            continue
        b = f.herkomst["bestand"]
        if b not in bronnen:
            bronnen[b] = np.asarray(laad(b), np.float64)
        x = bronnen[b][int(round(f.herkomst["bron_begin_s"] * sr)):int(round(f.herkomst["bron_eind_s"] * sr))].copy()
        if len(x) > 2 * fade:
            r = np.linspace(0, 1, fade)
            x[:fade] *= r
            x[-fade:] *= r[::-1]
        a = int(round(f.begin_s * sr))
        if a < 0:
            x, a = x[-a:], 0
        x = x[:max(0, n - a)]
        sporen[f.spreker][a:a + len(x)] += x
    return sporen


def vensters(grenzen: List[float], n: int, sr: int, overvloei_ms: float) -> List[np.ndarray]:
    """Een venster per stuk; samen overal precies 1. Rond elke grens een lineaire overvloeiing."""
    t = np.arange(n) / sr
    h = overvloei_ms / 2000
    binnen = grenzen[1:-1]
    for x, y in zip(binnen, binnen[1:]):
        if y - x < 2 * h:
            raise ValueError(f"wijzigingen op {x} en {y} s liggen dichter bij elkaar dan de overvloeiing")
    stap = [np.clip((t - (g - h)) / (2 * h), 0, 1) if h > 0 else (t >= g).astype(float) for g in binnen]
    if not stap:
        return [np.ones(n)]
    return [1 - stap[0]] + [stap[k] - stap[k + 1] for k in range(len(stap) - 1)] + [stap[-1]]


# --------------------------------------------------------------------------- impulsresponsies
def responsies(sc: Scenario) -> Dict[Tuple[str, str], np.ndarray]:
    """{(spreker, mic): h}. Genormaliseerd per microfoon: het directe pad van de eigen spreker heeft piek 1."""
    if sc.modus == "parametrisch":
        h = {}
        for m, mic in sc.microfoons.items():
            for s in sc.sprekers:
                if s == mic.spreker:
                    h[(s, m)] = np.array([1.0])
                    continue
                p = sc.parametrisch.get(f"{s}->{m}")
                if p is None:
                    h[(s, m)] = np.zeros(1)
                    continue
                d = int(round(p.get("vertraging_ms", 0.0) * sc.sr / 1000))
                x = np.zeros(d + 1)
                x[d] = 10 ** (p["gain_db"] / 20)
                h[(s, m)] = x
        return h
    import pyroomacoustics as pra
    afm = sc.kamer["afmetingen"]
    absorptie, max_orde = pra.inverse_sabine(sc.kamer["rt60_s"], afm)
    max_orde = min(max_orde, int(sc.kamer.get("max_orde", 10)))
    room = pra.ShoeBox(afm, fs=sc.sr, materials=pra.Material(absorptie), max_order=max_orde)
    sprekers = list(sc.sprekers)
    for s in sprekers:
        sp = sc.sprekers[s]
        d = None
        if sp.mond_p is not None and sp.mond_p < 1.0:
            d = pra.directivities.CardioidFamily(
                orientation=pra.directivities.DirectionVector(azimuth=sp.richting_graden, colatitude=90, degrees=True),
                p=sp.mond_p)
        room.add_source(sp.positie, directivity=d)
    mics = list(sc.microfoons)
    dirs = []
    for m in mics:
        mic = sc.microfoons[m]
        if mic.type == "cardioide":
            dirs.append(pra.directivities.Cardioid(pra.directivities.DirectionVector(mic.richting_graden, 90)))
        else:
            dirs.append(None)
    pos = np.array([sc.microfoons[m].positie for m in mics]).T
    if any(dirs):
        room.add_microphone_array(pra.MicrophoneArray(pos, sc.sr, directivity=[d or pra.directivities.Omnidirectional()
                                                                                 for d in dirs]))
    else:
        room.add_microphone_array(pra.MicrophoneArray(pos, sc.sr))
    room.compute_rir()
    h = {}
    for i, m in enumerate(mics):
        eigen = sprekers.index(sc.microfoons[m].spreker)
        norm = float(np.max(np.abs(room.rir[i][eigen]))) or 1.0
        for j, s in enumerate(sprekers):
            h[(s, m)] = np.asarray(room.rir[i][j], np.float64) / norm
    return h


def _ruis(soort: str, n: int, rng: np.random.Generator, laad=None, bestand=None) -> np.ndarray:
    if soort == "wit":
        return rng.standard_normal(n)
    if soort == "roze":
        w = rng.standard_normal(n)
        b, a = [0.049922035, -0.095993537, 0.050612699, -0.004408786], [1, -2.494956002, 2.017265875, -0.522189400]
        return signal.lfilter(b, a, w)
    if soort == "bestand":
        x = np.asarray(laad(bestand), np.float64)
        return np.resize(x, n)
    raise ValueError(soort)


def _mic_filter(mic, sr: int):
    hp, lp = mic.hoogdoorlaat_hz, mic.laagdoorlaat_hz
    if hp and lp:
        return signal.butter(2, [hp, lp], "bandpass", fs=sr, output="sos")
    if hp:
        return signal.butter(2, hp, "highpass", fs=sr, output="sos")
    if lp:
        return signal.butter(2, lp, "lowpass", fs=sr, output="sos")
    return None


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0


# --------------------------------------------------------------------------- render
def render(sel: Selectie, sc: Scenario, laad: Callable[[str], np.ndarray]) -> Render:
    sr = sc.sr
    frag = pas_voorvallen_toe(sel.fragmenten, sc)
    sprekers = list(sc.sprekers)
    onbekend = {f.spreker for f in frag} - set(sprekers)
    if onbekend:
        raise ValueError(f"sprekers zonder plek in het scenario: {sorted(onbekend)}")
    duur = sel.duur_s
    droog = droge_sporen(frag, laad, sprekers, duur, sr)
    n = int(round(duur * sr))
    grenzen = sc.grenzen(duur)
    w = vensters(grenzen, n, sr, sc.overvloeien_ms)
    mics = list(sc.microfoons)
    eigenaar = {m: sc.microfoons[m].spreker for m in mics}
    bijdrage = {(s, m): np.zeros(n) for s in sprekers for m in mics}
    toestanden = []
    for k in range(len(grenzen) - 1):
        st = sc.toestand_op((grenzen[k] + grenzen[k + 1]) / 2)
        toestanden.append(st)
        h = responsies(st)
        nz = np.nonzero(w[k])[0]
        a, b = (int(nz[0]), int(nz[-1]) + 1) if len(nz) else (0, 0)
        for s in sprekers:
            x = droog[s][a:b] * w[k][a:b] * 10 ** (st.sprekers[s].niveau_db / 20)
            if not np.any(x):
                continue
            for m in mics:
                y = signal.fftconvolve(x, h[(s, m)])[: n - a]
                bijdrage[(s, m)][a:a + len(y)] += y
    for m in mics:                                   # frequentiekarakteristiek: lineair, dus per bijdrage
        sos = _mic_filter(sc.microfoons[m], sr)
        g = 10 ** (sc.microfoons[m].versterking_db / 20)
        for s in sprekers:
            if sos is not None:
                bijdrage[(s, m)] = signal.sosfilt(sos, bijdrage[(s, m)])
            if g != 1.0:
                bijdrage[(s, m)] *= g
    eigen = {m: bijdrage[(eigenaar[m], m)] for m in mics}
    lek = {m: {s: bijdrage[(s, m)] for s in sprekers if s != eigenaar[m]} for m in mics}
    rng = np.random.default_rng(sc.zaad)
    actief = {s: droog[s] != 0 for s in sprekers}
    ruis = {}
    for m in mics:
        ref = _rms(eigen[m][actief[eigenaar[m]]]) or 1e-3
        totaal = np.zeros(n)
        for r_i, r in enumerate(sc.ruis):
            basis = _ruis(r.soort, n, rng, laad, r.bestand)
            basis /= _rms(basis) or 1.0
            gain = np.zeros(n)
            for k, st in enumerate(toestanden):
                gain += w[k] * ref * 10 ** (-st.ruis[r_i].snr_db / 20)
            totaal += basis * gain
        eig = sc.microfoons[m].eigenruis_db
        totaal += rng.standard_normal(n) * 10 ** (eig / 20)
        ruis[m] = totaal
    som = {m: eigen[m] + sum(lek[m].values(), np.zeros(n)) + ruis[m] for m in mics}
    piek = max((float(np.max(np.abs(v))) for v in som.values()), default=0.0)
    schaal = 0.9 / piek if piek > 0.9 else 1.0
    f32 = lambda x: (x * schaal).astype(np.float32)
    eigen = {m: f32(v) for m, v in eigen.items()}
    lek = {m: {s: f32(v) for s, v in d.items()} for m, d in lek.items()}
    ruis = {m: f32(v) for m, v in ruis.items()}
    mengsel = {m: (eigen[m] + sum(lek[m].values(), np.zeros(n, np.float32)) + ruis[m]).astype(np.float32) for m in mics}
    hsh = hashlib.sha256(sc.sha256().encode())
    for m in mics:
        hsh.update(int16(mengsel[m]).tobytes())
    return Render(sc.id, sc.sha256(), sr, mics, eigenaar, mengsel, eigen, lek, ruis, frag, list(sel.verwijderd),
                  actief, schaal, hsh.hexdigest(), [(grenzen[k], grenzen[k + 1]) for k in range(len(grenzen) - 1)])
