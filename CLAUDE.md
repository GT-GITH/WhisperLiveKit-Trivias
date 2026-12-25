# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Project Is

**WhisperLiveKit-Trivias** is a multi-channel, ultra-low-latency speech-to-text server tailored for courtroom/legal proceedings. It is a fork of WhisperLiveKit that adds session persistence, channel-aware transcription configuration (per-role quality presets), and a "Trivias" web interface with transcript playback.

## Design Principles

These principles are non-negotiable constraints that must be respected in every change to this codebase.

**Audio is authoritative; text is derived.**
The WAV recording is the ground truth. Transcripts are a derivative product. Nothing in the code should prioritize text convenience over audio integrity. If text and audio diverge, the audio wins.

**Everything is time-based.**
Every token, segment, speaker label, and event carries a precise timestamp anchored to the start of the audio stream. Timestamps are never approximate or decorative — they are the primary key that ties all layers (audio, transcript, diarization) together.

**On-premises only.**
No audio, transcript, or session data leaves the machine. There are no external API calls for transcription. The `openai-api` backend is the only exception and must never be the default. Cloud integrations of any kind require explicit opt-in and clear user acknowledgement.

**Provability: event\_id + timestamp + audio fragment.**
Every legally relevant output event must carry a stable `event_id`, a wall-clock + stream-relative timestamp, and a reference to the audio byte range that produced it. These three together make a claim independently verifiable and re-derivable from the recording.

**Live transcription is situational awareness.**
The live (AlignAtt) pass optimizes for latency. Its output is for real-time understanding only — it is provisional and may be revised by the batch pass. Do not design features that treat live output as final or store it as the record of truth.

**Batch transcription is the legally citable source.**
The batch (FasterWhisper) pass is the authoritative transcript. It runs with higher beam width and more context and is the only output that should be quoted in legal proceedings, stored as the official transcript, or surfaced as "final" in the UI. Features that blur this distinction — e.g. mixing live and batch segments in the citation export — are design defects.

## Audio-first Evidence Model (hard invariants)

This platform is an **audio-first, evidence-based platform**, not a
speech-to-text app and not an AI assistant. The design rationale is in
`docs/architecture/ADR-001-audio-first-evidence-model.md` — read it before
making architectural decisions. The binding rules:

1. **The WAV on disk is never modified.** Gating, filtering and noise
   suppression may only ever touch an in-memory copy on its way to a model.
2. **No derived artifact may become detached from the evidence required to
   verify it.** This is the core rule; the rest follow from it.
3. **Channel identity is part of the evidence model, not presentation
   metadata.** The channel is *who spoke* — in an interpreted hearing, the
   difference between what the interviewee said, what the interpreter
   translated and what the employee asked is legally material.
4. **Time is the primary key.** Every segment carries stream-relative ms; the
   audio fragment follows deterministically (16 kHz mono s16le → byte offset =
   ms × 32). Change the recording format and that derivation must change with it.
5. **LIVE, FINAL and AUDIO are three distinct things.** Live = transient UI
   representation. Final/batch = authoritative textual derivative. Audio =
   the evidence. Never collapse them.
6. **Models are replaceable processors, never part of the durable data model.**
   Do not architect the domain model around the current Whisper build, LLM,
   translation model or prompt. Per-channel models are allowed, but which model
   and configuration produced a result must remain recoverable — including
   which fallback was used and why.
7. **AI derives and proposes; the human judges.** Do not build UI or APIs in
   which a generated conclusion can be presented or exported detached from its
   provenance.

**Consequence for every change:** do not optimize this platform merely for
"the best transcript". The transcript is an important intermediate
representation; the actual product is the evidence chain. A technically
excellent transcript that loses the link between audio, speaker, time, segment
and derived observation is an architectural regression, not an improvement.

**Production setup (ADR-002):** every participant (employee, interpreter, applicant, lawyer if present) has
their own microphone and their own audio channel. The microphone *type* is not fixed yet (provisional preference:
directional boundary mic on the table); boundary, gooseneck, lavalier and headset are to be compared in the later
physical validation, leading to an evidence-based hardware advice (quality, crosstalk, ease of use, cost).
The physical link microphone → channel → role is a fundamental principle: primary speaker attribution never
depends on AI diarisation. Crosstalk is a separate quality risk; preserving own speech (especially short
answers) comes before suppressing leak. Quality measurements and the virtual hearing room (`gehoorkamer/`)
assume this setup; AMI headset/lapel measurements test the algorithm only, not the production setup. See
`docs/architecture/ADR-002-productieopstelling-microfoon-per-deelnemer.md`.

**Quality criterion (ADR-003):** the primary criterion for every quality decision is the *net* improvement of the
transcript against what was actually spoken in the audio — not against a test script. Weigh together: existing
errors repaired, existing serious errors remaining, new errors introduced, their substantive severity and
consequences, and the human review workload. A new error does not by definition weigh more than an existing error
we could have repaired (one severity scale for both); a single new error never vetoes a whole strategy — a
recurring pattern excludes that sub-category. The employee always listens back to critical passages, so those stay
attention points even when auto-corrected. ADR-001 still holds in full (provenance, human decision wins, original
recognition reconstructable). See `docs/architecture/ADR-003-netto-kwaliteitsverbetering.md`.

Known gaps in the current implementation (and when they are due to be closed)
are tabled at the end of the ADR — consult it before assuming a provenance
field exists.

## Commands

**Install from source:**
```bash
pip install -e .
```

**Run the server:**
```bash
# Basic
wlk --model base --language en

# Typical Trivias (Dutch, with diarization)
wlk --model small --language nl --diarization --diarization-backend sortformer --host 0.0.0.0 --port 8000

# With translation
wlk --model base --language fr --target-language en

# Docker (GPU)
docker build -t wlk .
docker run --gpus all -p 8000:8000 wlk --model large-v3
```

**Access the UI:** `http://localhost:8000` after starting the server.

**Development scripts:**
- `scripts/determine_alignment_heads.py` — extract alignment heads for custom models
- `scripts/convert_hf_whisper.py` — convert HuggingFace Whisper format to WLK

**Tests** (no pytest dependency — each file runs standalone):
- `python tests/test_*.py` — unit tests for individual modules (cross-channel gate, tokens alignment, translation, NLLB, gehoorverslag).
- `tests/e2e/` — end-to-end suite: builds scenarios with known reference text from datasets, streams them through the real server exactly like the browser does, and scores WER/CER, missed/spurious segments, live-fallback and timestamp accuracy for both the incremental and the refresh path. Runs on the pod; see `tests/e2e/README.md`.

## Architecture

The pipeline flows: **Browser (WebSocket) → FastAPI Server → AudioProcessor → [VAD + Live ASR + Batch ASR + Diarization] → JSON output over WebSocket + WAV/JSON files on disk.**

### Key files

| File | Role |
|------|------|
| `whisperlivekit/TriviasServer.py` | FastAPI server; WebSocket endpoints (`/asr`, `/ws`), session REST endpoints (`/sessions/*`, `/audio/*`), session metadata tracking |
| `whisperlivekit/audio_processor.py` | Central orchestrator (~1500 lines); buffers incoming audio bytes, coordinates VAD, live ASR, batch ASR, diarization, translation, and writes WAV + JSON recordings |
| `whisperlivekit/core.py` | `TranscriptionEngine` — loads models once globally; initializes ASR and diarization backends |
| `whisperlivekit/simul_whisper/` | **AlignAtt simultaneous streaming backend** (default, SOTA 2025). `simul_whisper.py` = streaming decoder, `backend.py` = `SimulStreamingASR` + `BatchFasterWhisperASR`, `config.py` = per-channel config, `decoder_state.py` = per-session state |
| `whisperlivekit/local_agreement/` | **LocalAgreement WhisperStreaming backend** (older SOTA, fallback) |
| `whisperlivekit/diarization/` | `sortformer_backend.py` (recommended, SOTA 2025), `diart_backend.py` (legacy) |
| `whisperlivekit/silero_vad_iterator.py` | Voice Activity Detection (Silero ONNX) |
| `whisperlivekit/cross_channel_gate.py` | Non-causal, server-side cross-channel acoustic-leak suppression used by `refresh_transcript()` (see "Refresh transcript" below) — envelope cross-correlation for alignment + per-frame RMS arbitration, pure numpy/scipy |
| `whisperlivekit/web_trivias/` | Vanilla JS frontend — `app.js` handles WebSocket, session playback, UI; `recorder_worker.js` = Web Worker for recording; `pcm_worklet.js` = AudioWorklet for raw PCM |

### Dual-pass transcription

Each audio session runs **two parallel ASR passes**:
1. **Live pass** (AlignAtt / SimulStreaming) — low-latency token-by-token output
2. **Batch pass** (FasterWhisper) — periodic high-accuracy refinement over a sliding window

Results are merged before transmission. The tradeoff is tuned by `--frame-threshold` (lower = faster, less accurate) and `--batch-beam-size`.

### Multi-channel / Trivias-specific

`simul_whisper/config.py` defines `ChannelTranscriptionConfig` — per-channel overrides for language, task (transcribe/translate), frame threshold, beam size, etc. Predefined channels include `"default"`, `"interpreter"`, `"lawyer"`, `"employee"`. A channel is identified in the WebSocket handshake and selects its config without reloading models.

### Session persistence

`TriviasServer.py` tracks each connection as a session (UUID). Audio is recorded to `recordings/<session_id>/<channel>.wav` and transcripts to `recordings/<session_id>/transcript.json`. REST endpoints (`/sessions/list`, `/sessions/{id}/transcript`, `/audio/{id}/{channel}`) expose these for playback in the UI.

### Refresh transcript ("Ververs Transcriptie")

`POST /sessions/{id}/refresh_transcript` (`TriviasServer.py`) discards the incrementally-built transcript for every channel of a session and rebuilds it from scratch by feeding the full recorded WAV to `BatchFasterWhisperASR.transcribe_full()` (`simul_whisper/backend.py`) in one call — no live-decoder state (`state.end_buffer`, `cumulative_time_offset`, pause resets) is involved, so this path is immune to the whole class of incremental-pipeline drift bugs. Each faster-whisper segment is gated individually via the shared `evaluate_batch_segment()` (also used by the incremental `_batch_worker()`), then `<wav_stem>.json` is overwritten wholesale. Callable only once a session is stable (Stop, or Pause after sending the `flag=3` WS control frame that flushes the WAV writer). Frontend button: `#refreshButton` (Bediening panel, visible during Pause) and `#refreshPlaybackButton` (session playback view, visible after Stop).

**Since 2026-11-18 this runs automatically after a deliberate Stop** (all channels sent the empty stop message; the server closes the WebSocket after `ready_to_stop`): the stored transcript is always the full-rebuild one — the incremental path can miss short utterances, this path did not in the suite. The incremental transcript is kept in `recordings/incremental/` (`?version=incremental`). Status: `GET /sessions/{id}/refresh_status`; the UI shows "Definitief transcript wordt gemaakt…" and then loads the result. A dropped connection is **not** a Stop: the session is "onderbroken", the processor stays alive for `TRIVIAS_RECONNECT_GRACE_S` and the browser reconnects with `resume=1`, resending its buffered audio from the server-reported `volgend_nr` (see `docs/API.md`, "Stop vs. connection loss").

### Timeline (tijdlijn, since 2026-12-21; PCM mode only)

Every audio frame carries its *opnamenummer* (16 kHz sample index within an *opnamereeks* = one microphone run in one page), so the server knows exactly where it belongs and how much is missing (`whisperlivekit/opname_ontvangst.py`). Anchors, clock pings, pauses and stops go into the append-only log `recordings/session_<id>.tijdlijn.jsonl` (`tijdlijn_log.py`); `tijdlijn.py` computes from that log + the WAV lengths the mapping kanaaltijd ↔ sessietijd with uncertainty and the interruptions (exact / berekend / onbekend). The WAV never gets artificial silence; Ververs and the live pass cut at the timeline's seams (`_tijdlijn_naden_ms`). **F3:** everything the user sees is on *sessietijd* (transcript order, playback mix `?tijd=sessie`, lanes, meelezen, gehoorverslag with kloktijd + verstreken tijd, pauses and interruptions as lines); `start_ms`/`end_ms` and single-channel audio fragments stay *kanaaltijd*. Interval boundaries: begin → stuk after the seam, end → stuk before (`kanaal_interval_naar_sessie`). Vaststellen stores the timeline + log prefix hash in the manifest and verify recomputes it; a changed timeline makes the vertaalvergelijking (`verouderd: "tijdlijn"`) and the definitive transcript (`ververs_verouderd`) stale. Tests: `tests/test_tijdlijn.py` (simulator scenarios + frame integrity, run as `1/4`…`4/4`), `tests/test_tijdlijn_grenzen.py` (boundaries + two real Chromium logs in `tests/fixtures/`), `tests/test_server_tijdlijn.py`, `tests/test_server_tijdlijn_f3.py`, `tests/test_web_inline.py`, `node tests/test_tijdlijn_browser.js`. Real browser without GPU, automated: `python tests/test_browser_echt.py` (headless Chrome + Edge, 44.1/48 kHz, the real `AudioProcessor` + WAV writer; checks WAV byte-equal to what the page sent, pause/interruption classification, playback messages, relative sync; ~2 min); manual: `python tests/browser_tijdlijn_server.py 8765` + `tests/browser_tijdlijn_stub.js`. Playback with only some channels: every jump names the pauses and technical interruptions it skips (`sprongMelding` in app.js). F4 (physical validation) tooling: `scripts/tijdlijn_f4/` (click generator with DAC timestamps, analysis; `tests/test_f4_analyse.py`); protocol in `docs/reviews/2026-12-21-tijdlijn-F4-voorbereiding.md`. Known: the browser's buffer between the mic track and WebAudio adds a per-channel delay (0–50 ms measured headless) the anchors cannot see. Protocol: `docs/API.md`.

Because this path reads the raw WAVs directly, it bypasses the live client-side anti-leak gate (`web_trivias/leak_gate.js`, a causal light version of `leak_model.py`; no fixed volume threshold), which only ever suppresses samples in the ASR-facing copy during live streaming and is never persisted. For sessions with 2+ channels, `refresh_transcript()` therefore also runs a non-causal, server-side equivalent (`whisperlivekit/cross_channel_gate.py`, `compute_cross_channel_gate_masks()`): channels are aligned via envelope cross-correlation (no shared sub-second start timestamp exists on disk, so timing offset between independently-started channel WebSockets is measured from the audio itself) and arbitrated per-frame (since 2026-12-07 sessions with 2+ channels use `whisperlivekit/leak_model.py` instead: it measures how loudly each speaker leaks into each other mic and mutes only sound fully explained by that leak, so a soft speaker talking over a loud one is kept), always failing safe to no suppression when alignment confidence is too low. Which leak model ran, its version (sha256 of `leak_model.py`) and all its settings, or why it was not applied, is recorded per channel in `meta.json` → `refresh.models.<channel>.anti_leak` (`leak_model.beschrijving()`). Settings −7 dB / 4 dB were re-validated on 2026-12-21 (`docs/reviews/2026-12-21-antilek-min4db-resultaten.md`); the anti-leak settings study is closed. As with the live gate, only the in-memory copy passed to `transcribe_full()` is ever masked — the WAV on disk is untouched.

### Processing status, technical quality, human review (since 2026-12-22)

`whisperlivekit/segment_status.py` is the single derivation. `text_batch` = actual batch output (also rejected/replaced; evidence, file only), `text_final` = the only machine text used anywhere functional (screen, verslag, translation, vertaalvergelijking, AI; guarded by `tests/test_segment_status.py`). Segments carry `verwerking` (stap, herkomst_tekst, run_id) and `kwaliteit` (oordeel, reden, regels_versie, gevolg, signalen) — missing = onbekend. Human review (kind `akkoord`, correction, `geen_spraak`) lives only in `corrections.jsonl` and never overwrites the technical verdict. UI after the hearing: one counter with ‹ ›, thin muted-amber line for open attention points (definitive Ververs segments only), grey ✓ **only** after a human action, hover/focus icons, inline detail panel. Segment ids (`refresh_<start_ms>`) are unique per channel only: always look up by id + channel. Since 2026-12-22 (`regels_versie` kwaliteit-2) Ververs (manual and auto after Stop, both via `rebuild_channel_transcript` → `transcribe_full(merge_coverage=True)`) merges nearby coverage pieces into one decode window (`chunked_vad.merged_coverage_clips`, speech-band energy) and then re-checks every piece: uncovered → decoded alone, still nothing → marker row with reason `spraak_zonder_tekst` (no silent loss); settings + counters in `refresh.models.<kanaal>.coverage`. Live/incremental unchanged. Tests: `tests/test_dekking_samenvoegen.py`, `tests/e2e/regressie_zachte_spraak.py` (pod; needs the gitignored testcase). The AI gets `segment_status.ai_invoer()` (effective text + one of five kenmerken; uncertain text marked ⟦…⟧ in the vertaalvergelijking, never dropped). Benchmarks say "automatisch geaccepteerd", never "bevestigd". API: `docs/API.md`; FO §13.8.

### Vertaalvergelijking (module 1; internal name tolkcontrole)

`whisperlivekit/tolkcontrole.py` + endpoints `POST/GET /sessions/{id}/tolkcontrole`. A paid module, on per customer (on = an LLM is configured via `--llm-*`). **The employee chooses when** — button "Vertaling vergelijken" during a Pause (`#tolkcontroleLiveButton`: Ververs with the recording paused, then the LLM step, during which recording may resume) or after Stop (`#tolkcontroleButton`); nothing ever starts automatically. Always on the definitive (refreshed) transcript with the correction layer applied. One question to the LLM with the whole hearing so far: only stretches of ≥4 words missing on one side; if an omitted stretch returns in a later tolkbeurt (question asked again), the model names it and the signalering shows "alsnog vertaald" — so each new comparison links that by itself. Signaleringen are shown **inline under the tolkbeurt** (`plaatsSignaleringen()` in app.js, anchored on channel + ms), with both audio fragments and provenance; no mandatory judgement. **UI text never names the interpreter as cause** ("Niet teruggevonden in de vertaling"): a signalering may come from ASR. What goes into the verslag is decided later, in the verslag phase. Provenance in `recordings/session_<id>.tolkcontrole.jsonl` (append-only: model, provider, external or not, prompt version, transcript hash, raw answer). An unreadable answer is a failure, never "0 signaleringen". A comparison counts only for the text it was run on: on every GET the stored source is compared with the current text (`tolkcontrole.Huidig`), so a correction, Ververs, resumed recording or language change marks it **"Verouderd"** (also while it is still running) — it stays visible and in the history (`GET .../tolkcontrole/historie`), and a new one only starts on the button. Deleting a session removes every `session_<id>…` file (`session_files.py`) and is refused while a recording, Ververs or comparison still runs. Live checking during the hearing was dropped (2026-12-12): not reliable enough.

### Contextcontrole (optional, since 2026-12-22; fase 1+2)

`whisperlivekit/contextcontrole.py` (turns, question, validation, linking, run, derived status),
`whisperlivekit/context_indeling.py` (deterministic categories; ar/fa word lists still to be checked by a
native speaker, so those languages are never one-click), `whisperlivekit/taalmodel/` (generic interface;
only the local OpenAI-compatible adapter is built; `profielen.json` holds the measured Gemma 4 31B
thinking profile). Off unless `--context-llm-url`/`--context-config` is set; external endpoints are refused
unless `--context-extern-toegestaan` (no fallback, ever). Starts by itself after every successful Ververs
(`_run_refresh` → `_context_aanvragen`), one background worker, pauses while any channel streams or a
Ververs runs. In `advies` proposals stay open until handled and only Ververs re-analyses; only in `automatisch` a correction makes neighbours stale and re-queues. Append-only
`recordings/session_<id>.context.jsonl`; decisions only in `corrections.jsonl` (`contextvoorstel` on a
correction, event type `contextvoorstel` besluit `genegeerd`); status derived per GET
(`contextcontrole.annoteer` in `_corrected_transcript`), a stale proposal is refused. An open proposal is an
ordinary attention point (`segment_status`: `aandacht_context`), never text elsewhere. Vaststellen freezes a
byte prefix of the context file (`context_bytes`, manifest `context`), verify checks it. UI: detail panel
only (`contextVoorstelHtml` in app.js), quiet progress in the vaststelling bar. Tests:
`tests/test_context_indeling.py`, `tests/test_taalmodel.py`, `tests/test_contextcontrole.py`,
`tests/test_server_contextcontrole.py`; manual/screenshots: `python tests/browser_context_server.py 8766 1.5 [automatisch]`.
API: `docs/API.md`; FO §13.9.

**Modes (since 2026-12-23):** `--context-modus uit|advies|automatisch`, default `advies`; stored per run
(`run_gestart.modus`, `auto_versie`), so a setting change never alters an earlier run or a vastgesteld
version. `automatisch` (test environments only until validated + user approval, ADR-003) applies every
current, validly linked proposal with replacement text — names, woordvorm, persons, numbers, negations
included — derived per GET in `annoteer` (`seg["context_auto"]`); text order human > automatic > machine
(`segment_status.effective_text`); the model only ever sees `tekst_zonder_context`. Critical changes stay
`aandacht_context`. Revert = human decision `teruggedraaid` (`POST .../context/{vid}/terugdraaien`), blocks
auto on that segment. Practice report `GET .../context/rapport` (behaviour apart from judged quality; not
reverted ≠ correct). Report appendix + `⟦herkend: …⟧` in the vertaalvergelijking. `init.sh`:
`CONTEXT_LLM_URL` + `CONTEXT_MODUS` or `$WORKSPACE/.trivias_context_modus`.

### Technical log

`whisperlivekit/server_logging.py`: one size-limited log file (`TRIVIAS_LOG_FILE`), written on a background thread. By default INFO **without any spoken text**; wrap speech in INFO+ log lines in `spoken()` (`tests/test_server_logging.py` checks this). `TRIVIAS_DEBUG_LOG=1` (on the pod: `touch /workspace/.trivias_debug_log`) logs everything including speech — test recordings only. The audit log (`auth.py`) is separate.

### Model sharing

Models are loaded once into `TranscriptionEngine` (singleton per server process). Each WebSocket connection gets its own `DecoderState` (session-scoped beam state, buffers, timing) but shares the underlying model weights.

## Important CLI Parameters

| Parameter | Default | Notes |
|-----------|---------|-------|
| `--model` | `base` | tiny / small / medium / large-v3 |
| `--language` | `auto` | ISO 639-1 code or `auto` |
| `--frame-threshold` | `25` | AlignAtt sensitivity; lower = lower latency. **Ignored by TriviasServer**: `live_frame_threshold` in `simul_whisper/config.py` (40) is used. `TRIVIAS_LIVE_MIN_STEP_S` (0.5) = minimum new audio per live decode step. Compare settings with `tests/e2e/live_replay.py` |
| `--audio-max-len` | `30.0` | Live buffer cap in seconds |
| `--backend-policy` | `simulstreaming` | `simulstreaming` or `local_agreement` |
| `--backend` | `auto` | `faster-whisper` / `mlx-whisper` / `whisper` / `openai-api` |
| `--diarization` | off | Enable speaker identification |
| `--diarization-backend` | `sortformer` | `sortformer` (2025) or `diart` (legacy) |
| `--pcm-input` | off | Raw PCM (s16le) instead of WebM |
| `--no-vad` / `--no-vac` | off | Disable voice detection / controller |
| `--llm-backend-url` | none | OpenAI-compatible LLM endpoint for the **tolkcontrole** (`whisperlivekit/tolkcontrole.py`): on-prem vLLM/Ollama or the customer's own model (e.g. ChatIND). `scripts/init.sh`: `TOLK_LLM=openai TOLK_LLM_URL=… TOLK_LLM_MODEL=…`. Small models (8B–30B) failed the measurement; see `scripts/tolkcontrole/README.md`. |
| `--llm-model` | none | Model name as known to the LLM endpoint. With `--llm-provider anthropic` the default is `claude-opus-5-5`. |
| `--llm-api-key` | none | API key for the LLM endpoint, if required (Claude: or `ANTHROPIC_API_KEY`). |
| `--llm-provider` | `openai` | `openai` (any OpenAI-compatible endpoint) or `anthropic` (Claude, cloud). |
| `--llm-extern` | off | Explicit opt-in that the model runs off this machine. **Required for `anthropic`**; recorded per run in the provenance (`extern`). Demo with fictitious hearings only. `init.sh`: `TOLK_LLM=claude` (needs `ANTHROPIC_API_KEY`). |
| `--context-llm-url` | none | OpenAI-compatible endpoint for the **contextcontrole** (`whisperlivekit/contextcontrole.py`); with no `--context-llm-model` the measured profile `gemma-4-31b-nadenken` is used. Or `--context-config <json>` with provider/endpoint/profiel/model/sleutel_env/intern_netwerk/extern_toegestaan. |
| `--context-modus` | `advies` | `uit` / `advies` / `automatisch` (contextcontrole). `automatisch` only in a test environment until validated and approved (ADR-003). |
| `--context-extern-toegestaan` | off | Customer-environment opt-in for an endpoint off this machine/intern network (`--context-intern-netwerk` lists internal hosts/CIDRs). Without it such an endpoint is refused; never a fallback. |

## Docs

- `docs/architecture/ADR-001-audio-first-evidence-model.md` — **the audio-first evidence model**: why this architecture exists, its binding invariants, and the table of known provenance gaps with the point at which each is due to be closed
- `docs/FO.md` — **Functioneel Ontwerp** — authoritative functional specification for this project; read this before making feature decisions
- `docs/API.md` — WebSocket protocol and JSON message schema
- `docs/technical_integration.md` — embedding WLK without FastAPI
- `docs/default_and_custom_models.md` — model selection and quantization
- `DEV_NOTES.md` — benchmarks and tuning notes
