"""Gehoorverslag-export -- docx-generatie vanaf een sessietranscript.

Bouwt een Word-document uit een reeds samengevoegde, chronologisch
gesorteerde transcript-lijst (zelfde vorm als de `channel_id=all`-tak van
`GET /sessions/{id}/transcript` in `TriviasServer.py`): een letterlijke,
chronologische weergave van vragen en antwoorden, hoormedewerker-tekst
cursief t.o.v. overige rollen, nooit content weglaten.

Dit is bewust een EXPORT, geen rapport-generator: geen classificatie naar
secties, geen samenvatting, geen structuur die het transcript niet al had.
De hoormedewerker plakt de uitvoer zelf in het door INDiGO gegenereerde
"Rapport nader gehoor" en voegt daar zelf structuur/tekstblokken aan toe --
zie features/gehoorverslag-automatisering.md in de projectrepo voor de
volledige onderbouwing van deze scope-keuze.

Puur, van FastAPI losgekoppeld: elke functie is los te unit-testen met
synthetische segment-lijsten (zelfde patroon als cross_channel_gate.py).
Wijzigt nooit de input-lijst.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from docx import Document
from docx.shared import Pt

logger = logging.getLogger("whisperlivekit.gehoorverslag")

# Python-poort van web_trivias/app.js's ROLES/getRoleLabel() -- houd deze
# twee plekken bewust in sync als de frontend-rollen ooit wijzigen.
ROLE_LABELS: Dict[str, str] = {
    "employee": "Hoormedewerker",
    "interpreter": "Tolk",
    "lawyer": "Gemachtigde",
    "foreign": "Vreemdeling",
    "default": "Spreker",
}

DEFAULT_PAUSE_GAP_THRESHOLD_MS = 10_000
FONT_NAME = "Verdana"
FONT_SIZE_PT = 9


def channel_id_to_role(channel_id: str) -> str:
    """Python-poort van app.js's channelIdToRoleId(): alle foreign_<taal>-
    kanalen vallen samen tot rol "foreign", overige kanalen blijven zichzelf."""
    if not channel_id:
        return "default"
    if channel_id.startswith("foreign"):
        return "foreign"
    return channel_id


def role_label(channel_id: str) -> str:
    role = channel_id_to_role(channel_id)
    return ROLE_LABELS.get(role, role)


def _format_timestamp(ms: Optional[int]) -> str:
    if ms is None:
        return "??:??"
    total_seconds = int(ms) // 1000
    h, rem = divmod(total_seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


# Tijd in het verslag (tijdlijn, F3): kloktijd = begin van de sessie (begin_utc_ms) +
# sessietijd, in Nederlandse tijd; daarnaast de verstreken sessietijd. Is de tijd van een stuk
# minder zeker dan dit, dan staat er "ca." voor; zonder sessietijd "tijd onbekend".
CA_DREMPEL_MS = 1000.0


def _zone():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Amsterdam")
    except Exception:  # geen tijdzonegegevens op deze machine: tijd van de server zelf
        return None


def klok_tekst(utc_ms: Optional[float], met_seconden: bool = True) -> Optional[str]:
    """UTC in ms -> 'HH:MM:SS' in Nederlandse tijd (of de lokale tijd van de server)."""
    if utc_ms is None:
        return None
    dt = datetime.fromtimestamp(utc_ms / 1000.0, tz=timezone.utc)
    zone = _zone()
    dt = dt.astimezone(zone) if zone is not None else dt.astimezone()
    return dt.strftime("%H:%M:%S" if met_seconden else "%H:%M")


def _sessie_ms(seg: Dict[str, Any]) -> Optional[float]:
    return seg["sessie_start_ms"] if "sessie_start_ms" in seg else seg.get("start_ms")


def tijd_label(seg: Dict[str, Any], begin_utc_ms: Optional[float]) -> str:
    """'10:32:15 · 12:03' (kloktijd · verstreken sessietijd); 'ca.' bij onzekerheid >= 1 s of
    alleen de systeemklok; 'tijd onbekend' zonder sessietijd; alleen verstreken tijd zonder
    kloktijd (opname zonder tijdlijn)."""
    if seg.get("tijd_onbekend"):
        return "tijd onbekend"
    ms = _sessie_ms(seg)
    if ms is None:
        return "??:??"
    ca = "ca. " if ((seg.get("tijd_onzekerheid_ms") or 0) >= CA_DREMPEL_MS
                    or seg.get("tijd_bron") == "systeemklok") else ""
    klok = klok_tekst(begin_utc_ms + ms) if begin_utc_ms is not None else None
    return f"{ca}{klok} · {_format_timestamp(ms)}" if klok else f"{ca}{_format_timestamp(ms)}"


def _duur_tekst(ms: Optional[float]) -> str:
    if ms is None:
        return "duur onbekend"
    sec = ms / 1000.0
    if sec < 1:
        return f"{round(ms)} ms"
    if sec < 60:
        return f"{sec:.1f} s" if sec < 10 else f"{round(sec)} s"
    return f"{int(sec // 60)} min {int(round(sec % 60))} s"


ONDERBREKING_TEKST = {
    "ontbreekt": "audio ontbreekt",
    "opname_onderbroken": "opname onderbroken",
    "gestopt_en_hervat": "opname gestopt en later hervat",
    "nog_niet_gestart": "kanaal nog niet gestart",
    "gestopt": "kanaal gestopt",
}
NAUWKEURIGHEID_TEKST = {"exact": "exact vastgesteld", "berekend": "berekend", "systeemklok": "ca., systeemklok",
                        "onbekend": "duur onbekend"}


def tijdlijn_gebeurtenissen(overzicht: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Pauzes van de sessie en onderbrekingen per kanaal uit het tijdlijnoverzicht, als regels
    voor het verslag op hun plek in de tijd: [{"sessie_ms", "tekst"}]. Opgenomen stilte is
    geen onderbreking en staat hier niet in."""
    if not overzicht:
        return []
    begin = overzicht.get("begin_utc_ms")
    uit = []
    for p in overzicht.get("pauzes") or []:
        van, tot = p.get("sessie_van_ms"), p.get("sessie_tot_ms")
        duur = (tot - van) if tot is not None else None
        wanneer = ""
        if begin is not None:
            wanneer = f" van {klok_tekst(begin + van)}" + (f" tot {klok_tekst(begin + tot)}" if tot is not None else "")
        uit.append({"sessie_ms": van, "tekst": f"[Pauze{wanneer} ({_duur_tekst(duur)}): bewust onderbroken, "
                                               "niet opgenomen]"})
    for ch, tas in (overzicht.get("kanalen") or {}).items():
        for v in tas.get("vakken") or []:
            if v["soort"] in ("opgenomen", "pauze"):
                continue
            if v["soort"] == "nog_niet_gestart" and (v.get("duur_ms") or 0) < 1000:
                continue
            wat = ONDERBREKING_TEKST.get(v["soort"], v["soort"])
            nauw = v.get("nauwkeurigheid")
            duur = _duur_tekst(None if nauw == "onbekend" else v.get("duur_ms"))
            uit.append({"sessie_ms": v["sessie_van_ms"],
                        "tekst": f"[Onderbreking -- {role_label(ch)}: {wat}, {duur}"
                                 f"{'' if nauw in (None, 'onbekend') else ' (' + NAUWKEURIGHEID_TEKST.get(nauw, nauw) + ')'}]"})
        if tas.get("tijd_onbekend"):
            uit.append({"sessie_ms": float("inf"),
                        "tekst": f"[Let op -- {role_label(ch)}: een deel van de opname heeft geen bekende plek in "
                                 "de tijd; die tekst staat na het laatste bekende moment van dit kanaal]"})
    return sorted(uit, key=lambda e: e["sessie_ms"])


def _set_base_style(document: "Document") -> None:
    style = document.styles["Normal"]
    style.font.name = FONT_NAME
    style.font.size = Pt(FONT_SIZE_PT)


def _add_styled_paragraph(document: "Document", text: str, *, bold: bool = False, italic: bool = False):
    p = document.add_paragraph()
    run = p.add_run(text)
    run.font.name = FONT_NAME
    run.font.size = Pt(FONT_SIZE_PT)
    run.bold = bold
    run.italic = italic
    return p


def _add_voorblad(
    document: "Document",
    session_id: str,
    ordered_segments: List[Dict[str, Any]],
    session_meta: Optional[Dict[str, Any]],
) -> None:
    session_meta = session_meta or {}
    if session_meta.get("is_concept"):
        _add_styled_paragraph(document, "CONCEPT -- NIET VASTGESTELD", bold=True)
    _add_styled_paragraph(document, "Rapport van gehoor", bold=True)
    _add_styled_paragraph(document, "Automatisch gegenereerd door Trivias STT -- zie opmerking onderaan dit voorblad.")

    channels_seen: Dict[str, str] = {}
    for seg in ordered_segments:
        ch = seg.get("channel_id")
        if ch and ch not in channels_seen:
            channels_seen[ch] = role_label(ch)

    session_meta = session_meta or {}
    overzicht = session_meta.get("tijdlijn") or {}
    met_tijdlijn = bool(overzicht) and not overzicht.get("zonder_logboek")
    begin = overzicht.get("begin_utc_ms") if met_tijdlijn else None
    eind_ms = overzicht.get("sessie_eind_ms") if met_tijdlijn else None
    languages = session_meta.get("languages", {})

    table = document.add_table(rows=0, cols=2)

    def _row(label: str, value: Optional[str]) -> None:
        cells = table.add_row().cells
        cells[0].text = label
        cells[1].text = value or "(niet vastgelegd -- handmatig aanvullen)"

    _row("Sessie-ID", session_id)
    _row("Status transcript", session_meta.get("status_line"))
    _row("Correcties t.o.v. automatische transcriptie", str(len(session_meta.get("corrections") or [])))
    if session_meta.get("context_auto"):
        _row("Automatisch aangepast op basis van de context",
             f"{len(session_meta['context_auto'])} aanpassing(en), niet door een medewerker beoordeeld tenzij als "
             "correctie vermeld; zie de bijlage. De herkende tekst blijft bewaard.")
    # Menselijke controle apart van vaststellen: vastgesteld betekent niet dat elke passage
    # door een mens is beluisterd.
    if "aandachtspunten_open" in session_meta:
        _row("Door een medewerker beluisterd",
             f"{session_meta.get('akkoord', 0)} akkoord, {len(session_meta.get('corrections') or []) - session_meta.get('akkoord', 0)} gecorrigeerd; "
             f"{session_meta['aandachtspunten_open']} passage(s) met '[controleer de audio]' niet beoordeeld. "
             "Vaststellen betekent niet dat elke passage is beluisterd.")
    _row("Datum", session_meta.get("date"))
    if begin is not None:
        _row("Aanvangstijd (kloktijd)", klok_tekst(begin))
        _row("Eindtijd (kloktijd)", klok_tekst(begin + eind_ms) if eind_ms is not None else None)
        _row("Verstreken tijd (incl. pauzes)", _format_timestamp(eind_ms))
        _row("Tijdlijn (SHA-256)", overzicht.get("tijdlijn_sha256"))
    else:
        first_ms = ordered_segments[0].get("start_ms") if ordered_segments else None
        last_ms = ordered_segments[-1].get("end_ms") if ordered_segments else None
        _row("Aanvangstijd (relatief)", _format_timestamp(first_ms))
        _row("Eindtijd (relatief)", _format_timestamp(last_ms))
    for ch, label in channels_seen.items():
        _row(f"Kanaal -- {label}", languages.get(ch, ch))
    # Velden die WI 2021/13 als vast onderdeel van het voorblad noemt, maar
    # die Trivias nergens vastlegt (client-side, of helemaal niet ingevoerd)
    # -- expliciet als invulplaceholder, nooit verzonnen.
    _row("Naam hoormedewerker (geslacht)", None)
    _row("Naam tolk (geslacht)", None)
    _row("Tolk-registratieniveau (of reden niet-registertolk)", None)
    _row("Naam/aanwezigheid gemachtigde of hulpverlener (VWN)", None)
    _row("Termijn voor correcties en aanvullingen", None)

    _add_styled_paragraph(
        document,
        "Let op: dit document is automatisch gegenereerd vanaf de opgenomen "
        "audio en is een letterlijke weergave, geen beoordeling van "
        "geloofwaardigheid en geen beslissing. Sectie-indeling hieronder (indien "
        "aanwezig) is een classificatie ter ondersteuning, geen oordeel -- "
        "controleer en corrigeer waar nodig. Velden hierboven die niet "
        "automatisch zijn ingevuld ('handmatig aanvullen') dienen te worden "
        "aangevuld voordat dit rapport als officieel rapport van gehoor "
        "wordt gebruikt. "
        + ("Tijden staan als [kloktijd · verstreken tijd sinds het begin van het gehoor]; "
           "'ca.' betekent dat de tijd minder nauwkeurig is vastgesteld (1 seconde of meer). "
           "Pauzes en onderbrekingen komen uit de tijdlijn van de opname; een stuk 'zonder tekst' "
           "is wel opgenomen."
           if met_tijdlijn else
           "Pauze-annotaties in dit document zijn een benadering (afgeleid uit tijdsgaten "
           "tussen segmenten), geen harde stilte-detectie."),
    )
    document.add_page_break()


def _render_segment(document: "Document", seg: Dict[str, Any], begin_utc_ms: Optional[float] = None) -> None:
    channel_id = seg.get("channel_id", "") or ""
    label = role_label(channel_id)
    text = (seg.get("text_final") or "").strip()
    is_hoormedewerker = channel_id_to_role(channel_id) == "employee"
    # Menselijk akkoord: geen markering; correctie: [gecorrigeerd] (details in de bijlage).
    # Een open aandachtspunt (segment_status.py, door niemand beoordeeld): [controleer de audio].
    # Nooit de ruwe batchtekst of technische kwaliteitsgegevens in het verslag.
    if seg.get("corrected"):
        marker = "" if seg.get("kind") == "akkoord" else " [gecorrigeerd]"
    else:
        marker = " [controleer de audio]" if seg.get("aandachtspunt") else ""
    _add_styled_paragraph(
        document,
        f"[{tijd_label(seg, begin_utc_ms)}] {label}: {text}{marker}",
        italic=is_hoormedewerker,
    )


def _render_flat_body(
    document: "Document",
    ordered_segments: List[Dict[str, Any]],
    pause_gap_threshold_ms: int,
    tijdlijn_overzicht: Optional[Dict[str, Any]] = None,
) -> None:
    """Platte, puur chronologische weergave op sessietijd. Met een tijdlijn staan pauzes en
    onderbrekingen als harde gebeurtenissen op hun plek, en heet een lang stuk zonder tekst
    'zonder tekst, opname liep door' (opgenomen stilte) -- nooit 'pauze'. Zonder tijdlijn
    (oude opname) blijft de afgeleide pauze-annotatie, als benadering gelabeld."""
    _add_styled_paragraph(document, "Verloop van het gehoor", bold=True)
    met_tijdlijn = bool(tijdlijn_overzicht) and not tijdlijn_overzicht.get("zonder_logboek")
    begin = (tijdlijn_overzicht or {}).get("begin_utc_ms") if met_tijdlijn else None
    gebeurtenissen = tijdlijn_gebeurtenissen(tijdlijn_overzicht) if met_tijdlijn else []
    gi = 0

    prev_end_ms: Optional[float] = None
    for seg in ordered_segments:
        start_ms = None if seg.get("tijd_onbekend") else _sessie_ms(seg)
        tussen = False
        while gi < len(gebeurtenissen) and start_ms is not None and gebeurtenissen[gi]["sessie_ms"] <= start_ms:
            _add_styled_paragraph(document, gebeurtenissen[gi]["tekst"], italic=True)
            gi += 1
            tussen = True
        if prev_end_ms is not None and start_ms is not None and not tussen:
            gap = start_ms - prev_end_ms
            if gap >= pause_gap_threshold_ms:
                if met_tijdlijn:
                    tekst = (f"Opmerking rapporteur: [{_duur_tekst(gap)} zonder tekst; de opname liep door "
                             "(opgenomen stilte of niet herkende spraak -- luister de audio terug)]")
                else:
                    tekst = (f"Opmerking rapporteur: [pauze van ongeveer {int(gap) // 1000}s "
                             "-- afgeleid uit tijdsverloop tussen segmenten, geen harde detectie]")
                _add_styled_paragraph(document, tekst, italic=True)
        _render_segment(document, seg, begin)
        if start_ms is not None:
            end_ms = seg.get("sessie_end_ms") if "sessie_end_ms" in seg else seg.get("end_ms")
            # het laatste einde tot nu toe: een lange beurt loopt door onder een kort antwoord van een ander
            prev_end_ms = max(prev_end_ms or 0, end_ms if end_ms is not None else start_ms)
    for g in gebeurtenissen[gi:]:
        _add_styled_paragraph(document, g["tekst"], italic=True)


def _render_corrections_appendix(document: "Document", rows: List[Dict[str, Any]]) -> None:
    """Bijlage: elke correctie t.o.v. de automatische transcriptie (wie, wanneer, oud,
    nieuw, reden) -- de aanpassingen moeten in te zien zijn, niet alleen het resultaat."""
    if not rows:
        return
    document.add_page_break()
    _add_styled_paragraph(document, "Bijlage: correcties ten opzichte van de automatische transcriptie", bold=True)
    _add_styled_paragraph(document, "Correcties zijn aangebracht op basis van de audio-opname, die leidend is.",
                          italic=True)
    table = document.add_table(rows=1, cols=6)
    for cell, head in zip(table.rows[0].cells, ("Tijd", "Spreker", "Automatisch", "Gecorrigeerd", "Door / wanneer", "Reden")):
        cell.text = head
    for r in sorted(rows, key=lambda r: r.get("start_ms") or 0):
        cells = table.add_row().cells
        cells[0].text = _format_timestamp(r.get("start_ms"))
        cells[1].text = role_label(r.get("channel_id") or "")
        cells[2].text = r.get("old") or ""
        cells[3].text = r.get("new") or ""
        cells[4].text = f"{r.get('user') or ''} {r.get('ts') or ''}".strip()
        cells[5].text = r.get("reason") or ""


def _render_context_auto_appendix(document: "Document", rows: List[Dict[str, Any]]) -> None:
    """Bijlage: elke automatische aanpassing op basis van de context (ADR-003): wat herkend werd en wat er nu
    staat. Apart van menselijke correcties: dit is geen beoordeling door een medewerker."""
    if not rows:
        return
    document.add_page_break()
    _add_styled_paragraph(document, "Bijlage: automatische aanpassingen op basis van de context", bold=True)
    _add_styled_paragraph(document, "Deze aanpassingen zijn automatisch gedaan op basis van de omliggende tekst en "
                                    "zijn niet door een medewerker beoordeeld. De audio-opname is leidend.",
                          italic=True)
    table = document.add_table(rows=1, cols=4)
    for cell, head in zip(table.rows[0].cells, ("Tijd", "Spreker", "Herkend", "Aangepast")):
        cell.text = head
    for r in sorted(rows, key=lambda r: r.get("start_ms") or 0):
        cells = table.add_row().cells
        cells[0].text = _format_timestamp(r.get("start_ms"))
        cells[1].text = role_label(r.get("channel_id") or "")
        cells[2].text = r.get("herkend") or ""
        cells[3].text = r.get("aangepast") or ""


def order_segments_for_report(merged_segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Filter (geen lege tekst) + chronologisch sorteren op sessietijd (zonder sessietijd:
    kanaaltijd). Een segment met onbekende tijd komt na het vorige segment van zijn kanaal --
    zoals in het transcript -- en draagt het label 'tijd onbekend'."""
    met_tekst = [s for s in merged_segments if (s.get("text_final") or "").strip()]
    laatste: Dict[str, float] = {}
    sleutels = []
    for s in sorted(met_tekst, key=lambda s: (s.get("channel_id") or "", s.get("start_ms") or 0)):
        ch = s.get("channel_id") or ""
        if s.get("tijd_onbekend"):
            k = laatste.get(ch, 0.0)
        else:
            k = _sessie_ms(s)
            k = 0.0 if k is None else k
            laatste[ch] = k
        sleutels.append((k, s))
    return [s for _k, s in sorted(sleutels, key=lambda x: x[0])]


def build_gehoorverslag_docx(
    session_id: str,
    merged_segments: List[Dict[str, Any]],
    session_meta: Optional[Dict[str, Any]] = None,
    pause_gap_threshold_ms: int = DEFAULT_PAUSE_GAP_THRESHOLD_MS,
) -> "Document":
    """Bouwt het Word-document: voorblad + platte chronologische body.

    merged_segments: lijst van dicts met minimaal channel_id, start_ms,
    end_ms, text_final (zelfde vorm als de merged-transcript-helper in
    TriviasServer.py). Segmenten zonder (niet-lege) text_final worden
    overgeslagen -- er is dan geen content om te rapporteren -- maar elk
    segment MET tekst wordt altijd opgenomen, nooit gefilterd op
    vertrouwen/rol: audio is authoritative (CLAUDE.md), niet iets waar deze
    functie een oordeel over mag hebben.
    """
    ordered = order_segments_for_report(merged_segments)

    document = Document()
    _set_base_style(document)

    _add_voorblad(document, session_id, ordered, session_meta)
    _render_flat_body(document, ordered, pause_gap_threshold_ms, (session_meta or {}).get("tijdlijn"))
    _render_corrections_appendix(document, (session_meta or {}).get("corrections") or [])
    _render_context_auto_appendix(document, (session_meta or {}).get("context_auto") or [])

    return document
