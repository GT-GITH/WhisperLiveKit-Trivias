"""Talen die Trivias officieel ondersteunt.

Een taal komt hier pas bij nadat we zelf een bruikbaar model hebben gevonden en het hebben
doorgetest (besluit 2026-12-09). Andere talen weigert de server bij het verbinden, ook als
iemand de UI omzeilt. De keuzelijst in web_trivias/app.js (LANGUAGES) moet gelijk lopen met
deze set; tests/test_supported_languages.py controleert dat.
"""
from typing import Optional

SUPPORTED = frozenset({"nl", "en", "ar", "ar_ma", "ar_dz", "fa", "tr"})


def is_supported(code: Optional[str]) -> bool:
    """Leeg/None = geen taal meegegeven (serverstandaard), dat is toegestaan."""
    return not code or code in SUPPORTED
