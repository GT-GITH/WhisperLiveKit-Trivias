"""Verwerkingsstatus, technische kwaliteit en menselijke beoordeling -- gescheiden (2026-12-22).

Ontwerp: docs/reviews/2026-12-22-voorstel-scheiding-verwerking-kwaliteit-beoordeling.md.

Drie soorten gegevens, elk met één eigenaar:

- verwerking  (segmentveld, door de server): welke stap het segment heeft doorlopen en waar
  de getoonde tekst vandaan komt.
      {"stap": live_voorlopig|live_afgerond|batch|ververs, "herkomst_tekst": live|batch|ververs|markering,
       "run_id"?, "batch_job"?, "fout"?: {"stap", "reden"}}
- kwaliteit   (segmentveld, door de automatische controle): wat de controle zag. Ontbreekt het
  veld, dan is het oordeel ONBEKEND -- nooit "geen bijzonderheden".
      {"regels_versie", "oordeel": geen_bijzonderheden|aandacht, "reden", "redenen",
       "gevolg": tekst_gebruikt|tekst_vervangen, "signalen": {...}}
- beoordeling (alleen in de correctielaag, door een mens): akkoord of gecorrigeerd.

Tekstvelden: text_live = live-uitvoer; text_batch = de werkelijke batchuitvoer (ook als die
is afgekeurd of door een markering vervangen); text_final = de ENIGE machinetekst die het
product gebruikt. Geen functie buiten deze module en de schrijvers ervan leest text_batch
(bewaakt door tests/test_segment_status.py).

Wat de gebruiker ziet (aandachtspunt, vinkje, teller) wordt nooit opgeslagen maar hier
afgeleid, door segment_status(). Scherm, verslag, manifest, auditlog en AI gebruiken die.

Puur Python (geen torch/fastapi): tests/test_segment_status.py.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

# Versie van de beoordelingsregels hieronder (de keuring zelf: simul_whisper.backend.
# gate_batch_sentence + evaluate_batch_segment, ongewijzigd). Verhogen bij elke wijziging
# van een drempel of reden, zodat elk oordeel herleidbaar blijft naar de regels die het gaven.
REGELS_VERSIE = "kwaliteit-2"  # 2: reden spraak_zonder_tekst (Ververs, dekking samenvoegen)

STAP_LIVE_VOORLOPIG = "live_voorlopig"
STAP_LIVE_AFGEROND = "live_afgerond"
STAP_BATCH = "batch"
STAP_VERVERS = "ververs"

HERKOMST_LIVE = "live"
HERKOMST_BATCH = "batch"
HERKOMST_VERVERS = "ververs"
HERKOMST_MARKERING = "markering"

OORDEEL_GEEN = "geen_bijzonderheden"
OORDEEL_AANDACHT = "aandacht"
OORDEEL_ONBEKEND = "onbekend"

GEVOLG_GEBRUIKT = "tekst_gebruikt"
GEVOLG_VERVANGEN = "tekst_vervangen"

CONTEXT_OPEN = "open"  # contextcontrole.OPEN (hier gedupliceerd: deze module importeert niets)
CONTEXT_AUTOMATISCH = "automatisch"  # contextcontrole.AUTOMATISCH

KIND_NO_SPEECH = "geen_spraak"
KIND_AKKOORD = "akkoord"

BEOORDELING_NIET = "niet_beoordeeld"
BEOORDELING_AKKOORD = "akkoord"
BEOORDELING_GECORRIGEERD = "gecorrigeerd"
BEOORDELING_CONFLICT = "conflict"

# Redencodes, in volgorde van belang (de eerste is de hoofdreden).
REDENEN = ("spraak_zonder_tekst", "bekend_verzinsel", "tweede_luisterronde", "los_fragment", "lege_uitvoer",
           "onzekere_herkenning", "herhaling", "te_weinig_tekst", "geen_spraak_kans", "overig")

# Functionele uitleg voor de medewerker: wat te doen, geen interne verwerkingsstappen en
# geen scores. Nooit de tolk of een persoon als oorzaak.
UITLEG = {
    "spraak_zonder_tekst": "Hier is mogelijk spraak gehoord, maar geen tekst herkend. Controleer de opname.",
    "bekend_verzinsel": "Hier is geen betrouwbare tekst herkend. Controleer de opname.",
    "tweede_luisterronde": "Mogelijk onduidelijke spraak. Controleer de opname.",
    "los_fragment": "Kort los geluid, mogelijk geen spraak. Controleer de opname.",
    "lege_uitvoer": "Geen tekst herkend. Controleer de opname.",
    "onzekere_herkenning": "Mogelijk onduidelijke spraak. Controleer de opname.",
    "herhaling": "De tekst herhaalt zich onnatuurlijk. Controleer de opname.",
    "te_weinig_tekst": "Mogelijk ontbreekt hier tekst. Controleer de opname.",
    "geen_spraak_kans": "Mogelijk geen spraak. Controleer de opname.",
    "overig": "Mogelijk onduidelijke spraak. Controleer de opname.",
    OORDEEL_ONBEKEND: "Niet automatisch gecontroleerd. Controleer de opname.",
    BEOORDELING_CONFLICT: "Een eerdere correctie past niet meer bij deze tekst. Beoordeel opnieuw.",
}

# Kenmerken voor bovenliggende AI (vertaalvergelijking en latere modules).
AI_ONGEMARKEERD = "technisch_ongemarkeerd"
AI_ONZEKER = "technisch_onzeker"
AI_ONBEKEND = "kwaliteit_onbekend"
AI_BEVESTIGD = "menselijk_bevestigd"
AI_GECORRIGEERD = "menselijk_gecorrigeerd"
AI_CONTEXT = "contextueel_aangepast"  # automatisch aangepast op basis van de context, door niemand beoordeeld


# ---------- technische kwaliteit vastleggen (schrijvers: Ververs en incrementele batch) ----------

def _codes(why: str) -> List[str]:
    """Redencodes uit de reden van gate_batch_sentence()/evaluate_batch_segment(). De keuring
    zelf blijft daar (ongewijzigd); dit vertaalt alleen haar uitkomst naar vaste codes."""
    why = (why or "").strip()
    if why.startswith("speech_without_text"):
        return ["spraak_zonder_tekst"]
    if why.startswith("coverage_redecode"):
        return ["tweede_luisterronde"]
    if why.startswith("likely_noise"):
        return ["los_fragment"]
    codes = []
    for deel in why.split(","):
        deel = deel.strip()
        code = ("bekend_verzinsel" if deel == "hallucination_pattern"
                else "lege_uitvoer" if deel == "empty_text"
                else "onzekere_herkenning" if deel.startswith("logprob=")
                else "herhaling" if deel.startswith("compr=")
                else "geen_spraak_kans" if deel.startswith("no_speech_prob=")
                else "te_weinig_tekst" if deel.startswith("implausibly_short_for_duration=")
                else "overig" if deel else None)
        if code and code not in codes:
            codes.append(code)
    return sorted(codes, key=REDENEN.index)


def _signalen(seg: Dict[str, Any]) -> Dict[str, Any]:
    def r(x):
        return None if x is None else round(float(x), 3)
    return {"logprob": r(seg.get("avg_logprob")), "compressie": r(seg.get("compression_ratio")),
            "geen_spraak_blok": r(seg.get("no_speech_prob"))}


def kwaliteit_uit_keuring(geaccepteerd: bool, reden: str, zin: Dict[str, Any],
                          gevolg: Optional[str] = None) -> Dict[str, Any]:
    """Het kwaliteitsveld van een segment uit de bestaande keuring (geaccepteerd, reden) en de
    signalen van de zin. gevolg: wat er met de batchtekst gebeurde; standaard vervangen bij een
    markering, anders gebruikt."""
    codes = [] if geaccepteerd else (_codes(reden) or ["overig"])
    if gevolg is None:
        gevolg = GEVOLG_VERVANGEN if zin.get("unreliable") else GEVOLG_GEBRUIKT
    return {"regels_versie": REGELS_VERSIE,
            "oordeel": OORDEEL_GEEN if geaccepteerd else OORDEEL_AANDACHT,
            "reden": codes[0] if codes else None, "redenen": codes,
            "gevolg": gevolg, "signalen": _signalen(zin)}


def kwaliteit_samen(delen: Iterable[Dict[str, Any]], gevolg: str) -> Optional[Dict[str, Any]]:
    """Eén kwaliteitsveld voor een stuk dat uit meerdere zinnen bestaat (incrementele
    batchgroep): aandacht zodra één zin aandacht vraagt. Geen zinnen -> None (onbekend)."""
    delen = list(delen)
    if not delen:
        return None
    codes = sorted({c for d in delen for c in d.get("redenen") or []}, key=REDENEN.index)
    return {"regels_versie": REGELS_VERSIE, "oordeel": OORDEEL_AANDACHT if codes else OORDEEL_GEEN,
            "reden": codes[0] if codes else None, "redenen": codes, "gevolg": gevolg, "signalen": {}}


def ruwe_tekst(zin: Dict[str, Any]) -> str:
    """De werkelijke batchuitvoer van een zin, ook als een markering haar vervangt. Een
    aandachtspunt zonder tekst (placeholder) had geen batchuitvoer: leeg."""
    if zin.get("placeholder"):
        return ""
    return (zin.get("hallucination_text") or zin.get("text") or "").strip()


# ---------- lezen ----------

def machine_text(seg: Dict[str, Any]) -> str:
    """De machinetekst van een segment: text_final, nooit text_batch."""
    return (seg.get("text_final") or "").strip()


def is_text_segment(seg: Dict[str, Any]) -> bool:
    return not str(seg.get("id", "")).startswith("gap_") and bool(machine_text(seg))


def tekst_zonder_context(seg: Dict[str, Any]) -> str:
    """De toegepaste menselijke correctie, anders de machinetekst -- zonder automatische contextcorrectie. Dit
    gaat naar het taalmodel van de contextcontrole (een automatische aanpassing voedt zichzelf nooit)."""
    corr = seg.get("correction") or {}
    if corr.get("status") == "toegepast":
        return seg.get("text_corrected") or ""
    return machine_text(seg)


def context_auto(seg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """De automatische contextcorrectie op dit segment (contextcontrole.annoteer), alleen als er geen
    menselijke beslissing op ligt. None = geen."""
    ca = seg.get("context_auto")
    corr = seg.get("correction") or {}
    if not isinstance(ca, dict) or corr.get("status") in ("toegepast", "conflict"):
        return None
    return ca


def effective_text(seg: Dict[str, Any]) -> str:
    """Wat er nu geldt: de menselijke correctie (correctielaag), anders een automatische contextcorrectie,
    anders de machinetekst. Mens > automatisch > machine."""
    corr = seg.get("correction") or {}
    if corr.get("status") == "toegepast":
        return seg.get("text_corrected") or ""
    ca = context_auto(seg)
    if ca is not None:
        return ca["tekst"]
    return machine_text(seg)


def kwaliteitsoordeel(seg: Dict[str, Any]) -> str:
    k = seg.get("kwaliteit")
    if not isinstance(k, dict) or k.get("oordeel") not in (OORDEEL_GEEN, OORDEEL_AANDACHT):
        return OORDEEL_ONBEKEND
    return k["oordeel"]


def beoordeling(seg: Dict[str, Any]) -> str:
    corr = seg.get("correction") or {}
    if corr.get("status") == "conflict":
        return BEOORDELING_CONFLICT
    if corr.get("status") != "toegepast":
        return BEOORDELING_NIET
    return BEOORDELING_AKKOORD if corr.get("kind") == KIND_AKKOORD else BEOORDELING_GECORRIGEERD


def is_definitief(seg: Dict[str, Any]) -> bool:
    """Deel van het definitieve transcript (Ververs). Alleen daar gelden aandachtspunten."""
    return (seg.get("verwerking") or {}).get("stap") == STAP_VERVERS


def is_markering(seg: Dict[str, Any]) -> bool:
    return (seg.get("verwerking") or {}).get("herkomst_tekst") == HERKOMST_MARKERING


def segment_status(seg: Dict[str, Any]) -> Dict[str, Any]:
    """DE afleiding voor scherm, verslag, manifest, auditlog en AI. seg = een tekstsegment ná
    apply_corrections(). Slaat niets op."""
    oordeel = kwaliteitsoordeel(seg)
    reden = (seg.get("kwaliteit") or {}).get("reden") if oordeel == OORDEEL_AANDACHT else None
    beo = beoordeling(seg)
    definitief = is_definitief(seg)
    technisch = beo == BEOORDELING_CONFLICT or (
        beo == BEOORDELING_NIET and definitief and oordeel in (OORDEEL_AANDACHT, OORDEEL_ONBEKEND))
    # Contextcontrole (contextcontrole.annoteer): een open voorstel is een aandachtspunt, apart van en naast de
    # technische bevinding. Negeren sluit alleen het contextpunt; een technisch punt blijft open.
    # Een automatische contextcorrectie in een kritieke passage (ontkenning, persoon, getal, woordvorm, ...) blijft
    # een aandachtspunt: de medewerker luistert die terug (ADR-003). Een gewone automatische correctie niet.
    ctx = seg.get("context") if isinstance(seg.get("context"), dict) else None
    auto = context_auto(seg) if beo == BEOORDELING_NIET else None
    context_open = (bool(ctx) and (ctx.get("status") == CONTEXT_OPEN or bool(auto and auto.get("kritiek")))
                    # ook op een verbeterde regel: een tweede voorstel over een ander stuk van die regel
                    and beo in (BEOORDELING_NIET, BEOORDELING_GECORRIGEERD) and definitief)
    aandachtspunt = technisch or context_open
    if beo == BEOORDELING_CONFLICT:
        uitleg = UITLEG[BEOORDELING_CONFLICT]
    elif oordeel == OORDEEL_AANDACHT:
        uitleg = UITLEG.get(reden or "overig", UITLEG["overig"])
    elif oordeel == OORDEEL_ONBEKEND:
        uitleg = UITLEG[OORDEEL_ONBEKEND]
    else:
        uitleg = None
    corr = seg.get("correction") or {}
    menselijk = beo in (BEOORDELING_AKKOORD, BEOORDELING_GECORRIGEERD)
    return {
        "tekst": effective_text(seg),
        "markering": is_markering(seg) and beo not in (BEOORDELING_AKKOORD, BEOORDELING_GECORRIGEERD),
        "definitief": definitief,
        "verwerking": (seg.get("verwerking") or {}).get("stap"),
        "kwaliteit": oordeel,
        "kwaliteit_reden": reden,
        "beoordeling": beo,
        "beoordeeld_door": corr.get("user") if menselijk else None,
        "beoordeeld_op": corr.get("ts") if menselijk else None,
        "aandachtspunt": aandachtspunt,
        # waarom: technisch en/of context (één aandachtspunt per segment, nooit dubbel geteld)
        "aandacht_technisch": technisch,
        "aandacht_context": context_open,
        "context": ctx,
        # automatisch aangepast op basis van de context (nooit een menselijke beoordeling): herkend + aangepast
        "context_auto": auto,
        # uitleg blijft ook na beoordeling beschikbaar (de technische bevinding verdwijnt niet)
        "uitleg": uitleg,
        # pas een vinkje als er op deze regel niets meer openstaat
        "vinkje": menselijk and not context_open,
    }


def ai_kenmerk(status: Dict[str, Any]) -> str:
    """Eén van zes kenmerken voor bovenliggende AI. Menselijk gaat voor technisch; een automatische
    contextcorrectie (door niemand beoordeeld) heeft een eigen kenmerk."""
    if status["beoordeling"] == BEOORDELING_GECORRIGEERD and not status.get("aandacht_context"):
        return AI_GECORRIGEERD
    if status["beoordeling"] == BEOORDELING_AKKOORD:
        return AI_BEVESTIGD
    if status["kwaliteit"] == OORDEEL_AANDACHT or status.get("aandacht_context"):
        return AI_ONZEKER
    if status.get("context_auto"):
        return AI_CONTEXT
    if status["kwaliteit"] == OORDEEL_ONBEKEND:
        return AI_ONBEKEND
    return AI_ONGEMARKEERD


def is_onzeker_voor_ai(kenmerk: str) -> bool:
    return kenmerk in (AI_ONZEKER, AI_ONBEKEND)


def ai_invoer(segmenten: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Generieke invoer voor elke AI-functie: per tekstsegment de EFFECTIEVE tekst (met
    menselijke correcties) plus de kwaliteits- en beoordelingsstatus, gestructureerd. Nooit
    text_batch. Een markering ("[geen betrouwbare tekst]") gaat mee als markering: technische
    onzekerheid sluit een passage nooit uit. Een correctie "geen spraak" valt weg (lege tekst)."""
    uit = []
    for sg in segmenten:
        if not is_text_segment(sg):
            continue
        st = segment_status(sg)
        if not st["tekst"].strip():
            continue
        uit.append({
            "channel_id": sg.get("channel_id"), "start_ms": sg.get("start_ms"), "end_ms": sg.get("end_ms"),
            "sessie_start_ms": sg.get("sessie_start_ms"), "tijd_onzekerheid_ms": sg.get("tijd_onzekerheid_ms"),
            "tijd_onbekend": bool(sg.get("tijd_onbekend")),
            "text": st["tekst"], "markering": st["markering"],
            "kwaliteit": st["kwaliteit"], "kwaliteit_reden": st["kwaliteit_reden"],
            "beoordeling": st["beoordeling"] if st["beoordeling"] != BEOORDELING_CONFLICT else BEOORDELING_NIET,
            "ai_kenmerk": ai_kenmerk(st),
            # alleen DAT de context aanleiding geeft tot twijfel, met de categorie; nooit het alternatief
            "context_signaal": _context_signaal(st),
            # automatisch aangepast: wat de spraakherkenning herkende gaat altijd mee (nooit alleen de aanpassing)
            **({"herkend": machine_text(sg)} if st.get("context_auto") else {}),
        })
    return uit


def _context_signaal(st: Dict[str, Any]) -> Optional[str]:
    if not st.get("aandacht_context"):
        return None
    cats = [v.get("categorie") for v in (st.get("context") or {}).get("voorstellen") or []
            if v.get("status") in (CONTEXT_OPEN, CONTEXT_AUTOMATISCH)]
    return next((c for c in ("kritiek", "naam", "betekenis", "signalering") if c in cats), "signalering")


def tel(statussen: Iterable[Dict[str, Any]]) -> Dict[str, int]:
    """Tellingen voor auditlog en manifest."""
    statussen = list(statussen)
    return {
        "aandachtspunten_open": sum(1 for s in statussen if s["aandachtspunt"]),
        "akkoord": sum(1 for s in statussen if s["beoordeling"] == BEOORDELING_AKKOORD),
        "gecorrigeerd": sum(1 for s in statussen if s["beoordeling"] == BEOORDELING_GECORRIGEERD),
        "technisch_aandacht": sum(1 for s in statussen if s["kwaliteit"] == OORDEEL_AANDACHT),
        "kwaliteit_onbekend": sum(1 for s in statussen if s["kwaliteit"] == OORDEEL_ONBEKEND),
        "context_open": sum(1 for s in statussen if s.get("aandacht_context")),
        "context_automatisch": sum(1 for s in statussen if s.get("context_auto")),
    }
