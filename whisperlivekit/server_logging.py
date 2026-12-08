"""Technisch logboek van de server (niet het auditlog, dat staat in auth.py).

- Standaard INFO en zonder gesproken tekst: wat er in een gehoor gezegd is, hoort alleen in de
  sessie zelf. Zet gesproken tekst in een logregel (INFO en hoger) altijd in spoken().
- TRIVIAS_DEBUG_LOG=1: alles, mét gesproken tekst. Alleen voor testopnames.
- TRIVIAS_LOG_FILE: waar het logboek staat. Eén bestand met een maximum (6 x 20 MB). Gezet:
  geen console-uitvoer, zodat die niet onbegrensd in een tweede bestand belandt.
- Schrijven gebeurt op een eigen thread: op een netwerkschijf kost een regel gemiddeld 4 ms,
  met uitschieters van 0,5 s (gemeten 2026-12-08), en daar wachtte de herkenning op.
"""
import atexit
import logging
import os
import queue
import sys
import threading
from logging.handlers import QueueHandler, QueueListener, RotatingFileHandler

DEBUG_LOG = os.environ.get("TRIVIAS_DEBUG_LOG", "0").strip().lower() in ("1", "true", "yes", "on")
LOG_FORMAT = "%(asctime)s - %(levelname)s - %(name)s - %(message)s"
MAX_BYTES = 20 * 1024 * 1024
BACKUPS = 5


def spoken(text) -> str:
    """Gesproken tekst voor een logregel: alleen de lengte, tenzij uitgebreid loggen aanstaat."""
    text = "" if text is None else str(text)
    return repr(text) if DEBUG_LOG else f"<{len(text)} tekens>"


def enable_queue(root: logging.Logger) -> None:
    """Zet alle huidige handlers van root achter een wachtrij. Volgorde blijft gelijk; bij
    afsluiten wordt de wachtrij eerst leeggeschreven."""
    handlers = list(root.handlers)
    q: queue.SimpleQueue = queue.SimpleQueue()
    listener = QueueListener(q, *handlers, respect_handler_level=True)
    listener.start()
    for h in handlers:
        root.removeHandler(h)
    root.addHandler(QueueHandler(q))
    atexit.register(listener.stop)


def configure() -> None:
    root = logging.getLogger()
    if any(isinstance(h, QueueHandler) for h in root.handlers):
        return  # module dubbel geladen (python -m + uvicorn)
    level = logging.DEBUG if DEBUG_LOG else logging.INFO
    root.setLevel(level)
    logging.getLogger("numba").setLevel(logging.WARNING)

    log_file = os.environ.get("TRIVIAS_LOG_FILE")
    for h in list(root.handlers):  # handlers die een bibliotheek al had gezet
        root.removeHandler(h)
    handlers = [RotatingFileHandler(log_file or "trivias_stt.log", maxBytes=MAX_BYTES,
                                    backupCount=BACKUPS, encoding="utf-8")]
    if not log_file:
        handlers.append(logging.StreamHandler())
    for h in handlers:
        h.setLevel(level)  # ook als een module zijn eigen logger op DEBUG zet
        h.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(h)
    enable_queue(root)

    # Onverwachte crashes horen ook in het logboek, niet alleen op de console.
    def _crash(exc_type, exc, tb):
        if not issubclass(exc_type, KeyboardInterrupt):
            root.critical("Onverwachte fout, server stopt", exc_info=(exc_type, exc, tb))
        sys.__excepthook__(exc_type, exc, tb)

    def _thread_crash(a):
        if a.exc_type is not SystemExit:
            root.critical("Onverwachte fout in thread %s", a.thread.name if a.thread else "?",
                          exc_info=(a.exc_type, a.exc_value, a.exc_traceback))

    sys.excepthook = _crash
    threading.excepthook = _thread_crash
    if DEBUG_LOG:
        root.warning("[LOG] Uitgebreid loggen staat AAN: gesproken tekst komt in het logboek. "
                     "Alleen gebruiken met testopnames.")
