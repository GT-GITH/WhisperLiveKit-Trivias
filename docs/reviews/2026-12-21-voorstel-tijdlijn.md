# Voorstel: tijdlijn bij onderbrekingen op afzonderlijke kanalen

Datum: 21 december 2026 · Status: voorstel, nog niets gebouwd · Hoort bij bevinding N2 uit `2026-12-20-beoordeling-externe-review.md`

## 1. Kort

Elk kanaal heeft een eigen WAV en een eigen klok: de positie in die WAV (kanaaltijd). Het transcript, de vertaalvergelijking, het verslag, het afspelen en de anti-lek leggen de kanalen nu naast elkaar alsof kanaaltijd 0 voor iedereen hetzelfde moment is. Dat klopt zolang geen enkel kanaal audio mist. Mist één kanaal audio, dan loopt dat kanaal daarna voor op de andere, en dat blijft zo tot het einde van het gehoor.

Voorstel:
- De WAV en de kanaaltijd blijven precies zoals ze zijn. Het audiofragment blijft op kanaaltijd berusten (byte = ms × 32).
- Daarnaast komt een **sessietijd**: één gezamenlijke klok voor de hele sessie. Elk kanaal krijgt een omrekentabel van kanaaltijd naar sessietijd, met per stuk de bron en de onzekerheid.
- Volgorde, koppeling van beurten, verslag, afspelen en uitlijning gaan op sessietijd. Bewijs en audiofragmenten blijven op kanaaltijd.
- De omrekening komt uit **tijdankers** die de browser vanaf nu meestuurt. Voor oude sessies zonder ankers maakt de server een benadering uit wat al in `meta.json` staat. Die benadering wordt altijd als minder zeker gemarkeerd.

Er komt geen audio bij en er wordt geen stilte in de WAV gezet. Een gat blijft een gat; alleen de plek ervan op de gezamenlijke tijdlijn wordt vastgelegd.

## 2. Het probleem, zoals de code het nu doet

### Wanneer loopt een kanaal uit de pas

| Situatie | Wat er in de WAV gebeurt | Gevolg nu |
|---|---|---|
| Verbinding kort weg, browserbuffer houdt alles vast | Browser stuurt de gemiste audio na vanaf `received_bytes`; WAV is naadloos | Geen probleem |
| Browserbuffer liep vol (`resume_lost_ms`) | Een deel van de audio ontbreekt; de WAV loopt gewoon door | Kanaal loopt `lost_ms` voor op de andere |
| Pagina ververst of browser herstart tijdens de storing (`resume_restart`) | Alle audio van de storing ontbreekt | Kanaal loopt de hele storingsduur voor |
| Server herstart, hervatten vanaf schijf (fase 3) | Nieuwe processor gaat verder in de bestaande WAV | Idem |
| "Doorgaan met deze sessie" met een **nieuw** kanaal | Bestaande kanalen gaan verder in hun WAV, het nieuwe kanaal begint op 0 | Kanaaltijd 0 van het nieuwe kanaal valt samen met het begin van het gehoor; de werkelijke start was bijvoorbeeld 40 minuten later |
| Start | Kanalen starten tegelijk (`Promise.all`), maar elk met een eigen microfoon en `AudioContext` | Kleine verschuiving (tientallen tot honderden ms); het lekmodel meet die nu uit de audio |
| Pauze | Alle kanalen stoppen; per 15 s komt 100 ms keep-alive-stilte in elke WAV | Geen onderlinge verschuiving, maar kanaaltijd loopt niet meer gelijk met de klok op de muur |

De onderbreking zelf wordt al goed vastgelegd: `mark_interruption_gap` (`TriviasServer.py:244`) zet in `meta.json` de plek in de opname (`audio_ms`), de verloren duur (`lost_ms`) of de kloktijden van begin en einde (`from`, `to`). Alleen gebruikt niets die verschuiving daarna.

### Waar de kanalen nu op kanaaltijd naast elkaar worden gelegd

| Plek | Code | Effect van een gat |
|---|---|---|
| Samengevoegd transcript | `_load_merged_transcript`, sorteert op `start_ms` (`TriviasServer.py:1108`) | Antwoorden vóór de vragen (nagebootst met een gat van 30 s) |
| Vertaalvergelijking | `tolkcontrole.py:105`, beurten gesorteerd op `start_ms` | Verkeerde beurten worden met elkaar vergeleken |
| Gehoorverslag | `gehoorverslag.py:104-206`, volgorde en tijdstempels | Verkeerde volgorde in het verslag |
| Afspelen (mix) | `/audio-mix`, zelfde ms-stuk uit elke WAV (`TriviasServer.py:1640`) | Na het gat hoor je de kanalen door elkaar heen verschoven |
| Afspelen (meelezen, overslaan van stiltes) | `app.js` (`highlightSegmentAt`, `speech_regions`) | Verkeerde regel gemarkeerd |
| Anti-lek bij Ververs | `leak_model.py`: één verschuiving per kanaalpaar, hoogstens 5 s (`MAX_LAG_S`) | Boven 5 s geen uitlijning meer; daaronder één vaste verschuiving die vóór het gat goed is en erna niet |

## 3. Uitgangspunten

1. **De WAV wordt nooit aangeraakt.** Geen stilte invoegen, niet knippen, niet opnieuw schrijven.
2. **Kanaaltijd blijft de sleutel naar het bewijs.** `start_ms`/`end_ms` in de transcriptbestanden houden hun betekenis. Er is dus geen migratie van bestaande gegevens nodig.
3. **Sessietijd is afgeleid.** Hij wordt berekend uit vastgelegde ankers en de onderbrekingen in `meta.json`, is herhaalbaar en draagt zijn herkomst mee.
4. **Onzekerheid is zichtbaar.** Ligt de volgorde van twee beurten binnen de onzekerheid van de omrekening, dan staat er "volgorde onzeker" en geen stille keuze.
5. **Geen ingreep in de ASR-keten.** Herkenning, VAD, segmentering en decodering blijven zoals ze zijn. Het enige onderdeel uit de verboden lijst dat geraakt wordt is de uitlijning in de anti-lek (stap T4). Die komt pas na een eigen meting en een eigen akkoord.

## 4. Drie tijden

| Tijd | Wat het is | Waarvoor |
|---|---|---|
| **Kanaaltijd** | ms vanaf het begin van de WAV van dat kanaal | Audiofragment, bewijs, alle opgeslagen `start_ms`/`end_ms` |
| **Sessietijd** | ms vanaf het nulpunt van de sessie (het moment dat het eerste kanaal begon op te nemen), op één klok, pauzes en gaten meegeteld | Volgorde, koppeling, afspelen, uitlijning, weergave |
| **Kloktijd** | Datum en tijd (UTC, weergegeven in Nederlandse tijd) | Herkomst en verslag: "om 10:32:15 zei …" |

Kloktijd = starttijd van de sessie + sessietijd. Die volgt dus vanzelf, zodra de sessietijd bekend is.

**Pauzes.** Sessietijd telt de pauze mee, kanaaltijd niet (de WAV staat dan bijna stil). Voor de volgorde maakt dat niets uit, want alle kanalen pauzeren tegelijk. Het maakt wel uit voor wat er in het verslag staat; zie keuze 1 in hoofdstuk 10.

## 5. Waar de sessietijd vandaan komt

### 5.1 Nieuwe sessies: tijdankers uit de browser

Alle kanalen lopen in één browserpagina. Die pagina heeft één gezamenlijke klok (`performance.timeOrigin + performance.now()`), ook al heeft elk kanaal een eigen `AudioContext`. De browser stuurt per kanaal **ankers** mee: paren van

- *samplepositie in het kanaal*: het aantal samples dat de browser voor dit kanaal heeft verstuurd, dezelfde teller waarmee het nasturen na een storing werkt, en
- *tijdstip op de gezamenlijke klok* waarop die sample werd opgenomen.

Wanneer:
- bij de start van elk kanaal;
- bij elke hervatting na een storing of pauze;
- daarna elke 10 seconden. Zo ziet de server ook of de geluidskaarten van twee microfoons uit elkaar lopen (klokdrift). Bij de resample-meting van 7 december is geen drift gezien, maar losse USB-microfoons kunnen elk een eigen klok hebben.

Een anker is een klein tekstbericht over dezelfde WebSocket, los van de audio. De audioframes blijven ongewijzigd. De server schrijft elk anker append-only weg in `recordings/session_<id>_<kanaal>.tijd.jsonl`, samen met zijn eigen ontvangsttijd als controle.

Het voordeel: een gat hoeft niet te worden geschat. Na een gat laat het volgende anker zien dat de klok verder is gelopen dan de samples, en het verschil is precies de ontbrekende tijd. Dat geldt ook voor een kanaal dat later in de sessie instapt.

**Na verversen van de pagina** begint `performance.now()` opnieuw. Daarom staat in elk anker ook de absolute tijd (`timeOrigin + now`). Over het gat heen wordt de systeemklok van de pc gebruikt. Dat is iets minder nauwkeurig, want de klok kan door tijdsynchronisatie een fractie verspringen. Dat stuk krijgt bron `wandklok-browser` met een grotere onzekerheid.

**Hoe precies het tijdstip van opname te bepalen is**, moet nog gemeten worden: aankomsttijd van het frame in de worklet min de framelengte, of `AudioContext.getOutputTimestamp()`. Verwachting: binnen 10 tot 50 ms per anker, en door de reeks ankers te middelen nauwkeuriger. Dit is de eerste meting van stap T2.

### 5.2 Bestaande sessies zonder ankers: benadering uit `meta.json`

| Stuk | Bron | Onzekerheid |
|---|---|---|
| Verschuiving bij de start | Akoestisch gemeten (lekmodel, kruiscorrelatie) als die duidelijk genoeg is; anders 0 | Akoestisch: ~10 ms; aangenomen 0: onbekend, als "onzeker" gemarkeerd |
| Kanaal dat later instapt | Tijdstempel in de bestandsnaam van de WAV (`session_<id>_<kanaal>_<UTC>`), op de seconde | ±1 s |
| Gat met bekende verloren duur | `lost_ms` (door de browser geteld) | Exact (in bytes) |
| Gat door verversen of serverherstart | `to − from` uit `meta.json` (kloktijd van de server) | Enkele seconden: `from` is de laatst ontvangen audio |

Na de omrekening kan het lekmodel per stuk tussen twee gaten controleren of de kanalen akoestisch kloppen. Blijft er een verschil van meer dan de opgegeven onzekerheid, dan wordt dat gemeld. Er wordt niet stil gecorrigeerd.

## 6. De tijdlijn zelf

Een nieuw, zuiver module `whisperlivekit/tijdlijn.py` (geen server, geen model, los te testen):

- **Invoer:** `meta.json` (onderbrekingen, kanalen) en, als die er zijn, de ankerbestanden.
- **Uitvoer per kanaal:** een lijst stukken `{kanaal_van_ms, kanaal_tot_ms, sessie_van_ms, bron, onzekerheid_ms}`, plus per gat `{sessie_van_ms, sessie_tot_ms, kanaal_ms}`.
- **Functies:**
  - `kanaal_naar_sessie(kanaal, ms)`;
  - `sessie_naar_kanaal(kanaal, ms)`: geeft "geen opname" binnen een gat;
  - `tijdlijn_hash()`.
- **Versie:** de berekening heeft een versienummer. Uitkomst en versie gaan mee in de herkomst, zodat een latere herberekening te herleiden is.

De tijdlijn wordt bij elk verzoek uit de opgeslagen gegevens berekend en niet als nieuwe waarheid opgeslagen. Bij **Vaststellen** komen de ankerbestanden en de berekende tijdlijn (met hash en versie) in het manifest. Bij **Verwijderen** vallen de ankerbestanden onder `session_<id>…` en gaan ze dus mee weg (`session_files.py`).

## 7. Wat er per plek verandert

| Plek | Na de wijziging |
|---|---|
| Samengevoegd transcript | Sorteren op sessietijd. Elk segment krijgt in het antwoord er `sessie_start_ms`, `sessie_end_ms` en `tijd_onzeker` bij. Opgeslagen `start_ms` blijft kanaaltijd |
| Gat-markering | Komt op de sessietijd van het gat, met de duur, en is zichtbaar op alle kanalen ("tolk: geen opname 10:32–10:33") |
| Vertaalvergelijking | Beurten op sessietijd. De tijdlijnhash gaat mee in `Huidig`, dus een gewijzigde tijdlijn maakt een vergelijking "Verouderd" |
| Gehoorverslag | Volgorde op sessietijd; tijdstempel volgens keuze 2 |
| Audiofragment per regel | Ongewijzigd: kanaaltijd × 32 |
| Afspelen (mix) | Per kanaal het stuk WAV dat bij het gekozen sessievenster hoort. In een gat speelt dat kanaal niets af, en het scherm toont dat. Dit bestaat alleen tijdens het afspelen; de WAV blijft onaangeroerd |
| Meelezen, stiltes overslaan | Op sessietijd |
| Anti-lek bij Ververs | Per stuk tussen twee gaten uitlijnen, met de verwachte verschuiving uit de tijdlijn als startpunt. Zoeken gebeurt alleen in een smal venster eromheen, dus de grens van 5 s doet er niet meer toe. Alleen na eigen meting (stap T4) |
| Live-scherm tijdens het gehoor | Voorlopig niet; live is alleen een indruk. Kan later op dezelfde ankers |

## 8. Stappen

| Stap | Inhoud | Raakt | GPU nodig |
|---|---|---|---|
| **T1** | `tijdlijn.py` met de benadering voor sessies zonder ankers (5.2). Gebruiken voor volgorde, gat-markering, vertaalvergelijking en verslag | Server en verslag; geen browser, geen ASR | Nee |
| **T2** | Ankers in de browser + opslag, manifest, verwijderen. Eerst de nauwkeurigheidsmeting (5.1) | Browser en server | Nee |
| **T3** | Afspelen op sessietijd (mix, meelezen, overslaan) | Browser en `/audio-mix` | Nee |
| **T4** | Anti-lek per stuk uitlijnen | `leak_model.py` en `cross_channel_gate.py` | Nee (numpy); wel regressiemeting op bestaande opnames |

T1 lost het grootste zichtbare probleem al op (antwoorden vóór vragen), ook voor bestaande sessies, en verandert niets aan de opname. De beurtkoppeling bouwt daarna op T1 voort.

## 9. Hoe we weten dat het werkt

Alles kan zonder GPU: de tijdlijn is rekenwerk en de bestaande transcripten worden alleen anders gesorteerd.

**Testgevallen (nagebootst, met bekende juiste volgorde uit het scenarioscript):**
- gat van 2 s, 30 s en 5 min op één kanaal;
- verversen van de pagina tijdens de storing;
- volle browserbuffer;
- serverherstart;
- kanaal dat later instapt;
- pauze tijdens een storing;
- twee kanalen met een gat op verschillende momenten.

**Criteria:**

| Criterium | Eis |
|---|---|
| WAV ongewijzigd | Hash van elke WAV voor en na gelijk |
| Audiofragment | Per segment exact dezelfde byte-reeks als nu |
| Sessies zonder onderbreking | Samengevoegd transcript, verslag en vergelijking exact gelijk aan nu (regressie) |
| Volgorde met ankers | 100% van de beurten in de juiste volgorde, voor gaten ≥ 0,3 s |
| Nauwkeurigheid met ankers | Afwijking sessietijd ≤ 50 ms |
| Benadering zonder ankers | Afwijking ≤ 2 s en altijd gemarkeerd als onzeker; beurten binnen die marge krijgen "volgorde onzeker" |
| Akoestische controle | Bij elk testgeval met hoorbare overspraak stemt de tijdlijn binnen de opgegeven onzekerheid overeen met het lekmodel |

**Ankermeting (stap T2):**
- met de e2e-client, die streamt zoals de browser;
- eenmaal in een echte Chrome met nep-microfoons die een bekend bestand afspelen;
- geen bureautest met eigen microfoons nodig.

## 10. Keuzes die bij jou liggen

1. **Pauzes in de sessietijd.** Advies: ja, meetellen. Dan is kloktijd = start + sessietijd, zonder uitzonderingen.
2. **Tijdstempel in het verslag.** Advies: kloktijd ("10:32:15"), omdat die controleerbaar is tegen de agenda en het proces-verbaal. Alternatief: verstreken tijd sinds het begin, met of zonder pauzes.
3. **Afspelen over een gat heen.** Advies: het gat afspelen als stilte op dat ene kanaal, met de melding "geen opname". Alternatief: het gat overslaan.

## 11. Wat dit niet oplost

- **Kanalen op meerdere apparaten** (aparte browsers of pc's) hebben geen gezamenlijke klok. Dat vraagt kloksynchronisatie en valt buiten dit voorstel; nu lopen alle kanalen in één pagina.
- **Oude sessies** blijven een benadering. Een gat door verversen is daar op enkele seconden na bekend.
- **Verdwenen audio** komt niet terug. De tijdlijn maakt alleen duidelijk wanneer die er niet was.
- **Overlap van sprekers** (door elkaar praten) wordt hiermee correct op volgorde gezet. Hoe beurten aan elkaar worden gekoppeld blijft het onderwerp van de beurtkoppeling.
