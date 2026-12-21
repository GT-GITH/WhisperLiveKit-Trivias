# Tijdlijn — afronding vóór F4: afspelen, automatische browsertest, voorbereiding F4

Datum: 21-12-2026 · Branch `feature/tijdlijn` · Vervolg op `2026-12-21-tijdlijn-F3-resultaten.md`.

**Afbakening aangehouden:**

- geen wijziging aan anti-lek, ASR of VAD;
- geen GPU-pod;
- geen fysieke F4-uitvoering;
- geen bestaande testgegevens verwijderd.

Alle proefopnames zijn toongeneratoren of klikken in tijdelijke mappen.

## 1. Samenvatting

- **Afspelen met één of enkele kanalen:** technische onderbrekingen verdwenen ongemerkt. Dat is hersteld: elke sprong
  noemt nu wat hij overslaat (§2).
- **De echte browsertest is nu een automatisch onderdeel van de regressiesuite** (§3).
  - Chrome en Edge, 44,1 en 48 kHz, de echte AudioProcessor met zijn WAV-schrijver.
  - Één opdracht, ±2 minuten.
  - De WAV moet **byte voor byte** gelijk zijn aan wat de pagina verstuurde.
  - Drie keer achter elkaar gedraaid: 15/15 geslaagd.
- **De opstartsprong van ±30 ms is opgehelderd en hersteld** (§4.1). Er ging geen audio verloren. Chrome geeft in de
  allereerste `process()`-aanroep van een nieuwe AudioWorklet een verouderde contextpositie. Aangetoond met de fase van
  een toon. Zonder herstel zag de test zelfs 770 ms vals alarm.
- **Vlak na een start of pauze is de uitvoerklok van de browser nog niet stabiel** (§4.2).
  - `getOutputTimestamp` is dan 0, en `outputLatency` loopt op van 0 via 32 naar 42 ms.
  - Er zijn nu extra ankers na 0,25 s en 1 s.
  - Het onderlinge verschil vóór en na een pauze werd daardoor gelijk, in plaats van −55/+37 ms.
- **Belangrijkste nieuwe bevinding — de buffer van de browser** (§4.3). Tussen microfoonspoor en WebAudio zit een
  buffer die per kanaal een eigen, wisselende vertraging geeft (gemeten 0–49 ms onderling). Die buffer laat soms
  ook blokken van 10 ms vallen of verdubbelt ze. De ankers zien dit niet.
  - Gevolg 1: de opgegeven onzekerheid (±11 ms) is in deze proef **te klein**.
  - Gevolg 2: een verlies van 10–100 ms binnen een doorlopend stuk is onzichtbaar voor de tijdlijn.
  - Dit is browser-intern gemeten (headless, nepapparaten). F4 moet uitwijzen hoe groot het met echte microfoons is.
    Daarna is een ontwerpkeuze nodig (§9).
- **Voorbereiding F4** (§5–§8):
  - een klikgenerator die per klik de UTC-tijd bij de DA-omzetter vastlegt;
  - een analysescript dat de criteria automatisch toetst (zelf getoetst tegen de simulator: fout ≤ 0,5 ms, een
    ingebouwde verschuiving van 10 ms wordt gevonden);
  - het herziene technische protocol;
  - een praktijkprotocol voor drie deelnemers;
  - de minimale apparatuur.

## 2. Afspeellogica bij één of enkele kanalen

**Wat er gebeurde.**

- Met een deel van de kanalen speelt de speler alleen de spraakstukken van die kanalen af en springt over de rest.
- Een technische onderbreking (ontbrekende audio, opname onderbroken, gestopt en hervat) ligt nooit in een spraakstuk.
  Ze werd dus altijd overgesprongen.
- Er kwam alleen een melding bij een pauze. **Een onderbreking van de tolk verdween zo ongemerkt uit het afspelen.**

**Herstel** (`app.js`, `overgeslagenTussen()` / `sprongMelding()`).

- Bij elke sprong worden alle pauzes van de sessie en alle technische onderbrekingen van de **gekozen** kanalen tussen
  het huidige punt en het doel genoemd, met rol, soort, duur, nauwkeurigheid en tijdstip. Voorbeeld:
  "Overgeslagen: Tolk · Audio ontbreekt (storing of verbinding weg) · 20 s (berekend) bij 00:30; Pauze 40 s bij 01:00
  (bewust onderbroken, niets opgenomen)."
- Dat geldt ook voor een sprong naar het einde.
- Opgenomen stilte wordt nooit genoemd: dat is gewoon audio.
- Een onderbreking van een kanaal dat niet gekozen is, wordt niet genoemd: dat kanaal hoort men niet.
- De melding blijft 10 s staan.

**Tests.**

- `node tests/test_tijdlijn_browser.js`, deel 3: de pure functies met een tijdlijn met storing op de tolk en een pauze.
  - Alleen de tolk gekozen → de storing wordt genoemd.
  - Alleen de medewerker gekozen → niets.
  - Sprong over de pauze → de pauze wordt genoemd.
  - Sprong naar het einde → wordt genoemd.
- In de echte browser (§3): bij afspelen met alleen de tolk moet de melding "Overgeslagen" en "gestopt en later hervat"
  bevatten. Met beide kanalen moet de pauzemelding komen.

## 3. Automatische browsertest (regressiesuite)

```
python tests/test_browser_echt.py                                  # alles, ±2 min
python tests/test_browser_echt.py chrome 44100 8811 apparaat       # één combinatie
```

**Wat echt is:**

- de pagina zoals de server hem uitlevert;
- AudioContext, AudioWorklet en recorder-worker van de browser;
- WebSocket `/ws`, de ontvangst en het tijdlijnlogboek;
- **de echte `AudioProcessor` met zijn WAV-schrijver**;
- de REST-eindpunten, het terugluisterscherm en de speler.

**Wat nagebootst is:**

- **De ASR.** Transcriptie staat uit; een hulpje schrijft per 2 s een regel.
- **De microfoon.** Twee bronnen:
  - **apparaat:** Chrome's eigen nepmicrofoon speelt een patroonbestand af, via de echte opnameweg van de browser;
  - **generator:** een toon uit een eigen AudioContext. Beide kanalen krijgen dezelfde inhoud op hetzelfde moment,
    zodat de onderlinge synchronisatie meetbaar is.
- **De bemonsteringsfrequentie.** De AudioContext krijgt 44,1 of 48 kHz opgelegd.

**Eén technische aanpassing in het harnas, geen productcode.** Zonder transcriptie wacht de AudioProcessor na elke
0,1 s audio 0,1 s. Dat is een upstream-rem voor de stand "alleen sprekerherkenning". Ontvangen kan dan hooguit
realtime, en onder belasting liep het 3–5 s achter. In productie staat transcriptie aan en bestaat die rem niet.
Het harnas schakelt alleen die rem uit; de AudioProcessor zelf is ongewijzigd.

**Combinaties.**

- Chrome en Edge × 44,1 en 48 kHz met de nepmicrofoon. Deze vier draaien tegelijk.
- Chrome 48 kHz met de generator voor de tijdmeting. Deze draait eerst alleen, omdat de belasting van vier browsers de
  buffer van de browser laat schommelen.

**Scenario.**

1. Start met 2 kanalen.
2. Pauze ±3 s.
3. Verbinding van de tolk verbroken (herstel en nasturen).
4. Pagina verversen tijdens de opname.
5. Wachten tot de server beide kanalen echt heeft opgegeven.
6. Sessie openen, "Doorgaan".
7. Stop.
8. Terugluisteren met beide kanalen en met één kanaal.

**Controles** (een fout laat de test falen):

1. Geen JavaScript-fout in de pagina.
2. **Integriteit van onze keten.** Per kanaal en reeks is de WAV byte-gelijk aan de PCM die de recorder-worker afgaf.
   - De test tapt die PCM in de pagina af.
   - Bij verversen bewaart de aftap het laatste stuk in `sessionStorage`, omdat het anders verloren gaat.
   - Alleen het staartje dat bij het verversen nog niet verstuurd was (< 1 s) mag ontbreken. Dat valt in de
     gemarkeerde onderbreking.
   - Dit dekt transport, nasturen, ontvangst en WAV-schrijver.
3. **Tijdlijn.**
   - Precies één pauze, even lang als tussen de twee kliktijden op de pagina (±50 ms; gemeten 0–4 ms verschil).
   - "Gestopt en hervat" op elk kanaal.
   - Geen ontbrekende audio (het nasturen werkte).
   - Geen tijd onbekend.
   - Geen valse "opname onderbroken".
4. **UI.**
   - Markeringen voor pauze en gestopt-en-hervat in het transcript.
   - Grijze en rode banen.
   - Pauzemelding bij beide kanalen.
   - Onderbrekingsmelding bij één kanaal.
5. **Relatieve synchronisatie (generator).** Boven 100 ms is het een fout.

**Gemeld als BEKEND (geen fout van onze keten; F4 meet het):**

- relatief boven 50 ms of buiten de opgegeven onzekerheid;
- verschuivingen van de inhoud binnen een doorlopend stuk (§4.3).

**Resultaten** (drie volledige runs na alle herstelpunten, elk ±1 min 45 s, op deze laptop zonder GPU):

| | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| Combinaties geslaagd | 5/5 | 5/5 | 5/5 |
| Pauze tijdlijn vs. kliktijden op de pagina | alle combinaties ≤ 4 ms verschil | idem | idem |
| WAV byte-gelijk aan pagina | ja, alle reeksen | ja | ja |
| Relatief per stuk (generator) | 8,7 / 8,7 / 37–47 ms | 0–10 / 0 / 38 ms | 38–48 / 28 / 39–49 ms |

Snelheid: één combinatie ±40 s, de hele suite ±1 min 45 s. Hardware: deze laptop (12 threads), geen GPU.

## 4. Bevindingen uit de browsertest

### 4.1 De opstartsprong (±30 ms) — opgehelderd en hersteld

**Waarneming.**

- Elke reeks begon met één blok op contextpositie 0. Het volgende blok kwam 2 ms later op de wandklok, maar 770 ms
  (of 10,7 ms) later volgens de contextpositie.
- Gevolg: "Opname onderbroken · 770 ms (berekend)", en in F3 "30 ms".

**Experiment** (los van de app; een worklet die zijn eerste aanroepen rapporteert, herhaald).

- Ook met een oscillator in dezelfde context meldt de eerste `process()`-aanroep vaak een te vroege positie (gezien:
  8 tot 770 ms).
- De **fase van de toon** loopt in alle gevallen waarin dat te onderscheiden is naadloos door van blok 1 naar blok 2.
- Er ontbreekt dus geen audio: de `currentFrame` van de allereerste aanroep is verouderd.

**Herstel.**

- `pcm_worklet.js` geeft de contextpositie van de eerste aanroep niet door; het eerste anker komt van blok 2.
- `tijdlijn.py` splitst alleen nog op echte breuken, niet op het eerste anker van een reeks.

**Tests.**

- `node tests/test_tijdlijn_browser.js`: eerste blok zonder positie → anker bij blok 2, geen breuk.
- `tests/test_tijdlijn_grenzen.py::test_echte_browser_eerste_blok_zonder_positie`, met een echt Chromium-logboek als
  fixture. Faalt zonder het herstel.

### 4.2 Uitvoerklok niet stabiel vlak na start of pauze — extra vroege ankers

- Bij de meeste reeksstarts was `getOutputTimestamp()` bij het eerste anker nog 0. Ook `outputLatency` was nog niet
  stabiel (0 → 32 → 42 ms).
- Het volgende anker kwam pas na 5 s. Een deel korter dan 5 s viel dus terug op de ontvangsttijd, of rekende met een
  te lage uitvoervertraging.
- Gevolg in de proef: vóór de pauze −55 ms onderling, erna +37 ms.

**Herstel.**

- De recorder-worker stuurt na elke start of breuk extra ankers na 0,25 s en 1 s, daarna elke 5 s.
- Daarna was het onderling verschil vóór en na de pauze gelijk (8,7/8,7 ms en 0/0 ms).
- Test in `test_tijdlijn_browser.js`.

**Controle van de berekening met de uitvoervertraging.**

- `tijdlijn._ankertijd` trekt `outputLatency` af van `getOutputTimestamp().performanceTime`. Volgens de specificatie
  is dat het moment van *afspelen*; het blok werd eerder *gerenderd*.
- Klopte die aftrek niet, dan zou de browser-interne absolute meting rond −42 of −84 ms uitkomen. Gemeten is mediaan
  +5 tot +26 ms (tijdlijn iets later dan de werkelijke opname), passend bij de buffer van §4.3.
- Conclusie: de aftrek klopt in Chrome. `baseLatency` (10 ms) wordt niet afgetrokken. Of dat juist is, moet F4 met een
  externe referentie uitwijzen (zie §5, uitvoervertraging).

**Akoestische looptijd** (de tijd die geluid door de lucht nodig heeft: 2,9 ms per meter).

- De tijdlijn rekent die bewust **niet** mee: hij geeft het moment waarop het geluid de microfoon bereikt.
- Bij F4 trekt het analysescript per kanaal afstand/343 m/s af van de referentie.
- In een gehoorkamer (1–3 m) is het onderling verschil 3–9 ms. Dat is reëel, maar geen fout van de tijdlijn.

### 4.3 De buffer van de browser tussen spoor en WebAudio — open punt

**Waarneming.**

- Binnen een doorlopend stuk, met aaneengesloten contextposities, opnamenummers en bytes, verschuift de **inhoud**
  soms met een veelvoud van ±10 ms (gezien tot ±100 ms), vaak in de eerste seconden van een stroom.
- Onderling tussen twee kanalen met dezelfde bron: per stuk constant, maar per run anders, 0 tot 49 ms.
- Absoluut (browser-intern, generator): mediaan +5 tot +26 ms per run.

**Oorzaak (zo ver aantoonbaar).**

- De browser vervoert audio van het microfoonspoor naar WebAudio in blokken van 10 ms via een buffer.
- `MediaStreamTrack.stats` (Chrome en Edge) meldt dat alle frames geleverd zijn; het verlies zit dus ná het spoor, in
  die buffer.
- Onze keten telt elk sample, en de byte-vergelijking (§3) bewijst dat er na de worklet niets verloren gaat. Dit
  gebeurt vóór onze code.

**Gevolgen.**

- (1) De opgegeven onzekerheid (±11 ms) dekt deze vertraging niet: in de proef lag een flink deel van de flanken onderling
  verder uit elkaar. Volgens criterium (b) van F4 is een te kleine onzekerheid een fout.
- (2) Een verlies van 10–100 ms binnen een stuk is voor de tijdlijn onzichtbaar.

**Voorbehoud.** Dit is gemeten met nepapparaten in een headless browser, met klokken die op timers lopen. Met echte
microfoons kan het veel kleiner zijn (alleen klokdrift: enkele blokken per uur) of vergelijkbaar. Dat meet F4, met
`scripts/tijdlijn_f4/analyse.py` (onderdeel "doorlopendheid").

**Bijvangst voor F4.**

- Het anker bevat nu `spoor`: de ruwe `track.stats` (geleverd, totaal, latentie, frequentie). Zo ziet F4 ook verlies
  vóór WebAudio.
- Chrome en Edge bieden `MediaStreamTrackProcessor`: audio per 10 ms met een opnametijdstempel, zonder de
  WebAudio-buffer. In beide getest: het werkt.

## 5. Relatieve synchronisatie en absolute tijdnauwkeurigheid

| | Relatief | Absoluut |
|---|---|---|
| Vraag | Liggen twee kanalen goed ten opzichte van elkaar? (Wie sprak eerst; tolkbeurt na vraag) | Klopt de kloktijd in het verslag met de werkelijke tijd? |
| Hangt af van | Ankers per kanaal, buffer van de browser per kanaal, klokdrift tussen microfoons | Alles van relatief, plus de serverklok (NTP), de kloksynchronisatie pagina-server en vertragingen die voor alle kanalen gelijk zijn |
| Meten | Eén geluid (klik of klap) op alle microfoons; verschil op sessietijd, min het verschil in afstand/343 | Klik met bekende UTC (klikgenerator) en bekende afstand; kloktijd min (UTC + uitvoercorrectie + afstand/343) |
| Systeemklok nodig | Nee | Ja (generator-pc en server NTP-gesynchroniseerd, of dezelfde pc) |
| Norm (voorgesteld) | ≤ 50 ms | ≤ 50 ms; met alleen systeemklok "ca." en de opgegeven onzekerheid |

## 6. F4 — herzien technisch protocol

**Doel.**

- Vaststellen of de sessietijd per kanaal binnen 50 ms ligt, relatief en absoluut.
- Vaststellen of de opgegeven onzekerheid klopt.
- Vaststellen of onderbrekingen juist worden ingedeeld.
- Vaststellen hoe groot de buffer van §4.3 is met echte microfoons.

Dit alles met echte USB-microfoons in Chrome en Edge.

**Opzet.**

- **Server:** de echte TriviasServer op dezelfde laptop. Voor de tijd is geen model nodig; een klein model op CPU mag
  ook.
- **Klikgenerator:** `scripts/tijdlijn_f4/klikgenerator.py` op dezelfde laptop als de server, dus dezelfde klok.
  - Speelt via een **bedrade** luidspreker elke 1,5–2,5 s (vaste reeks) een klik van 5 ms op 2 kHz.
  - Legt per klik de UTC-tijd bij de DA-omzetter vast.
- **Microfoons** op gemeten afstanden van de luidspreker (rolmaat, ±1 cm = ±0,03 ms).
- **Uitvoervertraging van de luidspreker.**
  - De klikgenerator gebruikt de DA-tijd van de driver; daar zit de buffer van de driver al in.
  - `--kalibreer` toetst met een kabel van uitgang naar ingang of de driver de waarheid zegt.
  - Ná de DA-omzetter is de vertraging bij een analoge luidspreker < 1 ms. **Geen Bluetooth- of USB-luidspreker**:
    die hebben een eigen, onbekende buffer.
  - Op deze laptop staan alleen MME en DirectSound; WASAPI is beter. Met een eenvoudige USB-geluidskaart is de
    kalibratie betrouwbaarder.
- **Akoestische looptijd:** het analysescript trekt per kanaal afstand/343 m/s af.
- **Ruimte:** stil. De klikken zijn 2 kHz; het script filtert daarop, zodat spraak de meting niet stoort.

**Scenario's** (elk ±5 min tenzij vermeld; telkens in Chrome én Edge).

| # | Scenario | Te controleren |
|---|---|---|
| 1 | Start, 5 min door | (a)(b)(c); geen valse "opname onderbroken" bij de start (§4.1) |
| 2 | Eén microfoon op 44,1 kHz, de ander op 48 kHz (Windows: Eigenschappen → Geavanceerd) | idem; drift tussen de twee |
| 3 | Pauze 30 s en 10 min | pauze juist en ±50 ms; extra vroege ankers geldig (`ots_perf` ≠ 0 bij het anker van 1 s) |
| 4 | Netwerk 5 s en 60 s weg (wifi uit) | nasturen zonder verlies; buffer vol: `ontbreekt` exact |
| 5 | Pagina verversen, Doorgaan | `gestopt_en_hervat` ±50 ms; klikken daarna ≤ 50 ms |
| 6 | USB-microfoon eruit en erin | indeling en de tijd daarna |
| 7 | Laptop dicht (slaapstand) 1 min | wat de klokken doen; eerlijk "onbekend" waar het niet te bepalen is |
| 8 | Serverherstart tijdens opname | systeemklokpad "ca.", fout ≤ opgegeven onzekerheid |
| 9 | 2 uur doorlopend | drift; doorlopendheid (§4.3) over lange tijd; fout aan het eind ≤ 50 ms |
| 10 | Twee laptops, elk een kanaal (NTP aan) | relatief ≤ 50 ms via de server |

**Criteria (vooraf vastgelegd; script geeft GEHAALD / NIET GEHAALD).**

- (a) Absoluut en relatief: |fout| ≤ 50 ms bij ≥ 99 % van de klikken, en geen enkele boven 100 ms.
- (b) ≥ 95 % binnen de opgegeven `tijd_onzekerheid_ms`.
- (c) Doorlopendheid: geen sprong > 2 ms tussen klikken binnen één stuk.
- (d) Indeling: elke onderbreking het juiste soort, vergeleken met het draaiboek (handmatig, script toont de tijdas).
- (e) Snelheid en hardware: CPU-belasting van browser en server; rekentijd van de tijdlijn na 2 uur.

**Uitvoering per scenario.**

```
python scripts/tijdlijn_f4/klikgenerator.py --apparaat <n> --duur 330 --uit klikken_sc1.jsonl
(in de browser: opname starten, draaiboek volgen, Stop)
python scripts/tijdlijn_f4/analyse.py --map recordings --sessie <id> --klikken klikken_sc1.jsonl \
    --afstand employee=1.00 interpreter=2.00 --json sc1.json
```

## 7. Praktijkprotocol — drie deelnemers, fictieve gehoorinhoud

**Doel.** In een realistische situatie nagaan of de tijdlijn klopt:

- sprekers door elkaar;
- tolkbeurten;
- echte pauzes en storingen.

Ook nagaan of het terugluisteren en het verslag voor een gebruiker begrijpelijk zijn.

**Deelnemers en rollen.**

- **Medewerker:** stelt de vragen in het Nederlands.
- **Aanvrager:** antwoordt in het Turks of een andere ondersteunde taal. **Alleen fictieve inhoud**: een vooraf
  geschreven verhaal, geen echte persoonsgegevens of eigen ervaringen.
- **Tolk:** vertaalt.

Elk heeft een eigen USB-microfoon. Optioneel een tweede laptop voor de tolk.

**Voorbereiding.**

- Schriftelijke toestemming van de deelnemers voor het opnemen van hun stem, voor dit testdoel. Afspraak dat de
  opnames na afloop worden verwijderd (de beheerder verwijdert ze zelf).
- Draaiboek met fictieve inhoud, ±20 min, met vaste momenten voor de gebeurtenissen hieronder.
- De begeleider (jij) noteert per gebeurtenis de kloktijd op een gesynchroniseerde klok (telefoon met netwerktijd).

**Synchronisatiemomenten:** de begeleider klapt drie keer, met een paar seconden ertussen, midden in de kamer. Elke
klap komt op alle microfoons. Het script (`--klappen`) meet zo het onderlinge verschil zonder klikgenerator. Doe dit
aan het begin, na elke gebeurtenis en aan het eind. Deelnemers klappen niet tegelijk: dan is niet te zeggen welke klap
welke is.

**Draaiboek** (gebeurtenissen):

1. Start → begroeting.
2. Na ±3 min: medewerker drukt **Pauze**, 2 min, Hervatten.
3. Na ±6 min: **wifi** van de laptop 20 s uit.
4. Na ±9 min: tolk en aanvrager **praten even door elkaar** (overlap, 10 s).
5. Na ±12 min: **pagina verversen** (F5), dan "Doorgaan".
6. Na ±15 min: de tolk **trekt de USB-microfoon eruit**, 10 s, terug.
7. Na ±18 min: Stop.

**Na afloop, door de deelnemers samen met de begeleider** (checklist):

- Staat elke gebeurtenis op de goede plek in het transcript en in de banen, met het goede soort?
- Klopt de kloktijd van de gebeurtenissen met de notities (±1 s volstaat hier)?
- Afspelen met alleen de tolk: worden de onderbrekingen in de melding genoemd?
- Afspelen met alle kanalen: wordt de pauze overgeslagen met melding?
- Gehoorverslag: kloktijden, pauzeregel, onderbrekingen, begrijpelijk voor iemand die er niet bij was?
- Is er spraak die niet in het transcript staat maar wel te horen is? (dat is ASR, niet de tijdlijn, maar noteren)

**Automatisch na afloop:** `analyse.py --klappen` geeft het onderlinge verschil per klap en de tijdas per kanaal.

## 8. Minimale apparatuur en wat automatisch kan

**Minimaal nodig:**

| Wat | Waarom | Opmerking |
|---|---|---|
| Laptop met Chrome en Edge | is er | ook server en klikgenerator |
| 2 USB-microfoons van verschillend type | relatieve synchronisatie, 44,1/48 kHz | een derde voor het praktijkprotocol (3 deelnemers) |
| Bedrade, actieve luidspreker (3,5 mm) | referentieklikken | geen Bluetooth, geen USB-luidspreker |
| Rolmaat | afstand → akoestische looptijd | |
| Stille ruimte | detectie van de klikken | |

**Sterk aanbevolen:** een eenvoudige USB-geluidskaart met in- en uitgang plus een korte jack-kabel.
Daarmee:

- kalibreer je de uitvoervertraging (`--kalibreer`);
- loop je niet tegen de onbetrouwbare tijden van MME aan.

**Optioneel:**

- een tweede laptop (scenario 10, en de tolk in het praktijkprotocol);
- een telefoon met netwerktijd (notities in het praktijkprotocol).

**Automatisch versus handmatig:**

| Onderdeel | Automatisch | Handmatig |
|---|---|---|
| Hele keten browser → WAV → tijdlijn → UI, Chrome en Edge, 44,1/48 kHz, zonder apparatuur | `tests/test_browser_echt.py` | — |
| Klikken afspelen met UTC-tijd per klik | `klikgenerator.py` | luidspreker en microfoons neerzetten, afstanden meten |
| Kalibratie uitvoervertraging | `klikgenerator.py --kalibreer` | kabel insteken |
| Absolute en relatieve fout, onzekerheid, doorlopendheid, gemiste klikken, criteria (a)(b)(c) | `analyse.py` | — |
| Klappen in het praktijkprotocol | `analyse.py --klappen` | klappen |
| Scenario's uitvoeren (pauze, wifi uit, verversen, USB eruit, slaapstand) | — | volgens draaiboek |
| Indeling van onderbrekingen (d) | script toont de tijdas | vergelijken met draaiboek |
| Begrijpelijkheid UI en verslag | — | deelnemers + begeleider |

## 9. Resterende beperkingen en open beslissingen

1. **Buffer van de browser (§4.3).** De belangrijkste open vraag voor F4. Als echte microfoons dezelfde orde geven
   (tientallen ms onderling, soms 10–100 ms verlies), dan zijn er twee richtingen. Beide pas na de F4-meting, en met
   jouw akkoord:
   - **(A) De onzekerheid eerlijk groter maken** (een vaste marge voor de browserbuffer). Eenvoudig, maar het verlies
     blijft onzichtbaar.
   - **(B) Opnemen via `MediaStreamTrackProcessor`** in Chrome en Edge: audio met een opnametijdstempel per 10 ms,
     zonder WebAudio-buffer. Verlies wordt dan zichtbaar als sprong in de tijdstempels. Dit is een ontwerpwijziging
     van de opnameketen. Firefox en Safari ondersteunen het niet; daar blijft de huidige weg.
   - Mijn voorkeur, na de meting: (B) voor Chrome en Edge, met (A) als terugval.
2. **Headless ≠ echte hardware.** De browsertest gebruikt nepapparaten; klokdrift, USB-gedrag en slaapstand worden pas
   in F4 echt getoetst.
3. **De klikgenerator is niet op hardware getest** (afspelen zou geluid maken op deze laptop). De analyse is getoetst
   tegen de simulator; de generator gebruikt dezelfde klik en hetzelfde schema.
4. **`baseLatency` wordt niet afgetrokken** (§4.2). F4 laat zien of dat moet.
5. **De relatieve meting in de browsertest kan alleen met de generatorbron.** De nepmicrofoon begint per kanaal op een
   eigen plek in het bestand.

## 10. Bewust niet gedaan

- Geen fysieke F4, geen anti-lek, geen wijziging aan ASR, VAD of decodering, geen GPU-pod.
- Geen ontwerpwijziging voor de browserbuffer (§9.1): eerst meten.
- Geen bestaande testgegevens verwijderd. De proefopnames staan in tijdelijke mappen van het besturingssysteem.
