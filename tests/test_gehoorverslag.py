"""Synthetische tests voor whisperlivekit/gehoorverslag.py.

Geen testsuite/pytest-dependency in dit project (zie CLAUDE.md) -- draai dit
bestand rechtstreeks: `python tests/test_gehoorverslag.py`. Focus ligt op de
harde eisen die het ontwerp bepalen: nooit content weglaten,
hoormedewerker-tekst cursief t.o.v. overige rollen, chronologische volgorde,
en dat pauze-annotaties alleen als benadering verschijnen (nooit als harde
detectie gepresenteerd) en alleen boven de drempel. Dit is een export, geen
classificatie/rapport-generator -- zie gehoorverslag.py's moduledocstring.
"""

import importlib.util
import sys
from pathlib import Path

# gehoorverslag.py is verder onafhankelijk van de rest van het pakket (alleen
# python-docx nodig) -- rechtstreeks via bestandspad laden i.p.v. via
# `whisperlivekit.gehoorverslag`, want dat laatste triggert
# whisperlivekit/__init__.py, dat de hele (zware) ASR-stack importeert.
_MODULE_PATH = Path(__file__).resolve().parent.parent / "whisperlivekit" / "gehoorverslag.py"
_spec = importlib.util.spec_from_file_location("gehoorverslag", _MODULE_PATH)
_gv = importlib.util.module_from_spec(_spec)
sys.modules["gehoorverslag"] = _gv
_spec.loader.exec_module(_gv)

channel_id_to_role = _gv.channel_id_to_role
role_label = _gv.role_label
build_gehoorverslag_docx = _gv.build_gehoorverslag_docx


def _body_paragraphs(document):
    """Alinea's ná de platte 'Verloop van het gehoor'-kop, d.w.z. alleen de
    segment-regels zelf."""
    texts = [p.text for p in document.paragraphs]
    idx = texts.index("Verloop van het gehoor")
    return document.paragraphs[idx + 1:]


def test_role_mapping():
    assert channel_id_to_role("employee") == "employee"
    assert channel_id_to_role("interpreter") == "interpreter"
    assert channel_id_to_role("lawyer") == "lawyer"
    assert channel_id_to_role("foreign_ar") == "foreign"
    assert channel_id_to_role("foreign_tr") == "foreign"
    assert channel_id_to_role("default") == "default"
    assert channel_id_to_role("") == "default"

    assert role_label("employee") == "Hoormedewerker"
    assert role_label("interpreter") == "Tolk"
    assert role_label("foreign_ar") == "Vreemdeling"
    assert role_label("unknown_channel") == "unknown_channel"  # fail-safe: label = raw id, niet verzinnen
    print("OK test_role_mapping")


def test_no_content_dropped():
    segments = [
        {"channel_id": "employee", "start_ms": 0, "end_ms": 1000, "text_final": "Vraag een."},
        {"channel_id": "foreign_ar", "start_ms": 1000, "end_ms": 2000, "text_final": "Antwoord een."},
        {"channel_id": "employee", "start_ms": 2000, "end_ms": 3000, "text_final": "Vraag twee."},
        {"channel_id": "foreign_ar", "start_ms": 3000, "end_ms": 4000, "text_final": "Ik weet het niet."},
        {"channel_id": "interpreter", "start_ms": 4000, "end_ms": 4500, "text_final": "(vertaling)"},
    ]
    doc = build_gehoorverslag_docx("sess-1", segments)
    body_text = "\n".join(p.text for p in _body_paragraphs(doc))
    for seg in segments:
        assert seg["text_final"] in body_text, f"tekst ontbreekt in output: {seg['text_final']!r}"
    print("OK test_no_content_dropped")


def test_empty_text_segments_skipped():
    segments = [
        {"channel_id": "employee", "start_ms": 0, "end_ms": 1000, "text_final": "Echte vraag."},
        {"channel_id": "foreign_ar", "start_ms": 1000, "end_ms": 1500, "text_final": "   "},  # alleen whitespace
        {"channel_id": "foreign_ar", "start_ms": 1500, "end_ms": 2000, "text_final": ""},  # leeg
    ]
    doc = build_gehoorverslag_docx("sess-2", segments)
    body = _body_paragraphs(doc)
    non_empty_lines = [p.text for p in body if p.text.strip()]
    assert len(non_empty_lines) == 1, f"verwacht 1 regel (lege segmenten overgeslagen), kreeg {len(non_empty_lines)}"
    print("OK test_empty_text_segments_skipped")


def test_hoormedewerker_italic_others_normal():
    segments = [
        {"channel_id": "employee", "start_ms": 0, "end_ms": 1000, "text_final": "Kunt u dat toelichten?"},
        {"channel_id": "foreign_ar", "start_ms": 1000, "end_ms": 2000, "text_final": "Ja, dat kan."},
        {"channel_id": "interpreter", "start_ms": 2000, "end_ms": 2500, "text_final": "Vertaling van het antwoord."},
        {"channel_id": "lawyer", "start_ms": 2500, "end_ms": 3000, "text_final": "Ik heb een opmerking."},
    ]
    doc = build_gehoorverslag_docx("sess-3", segments)
    body = [p for p in _body_paragraphs(doc) if p.text.strip()]
    assert len(body) == 4
    expected_italic = [True, False, False, False]  # alleen employee (Hoormedewerker) cursief
    for p, expect in zip(body, expected_italic):
        actual = all(r.italic for r in p.runs if r.text.strip())
        assert actual == expect, f"cursief-status fout voor {p.text!r}: verwacht {expect}"
    print("OK test_hoormedewerker_italic_others_normal")


def test_chronological_ordering_regardless_of_input_order():
    # Bewust door elkaar aangeleverd (zoals een merge van meerdere kanaal-
    # bestanden dat kan opleveren vóór sortering).
    segments = [
        {"channel_id": "foreign_ar", "start_ms": 5000, "end_ms": 6000, "text_final": "Derde."},
        {"channel_id": "employee", "start_ms": 0, "end_ms": 1000, "text_final": "Eerste."},
        {"channel_id": "foreign_ar", "start_ms": 2000, "end_ms": 3000, "text_final": "Tweede."},
    ]
    doc = build_gehoorverslag_docx("sess-4", segments)
    body = [p.text for p in _body_paragraphs(doc) if p.text.strip()]
    assert body[0].endswith("Eerste.")
    assert body[1].endswith("Tweede.")
    assert body[2].endswith("Derde.")
    print("OK test_chronological_ordering_regardless_of_input_order")


def test_pause_marker_only_above_threshold():
    segments = [
        {"channel_id": "employee", "start_ms": 0, "end_ms": 1000, "text_final": "Vraag."},
        {"channel_id": "foreign_ar", "start_ms": 1500, "end_ms": 2000, "text_final": "Kort antwoord (klein gat)."},
        {"channel_id": "employee", "start_ms": 30000, "end_ms": 31000, "text_final": "Vervolgvraag (groot gat)."},
    ]
    doc = build_gehoorverslag_docx("sess-5", segments, pause_gap_threshold_ms=10_000)
    body = [p.text for p in _body_paragraphs(doc) if p.text.strip()]
    pause_lines = [t for t in body if t.startswith("Opmerking rapporteur")]
    assert len(pause_lines) == 1, f"verwacht precies 1 pauze-annotatie, kreeg {len(pause_lines)}: {pause_lines}"
    assert "benadering" not in pause_lines[0].lower() or "afgeleid" in pause_lines[0].lower(), (
        "pauze-annotatie moet zichzelf expliciet als afgeleid/benaderd labelen, niet als harde detectie"
    )
    segments = [
        {"channel_id": "employee", "start_ms": 0, "end_ms": 30000, "text_final": "Lange uitleg."},
        {"channel_id": "foreign_ar", "start_ms": 5000, "end_ms": 6000, "text_final": "Ja."},
        {"channel_id": "employee", "start_ms": 31000, "end_ms": 32000, "text_final": "Vervolg."},
    ]
    body = [p.text for p in _body_paragraphs(build_gehoorverslag_docx("sess-5b", segments))]
    assert not any(t.startswith("Opmerking rapporteur") for t in body), "geen gat: de lange uitleg liep door"
    print("OK test_pause_marker_only_above_threshold")


def test_voorblad_has_placeholders_for_unknown_fields():
    segments = [
        {"channel_id": "employee", "start_ms": 0, "end_ms": 1000, "text_final": "Iets."},
    ]
    doc = build_gehoorverslag_docx("sess-6", segments)
    table = doc.tables[0]
    rows = {row.cells[0].text: row.cells[1].text for row in table.rows}
    assert rows["Sessie-ID"] == "sess-6"
    for label in (
        "Naam hoormedewerker (geslacht)",
        "Naam tolk (geslacht)",
        "Tolk-registratieniveau (of reden niet-registertolk)",
        "Naam/aanwezigheid gemachtigde of hulpverlener (VWN)",
        "Termijn voor correcties en aanvullingen",
    ):
        assert "handmatig aanvullen" in rows[label], (
            f"onbekend veld {label!r} moet een expliciete invulplaceholder krijgen, nooit verzonnen data"
        )
    print("OK test_voorblad_has_placeholders_for_unknown_fields")


def test_empty_session_does_not_crash():
    doc = build_gehoorverslag_docx("sess-empty", [])
    # Moet gewoon een geldig (leeg) document opleveren, geen exception.
    assert doc is not None
    print("OK test_empty_session_does_not_crash")


def test_beoordeling_in_verslag():
    """Open aandachtspunt -> [controleer de audio]; menselijk akkoord -> geen markering;
    correctie -> [gecorrigeerd]; automatisch geaccepteerd -> geen markering. Het voorblad
    houdt menselijke controle en vaststellen uit elkaar."""
    segments = [
        {"channel_id": "employee", "start_ms": 0, "end_ms": 1000, "text_final": "Een."},
        {"channel_id": "employee", "start_ms": 1000, "end_ms": 2000, "text_final": "Twee.", "aandachtspunt": True},
        {"channel_id": "employee", "start_ms": 2000, "end_ms": 3000, "text_final": "Drie.", "corrected": True, "kind": "akkoord"},
        {"channel_id": "employee", "start_ms": 3000, "end_ms": 4000, "text_final": "Vier!", "corrected": True, "kind": None},
    ]
    meta = {"corrections": [{"start_ms": 2000, "channel_id": "employee", "old": "Drie.", "new": "[beluisterd, akkoord]"},
                            {"start_ms": 3000, "channel_id": "employee", "old": "Vier.", "new": "Vier!"}],
            "aandachtspunten_open": 1, "akkoord": 1}
    doc = build_gehoorverslag_docx("sess-b", segments, meta)
    body = [p.text for p in _body_paragraphs(doc)]
    regels = [t for t in body if "Een." in t or "Twee." in t or "Drie." in t or "Vier!" in t]
    assert regels[0].endswith("Een.") and regels[1].endswith("Twee. [controleer de audio]"), regels
    assert regels[2].endswith("Drie.") and regels[3].endswith("Vier! [gecorrigeerd]"), regels
    assert not any("bevestigd" in t for t in body)
    rows = {row.cells[0].text: row.cells[1].text for row in doc.tables[0].rows}
    r = rows["Door een medewerker beluisterd"]
    assert "1 akkoord, 1 gecorrigeerd" in r and "1 passage(s)" in r and "Vaststellen betekent niet" in r, r
    print("OK test_beoordeling_in_verslag")


if __name__ == "__main__":
    tests = [
        test_role_mapping,
        test_no_content_dropped,
        test_empty_text_segments_skipped,
        test_hoormedewerker_italic_others_normal,
        test_chronological_ordering_regardless_of_input_order,
        test_pause_marker_only_above_threshold,
        test_voorblad_has_placeholders_for_unknown_fields,
        test_empty_session_does_not_crash,
        test_beoordeling_in_verslag,
    ]
    failures = 0
    for t in tests:
        try:
            t()
        except AssertionError as e:
            failures += 1
            print(f"FAIL {t.__name__}: {e}")
    if failures:
        print(f"\n{failures}/{len(tests)} test(s) FAILED")
        sys.exit(1)
    print(f"\nAlle {len(tests)} tests geslaagd.")
