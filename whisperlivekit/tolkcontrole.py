"""Vertaalvergelijking (intern: tolkcontrole): zoekt stukken die aan één kant van een
tolkbeurt ontbreken (module 1). In beeld heet het "Vertaling vergelijken"; geen enkele tekst
noemt de tolk als oorzaak (een signalering kan ook door de spraakherkenning komen).

Opzet (besluiten user 2026-12-12)
---------------------------------
- Een module die per klant aan of uit staat (aan = er is een taalmodel ingesteld).
- De MEDEWERKER kiest wanneer: in een Pauze of na Stop, altijd op het definitieve transcript
  (na Ververs), nooit op de live-tekst. Er start nooit iets vanzelf.
- Eén vraag aan een taalmodel met het hele gehoor tot dan: alleen stukken van minstens 4
  woorden die aan één kant helemaal ontbreken (scripts/tolkcontrole/README.md: Claude 13/15
  via de echte server, 0 onterecht). Staat een weggelaten stuk later alsnog in een
  tolkbeurt (vraag opnieuw gesteld), dan noemt het model die beurt: "alsnog vertaald".
  Dat koppelt dus vanzelf bij elke volgende vergelijking.
- Het model STELT VOOR; de signaleringen staan bij de tolkbeurt in het transcript, met beide
  audiofragmenten, zodat de mens zelf luistert (ADR-001 regel 7). Er is geen verplicht
  oordeel. Wat in het verslag komt, beslist de medewerker later, in de verslagfase.

Herkomst (ADR-001)
------------------
Alles in recordings/session_<id>.tolkcontrole.jsonl (alleen toevoegen):

    {"type": "run_gestart", "run_id", "ts", "user", "aanbieder", "model", "extern",
     "prompt_versie", "transcript_sha256", "bron_sha256", "prompt"}
    {"type": "run_klaar", "run_id", "ts", "duur_s", "model_antwoordde", "antwoord",
     "meldingen": [...], "verbruik"}
    {"type": "run_mislukt", "run_id", "ts", "fout", "antwoord"}

Elke melding draagt beide beurten (kanaal + start/eind-ms), dus het audiofragment is
altijd af te spelen en na te gaan.

Technische onzekerheid (2026-12-22, segment_status.py)
------------------------------------------------------
De invoer is segment_status.ai_invoer(): de effectieve tekst (met menselijke correcties) plus
per segment het kenmerk technisch_ongemarkeerd / technisch_onzeker / kwaliteit_onbekend /
menselijk_bevestigd / menselijk_gecorrigeerd. Nooit de ruwe batchtekst. Onzekere tekst gaat
gewoon mee (niets wordt uitgesloten of onderdrukt), maar staat in de vraag tussen ⟦ ⟧, met
de opdracht die niet aan te vullen of te verbeteren. Of een melding op onzekere tekst steunt,
bepalen wij zelf, niet het model: `transcriptie_onzeker` noemt welke kant (tolkbeurt en/of de
beurt die vertaald wordt) onzekere tekst bevat, zodat een verschil dat ook uit de
spraakherkenning kan komen nooit zonder voorbehoud als inhoudelijk verschil verschijnt.

Verouderd
---------
Een vergelijking geldt voor de tekst waarop zij is gedaan. Bij het opvragen wordt die tekst
vergeleken met de huidige (`verouderd`), zodat geen enkele wijziging gemeld hoeft te worden:
correctie, Ververs, hervatte opname of andere taal, ook tijdens een lopende vergelijking. Een
verouderde vergelijking blijft bestaan en zichtbaar; opnieuw vergelijken gebeurt alleen op verzoek.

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

from whisperlivekit.segment_status import is_onzeker_voor_ai

logger = logging.getLogger("whisperlivekit.tolkcontrole")

RECORDINGS_DIR = Path("recordings")

TAALNAAM = {"nl": "Nederlands", "en": "Engels", "ar": "Arabisch", "fa": "Perzisch", "tr": "Turks"}
ROLNAAM = {"employee": "hoormedewerker", "interpreter": "tolk", "foreign": "vreemdeling",
           "lawyer": "gemachtigde", "default": "spreker"}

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
       "spraakherkenning verkeerd verstond.\n"
       "Staat een weggelaten stuk verderop in het gehoor alsnog in een tolkbeurt (bijvoorbeeld omdat de "
       "vraag opnieuw is gesteld), meld het dan toch en zet het nummer van die latere tolkbeurt in de "
       "vijfde kolom; anders laat je die kolom leeg.\n\n"
       "Antwoord als lijst, per melding één regel: tolkbeurt | weglating of toevoeging | het ontbrekende "
       "of toegevoegde stuk letterlijk | in het Nederlands kort wat dat stuk zegt | latere tolkbeurt waarin het alsnog vertaald is, "
       "of leeg. Is er niets, zeg dan \"geen\".\n\n")
# Alleen in de vraag als er onzekere tekst in het gehoor staat; zonder onzekere tekst is de
# vraag woordelijk de gemeten opdracht.
ONZEKER_UITLEG = ("Tekst tussen ⟦ en ⟧ heeft de spraakherkenning als onzeker aangemerkt en is nog niet door "
                  "een mens nagekeken; ⟦onverstaanbaar⟧ is spraak waarvan geen betrouwbare tekst is herkend. "
                  "Vul die stukken niet aan en verbeter ze niet. Meld een ontbrekend of toegevoegd stuk ook als "
                  "het in of naast zo'n onzeker stuk ligt; neem het stuk dan letterlijk over zoals het er staat.\n\n")
# Alleen in de vraag als er automatisch aangepaste tekst in het gehoor staat (contextcontrole, modus automatisch):
# beide lezingen gaan mee, zodat een automatische aanpassing een verschil met de vertaling nooit stil wegneemt.
CONTEXT_UITLEG = ("Na een stuk tekst staat soms ⟦herkend: …⟧: die regel is automatisch aangepast op basis van de "
                  "omliggende tekst, en tussen ⟦herkend: ⟧ staat wat de spraakherkenning oorspronkelijk herkende. "
                  "Het is niet zeker welke van de twee juist is. Meld een ontbrekend of toegevoegd stuk ook als het "
                  "alleen in een van beide lezingen ontbreekt of is toegevoegd.\n\n")
PROMPT_VERSIE = hashlib.sha256((KOP + ONZEKER_UITLEG + CONTEXT_UITLEG).encode("utf-8")).hexdigest()[:12]
ONVERSTAANBAAR = "⟦onverstaanbaar⟧"

_file_lock = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def rol(channel_id: str) -> str:
    if not channel_id:
        return "default"
    return "foreign" if channel_id.startswith("foreign") else channel_id


# ---------- beurten ----------

def _sessietijd(seg: Dict[str, Any]) -> Optional[float]:
    """Plaats op SESSIEtijd (tijdlijn); oudere aanroepers zonder sessietijd: kanaaltijd."""
    if "sessie_start_ms" in seg:
        return seg["sessie_start_ms"]
    return seg.get("start_ms") or 0


def _zeker_na(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Begint beurt b met zekerheid NA het begin van beurt a? Op hetzelfde kanaal altijd vast
    te stellen (één WAV, kanaaltijd loopt mee); tussen kanalen op sessietijd met de
    onzekerheden opgeteld."""
    if a.get("channel_id") is not None and a.get("channel_id") == b.get("channel_id"):
        return (a.get("start_ms") or 0) < (b.get("start_ms") or 0)
    if a.get("sessie_ms") is None or b.get("sessie_ms") is None:
        return False
    return a["sessie_ms"] + (a.get("onz_ms") or 0.0) + (b.get("onz_ms") or 0.0) < b["sessie_ms"]


def bouw_beurten(segmenten: List[Dict[str, Any]], talen: Dict[str, str]) -> List[Dict[str, Any]]:
    """Segmenten (met channel_id, start_ms, end_ms, text; en sessie_start_ms +
    tijd_onzekerheid_ms uit de tijdlijn) -> beurten, chronologisch op SESSIEtijd.

    Opeenvolgende segmenten van hetzelfde kanaal vormen één beurt. Een tolkbeurt vertaalt de
    laatste beurt van iemand anders vóór hem (`bron`). De taal van de tolk is de andere taal
    van dat paar: segmenten dragen geen eigen taal, de tolk spreekt per beurt beide talen.

    Onzekere volgorde wordt nooit als vaststaand gebruikt: `volgorde_onzeker` = deze beurt
    begint niet met zekerheid na de vorige (de tijden liggen binnen hun onzekerheid);
    `bron_onzeker` = de koppeling tolkbeurt -> bron steunt op zo'n onzekere volgorde.
    Segmenten zonder bekende sessietijd (tijd_onbekend) kunnen nergens geplaatst worden en
    doen niet mee; de aanroeper telt ze (`weggelaten_tijd_onbekend`)."""
    beurten: List[Dict[str, Any]] = []
    bruikbaar = [sg for sg in segmenten if not sg.get("tijd_onbekend")]
    for seg in sorted(bruikbaar, key=lambda s: (_sessietijd(s), s.get("channel_id") or "")):
        tekst = " ".join(str(seg.get("text") or "").split())
        if not tekst:
            continue
        ch = seg["channel_id"]
        # kenmerk uit segment_status.ai_invoer(); ontbreekt het, dan geen markering in de vraag
        deel = {"text": tekst, "onzeker": is_onzeker_voor_ai(seg.get("ai_kenmerk") or ""),
                "markering": bool(seg.get("markering")),
                "herkend": " ".join(str(seg.get("herkend") or "").split()) or None}
        if beurten and beurten[-1]["channel_id"] == ch:
            b = beurten[-1]
            b["text"] += " " + tekst
            b["end_ms"] = max(b["end_ms"], seg.get("end_ms") or b["end_ms"])
            b["delen"].append(deel)
            b["onzeker"] = b["onzeker"] or deel["onzeker"] or deel["markering"]
            continue
        beurten.append({"n": len(beurten) + 1, "channel_id": ch, "rol": rol(ch),
                        "start_ms": seg.get("start_ms") or 0, "end_ms": seg.get("end_ms") or 0,
                        "sessie_ms": _sessietijd(seg), "onz_ms": seg.get("tijd_onzekerheid_ms"),
                        "text": tekst, "taal": talen.get(ch), "bron": None,
                        "delen": [deel], "onzeker": deel["onzeker"] or deel["markering"]})
    for i, b in enumerate(beurten):
        b["volgorde_onzeker"] = i > 0 and not _zeker_na(beurten[i - 1], b)
    vreemd = next((talen.get(b["channel_id"]) for b in beurten if b["rol"] == "foreign"), None)
    for i, b in enumerate(beurten):
        if b["rol"] != "interpreter":
            continue
        bron = next((x for x in reversed(beurten[:i]) if x["rol"] != "interpreter"), None)
        if bron is None:
            continue
        b["bron"] = bron["n"]
        # Zeker als de bron zeker vóór de tolkbeurt begint en geen beurt daartussen (of de
        # tolkbeurt zelf) een onzekere plek heeft: dan kan de koppeling niet anders uitvallen.
        b["bron_onzeker"] = not _zeker_na(bron, b) or any(x["volgorde_onzeker"] for x in beurten[bron["n"]:i + 1])
        if vreemd:
            b["taal"] = "nl" if bron["taal"] == vreemd else vreemd
    return beurten


def _prompttekst(b: Dict[str, Any]) -> str:
    """De tekst van een beurt in de vraag: onzekere stukken tussen ⟦ ⟧, markeringen als
    ⟦onverstaanbaar⟧. Zonder kenmerken (oudere aanroepers): de platte tekst."""
    if not b.get("delen"):
        return b["text"]
    def een(d):
        if d["markering"]:
            return ONVERSTAANBAAR
        t = f"⟦{d['text']}⟧" if d["onzeker"] else d["text"]
        return t + (f" ⟦herkend: {d['herkend']}⟧" if d.get("herkend") else "")
    return " ".join(een(d) for d in b["delen"])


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
        if b.get("volgorde_onzeker"):
            kop += ", volgorde t.o.v. de vorige beurt niet zeker"
        regels.append(f"{kop}: {_prompttekst(b)}")
    uitleg = ONZEKER_UITLEG if any(b.get("onzeker") for b in beurten) else ""
    if any(d.get("herkend") for b in beurten for d in b.get("delen") or []):
        uitleg += CONTEXT_UITLEG
    return KOP.format(deelnemers=deelnemers) + uitleg + "\n".join(regels) + "\n"


# ---------- antwoord lezen ----------

class OnleesbaarAntwoord(ValueError):
    pass


def lees_antwoord(antwoord: str, beurten: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Antwoord -> meldingen. Elke regel 'tolkbeurt | soort | stuk | uitleg | alsnog'. "geen" = niets.

    Een antwoord zonder één leesbare regel en zonder "geen" is ONLEESBAAR (fout), nooit
    stilzwijgend "0 meldingen": dan zou de medewerker ten onrechte denken dat alles klopt.
    Een regel over een beurt die geen tolkbeurt is, komt mee met `beurt_onbekend` zodat
    de mens hem ziet in plaats van dat hij wegvalt. "alsnog" telt alleen als het een LATERE
    tolkbeurt is; anders blijft de melding gewoon open (het ruwe antwoord staat in de herkomst)."""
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
        a = re.search(r"\d+", delen[4]) if len(delen) > 4 else None
        later = per_n.get(int(a.group())) if a else None
        alsnog = later if (soort == "weglating" and later and later["rol"] == "interpreter"
                           and later["n"] > n) else None
        # "alsnog vertaald" steunt op 'later': alleen als dat met zekerheid zo is.
        alsnog_onzeker = None
        if alsnog is not None and tolk is not None and not _zeker_na(tolk, alsnog):
            alsnog_onzeker, alsnog = alsnog, None
        meldingen.append({
            "melding_id": uuid.uuid4().hex[:12],
            "tolkbeurt": n, "soort": soort, "stuk": delen[2],
            "uitleg": delen[3] if len(delen) > 3 else "",
            "beurt_onbekend": bron is None,
            "tolk": _fragment(tolk) if tolk else None,
            "spreker": _fragment(bron) if bron else None,
            "alsnog": _fragment(alsnog) if alsnog else None,
            # volgorde niet zeker (tijdlijn): de koppeling of 'alsnog' is dan geen vaststaand feit
            "volgorde_onzeker": bool(tolk and tolk.get("bron_onzeker")),
            "alsnog_onzeker": _fragment(alsnog_onzeker) if alsnog_onzeker else None,
            # Steunt de melding op tekst die de spraakherkenning onzeker vond (of die niemand
            # nog nakeek)? Door ons bepaald uit de kenmerken, niet door het model. De melding
            # blijft altijd staan; dit voorbehoud hoort erbij.
            "transcriptie_onzeker": [k for k, b in (("tolkbeurt", tolk), ("vertaalde_beurt", bron))
                                     if b is not None and b.get("onzeker")],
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
            "start_ms": b["start_ms"], "end_ms": b["end_ms"], "text": b["text"],
            "sessie_ms": b.get("sessie_ms"), "onz_ms": b.get("onz_ms")}


# ---------- taalmodel ----------

class TolkLLM:
    """Eén vraag, één tekstantwoord. Twee aansluitingen:
    - "openai": elk OpenAI-compatibel endpoint (vLLM/Ollama on-prem, of het model van de
      klant zelf); het denkdeel van een denkmodel (<think>...</think>) gaat eraf.
    - "anthropic": Claude via de Anthropic-bibliotheek. ALLEEN voor de demo met
      testgegevens: vereist --llm-extern (bewuste opt-in); "extern" staat bij elke run."""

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


# ---------- verouderd ----------

def bron_hash(segmenten: List[Dict[str, Any]], talen: Dict[str, str]) -> str:
    """Hash van waarop vergeleken is: kanaal, tijd en tekst van elk segment + de taal per
    kanaal. Los van de opdracht en van hoe beurten gevormd worden, zodat een nieuwe versie
    van de module oude vergelijkingen niet verouderd maakt."""
    rijen = sorted([s["channel_id"], s.get("start_ms") or 0, s.get("end_ms") or 0,
                    " ".join(str(s.get("text") or "").split())]
                   for s in segmenten if str(s.get("text") or "").strip())
    data = {"segmenten": rijen, "talen": {ch: talen.get(ch) for ch in sorted({r[0] for r in rijen})}}
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def volgorde_hash(beurten: List[Dict[str, Any]]) -> str:
    """Hash van hoe de beurten op de tijdlijn liggen: volgorde, koppeling en welke volgordes
    onzeker zijn. Verandert de tijdlijn zó dat dit anders uitvalt (bv. een herberekende
    onderbreking), dan is een vergelijking verouderd -- ook als de tekst gelijk bleef. Kleine
    verschuivingen die volgorde en koppeling niet raken, maken haar niet verouderd."""
    rijen = [[b["channel_id"], b["start_ms"], b["end_ms"], b.get("bron"), bool(b.get("volgorde_onzeker")),
              bool(b.get("bron_onzeker"))] for b in beurten]
    return hashlib.sha256(json.dumps(rijen).encode("utf-8")).hexdigest()


def _gehoordeel(prompt: Optional[str]) -> Optional[str]:
    """Alleen de beurten uit een opgeslagen vraag (zonder de opdracht ervoor)."""
    i = (prompt or "").find("[beurt 1] ")
    return prompt[i:].rstrip("\n") if i >= 0 else None


class Huidig:
    """De tekst van nu, om vergelijkingen tegen af te zetten."""

    def __init__(self, segmenten: List[Dict[str, Any]], talen: Dict[str, str],
                 tijdlijn_sha256: Optional[str] = None):
        self.hash = bron_hash(segmenten, talen)
        beurten = bouw_beurten(segmenten, talen)
        self.gehoor = _gehoordeel(maak_prompt(beurten)) or ""
        self.volgorde = volgorde_hash(beurten)
        self.tijdlijn_sha256 = tijdlijn_sha256

    def verouderd(self, gestart: Dict[str, Any]) -> Optional[str]:
        """None = geldt nog; anders "aangevuld" (er kwam alleen tekst bij), "gewijzigd" of
        "onbekend" (niet vast te stellen). Vergelijkingen van vóór `bron_sha256` worden
        vergeleken op de beurten in hun opgeslagen vraag."""
        oud = _gehoordeel(gestart.get("prompt"))
        if gestart.get("bron_sha256"):
            if gestart["bron_sha256"] == self.hash:
                # zelfde tekst; ligt hij nog net zo op de tijdlijn?
                if gestart.get("volgorde_sha256") and gestart["volgorde_sha256"] != self.volgorde:
                    return "tijdlijn"
                return None
        elif oud is None:
            return "onbekend"
        elif oud == self.gehoor:
            return None
        return "aangevuld" if oud and oud != self.gehoor and self.gehoor.startswith(oud) else "gewijzigd"


# ---------- uitvoeren en opvragen ----------

def voer_uit(session_id: str, segmenten: List[Dict[str, Any]], talen: Dict[str, str], llm: TolkLLM,
             user: Optional[str], run_id: Optional[str] = None,
             tijdlijn_sha256: Optional[str] = None) -> Dict[str, Any]:
    """Eén controle-run, synchroon (de server draait dit in een thread). Schrijft gestart en
    klaar/mislukt; geeft de afsluitende gebeurtenis terug."""
    run_id = run_id or uuid.uuid4().hex[:12]
    beurten = bouw_beurten(segmenten, talen)
    prompt = maak_prompt(beurten)
    schrijf(session_id, {"type": "run_gestart", "run_id": run_id, "user": user, **llm.beschrijving(),
                         "prompt_versie": PROMPT_VERSIE,
                         "transcript_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                         "bron_sha256": bron_hash(segmenten, talen),
                         # tijdlijn: waarop volgorde en koppeling berusten (F3)
                         "tijdlijn_sha256": tijdlijn_sha256,
                         "volgorde_sha256": volgorde_hash(beurten),
                         "volgorde_onzeker": sum(1 for b in beurten if b.get("volgorde_onzeker")),
                         # beurten met technisch onzekere of niet nagekeken tekst (segment_status.py)
                         "onzekere_beurten": sum(1 for b in beurten if b.get("onzeker")),
                         "weggelaten_tijd_onbekend": sum(1 for sg in segmenten if sg.get("tijd_onbekend")
                                                         and str(sg.get("text") or "").strip()),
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


def vergelijkingen(session_id: str, lopend: bool = False, huidig: Optional[Huidig] = None) -> List[Dict[str, Any]]:
    """Alle vergelijkingen van deze sessie, nieuwste eerst. Status: bezig|klaar|mislukt|
    afgebroken. `open` = signaleringen die niet alsnog vertaald zijn. `verouderd` (zie
    Huidig) alleen als de huidige tekst is meegegeven."""
    gebeurtenissen = laad(session_id)
    eindes: Dict[str, Dict[str, Any]] = {}
    for g in gebeurtenissen:
        if g["type"] in ("run_klaar", "run_mislukt"):
            eindes.setdefault(g["run_id"], g)
    gestart = [g for g in gebeurtenissen if g["type"] == "run_gestart"]
    lijst = []
    for i, g in enumerate(gestart):
        uit = {k: g.get(k) for k in ("run_id", "ts", "user", "aanbieder", "model", "extern", "effort",
                                     "prompt_versie", "transcript_sha256", "tijdlijn_sha256",
                                     "volgorde_onzeker", "weggelaten_tijd_onbekend", "onzekere_beurten")}
        if huidig is not None:
            uit["verouderd"] = huidig.verouderd(g)
        einde = eindes.get(g["run_id"])
        if einde is None:
            uit["status"] = "bezig" if lopend and i == len(gestart) - 1 else "afgebroken"
        elif einde["type"] == "run_mislukt":
            uit.update(status="mislukt", fout=einde.get("fout"), klaar_ts=einde["ts"])
        else:
            meldingen = einde["meldingen"]
            uit.update(status="klaar", klaar_ts=einde["ts"], duur_s=einde.get("duur_s"),
                       model_antwoordde=einde.get("model_antwoordde"), meldingen=meldingen,
                       open=sum(1 for m in meldingen if not m.get("alsnog")))
        lijst.append(uit)
    return lijst[::-1]


def stand(session_id: str, lopend: bool = False, huidig: Optional[Huidig] = None) -> Dict[str, Any]:
    """De laatste vergelijking, of status geen; `aantal` = alle vergelijkingen samen."""
    lijst = vergelijkingen(session_id, lopend, huidig)
    if not lijst:
        return {"status": "bezig" if lopend else "geen", "aantal": 0}
    return {**lijst[0], "aantal": len(lijst)}
