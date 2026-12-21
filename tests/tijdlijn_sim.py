"""Virtuele browser + server voor de tijdlijntests (geen netwerk, geen model).

Er is één ware klok T (ms). Daaraan hangen:
- de server: monotone klok = T + s_off (nieuw bij herstart), systeemklok = monotoon + d_utc
  (kan verspringen);
- per pagina: performance.now() = (T - pagina_T0) * (1 + pagina_ppm);
- per kanaal een geluidskaart: sample k van een reeks is opgenomen op
  T = reeks_T0 + k * 1/16 ms * (1 + drift_ppm); de AudioContext loopt op dezelfde klok.
De browser bouwt frames en ankers precies zoals app.js/recorder_worker.js; de server is de
echte KanaalOntvangst. De 'WAV' is de bytes die de ontvangst als audio doorgeeft.
"""

from __future__ import annotations

import random
import sys
import types
import uuid
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if "whisperlivekit" not in sys.modules:  # pakket-__init__ laadt modellen; alleen de modules
    pkg = types.ModuleType("whisperlivekit")
    pkg.__path__ = [str(ROOT / "whisperlivekit")]
    sys.modules["whisperlivekit"] = pkg

from whisperlivekit import opname_ontvangst as OO  # noqa: E402
from whisperlivekit import tijdlijn_log as TL  # noqa: E402
from whisperlivekit import tijdlijn as TJ  # noqa: E402

SR = 16000
CTX = 48000


def pcm_voor(zaad: int, k: int, n: int) -> bytes:
    """Deterministische 'audio' per (reeks, sample): dezelfde sample = dezelfde bytes."""
    idx = np.arange(k, k + n, dtype=np.int64)
    return (((idx * 2654435761 + zaad) >> 7) % 65536 - 32768).astype("<i2").tobytes()


class Wereld:
    def __init__(self, root: Path, sid: str = "sim-0001", zaad: int = 1):
        self.root, self.sid = root, sid
        self.rnd = random.Random(zaad)
        self.T = 1_000_000.0
        self.server_id = uuid.uuid4().hex
        self.s_off = self.rnd.uniform(-5e6, 5e6)
        self.d_utc = 1.8e12
        self.kanalen: dict = {}
        self.ontvangst: dict = {}
        self.wav: dict = {}
        self.naden: dict = {}
        self.pauze_naden: dict = {}
        TL.serverklok = self._klok

    # -- server
    def _klok(self):
        # systeemklok volgt de ware tijd (los van de monotone klok, die bij herstart opnieuw begint)
        return {"s_mono_ms": round(self.T + self.s_off, 3), "s_utc_ms": round(self.T + self.d_utc, 3),
                "server_id": self.server_id}

    def ontv(self, ch):
        if ch not in self.ontvangst:
            self.ontvangst[ch] = OO.KanaalOntvangst(self.sid, ch, wav_samples=len(self.wav.get(ch, b"")) // 2,
                                                    root=self.root)
        return self.ontvangst[ch]

    def server_herstart(self, verlies_ms: float = 0.0):
        """Proces weg: nieuwe server_id/monotone klok; staart van de WAV niet weggeschreven."""
        for ch, o in self.ontvangst.items():
            o.sluit()
        for ch in self.wav:
            weg = int(verlies_ms * SR / 1000) * 2
            if weg:
                self.wav[ch] = self.wav[ch][:max(0, len(self.wav[ch]) - weg)]
        self.ontvangst = {}
        self.server_id = uuid.uuid4().hex
        self.s_off = self.rnd.uniform(-5e6, 5e6)
        for k in self.kanalen.values():
            k.verbonden = False

    def acties(self, ch, acties):
        for soort, waarde in acties:
            if soort == "audio":
                if len(waarde) > 1:
                    self.wav.setdefault(ch, bytearray()).extend(waarde[1:])
            elif soort == "naad":
                self.naden.setdefault(ch, []).append(waarde)
            elif soort == "naad_pauze":
                self.pauze_naden.setdefault(ch, []).append(waarde)

    # -- tijd
    def loop_tot(self, T_eind: float):
        while True:
            act = [k for k in self.kanalen.values() if k.neemt_op]
            if not act:
                self.T = max(self.T, T_eind)
                return
            k = min(act, key=lambda k: k.volgende_T())
            t = k.volgende_T()
            if t > T_eind:
                self.T = T_eind
                return
            self.T = t
            k.neem_frame_op()

    def tijdlijn(self):
        for o in self.ontvangst.values():
            o.sluit()
        regels, w = TL.lees(self.sid, self.root)
        return TJ.bereken(regels, {ch: len(b) // 2 for ch, b in self.wav.items()}, w)


class Kanaal:
    def __init__(self, w: Wereld, ch: str, drift_ppm=0.0, pagina_ppm=0.0, in_lat=8.0, in_lat_bekend=True,
                 out_lat=25.0, frame=1600, buffer_max_s=1800.0, ots_ruis=1.0, rtt=(2.0, 15.0)):
        self.w, self.ch = w, ch
        self.eps, self.pag_eps = drift_ppm * 1e-6, pagina_ppm * 1e-6
        self.in_lat, self.in_lat_bekend, self.out_lat = in_lat, in_lat_bekend, out_lat
        self.frame, self.buffer_max = frame, int(buffer_max_s * SR)
        self.ots_ruis, self.rtt = ots_ruis, rtt
        self.neemt_op = False
        self.verbonden = False
        self.gepauzeerd = False
        self.buffer = []       # onverstuurde berichten [(soort, data, nr, L)]
        self.bewaard = []      # verstuurde frames (2 min) voor nasturen
        self.waarheid = []     # (reeks_id, nr, T_opname) per frame
        self.verloren = set()   # (reeks_id, nr) die de browser zelf kwijtraakte
        self.zonder_ankers = False
        w.kanalen[ch] = self

    # -- klokken
    def perf(self, T=None):
        return ((self.w.T if T is None else T) - self.pagina_T0) * (1 + self.pag_eps)

    def T_opname(self, k):
        return self.reeks_T0 + self.pauze_ms_voor(k) + k * 1000.0 / SR * (1 + self.eps)

    def pauze_ms_voor(self, k):
        return sum(d for nr, d in self.pauzes if nr <= k)

    def volgende_T(self):
        return self.T_opname(self.k)

    # -- verloop
    def nieuwe_pagina(self):
        """Verversen: nieuwe paginaklok; wat nog in het geheugen zat, is weg."""
        for soort, _d, nr, _L in self.buffer:
            if soort == "frame" and hasattr(self, "reeks_id"):
                self.verloren.add((self.reeks_id, nr))
        self.pagina_id = uuid.uuid4().hex
        self.pagina_T0 = self.w.T - self.w.rnd.uniform(1000, 60000)
        self.buffer, self.bewaard = [], []

    def start(self, nieuwe_pagina=True):
        if nieuwe_pagina or not hasattr(self, "pagina_id"):
            self.nieuwe_pagina()
        self.reeks_id = uuid.uuid4().hex
        self.zaad = self.w.rnd.randrange(1 << 30)
        self.reeks_T0 = self.w.T
        self.ctx_T0 = self.w.T - self.w.rnd.uniform(10, 500)
        self.k, self.pauzes = 0, []
        self.verbind()
        self.neemt_op = True
        self._anker(0, breuk=False)
        self.volgend_anker = 5 * SR

    def verbind(self):
        o = self.w.ontv(self.ch)
        info = {"pagina_id": self.pagina_id, "ctx_rate": CTX}
        self.reeks_nr, volgend = o.registreer_reeks(self.reeks_id, info)
        self.verbonden = True
        self.klok_sync()
        # nasturen: alles van deze reeks vanaf 'volgend' (bewaard + buffer), op volgorde
        te_sturen = [m for m in self.bewaard + self.buffer]
        self.bewaard, self.buffer = [], []
        for soort, data, nr, L in te_sturen:
            if soort == "frame" and nr + L <= volgend:
                self.bewaard.append((soort, data, nr, L))
                continue
            self._stuur(soort, data, nr, L)

    def verbreek(self):
        self.verbonden = False

    def klok_sync(self, n=5):
        self.laatste_sync = self.w.T
        for _ in range(n):
            rtt = self.w.rnd.uniform(*self.rtt)
            b0 = self.perf()
            T_s = self.w.T + rtt / 2
            mono = T_s + self.w.s_off
            b1 = self.perf(self.w.T + rtt)
            self.w.acties(self.ch, self.w.ontv(self.ch).ontvang_tekst({
                "type": "klok", "pagina_id": self.pagina_id, "b_verzonden": b0, "b_ontvangen": b1,
                "s_mono_ms_pong": mono, "server_id_pong": self.w.server_id}))

    def pauze(self, fase):
        self._tekst({"type": "pauze", "fase": fase, "perf_ms": self.perf(), "pagina_id": self.pagina_id})
        if fase == "start":
            self.gepauzeerd_sinds = self.w.T
            self.neemt_op = False
        else:
            # opname gaat verder; de tijd van de pauze schuift alle volgende samples op
            weg = self.w.T - self.T_opname(self.k)
            self.pauzes.append((self.k, weg))
            self.neemt_op = True
            self._anker(self.k, breuk=True)

    def stop(self, reden="stop"):
        self._tekst({"type": "kanaal_stop", "reden": reden, "perf_ms": self.perf(), "pagina_id": self.pagina_id})
        self.neemt_op = False

    def neem_frame_op(self):
        L = self.frame
        k = self.k
        if self.verbonden and self.w.T - self.laatste_sync >= 15000:
            self.klok_sync(3)  # zoals de browser: elke 15 s (ook keep-alive)
        if k >= self.volgend_anker:
            self._anker(k, breuk=False)
            self.volgend_anker += 5 * SR
        data = OO.maak_frame(1, self.reeks_nr, k, pcm_voor(self.zaad, k, L))
        self.waarheid.append((self.reeks_id, k, self.T_opname(k), L))
        self.k += L
        onverstuurd = sum(m[3] for m in self.buffer if m[0] == "frame")
        if not self.verbonden and onverstuurd + L > self.buffer_max:
            self.verloren.add((self.reeks_id, k))
            return  # buffer vol: frame gaat verloren (nr loopt door)
        self._stuur("frame", data, k, L)

    def _anker(self, k, breuk):
        if self.zonder_ankers:
            return
        T_cap = self.T_opname(k)
        T_r = T_cap + self.in_lat + 3.0
        ctx = lambda T: (T - self.ctx_T0) / 1000.0  # noqa: E731
        anker = {"type": "anker", "reeks_nr": self.reeks_nr, "nr": float(k), "pagina_id": self.pagina_id,
                 "ctx_frame": round(ctx(T_cap + self.in_lat) * CTX), "ctx_rate": CTX,
                 "ots_ctx": ctx(T_r), "ots_perf": self.perf(T_r) + self.out_lat + self.w.rnd.uniform(-1, 1) * self.ots_ruis,
                 "out_lat_ms": self.out_lat, "in_lat_ms": self.in_lat if self.in_lat_bekend else None,
                 "perf_ontvangst": self.perf(T_r), "blok_ms": 128 / CTX * 1000, "breuk": breuk}
        self._tekst(anker)

    def _tekst(self, bericht):
        self._stuur("tekst", bericht, bericht.get("nr", 0), 0)

    def _stuur(self, soort, data, nr, L):
        if not self.verbonden:
            self.buffer.append((soort, data, nr, L))
            return
        o = self.w.ontv(self.ch)
        if soort == "frame":
            self.w.acties(self.ch, o.ontvang_frame(data))
            self.bewaard.append((soort, data, nr, L))
            grens = self.k - 120 * SR
            self.bewaard = [m for m in self.bewaard if m[2] + m[3] > grens]
        else:
            self.w.acties(self.ch, o.ontvang_tekst(data))

    # -- waarheid

