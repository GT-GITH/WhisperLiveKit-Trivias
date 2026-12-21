# Voorstel tijdlijn, versie 2: ontworpen vanuit de eindsituatie

Datum: 21 december 2026 · Status: herzien voorstel, nog niets gebouwd · Vervangt `2026-12-21-voorstel-tijdlijn.md` (dat blijft staan als eerdere versie)

## 1. Kort

Er zijn geen productiegehoren, dus de tijdlijn hoeft niet uit oude gegevens te worden gereconstrueerd. Het voorstel ontwerpt vanaf het begin de eindsituatie: **tijd wordt vastgelegd op het moment van opname, niet achteraf geschat.**

Drie bouwstenen:

1. **Elk audioframe draagt zijn eigen opnamenummer.** Dat is de positie van het eerste sample in de opnamereeks van dat kanaal. De server ziet daardoor zelf, exact en zonder hulp van de browser, of er audio ontbreekt en hoeveel. Buffering en opnieuw versturen doen er niet meer toe: het nummer hoort bij de opname, niet bij het verzenden.
2. **De server is de gezamenlijke klok.** Bij elke verbinding, en daarna regelmatig, meet de browser zijn klokverschil met de server, zoals NTP dat doet. Elke opnamereeks krijgt zo een plek op één klok, ook na verversen van de pagina en later ook met kanalen op aparte apparaten.
3. **Eén logboek per sessie** (`session_<id>.tijdlijn.jsonl`, append-only) met ankers en gebeurtenissen. Een zuiver rekenmodule maakt daar de tijdlijn van, met versie en hash.

De WAV blijft onaangetast en het audiofragment blijft op kanaaltijd. Dat kan nu ook strikter dan vandaag: de keep-alive-stilte die de browser tijdens een pauze in de WAV schrijft, verdwijnt (zie 6).

## 2. Wat er vervalt ten opzichte van versie 1

| Uit versie 1 | Waarom het vervalt |
|---|---|
| Stap T1: benadering uit `meta.json` voor oude sessies | Oude sessies zijn testdata en worden opnieuw gemaakt |
| Bronnen `lost_ms`, `from`/`to`-kloktijden, tijdstempel in de bestandsnaam, aangenomen 0 | Het opnamenummer en de kloksynchronisatie geven de exacte waarde |
| Akoestisch meten van de startverschuiving met het lekmodel | Ankers geven de start direct; het lekmodel blijft alleen als controle in de tests |
| `resume_lost_ms`, `resume_restart` en de boekhouding van gaten in `meta.json` (`mark_interruption_gap`, `_gap_marker_entries`, `add_seam` via de URL) | De server ziet een gat zelf aan het opnamenummer. Deze code wordt verwijderd, niet naast de nieuwe gezet |
| Keep-alive-stilte in de WAV (100 ms per 15 s tijdens pauze) | Pauze wordt een gebeurtenis in het logboek; keep-alive wordt een los controlebericht zonder audio |
| Vier onzekerheidsklassen met eigen regels | Eén getal per stuk tijdlijn (ms), uit de meting zelf |
| "Volgorde onzeker" als vaste waarschuwing bij oude sessies | Alleen nog waar de gemeten onzekerheid het werkelijk nodig maakt |
| Ondersteuning van de WebM/MediaRecorder-terugvaloptie voor de tijdlijn | Alleen het PCM-pad krijgt ankers; de terugvaloptie werkt niet met de tijdlijn (zie 10, keuze A) |

Netto: één nieuw bestandsformaat en één rekenmodule, in plaats van een tijdlijn naast de bestaande gat-boekhouding.

## 3. Drie tijden (ongewijzigd)

| Tijd | Wat | Gebruik |
|---|---|---|
| **Kanaaltijd** | ms vanaf het begin van de WAV van dat kanaal | Audiofragment (byte = ms × 32), opgeslagen `start_ms`/`end_ms` |
| **Sessietijd** | ms vanaf het begin van de sessie, op de klok van de server, pauzes meegeteld | Volgorde, beurtkoppeling, afspelen, verslag |
| **Kloktijd** | UTC-datum en -tijd = begin sessie + sessietijd | Verslag, herkomst |

In het verslag komen zowel de kloktijd als de verstreken sessietijd.

## 4. Hoe tijd wordt vastgelegd

### 4.1 Opnamenummer in elk frame

Het frame wordt `[1 byte vlag][4 byte reeks-id][8 byte opnamenummer][PCM]`.
- **Reeks-id:** begint opnieuw bij elke start van de microfoon voor dit kanaal, dus bij de eerste start, na verversen van de pagina en na het wisselen van microfoon.
- **Opnamenummer:** het aantal 16 kHz-samples dat de recorder in deze reeks al heeft gemaakt, ná het resamplen. Dat is precies de eenheid van de WAV.

De server schrijft alleen de PCM naar de WAV, zoals nu, en controleert per frame:
- **Volgnummer sluit aan:** gewoon doorlopen.
- **Volgnummer al gezien:** een dubbel na het opnieuw versturen; overslaan. Dit vervangt het huidige terugrekenen met `received_bytes`.
- **Volgnummer springt vooruit:** er ontbreekt audio, van exact zoveel samples. In het logboek komt `{gat, reeks, van_nr, tot_nr, wav_ms}`.
- **Nieuwe reeks-id:** een nieuwe opnamereeks begint op deze plek in de WAV.

Gevolg: of de browserbuffer volliep, de pagina werd ververst of de server herstartte, de server weet zelf wat er ontbreekt. De browser hoeft dat niet meer te melden.

### 4.2 Ankers: opnamenummer → browserklok

De worklet kent per blok de positie in zijn `AudioContext` (`currentFrame`). De recorder houdt bij welk opnamenummer bij welke contextpositie hoort. De pagina koppelt contextpositie aan `performance.now()` via `AudioContext.getOutputTimestamp()`. Daarnaast legt ze de gemelde invoervertraging van het apparaat vast (`baseLatency`, en `latency` uit de trackinstellingen als de browser die geeft).

Een anker is `{kanaal, reeks, opnamenummer, browser_ms, onzekerheid_ms}`. Het wordt gestuurd bij de start van een reeks en daarna elke 5 s. Ankers gaan als tekstbericht over de WebSocket en worden bij een storing gebufferd en nagestuurd, net als de audio.

### 4.3 Kloksynchronisatie: browserklok → serverklok

Bij elke (her)verbinding en daarna elke 30 s doet de browser een ronde van vijf korte ping-pongs met de server. De ronde met de kortste rondreistijd telt:

> verschil = server_ms − (browser_verzonden + browser_ontvangen) / 2, onzekerheid = rondreistijd / 2

De server gebruikt zijn **monotone klok** voor de sessietijd en legt ook zijn kloktijd (UTC) vast, voor de kloktijd in het verslag. Lokaal is de rondreistijd enkele ms, dus de onzekerheid is klein.

Klokken die verspringen:
- **Systeemklok van de browser** (`Date.now()`): wordt niet gebruikt. `performance.now()` is monotoon.
- **Systeemklok van de server:** raakt alleen de kloktijd. De server legt elke verspringing tussen zijn monotone klok en zijn systeemklok vast als gebeurtenis, zodat het verslag die laat zien in plaats van een verkeerde kloktijd te tonen.
- **Herstart van de server:** de monotone klok begint opnieuw. Elke serverstart krijgt een eigen id. Zolang de pagina blijft openstaan, verbindt de browserklok beide perioden; de browser is dan tijdelijk de brug. Worden server en pagina beide herstart tijdens dezelfde storing, dan is alleen de systeemklok over. Dat stuk krijgt dan een grote, eerlijk opgegeven onzekerheid.

### 4.4 Gebeurtenissen

| Gebeurtenis | Bron | Vastgelegd |
|---|---|---|
| Sessie start / stopt | Server | `sessie_start` (monotoon + UTC), `sessie_stop` |
| Kanaal start (ook later instappen) | Eerste frame van een reeks | `kanaal_start {reeks, wav_ms}` |
| Kanaal stopt voortijdig | Browser (gebruiker, apparaat weg) of server (geen herverbinding) | `kanaal_stop {reden}` |
| Bewuste pauze | Pauzeknop | `pauze_start`, `pauze_eind` (browserklok, voor alle kanalen tegelijk) |
| Verbinding weg en terug | Server | `verbinding_weg`, `verbinding_terug`, alleen voor het logboek |
| Ontbrekende audio | Server, uit het opnamenummer | `gat {reeks, van_nr, tot_nr, wav_ms}` |
| Opgenomen stilte | — | Geen gebeurtenis: het is gewoon audio |

**Volledige hervatting zonder audioverlies** geeft dus `verbinding_weg` en `verbinding_terug`, maar geen `gat`. In het transcript is daar niets van te zien; in het logboek wel.

## 5. De tijdlijn

`whisperlivekit/tijdlijn.py`, zuiver en los te testen. Het leest het logboek en geeft per kanaal stukken met beide eindpunten:

```
{kanaal_van_ms, kanaal_tot_ms, sessie_van_ms, sessie_tot_ms, onzekerheid_ms, reeks}
```

- **Binnen een reeks** wordt een rechte lijn door de ankers gelegd. De helling vangt klokdrift van de geluidskaart. Wat overblijft na het passen van die lijn bepaalt `onzekerheid_ms`. Een stuk loopt van anker tot anker, of is langer als de lijn binnen de marge blijft. Omdat `sessie_tot_ms` los van `sessie_van_ms` wordt opgeslagen, kan drift binnen het stuk worden gecorrigeerd.
- **Tussen stukken:** een gat of pauze is een stuk sessietijd zonder kanaaltijd, met zijn soort (`pauze`, `ontbreekt`, `nog_niet_gestart`, `gestopt`).
- **Functies:**
  - `kanaal_naar_sessie(kanaal, ms)` geeft `(ms, onzekerheid)`;
  - `sessie_naar_kanaal(kanaal, ms)` geeft een kanaaltijd of de soort onderbreking;
  - `volgorde(a, b)` geeft `voor`, `na` of `onzeker`.
- **Versie en hash:** de rekenmethode heeft een versienummer. De hash dekt het logboek, de versie en de uitkomst. Dezelfde invoer geeft altijd dezelfde tijdlijn.

**Datamodel.**
- Segmenten houden kanaaltijd als sleutel naar de audio.
- Het samengevoegde transcript krijgt per segment `sessie_van_ms`, `sessie_tot_ms`, `onzekerheid_ms` en `kloktijd`, en de tijdlijnhash erbij.
- Die waarden worden bij het lezen berekend en niet in de kanaalbestanden opgeslagen. Zo bestaat er maar één bron en kan een betere tijdlijnversie niets laten uiteenlopen.

## 6. De vijf soorten onderbreking

| Soort | WAV | Tijdlijn | Gezamenlijk afspelen | Transcript en verslag |
|---|---|---|---|---|
| Opgenomen stilte | Gewone audio | Gewoon stuk | Stilte zoals opgenomen | Niets |
| Bewuste pauze | Niets (keep-alive niet meer in de WAV) | `pauze` voor alle kanalen | Overgeslagen, met regel "pauze 10:40–10:52" | Regel "Gehoor gepauzeerd" |
| Ontbrekende audio | Niets; de WAV loopt aaneen door | `ontbreekt` voor dat kanaal | Stilte op dat kanaal + melding "tolk: geen opname (storing)" | Regel met duur en kanaal |
| Later instappen | WAV begint bij instappen | `nog_niet_gestart` daarvóór | Niets van dat kanaal | Regel "kanaal tolk begonnen 10:31" |
| Voortijdig stoppen | WAV eindigt | `gestopt` daarna | Niets van dat kanaal | Regel met reden |

De stilte bij het afspelen bestaat alleen in de mix die tijdens het afspelen wordt gemaakt. In de WAV komt nooit kunstmatige stilte.

## 7. Integriteit en afhankelijke analyses

- **Vertaalvergelijking en toekomstige AI:** elke beurt krijgt sessietijd, onzekerheid en de volgorde ten opzichte van de vorige beurt (`voor`, `na` of `onzeker`). De vraag aan het taalmodel hoeft daarvoor niet te veranderen. De koppeling van beurten (de volgende fase) gebruikt `volgorde()`.
- **Verouderd:** de tijdlijnhash gaat mee in `tolkcontrole.Huidig` en straks in elke afgeleide analyse. Een andere tijdlijn maakt die analyse verouderd.
- **Vaststellen:** het logboek, de rekenversie en de tijdlijnhash komen in het manifest.
- **Verwijderen en bewaren:** `session_<id>.tijdlijn.jsonl` valt onder het bestaande naampatroon van `session_files.py` en gaat dus mee met de sessie.
- **Geen schijnnauwkeurigheid:** tijden worden getoond op de nauwkeurigheid die er is. Ligt de onzekerheid boven 1 s, dan staat er "ca." voor. Twee beurten die elkaar binnen de onzekerheid raken, krijgen `onzeker`; er wordt geen volgorde verzonnen.

## 8. Fasering

| Fase | Inhoud | Raakt |
|---|---|---|
| **F1 Vastleggen** | Opnamenummer in het frame, ankers, kloksynchronisatie, gebeurtenissen, logboek. Keep-alive zonder audio. Oude gat-boekhouding verwijderd. e2e-client en de "virtuele browser" voor de tests aangepast | `app.js`, `recorder_worker.js`, `pcm_worklet.js`, de ontvangstlus in `TriviasServer.py` en `audio_processor.py` (alleen het binnenkomende frame; ASR, VAD en segmentering niet), `tests/e2e/run_e2e.py` |
| **F2 Rekenen** | `tijdlijn.py` met alle testscenario's als eenheidstests | Nieuw bestand |
| **F3 Gebruiken** | Samengevoegd transcript, onderbrekingsregels, vertaalvergelijking (volgorde, onzekerheid, hash), verslag (kloktijd + verstreken), gezamenlijk afspelen, manifest | Server, `gehoorverslag.py`, `tolkcontrole.py`, `app.js` |
| **F4 Echte microfoons** | Validatie van ≤ 50 ms met afzonderlijke USB-microfoons (protocol in 9.3) | Geen code |
| *Apart, na eigen akkoord* | Anti-lek per stuk tijdlijn uitlijnen, met eigen meting | `leak_model.py`, `cross_channel_gate.py` |

F1 en F2 kunnen naast elkaar, want het logboekformaat wordt als eerste vastgelegd. F3 heeft beide nodig. Tot de anti-lek-fase blijft de anti-lek werken zoals nu: goed zonder gaten, en met gaten even beperkt als vandaag.

**Branch:** `feature/tijdlijn`, uitgaande van `feature/nulmeting`. Die bevat stap 1 (volledig verwijderen) al; `main` nog niet.

## 9. Testen en acceptatie

### 9.1 Scenario's

Alle scenario's worden gemaakt met de bestaande e2e-client, die streamt zoals de browser en storingen al kan nabootsen, uitgebreid tot een **virtuele browser**. Die krijgt een eigen, instelbare klok en een eigen opnamenummer, en kan per kanaal klokdrift, verspringen, buffer-overloop en verversen nabootsen.

1. Onderbreking van 2 s, 30 s en 5 min op één kanaal.
2. Meerdere onderbrekingen na elkaar op hetzelfde kanaal.
3. Overlappende storingen op verschillende kanalen.
4. Browserrefresh tijdens een storing.
5. Serverherstart tijdens een opname.
6. Volgelopen browserbuffer.
7. Pauze tijdens een storing.
8. Lange pauze (30 min) en hervatten.
9. Kanaal dat later instapt; kanaal dat eerder stopt.
10. Klokdrift: ±200 ppm per kanaal over 2 uur (±1,4 s).
11. Verspringen van de systeemklok in browser en server (±1 uur, ±2 s).
12. Volledige hervatting zonder audioverlies.

### 9.2 Criteria

| Criterium | Eis |
|---|---|
| WAV-hash | Gelijk aan de som van de verstuurde PCM-blokken, zonder ontbrekende blokken en zonder dubbele; byte-exact |
| Audiofragmenten | Byte-identiek aan het overeenkomstige stuk van de bronaudio |
| Chronologische volgorde | 100% van de beurten juist, behalve paren die als `onzeker` zijn gemarkeerd |
| Tijdnauwkeurigheid (virtueel) | ≤ 50 ms tegen de bekende ware tijd, in alle scenario's behalve 5 met gelijktijdige refresh |
| Eerlijke onzekerheid | De werkelijke fout ligt nooit boven de opgegeven `onzekerheid_ms` |
| Gaten | Gemeten duur exact (op het sample) bij buffer-overloop; ≤ 50 ms bij refresh |
| Herhaalbaarheid | Zelfde logboek → zelfde tijdlijnhash |
| Geen regressie in opname en transcriptie | Op de bestaande e2e-scenario's zonder storing: WAV byte-identiek aan nu, en transcript identiek. Lokaal met `small` op de CPU; met `large-v3` bij de eerstvolgende pod-run |

### 9.3 Validatie met echte USB-microfoons (F4)

- Twee of drie losse USB-microfoons in één ruimte, elk op een eigen kanaal.
- Op vaste tijden een korte tik of klap, die alle microfoons horen.
- De piek per kanaal wordt uit de WAV bepaald. Het verschil tussen de sessietijden van dezelfde tik is de fout.
- Een uur opnemen, met een pauze, een refresh en een losgetrokken kabel.
- Eis: ≤ 50 ms over het hele uur, en drift zichtbaar in het logboek.
- Dit vraagt jouw opstelling; de rest van de tests niet.

### 9.4 Regressievoorzieningen

- Benchmarkresultaten en scenario's blijven staan.
- De e2e-client gaat mee naar het nieuwe frameformaat. Het oude formaat verdwijnt, want er zijn geen productieclients.
- Testsessies op de pod en lokaal worden na F1 opnieuw gemaakt. Oude sessies laat de nieuwe code met de melding "geen tijdlijn" zien en niet stilzwijgend verkeerd. Opruimen gebeurt pas na jouw akkoord.

## 10. Keuzes en aandachtspunten

- **A. WebM/MediaRecorder-terugvaloptie.** Zonder PCM-worklet zijn er geen opnamenummers. Advies: de tijdlijn vereist de PCM-modus (`--pcm-input`), die nu al de standaard in Trivias is. De terugvaloptie geeft dan een duidelijke melding. Wil je die terugvaloptie houden, dan moet die apart worden uitgewerkt.
- **B. Stabiliteit van de opname.** F1 raakt de ontvangstlus. Risico: een fout daar kost audio. Daarom:
  - de WAV-schrijver blijft dezelfde;
  - de nieuwe controles beslissen alleen wat dubbel is;
  - bij twijfel schrijft de server de audio weg en maakt hij er een gebeurtenis van; hij gooit nooit audio weg;
  - de regressie-eis byte-identieke WAV is hard.

Geen GPU-pod nodig voor F1 tot en met F3.
