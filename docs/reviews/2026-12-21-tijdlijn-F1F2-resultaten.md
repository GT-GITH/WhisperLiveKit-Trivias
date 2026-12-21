# Tijdlijn F1 + F2 — resultaten en resterende beperkingen

Datum: 21-12-2026 · Branch `feature/tijdlijn` (vanaf `feature/nulmeting`) · Ontwerp:
`2026-12-21-voorstel-tijdlijn-v2.md` · Alleen PCM-modus, geen WebM, geen migratie van oude opnames.
Geen GPU-pod gebruikt, anti-lek niet gewijzigd, geen testgegevens verwijderd, ASR-modellen, decodering en VAD
ongewijzigd.

## 1. Wat er gebouwd is

| Onderdeel | Bestand | Wat het doet |
|---|---|---|
| Logboek | `whisperlivekit/tijdlijn_log.py` | Append-only `recordings/session_<id>.tijdlijn.jsonl`; elke regel met versie, servermonotone klok, UTC en server-id. Leest afgebroken regels na een crash tolerant. |
| Ontvangst | `whisperlivekit/opname_ontvangst.py` | Elk frame draagt reeks-nr + opnamenummer. Schrijft elke sample precies één keer; bewaart wat afwijkt apart. |
| Rekenmodule | `whisperlivekit/tijdlijn.py` | Uit logboek + WAV-lengtes: per kanaal welke stukken WAV bij welke sessietijd horen (`sessie_van_ms`/`sessie_tot_ms`), met onzekerheid en herkomst; alle onderbrekingen; de naden voor ASR; hash. |
| Server | `whisperlivekit/TriviasServer.py` | Nieuw handshake (`reeks`, `pagina`), kloksynchronisatie (`klok_ping`/`klok_pong`), naden live en in Ververs uit de tijdlijn, markeringen uit de tijdlijn. Oude gat-boekhouding (`interruptions`, `received_bytes`, `resume_restart`, `resume_lost_ms`) verwijderd. |
| Browser | `web_trivias/pcm_worklet.js`, `recorder_worker.js`, `app.js` | Opnamenummer bij de opname, tijdankers (start, elke 5 s, na een sprong = pauze), kloksynchronisatie elke 15 s, pauze en stop als gebeurtenis, nasturen vanaf het opnamenummer. De keep-alive die elke 15 s 100 ms stilte in de WAV schreef, is weg. |
| Testclient | `tests/e2e/run_e2e.py` | Zelfde protocol als de browser (frames, ankers, klok, nasturen, verse pagina = nieuwe reeks). |
| Documentatie | `docs/API.md`, `CLAUDE.md` | Protocol en tijdlijn beschreven. |

## 2. Onderscheid in onderbrekingen (aanvulling 1)

Elke onderbreking krijgt een `soort` en een `nauwkeurigheid`:

| Situatie | soort | nauwkeurigheid | Hoe bepaald |
|---|---|---|---|
| Sprong in opnamenummers binnen één reeks | `ontbreekt` | **`exact`** (+ `samples`) | Telling: verschil van opnamenummers. Onafhankelijk van klokken. |
| Overgang naar een andere reeks (pagina ververst, microfoon herstart) | `ontbreekt` / `gestopt_en_hervat` / `pauze` | **`berekend`** | Uit de tijdankers van beide reeksen, met onzekerheid. |
| Idem, maar over een serverherstart zonder paginabrug | idem | **`systeemklok`** (±2 s) | Alleen de systeemklok van de server verbindt de twee. |
| Te weinig betrouwbare ankers | idem | **`onbekend`**, `duur_ms = null` | Geen duur genoemd; markering zegt "duur onbekend". |
| Bewuste pauze | `pauze` | berekend | Pauzegebeurtenis uit de pagina + breuk-anker. |
| Later ingestapt / eerder gestopt | `nog_niet_gestart` / `gestopt` | berekend | Verschil met sessiebegin/-einde. |

**Reeksen blijven herkenbaar** na verversen of herstart: elke reeks heeft een UUID die de browser bij de
microfoonstart maakt; de server kent per kanaal een volgnummer toe en legt de koppeling UUID ↔ nummer vast in het
logboek. Na een serverherstart wordt de stand uit het logboek + de werkelijke WAV-lengte herbouwd.

## 3. Tijdankers en microfoonvertraging (aanvulling 2)

**Bronnenonderzoek.**
- `AudioContext.getOutputTimestamp()` koppelt de klok van de AudioContext aan `performance.now()` **aan de
  uitvoerkant** (luidspreker), niet aan de microfoon ([MDN](https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/getOutputTimestamp)).
  `outputLatency` en `baseLatency` beschrijven ook de uitvoerkant ([MDN](https://developer.mozilla.org/docs/Web/API/AudioContext/outputLatency),
  [web.dev](https://web.dev/articles/audio-output-latency)).
- Er is **geen web-API die de invoervertraging van een microfoon betrouwbaar geeft**. Chrome kan
  `MediaTrackSettings.latency` geven; wat daarin zit verschilt per platform en apparaat
  ([W3C WebRTC-log 2024](https://lists.w3.org/Archives/Public/public-webrtc-logs/2024Jul/0024.html)).
- `AudioData.timestamp` (MediaStreamTrackProcessor) is niet gespecificeerd als opnamemoment
  ([MDN](https://developer.mozilla.org/en-US/docs/Web/API/AudioData/timestamp),
  [W3C mediacapture-transform](https://www.w3.org/TR/mediacapture-transform)).

**Eigen meting** (ingebouwde browser, Chromium 156, Windows, 20 s, 777 metingen, zonder microfoon):
`getOutputTimestamp()` spreiding 0,6 ms, uitschieters tot 9,7 ms (de audiobuffer van 10 ms); contextklok vs.
paginaklok 3 ppm; `outputLatency` 32 ms, `baseLatency` 10 ms; de `latency`-eigenschap wordt ondersteund.
Gevolg: de minimale onzekerheid per anker is van 2 naar **10 ms** gezet.

**Hoe het opnamemoment nu benaderd wordt:** contextpositie → paginaklok via `getOutputTimestamp()`, min
`outputLatency`, min de invoervertraging als de browser die geeft (anders telt een marge van 20 ms mee in de
onzekerheid). Alle ruwe waarden staan in het logboek, zodat later een betere rekenregel mogelijk is.

**Onzekerheidsmodel** — wat meetelt:

| Bron | Hoe | Grootte |
|---|---|---|
| Ankerjitter (hoofdthread, audiobuffer) | ondergrens per anker; lijn door meerdere ankers | 10 ms (gemeten) |
| Invoervertraging onbekend | marge | 20 ms (aanname, F4) |
| Buffering / nasturen | geen: het opnamenummer verandert niet | 0 |
| Resampling 48→16 kHz | sinc-filter zonder tijdverschuiving; nr = invoerpositie × 16/48 | < 0,1 ms |
| Klokdrift geluidskaart vs. pagina | lijn per reeks (helling), mediaan bij te korte stukken | in residu |
| Kloksynchronisatie pagina ↔ server | halve rondreistijd, lijn bij ≥ 30 s | rtt/2 |
| Serverherstart zonder paginabrug | systeemklok | 2000 ms |

**Wat dit níét dekt:** verschillen in invoervertraging tussen twee USB-microfoons. De uitvoervertraging is per
tabblad voor alle kanalen gelijk en valt weg bij het vergelijken; invoervertragingen niet. **F4 (fysieke validatie
van 50 ms met echte USB-microfoons) blijft daarom nodig** en is niet gedaan.

## 4. Testresultaten

Alle tests lokaal, zonder GPU. Totale looptijd ≈ 30 s (scenariotest in 4 parallelle delen).

**`python tests/test_tijdlijn.py` (deel 1/4 … 4/4) — 22 van 22 OK.** Virtuele browser + server met een "ware" klok
(`tests/tijdlijn_sim.py`). Per scenario gecontroleerd: elke frame byte-identiek op de juiste WAV-positie; alleen
werkelijk verloren audio ontbreekt; geen extra of dubbele bytes; tijdfout binnen de opgegeven onzekerheid én ≤ 50 ms;
3000 willekeurige paren tussen kanalen nooit in verkeerde volgorde (wel "onzeker" waar terecht); verwachte
onderbrekingen.

| Scenario | max. fout | max. onzekerheid | onzeker |
|---|---|---|---|
| storing 2 / 30 / 300 s, alles nagestuurd | 0,2–0,4 ms | 11,6 ms | 0 |
| verversen na 2 / 30 / 300 s storing | 0,7–1,1 ms | 11,7 ms | 0 |
| buffer vol (10 s buffer, 30 s storing → exact 20 s weg) | 0,5 ms | 11,6 ms | 0 |
| drie storingen na elkaar; overlappende storingen op 2 kanalen | 0,3–0,5 ms | 11,6 ms | 0 |
| serverherstart (300 ms WAV-staart niet weggeschreven) | 0,6 ms | 11,6 ms | 0 |
| serverherstart + verversen tegelijk | 0,9 ms | **2011,6 ms** (systeemklok) | 33 |
| pauze tijdens storing; pauze van 30 min | 0,9–1,3 ms | 11,6 ms | 0 |
| later instappen, eerder stoppen | 0,4 ms | 11,5 ms | 0 |
| klokdrift ±200 ppm, 2 uur | 0,0 ms | 11,0 ms | 0 |
| systeemklok server springt +1 uur en −2 s (waarschuwing) | 0,4 ms | 11,6 ms | 0 |
| invoervertraging onbekend | 0,9 ms | 31,6 ms | 0 |
| nieuwe reeks zonder ankers (sessietijd onbekend) | — | — | 738 |
| frames van 43 samples, storing 3 s | 0,6 ms | 12,7 ms | 0 |

**Integriteit van audioframes (aanvulling 3)** — `test_frames` en `test_crash_tussen_wav_en_logboek`:

| Geval | Uitkomst |
|---|---|
| Volledig dubbel frame | niet opnieuw geschreven; geteld als `dubbel` (vergeleken) |
| Gedeeltelijk overlappend frame | alleen het nieuwe deel geschreven |
| Zelfde sampleposities, andere inhoud | **niet** geschreven; bytes exact apart bewaard (`conflict`) |
| Vertraagd frame na herverbinding, in een eerder gat | apart (`laat`); gat blijft gat |
| Frame van een eerdere / onbekende reeks | apart (`oude_reeks` / `onbekende_reeks`) |
| Crash tussen logboek en WAV | logboek schrijft vóór de audio (fsync); bij herstel telt de echte WAV-lengte, stukken erachter → `herstel`-regel; nasturen begint op de juiste plek |
| Afgebroken laatste logregel | overgeslagen met waarschuwing; volgende regel begint op een nieuwe regel |
| Zelfde logboek | zelfde tijdlijnhash |

**`python tests/test_server_tijdlijn.py` — 4 van 4 OK.** Echt `/asr`-eindpunt, nep-processor zonder model:
weigeren zonder reeks (4400); klok-ping-pong; exact gat → naad + live markering "0.5 s audio ontbreekt";
herverbinden met deels dubbel nasturen → WAV zonder dubbele audio; verversen = nieuwe reeks + naad; pauze → naad;
serverherstart → hervatten vanaf schijf op het juiste opnamenummer.

**Geen kunstmatige doorlopende zinnen (aanvulling 4)** — `test_ververs_knipt_op_naden`: Ververs decodeert de vier
delen tussen gat, reekswissel en pauze apart (16000 / 4000 / 3200 / 1600 samples); een nepmodel dat per deel één zin
over het hele deel teruggeeft, levert geen enkele zin die een naad overspant; beide onderbrekingen staan als
markering in het transcript (één exact, één "duur onbekend"). Live: een naad roept `mark_discontinuity`, een pauze
`add_seam` aan (beide bestaande functies, getest via de nep-processor). Modellen, decodering en VAD zijn niet
aangeraakt.

**`node tests/test_tijdlijn_browser.js` — 2 van 2 OK.** Met de echte `recorder_worker.js` en het buffer/nasturen-deel
van `app.js`: opnamenummers aaneengesloten; ankers bij start, na 5 s en precies één breuk na een pauze op
invoerpositie × 16/48; bufferen tijdens storing; buffer vol → frame vervalt maar het nummer loopt door; nasturen
vanaf het opnamenummer van de server, ook midden in een frame; ankers opnieuw, pauze één keer.

**Testclient tegen de echte server** (nep-processor, losse proef): bij snelheid 1 — storing 1 s, alles nagestuurd:
WAV byte-identiek, geen onderbreking; verse pagina na storing: onderbreking `berekend` 1107,6 ms, onzekerheid 10,4 ms.
Hierbij vond ik een fout in de testclient zelf (nieuwe frames gingen al live vóór het nasturen klaar was, waardoor
nagestuurde audio als "laat" apart belandde); hersteld. De browser had dit probleem niet (JavaScript doet het
nasturen in één stap).

**Bestaande tests:** `test_server_tolkcontrole` (6/6), `test_server_logging`, `test_session_files` slagen nog.
Benchmarkresultaten en de e2e-suite zijn behouden; de suite is niet opnieuw gedraaid (geen pod).

## 5. Afwijkingen van het ontwerp (v2)

1. **Frame-kop 7 bytes** (`[vlag][uint16 reeks_nr][uint32 opnamenummer]`) i.p.v. reeks-id + 8-byte nummer: de server
   kent een klein reeksnummer toe, de UUID staat in het logboek. Gevolg: maximaal ≈ 74 uur per reeks.
2. **Ankers elke 5 s, kloksynchronisatie elke 15 s** (3 pings per ronde); die synchronisatie houdt ook de verbinding
   in een pauze open, in plaats van de stilte die vroeger in de WAV kwam.
3. **Ververs knipt nu ook bij pauzes.** Nodig omdat de keep-alive-stilte weg is: anders zouden spraak vóór en na een
   pauze direct op elkaar aansluiten in de WAV.
4. **API-veld `interruptions` verwijderd**; verbindingswissels staan nu in het tijdlijnlogboek.
5. **Ongekaderde PCM wordt in PCM-modus geweigerd** (4400) door de Trivias-server.
6. **Ankerjitter 10 ms** i.p.v. de aangenomen 2 ms, op basis van de meting.

## 6. Resterende technische beperkingen

1. **Simulator is mijn eigen model.** De scenario's bewijzen de rekenlogica en de ontvangstregels, niet het gedrag van
   echte geluidskaarten, browsers of netwerken.
2. **Nog niet in een echte browser tegen de echte server getest** (die heeft modellen nodig → pod). De browsercode is
   getest in Node met de echte bestanden. Eerste pod-sessie: één opname met storing en verversen.
3. **Invoervertraging per microfoon is onbekend**; marge 20 ms is een aanname. Verschillen tussen USB-microfoons zijn
   niet gedekt → F4.
4. **Serverherstart terwijl de pagina ook ververst:** alleen de systeemklok verbindt de delen (±2 s), en dat staat er.
5. **Dubbele frames ouder dan 150 s** (of na een serverherstart, als de ring leeg is) worden niet op inhoud vergeleken;
   ze worden niet geschreven en als "niet vergeleken" geteld. Normaal stuurt de browser hooguit 120 s na.
6. **Testclient met snelheid > 1** comprimeert de tijd: de sessietijd is dan zinloos en de onzekerheid wordt groot
   (gezien: 3,7 s) — zichtbaar, geen schijnprecisie. Tijdlijnmetingen op snelheid 1.
7. **Oude opnames** hebben geen tijdlijn: geen naden, geen markeringen (afgesproken: geen migratie).
8. **Meerdere apparaten** (kanalen op verschillende computers) zijn niet getest; het model ondersteunt het via de
   serverklok, met de onzekerheid van de netwerksynchronisatie.

## 7. Niet gedaan (bewust)

F3 (manifest bij vaststellen, verouderd-markering van afhankelijke analyses, weergave in het verslag) en F4
(fysieke validatie) zijn niet gestart. Geen wijzigingen aan anti-lek, ASR, VAD of decodering. Geen GPU-pod.
