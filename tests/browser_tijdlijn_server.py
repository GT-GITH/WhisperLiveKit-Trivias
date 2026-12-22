"""Echte browser tegen het echte /asr-eindpunt, zonder GPU: de server van Trivias met de
nep-AudioProcessor uit tests/test_server_tijdlijn.py (echte WAV-schrijver, echte ontvangst,
echt tijdlijnlogboek; geen spraakmodel) en de echte web-UI.

python tests/browser_tijdlijn_server.py <poort> [map-met-opnames-om-mee-te-beginnen]
Print de opnamemap; open http://127.0.0.1:<poort>/ in een browser. Geen microfoon nodig:
zie tests/browser_tijdlijn_stub.js (vervangt getUserMedia door een toongenerator, alleen
voor deze proef). Alleen voor 127.0.0.1; inloggen is in deze proefserver uitgeschakeld.
"""

import importlib.util
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("TRIVIAS_RECONNECT_GRACE_S", "20")  # proef: niet 5 minuten wachten
POORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
EERDER = sys.argv[2] if len(sys.argv) > 2 else None  # lezen vóór de import (die zet sys.argv)
HIER = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("server_tijdlijn_basis", HIER / "test_server_tijdlijn.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)

import uvicorn  # noqa: E402


class ProefProcessor(B.NepProcessor):
    """Schrijft naast de WAV ook een transcript: één regel per 2 s kanaaltijd ("toon i"),
    zodat de sessie in de UI te openen en terug te luisteren is (geen spraakmodel)."""

    _laatst = 0.0

    def schrijf_wav(self, forceer=False):
        # hooguit eens per seconde (anders herschrijft elk 2,7 ms-frame het hele bestand en
        # loopt de event-loop van de server tientallen seconden achter); bij stop altijd
        if not (forceer or self.is_stopping) and time.monotonic() - self._laatst < 1.0:
            return
        self._laatst = time.monotonic()
        super().schrijf_wav()
        ms = len(self.pcm) // 32
        segs = [{"id": f"refresh_{a}", "type": "segment_update", "state": "FINAL", "start_ms": a,
                 "end_ms": min(a + 1500, ms), "text_final": f"{self.ch} toon {a // 2000}",
                 "text_batch": f"{self.ch} toon {a // 2000}",
                 "verwerking": {"stap": "ververs", "run_id": "rtest", "herkomst_tekst": "ververs"},
                 "kwaliteit": {"regels_versie": "kwaliteit-1", "oordeel": "geen_bijzonderheden", "reden": None,
                               "redenen": [], "gevolg": "tekst_gebruikt", "signalen": {}}}
                for a in range(0, max(0, ms - 1500), 2000)]
        self._wav_path.with_suffix(".json").write_text(json.dumps(segs), encoding="utf-8")

    async def cleanup(self):
        self.schrijf_wav(forceer=True)


B.S.AudioProcessor = ProefProcessor
if EERDER:  # eerdere proefopnames (kopie) weer openen
    import shutil
    shutil.copytree(EERDER, B.REC, dirs_exist_ok=True)

print("opnamemap:", B.REC, flush=True)
uvicorn.run(B.S.app, host="127.0.0.1", port=POORT, log_level="warning", lifespan="off")
