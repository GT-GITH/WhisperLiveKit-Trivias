"""Lokale adapter: elk OpenAI-compatibel endpoint (/v1/chat/completions) op deze machine of in een opgegeven
intern netwerk -- vLLM of Ollama on-prem, of het interne AI-platform van de klant. Alleen stdlib (urllib).

Een endpoint buiten 127.0.0.1/localhost/::1 en buiten `intern_netwerk` geldt als EXTERN; dan weigert
taalmodel.Taalmodel tenzij externe verwerking voor deze omgeving uitdrukkelijk is toegestaan.

Zoals gemeten (tests/e2e/context_lokaal.py, docs/reviews/2026-12-21-meting-onprem-context.md): systeem- en
gebruikersbericht, max_tokens, chat_template_kwargs (nadenken aan/uit) en de sampling uit het profiel. Het
denkdeel komt bij vLLM apart terug (reasoning) of staat vóór een scheidingsteken; het gaat er altijd af en
wordt niet bewaard.
"""

from __future__ import annotations

import ipaddress
import json
import os
import socket
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from whisperlivekit.taalmodel import Antwoord, Instellingen, Opdracht, TaalmodelFout, nu_s

LOKAAL, INTERN, EXTERN = "lokaal", "intern", "extern"


def soort_endpoint(url: Optional[str], intern_netwerk: List[str]) -> str:
    """lokaal (deze machine) | intern (een opgegeven intern netwerk of hostnaam) | extern."""
    host = (urlparse(url or "").hostname or "").lower()
    if not host:
        return EXTERN
    if host in ("localhost", "::1") or host.endswith(".localhost"):
        return LOKAAL
    netten, namen = [], set()
    for n in intern_netwerk or []:
        try:
            netten.append(ipaddress.ip_network(n, strict=False))
        except ValueError:
            namen.add(n.lower())
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # een hostnaam: alleen intern als hij letterlijk is opgegeven. Niet zelf opzoeken: een naam die
        # vandaag intern resolvet, kan morgen naar buiten wijzen.
        return INTERN if host in namen else EXTERN
    if ip.is_loopback:
        return LOKAAL
    return INTERN if any(ip in n for n in netten) else EXTERN


class LokaleAdapter:
    def __init__(self, inst: Instellingen):
        self.inst = inst
        self.verwerkingswijze = soort_endpoint(inst.endpoint, inst.intern_netwerk)
        self.extern = self.verwerkingswijze == EXTERN

    def _body(self, opdracht: Opdracht) -> Dict[str, Any]:
        p = self.inst.instellingen
        body: Dict[str, Any] = {
            "model": self.inst.model,
            "messages": [{"role": "system", "content": opdracht.systeem},
                         {"role": "user", "content": opdracht.bericht}],
            "max_tokens": opdracht.max_antwoord_tokens or p.get("max_tokens") or 4096,
        }
        for k in ("temperature", "top_p", "top_k", "seed"):
            if p.get(k) is not None:
                body[k] = p[k]
        if p.get("nadenken") is not None:
            body["chat_template_kwargs"] = {"enable_thinking": bool(p["nadenken"])}
        return body

    def vraag(self, opdracht: Opdracht) -> Antwoord:
        url = (self.inst.endpoint or "").rstrip("/") + "/chat/completions"
        kop = {"Content-Type": "application/json"}
        if self.inst.sleutel_env:
            sleutel = os.environ.get(self.inst.sleutel_env)
            if sleutel:
                kop["Authorization"] = "Bearer " + sleutel
        t0 = nu_s()
        verzoek = urllib.request.Request(url, json.dumps(self._body(opdracht)).encode("utf-8"), kop)
        try:
            with urllib.request.urlopen(verzoek, timeout=self.inst.timeout_s) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            raise TaalmodelFout(f"taalmodel gaf fout {e.code}") from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            raise TaalmodelFout(f"taalmodel niet bereikbaar ({type(e).__name__})") from None
        except ValueError:
            raise TaalmodelFout("taalmodel gaf geen leesbaar antwoord") from None
        try:
            keuze = data["choices"][0]
            tekst = keuze["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise TaalmodelFout("taalmodel gaf geen leesbaar antwoord") from None
        scheiding = self.inst.instellingen.get("denkdeel_verwijderen")
        if scheiding and scheiding in tekst:
            tekst = tekst.rsplit(scheiding, 1)[-1]
        gebruik = data.get("usage") or {}
        verbruik = ({"invoer": gebruik.get("prompt_tokens"), "uitvoer": gebruik.get("completion_tokens")}
                    if gebruik else None)
        return Antwoord(tekst=tekst.strip(), model_antwoordde=data.get("model"), verbruik=verbruik,
                        duur_s=round(nu_s() - t0, 2), afgekapt=keuze.get("finish_reason") == "length")
