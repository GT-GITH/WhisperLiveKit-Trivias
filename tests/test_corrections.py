"""Tests voor whisperlivekit/corrections.py (correctielaag + vaststellen).

Standalone (geen pytest), zoals de andere tests: python tests/test_corrections.py
Laadt de module los van het pakket, zodat torch e.d. niet nodig zijn (een leeg pakket-omhulsel
laat `whisperlivekit.segment_status` laden zonder whisperlivekit/__init__.py).
"""

import importlib.util
import json
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_pkg = types.ModuleType("whisperlivekit")
_pkg.__path__ = [str(ROOT / "whisperlivekit")]
sys.modules.setdefault("whisperlivekit", _pkg)
spec = importlib.util.spec_from_file_location("corrections", ROOT / "whisperlivekit" / "corrections.py")
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)

SID = "0000aaaa-1111-2222-3333-444455556666"


def seg(ch, start, end, text, batch=True, sid=None):
    """Een definitief (Ververs-)segment; batch=False = de automatische controle vond iets."""
    return {"id": sid or f"refresh_{start}", "channel_id": ch, "start_ms": start, "end_ms": end,
            "text_final": text, "text_batch": text,
            "verwerking": {"stap": "ververs", "run_id": "r1", "herkomst_tekst": "ververs"},
            "kwaliteit": {"regels_versie": "kwaliteit-1", "oordeel": "geen_bijzonderheden" if batch else "aandacht",
                          "reden": None if batch else "onzekere_herkenning", "redenen": [] if batch else ["onzekere_herkenning"],
                          "gevolg": "tekst_gebruikt", "signalen": {}}}


def setup_dir():
    d = Path(tempfile.mkdtemp())
    C.RECORDINGS_DIR = d
    C.VERSIONS_DIR = d / "versions"
    return d


def correct(s, new, user="hm1", supersedes=None, reason=None):
    return C.append_event(SID, {
        "type": "correction", "user": user, "role": "hoormedewerker", "channel_id": s["channel_id"],
        "start_ms": s["start_ms"], "end_ms": s["end_ms"], "segment_id": s["id"],
        "original_text": C.machine_text(s), "new_text": new, "reason": reason, "supersedes": supersedes})


def test_no_speech_is_empty_text_but_stays_traceable():
    setup_dir()
    s = seg("employee", 340500, 340820, "Thank you.", batch=False)
    ev = C.append_event(SID, {
        "type": "correction", "user": "hm1", "channel_id": "employee", "start_ms": 340500, "end_ms": 340820,
        "segment_id": s["id"], "original_text": "Thank you.", "new_text": "", "reason": "deur",
        "supersedes": None, "kind": C.KIND_NO_SPEECH})
    out, unmatched = C.apply_corrections([s], C.load_events(SID))
    assert not unmatched and C.effective_text(out[0]) == ""
    assert out[0]["correction"]["kind"] == C.KIND_NO_SPEECH
    frozen = C.build_manifest(SID, 1, {"username": "hm1"}, out, {}, {}, {}, None)["segments"]
    assert frozen[0]["machine_text"] == "Thank you." and frozen[0]["text"] == ""
    assert frozen[0]["correction_event_id"] == ev["event_id"] and frozen[0]["correction_kind"] == "geen_spraak"


def test_apply_and_chain_and_undo():
    setup_dir()
    segs = [seg("employee", 0, 2000, "Ik woon in Izmir."), seg("foreign_tr", 2500, 5000, "Iki kez.")]
    e1 = correct(segs[0], "Ik woonde in Izmir.")
    out, unmatched = C.apply_corrections(segs, C.load_events(SID))
    assert not unmatched
    assert out[0]["correction"]["status"] == "toegepast"
    assert C.effective_text(out[0]) == "Ik woonde in Izmir."
    assert C.effective_text(out[1]) == "Iki kez."
    assert segs[0].get("correction") is None, "invoer mag niet gewijzigd worden"

    # tweede correctie op hetzelfde segment: keten, de nieuwste geldt
    e2 = correct(segs[0], "Ik woonde vroeger in Izmir.", supersedes=e1["event_id"])
    out, _ = C.apply_corrections(segs, C.load_events(SID))
    assert C.effective_text(out[0]) == "Ik woonde vroeger in Izmir."
    assert out[0]["correction"]["chain"] == [e1["event_id"], e2["event_id"]]

    # ongedaan maken van de nieuwste -> de vorige geldt weer
    C.append_event(SID, {"type": "undo", "target": e2["event_id"], "user": "hm1"})
    out, _ = C.apply_corrections(segs, C.load_events(SID))
    assert C.effective_text(out[0]) == "Ik woonde in Izmir."
    # en ook die ongedaan -> machinetekst
    C.append_event(SID, {"type": "undo", "target": e1["event_id"], "user": "hm1"})
    out, _ = C.apply_corrections(segs, C.load_events(SID))
    assert "correction" not in out[0] and C.effective_text(out[0]) == "Ik woon in Izmir."
    assert len(C.history(C.load_events(SID), [e1["event_id"], e2["event_id"]])) == 4


def test_survives_refresh_with_shifted_timing():
    setup_dir()
    old = [seg("employee", 1000, 3000, "Wanneer bent u vertrokken?")]
    correct(old[0], "Wanneer bent u vertrokken uit Turkije?")
    # Ververs: zelfde tekst, iets verschoven tijden en een ander ID
    new = [seg("employee", 1080, 3150, "Wanneer bent u vertrokken?", sid="refresh_1080")]
    out, unmatched = C.apply_corrections(new, C.load_events(SID))
    assert not unmatched
    assert out[0]["correction"]["status"] == "toegepast"
    assert C.effective_text(out[0]) == "Wanneer bent u vertrokken uit Turkije?"


def test_conflict_when_machine_text_changed():
    setup_dir()
    old = [seg("employee", 1000, 3000, "In 2020 ben ik gevlucht.")]
    correct(old[0], "In 2021 ben ik gevlucht.")
    new = [seg("employee", 1000, 3000, "In 2021 ben ik gevlucht naar Istanbul.")]
    out, unmatched = C.apply_corrections(new, C.load_events(SID))
    assert out[0]["correction"]["status"] == "conflict"
    assert C.effective_text(out[0]) == "In 2021 ben ik gevlucht naar Istanbul.", "conflict = niet toepassen"
    assert out[0]["correction"]["current_machine_text"] == "In 2021 ben ik gevlucht naar Istanbul."


def test_conflict_when_segment_gone_or_other_channel():
    setup_dir()
    old = [seg("employee", 1000, 3000, "Hallo.")]
    correct(old[0], "Hallo allemaal.")
    out, unmatched = C.apply_corrections([seg("employee", 8000, 9000, "Iets anders.")], C.load_events(SID))
    assert len(unmatched) == 1 and unmatched[0]["status"] == "conflict"
    # zelfde tijd maar ander kanaal telt niet
    out, unmatched = C.apply_corrections([seg("interpreter", 1000, 3000, "Hallo.")], C.load_events(SID))
    assert len(unmatched) == 1 and "correction" not in out[0]


def test_two_corrections_merge_into_one_segment():
    setup_dir()
    a, b = seg("employee", 0, 1000, "Een."), seg("employee", 1000, 2000, "Twee.")
    correct(a, "Eén.")
    correct(b, "Twee!")
    merged = [seg("employee", 0, 2000, "Een.")]  # Ververs plakte ze samen
    out, unmatched = C.apply_corrections(merged, C.load_events(SID))
    statuses = [out[0]["correction"]["status"]] + [u["status"] for u in unmatched]
    assert "conflict" in statuses and len(unmatched) == 1


def test_gap_markers_never_corrected():
    setup_dir()
    gap = {"id": "gap_5000", "channel_id": "employee", "start_ms": 5000, "end_ms": 5000, "text_final": "[onderbreking]"}
    assert not C.is_text_segment(gap)


def test_manifest_and_verify():
    d = setup_dir()
    wav = d / f"session_{SID}_employee_20261206T120000Z.wav"
    wav.write_bytes(b"RIFF" + b"\0" * 40 + b"\x01\x00" * 16000)  # header + 0,5 s
    tj = wav.with_suffix(".json")
    segs = [seg("employee", 0, 400, "Goedemorgen.")]
    tj.write_text(json.dumps(segs), encoding="utf-8")
    correct(segs[0], "Goedemorgen allemaal.")
    out, unmatched = C.apply_corrections(segs, C.load_events(SID))
    m = C.build_manifest(SID, 1, {"username": "hm1", "role": "hoormedewerker", "full_name": "H M"},
                         out, {"employee": wav}, {"employee": tj}, {"employee": {"model": "large-v3"}}, None)
    assert m["audio"]["employee"]["duration_ms"] == 1000
    assert m["segments"][0]["text"] == "Goedemorgen allemaal."
    assert m["segments"][0]["machine_text"] == "Goedemorgen."
    C.write_manifest(m)
    try:
        C.write_manifest(m)
        assert False, "een versie mag nooit overschreven worden"
    except FileExistsError:
        pass
    assert C.list_versions(SID)[0]["version"] == 1

    lookup = lambda ch: wav if ch == "employee" else None
    r = C.verify_version(SID, 1, lookup)
    assert r["ok"], r
    # WAV gewijzigd -> zichtbaar
    data = bytearray(wav.read_bytes()); data[100] ^= 1; wav.write_bytes(bytes(data))
    r = C.verify_version(SID, 1, lookup)
    assert not r["ok"] and r["audio"]["employee"] == "GEWIJZIGD"
    # manifest gewijzigd -> zichtbaar
    data[100] ^= 1; wav.write_bytes(bytes(data))
    p = C.version_path(SID, 1); mm = json.loads(p.read_text(encoding="utf-8"))
    mm["segments"][0]["text"] = "Iets anders."; p.write_text(json.dumps(mm), encoding="utf-8")
    r = C.verify_version(SID, 1, lookup)
    assert not r["manifest_ok"] and not r["ok"]


def test_machine_text_is_text_final_never_raw_batch():
    s = seg("employee", 0, 1000, "[geen betrouwbare tekst]")
    s["text_batch"] = "Ondertiteld door de Amara.org gemeenschap"  # afgekeurd/vervangen
    assert C.machine_text(s) == "[geen betrouwbare tekst]"
    assert C.effective_text(s) == "[geen betrouwbare tekst]"


def test_akkoord_is_a_human_review_not_a_text_change():
    setup_dir()
    s = seg("employee", 0, 1000, "Ik ben in Izmir geboren.", batch=False)
    C.append_event(SID, {
        "type": "correction", "user": "hm1", "channel_id": "employee", "start_ms": 0, "end_ms": 1000,
        "segment_id": s["id"], "original_text": C.machine_text(s), "new_text": C.machine_text(s), "reason": None,
        "supersedes": None, "kind": C.KIND_AKKOORD,
        "bij_beoordeling": {"run_id": "r1", "kwaliteit": "aandacht", "kwaliteit_reden": "onzekere_herkenning"}})
    out, unmatched = C.apply_corrections([s], C.load_events(SID))
    assert not unmatched and out[0]["correction"]["status"] == "toegepast"
    assert out[0]["correction"]["bij_beoordeling"]["kwaliteit"] == "aandacht"
    assert C.effective_text(out[0]) == "Ik ben in Izmir geboren."
    # het technische oordeel blijft staan naast het menselijke
    assert out[0]["kwaliteit"]["oordeel"] == "aandacht"
    m = C.build_manifest(SID, 1, {"username": "hm1"}, out, {}, {}, {}, None)
    f = m["segments"][0]
    assert f["kwaliteit"] == "aandacht" and f["beoordeling"] == "akkoord" and f["aandachtspunt"] is False
    assert m["beoordeling"]["akkoord"] == 1 and m["beoordeling"]["aandachtspunten_open"] == 0


def test_manifest_counts_open_attention_points_and_unknown():
    setup_dir()
    a = seg("employee", 0, 1000, "Goed.")
    b = seg("employee", 1000, 2000, "Onzeker.", batch=False)
    c = seg("employee", 2000, 3000, "Geen oordeel.")
    del c["kwaliteit"]
    out, _ = C.apply_corrections([a, b, c], C.load_events(SID))
    m = C.build_manifest(SID, 1, {"username": "hm1"}, out, {}, {}, {}, None)
    assert [x["aandachtspunt"] for x in m["segments"]] == [False, True, True]
    assert [x["kwaliteit"] for x in m["segments"]] == ["geen_bijzonderheden", "aandacht", "onbekend"]
    assert m["beoordeling"]["aandachtspunten_open"] == 2 and m["beoordeling"]["kwaliteit_onbekend"] == 1
    assert "batch_confirmed" not in m["segments"][0]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"OK  {t.__name__}")
    print(f"{len(tests)} tests geslaagd")
