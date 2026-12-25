"""De echte Trivias-server en web-UI met een nep-taalmodel voor de contextcontrole, voor handmatige proeven en
schermafbeeldingen. Geen spraakmodel, geen GPU, geen extern taalmodel: Ververs schrijft een vast fictief
gehoor (tests/test_server_contextcontrole.py), het 'taalmodel' antwoordt uit een vaste tabel.

python tests/browser_context_server.py <poort> [vertraging_per_vraag_s] [advies|automatisch]
Open http://127.0.0.1:<poort>/ . Alleen voor 127.0.0.1; inloggen is in deze proefserver uitgeschakeld.
Fictieve tekst; de WAV's zijn stilte.
"""

import importlib.util
import json
import sys
import time
from pathlib import Path

POORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8766
VERTRAGING = float(sys.argv[2]) if len(sys.argv) > 2 else 0.0
MODUS = sys.argv[3] if len(sys.argv) > 3 else "advies"
HIER = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("server_context_basis", HIER / "test_server_contextcontrole.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)

import uvicorn  # noqa: E402

GOED, AANDACHT = B.GOED, B.AANDACHT
# Fictief gehoor: medewerker (nl), tolk (nl/tr), aanvrager (tr). Een paar herkenningsfouten erin.
B.KANALEN.clear()
B.KANALEN.update({
    "employee": ("nl", [
        (0, 2600, "Goedemiddag. Ik stel u vandaag vragen over uw reis.", GOED),
        (9000, 11800, "Was u niet boon om aangehouden te worden?", GOED),
        (20000, 22500, "Waar bent u geboren?", GOED),
        (28000, 30500, "Had u een paspoort bij u?", GOED),
        (37000, 39500, "Met wie woon je nu in Eskiseer?", GOED),
    ]),
    "interpreter": ("nl", [
        (3000, 5500, "Size bugün yolculuğunuz hakkında sorular soracağım.", GOED),
        (12000, 14500, "Gözaltına alınmaktan korkmadınız mı?", GOED),
        (17000, 19500, "Ik was heel bang, ik ben niet gegaan.", GOED),
        (23000, 25000, "Nerede doğdunuz?", GOED),
        (26000, 27800, "Ik ben geboren in Ismeer.", GOED),
        (31000, 33000, "Pasaportunuz yanınızda mıydı?", GOED),
        (35000, 36800, "Nee, ik had geen paspoort.", GOED),
    ]),
    "foreign_tr": ("tr", [
        (6000, 8500, "Anladım.", GOED),
        (15000, 16800, "Çok korktum, gitmedim.", GOED),
        (25200, 25900, "İzmir'de doğdum.", GOED),
        (33200, 34800, "Pasaportum yoktu.", AANDACHT),
    ]),
})
B.ANTWOORDEN.clear()
B.ANTWOORDEN.update({
    "Was u niet boon om aangehouden te worden?": '{"meldingen":[{"stuk":"boon","voorstel":"bang"}]}',
    "Met wie woon je nu in Eskiseer?": '{"meldingen":[{"stuk":"woon je nu","voorstel":"woonden wij toen"},'
                                       '{"stuk":"Eskiseer","voorstel":"Eskişehir"}]}',
    "Ik ben geboren in Ismeer.": '{"meldingen":[{"stuk":"Ismeer","voorstel":"Izmir"}]}',
    "Çok korktum, gitmedim.": '{"meldingen":[{"stuk":"gitmedim","voorstel":"gitmedin"}]}',
    "Pasaportum yoktu.": '{"meldingen":[{"stuk":"yoktu","voorstel":"vardı"}]}',
})


class TraagAdapter(B.NepAdapter):
    def vraag(self, opdracht):
        time.sleep(VERTRAGING)
        return super().vraag(opdracht)


B.zet_model(TraagAdapter())
B.S._context_inst["max_parallel"] = 1
B.S._context_inst["modus"] = MODUS
B.S._context_inst["herbeoordeel_na_s"] = 5.0
# stilte i.p.v. testbytes
_oud = B.maak_sessie


def maak(nr):
    sid = _oud(nr)
    for p in B.REC.glob(f"session_{sid}_*.wav"):
        import wave
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)  # noqa: E702
            w.writeframes(b"\0\0" * 16000 * 40)
    meta_p = B.REC / f"session_{sid}.meta.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    meta["external_references"] = {"case_ref": f"FICTIEF-{nr:03d}", "person_ref": None}
    meta_p.write_text(json.dumps(meta), encoding="utf-8")
    return sid


for nr in (1, 2):
    sid = maak(nr)
    print("sessie:", sid, flush=True)
print("opnamemap:", B.REC, flush=True)
print("Ververs (start de contextcontrole): POST /sessions/<id>/refresh_transcript", flush=True)
B.client.__exit__(None, None, None)
B.S._context_werker_taak = None  # de werker hoort bij de event-loop van uvicorn, niet bij die van de testclient
uvicorn.run(B.S.app, host="127.0.0.1", port=POORT, log_level="warning", lifespan="off")
