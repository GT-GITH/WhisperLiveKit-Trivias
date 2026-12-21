# Haalbaarheid: meerkanaals benchmark met echte stemmen ("virtuele gehoorkamer")

Datum: 21-12-2026.

**Afbakening:** alleen onderzoek. Niets gebouwd, geen pod gestart voor dit onderzoek, de app niet gewijzigd.

**Bronnen:**

- de CGN-documentatie (lands.cls.ru.nl/cgn/doc_English, het transcriptieprotocol `ort_prot.pdf` bij het INT);
- licentiepagina's van AMI, pyroomacoustics, BUT ReverbDB, OpenSLR, MUSAN, DEMAND, WHAM! en NeMo;
- recente literatuur over spraakscheiding;
- onze eigen AMI-opnames en `tests/e2e/ami_test.py`.

Wat ik niet op de echte bestanden kon nagaan, staat er steeds bij.

## 1. Samenvatting

1. **De aanname "het CGN heeft alleen gemengde kanalen" was te grof.** Volgens de documentatie is component **c**
   (telefoongesprekken via een centrale, ±92 uur, NL+VL) per spreker op een **eigen kanaal** opgenomen, en als
   stereo geleverd.
   - Dat zijn twee echte, losse kanalen met natuurlijke beurtwisseling, **inclusief echte overlap**, zonder dat er
     iets gescheiden hoeft te worden.
   - Beperkingen: 8 kHz, 8-bit A-law (telefoonkwaliteit), en bij een deel van de bestanden kunnen de tijden
     ±115 ms verschoven zijn.
   - De andere componenten zijn één gemengde opname: mono, of stereo met één stereomicrofoon. Component d
     (telefoon via een MiniDisc-aansluiting) is onzeker.
   - Alles na te gaan op de echte bestanden zodra de download er is.
2. **Spraakscheiding (bronscheiding) is ongeschikt als referentie.** De beste modellen halen ±22–24 dB op
   kunstmatige mengsels. Op echte gesprekken laten ze hoorbare vervormingen achter die de ASR slechter maken. Hoeveel,
   valt niet te meten, omdat er geen schone referentie is. Fouten van zo'n model zouden we ten onrechte aan Trivias
   toeschrijven. Advies: **niet gebruiken**, ook niet als aparte categorie in de eerste versie.
3. **Punt 4 (de virtuele gehoorkamer) is haalbaar, en volgens mij de juiste kern.**
   - Uit de CGN-annotatie (één laag per spreker, stukken van ±3 s, overlap zichtbaar als gelijktijdige stukken op
     verschillende lagen) zijn de **zuivere stukken per spreker** te halen.
   - Die komen per spreker op een eigen spoor, **op hun oorspronkelijke tijd**. Daarmee blijven de tijdlijn,
     pauzes, beurtwisselingen en referentieteksten behouden.
   - Daarna voegen we zelf, gecontroleerd en herhaalbaar, de akoestiek toe: ruimte, afstand, nagalm, ruis,
     microfoons, volumes, overspraak en gelijktijdige spraak.
   - Bestaande hulpmiddelen (LibriCSS, NeMo-simulator, SparseLibriMix) bootsen beurtwisselingen statistisch na. Wij
     nemen ze **uit een echt gesprek**. Dat is een wezenlijk voordeel.
4. **AMI is bruikbaar om de simulatie te ijken.**
   - AMI heeft per spreker een headset én een dasspeldmicrofoon, op één klok, met woordtijden (CC BY 4.0). Vier
     vergaderingen staan al op het netwerkvolume.
   - We meten de echte overspraak (sterkte, vertraging, klankkleur), bootsen dezelfde vergadering na, en vergelijken
     wat het lekmodel doet: op de echte en op de nagebootste opname.
   - Een gepubliceerde meting van de overspraak in AMI vond ik niet; die doen we dus zelf.
5. **Drie lagen blijven strikt gescheiden:**

   | Laag | Wat | Status |
   |---|---|---|
   | R | referentie (menselijke tekst, spreker, tijden) | ongewijzigd uit het corpus |
   | B | brongeluid per spreker | uit een echt eigen kanaal, of "zuiver volgens annotatie" |
   | V | verstoringen | door ons toegevoegd, met parameters en zaadwaarde |

   Elke uitkomst noemt uit welke categorie van B ze komt.
6. **Kosten.**
   - Bouwen: ±4 fasen, geen aankopen nodig: het CGN is al aangevraagd, de rest heeft een open licentie.
   - Rekenen: de simulatie draait op de CPU. Een volledige meetronde op de GPU kost naar schatting **$3–6** op een
     RTX 4090.
   - Fysieke praktijkvalidatie blijft nodig als eindcontrole.

## 2. CGN: welke kanalen, welke annotatie (punt 1)

| Component | Inhoud | ±uur | Audio volgens documentatie | Kanaal per spreker? |
|---|---|---|---|---|
| a | spontane gesprekken (face-to-face) | 225 | 16 kHz 16-bit, mono of stereo (stereomicrofoon) | nee |
| b | interviews met docenten Nederlands | 51 | idem | nee |
| **c** | **telefoon via centrale** | **92** | **8 kHz, 8-bit A-law; "Both channels have been combined into one stereo signal"** | **ja (na te gaan: links/rechts = spreker A/B)** |
| d | telefoon via MiniDisc-aansluiting | 64 | 8 kHz 16-bit | onbekend |
| e | zakelijke onderhandelingen (gesimuleerd) | 11 | 16 kHz | nee |
| f | interviews/discussies (omroep) | 64 | 16 kHz | nee |
| g | discussies, vergaderingen | 36 | 16 kHz | nee |
| h–o | lessen, commentaar, nieuws, toespraken, voorgelezen | ±255 | 16 kHz | n.v.t. (meestal één spreker) |

Uren per component komen uit een secundaire bron; de woordaantallen per component zijn officieel.

**Annotatie** (relevant voor punt 2):

- Een Praat-TextGrid met **één laag per spreker**, in stukken van ±2–3 s die op pauzes zijn begrensd.
- Daarnaast lagen voor "onbekende spreker", achtergrondgeluid en commentaar.
- Woordtijden: automatisch voor het hele corpus; met de hand nagekeken voor de kern van ±1 miljoen woorden.
- Sprekergegevens: geslacht, geboortejaar, regio, opleiding, moedertaal.
- **Belangrijk:** het protocol (regel B2) zegt dat transcribenten geen tijd steken in stukken *waar mensen door
  elkaar praten*; die worden `xxx`. Echte overlap is in het CGN dus vaak **niet** woord voor woord
  uitgeschreven. Een kort "ja" of "hm" van de ander kan bovendien ontbreken of op de laag "onbekend" staan.

**Gevolg:** voor een virtuele gehoorkamer zijn twee bronnen bruikbaar:

1. **Component c:** echte losse kanalen met echte overlap. Wel smalband (telefoon) en zonder ruimteklank.
2. **Componenten a, b, e, f, g:** 16 kHz, rijker en natuurlijker, maar alleen de stukken zonder annotatie van een
   andere spreker zijn bruikbaar.

## 3. Sprekers isoleren uit gemengde opnames (punt 2)

**Wat zuiver is.** Een stuk van spreker A telt als zuiver als:

- op geen enkele andere laag (ook "onbekend") iets staat binnen de grenzen plus een marge van 300 ms;
- het niet `xxx` bevat;
- het niet in de buurt van een geluidsnotitie staat;
- de woordtijden binnen het stuk liggen (als ze er zijn).

**Wat het niet garandeert.** Een niet-uitgeschreven "hm" van de ander, achtergrondgeluid, de kamerklank van
de oorspronkelijke opname, en bij stereo de ander die ver weg toch hoorbaar is. Twee extra controles:

- **Energiecontrole:** in een "zuiver" stuk mag het geluid niet sterk afwijken van de stem van A elders.
  Afwijkers gaan eruit; ze worden niet verbeterd.
- **Categorie vastleggen:** elk fragment krijgt "zuiver volgens annotatie (gemengde opname)" of "eigen kanaal
  (component c)". De uitslagen worden per categorie gegeven.

**Beperking die blijft:** de oorspronkelijke ruimteklank en ruis zitten in het brongeluid. Dat is geen "droge"
stem. Bij het toevoegen van onze eigen nagalm stapelt dat zich op. Bij microfoons dicht op de mond (CGN a/b) is
het effect klein, maar niet nul. Het staat als beperking in elke uitslag.

## 4. Spraakscheiding bij overlap (punt 3)

| | |
|---|---|
| Beste resultaten | SepFormer 22,4 dB, TF-GridNet 23,5 dB, MossFormer2 ±24 dB SI-SDR-winst, op WSJ0-2mix (volledig overlappend, voorgelezen, zonder galm, 8 kHz) |
| Op echte gesprekken | niet te meten (geen schone referentie); bekend zijn vervorming van de eigen spraak en "lek" tussen de uitgangen, waardoor de WER stijgt (Microsoft 2021; RWTH 2025 laat zien dat WER dat lek zelfs kan verbergen) |
| Licentie | SepFormer-model Apache 2.0, maar getraind op WSJ0 (LDC) |
| Advies | **niet als referentie**. Hooguit later als losse proef "kan scheiding het CGN-overlapmateriaal redden?", gescoord tegen component c (waar de echte losse kanalen er zijn). Nooit in de Trivias-cijfers. |

## 5. Architectuurvoorstel (punten 4, 5 en de simulatie)

### 5.1 Overzicht

```
corpus-adapter ─► bronsporen (laag B) + referentie (laag R)
                          │
           scenario.json (ruimte, posities, microfoons, ruis, overspraak, overlap, zaad)
                          │
                 simulator (CPU, deterministisch)
                          │
   per microfoon: eigen spraak · lek per andere spreker · galm · ruis  (apart bewaard)
                          │
   mengsel per kanaal = som  ──►  benchmark L3 per kanaal (bestaand, incl. lekmodel)
                          │
             metingen: lek, eigen spraak, toewijzing, ASR, VAD, segmenten, korte antwoorden, tijdlijn
```

**Kernidee: superpositie.** Elk microfoonkanaal is de som van losse, bekende onderdelen. Omdat we die
onderdelen apart bewaren, weten we voor elke milliseconde precies hoeveel eigen spraak, hoeveel lek van wie en
hoeveel ruis er in zit. Dat maakt de metingen in §6 exact, zonder schatting.

### 5.2 Bronsporen met de oorspronkelijke tijdlijn (punten 4 en 5)

- Per gesprek en per spreker één spoor. De zuivere stukken staan **op hun oorspronkelijke tijd**; waar de
  oorspronkelijke opname overlap had (uitgesloten), staat stilte.
  - De beurtvolgorde, de pauzes en de referentietekst per stuk blijven exact behouden.
  - Alleen de overlap is weg. Die voegen we in §5.3 gecontroleerd terug, als aparte, benoemde verstoring.
- Component c: de twee echte kanalen, ongeknipt, met hun echte overlap (eerst omgezet naar 16 kHz; de bandbreedte
  blijft telefoon).
- Elke regel in de referentie houdt zijn herkomst: bronbestand, interval, sha256. Daaraan verandert niets.
- Taal- en corpusonafhankelijk: de adapter levert een vast formaat (per spreker: audio, intervallen, tekst,
  optioneel woordtijden, taal). Adapters zijn mogelijk voor het CGN, AMI, eigen opnames (Turks, Arabisch, Farsi) en
  Common Voice (losse zinnen van één spreker, dan wel met een kunstmatige tijdlijn, als zodanig gemarkeerd).

### 5.3 Gecontroleerde verstoringen (laag V)

| Verstoring | Hoe | Gereedschap |
|---|---|---|
| Overspraaksterkte (dB) | twee standen: **fysiek** (volgt uit afstand en ruimte) en **parametrisch** (lek van i naar j = g_ij dB, los instelbaar) | eigen code (numpy) |
| Afstand, vertraging | posities in een kamer; vertraging = afstand / 343 m/s | pyroomacoustics (MIT) |
| Reflecties, nagalm | afmetingen en absorptie (RT60) gesimuleerd, of **gemeten** kamerresponsies | pyroomacoustics; BUT ReverbDB (CC BY 4.0), OpenSLR SLR28 (Apache 2.0) |
| Achtergrondgeluid | ventilatie, verkeer, praten op de gang, op ingestelde sterkte (SNR) | MUSAN (CC BY 4.0). Niet: WHAM! (alleen niet-commercieel). DEMAND (ShareAlike) alleen intern. |
| Volumeverschillen | per spreker een niveau in dB (zacht pratende aanvrager, luide tolk) | eigen code |
| Gelijktijdige spraak, onderbrekingen | een beurt X ms eerder laten beginnen; korte antwoorden ("ja", "nee", "hm" — echte fragmenten uit hetzelfde gesprek) midden in de beurt van de ander zetten | eigen code; elk ingevoegd voorval in het scenario |
| Microfoons | richtingsgevoeligheid (rondom, cardioïde, dasspeld, grensvlak) en klankcurve | pyroomacoustics; eigen filter |
| Optioneel later | browserpad (WebRTC-ruisonderdrukking, AGC), klokverloop, onderbrekingen in de tijdlijn | bestaande tijdlijnsimulator en echte-browsertest |

Gereedschap: pyroomacoustics (MIT) en niet gpuRIR (AGPL-3.0). De NeMo-simulator (Apache 2.0) maakt willekeurige
beurtwisselingen en is daarom niet geschikt voor de kern.

**Scenario = één JSON** met:

- bronnen (hash);
- de kamer en de posities;
- microfoons;
- verstoringen;
- zaadwaarde.

Dezelfde JSON plus dezelfde bronnen geeft bit-voor-bit dezelfde audio (hash in het resultaat). De gegenereerde
audio staat niet in git; alleen het scenario en de hashes.

### 5.4 Meetcondities per scenario (toerekening)

| Conditie | Wat het kanaal bevat | Waarvoor |
|---|---|---|
| O (orakel) | alleen eigen spraak door dezelfde microfoon en ruimte, geen lek | bovengrens: wat haalt ons pad zonder overspraak |
| L0 | met lek, **anti-lek uit** | schade door overspraak |
| L1 | met lek, **anti-lek aan** (Ververs zoals in de server) | wat de anti-lek terugwint, en wat hij kapotmaakt |

- Winst van de anti-lek = L0 − L1.
- Wat overblijft = L1 − O.
- Zo wordt verlies nooit toegeschreven aan iets wat we zelf toevoegden of aan een scheidingsmodel. Het bestaande
  benchmarkpad (`benchmark/`, groepen met kanalen, stap `lek`) doet L0/L1 al; O is nieuw.

## 6. Metingen (de doelen uit de opdracht)

| Doel | Meting | Exact omdat |
|---|---|---|
| Hoeveel overspraak de anti-lek onderdrukt | aandeel lekenergie dat het masker dempt, per spreker en paar, per dB-stand | het lek staat als apart onderdeel vast |
| Hoeveel eigen spraak onterecht weggaat | aandeel eigen energie gedempt; **eigen woorden** waarvan > 30 % van de duur gedempt is (woordtijden) | eigen spraak staat apart vast |
| Tekst bij de verkeerde spreker | woorden in kanaal j die bij de referentie van spreker i ≠ j horen (uitlijning op tekst én tijd) | de referentie per spreker is bekend |
| Invloed op ASR, VAD, segmentering, dekking | het bestaande L3 met "zonder"/"trap" per conditie O/L0/L1 | zelfde opzet als de FLEURS-meting |
| Korte antwoorden, gelijktijdige spraak | per ingevoegd voorval: teruggevonden, bij de juiste spreker, tijd ±0,5 s | elk voorval staat in het scenario |
| Tijdlijn, beurtvolgorde | volgorde van beurten in het transcript (sessietijd) tegen de echte volgorde; verschuiving van begin/eind | de echte tijdlijn is bekend |
| Beurtkoppeling | (nog niet gebouwd) de benchmark levert alvast de juiste koppeling als referentie | idem |

Alles per categorie van laag B, per taal en per soort spraak, en nooit één totaal.

## 7. IJken en valideren met AMI

1. **Echte overspraak meten.**
   - In stukken waar maar één persoon praat (woordtijden), meten we per paar headset en dasspeld: sterkte (dB,
     per band), vertraging en spreiding.
   - Dat levert echte waarden voor g_ij en voor de klankkleur.
   - Er staan 4 vergaderingen op het volume (ES2004a, ES2011a, IS1008a, IS1009a), met annotaties. Het rekenwerk
     draait op de CPU.
2. **Dezelfde vergadering nabootsen.**
   - De headsets gelden als bronspoor. Ze zijn niet helemaal droog; hun eigen lek meten we eerst en het telt als
     onzekerheid.
   - De simulator maakt "dasspeldkanalen" met een kamer, afstanden en microfoons volgens de AMI-beschrijving.
3. **Vergelijken.**
   - Akoestisch: verdeling van lekniveau en vertraging, nagebootst tegen echt.
   - Op uitkomst: wat het lekmodel doet (gedempte eigen woorden, overgebleven lek; `ami_test.py` meet dit al) op de
     echte en op de nagebootste opname.
4. **Pas als 3 binnen de criteria valt (§9),** gebruiken we de simulator voor gehoorkamer-scenario's.

**Beperking:** AMI is Engels, een vergaderkamer, met vier mensen en een andere opstelling dan een gehoorkamer. De
ijking toetst of de simulator de natuurkunde en ons lekmodel goed nabootst, niet of een gehoorkamer precies zo
klinkt. Dat laatste doet de fysieke praktijkvalidatie.

## 8. Beperkingen (expliciet)

1. **Simulatie is geen werkelijkheid.** Ruis van de microfoon zelf, vervorming, automatische volumeregeling,
   browserbewerking en tafelgeluid zitten er niet (goed) in. De eindvalidatie blijft fysiek.
2. **Het brongeluid is niet droog** (§3). Onze nagalm stapelt op de oorspronkelijke ruimte.
3. **Echte overlap gaat bij a/b/e/f/g verloren** en komt terug als kunstmatige overlap. Alleen component c heeft
   echte overlap op losse kanalen, maar dan in telefoonkwaliteit.
4. **Korte reacties van de ander zijn soms niet uitgeschreven.** Dan zit er een kleine onbekende rest in het "zuivere"
   spoor. De energiecontrole beperkt dat, maar sluit het niet uit.
5. **Gesprekken in het CGN zijn geen gehoren**: geen tolk, andere gespreksstijl.
   - Een driehoek medewerker–tolk–aanvrager is akoestisch na te bootsen, maar als we sprekers uit verschillende
     gesprekken of talen combineren, sluit de inhoud niet op elkaar aan.
   - Voor de beurtkoppeling tolk ↔ aanvrager zijn eigen opnames (rollenspel) nodig.
6. **Het CGN is Nederlands en Vlaams.** Voor Turks, Arabisch en Farsi is de opzet hetzelfde, maar is er bronmateriaal
   met losse sprekers nodig: eigen opnames, of corpora met losse kanalen.
7. **De tijden in component c kunnen bij een deel ±115 ms afwijken.** Dat vergt een controle per bestand
   (kruiscorrelatie tegen de annotatie) voordat c voor tijdmetingen telt.
8. **Licenties:** het CGN volgens de getekende commerciële licentie. Of verwerking op RunPod mag, lees ik na bij
   levering (de vragen zijn bewust niet gesteld). Tot dan draait de CGN-simulatie alleen op de laptop.

## 9. Acceptatiecriteria (voorstel)

| # | Criterium | Grens |
|---|---|---|
| A1 | Herhaalbaar: zelfde scenario + bronnen → zelfde audio | sha256 gelijk |
| A2 | Superpositie klopt: mengsel = som van de onderdelen | max. afwijking ≤ 1 LSB |
| A3 | Herkomst: elke referentieregel terug te voeren op bronbestand + interval + hash | 100 % |
| A4 | Geen scheidingsmodel in laag B of R | test faalt anders |
| A5 | Zuiverheid: geen annotatie van een ander binnen ±300 ms; energiecontrole | 100 % van de geselecteerde stukken |
| A6 | Metingen kloppen op kunstmatige gevallen met bekend antwoord (bv. 100 % lek gedempt, 0 eigen) | exact |
| A7 | IJking AMI: mediaan lekniveau nagebootst tegen echt | binnen ±3 dB per paar |
| A8 | IJking AMI: vertraging | binnen ±2 ms |
| A9 | IJking AMI: uitkomst lekmodel (gedempte eigen woorden, overgebleven lek) nagebootst tegen echt | binnen ±5 procentpunt, of de afwijking verklaard en vastgelegd |
| A10 | Component c: tijdverschuiving per bestand gemeten; bestanden > 50 ms naast de annotatie niet voor tijdmetingen | 100 % gecontroleerd |
| A11 | Rapport noemt per uitkomst categorie van B, verstoringen en conditie (O/L0/L1) | altijd |

A7–A9 zijn voorstellen. De echte grens hangt af van hoe goed AMI zichzelf laat meten; die stellen we vast na
stap 1 van §7, vóór we iets uit de simulator geloven.

## 10. Fasering en kostenraming

| Fase | Inhoud | Rekenen | Kosten |
|---|---|---|---|
| G0 | CGN-bestanden nagaan: kanalen per component (c, d), links/rechts, tijdverschuiving c, overlapmarkering, aantallen zuivere stukken | laptop | – |
| G1 | Adapter → bronsporen + referentie; scenario-formaat; simulator (pyroomacoustics); superpositie; tests A1–A6 met een nagemaakt model | laptop | – |
| G2 | AMI-ijking (§7); lekmodel op echt en nagebootst | laptop; ASR-deel 1 u GPU | ±$1 |
| G3 | Eerste meetronde: ±10 scenario's van 20 min (2–3 kanalen) × verstoringen (bv. 3 lekniveaus × 2 nagalm × 2 ruis) × condities O/L0/L1, L3 + "zonder lek" | GPU (RTX 4090) | ±60–90 u audio → ±3–5 GPU-uur → **$3–5** |
| G4 | Turks (eigen opnames met losse microfoons) in dezelfde opzet; daarna andere talen | GPU | per taal ±$1–3 |

- Geen aankopen nodig: het CGN is aangevraagd en de overige bronnen zijn vrij te gebruiken (MUSAN, BUT ReverbDB,
  OpenSLR, AMI).
- Een andere microfoonopstelling of GPU dan de RTX 4090 verandert de rekenkosten.
- Elke GPU-fase krijgt vooraf een kort plan met kosten.

## 11. Open punten voor jou

1. Akkoord op de kern: virtuele gehoorkamer uit zuivere CGN-stukken, met component c als tweede bron, en zonder
   spraakscheiding.
2. Een indicatie van de gehoorkamer-opstelling (afmetingen, wie zit waar, welke microfoons). Dat maakt de
   scenario's realistisch. Zonder opgave neem ik een standaardopstelling (tafel, 3 personen, 1–1,5 m, dasspeld)
   en noem ik dat als aanname.
3. De grenzen A7–A9 na de eerste AMI-meting samen vaststellen.
