"""Controle van een selectie op de echte bestanden, vóór de eerste meting.

    python -m benchmark.controleer_set benchmark/sets/fleurs_tr_dev.json [--voorbeelden 8]

Toetst: audio-hashes, 16 kHz mono 16-bit, duur van de selectie = duur van het bestand, uitingen binnen het
bestand, geen lege referentie, referentie-hash; telt sprekers, uren en woorden; toont een vaste steekproef
(tekst + plek) om met de hand na te luisteren. De steekproef staat alleen op het scherm, niet in git.
"""

from __future__ import annotations

import argparse
import hashlib
import wave
from pathlib import Path

from .manifest import Selectie, controleer_audio, laad_referenties
from .normaliseer import woorden


def controleer(sel_pad: Path, data: str = None, voorbeelden: int = 8) -> dict:
    sel = Selectie.laden(sel_pad)
    paden = controleer_audio(sel, data)          # stopt bij een afwijkende hash
    refs = laad_referenties(sel, data)            # idem voor de tekst
    fouten = []
    for o in sel.opnames:
        with wave.open(str(paden[o.id])) as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
                fouten.append(f"{o.id}: geen 16 kHz mono 16-bit")
            duur = w.getnframes() / 16000
        if abs(duur - o.duur_s) > 0.01:
            fouten.append(f"{o.id}: duur {duur:.3f} s, selectie zegt {o.duur_s}")
    duur_van = {o.id: o.duur_s for o in sel.opnames}
    for u in sel.uitingen:
        if not refs[u.id].tekst.strip():
            fouten.append(f"{u.id}: lege referentie")
        if u.eind_s > duur_van[u.opname] + 0.05:
            fouten.append(f"{u.id}: eindigt na het bestand")
    n_woorden = sum(len(woorden(refs[u.id].tekst, u.taal)) for u in sel.uitingen)
    uit = {"set": sel.naam, "split": sel.split, "soort": sorted({u.soort for u in sel.uitingen}),
           "taal": sorted({u.taal for u in sel.uitingen}), "opnames": len(sel.opnames), "uitingen": len(sel.uitingen),
           "sprekers": len({u.spreker for u in sel.uitingen}), "uur": round(sum(duur_van.values()) / 3600, 2),
           "woorden": n_woorden, "fouten": fouten}
    print("\n".join(f"{k}: {v}" for k, v in uit.items() if k != "fouten"))
    print(f"fouten: {len(fouten)}", *fouten[:20], sep="\n  ")
    steek = sorted(sel.uitingen, key=lambda u: hashlib.sha256(u.id.encode()).hexdigest())[:voorbeelden]
    print("\nsteekproef om na te luisteren:")
    for u in steek:
        print(f"  {paden[u.opname]}  {u.begin_s:.2f}-{u.eind_s:.2f} s  | {refs[u.id].tekst}")
    return uit


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("set", type=Path)
    p.add_argument("--data")
    p.add_argument("--voorbeelden", type=int, default=8)
    a = p.parse_args()
    r = controleer(a.set, a.data, a.voorbeelden)
    raise SystemExit(1 if r["fouten"] else 0)


if __name__ == "__main__":
    main()
