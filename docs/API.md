# WhisperLiveKit WebSocket API Documentation

> !! **Note**: The new API structure described in this document is currently under deployment. 
This documentation is intended for devs who want to build custom frontends.

WLK provides real-time speech transcription, speaker diarization, and translation through a WebSocket API. The server sends incremental updates as audio is processed, allowing clients to display live transcription results with minimal latency.

---

## Incoming Audio (Client → Server)

### Default contract (generic WLK)

Binary WebSocket messages are raw audio bytes, sent as-is to the server. With `--pcm-input`, this is raw s16le PCM (16kHz, mono, no framing, no headers) — see `docs/technical_integration.md`. This applies to the generic WLK server. **The Trivias server (`TriviasServer.py`) in PCM mode accepts only the framed protocol below** (since 2026-12-21, the timeline): an unframed connection is closed with **4400**.

### Trivias: framed PCM with recording numbers (timeline)

Design: `docs/reviews/2026-12-21-voorstel-tijdlijn-v2.md`. PCM mode only; WebM is not supported.

**Handshake.** `/asr` or `/ws` with `?gate_framed=1&reeks=<uuid>&pagina=<uuid>` (plus `session_id`, `channel_id`, `lang`, optionally `ctx_rate`). `reeks` identifies one *opnamereeks*: one continuous run of the microphone in one page, so a page refresh or a new microphone start is always a new reeks. `pagina` identifies the page (its `performance.now()` clock). Missing or malformed → close **4400**. The `config` reply carries `"reeks_nr"` (small number the server assigns per channel; the log maps it to the UUID) and `"volgend_nr"` (the next recording number the server expects for this reeks; 0 for a new reeks).

**Audio frame** (binary, little-endian):

```
[1 byte flag][uint16 reeks_nr][uint32 opnamenummer][s16le PCM payload]
```

- flag `0x00` = ASR-closed, `0x01` = ASR-open (anti-leak gate). **The flag never affects what gets written to the session WAV** — the server always records 100% of the received audio, per the audio-is-authoritative principle. Gate-closed samples are zeroed only in the copy used for VAD/live/batch transcription.
- `opnamenummer` = index of the first 16 kHz sample of this frame within the reeks, assigned at capture. It does not change when the frame is buffered or resent. Max ~74 h per reeks.
- The server (`whisperlivekit/opname_ontvangst.py`) writes each sample exactly once: contiguous → WAV; a jump forward → exact, recorded sample loss (no silence is inserted); already written and identical → counted as duplicate; already written but different → stored apart (`session_<id>_<ch>.apart.pcm`) and logged as conflict; frames of an older or unknown reeks, or late frames inside an earlier gap → stored apart. Nothing is ever silently dropped or written twice.

**Control messages** (binary, 1 byte): `0x02` = pause-flush (close the current live segment and batch window without ending the session), `0x03` = WAV flush. Empty binary message = Stop.

**Text messages** (JSON), all recorded in `recordings/session_<id>.tijdlijn.jsonl`:

- `{"type":"anker", reeks_nr, nr, pagina_id, ctx_frame, ctx_rate, ots_ctx, ots_perf, out_lat_ms, in_lat_ms, perf_ontvangst, blok_ms, breuk, spoor}` — time anchor: recording number `nr` was at AudioContext frame `ctx_frame`; `ots_*` is `AudioContext.getOutputTimestamp()`. `breuk: true` = the context frame jumped (pause). Sent at the first block whose context frame is reliable (the worklet does not pass on the frame of its very first `process()` call: Chrome reports a stale `currentFrame` there), 0.25 s and 1 s later (`getOutputTimestamp`/`outputLatency` are not yet stable right after a start or pause), then every 5 s, and after a jump (again with the two early anchors); resent after reconnecting (duplicates are ignored). `spoor` (Chrome/Edge, else `null`): raw `MediaStreamTrack.stats` — `{totaal, geleverd, lat_ms, gem_lat_ms, rate}`; logged for F4, not used by the timeline calculation.
- `{"type":"klok_ping","b":<perf ms>}` → server replies `{"type":"klok_pong","b","s_mono_ms","server_id"}`; the client then reports `{"type":"klok", pagina_id, b_verzonden, b_ontvangen, s_mono_ms_pong, server_id_pong}`. Three pings on connect and every 15 s; this also keeps the connection alive during a pause (no silence is written).
- `{"type":"pauze","fase":"start"|"eind", perf_ms, pagina_id}`, `{"type":"kanaal_stop","reden", perf_ms, pagina_id}`.

From this log `whisperlivekit/tijdlijn.py` computes per channel which WAV stretch belongs to which session time (`sessie_van_ms`/`sessie_tot_ms`), with an uncertainty and a source (`gemeten` / `systeemklok` / `onbekend`), and every interruption: `ontbreekt` (missing audio; `exact` within one reeks, `berekend` between reeksen, `onbekend` without reliable anchors), `pauze`, `nog_niet_gestart`, `gestopt`. Live and "Ververs" never decode across a seam (missing audio, new reeks, pause).

### Timeline in the REST API (Trivias, F3)

Three times are kept apart: **kanaaltijd** (ms in one channel's WAV; the key to the audio, unchanged), **sessietijd** (ms since the start of the session, pauses and interruptions included) and **kloktijd** (wall clock = `begin_utc_ms` + sessietijd).

- **Boundaries.** A point in time belongs to one stuk (WAV stretch). A *begin* point at a seam belongs to the stuk after it, an *end* point to the stuk before it, so a segment that ends exactly at an interruption ends before it (`tijdlijn.kanaal_interval_naar_sessie`). Anchor recording numbers may be fractional (browser 48 → 16 kHz: 42.67 per block); a stuk starts at the first whole sample.
- `GET /sessions/{id}/transcript?channel_id=all` — every segment keeps `start_ms`/`end_ms` (kanaaltijd) and gets `sessie_start_ms`, `sessie_end_ms`, `tijd_onzekerheid_ms`, `tijd_bron` (`gemeten`/`systeemklok`/`kanaaltijd`/…), `tijd_onbekend`, `over_onderbreking`. Segments are ordered on sessietijd; a segment without a known session time comes after the previous segment of its channel and has `tijd_onbekend: true`. `duration_ms` = session length. New fields: `tijdlijn` = `{versie, tijdlijn_sha256, zonder_logboek, begin_utc_ms, sessie_eind_ms, pauzes: [{sessie_van_ms, sessie_tot_ms}], kanalen: {ch: {vakken: [{soort, sessie_van_ms, sessie_tot_ms, …}], tijd_onbekend: […]}}, waarschuwingen}` — `soort` is `opgenomen` (audio exists; may be recorded silence), `pauze`, `ontbreekt`, `opname_onderbroken`, `gestopt_en_hervat`, `nog_niet_gestart`, `gestopt`; and `ververs_verouderd` (reason, or null) when the definitive transcript was made with other seams than the timeline gives now (vaststellen is then refused with 409). Sessions without a timeline log: `zonder_logboek: true`, sessietijd = kanaaltijd.
- `GET /audio-mix/{id}?channels=…&start_ms=…&end_ms=…&tijd=sessie` — mix on **sessietijd**: each channel contributes the WAV stretches the timeline places in that window; where a channel has no audio (pause, missing audio, not started) the mix is silent. That silence exists only in the playback mix, never in a WAV. Default `tijd=kanaal` (old behaviour). `GET /audio/{id}/{ch}?start_ms&end_ms` stays on kanaaltijd (one channel's WAV).
- `GET /sessions/{id}/speech_regions?channels=…&tijd=sessie` — speech regions on sessietijd, split at seams.
- `GET /sessions/{id}/gehoorverslag` — each line `[kloktijd · verstreken sessietijd]` ("ca." when uncertainty ≥ 1 s or only the system clock; "tijd onbekend"), pauses and interruptions as lines at their place in time; a long stretch without text is "zonder tekst; de opname liep door" (recorded silence), never "pauze".
- **Vertaalvergelijking.** Turns are ordered on sessietijd; when the order of two turns of different channels is not certain (their uncertainties overlap) the turn gets `volgorde_onzeker` and an "alsnog vertaald" link is only made if the later turn is certainly later (else `alsnog_onzeker`). Segments with unknown time are left out and counted (`weggelaten_tijd_onbekend`). The run records `tijdlijn_sha256` and `volgorde_sha256`; a changed order with unchanged text makes the comparison `verouderd: "tijdlijn"`.
- **Vaststellen.** The manifest gets `tijdlijn: {overzicht, berekening (full timeline incl. versie + tijdlijn_sha256), logboek: {bytes, sha256} of the log as it was, apart: {ch: {bytes, sha256}}}`; frozen segments carry the session-time fields. `GET /sessions/{id}/verify` also returns `tijdlijn: {logboek: ok|ontbreekt|ingekort|GEWIJZIGD, tijdlijn: ok|GEWIJZIGD|niet te controleren, apart: {…}, ok}`: the log may grow (append-only) but its first `bytes` must be unchanged, and the timeline recomputed from that prefix and the current WAVs must give the same hash.

### Processing status, technical quality and human review (Trivias, since 2026-12-22)

Three separate things, each with one owner (`whisperlivekit/segment_status.py`; design in
`docs/reviews/2026-12-22-voorstel-scheiding-verwerking-kwaliteit-beoordeling.md`):

- **Text fields.** `text_live` = live output; `text_batch` = the actual batch output, *also when it was
  rejected or replaced by a marker* (evidence, only in the channel JSON); `text_final` = the only
  machine text the product uses (screen, report, translation, vertaalvergelijking, AI). The `all`
  transcript endpoint strips `text_batch`.
- **`verwerking`** (segment, written by the server): `{stap: live_voorlopig|live_afgerond|batch|ververs,
  herkomst_tekst: live|batch|ververs|markering, run_id?, batch_job?, fout?: {stap, reden}}`. Also in
  `segment_update` messages during live streaming.
- **`kwaliteit`** (segment, written by the automatic check): `{regels_versie, oordeel:
  geen_bijzonderheden|aandacht, reden, redenen, gevolg: tekst_gebruikt|tekst_vervangen, signalen}`.
  Missing = **onbekend**, never "fine". The check itself (`gate_batch_sentence`/`evaluate_batch_segment`)
  is unchanged; reason codes: spraak_zonder_tekst, bekend_verzinsel, tweede_luisterronde, los_fragment, lege_uitvoer,
  onzekere_herkenning, herhaling, te_weinig_tekst, geen_spraak_kans, overig. `regels_versie`
  `kwaliteit-2` (since 2026-12-22) adds `spraak_zonder_tekst`: in the definitive transcript (Ververs,
  manual and automatic after Stop) a stretch with speech for which no usable text was recognised gets
  a marker row `[geen betrouwbare tekst]` (`herkomst_tekst: markering`, `text_batch: ""`) instead of
  disappearing, so it stays listenable and countable. Ververs also merges nearby second-listen
  (coverage) pieces into one decode window; settings, version and counters per channel in `meta.json`
  → `refresh.models.<channel>.coverage` (`chunked_vad.coverage_merge_settings()` + `tellers`).
- **Human review** lives only in the correction layer: `POST /sessions/{id}/corrections` with
  `kind: "akkoord"` (text unchanged, "listened, correct"), `"geen_spraak"`, or a corrected `new_text`.
  Each event stores `bij_beoordeling: {run_id, kwaliteit, kwaliteit_reden}`. Akkoord is refused on a
  marker and on an already reviewed segment.
- **Derived `status`** per text segment in `GET /sessions/{id}/transcript?channel_id=all`:
  `{tekst, markering, definitief, verwerking, kwaliteit, kwaliteit_reden, beoordeling:
  niet_beoordeeld|akkoord|gecorrigeerd|conflict, beoordeeld_door, beoordeeld_op, aandachtspunt, uitleg,
  vinkje}`. `aandachtspunt` = conflict, or a definitive (Ververs) segment that nobody reviewed and whose
  quality is aandacht/onbekend. `vinkje` is true **only** after a human action.
- **Vaststellen** manifest `trivias.vaststelling/2`: per segment `verwerking, kwaliteit,
  kwaliteit_reden, kwaliteit_regels, run_id, beoordeling, aandachtspunt`; top-level `beoordeling:
  {aandachtspunten_open, akkoord, gecorrigeerd, technisch_aandacht, kwaliteit_onbekend}`. Vaststellen
  does not mean every segment was listened to.
- **AI input** (`segment_status.ai_invoer()`): effective text (with corrections) plus `ai_kenmerk`
  technisch_ongemarkeerd / technisch_onzeker / kwaliteit_onbekend / menselijk_bevestigd /
  menselijk_gecorrigeerd. Never `text_batch`; uncertain text is marked, never left out.

### Contextual transcription check (Trivias, optional, since 2026-12-22)

`whisperlivekit/contextcontrole.py` + `whisperlivekit/taalmodel/` (design:
`docs/reviews/2026-12-22-voorstel-contextcontrole.md`, build report
`docs/reviews/2026-12-22-contextcontrole-fase1-2.md`). Off unless the customer environment configures a
model (`--context-llm-url` / `--context-config`); when off, interrupted or unavailable everything else
behaves exactly as without it.

- **Starts by itself** after every successful Ververs (manual and automatic after Stop), in the background
  (one worker per server; recording, live and Ververs go first: no new model questions while a channel is
  streaming or a Ververs runs). In mode `automatisch` only (since 2026-12-25), a correction or undo re-queues the session after a quiet period;
  only questions whose input changed go to the model (`vraag_sleutel` = model key + prompt version +
  question; a reused answer is logged as `hergebruikt_van`). A new Ververs, Vaststellen, deletion or
  switching the module off stops a running analysis. Never started from the client.
- **Per turn** (consecutive segments of one channel), with 3 turns before and 3 after **of the same
  channel** as context. Only the spoken text and the language/role go to the model: no audio, no session,
  segment or case ids, no user names, no raw batch text (pseudonymisation of the spoken text itself is a
  later requirement for external processing). Segments with a human decision or a marker are not assessed.
- **Model output is validated** (strict JSON, max 5 items, length limits, no markup); a remark whose
  quoted piece cannot be placed exactly once in the turn is kept but not shown; an unreadable answer is a
  failure, never "no remarks".
- **`GET /sessions/{id}/context`** → `{status: uit|geen|wachtrij|bezig|klaar|mislukt|afgebroken, aan,
  run_id, trigger, beoordeeld, totaal, voorstellen, nog_ongeveer_s?, gepauzeerd?, opnieuw_gepland?, fout?,
  reden?, taalmodel: {provider, adapter,
  verwerkingswijze, extern, model, revisie, profiel, instellingen}}`. No URL or key, ever. `voorstellen`
  counts the shown proposals of this run so far: each answered turn is in the transcript response
  immediately, so the UI reloads when this number changes. `nog_ongeveer_s` is a rough estimate, null until
  three questions were answered by the model. `opnieuw_gepland`: a re-check after a correction (status still
  `klaar`) or a retry after a failure is waiting. Already answered questions come first in a re-check.
- **Derived per segment** in `status.context` of `GET /sessions/{id}/transcript?channel_id=all`:
  `{status: open|genegeerd|overgenomen|zelf_gecorrigeerd|verouderd|mislukt|geen, voorstellen: [{voorstel_id,
  categorie: betekenis|naam|kritiek|signalering, soort, overneembaar, stuk: {tekst, van, tot}, voorstel,
  kop, uitleg, soort_tekst, status, verouderd?: [reasons], overname_tekst? (open + overneembaar only),
  mogelijk_tekst? (open, not overneembaar), run_id}], herkomst: {run_id, prompt_versie, indeling_versie,
  taalmodel, context, hergebruikt}}`. `status.aandacht_technisch` / `status.aandacht_context` say why a
  segment is an attention point (one point, never counted twice). Notation-only differences and
  unplaceable remarks are kept in the file but not shown. Status is derived on every GET, never stored.
- **Accepting**: `POST /sessions/{id}/corrections` with `contextvoorstel_id` and `besluit: overgenomen`
  (`new_text` must equal `overname_tekst`; refused with 409 when the proposal is no longer open, 400 for
  a `kritiek` proposal) or `besluit: zelf_gecorrigeerd` (any text). The event stores
  `contextvoorstel: {voorstel_id, context_run_id, besluit}`.
- **Ignoring**: `POST /sessions/{id}/context/{voorstel_id}/negeren` → correction-layer event
  `{type: contextvoorstel, besluit: genegeerd}`. Not an akkoord: a technical attention point on the same
  segment stays open, no ✓. Undo via `POST /sessions/{id}/corrections/{event_id}/undo`. The `voorstel_id`
  is content-addressed, so the decision survives later runs.
- **Stale**: a proposal lapses (`verouderd` with reasons) when the recognised text of its own segment, the
  turn grouping, the language or a human decision on that segment changed. A change in the surrounding text
  only makes it lapse in mode `automatisch`, or when the proposal crosses a segment boundary; an advice stays
  until the employee handles it or a Ververs brings a new analysis. A second proposal on a segment the employee
  corrected stays open while its piece still occurs exactly once in the corrected text (`stuk`, `overname_tekst`
  then refer to that text); `akkoord` and `geen_spraak` close the whole segment. No ✓ while one is open.
- **Effect elsewhere**: only accepted or own corrections change the text. Open proposals never reach the
  report, translation, vertaalvergelijking or AI as text; an open context point gives `[controleer de
  audio]` in the report and `ai_kenmerk: technisch_onzeker` plus `context_signaal` (category only) in
  `ai_invoer()`. `gehoorverslag_verouderd` in the transcript response says a correction was made after
  the last generated report.
- **Vaststellen** is never blocked by open context points. The manifest gets `context: {bestand: {bytes,
  sha256}, runs, tellingen}` and per segment `context_status, aandacht_context, contextvoorstel_id`; a
  vastgesteld version reads only that prefix of the context file, so a later analysis cannot change it;
  `GET /verify` reports `context: ok|GEWIJZIGD|ontbreekt`.
- **Long turns** (one speaker without interruption, > 250 characters) are asked in pieces of whole segments,
  each with the pieces around it as context; ordinary turns stay whole.
- **Storage**: append-only `recordings/session_<id>.context.jsonl` (`run_gestart`, `beurt_beoordeeld`,
  `beurt_mislukt`, `run_klaar|run_mislukt|run_afgebroken`), deleted with the session; after deletion
  nothing more is written.
- **External processing** is refused unless `--context-extern-toegestaan` (customer-environment level);
  there is never an automatic fallback to another provider. Only the local (OpenAI-compatible) adapter is
  built; Anthropic/OpenAI/customer-platform adapters exist in the design only.

#### Mode `automatisch` (since 2026-12-23; test environments until validated, ADR-003)

`--context-modus uit|advies|automatisch` (default `advies`; `init.sh`: `CONTEXT_MODUS` or
`$WORKSPACE/.trivias_context_modus`). The mode is recorded **per run** in `run_gestart` (`modus`,
`auto_versie`: `auto-1`), so changing the setting never changes the effect of an earlier run.

- **What is applied**: in a run with `modus: automatisch` every current, validly linked proposal with a
  replacement text (`categorie` betekenis, naam or kritiek; notation-only, signalering and unplaceable
  remarks never) is applied to the machine text, names, word forms, persons, numbers and negations
  included. Overlapping proposals: left to right, an overlapping one is skipped (stays visible, status
  `open`). No extra model questions, no extra rules. The model only ever sees the machine text (or a
  human correction), never automatically adjusted text.
- **Order of text**: human correction > automatic context correction > machine text. `text_final` /
  `text_batch` in the files never change; the adjusted text is derived per GET.
- **Per segment** (`status` of `GET .../transcript`): `tekst` = adjusted text; `context_auto: {tekst,
  herkend, voorstellen, kritiek, run_id, modus, auto_versie, wijzigingen: [{voorstel_id, herkend,
  aangepast, categorie, soort}]}` (null when not applied, reverted, or after any human decision on the
  segment); `context.status: automatisch`; proposal status `automatisch`. An automatic change with a
  `kritiek` proposal stays an attention point (`aandacht_context`); no confirmation is required.
- **Revert**: `POST /sessions/{id}/context/{voorstel_id}/terugdraaien` `{expected_text}` → correction-layer
  event `{type: contextvoorstel, besluit: teruggedraaid, original_text, context_auto}`; 409 when the
  shown text changed or the change is no longer current. The recognised text applies again and nothing
  on that segment is adjusted automatically any more (status `teruggedraaid`; no ✓). Undo via
  `/corrections/{event_id}/undo`. A correction or `akkoord` on the segment stores what was automatically
  shown in `bij_beoordeling.context_auto`.
- **Practice report**: `GET /sessions/{id}/context/rapport` → `{modus, run_id, taalmodel, gedrag:
  {niet_beoordeeld, teruggedraaid, akkoord_op_aanpassing, gecorrigeerd_naar_herkend, anders_gecorrigeerd}
  (each {aantal, per_categorie}), kwaliteit_volgens_medewerker: {juist, onjuist, deels, niet_beoordeeld,
  toelichting}, advies, aandachtspunten}`. Counts only, no text. "Not reverted" is never counted as correct.
- **Elsewhere**: report, translation and AI use the adjusted text. The report gets a cover line and an
  appendix "automatische aanpassingen op basis van de context" (time, speaker, recognised, adjusted);
  `ai_invoer()` gives `ai_kenmerk: contextueel_aangepast` plus `herkend`, and the vertaalvergelijking
  puts `⟦herkend: …⟧` after such a part (with an explanation line that is only added when present, so the
  measured prompt is unchanged otherwise). A finished automatic run makes an earlier report stale.
- **Vaststellen**: the manifest stores `context_auto` per segment and `modus`/`auto_versie` per run; the
  vastgesteld version reads only the frozen prefix of the context file, so a new model, setting or run
  cannot change it.

### Stop vs. connection loss, and resuming (Trivias)

- **Stop** = an empty binary message. The server finalizes the session (last batch window, WAV closed), sends `{"type": "ready_to_stop"}` and then **closes the WebSocket itself**. Once every channel of the session has stopped this way, the server runs "Ververs" (full rebuild from the WAV) automatically; poll `GET /sessions/{id}/refresh_status` → `{"status": "idle|running|done|failed", "trigger": "manual|auto_after_stop", "started_at", "finished_at", "duration_s", "error"}`. A manual `POST /sessions/{id}/refresh_transcript` while one is running returns **409** `{"status": "running"}`. Disable the automatic run with `TRIVIAS_AUTO_REFRESH=0`.
- **Connection loss** = the socket closes without the empty message. The server does **not** end the session: the channel's processor (WAV writer, batch bookkeeping) stays alive for `TRIVIAS_RECONNECT_GRACE_S` (default 300 s) and `meta.json` records `connection.<channel>.state = "onderbroken"`; the connection change is logged in the timeline. After the grace period the channel is finalized as on Stop (no automatic "Ververs" unless the other channels stopped deliberately).
- **Resume** = reconnect with the same `session_id` + `channel_id`, the same `reeks`/`pagina` and `?resume=1`. The `config` message carries `"resumed": true` and `"volgend_nr"`; the client resends every frame from that recording number (it keeps the last ~2 min of sent audio for this) plus its anchors, then continues live. A refreshed page resumes with a **new** reeks: the server records a seam and computes the interruption from the anchors. After a server restart the position is recovered from the timeline log plus the actual WAV length. Nothing to resume → close **4404**.
- The incremental transcript (as it was before the first "Ververs") is kept in `recordings/incremental/`; read it with `GET /sessions/{id}/transcript?channel_id=<ch>&version=incremental`.
- **Languages:** `/ws?lang=..&lang2=..` accepts only the officially supported languages in `whisperlivekit/supported_languages.py` (currently `nl en ar ar_ma ar_dz fa tr`; a language is added only after we have picked and tested a model for it ourselves). Any other value → the server refuses the WebSocket handshake (the client sees HTTP **403**; close code 4422 is not delivered because the connection was never accepted) before a session or WAV is created. The server log says `kanaal geweigerd: taal niet ondersteund`.

---

## Legacy API (Current)

### Message Structure

The current API sends complete state snapshots on each update (several time per second)

```typescript
{
  "type": str,
  "status": str,
  "lines": [
    {
      "speaker": int,
      "text": str,
      "start": float,
      "end": float,
      "translation": str | null,
      "detected_language": str
    }
  ],
  "buffer_transcription": str,
  "buffer_diarization": str,
  "remaining_time_transcription": float,
  "remaining_time_diarization": float
}
```

---

## New API (Under Development)

### Philosophy

Principles:

- **Incremental Updates**: Only updates and new segments are sent
- **Ephemeral Buffers**: Temporary, unvalidated data displayed in real-time but overwritten on next update, at speaker level


## Message Format


```typescript
{
  "type": "transcript_update",
  "status": "active_transcription" | "no_audio_detected",
  "segments": [
    {
      "id": number,
      "speaker": number,
      "text": string,
      "start_speaker": float,
      "start": float,
      "end": float,
      "language": string | null,
      "translation": string,
      "words": [
        {
          "text": string,
          "start": float,
          "end": float,
          "validated": {
            "text": boolean,
            "speaker": boolean,
          }
        }
      ],
      "buffer": {
        "transcription": string,
        "diarization": string,
        "translation": string
      }
    }
  ],
  "metadata": {
    "remaining_time_transcription": float,
    "remaining_time_diarization": float
  }
}
```

### Other Message Types

#### Config Message (sent on connection)
```json
{
  "type": "config",
  "useAudioWorklet": true / false
}
```

#### Ready to Stop Message (sent after processing complete)
```json
{
  "type": "ready_to_stop"
}
```

---

## Field Descriptions

### Segment Fields

| Field | Type | Description |
|-------|------|-------------|
| `id` | `number` | Unique identifier for this segment. Used by clients to update specific segments efficiently. |
| `speaker` | `number` | Speaker ID from diarization (1, 2, 3...). `-1` = no speaker known (diarization off). Special value `-2` indicates silence. |
| `text` | `string` | Validated transcription text for this update. Should be **appended** to the segment's text on the client side.  |
| `start_speaker` | `float` | Timestamp (seconds) when this speaker segment began. |
| `start` | `float` | Timestamp (seconds) of the first word in this update. |
| `end` | `float` | Timestamp (seconds) of the last word in this update. |
| `language` | `string \| null` | ISO language code (e.g., "en", "fr"). `null` until language is detected. |
| `translation` | `string` | Validated translation text for this update. Should be **appended** to the segment's translation on the client side. |
| `words` | `Array` | Array of word-level objects with timing and validation information. |
| `buffer` | `Object` | Per-segment temporary buffers, see below |

### Word Object

| Field | Type | Description |
|-------|------|-------------|
| `text` | `string` | The word text. |
| `start` | `number` | Start timestamp (seconds) of this word. |
| `end` | `number` | End timestamp (seconds) of this word. |
| `validated.text` | `boolean` | Whether the transcription text has been validated. if false, word is also in buffer: transcription |
| `validated.speaker` | `boolean` | Whether the speaker assignment has been validated. if false, word is also in buffer: diarization |
| `validated.language` | `boolean` | Whether the language detection has been validated. if false, word is also in buffer: translation |

### Buffer Object (Per-Segment)

Buffers are **ephemeral**. They should be displayed to the user but not stored permanently in the frontend. Each update may contain a completely different buffer value, and previous buffer is likely to be in the next validated text.

| Field | Type | Description |
|-------|------|-------------|
| `transcription` | `string` | Pending transcription text. Displayed immediately but **overwritten** on next update. |
| `diarization` | `string` | Pending diarization text (text waiting for speaker assignment). Displayed immediately but **overwritten** on next update. |
| `translation` | `string` | Pending translation text. Displayed immediately but **overwritten** on next update. |


### Metadata Fields

| Field | Type | Description |
|-------|------|-------------|
| `remaining_time_transcription` | `float` | Seconds of audio waiting for transcription processing. |
| `remaining_time_diarization` | `float` | Seconds of audio waiting for speaker diarization. |

### Status Values

| Status | Description |
|--------|-------------|
| `active_transcription` | Normal operation, transcription is active. |
| `no_audio_detected` | No audio has been detected yet. |

---

## Update Behavior

### Incremental Updates

The API sends **only changed or new segments**. Clients should:

1. Maintain a local map of segments by ID
2. When receiving an update, merge/update segments by ID
3. Render only the changed segments

### Language Detection

When language is detected for a segment:

```jsonc
// Update 1: No language yet
{
  "segments": [
    {"id": 1, "speaker": 1, "text": "May see", "language": null}
  ]
}

// Update 2: Same segment ID, language now detected
{
  "segments": [
    {"id": 1, "speaker": 1, "text": "Merci", "language": "fr"}
  ]
}
```

**Client behavior**: **Replace** the existing segment with the same ID.

### Buffer Behavior

Buffers are **per-segment** to handle multi-speaker scenarios correctly.

#### Example: Translation with diarization and translation

```jsonc
// Update 1
{
  "segments": [
    {
      "id": 1,
      "speaker": 1,
      "text": "Hello world, how are",
      "translation": "",
      "buffer": {
        "transcription": "",
        "diarization": " you on",
        "translation": "Bonjour le monde"
      }
    }
  ]
}


// ==== Frontend ====
// <SPEAKER>1</SPEAKER>
// <TRANSCRIPTION>Hello world, how are <DIARIZATION BUFFER> you on</DIARIZATION BUFFER></TRANSCRIPTION>
// <TRANSLATION><TRANSLATION BUFFER>Bonjour le monde</TRANSLATION BUFFER></TRANSLATION>


// Update 2
{
  "segments": [
    {
      "id": 1,
      "speaker": 1,
      "text": " you on this",
      "translation": "Bonjour tout le monde",
      "buffer": {
        "transcription": "",
        "diarization": " beautiful day",
        "translation": ",comment"
      }
    },
  ]
}


// ==== Frontend ====
// <SPEAKER>1</SPEAKER>
// <TRANSCRIPTION>Hello world, how are you on this<DIARIZATION BUFFER>  beautiful day</DIARIZATION BUFFER></TRANSCRIPTION>
// <TRANSLATION>Bonjour tout le monde<TRANSLATION BUFFER>, comment</TRANSLATION BUFFER><TRANSLATION>
```

### Silence Segments

Silence is represented with the speaker id = `-2`:

```jsonc
{
  "id": 5,
  "speaker": -2,
  "text": "",
  "start": 10.5,
  "end": 12.3
}
```
