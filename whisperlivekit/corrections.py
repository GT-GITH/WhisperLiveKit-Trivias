"""Correctielaag en vaststellen (versies) -- besluiten user 2026-12-06.

Correctielaag
-------------
Een aparte laag BOVEN het transcript: het machinetranscript (<wav_stem>.json) wordt
nooit overschreven. Elke correctie is een gebeurtenis in
recordings/session_<id>.corrections.jsonl (alleen toevoegen):

    {"event_id", "type": "correction", "ts", "user", "role", "channel_id",
     "start_ms", "end_ms", "segment_id", "original_text", "new_text", "reason",
     "supersedes", "kind"}
    {"event_id", "type": "undo", "ts", "user", "role", "target"}

kind: null = andere tekst; "geen_spraak" = hier is niets gezegd (new_text leeg, de regel
valt weg uit het verslag maar staat in de bijlage); "akkoord" = beluisterd, de tekst klopt
(new_text = de machinetekst). Optioneel "bij_beoordeling" {run_id, kwaliteit, kwaliteit_reden}:
wat de medewerker op dat moment voor zich had (de technische bevinding blijft zo herleidbaar,
ook als een latere Ververs het segment vervangt). Menselijke beoordeling staat ALLEEN hier;
het segment zelf draagt verwerking + technische kwaliteit (segment_status.py).

Een correctie gaat over een fout t.o.v. de AUDIO ("de audio zegt X, het systeem
schreef Y"), niet over redactie voor het verslag (dat is een latere, aparte laag).

Verankering: kanaal + tijdvak + de originele machinetekst -- niet het segment-ID,
want dat is `refresh_<start_ms>` en verschuift bij een nieuwe Ververs (ADR-001 gat
"segment-ID niet stabiel"). Na een Ververs koppelt apply_corrections() elke
correctie opnieuw aan het segment met de meeste tijdsoverlap:
  - zelfde machinetekst  -> toegepast
  - andere machinetekst  -> CONFLICT (niet toegepast, de mens beoordeelt opnieuw)
  - geen segment meer    -> CONFLICT (los)
Een correctie wordt dus nooit stilzwijgend weggegooid of op andere tekst toegepast.

Vaststellen
-----------
Maakt versie N: bevroren kopie (tekst incl. correcties, SHA-256 per WAV, hash per
machinetranscript, modellen, toegepaste correcties) met één manifest-hash, in
recordings/versions/session_<id>_v<N>.json. Heropenen kan met verplichte reden;
eerdere versies blijven bewaard. Zie TriviasServer voor de endpoints/regels.

Puur Python (geen torch/fastapi), zodat dit los te testen is: tests/test_corrections.py.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

RECORDINGS_DIR = Path("recordings")
VERSIONS_DIR = RECORDINGS_DIR / "versions"

from whisperlivekit.segment_status import (  # noqa: E402  (gedeelde afleiding)
    KIND_AKKOORD, KIND_NO_SPEECH, effective_text, is_text_segment, machine_text, segment_status, tel,
)

# Minimale overlap (aandeel van het kortste van beide tijdvakken) om een correctie
# na een Ververs aan een segment te koppelen.
MIN_OVERLAP_FRACTION = 0.5

_file_lock = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def corrections_path(session_id: str) -> Path:
    return RECORDINGS_DIR / f"session_{session_id}.corrections.jsonl"


# ---------- gebeurtenissen ----------

def load_events(session_id: str) -> List[Dict[str, Any]]:
    path = corrections_path(session_id)
    if not path.exists():
        return []
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            events.append(json.loads(line))
    return events


def append_event(session_id: str, event: Dict[str, Any]) -> Dict[str, Any]:
    event = {"event_id": uuid.uuid4().hex, "ts": _now_iso(), **event}
    path = corrections_path(session_id)
    with _file_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
    return event


def active_corrections(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Per keten (een correctie op een al gecorrigeerd segment 'supersedes' de vorige)
    de geldende correctie: de laatste die niet ongedaan is gemaakt. Ongedaan maken van
    de laatste laat de vorige in de keten weer gelden."""
    by_id = {e["event_id"]: e for e in events if e.get("type") == "correction"}
    undone = {e["target"] for e in events if e.get("type") == "undo"}
    superseded_by: Dict[str, str] = {}
    for e in by_id.values():
        if e.get("supersedes"):
            superseded_by[e["supersedes"]] = e["event_id"]
    active = []
    for e in by_id.values():
        if e.get("supersedes"):
            continue  # alleen ketens vanaf hun begin aflopen
        chain = [e]
        while chain[-1]["event_id"] in superseded_by:
            chain.append(by_id[superseded_by[chain[-1]["event_id"]]])
        for c in reversed(chain):
            if c["event_id"] not in undone:
                active.append({**c, "chain": [x["event_id"] for x in chain]})
                break
    return sorted(active, key=lambda c: (c.get("channel_id", ""), c.get("start_ms", 0)))


def history(events: List[Dict[str, Any]], chain: List[str]) -> List[Dict[str, Any]]:
    """Alle gebeurtenissen van één keten (correcties + undo's), chronologisch."""
    ids = set(chain)
    return [e for e in events if e.get("event_id") in ids or e.get("target") in ids]


# ---------- toepassen ----------

def _overlap(a0: int, a1: int, b0: int, b1: int) -> float:
    inter = min(a1, b1) - max(a0, b0)
    if inter <= 0:
        return 0.0
    shortest = max(1, min(a1 - a0, b1 - b0))
    return inter / shortest


def apply_corrections(segments: List[Dict[str, Any]], events: List[Dict[str, Any]]
                      ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """-> (segmenten met correctie-info, losse conflicten zonder segment).

    Elk tekstsegment krijgt eventueel:
      text_corrected  -- de geldende verbeterde tekst (alleen bij status toegepast)
      correction      -- {event_id, chain, status: toegepast|conflict, user, ts,
                          original_text, new_text, reason, current_machine_text}
    Segmenten worden gekopieerd; de invoer blijft ongewijzigd."""
    out = [dict(s) for s in segments]
    by_channel: Dict[str, List[int]] = {}
    for i, s in enumerate(out):
        if is_text_segment(s):
            by_channel.setdefault(s.get("channel_id") or "default", []).append(i)

    unmatched: List[Dict[str, Any]] = []
    for c in active_corrections(events):
        best_i, best_ov = None, 0.0
        for i in by_channel.get(c.get("channel_id") or "default", []):
            s = out[i]
            ov = _overlap(c["start_ms"], c["end_ms"], s.get("start_ms") or 0, s.get("end_ms") or 0)
            if ov > best_ov:
                best_i, best_ov = i, ov
        info = {k: c.get(k) for k in ("event_id", "chain", "user", "ts", "original_text", "new_text",
                                      "reason", "channel_id", "start_ms", "end_ms", "kind", "bij_beoordeling",
                                      "contextvoorstel")}
        if best_i is None or best_ov < MIN_OVERLAP_FRACTION:
            unmatched.append({**info, "status": "conflict", "conflict": "segment niet meer gevonden"})
            continue
        seg = out[best_i]
        if "correction" in seg:
            unmatched.append({**info, "status": "conflict",
                              "conflict": "valt nu samen met een andere correctie"})
            continue
        current = machine_text(seg)
        if current == (c.get("original_text") or "").strip():
            seg["text_corrected"] = c["new_text"]
            seg["correction"] = {**info, "status": "toegepast"}
        else:
            seg["correction"] = {**info, "status": "conflict", "current_machine_text": current,
                                 "conflict": "de onderliggende tekst is na een Ververs veranderd"}
    return out, unmatched


# ---------- vaststellen ----------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_hash(obj: Any) -> str:
    data = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def version_path(session_id: str, version: int) -> Path:
    return VERSIONS_DIR / f"session_{session_id}_v{version}.json"


def list_versions(session_id: str) -> List[Dict[str, Any]]:
    out = []
    for p in sorted(VERSIONS_DIR.glob(f"session_{session_id}_v*.json")):
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        out.append({k: m.get(k) for k in ("version", "vastgesteld_at", "vastgesteld_by",
                                          "reopen_reason", "manifest_sha256")})
    return sorted(out, key=lambda v: v.get("version") or 0)


def build_manifest(session_id: str, version: int, user: Dict[str, Any],
                   segments: List[Dict[str, Any]], wav_files: Dict[str, Path],
                   transcript_files: Dict[str, Path], models: Dict[str, Any],
                   reopen_reason: Optional[str], tijdlijn: Optional[Dict[str, Any]] = None,
                   context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Bevroren kopie van de sessie zoals hij nu is. Segmenten moeten al door
    apply_corrections() zijn gegaan (zonder conflicten -- dat controleert de aanroeper).

    tijdlijn (F3): {"overzicht", "berekening", "logboek", "apart"} -- het tijdlijnoverzicht
    zoals verslag en UI het gebruiken, de volledige berekende tijdlijn (versie + hash), een
    momentopname van het logboek (bytes + SHA-256 van dat begin) en van de apart bewaarde
    audio per kanaal. Segmenten krijgen hun plek op sessietijd erbij.

    context (contextcontrole): {"bestand": {bytes, sha256} van het begin van context.jsonl zoals het nu is,
    "runs": herkomst per run, "tellingen"}. Per segment de afgeleide contextstatus; een lopende analyse kan
    deze versie daarna niet meer veranderen (alleen dat begin telt voor een vastgestelde versie)."""
    audio = {}
    for ch, p in sorted(wav_files.items()):
        size = p.stat().st_size
        audio[ch] = {"file": p.name, "sha256": sha256_file(p), "bytes": size,
                     # 16 kHz mono s16le, 44-byte header (ADR-001: ms x 32 = byte-offset)
                     "duration_ms": max(0, size - 44) // 32}
    frozen = []
    statussen = []
    # volgorde zoals aangeleverd (al op sessietijd), niet opnieuw op kanaaltijd sorteren
    for s in segments:
        if not is_text_segment(s):
            continue
        corr = s.get("correction") or {}
        st = segment_status(s)
        statussen.append(st)
        frozen.append({
            "channel_id": s.get("channel_id"), "id": s.get("id"),
            "start_ms": s.get("start_ms"), "end_ms": s.get("end_ms"),
            "sessie_start_ms": s.get("sessie_start_ms"), "sessie_end_ms": s.get("sessie_end_ms"),
            "tijd_onzekerheid_ms": s.get("tijd_onzekerheid_ms"), "tijd_bron": s.get("tijd_bron"),
            "tijd_onbekend": bool(s.get("tijd_onbekend")),
            "machine_text": machine_text(s), "text": effective_text(s),
            # technisch (automatisch) en menselijk apart; nooit de ruwe batchtekst
            "verwerking": (s.get("verwerking") or {}).get("stap"),
            "kwaliteit": st["kwaliteit"], "kwaliteit_reden": st["kwaliteit_reden"],
            "kwaliteit_regels": (s.get("kwaliteit") or {}).get("regels_versie"),
            "run_id": (s.get("verwerking") or {}).get("run_id"),
            "beoordeling": st["beoordeling"], "aandachtspunt": st["aandachtspunt"],
            "correction_event_id": corr.get("event_id") if corr.get("status") == "toegepast" else None,
            "correction_kind": corr.get("kind") if corr.get("status") == "toegepast" else None,
            "context_status": (st.get("context") or {}).get("status"),
            "aandacht_context": bool(st.get("aandacht_context")),
            "contextvoorstel_id": ((corr.get("contextvoorstel") or {}).get("voorstel_id")
                                   if corr.get("status") == "toegepast" else None),
            # automatische contextcorrectie in de vastgestelde tekst: herkend, aangepast, run en regelversie
            "context_auto": ({k: st["context_auto"].get(k) for k in ("herkend", "tekst", "voorstellen", "kritiek",
                                                                     "run_id", "auto_versie", "wijzigingen")}
                             if st.get("context_auto") else None),
        })
    corr_file = corrections_path(session_id)
    manifest = {
        "schema": "trivias.vaststelling/2",
        "session_id": session_id,
        "version": version,
        "vastgesteld_at": _now_iso(),
        "vastgesteld_by": {k: user.get(k) for k in ("username", "roles", "full_name")},
        "reopen_reason": reopen_reason,
        "audio": audio,
        "machine_transcripts": {ch: {"file": p.name, "sha256": sha256_file(p)}
                                for ch, p in sorted(transcript_files.items())},
        "models": models or {},
        "corrections_file_sha256": sha256_file(corr_file) if corr_file.exists() else None,
        "tijdlijn": tijdlijn,
        "context": context,
        # Vaststellen = de hele versie; het zegt NIET dat elk segment door een mens is beluisterd.
        "beoordeling": tel(statussen),
        "segments": frozen,
    }
    manifest["manifest_sha256"] = canonical_hash(manifest)
    return manifest


def write_manifest(manifest: Dict[str, Any]) -> Path:
    path = version_path(manifest["session_id"], manifest["version"])
    if path.exists():
        raise FileExistsError(f"versie {manifest['version']} bestaat al")  # nooit overschrijven
    VERSIONS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return path


def verify_version(session_id: str, version: int, wav_lookup, tijdlijn_check=None,
                   context_check=None) -> Dict[str, Any]:
    """Controleer een vastgestelde versie: klopt de manifest-hash nog, en zijn de
    WAV's nog bit-voor-bit dezelfde? wav_lookup(channel_id) -> Path | None.
    tijdlijn_check(manifest_tijdlijn) -> {"ok": bool, ...}: logboek en tijdlijn (F3)."""
    path = version_path(session_id, version)
    m = json.loads(path.read_text(encoding="utf-8"))
    stored = m.get("manifest_sha256")
    body = {k: v for k, v in m.items() if k != "manifest_sha256"}
    result = {"version": version, "manifest_ok": canonical_hash(body) == stored, "audio": {},
              "manifest_sha256": stored, "vastgesteld_at": m.get("vastgesteld_at"),
              "vastgesteld_by": m.get("vastgesteld_by"),
              "audio_sha256": {ch: a.get("sha256") for ch, a in (m.get("audio") or {}).items()}}
    for ch, a in (m.get("audio") or {}).items():
        p = wav_lookup(ch)
        if p is None or not p.exists():
            result["audio"][ch] = "ontbreekt"
        elif p.name != a.get("file"):
            result["audio"][ch] = f"ander bestand ({p.name})"
        else:
            result["audio"][ch] = "ok" if sha256_file(p) == a.get("sha256") else "GEWIJZIGD"
    tijdlijn_ok = True
    if tijdlijn_check is not None and m.get("tijdlijn"):
        result["tijdlijn"] = tijdlijn_check(m["tijdlijn"])
        tijdlijn_ok = bool(result["tijdlijn"].get("ok"))
    context_ok = True
    bestand = (m.get("context") or {}).get("bestand")
    if context_check is not None and bestand:
        result["context"] = context_check(bestand)  # ok | GEWIJZIGD | ontbreekt
        context_ok = result["context"] == "ok"
    result["ok"] = result["manifest_ok"] and all(v == "ok" for v in result["audio"].values()) and tijdlijn_ok \
        and context_ok
    return result
