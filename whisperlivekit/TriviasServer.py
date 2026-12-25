import asyncio
import logging
import os
import re
import shutil
import time
import uuid
import json
import wave

import numpy as np

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Dict, Any, Optional, Iterable
from pathlib import Path

import html as _html
from urllib.parse import parse_qs

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel

from whisperlivekit import AudioProcessor, TranscriptionEngine, parse_args
from whisperlivekit.timed_objects import SegmentUpdate
from whisperlivekit.simul_whisper.backend import gate_batch_sentence, mark_unreliable
from whisperlivekit.simul_whisper.chunked_vad import coverage_merge_settings
from whisperlivekit import supported_languages
from whisperlivekit.simul_whisper.config import get_channel_config, strip_dialect_suffix
from whisperlivekit.leak_model import beschrijving as leak_model_beschrijving, leak_masks
from whisperlivekit.gehoorverslag import build_gehoorverslag_docx
from whisperlivekit import auth
from whisperlivekit import corrections
from whisperlivekit import segment_status as segstat
from whisperlivekit import tijdlijn, tijdlijn_log
from whisperlivekit.opname_ontvangst import KanaalOntvangst
from whisperlivekit import session_files
from whisperlivekit import tolkcontrole
from whisperlivekit import contextcontrole
from whisperlivekit import taalmodel as taalmodel_pkg
from whisperlivekit.nllb_backend import NLLBBackend, build_nllb_backend
from whisperlivekit.translate import translate_text, is_probably_dutch

from whisperlivekit import server_logging
from whisperlivekit.server_logging import spoken
from whisperlivekit.web_trivias.web_interface import get_inline_ui_html


# ====== Logging setup ======
server_logging.configure()
logger = logging.getLogger("trivias.server")

# ====== CLI args (zelfde als basic_server) ======
args = parse_args()


# ====== Session manager ======
class SessionManager:
    """Session registry: in-memory voor snelheid binnen de levensduur van dit
    serverproces, met een lichte JSON-sidecar per sessie op disk
    (recordings/session_{uuid}.meta.json) zodat zaaknummer/cliëntreferentie/
    gebruiker en gehoorverslag_generated_at een serverherstart overleven.

    Bewust géén losse read-modify-write per caller op die file -- dat zou bij
    meerdere gelijktijdig verbindende kanaal-WebSockets van dezelfde sessie
    een race-conditie kunnen geven (bv. een net gezette
    gehoorverslag_generated_at die door een laat kanaal weer overschreven
    wordt). In plaats daarvan is dit in-memory dict de enige bron van
    waarheid: elke schrijfactie (create_or_update, mark_gehoorverslag_generated)
    hydrateert eerst vanaf disk als de sessie in dit procesgeheugen nog
    onbekend is, merget daarna in-memory, en persisteert pas als laatste stap.
    Zolang deze methodes geen `await` bevatten tussen hydrateren en
    persisteren blijft dat atomisch t.o.v. de single-threaded asyncio
    event loop -- geen file-locking nodig.

    Later kun je hier:
    - metadata verder uitbreiden (tolk, vreemdeling, gehoormedewerker, enz.)
    - transcript / diarization / inconsistency resultaten aan vastmaken
    """

    def __init__(self) -> None:
        self._sessions: Dict[str, Dict[str, Any]] = {}

    def _meta_path(self, session_id: str) -> Path:
        # Bewust zonder kanaal/timestamp-suffix (i.t.t. de wav/json-
        # transcriptbestanden) zodat _parse_session_wav_name()'s
        # session_*_*_*-glob dit bestand nooit oppikt.
        return Path("recordings") / f"session_{session_id}.meta.json"

    def _hydrate(self, session_id: str) -> None:
        """Laadt eerder gepersisteerde metadata van disk in het in-memory
        dict, alleen als deze sessie in dit serverproces nog niet gezien is
        (bv. vlak na een herstart). Fail-safe: ontbrekend/kapot bestand
        betekent gewoon "geen eerdere metadata bekend", geen harde fout."""
        if session_id in self._sessions:
            return
        path = self._meta_path(session_id)
        if not path.exists():
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                self._sessions[session_id] = json.load(f)
        except Exception as e:
            logger.warning(f"[SESSION] kon metadata niet laden voor {session_id}: {e}")

    def _persist(self, session_id: str) -> None:
        meta = self._sessions.get(session_id)
        if meta is None:
            return
        try:
            recordings_dir = Path("recordings")
            recordings_dir.mkdir(parents=True, exist_ok=True)
            with open(self._meta_path(session_id), "w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False)
        except Exception as e:
            logger.warning(f"[SESSION] kon metadata niet opslaan voor {session_id}: {e}")

    def create_or_update(
        self,
        session_id: str,
        source_system: Optional[str],
        external_references: Dict[str, Optional[str]],
        user_id: Optional[str],
        channel_id: Optional[str] = None,
        language: Optional[str] = None,
        language2: Optional[str] = None,
    ) -> Dict[str, Any]:
        self._hydrate(session_id)
        now = datetime.utcnow().isoformat() + "Z"
        meta = self._sessions.get(session_id, {})
        meta.update(
            {
                "session_id": session_id,
                "source_system": source_system or meta.get("source_system"),
                "external_references": {
                    **meta.get("external_references", {}),
                    # Alleen niet-lege waarden mergen -- anders zou een kanaal
                    # dat toevallig zonder case_ref/person_ref verbindt een al
                    # gezette waarde van een eerder kanaal overschrijven met None.
                    **{k: v for k, v in external_references.items() if v},
                },
                "user_id": user_id or meta.get("user_id"),
                "last_seen": now,
                "created_at": meta.get("created_at", now),
            }
        )
        # Per-kanaal taalconfiguratie zoals meegegeven bij WS-connect (lang/lang2
        # query-params) -- vooral relevant voor de tolk (Taal 2), die anders
        # nergens buiten de levende AudioProcessor-instance bekend is.
        if channel_id:
            channels = meta.setdefault("channels", {})
            channels[channel_id] = {"language": language, "language2": language2}
        self._sessions[session_id] = meta
        self._persist(session_id)
        logger.info(f"[SESSION] {session_id} kanaal={channel_id} taal={language} taal2={language2}")
        return meta

    def get(self, session_id: str) -> Optional[Dict[str, Any]]:
        self._hydrate(session_id)
        return self._sessions.get(session_id)

    def peek(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Alleen wat dit proces al in het geheugen heeft (geen disk). Voor /sessions/list,
        dat de meta van disk zelf (gebundeld, in een thread) leest."""
        return self._sessions.get(session_id)

    def mark_gehoorverslag_generated(self, session_id: str) -> None:
        """Feitelijke tijdstempel -- betekent alleen dat er op dit moment een
        export is gegenereerd, geen afhandel-status (zegt niets over of het
        gecontroleerd, opgeslagen of in INDiGO verwerkt is)."""
        self._hydrate(session_id)
        meta = self._sessions.get(session_id, {"session_id": session_id})
        meta["gehoorverslag_generated_at"] = datetime.utcnow().isoformat() + "Z"
        self._sessions[session_id] = meta
        self._persist(session_id)

    def get_channel_language(self, session_id: str, channel_id: str) -> Optional[str]:
        """De daadwerkelijk bij WS-connect meegegeven taal (Taal 1) voor dit
        kanaal in deze sessie, indien bekend. Zelfde patroon als
        get_channel_language2() hieronder (incl. hydrate voor na een
        serverherstart) -- dit is de bron die _resolve_channel_language()
        raadpleegt vóór de vaste rol-preset, want die preset is alleen een
        gok (bv. altijd "nl" voor "employee"), terwijl dit de taal is die
        voor déze sessie/kanaal daadwerkelijk gebruikt is."""
        self._hydrate(session_id)
        meta = self._sessions.get(session_id)
        if not meta:
            return None
        return (meta.get("channels", {}).get(channel_id) or {}).get("language")

    def get_channel_language2(self, session_id: str, channel_id: str) -> Optional[str]:
        """De daadwerkelijk geconfigureerde Taal 2 (brontaal-hint bij een
        taalpaar-kanaal zoals de tolk) voor deze sessie/kanaal, indien bekend.
        Hydrateert eerst van disk (zelfde patroon als get() hierboven) zodat
        dit ook werkt vlak na een serverherstart, niet alleen binnen dezelfde
        procesduur als de WS-verbinding die 'm oorspronkelijk zette."""
        self._hydrate(session_id)
        meta = self._sessions.get(session_id)
        if not meta:
            return None
        return (meta.get("channels", {}).get(channel_id) or {}).get("language2")

    def set_refresh_status(self, session_id: str, **fields: Any) -> None:
        """Status van "Ververs" (handmatig of automatisch na Stop) in meta.json, zodat
        die een serverherstart overleeft en de UI hem kan pollen."""
        self._hydrate(session_id)
        meta = self._sessions.get(session_id, {"session_id": session_id})
        refresh = dict(meta.get("refresh") or {})
        refresh.update(fields)
        meta["refresh"] = refresh
        self._sessions[session_id] = meta
        self._persist(session_id)

    def set_vaststelling(self, session_id: str, vaststelling: Dict[str, Any]) -> None:
        """Status van vaststellen (vastgesteld|heropend + versie, wie/wanneer) in meta.json.
        De vastgestelde inhoud zelf staat in recordings/versions/ (corrections.py)."""
        self._hydrate(session_id)
        meta = self._sessions.get(session_id, {"session_id": session_id})
        meta["vaststelling"] = dict(vaststelling)
        self._sessions[session_id] = meta
        self._persist(session_id)

    def set_channel_connection(self, session_id: str, channel_id: str, state: str,
                               since: Optional[str] = None) -> None:
        """Verbindingsstatus per kanaal (verbonden|onderbroken|afgesloten), met tijdstip en
        een logboek van onderbrekingen -- vastleggen dat er een storing was, voor de
        bewijsbaarheid en de zichtbare markering (plan fase 3).

        `since` (bij onderbroken): wandkloktijd van de laatst ontvangen audio = het echte
        begin van de onderbreking. De server merkt een weggevallen verbinding pas na de
        ping-time-out (~20-30 s later); dat tijdstip wordt apart bewaard als detected_at."""
        self._hydrate(session_id)
        meta = self._sessions.get(session_id, {"session_id": session_id})
        now = datetime.utcnow().isoformat() + "Z"
        conn = meta.setdefault("connection", {})
        conn[channel_id] = {"state": state, "since": since or now}
        self._sessions[session_id] = meta
        self._persist(session_id)
        # Voor het logboek (geen bron voor de tijdlijn: die rekent met opnamenummers en klokken).
        try:
            tijdlijn_log.schrijf(session_id, {"t": "verbinding", "ch": channel_id, "toestand": state,
                                              "since": since}, fsync=False)
        except Exception as e:
            logger.warning(f"[TIJDLIJN] verbinding niet gelogd: {e}")

    def all(self) -> Dict[str, Dict[str, Any]]:
        return self._sessions

    def forget(self, session_id: str) -> None:
        """Gooit de in-memory metadata voor deze sessie weg (het bestand op
        schijf is de aanroeper's verantwoordelijkheid, zie delete_session()).
        Voorkomt dat een cache-hit binnen dezelfde procesduur een net
        verwijderde sessie nog laat herleven -- geen _persist() nodig, het
        meta.json-bestand zelf is al verwijderd door de aanroeper."""
        self._sessions.pop(session_id, None)


session_manager = SessionManager()

# Registry: session_id + channel_id → wav_path
# Gevuld door AudioProcessor via callback bij sessie-afsluiting
_wav_registry: Dict[str, str] = {}  # key = f"{session_id}:{channel_id}"

def register_wav_path(session_id: str, channel_id: str, wav_path: str) -> None:
    key = f"{session_id}:{channel_id}"
    _wav_registry[key] = wav_path
    logger.info(f"[WAV REGISTRY] {key} → {wav_path}")

def get_wav_path(session_id: str, channel_id: str) -> Optional[str]:
    return _wav_registry.get(f"{session_id}:{channel_id}")

# ====== Shared transcription engine ======
transcription_engine: Optional[TranscriptionEngine] = None

# Taalmodel voor de tolkcontrole (zie tolkcontrole.py) -- None zolang er geen --llm-*
# is ingesteld; de tolkcontrole antwoordt dan 503.
tolk_llm: Optional[tolkcontrole.TolkLLM] = None

# On-prem NLLB-vertaalmodel (optioneel, zie nllb_backend.py) -- None zolang
# --nllb-model niet gezet is; /translate moet hier altijd fail-safe mee omgaan.
nllb_backend: Optional[NLLBBackend] = None

def _safe_get(obj: Any, attr: str, default: Any = None) -> Any:
    try:
        return getattr(obj, attr, default)
    except Exception:
        return default


def _safe_call(obj: Any, method_name: str, default: Any = None) -> Any:
    try:
        method = getattr(obj, method_name, None)
        if callable(method):
            return method()
    except Exception:
        pass
    return default


def _log_kv_block(title: str, values: Dict[str, Any]) -> None:
    logger.info(f"=== {title} ===")
    for k, v in values.items():
        logger.info(f"{k}: {v}")
    logger.info(f"=== END {title} ===")


def _extract_channel_cfg_snapshot(engine: Any) -> Dict[str, Any]:
    """
    Best effort snapshot van de bedoelde channel-aware config.
    Ook als deze niet direct aan de engine hangt, loggen we expliciet wat we kunnen vinden.
    """
    snapshot: Dict[str, Any] = {}

    # Mogelijke plekken waar channel config of args hangen
    args_obj = _safe_get(engine, "args", None)
    asr_obj = _safe_get(engine, "asr", None)
    batch_asr_obj = _safe_get(engine, "batch_asr", None)

    snapshot["channel_id"] = _safe_get(args_obj, "channel_id", "default")
    snapshot["args.frame_threshold"] = _safe_get(args_obj, "frame_threshold", None)
    snapshot["args.audio_min_len"] = _safe_get(args_obj, "audio_min_len", None)
    snapshot["args.audio_max_len"] = _safe_get(args_obj, "audio_max_len", None)
    snapshot["args.beams"] = _safe_get(args_obj, "beams", None)
    snapshot["args.decoder_type"] = _safe_get(args_obj, "decoder_type", None)
    snapshot["args.lan"] = _safe_get(args_obj, "lan", None)
    snapshot["args.task"] = _safe_get(args_obj, "task", None)

    # Wat batch/live objecten al concreet dragen
    snapshot["engine.batch_asr.language"] = _safe_get(batch_asr_obj, "language", None)
    snapshot["engine.batch_asr.task"] = _safe_get(batch_asr_obj, "task", None)
    snapshot["engine.batch_asr.beam_size"] = _safe_get(batch_asr_obj, "beam_size", None)

    snapshot["engine.asr.language"] = _safe_get(asr_obj, "language", None)
    snapshot["engine.asr.task"] = _safe_get(asr_obj, "task", None)

    return snapshot


def _extract_resolved_asr_snapshot(engine: Any) -> Dict[str, Any]:
    """
    Snapshot van de daadwerkelijke live-ASR runtime config zoals de engine hem gebruikt.
    Dit is de belangrijkste bron van waarheid voor je tests.
    """
    result: Dict[str, Any] = {}
    asr_obj = _safe_get(engine, "asr", None)
    cfg = _safe_get(asr_obj, "cfg", None)

    result["asr.class"] = type(asr_obj).__name__ if asr_obj is not None else None
    result["cfg.class"] = type(cfg).__name__ if cfg is not None else None

    if cfg is not None:
        for name in (
            "decoder_type",
            "beam_size",
            "frame_threshold",
            "rewind_threshold",
            "audio_min_len",
            "audio_max_len",
            "segment_length",
            "language",
            "task",
            "never_fire",
            "init_prompt",
            "static_init_prompt",
            "max_context_tokens",
            "cif_ckpt_path",
        ):
            result[f"cfg.{name}"] = _safe_get(cfg, name, None)

    return result


def _extract_batch_snapshot(engine: Any) -> Dict[str, Any]:
    """
    Snapshot van batch instellingen / batch decoder object.
    """
    result: Dict[str, Any] = {}
    batch_asr_obj = _safe_get(engine, "batch_asr", None)

    result["batch_asr.class"] = type(batch_asr_obj).__name__ if batch_asr_obj is not None else None

    if batch_asr_obj is not None:
        for name in (
            "language",
            "task",
            "beam_size",
            "temperature",
            "condition_on_previous_text",
            "initial_prompt",
        ):
            result[f"batch_asr.{name}"] = _safe_get(batch_asr_obj, name, None)

    return result

@asynccontextmanager
async def lifespan(app: FastAPI):
    _log_kv_block("TRIVIAS SERVER STARTUP PARAMETERS (RAW ARGS)", vars(args))

    global transcription_engine, tolk_llm, nllb_backend

    logger.info("Initialising TranscriptionEngine for TriviasServer...")
    transcription_engine = TranscriptionEngine(**vars(args))
    logger.info("TranscriptionEngine ready.")

    tolk_llm = tolkcontrole.bouw_llm(args)
    if tolk_llm is None:
        logger.info("[TOLK] geen taalmodel ingesteld (--llm-*): tolkcontrole niet beschikbaar.")

    _context_configureer(args)
    if context_taalmodel is not None:
        _context_herstel()

    nllb_backend = build_nllb_backend(args)
    if nllb_backend is None:
        logger.info("[NLLB] geen --nllb-model geconfigureerd -- /translate draait in fallback-modus (503).")

    # 1) Snapshot van bedoelde input / channel-context
    try:
        _log_kv_block(
            "RESOLVED CHANNEL / ENGINE INPUT SNAPSHOT",
            _extract_channel_cfg_snapshot(transcription_engine),
        )
    except Exception as e:
        logger.warning(f"Could not log channel/engine input snapshot: {e}")

    # 2) Snapshot van de daadwerkelijke live ASR runtime config
    try:
        _log_kv_block(
            "RESOLVED LIVE ASR RUNTIME CONFIG",
            _extract_resolved_asr_snapshot(transcription_engine),
        )
    except Exception as e:
        logger.warning(f"Could not log resolved live ASR runtime config: {e}")

    # 3) Snapshot van batch settings/object
    try:
        _log_kv_block(
            "RESOLVED BATCH CONFIG",
            _extract_batch_snapshot(transcription_engine),
        )
    except Exception as e:
        logger.warning(f"Could not log resolved batch config: {e}")

    try:
        yield
    finally:
        logger.info("Shutting down TriviasServer lifespan...")
        logger.info("Lifespan cleanup done.")
        
app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # dev-friendly; later strakker maken per domein
    # Geen credentials cross-origin: de inlogcookie mag alleen vanaf de eigen
    # pagina meegestuurd worden (de UI is same-origin en heeft CORS niet nodig).
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ====== Inloggen (zie whisperlivekit/auth.py) ======
# Alles achter inloggen, behalve de inlogpagina zelf en de healthcheck.
_PUBLIC_PATHS = {"/login", "/health"}
_LOGIN_HTML = (Path(__file__).parent / "web_trivias" / "login.html").read_text(encoding="utf-8")


def _client_ip(request) -> Optional[str]:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else None


def _is_https(request) -> bool:
    return (request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https")


def current_user(request: Request) -> Optional[dict]:
    return getattr(request.state, "user", None)


@app.middleware("http")
async def require_login(request: Request, call_next):
    if request.url.path in _PUBLIC_PATHS:
        return await call_next(request)
    user = auth.user_from_token(request.cookies.get(auth.COOKIE_NAME))
    if user is None:
        if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
            return RedirectResponse("/login", status_code=303)
        return JSONResponse({"error": "niet ingelogd"}, status_code=401)
    request.state.user = user
    if not auth.has_perm(user, "session.view"):
        # Zonder algemeen inzagerecht (extern): alleen de app zelf, uitloggen, de
        # (gefilterde) sessielijst en GET op sessies die expliciet gedeeld zijn.
        path = request.url.path
        allowed = path in _LIMITED_PATHS
        m = _SESSION_PATH_RE.match(path)
        if m and request.method == "GET" and auth.has_perm(user, "session.view_shared"):
            allowed = _shared_with(m.group(1), user)
        if not allowed:
            auth.audit("toegang_geweigerd", user, ip=_client_ip(request), path=path, method=request.method)
            return JSONResponse({"error": "geen toegang"}, status_code=403)
    return await call_next(request)


_LIMITED_PATHS = {"/", "/me", "/logout", "/sessions/list"}
_SESSION_PATH_RE = re.compile(r"^/(?:sessions|audio|audio-mix)/([0-9a-fA-F-]{8,64})(?:/|$)")


def _shared_with(session_id: str, user: Optional[dict]) -> bool:
    """Is deze sessie expliciet met deze (externe) gebruiker gedeeld? (meta.shared_with;
    het delen zelf komt na de demo.)"""
    meta = session_manager.get(session_id) or {}
    return bool(user) and user.get("username") in (meta.get("shared_with") or [])


def _login_page(error: str = "", username: str = "", status_code: int = 200) -> HTMLResponse:
    err_html = ""
    if error:
        err_html = ('<div class="error" role="alert"><svg viewBox="0 0 24 24" fill="none" '
                    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
                    '<circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/></svg>'
                    f"{_html.escape(error)}</div>")
    page = _LOGIN_HTML.replace("{{ERROR}}", err_html).replace("{{USERNAME}}", _html.escape(username))
    return HTMLResponse(page, status_code=status_code, headers={"Cache-Control": "no-store"})


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if auth.user_from_token(request.cookies.get(auth.COOKIE_NAME)):
        return RedirectResponse("/", status_code=303)
    if not auth.has_users():
        return _login_page("Er zijn nog geen accounts. De beheerder maakt er een aan met: "
                           "wlk-user add <naam> --role admin")
    return _login_page()


@app.post("/login")
async def login_submit(request: Request):
    # Formulier zelf parsen: python-multipart staat niet in de server-venv.
    form = parse_qs((await request.body()).decode("utf-8", errors="replace"))
    username = (form.get("username") or [""])[0].strip().lower()
    password = (form.get("password") or [""])[0]
    ip = _client_ip(request)
    user, reason = auth.check_login(username, password)
    if user is None:
        auth.audit("inloggen_mislukt", {"username": username or None}, ip=ip, reason=reason)
        msg = ("Te veel mislukte pogingen. Probeer het over een minuut opnieuw."
               if auth.is_locked_out(username) else "Gebruikersnaam of wachtwoord klopt niet.")
        return _login_page(msg, username, status_code=401)
    auth.audit("ingelogd", user, ip=ip)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(auth.COOKIE_NAME, auth.make_token(user["username"]), max_age=auth.SESSION_TTL_S,
                    httponly=True, samesite="strict", secure=_is_https(request), path="/")
    return resp


@app.post("/logout")
async def logout(request: Request):
    auth.audit("uitgelogd", current_user(request), ip=_client_ip(request))
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(auth.COOKIE_NAME, path="/")
    return resp


@app.get("/me")
async def me(request: Request):
    user = current_user(request)
    if not user:
        return user
    # Of de tolkcontrole kan draaien, en of het taalmodel EXTERN is (banner in de UI).
    return {**user, "vertalen": nllb_backend is not None,  # uit: de UI toont geen vertaalknoppen
            "tolkcontrole": {"beschikbaar": tolk_llm is not None,
                                     **(tolk_llm.beschrijving() if tolk_llm else {})}}


def _ws_user(websocket: WebSocket) -> Optional[dict]:
    """Ingelogde gebruiker van een WebSocket-verbinding, of None. De browser stuurt
    de cookie mee bij de handshake; daarnaast moet de Origin bij deze server horen
    (anders kan een andere site met de cookie van de gebruiker een opname openen)."""
    origin = websocket.headers.get("origin")
    host = websocket.headers.get("host")
    if origin and host and origin.split("://", 1)[-1] != host:
        return None
    return auth.user_from_token(websocket.cookies.get(auth.COOKIE_NAME))


# Sessie-openen niet bij elke poll loggen: hooguit eens per 10 min per gebruiker/sessie.
_session_open_logged: Dict[tuple, float] = {}

# ====== Basic endpoints ======


@app.get("/health")
async def health():
    """Eenvoudige healthcheck voor monitoring en debugging."""
    return JSONResponse(
        {
            "status": "ok",
            "model": getattr(args, "model", None),
            "language": getattr(args, "language", None),
            "pcm_input": bool(getattr(args, "pcm_input", False)),
        }
    )

@app.get("/", response_class=HTMLResponse)
async def root():
    """Serve de inline Trivias STT webinterface."""
    return HTMLResponse(get_inline_ui_html())

def _parse_session_wav_name(stem: str) -> Optional[tuple[str, str, str]]:
    """Parse 'session_{uuid}_{channel}_{timestamp}' -> (uuid, channel, timestamp).

    De UUID zelf bevat NOOIT underscores (alleen hyphens), dus parts[1] is altijd
    exact de UUID. De channel-naam kan wél underscores bevatten (bv. "foreign_tr",
    "foreign_ar") -- dat is alles tussen de UUID en de timestamp, ongeacht hoeveel
    underscores erin zitten. Voorheen werd channel = parts[-2] aangenomen (altijd
    precies één segment), wat "foreign_tr" fout naar "tr" knipte en de UUID
    daardoor ook nog eens fout naar "{uuid}_foreign" verlengde -- resultaat: een
    kapotte, dubbel-geregistreerde sessie-entry en bij het terugkijken een
    onherkende channel_id die terugvalt op het generieke "Spreker"-label i.p.v.
    de echte rol (bv. "Vreemdeling"). Gedeeld door /sessions/list en
    /sessions/{id}/transcript zodat deze aanname maar op één plek staat."""
    parts = stem.split("_")
    if len(parts) < 4:
        return None
    timestamp_part = parts[-1]
    session_uuid = parts[1]
    channel_part = "_".join(parts[2:-1])
    return session_uuid, channel_part, timestamp_part


def _resolve_channel_language(channel_id: str, session_id: Optional[str] = None) -> str:
    """Bepaal de taal voor een kanaal, met de daadwerkelijk-gebruikte waarde
    als die bekend is, anders best-effort zonder sessie nodig te hebben.

    Prioriteit:
    1. Als `session_id` gegeven is: de daadwerkelijk bij WS-connect meegegeven
       taal voor dit kanaal in déze sessie (session_manager.get_channel_language(),
       gepersisteerd door create_or_update()). Dit is de enige betrouwbare bron
       voor kanalen als "employee"/"interpreter"/"lawyer" -- de Configuratie-UI
       staat een afwijkende taal toe voor elke rol, niet alleen "Vreemdeling",
       maar alleen bij "foreign_*" staat die keuze ook in de channel_id zelf.
       Zonder deze stap kreeg "Ververs Transcriptie" voor zo'n kanaal altijd de
       rol-preset (bv. "nl" voor employee) opgelegd, ongeacht de echt gesproken
       taal -- FasterWhisper hallucineert zichtbaar (herhalende onzin) als de
       opgelegde taal niet bij de audio past.
    2. Voor "foreign_*"-kanalen: de taal staat letterlijk in de channel_id zelf
       (bv. "foreign_tr", zie getChannelId() in app.js) -- persistent (staat
       letterlijk in de WAV-bestandsnaam), ook zonder sessie-metadata.
    3. Fallback: de vaste rol-preset (get_channel_config()) -- voor sessies van
       vóór de per-kanaal-taal-persistentie, of zonder session_id beschikbaar.

    Dialect-gekwalificeerde codes (bv. "foreign_ar_ma" voor Marokkaans-Arabisch)
    worden hier altijd teruggebracht tot de kale basistaalcode ("ar") --
    Whisper kent geen apart taaltoken per dialect. De volledige code blijft
    beschikbaar voor modelroutering via resolve_language_for_routing()
    (simul_whisper/config.py), die apart op channel_id werkt."""
    if session_id:
        persisted = session_manager.get_channel_language(session_id, channel_id)
        if persisted:
            return strip_dialect_suffix(persisted)
    if channel_id and channel_id.startswith("foreign_"):
        return strip_dialect_suffix(channel_id[len("foreign_"):]) or "nl"
    return get_channel_config(channel_id).language


def _load_wav_f32(wav_path: Path) -> np.ndarray:
    """Lees een s16le-mono WAV volledig in als float32 in [-1, 1]. Gedeeld door
    rebuild_channel_transcript() (single-channel pad) en refresh_transcript()
    (multi-channel upfront-load voor leak_masks), zodat
    de int16->float32-conversielogica maar op één plek staat."""
    with wave.open(str(wav_path), "rb") as wf:
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _speech_ms_after_gate(wav_path: Path, audio: Optional[np.ndarray], mask: Optional[np.ndarray]) -> int:
    """Spraak in wat de decoder kreeg. Op de ruwe audio zou een kanaal waarop alleen een
    ander doorklinkt (lek, terecht weggefilterd) de hele Ververs laten mislukken."""
    from whisperlivekit.simul_whisper.chunked_vad import COVERAGE_VAD_THRESHOLD, speech_intervals
    if audio is None:
        audio = _load_wav_f32(wav_path)
    if mask is not None and len(mask) == len(audio):
        audio = np.where(mask, audio, 0).astype(np.float32)
    return int(1000 * sum(b - a for a, b in speech_intervals(audio, threshold=COVERAGE_VAD_THRESHOLD)))


def rebuild_channel_transcript(
    session_id: str, channel_id: str, wav_path: Path, engine: TranscriptionEngine,
    audio_f32: Optional[np.ndarray] = None,
    gate_mask: Optional[np.ndarray] = None,
    anti_leak: Optional[dict] = None,
    run_id: Optional[str] = None,
) -> list[dict]:
    """"Ververs Transcriptie": herbouw het transcript van één kanaal helemaal
    opnieuw, rechtstreeks vanaf de opgenomen WAV -- los van elke incrementele
    live-decoder-boekhouding (geen state.end_buffer, geen cumulative_time_offset,
    geen pauze-resets). Dat sluit de hele klasse aan drift-/spooklijn-bugs van
    vandaag uit door constructie, en gate elk faster-whisper-segment individueel
    i.p.v. per (tot 40s) venster zoals de incrementele batch-worker doet -- fijner
    en dus preciezer.

    audio_f32: optioneel al-ingeladen audio (het multi-channel refresh-pad laadt
    alle kanalen van de sessie al vooraf voor leak_masks()
    en geeft ze hier door om een dubbele disk-read + conversie te vermijden).
    None -> laad zelf via _load_wav_f32(wav_path) (single-channel pad, ongewijzigd).

    anti_leak: herkomst van de anti-lekstap (welk lekmodel, welke versie en instellingen, of
    waarom het niet is toegepast); komt ongewijzigd in de provenance van dit kanaal.

    run_id: deze Ververs-run; staat in `verwerking` van elk segment en in meta.refresh, zodat
    elk segment herleidbaar is naar de run (model, instellingen, anti-lek) die het maakte.

    Per segment (segment_status.py): text_batch = de werkelijke batchuitvoer (ook afgekeurd,
    ook als een markering haar vervangt), text_final = de machinetekst, `verwerking` en
    `kwaliteit` (oordeel + reden + signalen + regelversie). De keuring zelf is ongewijzigd.

    gate_mask: optionele boolean keep-mask van leak_masks()
    (cross-kanaal akoestisch-lek-onderdrukking), zelfde lengte als audio_f32.
    Exact dezelfde kopieer-en-nul-aanpak als de live gate
    (audio_processor.py _consume_gate_mask() + de zero-ing rond ~1908-1921): de
    WAV is hier sowieso alleen leesend geopend, dus dit raakt het bronbestand
    nooit -- de mask beïnvloedt alleen wat naar transcribe_full() gaat.

    Schrijft zelf niets: geeft (entries, herkomst) terug. _run_refresh_inner()
    vervangt <wav_stem>.json pas als ALLE kanalen gelukt zijn, zodat een mislukte
    Ververs nooit een mengsel van oud en nieuw achterlaat (gebruiker bevestigd:
    transcript-bestand is vervangbaar, de WAV blijft de enige bron van waarheid)."""
    if audio_f32 is None:
        audio_f32 = _load_wav_f32(wav_path)

    if gate_mask is not None and len(gate_mask) == len(audio_f32) and not gate_mask.all():
        n_suppressed = int((~gate_mask).sum())
        logger.info(
            f"[REFRESH][XGATE] session={session_id} channel={channel_id} suppressed "
            f"{n_suppressed}/{len(audio_f32)} samples ({100.0 * n_suppressed / len(audio_f32):.1f}%) "
            f"before decode (cross-channel anti-leak, WAV unaffected)"
        )
        asr_audio_f32 = audio_f32.copy()
        asr_audio_f32[~gate_mask] = 0.0
    else:
        if gate_mask is not None and len(gate_mask) != len(audio_f32):
            logger.warning(
                f"[REFRESH][XGATE] session={session_id} channel={channel_id} mask length "
                f"{len(gate_mask)} != audio length {len(audio_f32)}, ignoring mask (fail-safe, no suppression)"
            )
        asr_audio_f32 = audio_f32

    lang = _resolve_channel_language(channel_id, session_id=session_id)
    # Tolk met taalpaar (lang2): de tolk spreekt beide talen door elkaar. Eén vaste
    # taal liet Whisper de andere taal vertalen i.p.v. uitschrijven (e2e 2026-12-06:
    # Turkse tolkzinnen als verzonnen Nederlands, WER 56% vs 5% incrementeel). Net als
    # de incrementele batch-worker (audio_processor: "auto" bij channel_language2)
    # dus automatisch, maar hier per segment: over een heel bestand zou één detectie
    # de eerste taal op alles afdwingen.
    # Sinds 2026-12-08 kiest de batch per spraakstukje uit het taalpaar (language_turns.py);
    # "auto" is de terugval als het model een van de twee talen niet kent.
    lang2 = strip_dialect_suffix(session_manager.get_channel_language2(session_id, channel_id))
    multilingual = bool(lang2)
    language_pair = (lang, lang2) if lang2 else None
    if multilingual:
        lang = "auto"
    # Modelroutering (fase 1, batch-only -- zie voorstel): "Ververs Transcriptie"
    # gebruikt hetzelfde per-kanaal batch-model als de incrementele batch-pass,
    # zodat beide paden nooit uiteen kunnen lopen. Zonder channel_cfg.batch_model_path
    # (elk bestaand kanaal) is dit exact engine.batch_asr, ongewijzigd gedrag.
    if hasattr(engine, "get_batch_asr_for_channel"):
        batch_asr = engine.get_batch_asr_for_channel(channel_id)
    else:
        batch_asr = engine.batch_asr
    # Naden in de WAV (uit de tijdlijn): ontbrekende audio, een nieuwe opnamereeks of een
    # pauze. De audio erachter sluit in de WAV direct aan op de audio ervoor, maar in de
    # tijd zit er iets tussen. In één keer decoderen liet Whisper een zin over de naad heen
    # lopen (live-test 2026-11-19: begin van een zin vóór de storing + eind van een
    # andere erna = één schijnbaar doorlopende zin). Daarom elk deel apart decoderen.
    sr = 16000
    cuts = sorted({int(round(ms * sr / 1000)) for ms in _tijdlijn_naden_ms(session_id, channel_id)})
    cuts = [c for c in cuts if 0 < c < len(asr_audio_f32)]
    bounds = [0] + cuts + [len(asr_audio_f32)]
    segments = []
    coverage_stats: dict = {}
    for a, b in zip(bounds[:-1], bounds[1:]):
        if b - a <= 0:
            continue
        off_s = a / sr
        # merge_coverage: alleen hier (definitief transcript), niet in het incrementele pad.
        for seg in batch_asr.transcribe_full(asr_audio_f32[a:b], language_override=lang,
                                             multilingual=multilingual, language_pair=language_pair,
                                             merge_coverage=True, coverage_stats=coverage_stats):
            seg = dict(seg)
            seg["start"] = seg["start"] + off_s
            seg["end"] = seg["end"] + off_s
            segments.append(seg)
    if cuts:
        logger.info(
            f"[REFRESH] session={session_id} channel={channel_id} apart gedecodeerd rond "
            f"{len(cuts)} onderbreking(en) op {[round(c / sr, 3) for c in cuts]} s"
        )

    entries: list[dict] = []
    n_accepted = 0
    for seg in segments:
        start_ms = int(round(seg["start"] * 1000.0))
        end_ms = int(round(seg["end"] * 1000.0))
        # Hallucinatiepatroon -> markering "[geen betrouwbare tekst]" i.p.v. overslaan:
        # Whisper hallucineert zo'n patroon ook over echte spraak, en overslaan maakte
        # die plek onzichtbaar (zie backend.mark_unreliable; zelfde in _batch_worker).
        seg = mark_unreliable(seg)
        # Gedeelde keuring per zin (zelfde functie als de incrementele batch-worker).
        accepted, reason = gate_batch_sentence(seg)
        if accepted:
            n_accepted += 1
        else:
            logger.info(
                f"[REFRESH][REJECTED] session={session_id} channel={channel_id} "
                f"ms={start_ms}..{end_ms} reason={reason} "
                f"text={spoken((seg.get('hallucination_text') or seg['text'])[:80])}"
            )
        entries.append({
            "type": "segment_update",
            "id": f"refresh_{start_ms}",
            "text_batch": segstat.ruwe_tekst(seg),
            "text_final": seg["text"],
            "state": "FINAL",
            "start_ms": start_ms,
            "end_ms": end_ms,
            "verwerking": {"stap": segstat.STAP_VERVERS, "run_id": run_id,
                           "herkomst_tekst": (segstat.HERKOMST_MARKERING
                                              if seg.get("unreliable") or seg.get("placeholder")
                                              else segstat.HERKOMST_VERVERS)},
            "kwaliteit": segstat.kwaliteit_uit_keuring(accepted, reason, seg),
        })

    # Markeringen van onderbrekingen met ontbrekende audio blijven staan (plan fase 3).
    entries.extend(_gap_marker_entries(session_id, channel_id))
    # Markering vóór tekst die op hetzelfde moment (de naad) begint: die tekst komt
    # van ná de onderbreking.
    entries.sort(key=lambda e: (e.get("start_ms") or 0,
                                0 if str(e.get("id", "")).startswith("gap_") else 1))

    provenance = {
        **(engine.describe_batch_model_for_channel(channel_id)
           if hasattr(engine, "describe_batch_model_for_channel") else {}),
        "language": lang,
        "multilingual": multilingual,
        "language_pair": batch_asr.usable_pair(language_pair),
        "wav": wav_path.name,
        "anti_leak_suppressed_pct": (round(100.0 * float((~gate_mask).mean()), 1)
                                     if gate_mask is not None and len(gate_mask) else 0.0),
        # ADR-001 invariant 6: welk lekmodel, welke versie en instellingen, of waarom niet toegepast
        "anti_leak": anti_leak or {"toegepast": False, "reden": "niet aangeroepen"},
        "segments": sum(1 for e in entries if not str(e.get("id", "")).startswith("gap_")),
        "accepted": n_accepted,
        "run_id": run_id,
        "kwaliteit_regels": segstat.REGELS_VERSIE,
        # waarop geknipt is (tijdlijn): verandert dit later, dan is dit transcript verouderd
        "naden_ms": [round(c * 1000 / sr, 3) for c in cuts],
        # dekkingsstukken samenvoegen + beveiliging: instellingen en wat het deed
        "coverage": {**coverage_merge_settings(), "tellers": coverage_stats},
    }

    logger.info(
        f"[REFRESH] session={session_id} channel={channel_id} lang={lang} "
        f"herbouwd: {len(entries)} segmenten, {n_accepted} zonder technische bijzonderheden"
    )
    return entries, provenance


# Het incrementele transcript (tijdens de opname opgebouwd) wordt vóór de eerste
# "Ververs" bewaard in een submap, zodat het niet verloren gaat nu Ververs na Stop
# automatisch draait (2026-11-18): voor audit/vergelijking en voor de e2e-suite, die
# zo beide paden blijft meten. Submap, zodat de session_{id}_*-globs het niet oppikken.
INCREMENTAL_TRANSCRIPT_DIR = Path("recordings") / "incremental"

# Ververs geeft voor een kanaal 0 segmenten terwijl Silero minstens zoveel spraak in de
# audio vindt -> als mislukt behandelen (bestaand transcript blijft staan).
REFRESH_EMPTY_SPEECH_MS = 2000


def _backup_incremental_transcript(json_path: Path) -> None:
    """Eenmalig: kopie van het incrementele transcript vóór de eerste refresh. Een
    tweede refresh mag deze kopie niet overschrijven met refresh-uitvoer."""
    try:
        if not json_path.exists():
            return
        dest = INCREMENTAL_TRANSCRIPT_DIR / json_path.name
        if dest.exists():
            return
        INCREMENTAL_TRANSCRIPT_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(json_path, dest)
    except Exception as e:
        logger.warning(f"[REFRESH] kon incrementeel transcript niet bewaren ({json_path}): {e}")


def _atomic_write_json(path: Path, data: Any) -> None:
    """Eerst naar een tijdelijk bestand, dan in één keer vervangen: een crash halverwege
    laat nooit een half geschreven transcript achter."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# Per WAV: (mtime_ns, grootte) -> duur. Een afgeronde opname verandert niet meer, dus de
# header hoeft alleen opnieuw gelezen te worden als het bestand veranderd is (lopende opname,
# doorgaan na onderbreking). Meta-bestanden van disk: alleen voor sessies die dit proces niet
# zelf in het geheugen heeft (die schrijft alleen dit proces, via SessionManager).
_wav_duration_cache: Dict[str, tuple] = {}
_meta_disk_cache: Dict[str, Dict[str, Any]] = {}


def _scan_sessions() -> Dict[str, Dict[str, Any]]:
    """Sessies uit de map recordings/, met één directory-listing en één stat per WAV.
    Het netwerkvolume (RunPod) kost ~1 ms per bestandsbewerking; per-bestand-vragen
    (bestaat de .json? de header? de meta?) maakten de lijst traag (2026-12-12: 3-4 s bij
    470 WAV's). Draait in een thread: blokkeert de server (en lopende opnames) niet."""
    recordings_dir = Path("recordings")
    if not recordings_dir.exists():
        return {}
    with os.scandir(recordings_dir) as it:
        entries = [e for e in it if e.name.startswith("session_")]
    names = {e.name for e in entries}
    wavs = []
    for e in entries:
        if not e.name.endswith(".wav"):
            continue
        try:
            st = e.stat()
        except OSError:
            continue
        wavs.append((e, st))
    wavs.sort(key=lambda x: x[1].st_mtime, reverse=True)

    sessions: Dict[str, Dict[str, Any]] = {}
    for e, st in wavs:
        stem = e.name[:-4]
        parsed = _parse_session_wav_name(stem)
        if parsed is None:
            continue
        session_uuid, channel_part, timestamp_part = parsed
        if session_uuid not in sessions:
            sessions[session_uuid] = {
                "session_id": session_uuid,
                "channels": [],
                "created_at": timestamp_part,
                "wav_size_mb": round(st.st_size / 1024 / 1024, 2),
                "has_transcript": f"{stem}.json" in names,
                "duration_ms": None,
            }
        sessions[session_uuid]["channels"].append(channel_part)
        # Sessieduur = langste kanaal-WAV (kanalen starten niet altijd op exact
        # hetzelfde moment). Alleen de WAV-header, en alleen als het bestand veranderd is.
        key = (st.st_mtime_ns, st.st_size)
        cached = _wav_duration_cache.get(e.name)
        if cached is None or cached[0] != key:
            cached = (key, _wav_duration_ms(Path(e.path)))
            _wav_duration_cache[e.name] = cached
        if cached[1] is not None:
            sessions[session_uuid]["duration_ms"] = max(cached[1], sessions[session_uuid]["duration_ms"] or 0)

    for session_id, entry in sessions.items():
        name = f"session_{session_id}.meta.json"
        entry["_meta_disk"] = None
        if name in names:
            if name not in _meta_disk_cache:
                try:
                    _meta_disk_cache[name] = json.loads((recordings_dir / name).read_text(encoding="utf-8"))
                except Exception:
                    _meta_disk_cache[name] = {}
            entry["_meta_disk"] = _meta_disk_cache[name]
    return sessions


@app.get("/sessions/list")
async def list_sessions_from_disk(request: Request):
    """Lijst van alle sessies op basis van WAV bestanden op disk (externen: alleen gedeelde)."""
    sessions = await asyncio.to_thread(_scan_sessions)

    # Zaaknummer/cliëntreferentie/gebruiker/gehoorverslag-status komen niet uit
    # bestandsnamen maar uit de SessionManager-metadata: de in-memory versie als dit
    # proces de sessie kent (actueel), anders de meta.json van disk. Ontbreekt die
    # (oudere sessies), dan blijven de velden None, geen harde fout.
    for session_id, entry in sessions.items():
        meta = session_manager.peek(session_id) or entry.pop("_meta_disk", None) or {}
        entry.pop("_meta_disk", None)
        external_refs = meta.get("external_references") or {}
        entry["case_ref"] = external_refs.get("case_ref")
        entry["person_ref"] = external_refs.get("person_ref")
        entry["user_id"] = meta.get("user_id")
        entry["gehoorverslag_generated_at"] = meta.get("gehoorverslag_generated_at")

    result = list(sessions.values())
    user = current_user(request)
    if not auth.has_perm(user, "session.view"):
        result = [x for x in result if _shared_with(x.get("session_id", ""), user)]
    return JSONResponse({"sessions": result})


_SESSION_ID_RE = re.compile(r"^[0-9a-fA-F-]{8,64}$")


@app.delete("/sessions/{session_id}")
async def delete_session(session_id: str, request: Request):
    """Verwijdert een sessie permanent: alle bestanden van de sessie (session_files.py:
    opnames, transcripten, meta, correcties, versies, vertaalvergelijkingen). Geweigerd
    zolang er nog iets op de sessie draait: dat zou na afloop opnieuw tekst wegschrijven.
    Definitief, geen prullenbak -- gebruiker kiest hier bewust
    voor via de bevestiging in de UI (createSessionItemEl() in app.js), vooral
    bedoeld om test-/per-ongeluk-sessies (zie has_transcript=False, "Nog niet
    te openen") op te kunnen ruimen.

    Regex-validatie op session_id (i.t.t. de bestaande read-only endpoints,
    die dit nooit nodig hadden) omdat dit de eerste destructieve
    bestandsactie op een sessie-id is -- voorkomt dat een vreemde waarde als
    wildcard in glob() breder matcht dan bedoeld."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    # Opnames wissen = bewijs vernietigen: recht session.delete (alleen admin).
    user, err = _require_perm(request, "session.delete", "sessie_verwijderen", session_id)
    if err:
        return err

    bezig = _session_busy(session_id) or ("er loopt nog een vertaalvergelijking" if _tolk_lopend(session_id) else None)
    if bezig:
        return JSONResponse({"error": f"{bezig}; probeer het daarna opnieuw"}, status_code=409)

    matches = session_files.session_files(session_id)
    if not matches:
        return JSONResponse({"error": "session not found"}, status_code=404)
    # Een lopende contextcontrole blokkeert verwijderen niet (die start vanzelf): afbreken, en vanaf nu schrijft
    # niets meer naar het contextbestand van deze sessie.
    contextcontrole.blokkeer(session_id)
    _context_onderbreek(session_id, "verwijderd")
    matches = session_files.session_files(session_id)

    deleted: list[str] = []
    errors: list[str] = []
    for path in matches:
        try:
            path.unlink()
            deleted.append(path.name)
        except Exception as e:
            errors.append(f"{path.name}: {e}")

    session_manager.forget(session_id)
    for key in [k for k in _wav_registry if k.startswith(f"{session_id}:")]:
        _wav_registry.pop(key, None)

    logger.info(
        f"[DELETE] session={session_id} verwijderd: {len(deleted)} bestand(en)"
        + (f", fouten: {errors}" if errors else "")
    )
    auth.audit("sessie_verwijderd", user, ip=_client_ip(request), session_id=session_id,
               files=len(deleted), errors=len(errors) or None)
    if errors and not deleted:
        return JSONResponse({"error": "verwijderen mislukt", "details": errors}, status_code=500)
    return JSONResponse({"deleted": deleted, "errors": errors})


def _wav_duration_ms(wav_path: Path) -> Optional[int]:
    """Leest alleen de WAV-header (frames/samplerate) voor de duur -- geen
    audio-transfer/decode nodig, zelfde leesstrategie als serve_audio_slice()
    hieronder. None als het bestand ontbreekt of niet leesbaar is; de caller
    valt dan terug op het laatste segment-eindtijdstip uit de transcript-data."""
    if not wav_path.exists():
        return None
    try:
        with wave.open(str(wav_path), "rb") as wf:
            rate = wf.getframerate()
            if rate <= 0:
                return None
            return int(wf.getnframes() / rate * 1000)
    except Exception:
        return None


def _load_merged_transcript(session_id: str) -> Optional[Dict[str, Any]]:
    """Laad en merge alle kanaal-transcripten van een sessie, chronologisch
    gesorteerd en elk segment getagd met channel_id. Gedeeld tussen
    GET /sessions/{id}/transcript?channel_id=all en
    GET /sessions/{id}/gehoorverslag, zodat beide altijd van dezelfde
    brontekst uitgaan. Retourneert None als er geen transcript-bestanden zijn."""
    recordings_dir = Path("recordings")
    by_channel: Dict[str, Path] = {}
    earliest_ts: Optional[str] = None
    for json_path in recordings_dir.glob(f"session_{session_id}_*.json"):
        parsed = _parse_session_wav_name(json_path.stem)
        if parsed is None:
            continue
        uuid_part, ch, ts = parsed
        if uuid_part != session_id:
            continue
        if ch not in by_channel or json_path.stat().st_mtime > by_channel[ch].stat().st_mtime:
            by_channel[ch] = json_path
        if earliest_ts is None or ts < earliest_ts:
            earliest_ts = ts

    if not by_channel:
        return None

    date_str: Optional[str] = None
    if earliest_ts:
        try:
            date_str = datetime.strptime(earliest_ts, "%Y%m%dT%H%M%SZ").strftime("%Y-%m-%d %H:%M UTC")
        except ValueError:
            date_str = None

    merged_segments = []
    channel_durations_ms: Dict[str, int] = {}
    for ch, json_path in by_channel.items():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                segs = json.load(f)
        except Exception:
            continue
        for seg in segs:
            seg = dict(seg)
            seg["channel_id"] = ch
            merged_segments.append(seg)
        duration = _wav_duration_ms(json_path.with_suffix(".wav"))
        if duration is not None:
            channel_durations_ms[ch] = duration
    # Op SESSIEtijd (tijdlijn), niet op kanaaltijd: na een onderbreking op één kanaal lopen
    # de kanaaltijden uiteen. start_ms/end_ms blijven kanaaltijd (audiofragment).
    tl = _tijdlijn_of_aanname(session_id, by_channel.keys())
    merged_segments = _plaats_op_sessietijd(tl, merged_segments)

    # Sessieduur: einde van de sessie op sessietijd (tijdlijn); zonder logboek = langste
    # kanaal-WAV. Ontbreken alle WAV's (bv. handmatig verwijderd) dan valt de caller terug op
    # het laatste segment-eindtijdstip uit de transcript-data -- vandaar None i.p.v. 0 hier.
    duration_ms = max(channel_durations_ms.values()) if channel_durations_ms else None
    if not tl.get("zonder_logboek") and tl.get("sessie_eind_ms") is not None:
        duration_ms = int(round(tl["sessie_eind_ms"]))

    return {
        "channels": sorted(by_channel.keys()),
        "segments": merged_segments,
        "date": date_str,
        # Ruwe timestamp (naast het al-opgemaakte "date" hierboven) -- zelfde
        # %Y%m%dT%H%M%SZ-vorm als created_at op /sessions/list, zodat de
        # frontend dezelfde formatDutchDateTime()-helper kan hergebruiken
        # i.p.v. de al-opgemaakte UTC-string opnieuw te moeten parsen.
        "created_at": earliest_ts,
        "duration_ms": duration_ms,
        "channel_durations_ms": channel_durations_ms,
        "tijdlijn": tl,
    }


def _find_session_foreign_language(session_id: str) -> Optional[str]:
    """Zoekt de taal van het foreign_*-kanaal in dezelfde sessie, als proxy
    voor de brontaal van een tolk-kanaal zonder eigen betrouwbaar taalsignaal.

    Redenering: een tolk vertaalt per definitie tussen het Nederlands en de
    taal van de vreemdeling in DIT gehoor -- als de vreemdeling Turks spreekt
    (bekend via de channel_id, zie _resolve_channel_language()), is Turks ook
    de enige zinnige gok voor niet-Nederlandse tolk-tekst. Schijfgebaseerd
    (via _load_merged_transcript(), dezelfde opgeslagen JSON-bestanden als
    elke andere sessie-lookup) i.p.v. afhankelijk van een levende WS-
    verbinding -- werkt daardoor net zo goed voor synthetische testsessies
    (scripts/generate_test_gehoor_session_turks.py) als voor een net
    opgenomen live gehoor, en overleeft een serverherstart."""
    merged = _load_merged_transcript(session_id)
    if not merged:
        return None
    for ch in merged["channels"]:
        if ch.startswith("foreign_"):
            return _resolve_channel_language(ch)
    return None


@app.get("/sessions/{session_id}/transcript")
async def get_session_transcript(request: Request, session_id: str, channel_id: str = Query(default="default"),
                                 version: str = Query(default="final")):
    """Haal het opgeslagen transcript op voor een sessie.

    version="incremental" (alleen per kanaal): het tijdens de opname opgebouwde
    transcript zoals het vóór de eerste Ververs was (zie INCREMENTAL_TRANSCRIPT_DIR);
    nog geen Ververs gedraaid -> het huidige transcript, dat dan nog incrementeel is.

    channel_id="all" -> gemergd transcript van alle kanalen van deze sessie,
    chronologisch gesorteerd en elk segment getagd met channel_id, zodat de
    frontend kan tonen wie wat zei (en achteraf per kanaal kan filteren) --
    net zoals de live-weergave kanalen al door elkaar toont."""
    _key = ((current_user(request) or {}).get("username"), session_id)
    if time.time() - _session_open_logged.get(_key, 0) > 600:
        _session_open_logged[_key] = time.time()
        auth.audit("sessie_geopend", current_user(request), ip=_client_ip(request),
                   session_id=session_id, version=version)
    recordings_dir = Path("recordings")

    if channel_id == "all":
        loaded = await asyncio.to_thread(_corrected_transcript, session_id)
        if loaded is None:
            return JSONResponse({"error": "transcript not found"}, status_code=404)
        merged, corrected_segments, unmatched_corrections = loaded
        # Per tekstsegment de afgeleide status (segment_status.py: de enige afleiding). De ruwe
        # batchtekst gaat niet naar de browser: het scherm gebruikt alleen text_final + status.
        scherm_segmenten = []
        for sg in corrected_segments:
            sg = {k: v for k, v in sg.items() if k != "text_batch"}
            if corrections.is_text_segment(sg):
                sg["status"] = segstat.segment_status(sg)
            scherm_segmenten.append(sg)

        # Zaaknummer/cliëntreferentie/gehoorverslag-status/talen komen niet uit
        # het transcript zelf maar uit de gepersisteerde SessionManager-metadata
        # resp. de bestaande taal-resolutie -- zelfde patroon als /sessions/list
        # en het gehoorverslag-endpoint hieronder, geen nieuwe berekeningen.
        meta = session_manager.get(session_id) or {}
        external_refs = meta.get("external_references") or {}
        languages = {ch: _resolve_channel_language(ch, session_id=session_id) for ch in merged["channels"]}
        # Taal 2 (bv. bij de tolk) is alleen bekend als dat kanaal ooit met een
        # lang2-queryparam verbonden heeft -- zelfde bron als
        # session_manager.get_channel_language2(), al gebruikt voor de
        # gehoorverslag-vertaling. None voor kanalen zonder taalpaar.
        languages2 = {ch: session_manager.get_channel_language2(session_id, ch) for ch in merged["channels"]}

        return JSONResponse({
            "session_id": session_id,
            "channel_id": "all",
            "channels": merged["channels"],
            # met correctie-info per segment (text_corrected/correction), zie corrections.py
            "segments": scherm_segmenten,
            "unmatched_corrections": unmatched_corrections,
            "vaststelling": _vaststelling(session_id),
            "refresh_status": ((meta.get("refresh") or {}).get("status")),
            "duration_ms": merged["duration_ms"],
            "channel_durations_ms": merged["channel_durations_ms"],
            # sessietijd: per kanaal wat er op elk moment is (opgenomen / onderbreking / tijd
            # onbekend), de pauzes, begin in kloktijd, en de tijdlijnhash
            "tijdlijn": _tijdlijn_overzicht(merged["tijdlijn"]),
            # definitief transcript gemaakt met andere naden dan de tijdlijn nu geeft
            "ververs_verouderd": _ververs_verouderd(session_id),
            "date": merged["date"],
            "created_at": merged.get("created_at"),
            "case_ref": external_refs.get("case_ref"),
            "person_ref": external_refs.get("person_ref"),
            "gehoorverslag_generated_at": meta.get("gehoorverslag_generated_at"),
            # is er na het laatst gemaakte verslag nog iets gecorrigeerd of beoordeeld?
            "gehoorverslag_verouderd": _verslag_verouderd(session_id, meta.get("gehoorverslag_generated_at")),
            "context_aan": context_taalmodel is not None,
            "languages2": languages2,
            "languages": languages,
            # verbindingsstatus per kanaal (verbonden|onderbroken|afgesloten) -- voor de
            # knop "Doorgaan met deze sessie"
            "connection": meta.get("connection") or {},
        })

    # Zoek JSON bestand voor deze sessie + channel
    pattern = f"session_{session_id}_{channel_id}_*.json"
    matches = list(recordings_dir.glob(pattern))
    if not matches:
        return JSONResponse({"error": "transcript not found"}, status_code=404)

    # Nieuwste bestand
    json_path = sorted(matches, key=lambda f: f.stat().st_mtime)[-1]
    wav_path = json_path.with_suffix(".wav")
    if version == "incremental" and (INCREMENTAL_TRANSCRIPT_DIR / json_path.name).exists():
        json_path = INCREMENTAL_TRANSCRIPT_DIR / json_path.name

    try:
        with open(json_path, "r", encoding="utf-8") as f:
            segments = json.load(f)
        for seg in segments:
            seg["channel_id"] = channel_id
        return JSONResponse({
            "session_id": session_id,
            "channel_id": channel_id,
            "wav_available": wav_path.exists(),
            "segments": segments,
            "duration_ms": _wav_duration_ms(wav_path),
        })
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# Eén "Ververs" tegelijk per sessie (knop en automatisch-na-Stop delen deze lock).
_refresh_locks: Dict[str, asyncio.Lock] = {}
# Welke kanalen van een sessie nu een open WebSocket hebben, en of er bewust gestopt
# is -- voor het automatische Ververs na Stop (pas als het laatste kanaal klaar is).
_active_ws_channels: Dict[str, set] = {}
_stop_requested: Dict[str, dict] = {}  # sid -> gebruiker die op Stop drukte
# Uitschakelaar (bv. voor tests die het incrementele pad zonder refresh willen zien).
AUTO_REFRESH_AFTER_STOP = os.environ.get("TRIVIAS_AUTO_REFRESH", "1") != "0"

# Verbindingsverlies (plan fase 2, 2026-11-18): bij een verbroken verbinding ZONDER Stop
# blijft de AudioProcessor (WAV-writer, batch-boekhouding, live-decoder) bestaan en kan
# de browser binnen RECONNECT_GRACE_S opnieuw aanhaken (resume=1) en de tussentijds
# gebufferde audio nasturen -- naadloos in dezelfde WAV. Daarna: netjes afsluiten met
# status "onderbroken" (hervatten na langere tijd = fase 3).
_UUIDISH_RE = re.compile(r"^[0-9a-fA-F-]{8,64}$")
RECONNECT_GRACE_S = float(os.environ.get("TRIVIAS_RECONNECT_GRACE_S", "300"))
_detached_processors: Dict[tuple, Dict[str, Any]] = {}
# Kanalen met een open WebSocket: de browser merkt een storing vaak eerder dan de server
# (die pas na de ping-timeout). Een resume=1 neemt dan de nog "levende" oude verbinding
# over in plaats van geweigerd te worden.
_attached_connections: Dict[tuple, Dict[str, Any]] = {}


def _find_channel_wav(session_id: str, channel_id: str) -> Optional[Path]:
    """Bestaande WAV van dit kanaal in deze sessie (nieuwste), voor hervatten vanaf schijf."""
    best = None
    for wav_file in Path("recordings").glob(f"session_{session_id}_*.wav"):
        parsed = _parse_session_wav_name(wav_file.stem)
        if parsed is None or parsed[0] != session_id or parsed[1] != channel_id:
            continue
        if best is None or wav_file.stat().st_mtime > best.stat().st_mtime:
            best = wav_file
    return best


def _fmt_local_time(iso_utc: Optional[str]) -> Optional[str]:
    """'2026-11-19T06:12:03.1Z' -> '07:12:03' (Nederlandse tijd), voor de markering."""
    if not iso_utc:
        return None
    try:
        from zoneinfo import ZoneInfo
        dt = datetime.fromisoformat(iso_utc.rstrip("Z")).replace(tzinfo=ZoneInfo("UTC"))
        return dt.astimezone(ZoneInfo("Europe/Amsterdam")).strftime("%H:%M:%S")
    except Exception:
        return iso_utc


def _wav_samples(path: Optional[Path]) -> int:
    if path is None or not path.exists():
        return 0
    try:
        with wave.open(str(path), "rb") as wf:
            return int(wf.getnframes())
    except Exception:
        return 0


# (logboek grootte+mtime, WAV-lengtes) -> tijdlijn; rekenen kost bij een lang gehoor even tijd
# en de tijdlijn verandert alleen als het logboek of een WAV verandert.
_tijdlijn_cache: Dict[str, tuple] = {}


def _tijdlijn_van_sessie(session_id: str) -> Optional[Dict[str, Any]]:
    """De tijdlijn (whisperlivekit/tijdlijn.py) uit het logboek + de werkelijke WAV-lengtes.
    None als er geen logboek is."""
    pad = tijdlijn_log.log_pad(session_id)
    if not pad.exists():
        return None
    st = pad.stat()
    regels, waarsch = tijdlijn_log.lees(session_id)
    if not regels:
        return None
    kanalen = sorted({r["ch"] for r in regels if r.get("ch")})
    wav = {ch: _wav_samples(_find_wav_path(session_id, ch)) for ch in kanalen}
    sleutel = (st.st_size, st.st_mtime_ns, tuple(sorted(wav.items())))
    hit = _tijdlijn_cache.get(session_id)
    if hit and hit[0] == sleutel:
        return hit[1]
    tl = tijdlijn.bereken(regels, wav, waarsch)
    _tijdlijn_cache[session_id] = (sleutel, tl)
    return tl


def _tijdlijn_of_aanname(session_id: str, kanalen) -> Dict[str, Any]:
    """De tijdlijn, of voor een opname zonder logboek de aanname sessietijd = kanaaltijd
    (bron "kanaaltijd", zichtbaar als niet gemeten)."""
    tl = _tijdlijn_van_sessie(session_id)
    if tl is not None:
        return tl
    return tijdlijn.zonder_logboek({ch: _wav_samples(_find_wav_path(session_id, ch)) for ch in kanalen})


def _plaats_op_sessietijd(tl: Dict[str, Any], segments: list) -> list:
    """Geef elk segment zijn plek op sessietijd; start_ms/end_ms blijven kanaaltijd (de sleutel
    naar het audiofragment in de WAV van het kanaal). Velden:
      sessie_start_ms / sessie_end_ms  -- begin als "begin"-grens, einde als "eind"-grens
      tijd_onzekerheid_ms, tijd_bron   -- gemeten / systeemklok / kanaaltijd / onbekend
      tijd_onbekend                    -- geen sessietijd: geplaatst na het vorige segment van
                                          hetzelfde kanaal, nooit als vaststaand moment
      over_onderbreking                -- soorten onderbreking BINNEN het segment (hoort niet)
    Markeringen van ontbrekende audio (gap_) krijgen de hele onderbreking als interval.
    Uitkomst chronologisch op sessietijd; bij gelijke tijd een markering vóór tekst."""
    uit = []
    for ch in sorted({sg.get("channel_id") or "default" for sg in segments}):
        eigen = sorted((sg for sg in segments if (sg.get("channel_id") or "default") == ch),
                       key=lambda sg: (sg.get("start_ms") or 0, sg.get("end_ms") or 0))
        onderbr = {int(round(o["kanaal_ms"])): o for o in tl["kanalen"].get(ch, {}).get("onderbrekingen", [])
                   if o.get("soort") == "ontbreekt" and o.get("kanaal_ms") is not None}
        vorige = 0.0
        for sg in eigen:
            sg = dict(sg)
            a = float(sg.get("start_ms") or 0)
            b = float(sg.get("end_ms") if sg.get("end_ms") is not None else a)
            o = onderbr.get(int(a)) if str(sg.get("id", "")).startswith("gap_") else None
            if tl.get("zonder_logboek"):
                # opname zonder tijdlijnlogboek: aanname sessietijd = kanaaltijd (ook als de
                # WAV korter is of ontbreekt), zichtbaar als niet gemeten
                iv = {"sessie_van_ms": a, "sessie_tot_ms": b, "onzekerheid_ms": None, "bron": "kanaaltijd",
                      "over_onderbreking": []}
            elif o is not None and o.get("sessie_van_ms") is not None:
                iv = {"sessie_van_ms": o["sessie_van_ms"], "sessie_tot_ms": o.get("sessie_tot_ms"),
                      "onzekerheid_ms": None, "bron": o.get("nauwkeurigheid"), "over_onderbreking": []}
            else:
                iv = tijdlijn.kanaal_interval_naar_sessie(tl, ch, a, b)
            sg["sessie_start_ms"] = iv["sessie_van_ms"]
            sg["sessie_end_ms"] = iv["sessie_tot_ms"]
            sg["tijd_onzekerheid_ms"] = iv["onzekerheid_ms"]
            sg["tijd_bron"] = iv["bron"]
            sg["tijd_onbekend"] = iv["sessie_van_ms"] is None
            if iv["over_onderbreking"]:
                sg["over_onderbreking"] = iv["over_onderbreking"]
            sg["_sorteer"] = vorige if sg["tijd_onbekend"] else iv["sessie_van_ms"]
            if not sg["tijd_onbekend"]:
                vorige = iv["sessie_tot_ms"] if iv["sessie_tot_ms"] is not None else iv["sessie_van_ms"]
            uit.append(sg)
    uit.sort(key=lambda sg: (sg["_sorteer"], 0 if str(sg.get("id", "")).startswith("gap_") else 1,
                             sg.get("channel_id") or ""))
    for sg in uit:
        del sg["_sorteer"]
    return uit


def _tijdlijn_overzicht(tl: Dict[str, Any]) -> Dict[str, Any]:
    """Wat de UI en het verslag van de tijdlijn nodig hebben: per kanaal de tijdas
    (opgenomen / onderbrekingen / tijd onbekend), de pauzes van de sessie, en herkomst."""
    return {"versie": tl.get("versie"), "tijdlijn_sha256": tl.get("tijdlijn_sha256"),
            "zonder_logboek": bool(tl.get("zonder_logboek")),
            "begin_utc_ms": tl.get("begin_utc_ms"), "sessie_eind_ms": tl.get("sessie_eind_ms"),
            "pauzes": tijdlijn.pauze_vensters(tl),
            "kanalen": {ch: tijdlijn.tijdas(tl, ch) for ch in sorted(tl["kanalen"])},
            "waarschuwingen": tl.get("waarschuwingen") or []}


def _tijdlijn_naden_ms(session_id: str, channel_id: str) -> list:
    tl = _tijdlijn_van_sessie(session_id)
    if tl is None:
        return []
    return list(tl["kanalen"].get(channel_id, {}).get("naden_ms", []))


def _fmt_utc_ms(utc_ms: Optional[float]) -> Optional[str]:
    if utc_ms is None:
        return None
    return _fmt_local_time(datetime.utcfromtimestamp(utc_ms / 1000.0).isoformat() + "Z")


def _gap_marker_text(o: Dict[str, Any], begin_utc_ms: Optional[float]) -> str:
    """Tekst van de zichtbare markering bij ontbrekende audio. De nauwkeurigheid staat erbij:
    exact (geteld in samples), berekend (klokken), systeemklok (ca.) of onbekend."""
    nauw, duur = o.get("nauwkeurigheid"), o.get("duur_ms")
    if duur is None or nauw == "onbekend":
        return "[opname onderbroken: audio ontbreekt, duur onbekend]"
    sec = duur / 1000.0
    hoeveel = f"{sec:.1f} s" if sec < 10 else f"{round(sec)} s"
    if nauw != "exact":
        hoeveel = "ca. " + hoeveel
    van = tot = None
    if begin_utc_ms is not None and nauw in ("exact", "berekend") and o.get("sessie_van_ms") is not None:
        van = _fmt_utc_ms(begin_utc_ms + o["sessie_van_ms"])
        tot = _fmt_utc_ms(begin_utc_ms + o["sessie_tot_ms"])
    wanneer = f" {van} – {tot}" if van and tot else ""
    return f"[opname onderbroken{wanneer}: {hoeveel} audio ontbreekt]"


def _gap_marker_entries(session_id: str, channel_id: str) -> list:
    """Markeringen (als transcript-entries) voor ontbrekende audio op dit kanaal, uit de
    tijdlijn -- ook na Ververs, die het transcript opnieuw opbouwt, weer toegevoegd."""
    tl = _tijdlijn_van_sessie(session_id)
    if tl is None:
        return []
    out = []
    for o in tl["kanalen"].get(channel_id, {}).get("onderbrekingen", []):
        if o.get("soort") != "ontbreekt":
            continue
        ms = int(round(o["kanaal_ms"]))
        out.append({"type": "segment_update", "id": f"gap_{ms}", "text_batch": None,
                    "text_final": _gap_marker_text(o, tl.get("begin_utc_ms")), "state": "FINAL",
                    "start_ms": ms, "end_ms": ms, "gap": True})
    return out


async def _close_detached_after_grace(key: tuple) -> None:
    sid, ch = key
    try:
        await asyncio.sleep(RECONNECT_GRACE_S)
    except asyncio.CancelledError:
        return  # opnieuw aangehaakt
    entry = _detached_processors.pop(key, None)
    if entry is None:
        return
    proc = entry["processor"]
    if getattr(proc, "_ontvangst", None) is not None:
        proc._ontvangst.sluit()
        tijdlijn_log.schrijf(sid, {"t": "kanaal_stop", "ch": ch, "reden": "geen_herverbinding"})
    logger.warning(
        f"[SESSION] {sid}/{ch}: geen herverbinding binnen {RECONNECT_GRACE_S:.0f}s -> "
        f"afsluiten, status 'onderbroken' (hervatten later mogelijk, fase 3)"
    )
    try:
        # Zelfde afronding als bij Stop: laatste batch-venster, WAV sluiten.
        await proc.process_audio(None)
    except Exception as e:
        logger.warning(f"[SESSION] {sid}/{ch}: afronden na onderbreking mislukt: {e}")
    try:
        await proc.cleanup()
    except Exception as e:
        logger.warning(f"[SESSION] {sid}/{ch}: cleanup na onderbreking mislukt: {e}")
    active = _active_ws_channels.get(sid, set())
    active.discard(ch)
    if not active:
        _active_ws_channels.pop(sid, None)
        # Hadden de andere kanalen bewust gestopt, dan nu alsnog het definitieve transcript.
        stopper = _stop_requested.pop(sid, None)
        if stopper and AUTO_REFRESH_AFTER_STOP:
            asyncio.create_task(_auto_refresh_after_stop(sid, stopper))


@app.post("/sessions/{session_id}/refresh_transcript")
async def refresh_transcript(session_id: str, request: Request):
    """"Ververs Transcriptie": vervang het transcript van elk kanaal in deze sessie
    door een verse batch-herbouw vanaf de tot-nu-toe opgenomen WAV.

    Gaat ervan uit dat de WAV-bestanden actueel zijn: bij een gestopte sessie is dat
    altijd zo (WAV al gesloten), bij een gepauzeerde sessie moet de client eerst een
    flag=3 flush-frame over de levende WebSocket sturen (zie audio_processor.py) voor
    hij dit endpoint aanroept.

    Loopt er al een Ververs voor deze sessie (bv. de automatische na Stop), dan 409
    met status "running": de client pollt dan /refresh_status."""
    _u, err = _require_perm(request, "session.refresh", "ververs", session_id)
    if err:
        return err
    if _is_vastgesteld(session_id):
        return JSONResponse({"error": "deze sessie is vastgesteld; heropen eerst"}, status_code=409)
    lock = _refresh_locks.setdefault(session_id, asyncio.Lock())
    if lock.locked():
        return JSONResponse({"status": "running"}, status_code=409)
    async with lock:
        return await _run_refresh(session_id, trigger="manual",
                                  user=current_user(request), ip=_client_ip(request))


@app.get("/sessions/{session_id}/refresh_status")
async def refresh_status(session_id: str):
    """Status van Ververs voor deze sessie: idle|running|done|failed (+ tijden, trigger)."""
    meta = session_manager.get(session_id) or {}
    status = dict(meta.get("refresh") or {"status": "idle"})
    lock = _refresh_locks.get(session_id)
    if lock is not None and lock.locked():
        status["status"] = "running"
    return JSONResponse(status)


async def _auto_refresh_after_stop(session_id: str, user: Optional[dict] = None) -> None:
    """Automatisch Ververs na een bewuste Stop (besluit gebruiker 2026-11-18): het
    opgeslagen, definitieve transcript is altijd dat van het complete pad. Draait op de
    server, dus ook als de browser na Stop dicht gaat."""
    lock = _refresh_locks.setdefault(session_id, asyncio.Lock())
    async with lock:
        logger.info(f"[REFRESH][AUTO] session={session_id} start na Stop")
        resp = await _run_refresh(session_id, trigger="auto_after_stop", user=user)
        logger.info(f"[REFRESH][AUTO] session={session_id} klaar (http {resp.status_code})")


async def _run_refresh(session_id: str, trigger: str, user: Optional[dict] = None,
                       ip: Optional[str] = None) -> JSONResponse:
    """Kern van Ververs (gedeeld door de knop en de automatische trigger). Houdt de
    status bij in meta.json en het logboek (start + uitkomst; bij de automatische
    Ververs is `user` wie op Stop drukte). Aanroeper houdt de per-sessie lock vast."""
    auth.audit("ververs_gestart", user, ip=ip, session_id=session_id, trigger=trigger)
    _context_onderbreek(session_id, "nieuwe_ververs")
    started = time.monotonic()
    session_manager.set_refresh_status(
        session_id, status="running", trigger=trigger,
        started_at=datetime.utcnow().isoformat() + "Z", finished_at=None, error=None,
    )
    try:
        resp = await _run_refresh_inner(session_id)
    except Exception as e:
        logger.exception(f"[REFRESH] session={session_id} mislukt: {e}")
        resp = JSONResponse({"error": str(e)}, status_code=500)
    ok = resp.status_code == 200
    session_manager.set_refresh_status(
        session_id, status="done" if ok else "failed",
        finished_at=datetime.utcnow().isoformat() + "Z",
        duration_s=round(time.monotonic() - started, 1),
        error=None if ok else (json.loads(resp.body or b"{}").get("error") or f"http {resp.status_code}"),
    )
    body = json.loads(resp.body or b"{}")
    auth.audit("ververs_klaar" if ok else "ververs_mislukt", user, ip=ip, session_id=session_id,
               trigger=trigger, duration_s=round(time.monotonic() - started, 1),
               channels=body.get("channels"), error=None if ok else body.get("error"),
               failed_channels=body.get("failed_channels"))
    if ok:
        _context_aanvragen(session_id, trigger)  # contextcontrole (optioneel) op het nieuwe definitieve transcript
    return resp


async def _run_refresh_inner(session_id: str) -> JSONResponse:
    recordings_dir = Path("recordings")
    wav_files: Dict[str, Path] = {}
    for wav_file in recordings_dir.glob(f"session_{session_id}_*.wav"):
        parsed = _parse_session_wav_name(wav_file.stem)
        if parsed is None:
            continue
        uuid_part, channel_part, _ts = parsed
        if uuid_part != session_id:
            continue
        if channel_part not in wav_files or wav_file.stat().st_mtime > wav_files[channel_part].stat().st_mtime:
            wav_files[channel_part] = wav_file

    if not wav_files:
        return JSONResponse({"error": "session not found"}, status_code=404)

    if transcription_engine is None or not getattr(transcription_engine, "batch_asr", None):
        return JSONResponse({"error": "batch model not available"}, status_code=503)

    # Anti-lek-gate: laad ALLE kanalen vooraf (cross-kanaal-arbitrage kan niet
    # per kanaal los bepaald worden) en bereken de gate-masks, VOORDAT de
    # sequentiële decode-loop hieronder start. Bij 1 kanaal wordt er niets gedempt:
    # de vaste volumedrempel die hier stond, wiste op een zachte microfoon 1047 van
    # de 1067 woorden (AMI, tests/e2e/ami_test.py). Elke fout hier valt terug op het
    # bestaande, ongewijzigde gedrag (de hele refresh faalt hier nooit door)
    # -- consistent fail-safe.
    # Bij 2+ kanalen het lekmodel (leak_model.py): de oude arbitrage liet in een
    # nagebootste kamer (tests/e2e/room_test.py) 24-199 extra woorden per kanaal door.
    audio_by_channel: Dict[str, np.ndarray] = {}
    gate_masks: Dict[str, np.ndarray] = {}
    anti_leak_reden: Optional[str] = None  # waarom het lekmodel niet is toegepast
    for channel_id, wav_file in wav_files.items():
        try:
            audio_by_channel[channel_id] = await asyncio.to_thread(_load_wav_f32, wav_file)
        except Exception as e:
            logger.warning(
                f"[REFRESH][XGATE] session={session_id} channel={channel_id} "
                f"kon WAV niet laden voor anti-lek-gate: {e}"
            )
    if len(audio_by_channel) > 1:
        try:
            t0 = time.monotonic()
            gate_masks = await asyncio.to_thread(
                leak_masks, audio_by_channel, 16000, session_id=session_id,
            )
            logger.info(
                f"[REFRESH][XGATE] session={session_id} channels={sorted(audio_by_channel)} "
                f"gate-berekening compleet in {(time.monotonic() - t0) * 1000:.0f}ms"
            )
        except Exception as e:
            logger.warning(
                f"[REFRESH][XGATE] session={session_id} anti-lek-gate mislukt, "
                f"ga verder zonder onderdrukking: {e}"
            )
            gate_masks = {}
            anti_leak_reden = f"mislukt ({type(e).__name__}), niets gedempt"
    elif len(wav_files) > 1:
        anti_leak_reden = "niet alle kanalen te laden, niets gedempt"
    else:
        anti_leak_reden = "één kanaal, niets gedempt"

    def _anti_leak(channel_id: str) -> dict:
        if anti_leak_reden:
            return {"toegepast": False, "reden": anti_leak_reden}
        m = gate_masks.get(channel_id)
        return {**leak_model_beschrijving(), "toegepast": True,
                "gedempt": bool(m is not None and len(m) and not m.all())}

    # Sequentieel (niet parallel): batch_asr deelt één GPU-model-instance, en de
    # incrementele batch-worker verwerkt zijn jobs ook al sequentieel vanuit een
    # queue -- concurrent aanroepen op dezelfde WhisperModel is niet iets waar dit
    # project op vertrouwt.
    results: Dict[str, tuple] = {}
    failed: Dict[str, str] = {}
    # Eén run-id per Ververs: in elk segment (verwerking.run_id) en in meta.refresh.
    run_id = "r" + datetime.utcnow().strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    for channel_id, wav_file in wav_files.items():
        try:
            entries, prov = await asyncio.to_thread(
                rebuild_channel_transcript, session_id, channel_id, wav_file, transcription_engine,
                audio_by_channel.get(channel_id), gate_masks.get(channel_id), _anti_leak(channel_id),
                run_id,
            )
        except Exception as e:
            logger.warning(f"[REFRESH] channel={channel_id} mislukt: {e}")
            failed[channel_id] = str(e) or type(e).__name__
            continue
        # Lege uitkomst terwijl de audio wel spraak bevat = mislukt, niet "stil kanaal":
        # anders zou een haperende decoder een bruikbaar transcript vervangen door niets.
        # Spraak wordt bepaald uit de AUDIO (Silero, zelfde als terugluisteren), niet uit
        # het oude transcript (dat kan zelf hallucinaties op stilte bevatten).
        if prov.get("segments", 0) == 0:
            try:
                speech_ms = await asyncio.to_thread(
                    _speech_ms_after_gate, wav_file, audio_by_channel.get(channel_id), gate_masks.get(channel_id))
            except Exception as e:
                logger.warning(f"[REFRESH] channel={channel_id} spraakcontrole mislukt: {e}")
                speech_ms = 0
            if speech_ms >= REFRESH_EMPTY_SPEECH_MS:
                failed[channel_id] = f"geen segmenten, terwijl de audio {speech_ms / 1000:.1f} s spraak bevat"
                logger.warning(f"[REFRESH] channel={channel_id} mislukt: {failed[channel_id]}")
                continue
        results[channel_id] = (wav_file, entries, prov)

    if failed:
        # Alles of niets: niets vervangen, het bestaande transcript blijft staan.
        return JSONResponse({"error": "Ververs mislukt; bestaand transcript ongewijzigd",
                             "failed_channels": failed}, status_code=500)

    merged_segments = []
    channels_done = []
    models: Dict[str, dict] = {}
    for channel_id, (wav_file, entries, prov) in results.items():
        json_path = wav_file.with_suffix(".json")
        _backup_incremental_transcript(json_path)
        _atomic_write_json(json_path, entries)
        models[channel_id] = prov
        for entry in entries:
            entry = dict(entry)
            entry["channel_id"] = channel_id
            merged_segments.append(entry)
        channels_done.append(channel_id)
    # Herkomst per kanaal in meta.json (ADR-001 gat "model per kanaal", sluit bij
    # modelroutering): welk model, langs welke route, welke taal.
    session_manager.set_refresh_status(session_id, models=models, run_id=run_id,
                                       kwaliteit_regels=segstat.REGELS_VERSIE)

    merged_segments.sort(key=lambda s: s.get("start_ms") or 0)

    return JSONResponse({
        "session_id": session_id,
        "channel_id": "all",
        "channels": channels_done,
        "segments": merged_segments,
    })


@app.get("/sessions/{session_id}")
async def get_session(session_id: str):
    meta = session_manager.get(session_id)
    if not meta:
        return JSONResponse({"error": "unknown session_id"}, status_code=404)
    return JSONResponse(meta)

from fastapi.responses import Response
import io

@app.get("/audio/{session_id}/{channel_id}")
async def serve_audio_slice(
    session_id: str,
    channel_id: str,
    start_ms: int = Query(default=0),
    end_ms: int = Query(default=0),
):
    """Serveer een WAV-slice voor terugluisteren."""
    wav_path = get_wav_path(session_id, channel_id)
    if not wav_path:
        # Fallback: zoek op disk
        recordings_dir = Path("recordings")
        pattern = f"session_{session_id}_{channel_id}_*.wav"
        matches = list(recordings_dir.glob(pattern))
        if not matches:
            return JSONResponse({"error": "session or channel not found"}, status_code=404)
        wav_path = str(sorted(matches, key=lambda f: f.stat().st_mtime)[-1])   
    path = Path(wav_path)
    if not path.exists():
        return JSONResponse({"error": "wav file not found"}, status_code=404)

    try:
        with wave.open(str(path), "rb") as wf:
            sample_rate = wf.getframerate()
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            total_frames = wf.getnframes()

            start_frame = int((start_ms / 1000.0) * sample_rate)
            end_frame = int((end_ms / 1000.0) * sample_rate) if end_ms > 0 else total_frames
            end_frame = min(end_frame, total_frames)
            n_frames = max(0, end_frame - start_frame)

            wf.setpos(start_frame)
            raw = wf.readframes(n_frames)

        # Schrijf slice als WAV naar buffer
        buf = io.BytesIO()
        with wave.open(buf, "wb") as out:
            out.setnchannels(n_channels)
            out.setsampwidth(sampwidth)
            out.setframerate(sample_rate)
            out.writeframes(raw)

        # Response i.p.v. StreamingResponse: buf is hier al volledig in het
        # geheugen opgebouwd, dus er valt niets te "streamen" -- StreamingResponse
        # zet daardoor geen Content-Length, waardoor de browser de duur van de
        # <audio>-speler pas kent zodra de hele download binnen is en de
        # voortgangsbalk zichtbaar "corrigeert" zodra dat gebeurt. Een gewone
        # Response met de kant-en-klare bytes laat Starlette Content-Length
        # gewoon meteen correct zetten.
        return Response(
            content=buf.getvalue(),
            media_type="audio/wav",
            headers={"Content-Disposition": "inline"},
        )
    except Exception as e:
        logger.warning(f"[AUDIO SERVE] error: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)


_CHANNEL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _find_wav_path(session_id: str, channel_id: str) -> Optional[Path]:
    """Zelfde opzoeklogica als serve_audio_slice(): eerst het register van lopende
    sessies, anders de nieuwste WAV van dit kanaal op schijf."""
    wav_path = get_wav_path(session_id, channel_id)
    if wav_path and Path(wav_path).exists():
        return Path(wav_path)
    matches = list(Path("recordings").glob(f"session_{session_id}_{channel_id}_*.wav"))
    if not matches:
        return None
    return sorted(matches, key=lambda f: f.stat().st_mtime)[-1]


@app.get("/audio-mix/{session_id}")
async def serve_audio_mix(
    session_id: str,
    channels: str = Query(..., description="kommagescheiden channel_ids"),
    start_ms: int = Query(default=0),
    end_ms: int = Query(default=0),
    tijd: str = Query(default="kanaal"),
):
    """Terugluisteren met alle (gekozen) kanalen tegelijk: per kanaal dezelfde
    slice [start_ms, end_ms) uit de eigen WAV, opgeteld tot één mono-spoor.

    tijd=sessie (F3): start/end zijn SESSIEtijd. Elk kanaal levert de stukken WAV die volgens
    de tijdlijn in dat venster vallen, op hun plek; waar een kanaal niets heeft (pauze,
    ontbrekende audio, nog niet gestart) klinkt stilte. Die stilte bestaat alleen in deze
    afspeelmix, nooit in een WAV.

    Elke rol heeft een eigen WAV (eigen microfoon); één kanaal afspelen gaf stilte
    zodra die spreker zweeg (user 2026-12-06). De mix wordt alleen bij het
    afspelen gemaakt en nergens opgeslagen -- de WAV's per kanaal blijven de
    bron (CLAUDE.md: audio is authoritative). Uitlijning op stream-relatieve ms,
    dezelfde aanname als de tijdlijn en het transcript in de UI."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    ids = [c for c in (channels or "").split(",") if c]
    if not ids or any(not _CHANNEL_ID_RE.match(c) for c in ids):
        return JSONResponse({"error": "invalid channels"}, status_code=400)

    if tijd not in ("kanaal", "sessie"):
        return JSONResponse({"error": "tijd moet kanaal of sessie zijn"}, status_code=400)

    def _mix_sessie() -> tuple[bytes, int]:
        tl = _tijdlijn_of_aanname(session_id, ids)
        sr = 16000
        eind = end_ms if end_ms > 0 else (tl.get("sessie_eind_ms") or 0)
        n = max(0, int(round((eind - start_ms) * sr / 1000)))
        acc = np.zeros(n, dtype=np.int32)
        gevonden = False
        for ch in ids:
            path = _find_wav_path(session_id, ch)
            if path is None:
                continue
            gevonden = True
            with wave.open(str(path), "rb") as wf:
                if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != sr:
                    raise ValueError(f"{ch}: verwacht mono 16-bit 16 kHz WAV")
                total = wf.getnframes()
                for p in tijdlijn.sessie_interval_naar_kanaal(tl, ch, start_ms, eind):
                    k0 = max(0, min(total, int(round(p["kanaal_van_ms"] * sr / 1000))))
                    k1 = max(k0, min(total, int(round(p["kanaal_tot_ms"] * sr / 1000))))
                    o = int(round((p["sessie_van_ms"] - start_ms) * sr / 1000))
                    wf.setpos(k0)
                    stuk = np.frombuffer(wf.readframes(k1 - k0), dtype=np.int16)
                    stuk = stuk[: max(0, n - o)]
                    acc[o:o + len(stuk)] += stuk
        if not gevonden:
            raise FileNotFoundError("geen WAV gevonden voor de gekozen kanalen")
        return np.clip(acc, -32768, 32767).astype(np.int16).tobytes(), sr

    def _mix() -> tuple[bytes, int]:
        if tijd == "sessie":
            return _mix_sessie()
        tracks = []
        sample_rate = None
        for ch in ids:
            path = _find_wav_path(session_id, ch)
            if path is None:
                continue
            with wave.open(str(path), "rb") as wf:
                if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
                    raise ValueError(f"{ch}: verwacht mono 16-bit WAV")
                sr = wf.getframerate()
                if sample_rate is None:
                    sample_rate = sr
                elif sr != sample_rate:
                    raise ValueError(f"{ch}: samplerate {sr} != {sample_rate}")
                total = wf.getnframes()
                a = min(total, int(start_ms / 1000.0 * sr))
                b = min(total, int(end_ms / 1000.0 * sr)) if end_ms > 0 else total
                wf.setpos(a)
                tracks.append(np.frombuffer(wf.readframes(max(0, b - a)), dtype=np.int16))
        if not tracks:
            raise FileNotFoundError("geen WAV gevonden voor de gekozen kanalen")
        n = max(len(t) for t in tracks)
        acc = np.zeros(n, dtype=np.int32)
        for t in tracks:
            acc[: len(t)] += t
        return np.clip(acc, -32768, 32767).astype(np.int16).tobytes(), sample_rate

    try:
        raw, sample_rate = await asyncio.to_thread(_mix)
    except FileNotFoundError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    except Exception as e:
        logger.warning(f"[AUDIO MIX] error: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sample_rate)
        out.writeframes(raw)
    # Response (niet Streaming): Content-Length meteen bekend, zie serve_audio_slice().
    return Response(content=buf.getvalue(), media_type="audio/wav",
                    headers={"Content-Disposition": "inline"})


# (pad, grootte, mtime) -> spraakstukken in ms; een WAV verandert alleen tijdens opname.
_speech_regions_cache: Dict[tuple, list] = {}


def _speech_regions_ms(path: Path) -> list:
    """Spraakstukken in de AUDIO van één kanaal (Silero, chunked_vad), los van wat er
    uitgeschreven is. Drempel = die van de dekkingscontrole (0.35, gevoeliger dan de
    standaard): bij twijfel liever spraak laten horen dan overslaan."""
    from whisperlivekit.simul_whisper.chunked_vad import COVERAGE_VAD_THRESHOLD, merge_intervals, speech_intervals
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime)
    if key not in _speech_regions_cache:
        audio = _load_wav_f32(path)
        # Pauzes < 2 s blijven hoorbaar (merge_intervals), anders klinkt het gehakt.
        regions = [[int(a * 1000), int(b * 1000)]
                   for a, b in merge_intervals(speech_intervals(audio, threshold=COVERAGE_VAD_THRESHOLD))]
        _speech_regions_cache[key] = regions
        logger.info(f"[SPEECH REGIONS] {path.name}: {len(regions)} spraakstuk(ken)")
    return _speech_regions_cache[key]


@app.get("/sessions/{session_id}/speech_regions")
async def get_speech_regions(session_id: str, channels: str = Query(...), tijd: str = Query(default="kanaal")):
    """Waar in de audio van elk gekozen kanaal spraak zit, voor terugluisteren van één
    of enkele sprekers zonder hun stiltes (de speler springt naar het volgende stuk).

    Bewust op de audio en niet op het transcript: een zin die de herkenning miste,
    moet hoorbaar blijven -- juist die wil een hoormedewerker of advocaat terughoren
    (CLAUDE.md: audio is authoritative, text is derived)."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    ids = [c for c in (channels or "").split(",") if c]
    if not ids or any(not _CHANNEL_ID_RE.match(c) for c in ids):
        return JSONResponse({"error": "invalid channels"}, status_code=400)

    if tijd not in ("kanaal", "sessie"):
        return JSONResponse({"error": "tijd moet kanaal of sessie zijn"}, status_code=400)

    def _compute() -> dict:
        out = {}
        tl = _tijdlijn_of_aanname(session_id, ids) if tijd == "sessie" else None
        for ch in ids:
            path = _find_wav_path(session_id, ch)
            if path is not None:
                regions = _speech_regions_ms(path)
                if tl is not None:
                    # op sessietijd, geknipt op de naden (een onderbreking is geen spraak)
                    regions = [[int(a), int(b)] for a, b in
                               tijdlijn.kanaal_intervallen_naar_sessie(tl, ch, [tuple(r) for r in regions])]
                out[ch] = regions
        return out

    try:
        regions = await asyncio.to_thread(_compute)
    except Exception as e:
        logger.warning(f"[SPEECH REGIONS] error: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)
    return {"session_id": session_id, "regions": regions}


# ====== Correctielaag en vaststellen (whisperlivekit/corrections.py) ======
# Besluiten user 2026-12-06: correcties = aparte laag (machinetranscript nooit
# overschreven), alleen t.o.v. de audio; vaststellen = versie N (bevroren, met hashes);
# heropenen met verplichte reden; alleen de hoormedewerker (de beheerder doet geen
# gehoren); gehoorverslag vóór vaststellen = CONCEPT.

_corr_locks: Dict[str, asyncio.Lock] = {}


def _vaststelling(session_id: str) -> Dict[str, Any]:
    return dict((session_manager.get(session_id) or {}).get("vaststelling") or {})


def _is_vastgesteld(session_id: str) -> bool:
    return _vaststelling(session_id).get("status") == "vastgesteld"


def _require_perm(request: Request, perm: str, action: str, session_id: Optional[str] = None):
    """-> (user, None) of (None, 403-respons). Geweigerde pogingen komen in het logboek.
    Altijd op een RECHT controleren, nooit op een rol (auth.ROLE_PERMISSIONS)."""
    user = current_user(request)
    if auth.has_perm(user, perm):
        return user, None
    auth.audit(f"{action}_geweigerd", user, ip=_client_ip(request), session_id=session_id,
               missing_permission=perm)
    return None, JSONResponse({"error": "u heeft geen recht om dit te doen"}, status_code=403)


def _session_busy(session_id: str) -> Optional[str]:
    """Reden waarom de sessie nu niet vastgesteld/gecorrigeerd mag worden, of None."""
    if _active_ws_channels.get(session_id):
        return "er loopt nog een opname"
    if any(k[0] == session_id for k in _detached_processors):
        return "een kanaal wacht nog op herverbinding"
    lock = _refresh_locks.get(session_id)
    if lock is not None and lock.locked():
        return "Ververs loopt nog"
    return None


def _corrected_transcript(session_id: str, context_bytes: Optional[int] = None):
    """-> (merged, segmenten met correcties en contextstatus, losse conflicten) of None.

    Contextstatus (contextcontrole.annoteer): bij een vastgestelde versie alleen uit het begin van het
    contextbestand dat bij Vaststellen bestond, zodat een lopende analyse die versie niet meer verandert."""
    merged = _load_merged_transcript(session_id)
    if merged is None:
        return None
    events = corrections.load_events(session_id)
    segments, unmatched = corrections.apply_corrections(merged["segments"], events)
    if context_bytes is None:
        vs = _vaststelling(session_id)
        if vs.get("status") == "vastgesteld":
            context_bytes = int(vs.get("context_bytes") or 0)
    ctx_events = contextcontrole.lees(session_id, context_bytes)
    if ctx_events:
        talen = {ch: _resolve_channel_language(ch, session_id=session_id) for ch in merged["channels"]}
        contextcontrole.annoteer(segments, ctx_events, events, talen)
    return merged, segments, unmatched


def _correction_conflicts(segments, unmatched) -> list:
    return [s["correction"] for s in segments
            if (s.get("correction") or {}).get("status") == "conflict"] + list(unmatched)


async def _json_body(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
        return body if isinstance(body, dict) else {}
    except Exception:
        return {}


@app.get("/sessions/{session_id}/corrections")
async def list_corrections(session_id: str):
    """Alle correctiegebeurtenissen (voor de geschiedenis in de UI)."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    return {"session_id": session_id, "events": corrections.load_events(session_id)}


@app.post("/sessions/{session_id}/corrections")
async def add_correction(session_id: str, request: Request):
    """Correctie op één segment. Body: {channel_id, segment_id, expected_text, new_text,
    reason?, kind?}. kind: zie corrections.py (geen_spraak / akkoord). expected_text = de tekst die de medewerker zag: is die intussen veranderd
    (andere gebruiker, Ververs), dan 409 -- niemand overschrijft ongemerkt een ander."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    user, err = _require_perm(request, "transcript.correct", "correctie", session_id)
    if err:
        return err
    body = await _json_body(request)
    channel_id = str(body.get("channel_id") or "")
    segment_id = str(body.get("segment_id") or "")
    new_text = " ".join(str(body.get("new_text") or "").split())
    expected = " ".join(str(body.get("expected_text") or "").split())
    reason = (str(body.get("reason") or "").strip() or None)
    kind = body.get("kind") or None
    # Contextvoorstel: overnemen (één klik, alleen niet-kritiek) of zelf corrigeren vanuit het voorstel.
    ctx_id = body.get("contextvoorstel_id") or None
    besluit = body.get("besluit") or None
    if ctx_id is not None and (kind is not None or besluit not in (contextcontrole.BESLUIT_OVERGENOMEN,
                                                                   contextcontrole.BESLUIT_ZELF)):
        return JSONResponse({"error": "ongeldig besluit over een contextvoorstel"}, status_code=400)
    if kind not in (None, corrections.KIND_NO_SPEECH, corrections.KIND_AKKOORD):
        return JSONResponse({"error": "onbekende soort correctie"}, status_code=400)
    if kind == corrections.KIND_NO_SPEECH:
        new_text = ""
    if not channel_id or not segment_id or (not new_text and kind != corrections.KIND_NO_SPEECH):
        return JSONResponse({"error": "channel_id, segment_id en new_text zijn verplicht"}, status_code=400)

    lock = _corr_locks.setdefault(session_id, asyncio.Lock())
    async with lock:
        if _is_vastgesteld(session_id):
            return JSONResponse({"error": "deze sessie is vastgesteld; heropen eerst"}, status_code=409)
        busy = _session_busy(session_id)
        if busy:
            return JSONResponse({"error": f"nu niet mogelijk: {busy}"}, status_code=409)
        loaded = await asyncio.to_thread(_corrected_transcript, session_id)
        if loaded is None:
            return JSONResponse({"error": "transcript not found"}, status_code=404)
        _merged, segments, _unmatched = loaded
        seg = next((s for s in segments if s.get("id") == segment_id and s.get("channel_id") == channel_id
                    and corrections.is_text_segment(s)), None)
        if seg is None:
            return JSONResponse({"error": "segment niet gevonden (transcript intussen ververst?)"}, status_code=409)
        current = " ".join(corrections.effective_text(seg).split())
        if expected != current:
            return JSONResponse({"error": "de tekst is intussen gewijzigd; bekijk de nieuwe tekst",
                                 "current_text": current}, status_code=409)
        prev = seg.get("correction") or {}
        st = segstat.segment_status(seg)
        ctx_ref = None
        if ctx_id is not None:
            v = next((x for x in (seg.get("context") or {}).get("voorstellen") or [] if x["voorstel_id"] == ctx_id),
                     None)
            open_ = v is not None and v["status"] == contextcontrole.OPEN
            if besluit == contextcontrole.BESLUIT_OVERGENOMEN:
                # De server weigert een achterhaald voorstel, ook als de browser nog een oude weergave toont.
                if not open_:
                    return JSONResponse({"error": "dit voorstel is niet meer actueel"}, status_code=409)
                if not v.get("overneembaar"):
                    return JSONResponse({"error": "deze passage kan niet met één klik worden overgenomen; "
                                                  "luister en corrigeer zelf"}, status_code=400)
                if new_text != " ".join((v.get("overname_tekst") or "").split()):
                    return JSONResponse({"error": "de tekst komt niet overeen met het voorstel"}, status_code=409)
            if open_:
                ctx_ref = {"voorstel_id": ctx_id, "context_run_id": v["run_id"], "besluit": besluit}
                reason = reason or ("contextvoorstel overgenomen" if besluit == contextcontrole.BESLUIT_OVERGENOMEN
                                    else None)
        if kind == corrections.KIND_AKKOORD:
            # Akkoord kan op elk nog niet beoordeeld segment, ongeacht de automatische controle;
            # niet op een markering ("[geen betrouwbare tekst]" kan niet kloppen: corrigeer).
            if prev.get("status") == "toegepast" or new_text != current or st["markering"]:
                return JSONResponse({"error": "alleen een ongewijzigde, nog niet beoordeelde regel met "
                                              "herkende tekst kan akkoord krijgen"}, status_code=400)
        elif new_text == current:
            return JSONResponse({"error": "geen wijziging"}, status_code=400)
        event = corrections.append_event(session_id, {
            "type": "correction", "user": user["username"], "roles": user.get("roles"),
            "channel_id": channel_id, "start_ms": seg.get("start_ms"), "end_ms": seg.get("end_ms"),
            "segment_id": segment_id, "original_text": corrections.machine_text(seg),
            "new_text": new_text, "reason": reason, "supersedes": prev.get("event_id"), "kind": kind,
            # wat de medewerker voor zich had: de technische bevinding blijft zo herleidbaar
            "bij_beoordeling": {"run_id": (seg.get("verwerking") or {}).get("run_id"),
                                "kwaliteit": st["kwaliteit"], "kwaliteit_reden": st["kwaliteit_reden"],
                                # de automatische contextcorrectie die de medewerker zag (indien aanwezig)
                                **({"context_auto": st["context_auto"]} if st.get("context_auto") else {})},
            **({"contextvoorstel": ctx_ref} if ctx_ref else {}),
        })
    # Oud/nieuw staan bewust in het logboek: bij een correctie is dat het bewijs.
    auth.audit("correctie", user, ip=_client_ip(request), session_id=session_id, channel_id=channel_id,
               segment_id=segment_id, start_ms=seg.get("start_ms"), end_ms=seg.get("end_ms"),
               event_id=event["event_id"], old_text=current, new_text=new_text, reason=reason, kind=kind,
               contextvoorstel=ctx_ref)
    _context_na_correctie(session_id)
    return {"event": event}


def _context_na_correctie(session_id: str) -> None:
    """Alleen in modus automatisch: een correctie verandert de context van buurbeurten, dus na een stille periode
    opnieuw analyseren (alleen veranderde vragen gaan naar het model). In modus advies blijven de voorstellen
    staan tot de medewerker ze behandelt; een nieuwe analyse komt dan alleen na Ververs. Opnieuw vragen gaf daar
    andere antwoorden op dezelfde regels, waardoor goede voorstellen verdwenen (gemeten 2026-12-25)."""
    if context_taalmodel is not None and _context_inst["modus"] == contextcontrole.MODUS_AUTOMATISCH and contextcontrole.pad(session_id).exists():
        _context_aanvragen(session_id, "na_correctie", vertraging=_context_inst["herbeoordeel_na_s"])


def _verslag_verouderd(session_id: str, gegenereerd: Optional[str]) -> bool:
    """Is er na het laatst gemaakte gehoorverslag nog een correctie, beoordeling of ongedaan making geweest?"""
    if not gegenereerd:
        return False
    try:
        # correcties dragen tijden in hele seconden: in dezelfde seconde telt als 'erna' (voorzichtige kant)
        t = datetime.fromisoformat(gegenereerd.rstrip("Z")).replace(tzinfo=timezone.utc, microsecond=0)
    except ValueError:
        return False
    # in modus automatisch verandert een afgeronde contextanalyse de tekst
    auto = set()
    for e in contextcontrole.lees(session_id):
        if e.get("type") == "run_gestart" and e.get("modus") == contextcontrole.MODUS_AUTOMATISCH:
            auto.add(e["run_id"])
        elif e.get("type") == "run_klaar" and e.get("run_id") in auto:
            try:
                if datetime.fromisoformat(e["ts"]) >= t:
                    return True
            except (KeyError, ValueError):
                continue
    for e in corrections.load_events(session_id):
        if e.get("type") in ("correction", "undo") or (e.get("type") == "contextvoorstel"
                                                       and e.get("besluit") == contextcontrole.BESLUIT_TERUGGEDRAAID):
            try:
                if datetime.fromisoformat(e["ts"]) >= t:
                    return True
            except (KeyError, ValueError):
                continue
    return False


@app.post("/sessions/{session_id}/corrections/{event_id}/undo")
async def undo_correction(session_id: str, event_id: str, request: Request):
    """Maak de geldende correctie van een segment ongedaan (de vorige in de keten, of
    de machinetekst, geldt dan weer). De correctie zelf blijft in de geschiedenis."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    user, err = _require_perm(request, "transcript.correct", "correctie_ongedaan", session_id)
    if err:
        return err
    lock = _corr_locks.setdefault(session_id, asyncio.Lock())
    async with lock:
        if _is_vastgesteld(session_id):
            return JSONResponse({"error": "deze sessie is vastgesteld; heropen eerst"}, status_code=409)
        events = corrections.load_events(session_id)
        target = next((c for c in corrections.active_corrections(events) if c["event_id"] == event_id), None)
        if target is None:  # ook: een genegeerd contextvoorstel weer open zetten
            target = next((e for e in contextcontrole.besluiten(events).values() if e["event_id"] == event_id), None)
        if target is None:
            return JSONResponse({"error": "geen geldende correctie met dit id"}, status_code=409)
        event = corrections.append_event(session_id, {"type": "undo", "target": event_id,
                                                      "user": user["username"], "roles": user.get("roles")})
    auth.audit("correctie_ongedaan", user, ip=_client_ip(request), session_id=session_id,
               target=event_id, channel_id=target.get("channel_id"), start_ms=target.get("start_ms"),
               undone_text=target.get("new_text"))
    if target.get("type") == "correction":
        _context_na_correctie(session_id)
    return {"event": event}


@app.get("/sessions/{session_id}/versions")
async def get_versions(session_id: str):
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    return {"session_id": session_id, "vaststelling": _vaststelling(session_id),
            "versions": corrections.list_versions(session_id)}


@app.post("/sessions/{session_id}/vaststellen")
async def vaststellen(session_id: str, request: Request):
    """Stel het gehoor vast: versie N = bevroren kopie met SHA-256 per WAV en één
    manifest-hash. Daarna geen correcties of Ververs meer tot iemand heropent."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    user, err = _require_perm(request, "transcript.vaststellen", "vaststellen", session_id)
    if err:
        return err
    lock = _corr_locks.setdefault(session_id, asyncio.Lock())
    async with lock:
        vs = _vaststelling(session_id)
        if vs.get("status") == "vastgesteld":
            return JSONResponse({"error": f"al vastgesteld (versie {vs.get('version')})"}, status_code=409)
        busy = _session_busy(session_id)
        if busy:
            return JSONResponse({"error": f"nu niet mogelijk: {busy}"}, status_code=409)
        meta = session_manager.get(session_id) or {}
        if (meta.get("refresh") or {}).get("status") != "done":
            return JSONResponse({"error": "er is nog geen definitief transcript (Ververs niet afgerond)"},
                                status_code=409)
        verouderd = _ververs_verouderd(session_id)
        if verouderd:
            return JSONResponse({"error": verouderd}, status_code=409)
        # Contextcontrole: wat er NU in het contextbestand staat, bevriest met deze versie. Een lopende analyse
        # wordt afgebroken en kan de versie niet meer veranderen. Open contextpunten blokkeren niet.
        ctx_snap = await asyncio.to_thread(contextcontrole.momentopname, session_id)
        loaded = await asyncio.to_thread(_corrected_transcript, session_id,
                                         ctx_snap["bytes"] if ctx_snap else 0)
        if loaded is None:
            return JSONResponse({"error": "transcript not found"}, status_code=404)
        merged, segments, unmatched = loaded
        conflicts = _correction_conflicts(segments, unmatched)
        if conflicts:
            return JSONResponse({"error": f"{len(conflicts)} correctie(s) met conflict; beoordeel die eerst",
                                 "conflicts": conflicts}, status_code=409)
        wav_files, json_files = {}, {}
        for ch in merged["channels"]:
            wav = _find_wav_path(session_id, ch)
            if wav is None:
                return JSONResponse({"error": f"audio van kanaal {ch} ontbreekt"}, status_code=409)
            wav_files[ch] = wav
            if wav.with_suffix(".json").exists():
                json_files[ch] = wav.with_suffix(".json")
        version = (vs.get("version") or 0) + 1
        manifest = await asyncio.to_thread(
            corrections.build_manifest, session_id, version, user, segments, wav_files, json_files,
            (meta.get("refresh") or {}).get("models") or {}, vs.get("reopen_reason"),
            _manifest_tijdlijn(session_id, merged), _manifest_context(session_id, ctx_snap, segments))
        await asyncio.to_thread(corrections.write_manifest, manifest)
        session_manager.set_vaststelling(session_id, {
            "status": "vastgesteld", "version": version, "at": manifest["vastgesteld_at"],
            "by": manifest["vastgesteld_by"], "manifest_sha256": manifest["manifest_sha256"],
            "context_bytes": ctx_snap["bytes"] if ctx_snap else 0,
        })
        _context_onderbreek(session_id, "vastgesteld")
    auth.audit("vastgesteld", user, ip=_client_ip(request), session_id=session_id, version=version,
               manifest_sha256=manifest["manifest_sha256"],
               audio_sha256={ch: a["sha256"] for ch, a in manifest["audio"].items()},
               # vaststellen != elk segment beluisterd: de tellingen staan er apart bij
               corrections=sum(1 for s in manifest["segments"] if s.get("correction_event_id")),
               **manifest["beoordeling"])
    return {"vaststelling": _vaststelling(session_id)}


def _manifest_context(session_id: str, snap: Optional[Dict[str, Any]], segments) -> Optional[Dict[str, Any]]:
    """Contextherkomst voor het manifest: momentopname van het bestand, de runs (model, revisie, promptversie,
    instellingen) en de tellingen per status. None zonder contextanalyse."""
    if not snap:
        return None
    runs = [{k: e.get(k) for k in ("run_id", "ts", "trigger", "ververs_run_id", "module_versie", "prompt_versie",
                                   "indeling_versie", "variant", "taalmodel", "modus", "auto_versie")}
            for e in contextcontrole.lees(session_id, snap["bytes"]) if e.get("type") == "run_gestart"]
    statussen = [segstat.segment_status(s) for s in segments if corrections.is_text_segment(s)]
    return {"bestand": snap, "runs": runs, "tellingen": contextcontrole.tellingen(statussen)}


def _manifest_tijdlijn(session_id: str, merged: Dict[str, Any]) -> Dict[str, Any]:
    """Tijdlijn voor het manifest bij vaststellen: overzicht, volledige berekening, en
    momentopnames van logboek en apart bewaarde audio (zie corrections.build_manifest)."""
    tl = merged["tijdlijn"]
    apart = {}
    for ch in merged["channels"]:
        o = tijdlijn_log.bestand_opname(tijdlijn_log.apart_pad(session_id, ch))
        if o is not None:
            apart[ch] = o
    return {"overzicht": _tijdlijn_overzicht(tl), "berekening": tl,
            "logboek": tijdlijn_log.momentopname(session_id), "apart": apart}


def _controleer_manifest_tijdlijn(session_id: str, mt: Dict[str, Any]) -> Dict[str, Any]:
    """Klopt de tijdlijn van een vastgestelde versie nog? Het begin van het logboek moet
    onveranderd zijn (het groeit alleen aan), en de tijdlijn opnieuw berekend uit dat begin +
    de WAV-lengtes moet dezelfde hash geven. Apart bewaarde audio idem."""
    uit: Dict[str, Any] = {"logboek": "geen", "tijdlijn": "geen", "apart": {}}
    lb = mt.get("logboek")
    if lb:
        uit["logboek"] = tijdlijn_log.prefix_klopt(session_id, lb)
        verwacht = (mt.get("berekening") or {}).get("tijdlijn_sha256")
        if uit["logboek"] == "ok" and verwacht:
            regels, waarsch = tijdlijn_log.lees(session_id, max_bytes=lb["bytes"])
            kanalen = sorted({r["ch"] for r in regels if r.get("ch")})
            wav = {ch: _wav_samples(_find_wav_path(session_id, ch)) for ch in kanalen}
            uit["tijdlijn"] = "ok" if tijdlijn.bereken(regels, wav, waarsch)["tijdlijn_sha256"] == verwacht \
                else "GEWIJZIGD"
        elif verwacht:
            uit["tijdlijn"] = "niet te controleren"
    for ch, o in (mt.get("apart") or {}).items():
        uit["apart"][ch] = tijdlijn_log.bestand_prefix_klopt(tijdlijn_log.apart_pad(session_id, ch), o)
    uit["ok"] = uit["logboek"] in ("ok", "geen") and uit["tijdlijn"] in ("ok", "geen") \
        and all(v == "ok" for v in uit["apart"].values())
    return uit


@app.post("/sessions/{session_id}/heropenen")
async def heropenen(session_id: str, request: Request):
    """Heropen een vastgesteld gehoor (reden verplicht). De vastgestelde versie blijft
    bewaard; de volgende vaststelling wordt versie N+1."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    user, err = _require_perm(request, "transcript.vaststellen", "heropenen", session_id)
    if err:
        return err
    reason = " ".join(str((await _json_body(request)).get("reason") or "").split())
    if len(reason) < 3:
        return JSONResponse({"error": "een reden is verplicht"}, status_code=400)
    lock = _corr_locks.setdefault(session_id, asyncio.Lock())
    async with lock:
        vs = _vaststelling(session_id)
        if vs.get("status") != "vastgesteld":
            return JSONResponse({"error": "deze sessie is niet vastgesteld"}, status_code=409)
        vs.update({"status": "heropend", "reopened_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
                   "reopened_by": {k: user.get(k) for k in ("username", "roles", "full_name")},
                   "reopen_reason": reason})
        session_manager.set_vaststelling(session_id, vs)
    auth.audit("heropend", user, ip=_client_ip(request), session_id=session_id,
               version=vs.get("version"), reason=reason)
    return {"vaststelling": vs}


@app.get("/sessions/{session_id}/verify")
async def verify_session(session_id: str, request: Request, version: Optional[int] = Query(default=None)):
    """Integriteitscontrole van een vastgestelde versie: manifest-hash + WAV's bit voor bit."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    version = version or _vaststelling(session_id).get("version")
    if not version or not corrections.version_path(session_id, version).exists():
        return JSONResponse({"error": "geen vastgestelde versie"}, status_code=404)
    result = await asyncio.to_thread(corrections.verify_version, session_id, version,
                                     lambda ch: _find_wav_path(session_id, ch),
                                     lambda mt: _controleer_manifest_tijdlijn(session_id, mt),
                                     lambda b: contextcontrole.momentopname_klopt(session_id, b))
    # Kruiscontrole met het logboek: bij vaststellen is de manifest-hash in het (hash-
    # geketende) logboek gezet. Wie het versiebestand vervalst en de hash erin opnieuw
    # berekent, valt hier door de mand -- tenzij ook de hele logboekketen herschreven is
    # (dat laat --verify / audit_chain_ok zien; externe verankering = later).
    entries = await asyncio.to_thread(auth.find_audit_entries, "vastgesteld",
                                      session_id=session_id, version=version)
    n_lines, chain_problems = await asyncio.to_thread(auth.verify_audit)
    logged = entries[-1].get("manifest_sha256") if entries else None
    result["audit_entry_found"] = bool(entries)
    result["audit_hash_ok"] = bool(logged) and logged == result.get("manifest_sha256")
    result["audit_chain_ok"] = not chain_problems
    result["ok"] = result["ok"] and result["audit_hash_ok"] and result["audit_chain_ok"]
    auth.audit("integriteit_gecontroleerd", current_user(request), ip=_client_ip(request),
               session_id=session_id, version=version, ok=result["ok"])
    return result


# ====== Contextcontrole (whisperlivekit/contextcontrole.py) ======
# Optioneel. Start vanzelf na elke geslaagde Ververs (na Stop en handmatig), op de achtergrond; de medewerker
# hoeft nergens op te wachten en niets af te handelen. Eén werker per server; opname, live-transcriptie en
# Ververs gaan altijd voor (de werker stelt dan geen nieuwe vragen). Beslissingen staan in de correctielaag.

context_taalmodel = None  # taalmodel.Taalmodel | None: None = module uit (de applicatie werkt precies als zonder)
_context_inst: Dict[str, Any] = {"max_parallel": 4, "pauzeren": True, "herbeoordeel_na_s": 120.0, "modus": "advies",
                                 "opnieuw_na_s": [300.0, 900.0, 3600.0]}
_context_configfout: Optional[str] = None
_context_wachtrij: Optional[asyncio.Queue] = None
_context_in_wachtrij: set = set()
_context_lopend: Dict[str, str] = {}      # session_id -> run_id
_context_stoppen: Dict[str, str] = {}     # session_id -> reden om de lopende run af te breken
_context_herhaal: Dict[str, str] = {}     # session_id -> trigger: na de lopende run opnieuw
_context_timers: Dict[str, asyncio.Task] = {}
_context_pogingen: Dict[str, int] = {}
_context_werker_taak: Optional[asyncio.Task] = None
_CONTEXT_VERVERS_TRIGGERS = ("manual", "auto_after_stop")


def _context_config(a: Any) -> Dict[str, Any]:
    """Instellingen van deze klantomgeving: bestand (--context-config) + losse opties. Nooit uit de UI."""
    cfg: Dict[str, Any] = {}
    if getattr(a, "context_config", None):
        cfg = json.loads(Path(a.context_config).read_text(encoding="utf-8"))
    if getattr(a, "context_llm_url", None):
        cfg.update(provider=cfg.get("provider") or "lokaal", endpoint=a.context_llm_url)
    for opt, sleutel in (("context_llm_model", "model"), ("context_llm_profiel", "profiel"),
                         ("context_llm_sleutel_env", "sleutel_env"), ("context_max_parallel", "max_parallel")):
        if getattr(a, opt, None):
            cfg[sleutel] = getattr(a, opt)
    if getattr(a, "context_intern_netwerk", None):
        cfg["intern_netwerk"] = [x.strip() for x in a.context_intern_netwerk.split(",") if x.strip()]
    if getattr(a, "context_extern_toegestaan", False):
        cfg["extern_toegestaan"] = True
    if getattr(a, "context_niet_pauzeren", False):
        cfg["pauzeren"] = False
    if getattr(a, "context_modus", None):
        cfg["modus"] = a.context_modus
    if cfg.get("endpoint") and not cfg.get("profiel") and not cfg.get("model"):
        cfg["profiel"] = "gemma-4-31b-nadenken"
    return cfg


def _context_configureer(a: Any) -> None:
    global context_taalmodel, _context_configfout
    try:
        cfg = _context_config(a)
        modus = cfg.pop("modus", None) or contextcontrole.MODUS_ADVIES
        if modus not in contextcontrole.MODI:
            raise ValueError(f"onbekende modus {modus!r} (uit, advies of automatisch)")
        if modus == contextcontrole.MODUS_UIT:
            logger.info("[CONTEXT] modus uit: contextcontrole uit.")
            context_taalmodel = None
            return
        tm = taalmodel_pkg.bouw(cfg)
    except Exception as e:  # noqa: BLE001 -- verkeerde instelling: module uit, de rest draait gewoon door
        context_taalmodel, _context_configfout = None, f"{type(e).__name__}: {e}"
        logger.warning(f"[CONTEXT] niet beschikbaar: {_context_configfout}")
        return
    if tm is None:
        logger.info("[CONTEXT] geen taalmodel ingesteld: contextcontrole uit.")
        return
    profiel = tm.inst.instellingen
    _context_inst["max_parallel"] = int(cfg.get("max_parallel") or profiel.get("max_parallel") or 4)
    _context_inst["pauzeren"] = cfg.get("pauzeren", True) is not False
    _context_inst["modus"] = modus
    context_taalmodel = tm
    logger.info(f"[CONTEXT] aan, modus {modus}: {tm.herkomst()}")
    if modus == contextcontrole.MODUS_AUTOMATISCH:
        logger.warning("[CONTEXT] modus automatisch: contextvoorstellen worden automatisch toegepast "
                       "(alleen voor beoordeling in een testomgeving, tot validatie volgens ADR-003)")


def _context_herstel() -> None:
    """Na een herstart: open runs afsluiten (afgebroken: herstart) en die sessies opnieuw in de wachtrij."""
    for p in Path("recordings").glob("session_*.context.jsonl"):
        sid = p.name[len("session_"):-len(".context.jsonl")]
        if not _SESSION_ID_RE.match(sid):
            continue
        open_ = contextcontrole.open_runs(sid)
        for rid in open_:
            contextcontrole.schrijf(sid, {"type": "run_afgebroken", "run_id": rid, "reden": "herstart"})
        if open_:
            _context_aanvragen(sid, "herstart")


def _context_pauze() -> bool:
    """Opname, live-transcriptie en Ververs gaan voor: dan geen nieuwe vragen aan het taalmodel."""
    if not _context_inst.get("pauzeren", True):
        return False
    return (any(_active_ws_channels.values()) or bool(_detached_processors)
            or any(lock.locked() for lock in list(_refresh_locks.values())))


def _context_werker_starten() -> None:
    global _context_wachtrij, _context_werker_taak
    if _context_werker_taak is None or _context_werker_taak.done():
        _context_wachtrij = asyncio.Queue()
        for sid in list(_context_in_wachtrij):
            _context_wachtrij.put_nowait((sid, "herstart"))
        _context_werker_taak = asyncio.get_running_loop().create_task(_context_werker())


def _context_aanvragen(session_id: str, trigger: str, vertraging: float = 0.0) -> None:
    """Zet een sessie in de wachtrij (zonder dubbel werk). Moet in de event-loop aangeroepen worden."""
    if context_taalmodel is None or _is_vastgesteld(session_id):
        return
    _context_werker_starten()
    if vertraging > 0:
        oud = _context_timers.pop(session_id, None)
        if oud is not None:
            oud.cancel()

        async def _later():
            await asyncio.sleep(vertraging)
            _context_timers.pop(session_id, None)
            _context_aanvragen(session_id, trigger)
        _context_timers[session_id] = asyncio.get_running_loop().create_task(_later())
        return
    if session_id in _context_lopend:
        _context_herhaal[session_id] = trigger
        if trigger in _CONTEXT_VERVERS_TRIGGERS:
            _context_stoppen[session_id] = "nieuwe_ververs"
        return
    if session_id in _context_in_wachtrij:
        return
    _context_in_wachtrij.add(session_id)
    _context_wachtrij.put_nowait((session_id, trigger))


def _context_onderbreek(session_id: str, reden: str) -> None:
    """Lopende run afbreken; bij verwijderen ook uit de wachtrij en geen herhaling."""
    if session_id in _context_lopend:
        _context_stoppen[session_id] = reden
    if reden == "verwijderd":
        _context_in_wachtrij.discard(session_id)
        _context_herhaal.pop(session_id, None)
        _context_pogingen.pop(session_id, None)
        t = _context_timers.pop(session_id, None)
        if t is not None:
            t.cancel()


def _context_stopreden(session_id: str) -> Optional[str]:
    if session_id in _context_stoppen:
        return _context_stoppen[session_id]
    if context_taalmodel is None:
        return "uitgezet"
    if _is_vastgesteld(session_id):
        return "vastgesteld"
    return None


async def _context_werker() -> None:
    while True:
        session_id, trigger = await _context_wachtrij.get()
        if session_id not in _context_in_wachtrij:
            continue  # intussen verwijderd
        _context_lopend[session_id] = "voorbereiden"  # vanaf nu 'bezig' (geen gat tussen wachtrij en run)
        _context_in_wachtrij.discard(session_id)
        try:
            await _context_run(session_id, trigger)
        except Exception as e:  # noqa: BLE001 -- de werker mag nooit stoppen
            logger.exception(f"[CONTEXT] session={session_id} fout: {type(e).__name__}")
        finally:
            _context_lopend.pop(session_id, None)
        if session_id in _context_herhaal:
            _context_aanvragen(session_id, _context_herhaal.pop(session_id))


async def _context_run(session_id: str, trigger: str) -> None:
    tm = context_taalmodel
    if tm is None or _is_vastgesteld(session_id):
        return
    # Ververs van deze sessie bezig: wachten tot het definitieve transcript er is
    while (_refresh_locks.get(session_id) is not None and _refresh_locks[session_id].locked()):
        await asyncio.sleep(1.0)
    if _tolk_niet_definitief(session_id) or not session_files.session_files(session_id):
        return  # geen (actueel) definitief transcript: de volgende Ververs vraagt opnieuw aan
    loaded = await asyncio.to_thread(_corrected_transcript, session_id)
    if loaded is None:
        return
    merged, segments, _unmatched = loaded
    talen = {ch: _resolve_channel_language(ch, session_id=session_id) for ch in merged["channels"]}
    ververs_run_id = ((session_manager.get(session_id) or {}).get("refresh") or {}).get("run_id")
    run_id = "c" + uuid.uuid4().hex[:11]
    _context_stoppen.pop(session_id, None)
    _context_lopend[session_id] = run_id
    auth.audit("context_gestart", None, session_id=session_id, run_id=run_id, trigger=trigger,
               **{k: v for k, v in tm.herkomst().items() if k in ("provider", "verwerkingswijze", "extern", "model")})
    try:
        eind = await asyncio.to_thread(
            contextcontrole.voer_uit, session_id, segments, talen, tm, trigger, ververs_run_id,
            merged["tijdlijn"].get("tijdlijn_sha256"), run_id, lambda: _context_stopreden(session_id),
            _context_pauze, _context_inst["max_parallel"], None, _context_inst["modus"])
    finally:
        _context_stoppen.pop(session_id, None)
    soort = {"run_klaar": "context_klaar", "run_mislukt": "context_mislukt"}.get(eind["type"], "context_afgebroken")
    auth.audit(soort, None, session_id=session_id, run_id=run_id, reden=eind.get("reden"), fout=eind.get("fout"),
               duur_s=eind.get("duur_s"), beoordeeld=eind.get("beoordeeld"), mislukt=eind.get("mislukt"),
               hergebruikt=eind.get("hergebruikt"), voorstellen=eind.get("voorstellen"), getoond=eind.get("getoond"))
    logger.info(f"[CONTEXT] session={session_id} {eind['type']} ({eind.get('duur_s')} s, "
                f"{eind.get('beoordeeld')} beoordeeld, {eind.get('mislukt')} mislukt)")
    if eind.get("reden") == "verwijderd":
        _context_herhaal.pop(session_id, None)
        return
    if session_id in _context_herhaal:
        return  # de werker zet hem opnieuw in de wachtrij
    if eind["type"] == "run_mislukt":
        n = _context_pogingen.get(session_id, 0)
        wachten = _context_inst["opnieuw_na_s"]
        if n < len(wachten):  # daarna pas weer bij de volgende Ververs
            _context_pogingen[session_id] = n + 1
            _context_aanvragen(session_id, "opnieuw_na_fout", vertraging=wachten[n])
    else:
        _context_pogingen.pop(session_id, None)


@app.get("/sessions/{session_id}/context")
async def context_stand(session_id: str):
    """Voortgang van de contextcontrole (alleen lezen; starten gebeurt nooit vanuit de client)."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    st = await asyncio.to_thread(contextcontrole.stand, session_id)
    st["aan"] = context_taalmodel is not None
    st["modus_omgeving"] = _context_inst["modus"] if context_taalmodel is not None else contextcontrole.MODUS_UIT
    if session_id in _context_lopend:
        if _context_lopend[session_id] != st.get("run_id"):
            # de nieuwe run heeft nog niets geschreven: nooit de cijfers van de vorige laten zien
            for k in ("beoordeeld", "totaal", "voorstellen", "nog_ongeveer_s", "trigger"):
                st.pop(k, None)
        st["status"] = "bezig"
        st["gepauzeerd"] = _context_pauze()
    elif session_id in _context_in_wachtrij:
        for k in ("beoordeeld", "totaal", "voorstellen", "nog_ongeveer_s", "trigger"):
            st.pop(k, None)
        st["status"] = "wachtrij"
        st["gepauzeerd"] = _context_pauze()
    elif session_id in _context_timers:
        st["opnieuw_gepland"] = True  # na een fout, of na een correctie (dan is de vorige uitkomst nog 'klaar')
    if not st["aan"] and st.get("status") in ("geen", None):
        st["status"] = "uit"
    return st


@app.post("/sessions/{session_id}/context/{voorstel_id}/negeren")
async def context_negeren(session_id: str, voorstel_id: str, request: Request):
    """Negeren: sluit alleen het contextpunt. Geen akkoord op de tekst; een technisch aandachtspunt blijft open.
    Ongedaan maken via /corrections/{event_id}/undo."""
    if not _SESSION_ID_RE.match(session_id) or not re.fullmatch(r"cv_[0-9a-f]{12}", voorstel_id):
        return JSONResponse({"error": "ongeldig verzoek"}, status_code=400)
    user, err = _require_perm(request, "transcript.correct", "contextvoorstel", session_id)
    if err:
        return err
    lock = _corr_locks.setdefault(session_id, asyncio.Lock())
    async with lock:
        if _is_vastgesteld(session_id):
            return JSONResponse({"error": "deze sessie is vastgesteld; heropen eerst"}, status_code=409)
        loaded = await asyncio.to_thread(_corrected_transcript, session_id)
        if loaded is None:
            return JSONResponse({"error": "transcript not found"}, status_code=404)
        seg, v = contextcontrole.zoek_voorstel(loaded[1], voorstel_id)
        if v is None or v["status"] != contextcontrole.OPEN:
            return JSONResponse({"error": "dit voorstel is niet meer actueel"}, status_code=409)
        event = corrections.append_event(session_id, {
            "type": "contextvoorstel", "besluit": contextcontrole.BESLUIT_GENEGEERD, "voorstel_id": voorstel_id,
            "context_run_id": v["run_id"], "user": user["username"], "roles": user.get("roles"),
            "channel_id": seg.get("channel_id"), "segment_id": seg.get("id"), "start_ms": seg.get("start_ms"),
            "end_ms": seg.get("end_ms"), "original_text": corrections.machine_text(seg)})
    auth.audit("contextvoorstel_genegeerd", user, ip=_client_ip(request), session_id=session_id,
               voorstel_id=voorstel_id, channel_id=seg.get("channel_id"), segment_id=seg.get("id"),
               categorie=v.get("categorie"), event_id=event["event_id"])
    return {"event": event}


@app.post("/sessions/{session_id}/context/{voorstel_id}/terugdraaien")
async def context_terugdraaien(session_id: str, voorstel_id: str, request: Request):
    """Een automatische contextcorrectie terugdraaien: de herkende tekst geldt weer en op deze regel wordt niets
    meer automatisch aangepast. Een menselijk besluit, maar geen akkoord op de tekst (geen vinkje).
    Body: {expected_text}: de tekst die de medewerker zag (409 als die intussen veranderde).
    Ongedaan maken via /corrections/{event_id}/undo."""
    if not _SESSION_ID_RE.match(session_id) or not re.fullmatch(r"cv_[0-9a-f]{12}", voorstel_id):
        return JSONResponse({"error": "ongeldig verzoek"}, status_code=400)
    user, err = _require_perm(request, "transcript.correct", "contextcorrectie_teruggedraaid", session_id)
    if err:
        return err
    body = await _json_body(request)
    lock = _corr_locks.setdefault(session_id, asyncio.Lock())
    async with lock:
        if _is_vastgesteld(session_id):
            return JSONResponse({"error": "deze sessie is vastgesteld; heropen eerst"}, status_code=409)
        loaded = await asyncio.to_thread(_corrected_transcript, session_id)
        if loaded is None:
            return JSONResponse({"error": "transcript not found"}, status_code=404)
        seg, v = contextcontrole.zoek_voorstel(loaded[1], voorstel_id)
        if v is None or v["status"] != contextcontrole.AUTOMATISCH:
            return JSONResponse({"error": "deze automatische aanpassing is niet meer actueel"}, status_code=409)
        st = segstat.segment_status(seg)
        if "expected_text" in body and " ".join(str(body["expected_text"]).split()) != " ".join(st["tekst"].split()):
            return JSONResponse({"error": "de tekst is intussen gewijzigd; bekijk de nieuwe tekst",
                                 "current_text": st["tekst"]}, status_code=409)
        event = corrections.append_event(session_id, {
            "type": "contextvoorstel", "besluit": contextcontrole.BESLUIT_TERUGGEDRAAID, "voorstel_id": voorstel_id,
            "context_run_id": v["run_id"], "user": user["username"], "roles": user.get("roles"),
            "channel_id": seg.get("channel_id"), "segment_id": seg.get("id"), "start_ms": seg.get("start_ms"),
            "end_ms": seg.get("end_ms"), "original_text": corrections.machine_text(seg),
            # wat er automatisch stond (voor het praktijkrapport en de herleidbaarheid)
            "context_auto": st["context_auto"]})
    auth.audit("contextcorrectie_teruggedraaid", user, ip=_client_ip(request), session_id=session_id,
               voorstel_id=voorstel_id, channel_id=seg.get("channel_id"), segment_id=seg.get("id"),
               categorie=v.get("categorie"), event_id=event["event_id"])
    return {"event": event}


@app.get("/sessions/{session_id}/context/rapport")
async def context_rapport(session_id: str):
    """Praktijkrapport automatische contextcorrectie (ADR-003): gebruikersgedrag en, apart, alleen wat een mens
    heeft beoordeeld. Alleen tellingen, geen tekst."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    loaded = await asyncio.to_thread(_corrected_transcript, session_id)
    if loaded is None:
        return JSONResponse({"error": "transcript not found"}, status_code=404)
    statussen = [segstat.segment_status(x) for x in loaded[1] if corrections.is_text_segment(x)]
    r = contextcontrole.praktijkrapport(statussen, corrections.load_events(session_id))
    st = contextcontrole.stand(session_id)
    return {"session_id": session_id, "modus": st.get("modus"), "run_id": st.get("run_id"),
            "taalmodel": st.get("taalmodel"), **r}


# ====== Vertaalvergelijking (intern: tolkcontrole, whisperlivekit/tolkcontrole.py) ======
# Op verzoek van de medewerker (Pauze of na Stop), op het definitieve transcript (na Ververs),
# met de correctielaag erbij. Het model stelt voor; de signaleringen staan bij de tolkbeurt met
# beide audiofragmenten (ADR-001 regel 7).

_tolk_taken: Dict[str, tuple] = {}  # session_id -> (asyncio.Task, run_id)


def _tolk_lopend(session_id: str) -> Optional[str]:
    entry = _tolk_taken.get(session_id)
    return entry[1] if entry and not entry[0].done() else None


def _ververs_verouderd(session_id: str) -> Optional[str]:
    """Is het definitieve transcript gemaakt met andere naden dan de tijdlijn nu geeft? Dan
    kan Ververs over een (inmiddels bekende) onderbreking heen gedecodeerd hebben, of juist
    geknipt waar dat niet meer hoeft: verouderd, opnieuw Ververs."""
    rf = (session_manager.get(session_id) or {}).get("refresh") or {}
    models = rf.get("models") or {}
    for ch, prov in models.items():
        if not isinstance(prov, dict) or "naden_ms" not in prov:
            continue  # van vóór de tijdlijn
        nu = [round(x, 3) for x in _tijdlijn_naden_ms(session_id, ch)
              if 0 < x < _wav_samples(_find_wav_path(session_id, ch)) / 16.0]
        if [round(x, 0) for x in nu] != [round(x, 0) for x in prov["naden_ms"]]:
            return f"de tijdlijn van kanaal {ch} is veranderd sinds het definitieve transcript: opnieuw Ververs"
    return None


def _tolk_niet_definitief(session_id: str) -> Optional[str]:
    """Reden waarom het transcript nu NIET het definitieve is, of None. Alleen de batch-
    herbouw (Ververs) is citeerbaar; tekst die daarna nog bijkwam (opname hervat) niet."""
    lock = _refresh_locks.get(session_id)
    if lock is not None and lock.locked():
        return "Ververs loopt nog"
    rf = (session_manager.get(session_id) or {}).get("refresh") or {}
    if rf.get("status") != "done" or not rf.get("finished_at"):
        return "er is nog geen definitief transcript: eerst Ververs"
    verouderd = _ververs_verouderd(session_id)
    if verouderd:
        return verouderd
    klaar = datetime.fromisoformat(rf["finished_at"].rstrip("Z")).replace(tzinfo=timezone.utc).timestamp()
    for json_path in Path("recordings").glob(f"session_{session_id}_*.json"):
        parsed = _parse_session_wav_name(json_path.stem)
        if parsed and parsed[0] == session_id and json_path.stat().st_mtime > klaar + 2:
            return "er is na Ververs nieuwe tekst bijgekomen: eerst opnieuw Ververs"
    return None


def _tolk_bron(session_id: str):
    """-> (segmenten, taal per kanaal, tijdlijnhash) zoals ze nu gelden, met correcties en
    hun plek op sessietijd (met onzekerheid); of None."""
    loaded = _corrected_transcript(session_id)
    if loaded is None:
        return None
    merged, segments, _unmatched = loaded
    # Generieke AI-invoer: effectieve tekst + kwaliteits- en beoordelingsstatus per segment,
    # nooit de ruwe batchtekst (segment_status.ai_invoer).
    segs = segstat.ai_invoer(segments)
    return (segs, {ch: _resolve_channel_language(ch, session_id=session_id) for ch in merged["channels"]},
            merged["tijdlijn"].get("tijdlijn_sha256"))


def _tolk_huidig(session_id: str) -> Optional[tolkcontrole.Huidig]:
    """Waartegen opgeslagen vergelijkingen worden afgezet; None zonder vergelijking."""
    if not tolkcontrole.pad(session_id).exists():
        return None
    return tolkcontrole.Huidig(*(_tolk_bron(session_id) or ([], {}, None)))


@app.post("/sessions/{session_id}/tolkcontrole")
async def tolkcontrole_starten(session_id: str, request: Request):
    """Start een tolkcontrole op de achtergrond; de client pollt GET .../tolkcontrole."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    user, err = _require_perm(request, "tolkcontrole.uitvoeren", "tolkcontrole", session_id)
    if err:
        return err
    if tolk_llm is None:
        return JSONResponse({"error": "er is geen taalmodel ingesteld voor de tolkcontrole"}, status_code=503)
    if _tolk_lopend(session_id):
        return JSONResponse({"status": "bezig"}, status_code=409)
    reden = _tolk_niet_definitief(session_id)
    if reden:
        return JSONResponse({"error": reden}, status_code=409)
    bron = await asyncio.to_thread(_tolk_bron, session_id)
    if bron is None:
        return JSONResponse({"error": "transcript not found"}, status_code=404)
    segs, talen, tl_hash = bron
    # Opnieuw: tijdens het laden kan er een gestart zijn, Ververs begonnen of de sessie verwijderd.
    if _tolk_lopend(session_id):
        return JSONResponse({"status": "bezig"}, status_code=409)
    reden = _tolk_niet_definitief(session_id)
    if reden:
        return JSONResponse({"error": reden}, status_code=409)
    run_id = uuid.uuid4().hex[:12]
    llm, ip = tolk_llm, _client_ip(request)
    auth.audit("tolkcontrole_gestart", user, ip=ip, session_id=session_id, run_id=run_id, **llm.beschrijving())

    async def _uitvoeren():
        uit = await asyncio.to_thread(tolkcontrole.voer_uit, session_id, segs, talen, llm,
                                      (user or {}).get("username"), run_id, tl_hash)
        ok = uit["type"] == "run_klaar"
        auth.audit("tolkcontrole_klaar" if ok else "tolkcontrole_mislukt", user, ip=ip, session_id=session_id,
                   run_id=run_id, duur_s=uit.get("duur_s"), model_antwoordde=uit.get("model_antwoordde"),
                   meldingen=len(uit.get("meldingen") or []) if ok else None, fout=uit.get("fout"))

    _tolk_taken[session_id] = (asyncio.create_task(_uitvoeren()), run_id)
    return {"status": "bezig", "run_id": run_id}


@app.get("/sessions/{session_id}/tolkcontrole")
async def tolkcontrole_bekijken(session_id: str, request: Request):
    """De laatste vergelijking met haar signaleringen (en herkomst), en of zij nog geldt voor
    de huidige tekst. Alleen lezen: start nooit een nieuwe vergelijking."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    _user, err = _require_perm(request, "tolkcontrole.inzien", "tolkcontrole_inzien", session_id)
    if err:
        return err
    lopend = _tolk_lopend(session_id)
    st = await asyncio.to_thread(lambda: tolkcontrole.stand(session_id, bool(lopend), _tolk_huidig(session_id)))
    if lopend and st.get("run_id") != lopend:
        st = {"status": "bezig", "run_id": lopend}
    st["beschikbaar"] = tolk_llm is not None
    st["kan_starten"] = _tolk_niet_definitief(session_id)  # None = kan; anders de reden
    return st


@app.get("/sessions/{session_id}/tolkcontrole/historie")
async def tolkcontrole_historie(session_id: str, request: Request):
    """Alle vergelijkingen, nieuwste eerst, ook verouderde. Alleen lezen."""
    if not _SESSION_ID_RE.match(session_id):
        return JSONResponse({"error": "invalid session_id"}, status_code=400)
    _user, err = _require_perm(request, "tolkcontrole.inzien", "tolkcontrole_inzien", session_id)
    if err:
        return err
    lopend = bool(_tolk_lopend(session_id))
    return {"vergelijkingen": await asyncio.to_thread(
        lambda: tolkcontrole.vergelijkingen(session_id, lopend, _tolk_huidig(session_id)))}


@app.get("/sessions/{session_id}/gehoorverslag")
async def generate_gehoorverslag(session_id: str, request: Request):
    """Genereer het gehoorverslag-export (v1) als .docx-download: een
    letterlijke, chronologische, sprekergelabelde weergave, geen structuur
    of classificatie -- de hoormedewerker plakt dit zelf in het door INDiGO
    gegenereerde "Rapport nader gehoor" en werkt het verder af (zie
    features/gehoorverslag-automatisering.md in de projectrepo).

    Bouwt op dezelfde gemergde, chronologische transcript-data als
    GET /sessions/{id}/transcript?channel_id=all (_load_merged_transcript())
    -- geen aparte databron, dus nooit inconsistent met wat in de UI te zien
    is. Werkt op wat er nu ligt, incrementeel of net ververst -- de
    medewerker kiest zelf wanneer te exporteren."""
    vs = _vaststelling(session_id)
    user = current_user(request)
    if not (auth.has_perm(user, "report.export")
            or (auth.has_perm(user, "report.export_vastgesteld") and vs.get("status") == "vastgesteld")):
        auth.audit("gehoorverslag_geweigerd", user, ip=_client_ip(request), session_id=session_id)
        return JSONResponse({"error": "u heeft geen recht om dit verslag te exporteren"}, status_code=403)
    loaded = await asyncio.to_thread(_corrected_transcript, session_id)
    if loaded is None:
        return JSONResponse({"error": "transcript not found"}, status_code=404)
    merged, segments, _unmatched = loaded
    events = corrections.load_events(session_id)
    by_event = {e["event_id"]: e for e in events if e.get("type") == "correction"}

    if vs.get("status") == "vastgesteld":
        # Uit de BEVROREN versie, niet uit de huidige bestanden: wat vastgesteld is, is
        # wat er in het verslag staat (ook als er later iets met de bestanden gebeurt).
        manifest = json.loads(corrections.version_path(session_id, vs["version"]).read_text(encoding="utf-8"))
        report_segments = [{"channel_id": f["channel_id"], "start_ms": f["start_ms"], "end_ms": f["end_ms"],
                            **{k: f[k] for k in ("sessie_start_ms", "sessie_end_ms", "tijd_onzekerheid_ms",
                                                 "tijd_bron", "tijd_onbekend") if k in f},
                            "text_final": f["text"], "corrected": bool(f.get("correction_event_id")),
                            "correction_event_id": f.get("correction_event_id"), "machine_text": f["machine_text"],
                            "kind": f.get("correction_kind"), "aandachtspunt": bool(f.get("aandachtspunt")),
                            "context_auto": f.get("context_auto")}
                           for f in manifest["segments"]]
        tijdlijn_ov = (manifest.get("tijdlijn") or {}).get("overzicht")
        by = vs.get("by") or {}
        status_line = (f"Vastgestelde versie {vs['version']} -- {vs.get('at')} door "
                       f"{by.get('full_name') or by.get('username')}. Manifest-hash (SHA-256): "
                       f"{vs.get('manifest_sha256')}")
    else:
        report_segments = []
        for sg in segments:
            if not corrections.is_text_segment(sg):
                continue
            corr = sg.get("correction") or {}
            applied = corr.get("status") == "toegepast"
            st = segstat.segment_status(sg)
            report_segments.append({"channel_id": sg.get("channel_id"), "start_ms": sg.get("start_ms"),
                                    "end_ms": sg.get("end_ms"), "text_final": st["tekst"],
                                    **{k: sg.get(k) for k in ("sessie_start_ms", "sessie_end_ms",
                                                              "tijd_onzekerheid_ms", "tijd_bron", "tijd_onbekend")},
                                    "corrected": applied, "machine_text": corrections.machine_text(sg),
                                    "correction_event_id": corr.get("event_id") if applied else None,
                                    "kind": corr.get("kind") if applied else None,
                                    "aandachtspunt": st["aandachtspunt"], "context_auto": st.get("context_auto")})
        status_line = ("CONCEPT -- heropend na versie {v}, nog niet opnieuw vastgesteld".format(v=vs.get("version"))
                       if vs.get("status") == "heropend" else "CONCEPT -- nog niet vastgesteld")
        tijdlijn_ov = _tijdlijn_overzicht(merged["tijdlijn"])
    correction_rows = []
    for rs in report_segments:
        if rs.get("corrected"):
            ev = by_event.get(rs.get("correction_event_id")) or {}
            correction_rows.append({"start_ms": rs["start_ms"], "channel_id": rs["channel_id"],
                                    "old": rs["machine_text"],
                                    "new": {corrections.KIND_NO_SPEECH: "[geen spraak]",
                                            corrections.KIND_AKKOORD: "[beluisterd, akkoord]"}.get(
                                                rs.get("kind"), rs["text_final"]),
                                    "user": ev.get("user"), "ts": ev.get("ts"), "reason": ev.get("reason")})

    # automatische contextcorrecties (geen menselijke correcties): per wijziging, voor de eigen bijlage
    context_auto_rows = [{"start_ms": rs["start_ms"], "channel_id": rs["channel_id"], "herkend": w.get("herkend"),
                          "aangepast": w.get("aangepast")}
                         for rs in report_segments if rs.get("context_auto") and not rs.get("corrected")
                         for w in rs["context_auto"].get("wijzigingen") or []]
    session_meta = {
        "context_auto": context_auto_rows,
        "date": merged.get("date"),
        "languages": {ch: _resolve_channel_language(ch, session_id=session_id) for ch in merged["channels"]},
        "status_line": status_line,
        "is_concept": vs.get("status") != "vastgesteld",
        "corrections": correction_rows,
        "aandachtspunten_open": sum(1 for rs in report_segments if rs.get("aandachtspunt")),
        "akkoord": sum(1 for rs in report_segments if rs.get("corrected") and rs.get("kind") == corrections.KIND_AKKOORD),
        # kloktijd + verstreken sessietijd, pauzes en onderbrekingen (F3)
        "tijdlijn": tijdlijn_ov,
    }

    try:
        document = build_gehoorverslag_docx(session_id, report_segments, session_meta)
        buf = io.BytesIO()
        document.save(buf)
        buf.seek(0)
    except Exception as e:
        logger.warning(f"[GEHOORVERSLAG] session={session_id} generatie mislukt: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)

    # Feitelijke tijdstempel voor de startpagina ("Nog geen gehoorverslag" vs.
    # "Eerder gegenereerd") -- geen afhandel-status, zie SessionManager-docstring.
    session_manager.mark_gehoorverslag_generated(session_id)

    auth.audit("gehoorverslag_geexporteerd", current_user(request), ip=_client_ip(request),
               session_id=session_id, status=vs.get("status") or "concept", version=vs.get("version"),
               manifest_sha256=vs.get("manifest_sha256") if vs.get("status") == "vastgesteld" else None,
               corrections=len(correction_rows))
    logger.info(f"[GEHOORVERSLAG] session={session_id} gegenereerd, {len(report_segments)} segmenten ({status_line[:40]})")
    # Response (niet StreamingResponse, die hier sinds 8bb5156 niet meer geïmporteerd was en
    # het export liet crashen): buf is toch al compleet; zo ook meteen een Content-Length.
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": 'attachment; filename="gehoorverslag_{}_{}.docx"'.format(
            session_id, f"v{vs['version']}" if vs.get("status") == "vastgesteld" else "CONCEPT")},
    )


class TranslateRequest(BaseModel):
    text: str
    channel_id: str
    session_id: Optional[str] = None


@app.post("/translate")
async def translate_segment(payload: TranslateRequest):
    """Vertaalt een los tekstfragment naar het Nederlands, on-demand (geen
    persistente opslag -- zie features/vertaling-niet-nl-tekst.md).

    Draait op NLLB-200 (nllb_backend.py), niet op het LLM-chatmodel -- zie
    translate.py's moduledocstring voor waarom (chatmodel bleek onbetrouwbaar
    op complexe brontalen). Belangrijk verschil met de eerdere aanpak: NLLB
    kan de brontaal niet zelf detecteren/raden, dus is een expliciete,
    betrouwbare bron-taal-hint verplicht.

    Drie bronnen voor die hint, op volgorde geprobeerd:
    1. "foreign_*"-kanalen: taal staat letterlijk (en per-sessie correct) in
       de channel_id zelf (zie _resolve_channel_language()).
    2. Overige kanalen (bv. tolk): een tolk vertaalt per definitie tussen
       Nederlands en de taal van DEZE vreemdeling -- dus de taal van het
       foreign_*-kanaal in dezelfde sessie is ook de zinnige gok voor de
       tolk (_find_session_foreign_language(), schijfgebaseerd via de
       opgeslagen transcript-JSON's, werkt daardoor voor elke sessie op
       schijf, live opgenomen of synthetische testdata, ongeacht of de
       server ondertussen herstart is).
    3. Fallback: de daadwerkelijk bij WS-connect meegegeven Taal 2
       (session_manager.get_channel_language2()) -- alleen relevant in het
       randgeval dat een tolk-kanaal al spreekt vóórdat het foreign_*-kanaal
       zijn eerste bevestigde segment geschreven heeft.
    Geen van drie beschikbaar? Bewust GEEN gok doorgeven aan NLLB (dat gaf
    eerder precies de onbetrouwbare vertalingen die deze herbouw moest
    oplossen) -- duidelijke foutmelding i.p.v. stil verkeerd vertalen."""
    if nllb_backend is None:
        return JSONResponse({"error": "Vertalen staat op deze server niet aan"}, status_code=503)

    channel_id = payload.channel_id or ""
    if channel_id.startswith("foreign_"):
        source_language = _resolve_channel_language(channel_id)
    else:
        source_language = (
            _find_session_foreign_language(payload.session_id) if payload.session_id else None
        ) or (
            session_manager.get_channel_language2(payload.session_id, channel_id)
            if payload.session_id else None
        )
        if not source_language:
            return JSONResponse(
                {"error": "Vertalen kan hier niet: voor dit kanaal is geen tweede taal ingesteld"},
                status_code=502,
            )
        # Brontaal hier is een gok (taal van de vreemdeling in dezelfde sessie),
        # niet betrouwbaar geconfigureerd zoals bij foreign_* -- een tolk spreekt
        # vaak ook gewoon Nederlands. Zonder deze check zou NLLB al-Nederlandse
        # tekst tóch als bv. Turks proberen te vertalen, wat betekenisloze onzin
        # oplevert (zie translate.py: is_probably_dutch()).
        if is_probably_dutch(payload.text):
            return JSONResponse({"translation": payload.text})

    translation = translate_text(payload.text, source_language, nllb_backend)
    if translation is None:
        return JSONResponse({"error": "Vertalen mislukt"}, status_code=502)

    return JSONResponse({"translation": translation})


# ====== WebSocket result handler ======
async def handle_websocket_results(websocket: WebSocket, results_generator):
    """Consumes results from the audio processor and sends them via WebSocket."""
    try:
        async for response in results_generator:
            # WhisperLiveKit geeft een object met .to_dict()
            await websocket.send_json(response.to_dict())
        logger.info("Results generator finished. Sending 'ready_to_stop' to client.")
        await websocket.send_json({"type": "ready_to_stop"})
        # De browser sluit de WebSocket na Stop niet zelf (app.js cleanupChannelConnection
        # laat 'm open voor de laatste updates). Zonder deze close bleef de endpoint-lus
        # eeuwig wachten -> geen opruiming en geen automatisch Ververs (live-test 2026-11-18;
        # de e2e-runner sloot wel zelf, daardoor viel het daar niet op).
        try:
            await websocket.close(code=1000, reason="stopped")
        except Exception:
            pass
    except WebSocketDisconnect:
        logger.info("WebSocket disconnected while handling results (client closed connection?).")
    except Exception as e:
        logger.exception(f"Error in WebSocket results handler: {e}")


# ====== WebSocket ASR endpoint ======


@app.websocket("/asr")
async def websocket_endpoint(
    websocket: WebSocket,
    # optionele query parameters voor integratie met klantapplicaties:
    session_id: Optional[str] = Query(default=None),
    source_system: Optional[str] = Query(default=None),
    case_ref: Optional[str] = Query(default=None),
    person_ref: Optional[str] = Query(default=None),
    user_id: Optional[str] = Query(default=None),
    channel_id: Optional[str] = Query(default=None),
    lang: Optional[str] = Query(default=None),
    lang2: Optional[str] = Query(default=None),
    gate_framed: bool = Query(default=False),
    gate_threshold: Optional[float] = Query(default=None),
    resume: bool = Query(default=False),
    reeks: Optional[str] = Query(default=None),
    pagina: Optional[str] = Query(default=None),
    ctx_rate: Optional[int] = Query(default=None),
):
    """Hoofdstream voor audio ÔåÆ ASR (exactzelfde kern als basic_server, maar met session-metadata).

    resume=1: opnieuw aanhaken na een verbroken verbinding (binnen RECONNECT_GRACE_S):
    dezelfde AudioProcessor/WAV gaat verder; de client stuurt eerst de tussentijds
    gebufferde audio na. Niet (meer) te hervatten -> close-code 4404.

    gate_framed=1: elk binair audio-bericht is een frame `[vlag][uint16 reeks_nr][uint32
    opnamenummer][PCM]` (whisperlivekit/opname_ontvangst.py). De vlag zegt of het fragment
    naar ASR mag (anti-lek); de WAV krijgt altijd de volledige audio. In PCM-modus verplicht,
    net als `reeks` (UUID van de opnamereeks in de browser) en `pagina` (UUID van de
    paginaklok): daaruit bouwt de server de tijdlijn. Zie docs/API.md.
    """
    ws_user = _ws_user(websocket)
    if ws_user is None:
        await websocket.close(code=4401, reason="niet ingelogd")
        return
    if not auth.has_perm(ws_user, "session.record"):
        auth.audit("opnemen_geweigerd", ws_user, session_id=session_id, channel_id=channel_id,
                   missing_permission="session.record")
        await websocket.close(code=4403, reason="geen recht om op te nemen")
        return
    if session_id and _SESSION_ID_RE.match(session_id) and _is_vastgesteld(session_id):
        # Vastgesteld = bevroren, ook de audio: niet verder opnemen in dezelfde WAV.
        await websocket.close(code=4409, reason="sessie is vastgesteld")
        return
    unsupported = [c for c in (lang, lang2) if not supported_languages.is_supported(c)]
    if unsupported:
        # Alleen talen die we zelf getest hebben (supported_languages.py). Weigeren vóór er
        # een sessie of WAV ontstaat: de UI biedt deze talen niet aan. Vóór accept() wordt dit
        # voor de client een HTTP 403 bij de handshake (op de pod gecontroleerd 2026-12-09).
        logger.warning(f"[SESSION] kanaal geweigerd: taal niet ondersteund {unsupported}")
        await websocket.close(code=4422, reason=f"taal niet ondersteund: {', '.join(unsupported)}")
        return
    auth.audit("kanaal_verbonden", ws_user,
               ip=(websocket.headers.get("x-forwarded-for") or "").split(",")[0].strip()
               or (websocket.client.host if websocket.client else None),
               session_id=session_id, channel_id=channel_id, resume=resume or None)
    if args.pcm_input and not (gate_framed and reeks and _UUIDISH_RE.match(reeks)
                               and pagina and _UUIDISH_RE.match(pagina)):
        # Tijdlijn alleen in PCM-modus en alleen met opnamenummers (besluit 2026-12-21).
        await websocket.close(code=4400, reason="PCM-modus vereist gate_framed=1, reeks en pagina")
        return
    global transcription_engine
    if transcription_engine is None:
        logger.error("TranscriptionEngine is not initialized.")
        await websocket.close(code=1011)
        return

    # Sessiesleutel bepalen
    sid = session_id or str(uuid.uuid4())
    session_meta = session_manager.create_or_update(
        session_id=sid,
        source_system=source_system,
        external_references={"case_ref": case_ref, "person_ref": person_ref},
        user_id=user_id,
        channel_id=channel_id,
        language=lang,
        language2=lang2,
    )

    key = (sid, channel_id or "default")
    reattached = False      # zelfde processor (nog in geheugen)
    cold_resumed = False    # nieuwe processor, verder in de bestaande WAV (fase 3)
    if resume:
        old = _attached_connections.get(key)
        if old is not None:
            # Server dacht dat de oude verbinding nog leefde: overnemen. Oude lus beëindigen
            # en wachten tot die klaar is, zodat de ontvangen-teller stabiel is.
            old["superseded"] = True
            # De server had de storing nog niet gemerkt: de onderbreking alsnog vastleggen,
            # met als begin de laatst ontvangen audio (anders zou een eventuele markering
            # hieronder aan een eerdere, al afgehandelde onderbreking hangen).
            session_manager.set_channel_connection(
                sid, key[1], "onderbroken", since=old.get("last_audio_at"))
            try:
                # half-dode TCP-verbinding: niet eindeloos op de close wachten
                await asyncio.wait_for(
                    old["websocket"].close(code=4000, reason="overgenomen door nieuwe verbinding"), timeout=5.0)
            except Exception:
                pass
            try:
                await asyncio.wait_for(old["ended"].wait(), timeout=10.0)
            except asyncio.TimeoutError:
                logger.warning(f"[SESSION] {sid}/{key[1]}: oude verbinding stopte niet binnen 10s")
            audio_processor = old["processor"]
            reattached = True
        else:
            entry = _detached_processors.pop(key, None)
            if entry is not None:
                entry["timer"].cancel()
                audio_processor = entry["processor"]
                reattached = True
            else:
                # Plan fase 3: niets meer in het geheugen (langer dan RECONNECT_GRACE_S weg,
                # of serverherstart) -> hervatten vanaf schijf: verder in de bestaande WAV.
                wav = _find_channel_wav(sid, key[1])
                if wav is None:
                    await websocket.accept()
                    logger.warning(f"[SESSION] {sid}/{key[1]}: resume gevraagd maar niets om aan te haken")
                    await websocket.close(code=4404, reason="sessie niet (meer) te hervatten")
                    return
                audio_processor = AudioProcessor(
                    transcription_engine=transcription_engine,
                    session_id=sid,
                    channel_id=channel_id or "default",
                    language=lang,
                    language2=lang2,
                    gate_framed=gate_framed,
                    gate_threshold=gate_threshold,
                    resume_wav_path=str(wav),
                )
                cold_resumed = True
    else:
        #audio_processor = AudioProcessor(transcription_engine=transcription_engine)
        audio_processor = AudioProcessor(
            transcription_engine=transcription_engine,
            session_id=sid,
            channel_id=channel_id or "default",
            language=lang,
            language2=lang2,
            gate_framed=gate_framed,
            gate_threshold=gate_threshold,
        )

    resumed = reattached or cold_resumed
    await websocket.accept()
    logger.info(f"WebSocket connection opened for session {sid}"
                f"{' (opnieuw aangehaakt)' if reattached else ' (hervat vanaf schijf)' if cold_resumed else ''}.")
    _active_ws_channels.setdefault(sid, set()).add(channel_id or "default")
    conn_entry = {"processor": audio_processor, "websocket": websocket,
                  "superseded": False, "ended": asyncio.Event()}
    _attached_connections[key] = conn_entry
    ontvangst: Optional[KanaalOntvangst] = None
    reeks_nr = volgend_nr = None
    if args.pcm_input:
        ontvangst = getattr(audio_processor, "_ontvangst", None)
        if ontvangst is None:
            # Nieuw, of hervat vanaf schijf: stand uit het tijdlijnlogboek + werkelijke WAV-lengte.
            ontvangst = KanaalOntvangst(sid, key[1], wav_samples=int(getattr(audio_processor, "_resume_samples", 0) or 0))
            audio_processor._ontvangst = ontvangst
            for w in ontvangst.waarschuwingen:
                logger.warning(f"[TIJDLIJN] {sid}/{key[1]}: {w}")
        reeks_nr, volgend_nr = ontvangst.registreer_reeks(reeks, {"pagina_id": pagina, "ctx_rate": ctx_rate})
    if resumed:
        session_manager.set_channel_connection(sid, key[1], "verbonden")

    # Config naar client sturen. In PCM-modus ook het reeksnummer voor de frames en vanaf
    # welk opnamenummer de server nog audio nodig heeft (nasturen na een storing).
    try:
        cfg_msg = {"type": "config", "useAudioWorklet": bool(args.pcm_input), "resumed": resumed}
        if ontvangst is not None:
            cfg_msg.update({"reeks_nr": reeks_nr, "volgend_nr": volgend_nr})
            logger.info(f"[SESSION] {sid}/{key[1]}: reeks {reeks_nr}, server heeft tot opnamenummer {volgend_nr}")
        await websocket.send_json(cfg_msg)
    except Exception as e:
        logger.warning(f"Failed to send config to client: {e}")

    if reattached:
        # De verwerking liep door; alleen een nieuwe resultatenstroom naar deze WebSocket.
        # Volledige stand opnieuw sturen (niet alleen wijzigingen).
        audio_processor.last_response_content = None
        results_generator = audio_processor.results_formatter()
    else:
        results_generator = await audio_processor.create_tasks()
    websocket_task = asyncio.create_task(handle_websocket_results(websocket, results_generator))

    # Registreer WAV zodra die aangemaakt wordt (binnen 0.5s na eerste audio)
    async def _watch_wav_path():
        for _ in range(60):
            await asyncio.sleep(0.5)
            if getattr(audio_processor, "_wav_path", None):
                register_wav_path(sid, channel_id or "default", str(audio_processor._wav_path))
                return
    if not resumed:
        asyncio.create_task(_watch_wav_path())

    async def voer_uit(acties) -> None:
        """Acties van de ontvangst op volgorde: naad vóór de audio erna."""
        for soort, waarde in acties:
            if soort == "audio":
                await audio_processor.process_audio(waarde)
            elif soort == "naad":
                # Harde naad (ontbrekende audio of nieuwe opnamereeks): live-buffer en
                # batch-venster sluiten hier af, zodat Whisper geen zin over de naad maakt.
                await audio_processor.mark_discontinuity("naad in de opname (tijdlijn)")
                naden.append(waarde)
            elif soort == "naad_pauze":
                # Pauze: venster is al afgesloten door de pauze-flush; alleen begrenzen.
                audio_processor.add_seam(waarde)

    async def toon_markeringen() -> None:
        while naden:
            ms = naden.pop(0)
            try:
                for e in _gap_marker_entries(sid, key[1]):
                    if abs(e["start_ms"] - ms) <= 1:
                        await audio_processor.emit_segment_update(SegmentUpdate(
                            id=e["id"], state="FINAL", start_ms=e["start_ms"], end_ms=e["end_ms"],
                            text_batch=None, text_final=e["text_final"]))
            except Exception as e:
                logger.warning(f"[SESSION] {sid}/{key[1]}: markering onderbreking mislukt: {e}")

    naden: list = []
    try:
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                raise WebSocketDisconnect(msg.get("code") or 1000)
            message = msg.get("bytes")
            if message is not None:
                # Wandkloktijd van de laatst ontvangen audio: bij een storing het echte begin
                # van de onderbreking (de server merkt de storing pas later, na de ping-time-out).
                conn_entry["last_audio_at"] = datetime.utcnow().isoformat() + "Z"
                if ontvangst is None or len(message) == 0:
                    if ontvangst is not None:
                        ontvangst.sluit()  # Stop: lopende samenvattingen wegschrijven
                    await audio_processor.process_audio(message)
                else:
                    await voer_uit(ontvangst.ontvang_frame(message))
                    if naden:
                        await toon_markeringen()
                continue
            tekst = msg.get("text")
            if not tekst:
                continue
            try:
                bericht = json.loads(tekst)
            except ValueError:
                logger.warning(f"[TIJDLIJN] {sid}/{key[1]}: onleesbaar tekstbericht genegeerd")
                continue
            if not isinstance(bericht, dict):
                continue
            if bericht.get("type") == "klok_ping":
                # Kloksynchronisatie (NTP-achtig): de browser rekent de rondreis zelf uit en
                # stuurt de uitkomst als 'klok'-bericht terug, dat in het logboek komt.
                klok = tijdlijn_log.serverklok()
                await websocket.send_json({"type": "klok_pong", "b": bericht.get("b"),
                                           "s_mono_ms": klok["s_mono_ms"], "server_id": klok["server_id"]})
            elif ontvangst is not None:
                await voer_uit(ontvangst.ontvang_tekst(bericht))
    except KeyError as e:
        if "bytes" in str(e):
            logger.warning("Client has closed the connection (KeyError on 'bytes').")
        else:
            logger.error(f"Unexpected KeyError in websocket_endpoint: {e}", exc_info=True)
    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected by client during main loop (session_id={sid}).")
    except RuntimeError as e:
        # Server sloot de verbinding zelf na ready_to_stop (zie handle_websocket_results).
        logger.info(f"WebSocket gesloten na Stop (session_id={sid}): {e}")
    except Exception as e:
        logger.error(f"Unexpected error in websocket_endpoint main loop: {e}", exc_info=True)
    finally:
        logger.info(f"Cleaning up WebSocket endpoint for session {sid}...")
        if not websocket_task.done():
            websocket_task.cancel()
        try:
            await websocket_task
        except asyncio.CancelledError:
            logger.info("WebSocket results handler task was cancelled.")
        except Exception as e:
            logger.warning(f"Exception while awaiting websocket_task completion: {e}") 
            # Registreer WAV pad voor terugluisteren
        if audio_processor._wav_path:
            register_wav_path(sid, channel_id or "default", str(audio_processor._wav_path))
        
        logger.info(f"Cleaning up WebSocket endpoint for session {sid}...")

        if ontvangst is not None:
            ontvangst.sluit()
        if _attached_connections.get(key) is conn_entry:
            _attached_connections.pop(key, None)
        conn_entry["ended"].set()
        if conn_entry["superseded"]:
            # Een nieuwe verbinding (resume=1) heeft deze processor overgenomen: niets
            # opruimen, de verwerking gaat daar verder.
            logger.info(f"[SESSION] {sid}/{key[1]}: oude verbinding overgenomen door herverbinding")
            return

        # Bewuste Stop (client stuurde het einde-signaal -> is_stopping) of storing?
        # Uitlezen vóór cleanup(), die is_stopping zelf ook zet.
        deliberate_stop = bool(getattr(audio_processor, "is_stopping", False))
        if deliberate_stop:
            # Waarde = wie stopte (truthy), voor het logboek van de automatische Ververs.
            _stop_requested[sid] = ws_user
            auth.audit("kanaal_gestopt", ws_user, session_id=sid, channel_id=channel_id or "default")
            session_manager.set_channel_connection(sid, key[1], "afgesloten")
        elif RECONNECT_GRACE_S > 0:
            # Storing: NIET opruimen. Processor blijft draaien (WAV-writer open) en wacht
            # op herverbinding; de browser buffert intussen de audio (plan fase 2).
            _detached_processors[key] = {
                "processor": audio_processor,
                "timer": asyncio.create_task(_close_detached_after_grace(key)),
                "detached_at": time.monotonic(),
            }
            session_manager.set_channel_connection(
                sid, key[1], "onderbroken", since=conn_entry.get("last_audio_at"))
            auth.audit("kanaal_onderbroken", ws_user, session_id=sid, channel_id=key[1])
            logger.warning(
                f"[SESSION] {sid}/{key[1]}: verbinding verbroken zonder Stop -> onderbroken, "
                f"wacht max {RECONNECT_GRACE_S:.0f}s op herverbinding (resume=1)"
            )
            return

        await audio_processor.cleanup()
        logger.info(f"WebSocket endpoint cleaned up successfully for session {sid}.")

        # Automatisch Ververs zodra ALLE kanalen van de sessie klaar zijn en er bewust
        # gestopt is (niet bij een verbroken verbinding -- zie plan fase 2/3).
        active = _active_ws_channels.get(sid, set())
        active.discard(channel_id or "default")
        if not active:
            _active_ws_channels.pop(sid, None)
            stopper = _stop_requested.pop(sid, None)
            if stopper:
                if AUTO_REFRESH_AFTER_STOP:
                    asyncio.create_task(_auto_refresh_after_stop(sid, stopper))
            else:
                logger.warning(
                    f"[SESSION] {sid}: verbinding verbroken zonder Stop -- geen automatisch Ververs"
                )

@app.websocket("/ws")
async def websocket_ws(
    websocket: WebSocket,
    session_id: Optional[str] = Query(default=None),
    source_system: Optional[str] = Query(default=None),
    case_ref: Optional[str] = Query(default=None),
    person_ref: Optional[str] = Query(default=None),
    user_id: Optional[str] = Query(default=None),
    channel_id: Optional[str] = Query(default=None),
    lang: Optional[str] = Query(default=None),
    lang2: Optional[str] = Query(default=None),
    gate_framed: bool = Query(default=False),
    gate_threshold: Optional[float] = Query(default=None),
    resume: bool = Query(default=False),
    reeks: Optional[str] = Query(default=None),
    pagina: Optional[str] = Query(default=None),
    ctx_rate: Optional[int] = Query(default=None),
):
    """Compat-endpoint voor clients die nog /ws gebruiken."""
    return await websocket_endpoint(
        resume=resume,
        reeks=reeks,
        pagina=pagina,
        ctx_rate=ctx_rate,
        websocket=websocket,
        session_id=session_id,
        source_system=source_system,
        case_ref=case_ref,
        person_ref=person_ref,
        user_id=user_id,
        channel_id=channel_id,
        lang=lang,
        lang2=lang2,
        gate_framed=gate_framed,
        gate_threshold=gate_threshold,
    )

def main():
    """CLI entry point voor TriviasServer.

    Gebruik:
      python TriviasServer.py --model large-v3 --language nl --frame-threshold 4 --audio-max-len 30.0 ...
    """
    import uvicorn

    uvicorn_kwargs = {
        "app": "whisperlivekit.TriviasServer:app",  # module:object (bestandsnaam = TriviasServer.py)
        "host": args.host,
        "port": args.port,
        "reload": False,
        "log_level": "info",
        "log_config": None,  # uvicorn-regels in hetzelfde logboek (server_logging)
        "lifespan": "on",
    }

    ssl_kwargs = {}
    if getattr(args, "ssl_certfile", None) or getattr(args, "ssl_keyfile", None):
        if not (args.ssl_certfile and args.ssl_keyfile):
            raise ValueError("Both --ssl-certfile and --ssl-keyfile must be specified together.")
        ssl_kwargs = {
            "ssl_certfile": args.ssl_certfile,
            "ssl_keyfile": args.ssl_keyfile,
        }

    if ssl_kwargs:
        uvicorn_kwargs = {**uvicorn_kwargs, **ssl_kwargs}
    if getattr(args, "forwarded_allow_ips", None):
        uvicorn_kwargs = {**uvicorn_kwargs, "forwarded_allow_ips": args.forwarded_allow_ips}

    uvicorn.run(**uvicorn_kwargs)


if __name__ == "__main__":
    main()
