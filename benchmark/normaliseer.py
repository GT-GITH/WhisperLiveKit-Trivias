"""Normalisatie v1: dezelfde als de nulmeting (tests/e2e/nulmeting_score.tokens): hoofdletters, leestekens,
i/ı en accenten tellen niet; uitgeschreven getallen worden cijfers (nl, tr).

De versie staat in elke selectie en elke run. Een andere normalisatie = een nieuwe versie, nooit stil.
"""

from __future__ import annotations

import hashlib
import inspect
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests" / "e2e"))
import nulmeting_score as _N  # noqa: E402

VERSIE = "v1"


def woorden(tekst: str, taal: str) -> list:
    return [t for t, _z in _N.tokens(tekst or "", taal) if t]


def tekens(tekst: str, taal: str) -> str:
    return " ".join(woorden(tekst, taal))


def vingerafdruk() -> str:
    """Hash van de broncode van de normalisatie: verandert die, dan zie je dat in de run."""
    bron = inspect.getsource(_N.woord) + inspect.getsource(_N.nl_getal) + inspect.getsource(_N.tokens)
    return hashlib.sha256(bron.encode("utf-8")).hexdigest()[:16]
