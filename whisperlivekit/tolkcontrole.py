"""Tolkcontrole: zoekt weggelaten en toegevoegde stukken in de tolkbeurten (module 1).

Opzet (besluiten user 2026-12-12)
---------------------------------
- Draait ACHTERAF op het definitieve transcript (na Ververs), nooit op de live-tekst:
  tijdens een Pauze als tussenstap vóór het afsluiten van het gehoor, of na Stop.
- Eén vraag aan een taalmodel met het hele gehoor; het model zoekt alleen tolkbeurten
  waarin een stuk van minstens 4 woorden aan één kant helemaal ontbreekt. Dit is de
  opdracht die in de handmatige proef werkte (scripts/tolkcontrole/README.md:
  Claude 11-12/15, 0 onterecht; Qwen3-235B-Thinking 13-14/15, 1 onterecht).
- Het model STELT VOOR, de medewerker beoordeelt elke melding met de audio erbij
  (ADR-001 regel 7). Een melding is nooit los van haar herkomst te zien.

Herkomst (ADR-001)
------------------
Alles in recordings/session_<id>.tolkcontrole.jsonl (alleen toevoegen):

    {"type": "run_gestart", "run_id", "ts", "user", "aanbieder", "model", "extern",
     "prompt_versie", "transcript_sha256", "prompt"}
    {"type": "run_klaar", "run_id", "ts", "duur_s", "model_antwoordde", "antwoord",
     "meldingen": [...], "verbruik"}
    {"type": "run_mislukt", "run_id", "ts", "fout", "antwoord"}
    {"type": "beoordeling", "run_id", "melding_id", "ts", "user", "oordeel",
     "opnieuw_om_ms", "toelichting"}

Elke melding draagt beide beurten (kanaal + start/eind-ms), dus het audiofragment is
altijd af te spelen en na te gaan.

Puur Python (geen fastapi/torch), los te testen: tests/test_tolkcontrole.py.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("whisperlivekit.tolkcontrole")

RECORDINGS_DIR = Path("recordings")

TAALNAAM = {"nl": "Nederlands", "en": "Engels", "ar": "Arabisch", "fa": "Perzisch", "tr": "Turks"}
ROLNAAM = {"employee": "hoormedewerker", "interpreter": "tolk", "foreign": "vreemdeling",
           "lawyer": "gemachtigde", "default": "spreker"}

OORDELEN = ("terecht", "niet_terecht", "opnieuw_gevraagd")

# Woordelijk de opdracht uit de handmatige proef (Log/chatgpt_plak/maak.py), met twee
# aanpassingen voor echte gehoren: "fictief" eruit, en de taal/deelnemers uit de sessie.
KOP = ("Hieronder staat de automatische spraakherkenning (Whisper) van een asielgehoor bij de IND. "
       "Er spreken {deelnemers}. Bij elke tolkbeurt staat welke beurt hij vertaalt. "
       "De spraakherkenning verstaat soms woorden verkeerd.\n\n"
       "Opdracht: zoek alleen tolkbeurten waarin een stuk van minstens 4 woorden aan de ene kant staat "
       "en aan de andere kant helemaal ontbreekt:\n"
       "- weglating: de spreker zei het, de tolk liet het weg;\n"
       "- toevoeging: de tolk zei het, de spreker zei het niet.\n"
       "Negeer al het andere: andere getallen, namen of plaatsen, woordkeuze, en woorden die de "
       "spraakherkenning verkeerd verstond.\n\n"
       "Antwoord als lijst, per melding één regel: tolkbeurt | weglating of toevoeging | het ontbrekende "
       "of toegevoegde stuk letterlijk | korte uitleg. Is er niets, zeg dan \"geen\".\n\n")
PROMPT_VERSIE = hashlib.sha256(KOP.encode("utf-8")).hexdigest()[:12]

_file_lock = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def rol(channel_id: str) -> str:
    if not channel_id:
        return "default"
    return "foreign" if channel_id.startswith("foreign") else channel_id


# ---------- beurten ----------

def bouw_beurten(segmenten: List[Dict[str, Any]], talen: Dict[str, str]) -> List[Dict[str, Any]]:
    """Segmenten (chronologisch, met channel_id, start_ms, end_ms, text) -> beurten.

    Opeenvolgende segmenten van hetzelfde kanaal vormen één beurt. Een tolkbeurt vertaalt de
    laatste beurt van iemand anders vóór hem (`bron`). De taal van de tolk is de andere taal
    van dat paar: segmenten dragen geen eigen taal, de tolk spreekt per beurt beide talen."""
    beurten: List[Dict[str, Any]] = []
    for seg in sorted(segmenten, key=lambda s: s.get("start_ms") or 0):
        tekst = " ".join(str(seg.get("text") or "").split())
        if not tekst:
            continue
        ch = seg["channel_id"]
        if beurten and beurten[-1]["channel_id"] == ch:
            b = beurten[-1]
            b["text"] += " " + tekst
            b["end_ms"] = max(b["end_ms"], seg.get("end_ms") or b["end_ms"])
            continue
        beurten.append({"n": len(beurten) + 1, "channel_id": ch, "rol": rol(ch),
                        "start_ms": seg.get("start_ms") or 0, "end_ms": seg.get("end_ms") or 0,
                        "text": tekst, "taal": talen.get(ch), "bron": None})
    vreemd = next((talen.get(b["channel_id"]) for b in beurten if b["rol"] == "foreign"), None)
    for i, b in enumerate(beurten):
        if b["rol"] != "interpreter":
            continue
        bron = next((x for x in reversed(beurten[:i]) if x["rol"] != "interpreter"), None)
        if bron is None:
            continue
        b["bron"] = bron["n"]
        if vreemd:
            b["taal"] = "nl" if bron["taal"] == vreemd else vreemd
    return beurten


def maak_prompt(beurten: List[Dict[str, Any]]) -> str:
    """De hele vraag aan het model: opdracht + het gehoor, één regel per beurt."""
    deel = []
    for r in ("employee", "lawyer", "foreign", "default"):
        talen = sorted({TAALNAAM.get(b["taal"], b["taal"] or "?") for b in beurten if b["rol"] == r})
        if talen:
            deel.append(f"de {ROLNAAM[r]} ({', '.join(talen)})")
    if any(b["rol"] == "interpreter" for b in beurten):
        deel.append("de tolk (vertaalt elke beurt naar de andere taal)")
    deelnemers = ", ".join(deel[:-1]) + (" en " if len(deel) > 1 else "") + deel[-1] if deel else "meerdere mensen"
    regels = []
    for b in beurten:
        kop = f"[beurt {b['n']}] {ROLNAAM.get(b['rol'], b['rol'])} ({TAALNAAM.get(b['taal'], b['taal'] or '?')})"
        if b["rol"] == "interpreter" and b["bron"]:
            kop += f", vertaalt beurt {b['bron']}"
        regels.append(f"{kop}: {b['text']}")
    return KOP.format(deelnemers=deelnemers) + "\n".join(regels) + "\n"


# ---------- antwoord lezen ----------

class OnleesbaarAntwoord(ValueError):
    pass


def lees_antwoord(antwoord: str, beurten: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Antwoord -> meldingen. Elke regel 'tolkbeurt | soort | stuk | uitleg'. "geen" = niets.

    Een antwoord zonder één leesbare regel en zonder "geen" is ONLEESBAAR (fout), nooit
    stilzwijgend "0 meldingen": dan zou de medewerker ten onrechte denken dat alles klopt.
    Een regel over een beurt die geen tolkbeurt is, komt mee met `beurt_onbekend` zodat
    de mens hem ziet in plaats van dat hij wegvalt."""
    per_n = {b["n"]: b for b in beurten}
    meldingen = []
    for ruw in antwoord.splitlines():
        regel = ruw.strip().strip("|").strip()
        delen = [d.strip().strip("*").strip() for d in regel.split("|")]
        if len(delen) < 3:
            continue
        m = re.search(r"\d+", delen[0])
        if not m or set(delen[1]) <= set("-: "):
            continue  # kopregel of scheidingslijn van een tabel
        n = int(m.group())
        soort = delen[1].lower()
        soort = "weglating" if "weg" in soort else "toevoeging" if "toe" in soort else soort
        tolk = per_n.get(n)
        bron = per_n.get(tolk["bron"]) if tolk and tolk["rol"] == "interpreter" and tolk["bron"] else None
        meldingen.append({
            "melding_id": uuid.uuid4().hex[:12],
            "tolkbeurt": n, "soort": soort, "stuk": delen[2],
            "uitleg": " | ".join(delen[3:]),
            "beurt_onbekend": bron is None,
            "tolk": _fragment(tolk) if tolk else None,
            "spreker": _fragment(bron) if bron else None,
        })
    if not meldingen:
        # "geen" als eerste regel (opmaak als **geen** of "Geen." mag), eventueel met uitleg erna.
        eerste = next((r for r in antwoord.splitlines() if r.strip()), "")
        if re.sub(r"[^a-z]", "", eerste.lower()) == "geen":
            return []
        raise OnleesbaarAntwoord("het antwoord van het taalmodel is niet te lezen als lijst of als 'geen'")
    return meldingen


def _fragment(b: Dict[str, Any]) -> Dict[str, Any]:
    return {"n": b["n"], "channel_id": b["channel_id"], "rol": b["rol"], "taal": b["taal"],
            "start_ms": b["start_ms"], "end_ms": b["end_ms"], "text": b["text"]}


# ---------- taalmodel ----------

class TolkLLM:
    """Eén vraag, één tekstantwoord. Twee aansluitingen:
    - "openai": elk OpenAI-compatibel endpoint (vLLM/Ollama on-prem, of het model van de
      klant zelf); het denkdeel van een denkmodel (<think>...</think>) gaat eraf.
    - "anthropic": Claude via de Anthropic-bibliotheek. ALLEEN voor de demo met
      testgegevens: vereist --llm-extern (bewuste opt-in), en de UI toont dan een banner."""

    def __init__(self, aanbieder: str, model: str, base_url: Optional[str], api_key: Optional[str],
                 extern: bool, effort: str = "medium", timeout_s: float = 1800.0):
        self.aanbieder, self.model, self.base_url, self.extern = aanbieder, model, base_url, extern
        self.effort = effort
        if aanbieder == "anthropic":
            import anthropic  # lazy: alleen nodig voor de demo-opzet (pip install anthropic)
            kw: Dict[str, Any] = {"timeout": timeout_s}
            if api_key:
                kw["api_key"] = api_key
            if base_url:
                kw["base_url"] = base_url
            self._client = anthropic.Anthropic(**kw)
        else:
            from openai import OpenAI
            self._client = OpenAI(base_url=base_url, api_key=api_key or "not-needed", timeout=timeout_s)

    def beschrijving(self) -> Dict[str, Any]:
        return {"aanbieder": self.aanbieder, "model": self.model, "extern": self.extern,
                "effort": self.effort if self.aanbieder == "anthropic" else None}

    def vraag(self, prompt: str) -> Dict[str, Any]:
        """-> {"tekst", "model_antwoordde", "verbruik"}. Fouten gaan naar de aanroeper."""
        if self.aanbieder == "anthropic":
            with self._client.beta.messages.stream(
                model=self.model, max_tokens=64000,
                thinking={"type": "adaptive"}, output_config={"effort": self.effort},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                messages=[{"role": "user", "content": prompt}],
            ) as stream:
                msg = stream.get_final_message()
            if msg.stop_reason == "refusal":
                raise RuntimeError("het taalmodel weigerde de vraag")
            if msg.stop_reason == "max_tokens":
                raise RuntimeError("het antwoord van het taalmodel is afgebroken (max_tokens)")
            tekst = "".join(b.text for b in msg.content if b.type == "text")
            return {"tekst": tekst, "model_antwoordde": msg.model,
                    "verbruik": {"invoer": msg.usage.input_tokens, "uitvoer": msg.usage.output_tokens}}
        r = self._client.chat.completions.create(
            model=self.model, messages=[{"role": "user", "content": prompt}], max_tokens=24000)
        keuze = r.choices[0]
        if keuze.finish_reason == "length":
            raise RuntimeError("het antwoord van het taalmodel is afgebroken (max_tokens)")
        tekst = (keuze.message.content or "").rsplit("</think>", 1)[-1].strip()
        verbruik = {"invoer": r.usage.prompt_tokens, "uitvoer": r.usage.completion_tokens} if r.usage else None
        return {"tekst": tekst, "model_antwoordde": r.model, "verbruik": verbruik}


def bouw_llm(args: Any) -> Optional[TolkLLM]:
    """Uit de CLI-args (--llm-*), of None als er niets (bruikbaars) is ingesteld."""
    aanbieder = getattr(args, "llm_provider", None) or "openai"
    model = getattr(args, "llm_model", None)
    url = getattr(args, "llm_backend_url", None)
    extern = bool(getattr(args, "llm_extern", False))
    if aanbieder == "anthropic":
        if not extern:
            logger.warning("[TOLK] --llm-provider anthropic zonder --llm-extern: geweigerd (cloud alleen met "
                           "bewuste opt-in, alleen testgegevens)")
            return None
        model = model or "claude-opus-5-5"
    elif not url or not model:
        return None
    try:
        llm = TolkLLM(aanbieder, model, url, getattr(args, "llm_api_key", None), extern,
                      effort=getattr(args, "llm_effort", None) or "medium")
    except Exception as e:  # noqa: BLE001 -- ontbrekende bibliotheek mag de server niet stoppen
        logger.warning(f"[TOLK] taalmodel niet te gebruiken: {e}")
        return None
    logger.info(f"[TOLK] taalmodel: {llm.beschrijving()}")
    return llm


# ---------- opslag ----------

def pad(session_id: str) -> Path:
    return RECORDINGS_DIR / f"session_{session_id}.tolkcontrole.jsonl"


def laad(session_id: str) -> List[Dict[str, Any]]:
    p = pad(session_id)
    if not p.exists():
        return []
    return [json.loads(r) for r in p.read_text(encoding="utf-8").splitlines() if r.strip()]


def schrijf(session_id: str, gebeurtenis: Dict[str, Any]) -> Dict[str, Any]:
    gebeurtenis = {"ts": _now_iso(), **gebeurtenis}
    p = pad(session_id)
    with _file_lock:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(gebeurtenis, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
    return gebeurtenis


def voer_uit(session_id: str, segmenten: List[Dict[str, Any]], talen: Dict[str, str], llm: TolkLLM,
             user: Optional[str], run_id: Optional[str] = None) -> Dict[str, Any]:
    """Eén controle-run, synchroon (de server draait dit in een thread). Schrijft gestart en
    klaar/mislukt; geeft de afsluitende gebeurtenis terug."""
    run_id = run_id or uuid.uuid4().hex[:12]
    beurten = bouw_beurten(segmenten, talen)
    prompt = maak_prompt(beurten)
    schrijf(session_id, {"type": "run_gestart", "run_id": run_id, "user": user, **llm.beschrijving(),
                         "prompt_versie": PROMPT_VERSIE,
                         "transcript_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                         "prompt": prompt})
    t0, antwoord = time.monotonic(), None
    try:
        if not any(b["rol"] == "interpreter" and b["bron"] for b in beurten):
            raise RuntimeError("er staan geen tolkbeurten in het transcript")
        r = llm.vraag(prompt)
        antwoord = r["tekst"]
        meldingen = lees_antwoord(antwoord, beurten)
    except Exception as e:  # noqa: BLE001 -- vastleggen en tonen, nooit stil laten vallen
        logger.warning(f"[TOLK] session={session_id} run={run_id} mislukt: {e}")
        return schrijf(session_id, {"type": "run_mislukt", "run_id": run_id, "fout": str(e) or type(e).__name__,
                                    "antwoord": antwoord, "duur_s": round(time.monotonic() - t0, 1)})
    logger.info(f"[TOLK] session={session_id} run={run_id} klaar: {len(meldingen)} meldingen "
                f"in {time.monotonic() - t0:.0f}s")
    return schrijf(session_id, {"type": "run_klaar", "run_id": run_id, "duur_s": round(time.monotonic() - t0, 1),
                                "model_antwoordde": r["model_antwoordde"], "verbruik": r["verbruik"],
                                "antwoord": antwoord, "meldingen": meldingen})


def stand(session_id: str, lopend: bool = False) -> Dict[str, Any]:
    """De laatste run met per melding het geldende oordeel (laatste beoordeling telt; de
    geschiedenis blijft in het bestand). Status: geen|bezig|klaar|mislukt|afgebroken."""
    gebeurtenissen = laad(session_id)
    gestart = [g for g in gebeurtenissen if g["type"] == "run_gestart"]
    if not gestart:
        return {"status": "bezig" if lopend else "geen"}
    laatste = gestart[-1]
    rid = laatste["run_id"]
    einde = next((g for g in gebeurtenissen if g["type"] in ("run_klaar", "run_mislukt") and g["run_id"] == rid), None)
    uit = {k: laatste.get(k) for k in ("run_id", "ts", "user", "aanbieder", "model", "extern", "effort",
                                       "prompt_versie", "transcript_sha256")}
    if einde is None:
        uit["status"] = "bezig" if lopend else "afgebroken"
        return uit
    if einde["type"] == "run_mislukt":
        return {**uit, "status": "mislukt", "fout": einde.get("fout"), "klaar_ts": einde["ts"]}
    oordelen: Dict[str, Dict[str, Any]] = {}
    for g in gebeurtenissen:
        if g["type"] == "beoordeling" and g["run_id"] == rid:
            oordelen[g["melding_id"]] = {k: g.get(k) for k in ("oordeel", "opnieuw_om_ms", "toelichting", "user", "ts")}
    meldingen = [{**m, "beoordeling": oordelen.get(m["melding_id"])} for m in einde["meldingen"]]
    return {**uit, "status": "klaar", "klaar_ts": einde["ts"], "duur_s": einde.get("duur_s"),
            "model_antwoordde": einde.get("model_antwoordde"), "meldingen": meldingen,
            "open": sum(1 for m in meldingen if not m["beoordeling"])}


def beoordeel(session_id: str, run_id: str, melding_id: str, oordeel: str, user: Optional[str],
              opnieuw_om_ms: Optional[int] = None, toelichting: Optional[str] = None) -> Dict[str, Any]:
    if oordeel not in OORDELEN:
        raise ValueError(f"oordeel moet een van {OORDELEN} zijn")
    st = stand(session_id)
    if st.get("run_id") != run_id or st.get("status") != "klaar":
        raise LookupError("deze controle is niet (meer) de laatste afgeronde controle")
    if not any(m["melding_id"] == melding_id for m in st["meldingen"]):
        raise LookupError("melding niet gevonden")
    if oordeel == "opnieuw_gevraagd" and opnieuw_om_ms is None:
        raise ValueError("geef aan waar in de opname opnieuw gevraagd is")
    return schrijf(session_id, {"type": "beoordeling", "run_id": run_id, "melding_id": melding_id, "user": user,
                                "oordeel": oordeel, "opnieuw_om_ms": opnieuw_om_ms,
                                "toelichting": (toelichting or "").strip() or None})
