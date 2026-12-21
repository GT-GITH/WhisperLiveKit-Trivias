"""Ontvangst van audioframes per kanaal: opnamenummer controleren, dubbels en gaten
herkennen, tijdlijnlogboek bijhouden. Beslist alleen WAT er naar de WAV mag, nooit hoe
er wordt getranscribeerd.

Frame (PCM-modus, gate_framed): `[1 byte vlag][uint16 reeks_nr][uint32 opnamenummer][s16le PCM]`
(little-endian, 7 bytes kop). Berichten van precies 1 byte zijn stuurberichten (vlag 2 =
pauze-flush, 3 = WAV-flush) en gaan ongewijzigd door.

- reeks_nr: door de server toegekend bij het aanmelden van een opnamereeks (de browser
  meldt een UUID per start van de microfoon; zie registreer_reeks). Ondubbelzinnig over
  verversen en serverherstarts heen: het logboek legt nummer en UUID samen vast.
- opnamenummer: index (16 kHz-samples, na resamplen) van het eerste sample van dit frame
  binnen de reeks, toegekend bij de OPNAME. Buffering, opnieuw versturen en vertraging
  veranderen het dus niet.

Regels:
- sluit aan op wat er van de reeks al staat      -> schrijven
- springt vooruit binnen de reeks                -> exact sampleverlies: gat in het logboek,
                                                    naad voor de ASR, daarna schrijven
- (deels) al geschreven                          -> vergelijken met wat er staat: gelijk = dubbel
                                                    (overslaan), anders = conflict (apart bewaren)
- valt in een eerder gat of hoort bij een eerdere,
  al afgesloten reeks                            -> apart bewaren (de WAV is alleen aanvullend)
- nieuwe reeks                                   -> nieuw stuk; naad als de WAV al audio heeft
Nooit wordt audio weggegooid: wat niet in de WAV kan, gaat naar het apart-bestand.

Write-ahead: de regel 'stuk' (begin van een aaneengesloten stuk WAV) staat in het logboek
vóórdat de audio wordt doorgegeven. Na een crash herstelt de ontvangst haar stand uit het
logboek + de werkelijke lengte van de WAV (__init__ met wav_samples).
"""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from whisperlivekit import tijdlijn_log

KOP = struct.Struct("<BHI")
KOP_BYTES = KOP.size  # 7
SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2
RING_S = 150          # ruim boven de 120 s die de browser na verzenden bewaart
APART_FLUSH_SAMPLES = SAMPLE_RATE  # apart-audio uiterlijk per seconde wegschrijven


def maak_frame(vlag: int, reeks_nr: int, nr: int, pcm: bytes) -> bytes:
    """Hulpje voor clients en tests (de browser bouwt hetzelfde in app.js)."""
    return KOP.pack(vlag, reeks_nr, nr) + pcm


class KanaalOntvangst:
    def __init__(self, session_id: str, channel_id: str, wav_samples: int = 0,
                 root: Optional[Path] = None, ring_s: int = RING_S):
        self.sid, self.ch, self.root = session_id, channel_id, root
        self.wav_samples = int(wav_samples)       # wat er werkelijk in de WAV staat
        self.reeksen: Dict[str, int] = {}         # uuid -> reeks_nr
        self.reeks_uuid: Dict[int, str] = {}
        self.stukken: List[Dict[str, int]] = []   # [{reeks, nr, wav}] op volgorde van wav
        self.huidig: Optional[int] = None         # reeks waarin nu geschreven wordt
        self._ring = bytearray()
        self._ring_start = self.wav_samples       # wav-sample van _ring[0]
        self._ring_max = int(ring_s * SAMPLE_RATE * BYTES_PER_SAMPLE)
        self._ankers_gezien: set = set()
        self._naden_wacht: List[Tuple[int, float]] = []  # (reeks, nr) breuk nog niet bereikt
        self._dubbel: Optional[Dict[str, Any]] = None    # lopende reeks dubbels (samengevat)
        self._apart: Optional[Dict[str, Any]] = None     # lopend apart-stuk
        self._apart_pcm = bytearray()
        self.waarschuwingen: List[str] = []
        self._herstel()

    # ------------------------------------------------------------------ herstel
    def _herstel(self) -> None:
        regels, waarsch = tijdlijn_log.lees(self.sid, self.root)
        self.waarschuwingen.extend(waarsch)
        stukken = []
        for r in regels:
            if r.get("ch") != self.ch:
                continue
            if r["t"] == "reeks":
                self.reeksen[r["reeks_id"]] = int(r["reeks_nr"])
                self.reeks_uuid[int(r["reeks_nr"])] = r["reeks_id"]
            elif r["t"] == "stuk":
                stukken.append({"reeks": int(r["reeks_nr"]), "nr": int(r["nr"]), "wav": int(r["wav"])})
        geldig = [s for s in stukken if s["wav"] < self.wav_samples]
        vervallen = [s for s in stukken if s["wav"] >= self.wav_samples]
        self.stukken = sorted(geldig, key=lambda s: s["wav"])
        if self.stukken:
            self.huidig = self.stukken[-1]["reeks"]
        if vervallen:
            # Logboek liep voor op de WAV (crash tussen logregel en audio): vastleggen.
            tijdlijn_log.schrijf(self.sid, {"t": "herstel", "ch": self.ch, "wav": self.wav_samples,
                                            "vervallen_stukken": vervallen}, self.root)
        if self.wav_samples and not self.stukken:
            self.waarschuwingen.append("WAV heeft audio zonder stuk in het logboek")

    # --------------------------------------------------------------- boekhouding
    def _lengte(self, i: int) -> int:
        nxt = self.stukken[i + 1]["wav"] if i + 1 < len(self.stukken) else self.wav_samples
        return nxt - self.stukken[i]["wav"]

    def intervallen(self, reeks: int) -> List[Tuple[int, int, int]]:
        """Geschreven stukken van een reeks: [(nr_van, nr_tot, wav_van)]."""
        return [(s["nr"], s["nr"] + self._lengte(i), s["wav"])
                for i, s in enumerate(self.stukken) if s["reeks"] == reeks]

    def eind(self, reeks: int) -> Optional[int]:
        iv = self.intervallen(reeks)
        return max(b for _a, b, _w in iv) if iv else None

    def nr_naar_wav(self, reeks: int, nr: float) -> Optional[int]:
        for a, b, w in self.intervallen(reeks):
            if a <= nr <= b:
                return w + int(round(nr - a))
        return None

    def volgend_nr(self, reeks: int) -> int:
        e = self.eind(reeks)
        return e if e is not None else 0

    # ---------------------------------------------------------------- aanmelden
    def registreer_reeks(self, reeks_id: str, info: Optional[Dict[str, Any]] = None) -> Tuple[int, int]:
        """(reeks_nr, volgend_nr). Een bekende UUID krijgt haar eigen nummer terug."""
        if reeks_id in self.reeksen:
            nr = self.reeksen[reeks_id]
            return nr, self.volgend_nr(nr)
        nr = max(self.reeks_uuid, default=0) + 1
        self.reeksen[reeks_id] = nr
        self.reeks_uuid[nr] = reeks_id
        tijdlijn_log.schrijf(self.sid, {"t": "reeks", "ch": self.ch, "reeks_nr": nr,
                                        "reeks_id": reeks_id, **(info or {})}, self.root)
        return nr, 0

    # ------------------------------------------------------------------- frames
    def ontvang_frame(self, message: bytes) -> List[Tuple[str, Any]]:
        """Acties voor de server, op volgorde: ("naad", wav_ms) en ("audio", bytes) waarbij
        bytes = [vlag] + PCM, het bestaande formaat van AudioProcessor.process_audio."""
        if len(message) == 1:
            return [("audio", bytes(message))]  # stuurbericht
        if len(message) < KOP_BYTES:
            self._log({"t": "fout", "soort": "frame_te_kort", "bytes": len(message)})
            return []
        vlag, reeks, n = KOP.unpack_from(message)
        pcm = bytes(message[KOP_BYTES:])
        if len(pcm) % BYTES_PER_SAMPLE:
            self._log({"t": "fout", "soort": "halve_sample", "reeks_nr": reeks, "nr": n})
            pcm = pcm[:-1]
        L = len(pcm) // BYTES_PER_SAMPLE
        if L == 0:
            return []
        if reeks not in self.reeks_uuid:
            self._naar_apart("onbekende_reeks", reeks, n, pcm)
            return []

        acties: List[Tuple[str, Any]] = []
        eind = self.eind(reeks)
        einde_frame = n + L
        # 1+2: wat onder het eind van de reeks valt: al geschreven (vergelijken) of in een gat.
        if eind is not None and n < eind:
            self._vergelijk(reeks, n, min(einde_frame, eind), pcm)
        if eind is not None and einde_frame <= eind:
            return acties
        # 3: nieuw voor deze reeks.
        b0 = n if eind is None else max(n, eind)
        nieuw = pcm[(b0 - n) * BYTES_PER_SAMPLE:]
        if eind is not None and reeks != self.huidig:
            # Een al afgesloten reeks (er is sindsdien in een andere geschreven).
            self._naar_apart("oude_reeks", reeks, b0, nieuw)
            return acties
        self._sluit_dubbel()
        self._sluit_apart()
        if eind is None or b0 > eind:
            regel = {"t": "stuk", "ch": self.ch, "reeks_nr": reeks, "nr": b0, "wav": self.wav_samples}
            if eind is not None:
                regel["gat_samples"] = b0 - eind          # exact verlies binnen de reeks
            elif self.huidig is not None and self.huidig != reeks:
                regel["vorige_reeks"] = self.huidig        # duur volgt uit de klokken
            tijdlijn_log.schrijf(self.sid, regel, self.root)  # write-ahead
            if self.wav_samples > 0:
                acties.append(("naad", self.wav_samples * 1000 // SAMPLE_RATE))
            self.stukken.append({"reeks": reeks, "nr": b0, "wav": self.wav_samples})
            self.huidig = reeks
        acties.append(("audio", bytes([vlag]) + nieuw))
        self._ring_toevoegen(nieuw)
        self.wav_samples += len(nieuw) // BYTES_PER_SAMPLE
        acties.extend(self._wachtende_naden())
        return acties

    def _vergelijk(self, reeks: int, n: int, tot: int, pcm: bytes) -> None:
        """Frame begint bij nr n; [n, tot) ligt onder het eind van de reeks: per deel
        vergelijken met wat er al staat, of (in een eerder gat) apart bewaren."""
        pos = n
        for a, b, w in self.intervallen(reeks):
            if b <= pos or a >= tot:
                continue
            if a > pos:  # gat vóór dit interval
                self._naar_apart("laat", reeks, pos, pcm[(pos - n) * 2:(a - n) * 2])
                pos = a
            hi = min(b, tot)
            stuk = pcm[(pos - n) * 2:(hi - n) * 2]
            bestaand = self._uit_ring(w + (pos - a), len(stuk) // 2)
            if bestaand is None:
                self._tel_dubbel(reeks, pos, hi, vergeleken=False)
            elif bestaand == stuk:
                self._tel_dubbel(reeks, pos, hi, vergeleken=True)
            else:
                self._sluit_dubbel()
                self._naar_apart("conflict", reeks, pos, stuk, wav=w + (pos - a))
            pos = hi
        if pos < tot:
            self._naar_apart("laat", reeks, pos, pcm[(pos - n) * 2:(tot - n) * 2])

    # ---------------------------------------------------------------- tekstberichten
    def ontvang_tekst(self, bericht: Dict[str, Any]) -> List[Tuple[str, Any]]:
        soort = bericht.get("type")
        if soort == "anker":
            sleutel = (bericht.get("reeks_nr"), bericht.get("nr"))
            if sleutel in self._ankers_gezien:
                return []
            self._ankers_gezien.add(sleutel)
            velden = {k: v for k, v in bericht.items() if k != "type"}
            self._log({"t": "anker", **velden})
            if bericht.get("breuk"):
                self._naden_wacht.append((int(bericht["reeks_nr"]), float(bericht["nr"])))
                return self._wachtende_naden()
            return []
        if soort in ("klok", "pauze", "kanaal_stop"):
            self._log({"t": soort, **{k: v for k, v in bericht.items() if k != "type"}})
        return []

    def _wachtende_naden(self) -> List[Tuple[str, Any]]:
        acties, rest = [], []
        for reeks, nr in self._naden_wacht:
            e = self.eind(reeks)
            if e is not None and nr <= e:
                w = self.nr_naar_wav(reeks, nr)
                if w is not None and w > 0:
                    acties.append(("naad_pauze", w * 1000 // SAMPLE_RATE))
            elif e is None or reeks == self.huidig:
                rest.append((reeks, nr))
        self._naden_wacht = rest
        return acties

    # ---------------------------------------------------------------- ring
    def _ring_toevoegen(self, pcm: bytes) -> None:
        self._ring.extend(pcm)
        over = len(self._ring) - self._ring_max
        # In grote happen inkorten (niet per frame): vooraan wissen kopieert de hele ring.
        if over > SAMPLE_RATE * BYTES_PER_SAMPLE * 10:
            over += over % 2
            del self._ring[:over]
            self._ring_start += over // BYTES_PER_SAMPLE

    def _uit_ring(self, wav: int, n: int) -> Optional[bytes]:
        a = (wav - self._ring_start) * BYTES_PER_SAMPLE
        if a < 0 or a + n * BYTES_PER_SAMPLE > len(self._ring):
            return None
        return bytes(self._ring[a:a + n * BYTES_PER_SAMPLE])

    # ---------------------------------------------------------------- samenvatten
    def _tel_dubbel(self, reeks: int, van: int, tot: int, vergeleken: bool) -> None:
        d = self._dubbel
        if d is None or d["reeks_nr"] != reeks or d["tot_nr"] != van:
            self._sluit_dubbel()
            d = self._dubbel = {"reeks_nr": reeks, "van_nr": van, "tot_nr": van,
                                "vergeleken": 0, "niet_vergeleken": 0}
        d["tot_nr"] = tot
        d["vergeleken" if vergeleken else "niet_vergeleken"] += tot - van

    def _sluit_dubbel(self) -> None:
        if self._dubbel:
            self._log({"t": "dubbel", **self._dubbel})
            self._dubbel = None

    def _naar_apart(self, soort: str, reeks: int, nr: int, pcm: bytes, wav: Optional[int] = None) -> None:
        if not pcm:
            return
        a = self._apart
        if a is None or a["soort"] != soort or a["reeks_nr"] != reeks or a["nr"] + a["samples"] != nr:
            self._sluit_apart()
            a = self._apart = {"soort": soort, "reeks_nr": reeks, "nr": nr, "samples": 0}
            if wav is not None:
                a["wav"] = wav
        self._apart_pcm.extend(pcm)
        a["samples"] += len(pcm) // BYTES_PER_SAMPLE
        if a["samples"] >= APART_FLUSH_SAMPLES:
            self._sluit_apart()

    def _sluit_apart(self) -> None:
        if not self._apart:
            return
        data = bytes(self._apart_pcm)
        pos = tijdlijn_log.voeg_apart_toe(self.sid, self.ch, data, self.root)
        self._log({"t": "apart", **self._apart, "apart_byte": pos,
                   "sha256": hashlib.sha256(data).hexdigest()})
        self._apart, self._apart_pcm = None, bytearray()

    def sluit(self) -> None:
        """Lopende samenvattingen wegschrijven (bij Stop, onderbreking of opruimen)."""
        self._sluit_dubbel()
        self._sluit_apart()

    def _log(self, regel: Dict[str, Any]) -> None:
        regel.setdefault("ch", self.ch)
        tijdlijn_log.schrijf(self.sid, regel, self.root, fsync=regel["t"] in ("stuk", "reeks", "apart"))
