"""Talen zonder spraakherkenning (Whisper kent ze niet): alleen opname, geen tekst.

Tot 2026-12-08 crashte zo'n kanaal bij het verbinden en werd er NIETS opgenomen. Nu loopt de
opname gewoon door en krijgt elk stuk spraak een regel met deze markering: zichtbaar,
terugluisterbaar en nooit met vinkje. Nooit stil een andere taal pakken: dat geeft verzonnen
tekst.
"""
from typing import Optional

LABELS = {"ti": "Tigrinya", "ku": "Koerdisch"}
SUFFIX = ": alleen opname, geen tekst]"

# Tolk met zo'n taal als tweede taal: is dit de bekende taal of niet? Gemeten met large-v3
# (89 nl, 142 ti, 150 ckb): Nederlands van >= 2 s krijgt in 98% kans > 0,5, ti/ckb nooit.
# Korte Nederlandse uitingen scoren lager, daarom telt 'niet de bekende taal' voor een kwart.
OTHER_WEIGHT = 0.25


def marker(lang: Optional[str]) -> str:
    return f"[{LABELS.get(lang or '', lang or 'onbekende taal')}{SUFFIX}"


def is_marker(text: Optional[str]) -> bool:
    return (text or "").strip().endswith(SUFFIX)


def order_pair(lang1, lang2, known):
    """Taalpaar met de bekende taal voorop; None als het geen bruikbaar paar is."""
    if not lang1 or not lang2 or lang1 == lang2 or "auto" in (lang1, lang2):
        return None
    if lang1 in known:
        return (lang1, lang2)
    return (lang2, lang1) if lang2 in known else None


def p_known(p: float) -> float:
    """Kans op de bekende taal (uit alle talen) -> kans binnen 'bekend of onbekend'."""
    return p / max(p + OTHER_WEIGHT * (1.0 - p), 1e-9)
