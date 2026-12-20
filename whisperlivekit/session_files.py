"""Welke bestanden op schijf horen bij een sessie -- één plek, gebruikt bij het verwijderen.

Elk sessiebestand heet `session_<id>_...` of `session_<id>....` (opname, transcript, meta,
correcties, vertaalvergelijking, versies, bewaarde incrementele transcripten). Verwijderen
zoekt op die naam in plaats van op een lijstje soorten: een nieuw soort bestand kan dan niet
ongemerkt achterblijven, zoals met de vertaalvergelijking gebeurde (tot 2026-12-20; dat
bestand bevat de tekst van het hele gehoor).

Inventaris van achterblijvers (alleen lezen, verwijdert niets):

    python whisperlivekit/session_files.py [recordings-map]

Puur Python, los te testen: tests/test_session_files.py.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List

RECORDINGS_DIR = Path("recordings")
SUBDIRS = ("incremental", "versions")
_NAME_RE = re.compile(r"^session_([0-9a-fA-F-]{8,64})[_.]")


def _dirs(root: Path) -> List[Path]:
    return [d for d in (root, *(root / s for s in SUBDIRS)) if d.is_dir()]


def session_files(session_id: str, root: Path = None) -> List[Path]:
    """Alle bestanden van deze sessie. De aanroeper heeft session_id al gevalideerd."""
    root = root or RECORDINGS_DIR
    return sorted(p for d in _dirs(root) for p in d.iterdir()
                  if p.is_file() and (m := _NAME_RE.match(p.name)) and m.group(1) == session_id)


def leftovers(root: Path = None) -> Dict[str, List[Path]]:
    """Sessies waarvan de opname én het transcript weg zijn, maar waarvan nog iets op schijf
    staat: {session_id: [bestanden]}. Alleen lezen."""
    root = root or RECORDINGS_DIR
    per_sessie: Dict[str, List[Path]] = {}
    for d in _dirs(root):
        for p in d.iterdir():
            m = _NAME_RE.match(p.name)
            if m and p.is_file():
                per_sessie.setdefault(m.group(1), []).append(p)

    def is_source(p: Path) -> bool:
        return p.parent == root and (p.suffix == ".wav" or (p.suffix == ".json" and not p.name.endswith(".meta.json")))

    return {sid: sorted(ps) for sid, ps in sorted(per_sessie.items()) if not any(map(is_source, ps))}


if __name__ == "__main__":
    map_ = Path(sys.argv[1]) if len(sys.argv) > 1 else RECORDINGS_DIR
    if not map_.is_dir():
        sys.exit(f"map niet gevonden: {map_}")
    alle = [p for p in map_.iterdir() if p.name.endswith(".tolkcontrole.jsonl")]
    over = leftovers(map_)
    print(f"{map_.resolve()}: {len(alle)} bestand(en) van vertaalvergelijkingen, "
          f"{len(over)} sessie(s) zonder opname en transcript. Er is niets verwijderd.")
    for sid, ps in over.items():
        print(sid)
        for p in ps:
            print(f"  {p.relative_to(map_)}  {p.stat().st_size} bytes")
