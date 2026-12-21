"""De lagen L1-L3 en de varianten daartussen. Leest de applicatie alleen; verandert niets aan de app-code.

L1  kaal model op de referentiestukken (uitgeknipt met de referentietijden)
L2  kaal model op het hele bestand (faster-whisper zoals het uit de doos komt, zonder VAD-filter)
L3  ons Ververs-pad: BatchFasterWhisperASR.transcribe_full + markering hallucinatiepatroon + vinkje,
    bij een gesprek met meer kanalen ook het lekmodel -- precies wat refresh_transcript() per kanaal doet,
    zonder de naden uit de tijdlijn (datasets hebben geen onderbrekingen).

Varianten van L3: één stap tegelijk uit ("zonder"), of de trap van alles-uit naar alles-aan ("trap").
De stappen worden uitgezet door tijdens de meting een naam in whisperlivekit.simul_whisper.backend tijdelijk
te vervangen; na de meting staat alles terug (getoetst). Model, beam, temperatuur, taal en alle andere
decodeerinstellingen zijn in elke laag en variant identiek: ze komen uit één functie, opties().
"""

from __future__ import annotations

import importlib.abc
import importlib.machinery
import importlib.util
import sys
import types
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np

SR = 16000
ROOT = Path(__file__).resolve().parent.parent

# volgorde = de trap (van L2-achtig naar volledig L3)
STAPPEN = ("vad", "splitsen", "woordtijden", "hervatten", "dekking", "nabewerking", "lek")
ONDERDEEL = {  # in de termen van de opdracht
    "vad": "VAD (spraakstukken bepalen, chunked_vad)",
    "splitsen": "segmentering (splitsen op woordgaten)",
    "woordtijden": "segmentering (woordtijden bijstellen op pauzes)",
    "hervatten": "coverage recovery (overgeslagen staart opnieuw decoderen)",
    "dekking": "coverage recovery (dekkingscontrole, onbevestigde extra tekst)",
    "nabewerking": "nabewerking (hallucinatiepatroon -> markering)",
    "lek": "overspraakonderdrukking (lekmodel, alleen bij meer kanalen)",
}
NIET_LOS = {
    "woordtijden": "werkt alleen op woordtijden; zonder 'splitsen' ziet de tekst er hetzelfde uit, alleen de tijden verschillen",
    "nabewerking": "het vinkje (gate_batch_sentence) blijft altijd berekend; alleen de markering valt weg",
}


def _hulzen_voor_ontbrekende_modules() -> None:
    """torch e.d. zijn voor het batch-pad (faster-whisper/CTranslate2) niet nodig, maar het pakket importeert
    ze. Ontbreken ze (laptop), dan lege hulzen; op de pod zijn ze er en gebeurt niets."""
    namen = [n for n in ("torch", "torchaudio", "tiktoken", "triton", "numba", "transformers")
             if importlib.util.find_spec(n) is None]
    if not namen:
        return

    class Huls(types.ModuleType):
        __path__ = []

        def __getattr__(self, naam):
            if naam.startswith("__"):
                raise AttributeError(naam)
            if naam in ("no_grad", "inference_mode"):
                return lambda *a, **k: (lambda f: f)
            cls = type(naam, (), {"__init__": lambda s, *a, **k: None,
                                   "__call__": lambda s, *a, **k: a[0] if a else None})
            setattr(self, naam, cls)
            return cls

    class Hulzen(importlib.abc.MetaPathFinder, importlib.abc.Loader):
        def find_spec(self, name, path, target=None):
            if name.split(".")[0] in namen:
                return importlib.machinery.ModuleSpec(name, self, is_package=True)

        def create_module(self, spec):
            return Huls(spec.name)

        def exec_module(self, module):
            pass

    sys.meta_path.insert(0, Hulzen())


def laad_backend():
    _hulzen_voor_ontbrekende_modules()
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from whisperlivekit.simul_whisper import backend
    return backend


def instellingen_server(kanaal: str = "default") -> dict:
    """De batch-instellingen die de server voor dit kanaal gebruikt (simul_whisper/config.py)."""
    laad_backend()
    from whisperlivekit.simul_whisper.config import get_channel_config
    c = get_channel_config(kanaal)
    return {"beam_size": c.batch_beam_size, "temperature": list(c.batch_temperature),
            "condition_on_previous_text": c.batch_condition_on_previous_text,
            "initial_prompt": c.batch_initial_prompt or None}


def maak_asr(model: str, taal: str, kanaal: str = "default"):
    b = laad_backend()
    return b.BatchFasterWhisperASR(model=model, language=taal, **instellingen_server(kanaal))


def opties(asr, taal: Optional[str]) -> dict:
    """Exact de opties van BatchFasterWhisperASR._decode (backend.py), voor L1 en L2."""
    return dict(language=taal if taal and taal != "auto" else None, beam_size=asr.beam_size,
                condition_on_previous_text=asr.condition_on_previous_text, temperature=asr.temperature,
                initial_prompt=asr.initial_prompt, vad_filter=False, word_timestamps=True,
                no_speech_threshold=0.9)


def _seg(s, **extra) -> dict:
    return {"start": float(s.start), "end": float(s.end), "text": (s.text or "").strip(),
            "avg_logprob": getattr(s, "avg_logprob", None), "no_speech_prob": getattr(s, "no_speech_prob", None),
            "compression_ratio": getattr(s, "compression_ratio", None), **extra}


def laag1(asr, audio: np.ndarray, uitingen: Sequence, taal: str) -> List[dict]:
    uit = []
    for u in uitingen:
        a, b = max(0, int(round(u.begin_s * SR))), min(len(audio), int(round(u.eind_s * SR)))
        segs, _info = asr.model.transcribe(audio[a:b], **opties(asr, taal))
        tekst = " ".join((s.text or "").strip() for s in segs).strip()
        uit.append({"start": u.begin_s, "end": u.eind_s, "text": tekst, "uiting": u.id, "geaccepteerd": None})
    return uit


def laag2(asr, audio: np.ndarray, taal: str) -> List[dict]:
    segs, _info = asr.model.transcribe(audio, **opties(asr, taal))
    return [_seg(s, geaccepteerd=None) for s in segs if (s.text or "").strip()]


@contextmanager
def uitgeschakeld(backend, uit: Iterable[str], duur: List[float]):
    """Zet stappen van het Ververs-pad tijdelijk uit. duur[0] = lengte van de audio die nu gedecodeerd wordt."""
    uit = set(uit)
    onbekend = uit - set(STAPPEN)
    if onbekend:
        raise ValueError(f"onbekende stap(pen): {sorted(onbekend)}")
    oud = {}

    def zet(naam, waarde):
        oud[naam] = getattr(backend, naam)
        setattr(backend, naam, waarde)
    if "vad" in uit:      # één clip over het hele bestand i.p.v. de spraakstukken
        zet("clips_from_speech", lambda speech: [(0.0, duur[0])])
    if "hervatten" in uit:
        zet("MAX_RESUME_ROUNDS", 0)
    if "dekking" in uit:
        zet("COVERAGE_ENABLED", False)
    if "woordtijden" in uit:
        zet("refine_segments", lambda *a, **k: None)
    if "splitsen" in uit:
        zet("split_on_word_gaps", lambda *a, **k: None)
    try:
        yield
    finally:
        for naam, waarde in oud.items():
            setattr(backend, naam, waarde)


def lek_maskers(audio_per_kanaal: Dict[str, np.ndarray]) -> Dict[str, np.ndarray]:
    if len(audio_per_kanaal) < 2:
        return {}
    laad_backend()
    from whisperlivekit.leak_model import leak_masks
    return leak_masks(audio_per_kanaal, SR, session_id="benchmark")


def laag3(asr, audio: np.ndarray, taal: str, uit: Iterable[str] = (), masker: Optional[np.ndarray] = None) -> List[dict]:
    b = laad_backend()
    uit = set(uit)
    if masker is not None and "lek" not in uit and len(masker) == len(audio) and not masker.all():
        audio = audio.copy()
        audio[~masker] = 0.0      # zoals refresh_transcript: alleen de kopie naar het model
    duur = [len(audio) / SR]
    with uitgeschakeld(b, uit, duur):
        rijen = asr.transcribe_full(audio, language_override=taal)
    uitkomst = []
    for seg in rijen:
        if "nabewerking" not in uit:
            seg = b.mark_unreliable(seg)
        ok, reden = b.gate_batch_sentence(seg)
        uitkomst.append({"start": float(seg["start"]), "end": float(seg["end"]), "text": seg["text"],
                         "geaccepteerd": bool(ok), "reden": reden, "dekking": bool(seg.get("coverage")),
                         "markering": bool(seg.get("unreliable")),
                         "avg_logprob": seg.get("avg_logprob"), "no_speech_prob": seg.get("no_speech_prob")})
    return uitkomst


def varianten(soort: str, met_lek: bool) -> List[tuple]:
    """[(naam, laag, uit)]. soort: 'basis' (L1, L2, L3), 'zonder' (+ L3 zonder één stap), 'trap' (+ trap), 'alles'."""
    stappen = [s for s in STAPPEN if met_lek or s != "lek"]
    v = [("L1", 1, ()), ("L2", 2, ()), ("L3", 3, ())]
    if soort in ("zonder", "alles"):
        v += [(f"L3-zonder-{s}", 3, (s,)) for s in stappen]
    if soort in ("trap", "alles"):
        for i in range(len(stappen)):
            aan = stappen[:i]
            v.append((f"trap{i}:" + ("+".join(aan) if aan else "niets"), 3, tuple(stappen[i:])))
    return v
