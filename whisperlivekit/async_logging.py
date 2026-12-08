"""Logboek schrijven op een eigen thread.

De herkenning en de event loop wachtten op elke logregel. Op een netwerkschijf kost dat
gemiddeld 4 ms per regel per bestand, met uitschieters van 0,5 s (gemeten 2026-12-08), bij
ongeveer zes regels per live-token. Alleen het technische logboek loopt hierlangs.
"""
import atexit
import logging
import queue
from logging.handlers import QueueHandler, QueueListener


def is_active(root: logging.Logger) -> bool:
    return any(isinstance(h, QueueHandler) for h in root.handlers)


def enable(root: logging.Logger) -> None:
    """Zet alle huidige handlers van root achter een wachtrij. Volgorde blijft gelijk; bij
    afsluiten wordt de wachtrij eerst leeggeschreven."""
    if is_active(root) or not root.handlers:
        return
    handlers = list(root.handlers)
    q: queue.SimpleQueue = queue.SimpleQueue()
    listener = QueueListener(q, *handlers, respect_handler_level=True)
    listener.start()
    for h in handlers:
        root.removeHandler(h)
    root.addHandler(QueueHandler(q))
    atexit.register(listener.stop)
