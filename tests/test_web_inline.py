"""De pagina zoals de server hem uitlevert (alles inline) moet geldige JavaScript zijn, en de
ingesloten worklet/worker-code moet byte-voor-byte gelijk zijn aan de bronbestanden.

Gevonden met de browserproef (F3): de worker stond in een template-literal; een backtick in
commentaar brak de hele pagina. Standalone: python tests/test_web_inline.py (node nodig voor
de syntaxcontrole; zonder node alleen de inhoudscontrole).
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "whisperlivekit" / "web_trivias"
sys.path.insert(0, str(WEB))
import web_interface  # noqa: E402

# de bestanden rechtstreeks uit de map (het pakket importeren laadt de hele ASR-stapel)
web_interface.resources.files = lambda _pkg: WEB


def _module():
    html = web_interface.get_inline_ui_html()
    m = re.search(r'<script type="module">\n(.*)\n</script>', html, re.S)
    assert m, "geen inline module in de pagina"
    return m.group(1)


def test_ingesloten_code_gelijk_aan_bron():
    js = _module()
    for naam, var in (("pcm_worklet.js", "workletBlob"), ("recorder_worker.js", "workerBlob")):
        m = re.search(rf"const {var} = new Blob\(\[(\".*?\")\], \{{ type", js, re.S)
        assert m, f"{naam}: niet ingesloten"
        assert json.loads(m.group(1)) == (WEB / naam).read_text(encoding="utf-8"), f"{naam}: inhoud wijkt af"
    print("OK   worklet en worker ongewijzigd ingesloten")


def test_pagina_is_geldige_javascript():
    node = shutil.which("node")
    if not node:
        print("OVERGESLAGEN: node niet gevonden")
        return
    js = _module()
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "pagina.mjs"
        p.write_text(js, encoding="utf-8")
        r = subprocess.run([node, "--check", str(p)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[:2000]
        # en de ingesloten worker zelf
        for var in ("workletBlob", "workerBlob"):
            code = json.loads(re.search(rf"const {var} = new Blob\(\[(\".*?\")\], \{{ type", js, re.S).group(1))
            q = Path(d) / f"{var}.js"
            q.write_text(code, encoding="utf-8")
            r = subprocess.run([node, "--check", str(q)], capture_output=True, text=True)
            assert r.returncode == 0, (var, r.stderr[:2000])
    print("OK   uitgeleverde pagina en ingesloten worker zijn geldige JavaScript")


if __name__ == "__main__":
    test_ingesloten_code_gelijk_aan_bron()
    test_pagina_is_geldige_javascript()
