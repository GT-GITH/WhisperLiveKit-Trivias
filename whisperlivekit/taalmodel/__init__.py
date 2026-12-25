"""Model- en provideronafhankelijke aansluiting op een taalmodel (contextcontrole; later ook andere modules).

Ontwerp: docs/reviews/2026-12-22-voorstel-contextcontrole.md §7a/§7b.

    functionele module (bv. contextcontrole.py)        taalmodel/ (generiek)                  adapters
    bouwt een Opdracht, kent geen provider  ──────►  Taalmodel.vraag(opdracht)  ──────►  lokaal (OpenAI-compatibel)  MVP
                                                       - poort: extern toegestaan?          intern klantplatform       MVP (zelfde adapter)
    leest en valideert het Antwoord          ◄──────   - geen terugval                       anthropic / openai extern  later
                                                       - herkomst                            eigen protocol (nieuw)     later

- Een adapter zet een Opdracht om naar het protocol van de provider en het antwoord terug naar Antwoord.
  Verder niets: lezen en valideren van de inhoud gebeurt centraal in de functionele module.
- Configuratie per klantomgeving (serverbestand of CLI van de beheerder; nooit via de UI of een API):
  provider, endpoint, model, profiel, sleutel (alleen de NAAM van een omgevingsvariabele), en
  `extern_toegestaan` (standaard False).
- Externe verwerking: alleen als `extern_toegestaan` voor deze omgeving aan staat. Een endpoint buiten deze
  machine en buiten de opgegeven interne netwerken geldt als extern. Er is GEEN terugval: is de ingestelde
  provider onbereikbaar, dan mislukt de vraag.
- Geheimen: de sleutel wordt bij elke vraag uit de omgeving gelezen en staat nooit in beschrijving(),
  herkomst, bestanden of logregels.

Puur Python (stdlib): tests/test_taalmodel.py.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

PROFIELEN_PAD = Path(__file__).with_name("profielen.json")


class TaalmodelFout(RuntimeError):
    """De vraag is mislukt (onbereikbaar, fout antwoord, afgekapt). Nooit stil 'geen meldingen'."""


class ExternNietToegestaan(TaalmodelFout):
    """De ingestelde aansluiting verwerkt buiten deze omgeving, terwijl dat hier niet is toegestaan."""


@dataclass
class Opdracht:
    """De functionele vraag, los van elke provider."""
    systeem: str
    bericht: str
    max_antwoord_tokens: Optional[int] = None  # None = uit het profiel


@dataclass
class Antwoord:
    tekst: str                      # alleen het antwoord, zonder denkdeel
    model_antwoordde: Optional[str]
    verbruik: Optional[Dict[str, int]]
    duur_s: float
    afgekapt: bool = False


@dataclass
class Instellingen:
    """Wat een adapter nodig heeft. `instellingen` = modelinstellingen uit het profiel."""
    provider: str
    endpoint: Optional[str]
    model: str
    profiel: str
    instellingen: Dict[str, Any] = field(default_factory=dict)
    sleutel_env: Optional[str] = None
    intern_netwerk: List[str] = field(default_factory=list)
    timeout_s: float = 1800.0


def laad_profielen(pad: Path = PROFIELEN_PAD) -> Dict[str, Dict[str, Any]]:
    return json.loads(pad.read_text(encoding="utf-8"))


class Taalmodel:
    """Eén ingestelde aansluiting. vraag() is thread-safe zolang de adapter dat is (de lokale is dat)."""

    def __init__(self, adapter: Any, instellingen: Instellingen, extern_toegestaan: bool = False):
        self.adapter = adapter
        self.inst = instellingen
        self.extern_toegestaan = bool(extern_toegestaan)
        if self.adapter.extern and not self.extern_toegestaan:
            raise ExternNietToegestaan(
                f"aansluiting '{instellingen.provider}' verwerkt buiten deze omgeving en externe verwerking "
                f"is hier niet toegestaan")

    @property
    def extern(self) -> bool:
        return bool(self.adapter.extern)

    def vraag(self, opdracht: Opdracht) -> Antwoord:
        if self.adapter.extern and not self.extern_toegestaan:  # ook als iemand het object later wijzigt
            raise ExternNietToegestaan("externe verwerking is hier niet toegestaan")
        return self.adapter.vraag(opdracht)

    def herkomst(self) -> Dict[str, Any]:
        """Herleidbaar vastleggen per run: geen URL (kan een geheim of intern adres bevatten), geen sleutel."""
        return {"provider": self.inst.provider, "adapter": type(self.adapter).__name__,
                "verwerkingswijze": self.adapter.verwerkingswijze, "extern": self.extern,
                "model": self.inst.model, "revisie": self.inst.instellingen.get("revisie"),
                "profiel": self.inst.profiel,
                # max_parallel hoort bij de hardware, niet bij het antwoord (staat per run in run_gestart)
                "instellingen": {k: v for k, v in self.inst.instellingen.items()
                                 if k not in ("revisie", "gemeten", "max_parallel")}}

    def sleutel(self) -> str:
        """Alles van deze aansluiting dat een antwoord kan beïnvloeden: voor hergebruik van antwoorden."""
        h = self.herkomst()
        data = {k: h[k] for k in ("provider", "adapter", "verwerkingswijze", "model", "revisie", "profiel",
                                  "instellingen")}
        return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def bouw(config: Dict[str, Any], profielen: Optional[Dict[str, Dict[str, Any]]] = None) -> Optional[Taalmodel]:
    """Uit de omgevingsconfiguratie:

        {"provider": "lokaal", "endpoint": "http://127.0.0.1:8001/v1", "model": "...", "profiel": "...",
         "sleutel_env": null, "intern_netwerk": ["10.0.0.0/8"], "extern_toegestaan": false}

    None als de module uit staat (geen provider). Een fout in de configuratie of een niet-toegestane externe
    aansluiting geeft een exceptie: de beheerder moet dat zien, er wordt niet stil iets anders gekozen."""
    provider = (config or {}).get("provider")
    if not provider or provider == "uit":
        return None
    profielen = profielen if profielen is not None else laad_profielen()
    naam = config.get("profiel") or config.get("model")
    profiel = dict(profielen.get(naam) or {})
    if not profiel and config.get("profiel"):
        raise ValueError(f"onbekend modelprofiel '{naam}'")
    model = config.get("model") or profiel.get("model")
    if not model:
        raise ValueError("geen model ingesteld")
    inst = Instellingen(provider=provider, endpoint=config.get("endpoint"), model=model, profiel=naam or model,
                        instellingen={k: v for k, v in profiel.items() if k != "model"},
                        sleutel_env=config.get("sleutel_env"), intern_netwerk=list(config.get("intern_netwerk") or []),
                        timeout_s=float(config.get("timeout_s") or 1800.0))
    if provider == "lokaal":
        from whisperlivekit.taalmodel.lokaal import LokaleAdapter
        adapter = LokaleAdapter(inst)
    elif provider in ("anthropic", "openai_extern", "intern_platform"):
        # Past in de architectuur (eigen adapter per protocol), maar is in de MVP niet gebouwd.
        raise NotImplementedError(f"aansluiting '{provider}' is in deze versie nog niet beschikbaar")
    else:
        raise ValueError(f"onbekende aansluiting '{provider}'")
    return Taalmodel(adapter, inst, extern_toegestaan=bool(config.get("extern_toegestaan")))


def nu_s() -> float:
    return time.monotonic()
