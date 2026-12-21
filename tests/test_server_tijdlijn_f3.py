"""F3 via de echte server-eindpunten: transcript op sessietijd, onderbrekingen op hun plek,
afspelen op sessietijd, gehoorverslag met kloktijd, manifest + integriteitscontrole van de
tijdlijn, en veroudering van het definitieve transcript.

Standalone: python tests/test_server_tijdlijn_f3.py (nodig: fastapi, httpx, python-docx).
De sessie wordt in een apart proces door de simulator gemaakt (tests/tijdlijn_sessie_maken.py):
tolk-kanaal met een verversde pagina (20 s audio ontbreekt, berekend) en een pauze van 40 s.
"""

import importlib.util
import io
import json
import os
import subprocess
import sys
import wave
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

HIER = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("server_tijdlijn_basis", HIER / "test_server_tijdlijn.py")
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)  # zet de testserver op (geen tests uitgevoerd)
S, client, REC = B.S, B.client, B.REC

SID = "11111111-2222-3333-4444-555555555555"
uit = subprocess.run([sys.executable, str(HIER / "tijdlijn_sessie_maken.py"), str(REC), SID],
                     capture_output=True, text=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=True)
GEMAAKT = json.loads(uit.stdout)
TOLK = GEMAAKT["kanalen"]["interpreter"]
GAT = [o for o in TOLK["onderbrekingen"] if o["soort"] == "ontbreekt"][0]


def transcript():
    r = client.get(f"/sessions/{SID}/transcript?channel_id=all")
    assert r.status_code == 200, r.text
    return r.json()


def test_transcript_op_sessietijd():
    d = transcript()
    segs = d["segments"]
    sleutel = [s["sessie_start_ms"] for s in segs]
    assert sleutel == sorted(sleutel), "niet chronologisch op sessietijd"
    by = {s["text_final"]: s for s in segs}
    eind0, begin1 = by["interpreter eind stuk 0"], by["interpreter begin stuk 1"]
    # grenzen: het segment dat op de naad eindigt, eindigt vóór de onderbreking
    assert eind0["sessie_end_ms"] == round(TOLK["stukken"][0]["sessie_tot_ms"], 1), eind0
    assert begin1["sessie_start_ms"] == round(TOLK["stukken"][1]["sessie_van_ms"], 1), begin1
    assert eind0["end_ms"] == begin1["start_ms"], "kanaaltijd blijft de sleutel naar de audio"
    gat = next(s for s in segs if s["id"].startswith("gap_") and s["channel_id"] == "interpreter")
    assert (gat["sessie_start_ms"], gat["sessie_end_ms"]) == (GAT["sessie_van_ms"], GAT["sessie_tot_ms"]), gat
    i = {id(s): n for n, s in enumerate(segs)}
    assert i[id(eind0)] < i[id(gat)] < i[id(begin1)], "markering niet tussen de twee stukken"
    # de werkgever-tekst van 30-50 s staat tussen de tolkstukken in (chronologisch, niet per kanaal)
    tussen = [s for s in segs[i[id(eind0)] + 1:i[id(begin1)]] if s["channel_id"] == "employee"]
    assert all(GAT["sessie_van_ms"] <= s["sessie_start_ms"] <= GAT["sessie_tot_ms"] for s in tussen), tussen
    tl = d["tijdlijn"]
    assert tl["tijdlijn_sha256"] == GEMAAKT["tijdlijn_sha256"] and not tl["zonder_logboek"]
    assert len(tl["pauzes"]) == 1 and 39000 < tl["pauzes"][0]["sessie_tot_ms"] - tl["pauzes"][0]["sessie_van_ms"] < 41000
    soorten = [v["soort"] for v in tl["kanalen"]["interpreter"]["vakken"]]
    assert soorten == ["opgenomen", "ontbreekt", "opgenomen", "pauze", "opgenomen"], soorten
    assert all(s["tijd_bron"] == "gemeten" and s["tijd_onzekerheid_ms"] is not None for s in segs if not s.get("gap"))
    assert d["duration_ms"] == int(round(tl["sessie_eind_ms"]))
    print("OK   transcript op sessietijd, grenzen en markering op hun plek")


def _mix(start, eind, kanalen="interpreter"):
    r = client.get(f"/audio-mix/{SID}?channels={kanalen}&tijd=sessie&start_ms={start}&end_ms={eind}")
    assert r.status_code == 200, r.text
    with wave.open(io.BytesIO(r.content)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def test_afspelen_op_sessietijd():
    start, eind = 29000, 52000
    x = _mix(start, eind)
    assert len(x) == (eind - start) * 16, len(x)
    a = int(round((GAT["sessie_van_ms"] - start) * 16)) + 2
    b = int(round((GAT["sessie_tot_ms"] - start) * 16)) - 2
    assert not x[a:b].any(), "in de onderbreking hoort (alleen in de afspeelmix) stilte"
    assert x[:a - 4].any() and x[b + 4:].any()
    with wave.open(str(next(REC.glob(f"session_{SID}_interpreter_*.wav")))) as w:
        wav = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    k = int(round(TOLK["stukken"][1]["kanaal_van_ms"] * 16))
    o = int(round((TOLK["stukken"][1]["sessie_van_ms"] - start) * 16))
    assert np.array_equal(x[o:o + 1600], wav[k:k + 1600]), "audio na de onderbreking niet op zijn sessieplek"
    # ware tijd (simulator) van het begin van de nieuwe reeks: binnen 50 ms
    waar = GEMAAKT["waarheid"]["interpreter"]["reeks_begin_ms"][1]
    assert abs(TOLK["stukken"][1]["sessie_van_ms"] - waar) <= 50, (TOLK["stukken"][1]["sessie_van_ms"], waar)
    # pauze: beide kanalen stil. De pauzeknop valt midden in een audioblok; dat blok wordt nog
    # opgenomen, dus de stilte begint per kanaal bij het einde van zijn laatste blok.
    tl = transcript()["tijdlijn"]
    vakken = [v for ch in ("employee", "interpreter") for v in tl["kanalen"][ch]["vakken"] if v["soort"] == "pauze"]
    van, tot = max(v["sessie_van_ms"] for v in vakken), min(v["sessie_tot_ms"] for v in vakken)
    p = tl["pauzes"][0]
    assert abs(p["sessie_van_ms"] - van) < 150 and abs(p["sessie_tot_ms"] - tot) < 150, (p, van, tot)
    y = _mix(int(van) + 1, int(tot) - 1, "employee,interpreter")
    assert len(y) > 39000 * 16 and not y.any(), "tijdens de pauze is er niets opgenomen"
    # kanaaltijd-mix (oude manier) blijft bestaan en wijkt na de onderbreking af
    r = client.get(f"/audio-mix/{SID}?channels=interpreter&start_ms={start}&end_ms={eind}")
    assert r.status_code == 200
    assert client.get(f"/audio-mix/{SID}?channels=interpreter&tijd=anders").status_code == 400
    print("OK   afspelen op sessietijd: stilte in onderbreking en pauze, audio op zijn plek")


def test_fragment_blijft_kanaaltijd():
    seg = next(s for s in transcript()["segments"] if s["text_final"] == "interpreter begin stuk 1")
    r = client.get(f"/audio/{SID}/interpreter?start_ms={seg['start_ms']}&end_ms={seg['end_ms']}")
    with wave.open(io.BytesIO(r.content)) as w:
        frag = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    with wave.open(str(next(REC.glob(f"session_{SID}_interpreter_*.wav")))) as w:
        wav = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    k = seg["start_ms"] * 16
    assert np.array_equal(frag, wav[k:k + len(frag)]) and len(frag) == 2000 * 16
    print("OK   audiofragment van een segment = kanaaltijd in de eigen WAV")


def _docx_regels(r):
    from docx import Document
    return [p.text for p in Document(io.BytesIO(r.content)).paragraphs if p.text.strip()]


def test_gehoorverslag_kloktijd():
    r = client.get(f"/sessions/{SID}/gehoorverslag")
    assert r.status_code == 200, r.text
    regels = _docx_regels(r)
    i_eind = next(i for i, t in enumerate(regels) if t.endswith("interpreter eind stuk 0"))
    i_gat = next(i for i, t in enumerate(regels) if "[Onderbreking -- Tolk: audio ontbreekt" in t)
    i_begin = next(i for i, t in enumerate(regels) if t.endswith("interpreter begin stuk 1"))
    assert i_eind < i_gat < i_begin, (regels[i_eind], regels[i_gat], regels[i_begin])
    assert "(berekend)" in regels[i_gat] and "20 s" in regels[i_gat], regels[i_gat]
    pauze = [t for t in regels if t.startswith("[Pauze van ")]
    assert len(pauze) == 1 and "40 s" in pauze[0], pauze
    assert not any("pauze van ongeveer" in t for t in regels), "afgeleide pauze naast een echte"
    # [kloktijd · verstreken]: kloktijd = begin + sessietijd
    seg = regels[i_begin]
    assert seg.startswith("[") and " · " in seg.split("]")[0], seg
    print("OK   gehoorverslag: kloktijd + verstreken tijd, pauze en onderbreking op hun plek")


def test_manifest_en_controle():
    S.session_manager.set_refresh_status(SID, status="done", finished_at=datetime.now(timezone.utc).isoformat(),
                                         models={})
    r = client.post(f"/sessions/{SID}/vaststellen")
    assert r.status_code == 200, r.text
    versie = r.json()["vaststelling"]["version"]
    from whisperlivekit import corrections
    m = json.loads(corrections.version_path(SID, versie).read_text(encoding="utf-8"))
    mt = m["tijdlijn"]
    assert mt["berekening"]["tijdlijn_sha256"] == GEMAAKT["tijdlijn_sha256"]
    assert mt["logboek"]["bytes"] > 0 and len(mt["logboek"]["sha256"]) == 64
    assert mt["overzicht"]["pauzes"] and all("sessie_start_ms" in s for s in m["segments"])
    v = client.get(f"/sessions/{SID}/verify").json()
    assert v["ok"] and v["tijdlijn"] == {"logboek": "ok", "tijdlijn": "ok", "apart": {}, "ok": True}, v
    # verslag uit de bevroren versie: zelfde tijden
    regels = _docx_regels(client.get(f"/sessions/{SID}/gehoorverslag"))
    assert any(t.startswith("[Pauze van ") for t in regels)
    # het logboek groeit aan (bv. later heropend en verder opgenomen): oude versie blijft controleerbaar
    pad = S.tijdlijn_log.log_pad(SID)
    origineel = pad.read_bytes()
    pad.write_bytes(origineel + b'{"t":"klok","ch":"employee"}\n')
    assert client.get(f"/sessions/{SID}/verify").json()["tijdlijn"]["logboek"] == "ok"
    # een regel in het begin veranderd: niet meer in orde
    knoei = bytearray(origineel)
    knoei[50] = ord("9") if knoei[50] != ord("9") else ord("8")
    pad.write_bytes(bytes(knoei))
    v = client.get(f"/sessions/{SID}/verify").json()
    assert not v["ok"] and v["tijdlijn"]["logboek"] == "GEWIJZIGD", v
    pad.write_bytes(origineel)
    assert client.get(f"/sessions/{SID}/verify").json()["ok"]
    print("OK   manifest met tijdlijn, logboek en hash; controle ziet wijziging in het logboek")


def test_ververs_verouderd():
    naden = S._tijdlijn_naden_ms(SID, "interpreter")
    S.session_manager.set_refresh_status(SID, status="done", finished_at=datetime.now(timezone.utc).isoformat(),
                                         models={"interpreter": {"naden_ms": naden}})
    assert transcript()["ververs_verouderd"] is None
    S.session_manager.set_refresh_status(SID, models={"interpreter": {"naden_ms": naden[:1]}})
    reden = transcript()["ververs_verouderd"]
    assert reden and "opnieuw Ververs" in reden, reden
    assert S._tolk_niet_definitief(SID) == reden
    S.session_manager.set_refresh_status(SID, models={})
    print("OK   definitief transcript verouderd als de naden veranderen")


if __name__ == "__main__":
    test_transcript_op_sessietijd()
    test_afspelen_op_sessietijd()
    test_fragment_blijft_kanaaltijd()
    test_gehoorverslag_kloktijd()
    test_ververs_verouderd()
    test_manifest_en_controle()
