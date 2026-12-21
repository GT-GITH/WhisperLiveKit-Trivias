"""AMI (CC BY 4.0) voor ijking en validatie van de virtuele gehoorkamer.

Keuze (2026-12-21, herzien op verzoek opdrachtgever), strikt gescheiden; elke AMI-reeks heeft eigen deelnemers,
dus ook gescheiden op deelnemer:
- ijking (staan al op het RunPod-netwerkvolume, /workspace/ami, volledige vergaderingen):
    ES2004a (Edinburgh, 2 v 2 m), ES2011a (Edinburgh, 4 v), IS1008a (IDIAP, 2 v 2 m), IS1009a (IDIAP, 4 v)
- validatie (nog op te halen van de officiële AMI-server, eerste `MINUTEN` minuten):
    ES2006a (Edinburgh, 3 v 1 m), ES2007a (Edinburgh, 2 v 2 m), IS1006a (IDIAP, 1 v 3 m, veel door elkaar),
    IS1007a (IDIAP, 4 m)
TNO (TS) heeft geen dasspelden en valt af; ES2002a (headset slecht gedragen) en ES2005a (begin ontbreekt)
volgens de AMI-lijst met opnameproblemen ook.

Per vergadering: 4 headsets + 4 dasspelden (Lapel), alleen de eerste `MINUTEN` minuten (HTTP-bereik), zodat het
geheel onder ±1 GB blijft. Audio buiten git: <datamap>/ami_bron/audio/<vergadering>/.
"""

from __future__ import annotations

import glob
import json
import struct
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

IJKING = ("ES2004a", "ES2011a", "IS1008a", "IS1009a")
VALIDATIE = ("ES2006a", "ES2007a", "IS1006a", "IS1007a")
MINUTEN = 10
SPIEGEL = "https://groups.inf.ed.ac.uk/ami/AMICorpusMirror/amicorpus"
SR = 16000


def bronmap(data=None) -> Path:
    from benchmark.manifest import datamap
    return datamap(data) / "ami_bron"


def _kanalen(m: str) -> List[str]:
    return [f"Headset-{i}" for i in range(4)] + [f"Lapel-{i}" for i in range(4)]


def _herstel_kop(pad: Path) -> None:
    """Na een gedeeltelijke download klopt de lengte in de WAV-kop niet meer: zet RIFF- en data-grootte goed."""
    b = bytearray(pad.read_bytes())
    i = b.find(b"data")
    if b[:4] != b"RIFF" or i < 0:
        raise ValueError(f"{pad}: geen WAV")
    n = len(b) - (i + 8)
    n -= n % 2
    del b[i + 8 + n:]
    struct.pack_into("<I", b, 4, len(b) - 8)
    struct.pack_into("<I", b, i + 4, n)
    pad.write_bytes(bytes(b))


def ophalen(vergaderingen=VALIDATIE, minuten: int = MINUTEN, data=None, pogingen: int = 1,
            wacht_s: int = 600) -> Dict[str, str]:
    """Haalt per kanaal de eerste `minuten` op. Herhaalt bij 503 (server tijdelijk dicht). Geeft {bestand: sha256}."""
    import hashlib
    doel = bronmap(data) / "audio"
    grens = 4096 + minuten * 60 * SR * 2
    hashes = {}
    for poging in range(pogingen):
        open_ = []
        for m in vergaderingen:
            for k in _kanalen(m):
                p = doel / m / f"{m}.{k}.wav"
                if p.exists():
                    continue
                p.parent.mkdir(parents=True, exist_ok=True)
                req = urllib.request.Request(f"{SPIEGEL}/{m}/audio/{m}.{k}.wav", headers={"Range": f"bytes=0-{grens - 1}",
                                                                                     "User-Agent": "trivias-benchmark"})
                try:
                    with urllib.request.urlopen(req, timeout=120) as r:
                        tmp = p.with_suffix(".deel")
                        tmp.write_bytes(r.read())
                    _herstel_kop(tmp)
                    tmp.replace(p)
                    print("ok", p.name, p.stat().st_size, flush=True)
                except Exception as e:  # noqa: BLE001
                    open_.append(f"{m}.{k}")
                    print("nog niet", m, k, e, flush=True)
        if not open_:
            break
        if poging + 1 < pogingen:
            time.sleep(wacht_s)
    for p in sorted(doel.glob("*/*.wav")):
        hashes[f"{p.parent.name}/{p.name}"] = hashlib.sha256(p.read_bytes()).hexdigest()
    (bronmap(data) / "audio_hashes.json").write_text(json.dumps(hashes, indent=1), encoding="utf-8")
    return hashes


# --------------------------------------------------------------------------- inlezen
@dataclass
class Spreker:
    agent: str        # A..D
    kanaal: int       # Headset-<kanaal> / Lapel-<kanaal>
    persoon: str      # global_name
    woorden: List[Tuple[float, float, str]]


def sprekers(m: str, data=None) -> Dict[str, Spreker]:
    ann = bronmap(data) / "ann"
    root = ET.parse(ann / "corpusResources" / "meetings.xml").getroot()
    meet = next(x for x in root.iter("meeting") if x.get("observation") == m)
    uit = {}
    for s in meet.iter("speaker"):
        a = s.get("nxt_agent")
        w = []
        for e in ET.parse(ann / "words" / f"{m}.{a}.words.xml").getroot():
            if e.tag == "w" and e.get("starttime") and e.get("endtime") and e.get("punc") != "true":
                w.append((float(e.get("starttime")), float(e.get("endtime")), e.text or ""))
        uit[a] = Spreker(a, int(s.get("channel")), s.get("global_name"), w)
    return uit


def lees(pad: Path) -> np.ndarray:
    import wave
    with wave.open(str(pad)) as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (SR, 1, 2):
            raise ValueError(f"{pad}: geen 16 kHz mono 16 bit")
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def audio(m: str, soort: str, data=None) -> Dict[str, np.ndarray]:
    """{agent: signaal} voor soort 'Headset' of 'Lapel'."""
    sp = sprekers(m, data)
    return {a: lees(bronmap(data) / "audio" / m / f"{m}.{soort}-{s.kanaal}.wav") for a, s in sp.items()}


def deelnemers_gescheiden(data=None) -> bool:
    ij = {s.persoon for m in IJKING for s in sprekers(m, data).values()}
    va = {s.persoon for m in VALIDATIE for s in sprekers(m, data).values()}
    return not (ij & va)


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    h = ophalen(pogingen=n)
    print(len(h), "bestanden")
