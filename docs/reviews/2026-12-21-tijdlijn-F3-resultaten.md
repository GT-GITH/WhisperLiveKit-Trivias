# Tijdlijn F3 — geïntegreerd testrapport, resterende beperkingen en testprotocol F4

Datum: 21-12-2026 · Branch `feature/tijdlijn` · Vervolg op `2026-12-21-tijdlijn-F1F2-resultaten.md`.
Afbakening aangehouden: geen wijziging aan anti-lek, ASR-modellen, decodeerinstellingen of VAD; geen GPU-pod;
geen bestaande testgegevens verwijderd. Alle proefopnames van dit rapport zijn toongeneratoren in een tijdelijke map
(geen spraak, geen personen).

## 1. Samenvatting

- Alle F3-onderdelen zijn gebouwd en getest. In één regel: wat de gebruiker ziet staat op **sessietijd**, terwijl de
  sleutel naar de audio **kanaaltijd** blijft.
- De gevraagde grensgevallen zijn opgelost en vastgelegd in regressietests:
  - een segment dat precies op 10.000 ms eindigt, eindigt vóór de onderbreking;
  - het eerste sample na de onderbreking hoort erna.
- **De echte browser is getest tegen het echte WebSocket-eindpunt zonder GPU.** Dat kan, en het vond drie fouten die
  geen enkele eerdere test zag:
  1. **De door de server uitgeleverde pagina werkte sinds F1 helemaal niet.** De pagina gaf een JavaScript-syntaxfout.
     - Oorzaak: de server plakt de worker-code in een JS-template-string, en een backtick in mijn F1-commentaar brak die string.
     - Dit stond al op de featurebranch (niet op main).
     - De Node-tests van F1/F2 testten de losse bestanden, niet de pagina zoals de server hem uitlevert.
     - Hersteld; er is nu een test die precies dit controleert.
  2. **Een pauze verdween uit de sessietijd.**
     - Oorzaak: de browser geeft ankers met een gebroken opnamenummer (48 → 16 kHz: 42,67 per blok). De rekenmodule
       rondde de breukgrens naar beneden af en koos daardoor de lijn van vóór de pauze.
     - Hersteld; de echte Chromium-logboeken zijn nu regressietest.
  3. **Na een pauze kon alles "pauze" heten.**
     - Oorzaak: elk kanaal meldt de pauze zelf, een fractie van een ms uit elkaar. De rekenmodule koppelde starts en
       eindes over kanalen heen, waardoor het eerste pauzevenster nooit sloot.
     - Hersteld; ook dit staat in de regressietest.
- Uitkomst van de laatste volledige browserproef:
  - start → pauze 10 s → verbinding tolk 1 s weg (nagestuurd, niets kwijt) → pagina ververst → na 45 s Doorgaan → Stop;
  - alle onderbrekingen staan correct en chronologisch in transcript, banen, speler en gehoorverslag;
  - de pauze wordt bij afspelen overgeslagen met een melding;
  - de onderbreking door verversen speelt als stilte met een melding.

## 2. Wat er in F3 gebouwd is

| F3-onderdeel | Waar | Hoe |
|---|---|---|
| Intervalgrenzen (aandachtspunt 1) | `tijdlijn.py`: `kanaal_naar_sessie(…, grens)`, `kanaal_interval_naar_sessie`, `sessie_interval_naar_kanaal`, `kanaal_intervallen_naar_sessie` | Zie §3. |
| Samengevoegd transcript op sessietijd | `TriviasServer._plaats_op_sessietijd`, `GET …/transcript?channel_id=all` | Zie *Samengevoegd transcript* onder de tabel. |
| Onderbrekingen chronologisch | Server: `tijdlijn` in de transcript-respons. UI: `plaatsTijdlijnMarkeringen()`, banen. Verslag: `tijdlijn_gebeurtenissen()` | Zie *Onderbrekingen* onder de tabel. |
| Vertaalvergelijking met tijdonzekerheid en tijdlijnhash | `tolkcontrole.py` | Zie *Vertaalvergelijking* onder de tabel. |
| Automatische veroudering | `tolkcontrole.Huidig.verouderd()`, `TriviasServer._ververs_verouderd()`, `verify` | Zie *Veroudering* onder de tabel. |
| Gehoorverslag | `gehoorverslag.py` | Zie *Gehoorverslag* onder de tabel. |
| Gezamenlijk afspelen, meelezen, stiltes overslaan | `GET /audio-mix?tijd=sessie`, `GET /speech_regions?tijd=sessie`, `app.js` | Zie *Afspelen* onder de tabel. |
| Fragmenten op kanaaltijd | `app.js` (`k_start_ms`/`k_end_ms`, `data-k-start-ms`) | "Beluister fragment", klik-om-af-te-spelen buiten het terugluisterscherm, de fragmenten bij een signalering en correcties gebruiken de eigen WAV op kanaaltijd. Test: `test_fragment_blijft_kanaaltijd`. |
| Manifest | `corrections.build_manifest(…, tijdlijn)`, `TriviasServer._manifest_tijdlijn`, `_controleer_manifest_tijdlijn` | Zie *Manifest* onder de tabel. |
| Onderscheid onbekende tijd / ontbrekende audio / pauze / opgenomen stilte | Overal | Zie *Onderscheid* onder de tabel. |

**Samengevoegd transcript.**

- `start_ms`/`end_ms` blijven kanaaltijd.
- Nieuw per segment:
  - `sessie_start_ms` en `sessie_end_ms`;
  - `tijd_onzekerheid_ms` en `tijd_bron`;
  - `tijd_onbekend` en `over_onderbreking`.
- Sortering gaat op sessietijd.
- Een segment zonder bekende tijd komt na het vorige segment van zijn kanaal en draagt "tijd onbekend".

**Onderbrekingen.**

- Een pauze geldt voor de hele sessie. Een onderbreking geldt per kanaal; gelijke onderbrekingen van meerdere kanalen
  staan op één regel.
- Elke onderbreking staat als eigen regel op zijn plek.

**Vertaalvergelijking.**

- Beurten worden op sessietijd geordend.
- Bij beurten van verschillende kanalen waarvan de onzekerheden overlappen, is de volgorde niet zeker
  (`volgorde_onzeker`). De vergelijking gebruikt die volgorde dan nooit als vaststaand:
  - "alsnog vertaald" alleen als de latere beurt zeker later is, anders `alsnog_onzeker` met de tekst "luister zelf";
  - in de prompt staat "volgorde t.o.v. de vorige beurt niet zeker".
- Segmenten zonder tijd doen niet mee en worden geteld.
- `tijdlijn_sha256` en `volgorde_sha256` worden per run vastgelegd.

**Veroudering.**

- Vertaalvergelijking: zelfde tekst maar andere volgorde → "Verouderd: de tijdlijn … is veranderd".
- Definitief transcript: Ververs legt de naden vast waarop geknipt is. Geeft de tijdlijn nu andere naden, dan is het
  transcript verouderd:
  - in het scherm "Transcript verouderd: opnieuw Ververs";
  - Vaststellen en Vertaling vergelijken weigeren.
- Vastgestelde versie: de controle (`verify`) ziet een gewijzigd logboek of een gewijzigde tijdlijn.

**Gehoorverslag.**

- Elke regel: `[kloktijd · verstreken sessietijd]`.
- "ca." bij een onzekerheid van 1 s of meer, of als alleen de systeemklok bekend is; "tijd onbekend" waar dat zo is.
- Voorblad:
  - aanvangs- en eindtijd als kloktijd;
  - verstreken tijd inclusief pauzes;
  - de tijdlijnhash.
- Pauzes en onderbrekingen komen uit de tijdlijn, niet meer geraden uit gaten tussen segmenten.
- Een lang stuk zonder tekst heet "zonder tekst; de opname liep door". Het heet nooit "pauze".
- Is de sessie vastgesteld, dan komt de tijdlijn uit het bevroren manifest.

**Afspelen.**

- De speler mixt op sessietijd: elk kanaal levert de WAV-stukken die volgens de tijdlijn in het venster vallen.
- Waar een kanaal niets heeft, klinkt stilte. Die stilte bestaat alleen in de afspeelmix, nooit in een WAV.
- Pauzes worden ook met alle kanalen aan overgeslagen, met de melding "Pauze overgeslagen (10 s): bewust onderbroken,
  er is niets opgenomen."
- In een onderbreking blijft de melding "U hoort stilte: …" staan.
- Banen tonen de pauze grijs en ontbrekende of onderbroken audio rood gearceerd.
- Meelezen en markeren werken op sessietijd.

**Manifest.**

- Bij vaststellen: `tijdlijn = {overzicht, berekening (volledig, met versie en hash), logboek {bytes, sha256}, apart {ch: {bytes, sha256}}}`.
- Bevroren segmenten krijgen de sessievelden.
- `verify` controleert het logboek:
  - het mag aangroeien, maar het begin moet ongewijzigd zijn;
  - de tijdlijn wordt opnieuw berekend uit dat begin en de huidige WAV's, en moet dezelfde hash geven.

**Onderscheid onbekende tijd / ontbrekende audio / pauze / opgenomen stilte.**

- Onbekende tijd: "[tijd onbekend]" bij de regel, "deels tijd onbekend" bij de baan.
- Ontbrekende audio: rood gearceerd en een regel.
- Pauze: grijs, een regel, wordt overgeslagen.
- Opgenomen stilte: geen markering, want het is gewoon opgenomen audio.
  - In het verslag: "zonder tekst; de opname liep door".

## 3. Grensgevallen bij tijdconversie (aandachtspunt 1)

**Regel.** Een tijdstip op een naad hoort bij precies één stuk:

- een **begin**punt bij het stuk erna (van ≤ T < tot);
- een **eind**punt bij het stuk ervoor (van < T ≤ tot).

Een segment [a, b) wordt omgerekend met a als begin en b als eind. Een punt van lengte 0 (een markering) is aan beide
kanten een begin, dus het staat na de naad.

**Het voorbeeld uit de opdracht** (onderbreking van 30 s op kanaaltijd 10.000 ms) staat letterlijk in
`test_voorbeeld_opdracht`:

| Kanaaltijd | Als begin | Als eind |
|---|---|---|
| 9.999 ms | 9.999 ms | 9.999 ms |
| 10.000 ms | 40.000 ms | **10.000 ms** |
| 10.001 ms | 40.001 ms | 40.001 ms |

- Segment [8.000, 10.000) → sessie 8.000–10.000, ligt dus vóór de onderbreking.
- Segment [10.000, 12.000) → sessie 40.000–42.000.

**Regressietests** (`tests/test_tijdlijn_grenzen.py`, 7 tests):

- storing met exact verlies;
- pauze;
- reekswisseling (pagina ververst);
- de tijdas sluit zonder gaten of overlap;
- twee echte Chromium-logboeken (§4).

Voor elke naad wordt gecontroleerd dat het eindpunt vóór en het beginpunt na de onderbreking ligt, en dat de terugweg
sessie → kanaal klopt.

## 4. Browserintegratie (aandachtspunt 2)

**Kan het? Ja.** Zo is het opgezet:

- `python tests/browser_tijdlijn_server.py 8765` start de echte server (`TriviasServer.app`):
  - echte WebSocket-eindpunten, echte ontvangst (`opname_ontvangst`), echt tijdlijnlogboek en echte REST-eindpunten,
    met de echte web-UI zoals de server hem uitlevert;
  - alleen de AudioProcessor is een nep-object (geen spraakmodel). Die schrijft de ontvangen audio als WAV en maakt per
    2 s een regel "toon i", zodat de sessie in de UI te openen is;
  - inloggen staat uit (alleen 127.0.0.1);
  - een kopie van eerdere proefopnames kan mee worden gegeven.
- `tests/browser_tijdlijn_stub.js` wordt in de pagina geplakt:
  - vervangt de microfoon door een toongenerator per kanaal (een eigen toonhoogte, elke seconde aan/uit);
  - houdt de WebSockets bij, zodat één verbinding gericht te verbreken is.
- Gedreven in de ingebouwde browser van de Claude-app (Chromium). De knoppen zijn echt aangeklikt; alleen het
  verbreken van de verbinding en het bevestigingsvenster van "Doorgaan" zijn met een script gedaan.

**Doorlopen keten (laatste proef):**

| Stap | Resultaat |
|---|---|
| Start, 2 kanalen (medewerker + tolk) | 2 reeksen, ankers met `getOutputTimestamp`, kloksynchronisatie. |
| Pauze 10 s, Hervatten | `pauze` 10,0 s (berekend) op beide kanalen, ±11 ms. |
| Verbinding tolk 1 s verbroken | "Verbinding hersteld na 1 s — 1 s audio nagestuurd, er ontbreekt niets." Geen ontbrekende audio in de tijdlijn. |
| Pagina ververst tijdens opname | Server geeft de verbinding na de wachttijd op (`kanaal_stop`, reden `geen_herverbinding`). |
| Na 45 s "Doorgaan met deze sessie" | Nieuwe reeks; `gestopt_en_hervat` 44,9 s (berekend) op beide kanalen. |
| Stop | WAV's 813.370 en 813.328 samples; tijdlijn zonder waarschuwingen. |
| Terugluisteren | Zie *Terugluisteren* onder de tabel. |
| Gehoorverslag | Zie *Gehoorverslag* onder de tabel. |

**Terugluisteren.**

- Transcript chronologisch; [00:48] → markering "Medewerker, Tolk · Opname gestopt en later hervat · 45 s (berekend)"
  → [01:34].
- Pauzeregel op de goede plek.
- Banen: grijs (pauze) en rood (onderbreking).
- Afspelen vanaf 00:12:
  - springt op 13,7 s naar 23,8 s met de pauzemelding;
  - vanaf 00:48 klinkt stilte met de melding "U hoort stilte: … 45 s (berekend)".

**Gehoorverslag.**

- Kloktijd en verstreken tijd, bijvoorbeeld `[08:34:36 · 00:00]`.
- Pauzeregel "van 08:34:50 tot 08:35:00 (10 s)".
- Onderbrekingen op hun plek.

**Fouten die de proef vond en die hersteld zijn:**

1. **Pagina brak op de ingesloten worker-code** (sinds F1).
   - `web_interface.py` sluit de worklet- en worker-code nu in als JSON-string, niet meer als template-string.
   - `tests/test_web_inline.py` controleert twee dingen: de uitgeleverde pagina en de ingesloten code zijn geldige
     JavaScript, en de ingesloten code is byte-gelijk aan de bron.
   - Faalt op de oude code.
2. **Gebroken ankernummers** (`tijdlijn.py`).
   - Een deel begint bij het eerste hele sample (`ceil`).
   - Het einde van een stuk krijgt de lijn van zijn laatste sample.
   - Test `test_echte_browser_gebroken_ankernummer` (echt logboek) faalt op de oude code: de pauze van 12,9 s verdween
     en het stuk erna was 12,9 s "uitgerekt".
3. **Pauzemelding per kanaal** (`tijdlijn.py`).
   - Pauzevensters worden op sessietijd samengevoegd, net als `pauze_vensters()`.
   - Test `test_echte_browser_pauze_per_kanaal_en_verversen`.
4. **Verspringen in de speler.**
   - Zonder HTTP Range begon de speler na een sprong binnen het geladen stuk weer vooraan, in een lus.
   - De speler controleert nu of de sprong gelukt is en laadt anders vanaf dat punt opnieuw.
   - Gold ook al voor het overslaan van stiltes met een deel van de kanalen.
5. **Harnas, geen productcode.**
   - De nep-processor herschreef bij elk frame het hele WAV-bestand. Daardoor liep de server tientallen seconden achter
     en had de klokping een rondreistijd tot 17 s.
   - De nep-processor schrijft nu hooguit eens per seconde.
   - Opvallend: de tijdlijn bleef ook toen op ±11 ms. De ankers gebruiken de klok van de pagina, niet de ontvangsttijd.

**Waarneming, niet hersteld.**

- Chromium start een nieuwe opname soms met een sprong van ±30 ms in de contextpositie. De AudioWorklet krijgt de
  eerste blokken niet.
- Dit gebeurde bij één van de twee kanalen, bij elke start.
- Die ±30 ms audio is nooit opgenomen. De tijdlijn toont dat eerlijk als "Opname onderbroken · 30 ms (berekend)".
- In F4 nagaan of dit met echte microfoons ook gebeurt.

## 5. Testresultaten (alle suites, parallel gedraaid)

| Suite | Resultaat |
|---|---|
| `test_tijdlijn.py` 1/4…4/4 (simulator) | 22/22 scenario's, max. fout 1,3 ms (pauze tijdens storing); onzekerheid 11–13 ms, 31,6 ms bij onbekende invoerlatentie, 2011,6 ms bij serverherstart + verversen (systeemklok) |
| `test_tijdlijn_grenzen.py` | 7/7 (incl. 2 echte Chromium-logboeken) |
| `test_server_tijdlijn.py` (F1/F2 via /asr) | 4/4 |
| `test_server_tijdlijn_f3.py` (nieuw) | 6/6: transcript + grenzen + markering, afspelen op sessietijd (stilte in onderbreking en pauze, audio op zijn plek, nieuwe reeks binnen 50 ms van de ware tijd), fragment op kanaaltijd, gehoorverslag, Ververs verouderd, manifest + controle (ook: aangegroeid logboek blijft "ok", gewijzigde byte → "GEWIJZIGD") |
| `test_tolkcontrole.py` | 13/13 (4 nieuw: sessietijd bepaalt volgorde, onzekere volgorde niet als vaststaand, tijd onbekend doet niet mee, verouderd door tijdlijn) |
| `test_server_tolkcontrole.py` | 6/6 |
| `test_gehoorverslag.py`, `test_corrections.py` | 8/8, 8/8 (bestaand gedrag zonder tijdlijn ongewijzigd) |
| `test_server_logging.py`, `test_session_files.py` | 1/1, 2/2 |
| `test_web_inline.py` (nieuw) | 2/2 |
| `node tests/test_tijdlijn_browser.js` | 2/2 |
| Echte browser (§4) | Doorlopen, met 4 fouten gevonden en hersteld |

Snelheid en hardware: alle suites op deze Windows-pc (CPU, geen GPU), parallel. De traagste delen zijn de
scenariotests: 1 tot 2 minuten per kwart.

## 6. Keuzes en afwijkingen

- **`start_ms`/`end_ms` blijven kanaaltijd.** Sessietijd staat in nieuwe velden.
  - Reden: correcties, segment-ids, fragmenten en bestaande koppelingen (vertaalvergelijking: kanaal + ms) hangen aan
    kanaaltijd.
  - Alleen in het terugluisterscherm is `start_ms` van een regel sessietijd; de kanaaltijd staat daar ernaast.
- **Gelijke onderbrekingen van meerdere kanalen op één regel.**
  - In het transcript worden ze samengevoegd als soort, begin en duur op de seconde gelijk zijn.
  - In het verslag staan ze per kanaal.
- **Pauze overslaan gebeurt altijd.**
  - Een gat (ontbrekende audio, gestopt en hervat) speelt als stilte met een melding, zoals gekozen in v1.
  - Een pauze wordt overgeslagen. Er is dan bewust niets opgenomen, en een pauze van 30 minuten als stilte afspelen
    helpt niemand.
  - Dit is een interpretatie van "stiltes overslaan"; opgenomen stilte wordt alleen overgeslagen als niet alle kanalen
    aan staan (zoals voorheen).
- **Kloktijd in Nederlandse tijd.**
  - Via `zoneinfo` (Europe/Amsterdam).
  - Ontbreken de tijdzonegegevens (deze Windows-pc heeft geen `tzdata`), dan wordt de lokale tijd van de server gebruikt.
- **Veroudering van Ververs** wordt alleen gecontroleerd voor transcripten die ná deze wijziging gemaakt zijn. Oudere
  Ververs-runs legden hun naden niet vast.

## 7. Resterende beperkingen

1. **Harnas gebruikt niet de echte AudioProcessor.** De browserproef test browser, transport, ontvangst, logboek,
   tijdlijn, REST en UI. De WAV-schrijver en ASR van de echte AudioProcessor doen niet mee. In F4 met de echte server
   draaien; voor de tijd is een klein model op CPU genoeg.
2. **Alleen Chromium.** De ingebouwde browser van de app is Chromium. Firefox, Edge en Safari zijn niet getest:
   - `getOutputTimestamp` en `outputLatency` verschillen per browser;
   - Firefox geeft geen `AudioData`-tijdstempels in alle versies.
   Bronnen staan in het F1/F2-rapport.
3. **Toongenerator ≠ microfoon.** De opstartsprong van ±30 ms (§4) en de invoerlatentie van echte USB-microfoons zijn
   niet gemeten.
4. **Wandklok onder de 50 ms niet onafhankelijk gemeten.**
   - In de simulator is de fout ≤ 1,3 ms, maar dat is tegen het eigen model.
   - In de browserproef is alleen de onderlinge consistentie gecontroleerd, niet een externe referentie. Dit is F4.
5. **Gebroken ankernummers alleen bij 48 kHz getest.** Andere frequenties (44,1 kHz) gaan via dezelfde code, maar zijn
   niet met een echte browser gedaan.
6. **Volgorde-onzekerheid in de vertaalvergelijking is binair**: zeker wel of niet zeker. Er is geen kansschatting,
   bewust: geen ongekalibreerde getallen.
7. **De UI-tekst voor tijden onder 1 s staat in ms** ("30 ms"). Dat kan bij gebruikers vragen oproepen. Inhoudelijk
   klopt het.

## 8. Testprotocol F4 — fysieke validatie met echte USB-microfoons

**Doel.** Aantonen dat de sessietijd van een geluid op elk kanaal binnen **50 ms** ligt van de werkelijke tijd, en dat
alle onderbrekingen juist worden ingedeeld, met echte USB-microfoons in een echte browser.

**Opzet.**

- 1 pc (Windows, Chrome en Edge), 2 tot 3 USB-microfoons van verschillend type. Minstens één op 44,1 kHz en één op
  48 kHz.
- Optioneel een tweede pc voor "twee laptops" (met NTP aan).
- **Referentiegeluid:** een luidspreker speelt een vaste reeks korte klikken of chirps (bijv. elke 2 s, 1 kHz, 5 ms),
  met een vaste bekende afstand tot elke microfoon.
- Elke klik bestaat in de opname met een bekende geluidsvertraging: afstand / 343 m/s (1 m ≈ 2,9 ms).
- Tweede, onafhankelijke referentie: een audio-interface die de klikken als lijnsignaal ook opneemt (loopback), of een
  telefoon-stopwatch op video.
- Server: de echte `TriviasServer` met de echte AudioProcessor, op CPU met een klein model, of op de pod als die er al
  staat. De tijd hangt niet af van het model.
- Alleen synthetische geluiden; geen personen.

**Meting.**

- Per klik op elk kanaal het begin in de WAV, op kanaaltijd (drempel op de envelop, ±1 ms).
- Omrekenen met `kanaal_naar_sessie`, en vergelijken met de ware sessietijd uit het afspeelschema min de akoestische
  vertraging.
- Rapporteren per scenario: mediaan en maximum van de fout, en welk deel binnen de opgegeven onzekerheid valt.

**Scenario's** (elk ±5 min, behalve drift):

| # | Scenario | Te controleren |
|---|---|---|
| 1 | Start, 5 min door | fout ≤ 50 ms; opstartsprong (±30 ms) wel/niet |
| 2 | Pauze 30 s en 10 min | pauze juist ingedeeld en duur ±50 ms; geen pauze waar die er niet was |
| 3 | Netwerk 5 s en 60 s weg (wifi uit) | nasturen: geen ontbrekende audio; buffer vol: `ontbreekt` exact, duur exact |
| 4 | Pagina verversen, Doorgaan | `gestopt_en_hervat` berekend, duur ±50 ms, klikken na hervatten ≤ 50 ms |
| 5 | USB-microfoon eruit en erin | indeling (onderbroken / gestopt) en de tijd daarna |
| 6 | Laptop dicht (slaapstand) 1 min | wat gebeurt er met de pagina- en contextklok; eerlijk "onbekend" als het niet te bepalen is |
| 7 | Serverherstart tijdens opname | systeemklok-pad: "ca.", fout ≤ opgegeven onzekerheid (±2 s) |
| 8 | 2 uur doorlopend | klokdrift tussen microfoons; fout aan het eind ≤ 50 ms |
| 9 | Twee pc's, elk een kanaal | onderlinge fout ≤ 50 ms (via servertijd) |

**Criteria (vooraf vastgelegd).**

- (a) Fout ≤ 50 ms op ≥ 99% van de klikken, en geen enkele klik boven 100 ms.
- (b) De werkelijke fout ligt binnen de opgegeven `tijd_onzekerheid_ms` bij ≥ 95% van de klikken. Een te kleine
  onzekerheid is een fout, ook als de 50 ms gehaald wordt.
- (c) Geen audio dubbel of zoek:
  - opgenomen samples = verzonden samples, tenzij `ontbreekt` met precies dat aantal;
  - `apart.pcm` alleen bij echte conflicten.
- (d) Elke onderbreking het juiste soort.
- (e) Snelheid en hardware: CPU-belasting van de browser en de server tijdens opname, en hoe lang de tijdlijnberekening
  duurt na 2 uur.

**Kosten.** Geen GPU nodig. Hardware: 2 tot 3 USB-microfoons, een luidspreker en eventueel een audio-interface.

**Opmerking.** F4 en de anti-lekaanpassingen starten pas na apart akkoord.

## 9. Bewust niet gedaan

- Geen F4, geen anti-lek, geen wijziging aan ASR, VAD of decodering, geen GPU-pod.
- Geen bestaande testgegevens verwijderd. De proefopnames staan in tijdelijke mappen van het besturingssysteem.
- Geen nieuwe afhankelijkheden: `tzdata` is niet toegevoegd, zie §6.
