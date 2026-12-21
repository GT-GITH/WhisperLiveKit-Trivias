# Onderzoek: ASR-kwaliteit met natuurlijke menselijke spraak — datasets en de Trivias ASR Benchmark

Datum: 21-12-2026 · Status: **onderzoeksrapport en uitvoeringsvoorstel**.

Wat ik bij dit rapport níet heb gedaan:

- iets gedownload, behalve het lezen van webpagina's;
- een GPU-pod gestart;
- een betaalde dienst afgenomen;
- de applicatie gewijzigd.

De synthetische testgehoren en alle bestaande regressietests blijven zoals ze zijn.

**Over de bronnen.** Licenties en aantallen uren komen van de pagina's van de aanbieders (zie §9). Op twee plekken
steunt een getal op mijn eigen kennis en niet op een pagina die ik nu heb gelezen. Daar staat **(te bevestigen)**. Een
licentie moet je altijd zelf in de volledige tekst nalezen voordat je tekent. Prijzen van LDC komen uit 2016 en kunnen
veranderd zijn.

## 1. Samenvatting

1. **Nederlands is goed gedekt.**
   - Het *Corpus Gesproken Nederlands* (CGN, ±900 uur) heeft een **commerciële licentie zonder kosten**, na het tekenen
     van een overeenkomst bij het INT.
   - Daarin zitten spontane gesprekken, interviews, telefoongesprekken en discussies, met handmatig gecontroleerde
     transcripties, sprekers en tijdstempels.
   - JASMIN-CGN voegt ±12 uur Nederlands van **anderstaligen** toe, onder wie Turks- en Marokkaanstaligen. Dat sluit
     dicht aan op de medewerker en de tolk.
   - **Dit is de beste plek om te beginnen.**
2. **Voor Turks is er veel voorgelezen spraak** (Common Voice, FLEURS, ISSAI TSC) **en weinig spontane spraak**.
   - De spontane delen van Common Voice zijn samen minder dan een half uur.
   - Babel Turks (±213 uur telefoongesprekken) is betaald, voor commercieel gebruik destijds US$5.000. Het is ook
     telefoongeluid (8 kHz) en daardoor slecht vergelijkbaar met onze microfoons.
3. **Voor Arabische dialecten, Farsi, Dari en Somalisch bestaat vrijwel geen open, spontane, betrouwbaar
   getranscribeerde spraak** die we commercieel mogen gebruiken.
   - Casablanca (8 dialecten, 48 uur, tv) en SADA (Saudisch, 668 uur, tv) mogen niet commercieel gebruikt worden.
   - De rest is betaald telefoongeluid (LDC, Appen, Nexdata).
4. **Er is geen openbare dataset van gesprekken met een tolk in onze talen.** Bestaande tolkcorpora gaan over
   rechtbanken en ziekenhuizen in Europese talen, en de toegang is beperkt.
5. **Openbare interviews en podcasts** hebben vrijwel nooit een woordelijke transcriptie. Ondertitels zijn ingekort.
   Er is dus menselijk transcribeerwerk nodig, en per bron een juridische toets op het auteursrecht.
6. **Gevolg: voor Turks en de overige talen is een kleine eigen opnameset met echte mensen onmisbaar.**
   - Fictieve gehoren, ingesproken door moedertaalsprekers en echte tolken, met toestemming en handmatig
     getranscribeerd.
   - Alleen zo meten we wat een gehoor echt vraagt: vraag en antwoord, een tolk, emotie, namen en getallen.
   - Dit is een advies en geen harde voorwaarde. Zonder deze set kunnen we voor Turks alleen uitspraken doen over
     voorgelezen spraak.
7. **Benchmark in lagen** (§4). Dezelfde audio gaat door vier lagen:
   - (L1) het kale model op de juiste stukken;
   - (L2) het kale model op het hele bestand;
   - (L3) ons Ververs-pad;
   - (L4) ons live pad.

   Een vijfde laag (L5) voegt de contextuele controle toe. Het verschil tussen twee opeenvolgende lagen is het verlies
   dat die stap veroorzaakt. Zo zie je wat het model doet en wat onze eigen implementatie doet.
8. **Fasering** (§7):
   - **Fase 0:** licenties en het opzetten van de meetscripts, zonder GPU.
   - **Fase 1:** Nederlands en Turks, ±1 week rekenen. Op een L40S ±$15–30 aan GPU-tijd.
   - **Fase 2:** Arabisch en Farsi.
   - **Fase 3:** Somalisch, alleen als je die taal ooit wilt ondersteunen. Volgens je eerdere besluit is Somalisch nu
     geen ondersteunde taal.

## 2. Drie soorten spraak — strikt gescheiden

| Soort | Wat | Waarvoor geschikt | Waarvoor niet |
|---|---|---|---|
| **Synthetisch** | Computerstem (onze testgehoren) | Functionele regressie: werkt de keten, verandert er iets na een wijziging | Kwaliteit: de stem maakt zelf fouten (8 van 15 Turkse fragmenten) |
| **Voorgelezen menselijk** | Iemand leest een zin voor (Common Voice, FLEURS, MLS, ISSAI) | Een ondergrens voor het model, en vergelijken tussen modellen en talen | Gehoren: te vloeiend, geen haperingen, geen dialoog, geen emotie |
| **Spontaan menselijk** | Vrij gesprek, interview, telefoon, tv-talkshow | Wat een gehoor het meest benadert | — (wel: telefoon 8 kHz ≠ onze microfoon; tv ≠ gehoorkamer) |

In elk resultaat staat de soort spraak als **verplicht kenmerk**. Er komt nooit één cijfer over soorten heen.

## 3. Datasets per taal

Legenda: **C** = commercieel gebruik toegestaan · **NC** = alleen niet-commercieel · **€** = betaald · **R** = alleen
voor onderzoek of op aanvraag. "Regressie" = geschikt om automatisch bij elke wijziging te draaien.

### 3.1 Nederlands

| Dataset | Soort | Omvang | Licentie / kosten | Transcriptie | Sprekers / tijd | Representatief | Regressie |
|---|---|---|---|---|---|---|---|
| **CGN** (INT) | spontaan + voorgelezen; o.a. gesprekken, interviews, telefoon, discussies, voorgelezen | ±900 u, NL + Vlaanderen | **C, kosteloos** na het tekenen van een licentie | handmatig, door het project gecontroleerd | ja / ja (zinsniveau) | **hoog**: interviews en gesprekken; wel 1998–2004 | ja |
| **JASMIN-CGN** | spontaan + voorgelezen, mens-machinedialogen | ±90 u, waarvan ±12 u anderstalige volwassenen (o.a. Turkse en Marokkaanse achtergrond, meest A2) | via INT/TST-Centrale, voorwaarden **te bevestigen** | handmatig | ja / ja | **hoog** voor medewerker en tolk met accent | ja |
| Common Voice nl (scripted) | voorgelezen | groot (te bevestigen) | CC0; niet opnieuw publiceren | door de gemeenschap gecontroleerd | sprekers-id / nee | laag | ja (ondergrens) |
| FLEURS nl | voorgelezen | ±10 u (te bevestigen) | CC BY 4.0 | handmatig | nee / nee | laag | ja (vergelijken tussen talen) |
| Veteraneninterviews (CLARIN) | spontaan, oral history | ±250 interviews | **R, NC** | deels | — | middel | nee |

### 3.2 Turks

| Dataset | Soort | Omvang | Licentie / kosten | Transcriptie | Sprekers / tijd | Representatief | Regressie |
|---|---|---|---|---|---|---|---|
| Common Voice tr (scripted 25.0) | voorgelezen | 135 u | CC0; niet opnieuw publiceren | gemeenschap | sprekers-id / nee | laag | ja |
| Common Voice tr **spontaneous** | spontaan (antwoord op een vraag) | **0,27 u** (v3.0) | CC0 | gemeenschap, deels gevalideerd | ja / nee | middel, te klein | als rooktest |
| FLEURS tr | voorgelezen | ±10 u (te bevestigen) | CC BY 4.0 | handmatig | nee / nee | laag | ja |
| ISSAI TSC | voorgelezen (spontaan niet bevestigd) | 218 u | CC BY 4.0 (bij ISSAI; de kopie op Hugging Face zegt "MIT") | gecontroleerd | — | laag-middel | ja |
| MediaSpeech tr | nieuws (deels voorgelezen) | ±10 u (te bevestigen) | CC BY 4.0 | handmatig, getallen in cijfers | nee / per fragment | laag | ja (al in gebruik) |
| Babel Turks (LDC2016S10) | spontaan telefoon + deels gescript | ±213 u | **€**: in 2016 US$5.000 commercieel | handmatig | ja / ja | middel: echte gesprekken, maar 8 kHz | ja, na aankoop |
| Turkish Broadcast News (LDC2012S06) | nieuws | ±130 u | **€** LDC | handmatig | ja / ja | laag | — |
| Spoken Turkish Corpus (ODTÜ) | spontaan, gesprekken | 1 mln woorden | **R**, niet doorgeven | handmatig | ja / ja | hoog | nee (voorwaarden) |

### 3.3 Arabische dialecten

| Dataset | Soort | Omvang / dialecten | Licentie / kosten | Transcriptie | Representatief |
|---|---|---|---|---|---|
| **Casablanca** | tv-series (spontaan gespeeld) | 48 u; Algerijns, Egyptisch, Emiraats, Jordaans, Mauritaans, Marokkaans, Palestijns, Jemenitisch | **NC-ND** (CC BY-NC-ND 4.0) | handmatig, met dialect en codewisseling | middel; **al gebruikt voor onze routeringsmeting** |
| SADA | tv | 668 u; vooral Saudisch | **NC-SA** | gecontroleerd | laag-middel |
| MGB-2 / MGB-3 / MGB-5 (QCRI) | uitzendingen / YouTube | 1.200 u (vooral MSA) / 15 u Egyptisch / 13 u Marokkaans | **R**, via de organisatoren | MGB-2 licht gecontroleerd; 3 en 5 handmatig | middel (MGB-5 Marokkaans) |
| QASR | uitzendingen | 2.000 u | **R** | licht gecontroleerd | laag |
| MASC | YouTube | 1.000 u, >20 dialecten | licentie niet gevonden; YouTube-audio | **te bevestigen** | onzeker |
| Iraaks telefoon (LDC2006S45 + T16) | spontaan telefoon | ±50 u | **€**: $400 non-member, maar non-members mogen het **niet commercieel** gebruiken | handmatig | middel, 8 kHz |
| Fisher Levantijns (LDC2007T04) | spontaan telefoon | 279 gesprekken; ±8 % Syrisch | **€** LDC | handmatig | middel, 8 kHz |
| FLEURS ar / Common Voice ar | voorgelezen MSA | — | CC BY 4.0 / CC0 | — | laag (MSA ≠ dialect) |

**Gat:** Syrisch, Iraaks, Soedanees en Jemenitisch, als spontane spraak met een commerciële licentie. Precies de
groepen die in gehoren het vaakst voorkomen (volgens het IND-rapport), worden het slechtst gedekt.

### 3.4 Farsi en Dari

| Dataset | Soort | Omvang | Licentie / kosten | Representatief |
|---|---|---|---|---|
| Common Voice fa / FLEURS fa | voorgelezen | groot / ±10 u (te bevestigen) | CC0 / CC BY 4.0 | laag |
| **Spontaneous Persian Speech (SPS, 2026)** | spontaan | 694 min, 65 sprekers | **te bevestigen** | **hoog**, als de licentie het toestaat |
| VirgoolInformal | informeel | 5,6 u | te bevestigen | middel |
| LDC MATERIAL Farsi (LDC2024S13) | telefoon + andere genres | — | **€** LDC | middel, 8 kHz |
| Appen FAR_ASR002 | telefoon | 30,5 u (2009) | **€** | middel |
| Dari: Appen DAR_ASR001 / DAR_BRC001 | telefoon / uitzending | 40 u / 49 u | **€** | middel; **Dari heeft geen open set** |
| Dari: Nexdata | telefoon | 330 u | **€** | middel |
| ShEMO | geacteerde emotie | ±3 u (te bevestigen) | **NC** | alleen emotie, geacteerd |

### 3.5 Somalisch (onderzoek; geen ondersteunde taal)

| Dataset | Soort | Omvang | Licentie / kosten | Opmerking |
|---|---|---|---|---|
| FLEURS so | voorgelezen | ±10 u (te bevestigen) | CC BY 4.0 | ondergrens |
| Digital Divide Data Somali | voorgelezen | ±70 u | "CC BY 4.0", maar ook: alleen onderzoek, niet doorgeven | tegenstrijdige voorwaarden: eerst juridisch nagaan |
| LDC MATERIAL Somali (LDC2024S10) | telefoongesprekken | ±80 u, slechts ±10 % getranscribeerd | **€** | weinig bruikbaar |
| Appen Somali | telefoon | 50,5 u | **€** | — |

### 3.6 Gesprekken met een tolk, emotie, meerdere deelnemers

- **Met een tolk:**
  - ComInDat (Hamburg): rechtbank, arts-patiënt en nagespeeld, Duits; beperkte toegang.
  - IiSCC: rechtbank; Spaans, Russisch, Haïtiaans Creools en Pools met Engels.
  - TIPp: strafzaken, Barcelona.
  - Geen van deze in onze talen, en geen open audio. **Conclusie: zelf maken.**
- **Meerdere deelnemers:** CGN (gesprekken, discussies) en AMI (al in gebruik voor de overspraak). Babel en Fisher
  zijn twee sprekers per telefoon.
- **Emotie en onduidelijke spraak:**
  - Alleen geacteerde corpora (bijv. ShEMO), meestal niet-commercieel.
  - Spontane emotie in onze talen ontbreekt.
  - Eigen opnames met nagespeelde emotie zijn het beste haalbare. Dat blijft gespeeld; dat moet in de resultaten
    staan.

### 3.7 Openbare interviews, podcasts, debatten

| Bron | Probleem | Bruikbaar als |
|---|---|---|
| Podcasts, interviews, YouTube | Auteursrecht; ondertitels zijn ingekort en niet woordelijk; automatische ondertitels zijn zelf ASR | Alleen intern, na een juridische toets per bron, en **met eigen menselijke transcriptie**. Duur in tijd, goedkoop in materiaal |
| Tweede Kamer, TBMM (Turks parlement) | Handelingen zijn geredigeerd (lopende tekst), niet woordelijk | Ruwe bron voor spontane spraak met een eigen transcriptie; geen kant-en-klare referentie |
| Common Voice "Spontaneous Speech" | Klein (Turks 0,27 u) | Rooktest |

**Advies:** begin niet met openbare bronnen. Eigen opnames met toestemming zijn juridisch eenvoudiger, en
representatiever voor een gehoor.

## 4. Ontwerp: de Trivias ASR Benchmark

### 4.1 Lagen: model of eigen implementatie?

Dezelfde audio en dezelfde referentie gaan door vijf lagen. Elke laag voegt precies één stap toe.

| Laag | Wat draait er | Meet |
|---|---|---|
| **L1 Model, ideale stukken** | Kaal model (faster-whisper, zelfde model en beam) op de referentiestukken, uitgeknipt met de referentietijden | Wat het model kan als knippen geen probleem is |
| **L2 Model, heel bestand** | Kaal model op het hele bestand, met zijn eigen standaardknipwerk, zonder onze poort | Verlies door het knippen van het model zelf |
| **L3 Ons Ververs-pad** | `transcribe_full` + onze VAD-instellingen + lekmodel + poort + vinkje (offline, zoals `offline_refresh.py`) | Verlies of winst door **onze** VAD, segmentering, overspraakonderdrukking en nabewerking |
| **L4 Ons live pad** | De echte server, in realtime gestreamd (`run_e2e.py`) | Wat de gebruiker tijdens het gehoor ziet. Informatief: het live pad is niet het citeerbare transcript |
| **L5 + contextuele controle** | L3 + de contextstap (zie het contextexperiment) | Hoeveel fouten die stap **vindt** en hoeveel hij er **onterecht** aanwijst. Er wordt nooit automatisch iets aan de tekst veranderd |

**Toewijzing van verlies:**

- L2 − L1 = het knippen door het model;
- L3 − L2 = **onze implementatie**;
- L4 − L3 = het verschil tussen live en Ververs.

Kan het verschil L3 − L2 ook negatief zijn (wij beter), dan rapporteren we dat net zo.

**Twee aanvullende varianten,** alleen waar de dataset ze mogelijk maakt:

- **Meer kanalen:** de L3-variant met overspraak, met meerdere microfoons per gesprek (CGN-gesprekken mengen we níet
  zelf; AMI en eigen opnames wel).
- **Nieuw model:** dezelfde L1–L3 met een ander model of een andere versie. Een modelvergelijking telt pas als L1 én
  L3 zijn gemeten. Dan weten we of een beter model ook in onze keten beter is.

### 4.2 Reproduceerbaar vastleggen

- **Manifest per set** (JSON, in git). Per uiting staan erin:
  - bron, versie en licentie;
  - een hash van het bronbestand;
  - begin en eind;
  - spreker, taal, dialect en soort spraak;
  - de referentietekst plus de **genormaliseerde** referentie;
  - eventuele markeringen (naam, plaats, getal, datum, ontkenning).
- **Audio staat niet in git** (licenties). Een bouwscript haalt hem op en controleert de hash. Een afwijkende hash
  breekt de meting af.
- **Per run** leggen we vast:
  - de commit;
  - model en revisie (de hash van de modelmap);
  - alle instellingen;
  - de hardware en de stuurprogramma's;
  - de duur.

  Twee runs met dezelfde vastlegging moeten hetzelfde resultaat geven. Dat toetsen we als eerste, zoals bij de
  nulmeting.
- **Normalisatie per taal,** vooraf vastgelegd en daarna niet meer aangepast: hoofdletters, leestekens, getallen
  (bestaat al voor Turks: "bin dokuz yüz seksen üç" = 1983), schrijfwijzen. Een wijziging aan de normalisatie geeft een
  nieuwe versie van de benchmark, nooit een stil nieuw cijfer.
- **Bestaande voorzieningen** hergebruiken we:
  - `tests/e2e/scoring.py`;
  - `nulmeting_score.py`;
  - `offline_refresh.py`;
  - de weigering van de blinde set;
  - de beoordelingsbestanden van de nulmeting.

## 5. Kwaliteitsmaten

| Maat | Hoe | Automatisch? |
|---|---|---|
| WER, CER | Na normalisatie, per uiting en per spreker opgeteld | ja |
| Gemiste woorden | Verwijderingen in de uitlijning | ja |
| **Gemiste volledige uitingen** | Referentie-uiting zonder overlap met een transcriptregel | ja |
| **Verzonnen tekst** | Tekst waar volgens de referentie niets of iets heel anders gezegd is; plus ruis en stilte (bestaande stresstest) | ja (kandidaten), mens (twijfel) |
| **Betekenisfout** | Ander werkwoord, persoon, ontkenning, naam, plaats, getal of datum | **mens**, alleen op afwijkende regels, zonder het vinkje te zien |
| Ontkenningen | Vooraf gemarkeerde ontkenningswoorden per taal ("niet", "geen", "değil", "-me/-ma", "yok"); de computer vindt de kandidaten | half: de computer vindt, de mens beslist |
| Persoonsverwisseling | Voornaamwoorden en persoonsvormen (ik/jij/hij; Turkse persoonsuitgangen) | half |
| Namen, plaatsen, getallen, datums | Gemarkeerd in het manifest; per markering goed, fout of gemist | ja, na eenmalig markeren |
| **Onterecht geaccepteerd** | Regels met vinkje met een betekenisfout of verzonnen tekst, als deel van de regels met vinkje (hoofdmaat uit het meetplan) | ja, na het menselijke oordeel |
| Onterecht afgekeurd | Goede regels zonder vinkje | ja |
| Sprekertoewijzing | Waar de dataset sprekers heeft: deel van de woorden bij de juiste spreker of kanaal | ja |
| Contextuele controle | Gevonden ernstige fouten / alle ernstige fouten; onterechte aanwijzingen per uur | ja, na het menselijke oordeel |
| **Beoordelingslast** | Regels zonder vinkje plus de aanwijzingen van de contextstap, per uur gehoor | ja |
| Snelheid en geheugen | Rekentijd per uur audio, piek GPU-geheugen, GPU-type | ja |

**Rapportage:**

- altijd per taal × dialect × soort spraak, met aantallen en een onzekerheidsmarge (bootstrap over sprekers);
- nooit een totaalcijfer over talen heen;
- nooit een betrouwbaarheidspercentage per regel.

## 6. Meetstrategie

**Ontwikkelset en blinde set.**

- De splitsing gaat **per spreker en per opname**, nooit per zin. Zo komt dezelfde stem niet in beide sets terecht.
- CGN, Babel en Casablanca hebben eigen splitsingen. We volgen die, en splitsen daarbinnen opnieuw per spreker als dat
  nodig is.
- De blinde set van elke taal staat in een apart manifest, dat het meetscript weigert. Precies zoals nu met
  `bedreigde_vrouw`.
- Openen gebeurt alleen voor een slotmeting, na jouw akkoord, en wordt vastgelegd: datum, commit, reden.
- Drempels en instellingen kiezen we alleen op de ontwikkelset.
- Eigen opnames: elke deelnemer zit in óf de ontwikkelset óf de blinde set.

**Hoeveel is genoeg?**

Dit zijn vuistregels. De pilot in fase 1 bevestigt ze.

| Vraag | Benodigd | Waarom |
|---|---|---|
| WER-verschil van ±1 procentpunt tussen twee versies | ±2–3 u per taal × soort, met ≥ 20 sprekers | Het verschil tussen sprekers overheerst; daarom bootstrap over sprekers |
| "Onterecht geaccepteerd ≤ 1 %" aantonen | ≥ 300 regels met vinkje **zonder** fout | Bij 0 fouten in n is de bovengrens ±3/n (95 %) |
| Zeldzame fouten (ontkenning, getal) per soort | ≥ 100 gemarkeerde gevallen per soort per taal | Anders zegt 1–2 fouten niets |
| Model A beter dan model B | Gepaarde vergelijking op dezelfde uitingen | Halveert grofweg wat nodig is |

**Concreet per taal in fase 1:**

- **Nederlands:** CGN-ontwikkelset ±5 u spontaan (gesprekken, interviews, telefoon) plus ±2 u voorgelezen, en JASMIN
  ±3 u anderstaligen. Blinde set: ±3 u, andere sprekers.
- **Turks:** voorgelezen ±3 u (Common Voice + FLEURS + ISSAI) als ondergrens, spontaan zo veel als er is, plus **eigen
  opnames: doel 3–5 u** (zie hieronder).

**Wat automatisch kan en wat menselijk blijft.**

| Automatisch | Menselijke taalbeoordeling |
|---|---|
| Downloaden, hash, knippen, alle vijf lagen draaien | Is een afwijking een **betekenisfout**? (alleen afwijkende regels; eerder oordeel wordt hergebruikt) |
| WER/CER, gemist, verzonnen (kandidaten), sprekers, namen/getallen/datums met markering | Eenmalig markeren van namen, getallen en ontkenningen in sets die geen markering hebben |
| Rekentijd, geheugen, beoordelingslast | Transcriberen van eigen opnames (woordelijk, met haperingen) |
| Vergelijken met de vorige meting, regressiegrens | Dialectlabel bij twijfel (Arabisch) |

**Wie beoordeelt wat.**

- Turks: jij, zoals bij de nulmeting.
- Nederlands: kan ik voorlopig indelen, met steekproeven door jou.
- Arabisch, Farsi en Somalisch: **een moedertaalbeoordelaar nodig**. Mijn eigen indeling daar is niet goed genoeg voor
  een uitspraak over betekenisfouten.

**Eigen opnames: opzet** (advies, los van F4 te houden).

- 3–4 fictieve gehoren per taal van ±20 min.
- Telkens een medewerker (NL), een aanvrager (moedertaal) en een tolk.
- Elk met een eigen microfoon, in een gewone kamer. Draaiboek met namen, plaatsen, getallen, datums en ontkenningen,
  maar **vrij uitgesproken**, niet voorgelezen.
- Ook één gehoor met nagespeelde emotie en minder duidelijke spraak.
- Schriftelijke toestemming per deelnemer.
- Woordelijke transcriptie door een moedertaalspreker. Vuistregel: 4–8 uur werk per uur audio (te bevestigen in de
  pilot).

Het draaiboek van het F4-praktijkprotocol kan als basis dienen, maar het is geen voorwaarde dat beide samen worden
opgenomen.

## 7. Uitvoeringsvoorstel

| Fase | Inhoud | Wie / wat | Doorlooptijd | Kosten |
|---|---|---|---|---|
| **0** Voorbereiden | Licentie CGN commercieel aanvragen (jij tekent); voorwaarden JASMIN, SPS en DDD-Somali navragen; manifestformaat, normalisatie NL/TR, lagen L1–L3 als offline script op de bestaande scoring; kleine proef op de laptop (CPU, 10 min audio) | ik bouw, jij tekent | ±1 week, plus wachttijd op licenties | €0 |
| **1a** NL + TR pilot | Ontwikkelsets NL (±10 u) en TR voorgelezen (±3 u); L1–L3 met large-v3 op één GPU; reproduceerbaarheid toetsen; beoordelingslast meten op 1 u | GPU-pod (L40S of 4090) | ±2–3 dagen | ±$5–10 GPU |
| **1b** Eigen Turkse opnames | 3–4 fictieve gehoren opnemen en laten transcriberen | jij organiseert; deelnemers + transcribent | 2–4 weken | deelnemers en transcriptie: buiten mijn raming |
| **1c** Volledig NL + TR | L1–L5, plus L4 op een deel (realtime); jouw oordeel over Turkse afwijkingen; rapport | GPU-pod | ±1 week | ±$15–30 GPU (incl. contextstap) |
| **2** Arabisch, Farsi | Casablanca (bestaande meting, alleen intern, licentie NC nagaan), voorgelezen sets, eigen opnames Syrisch/Iraaks/Farsi/Dari; moedertaalbeoordelaars | idem | 4–8 weken (bepaald door opnames) | GPU ±$15–30; LDC-aankoop alleen als je daarvoor kiest |
| **3** Somalisch | Alleen als je de taal wilt ondersteunen (staat nu buiten de ondersteunde talen) | — | — | — |

**Opslag** (16 kHz mono = 115 MB per uur):

- fase 1 ±25 u audio = **±3 GB**;
- met alle lagen en resultaten ±10 GB;
- de bronbestanden zijn tijdelijk groter (CGN-subset, Common Voice-archief): reken op **±50–100 GB** tijdelijk op het
  netwerkvolume. Na het knippen kan dat weg.

**GPU-capaciteit** (gerekend vanuit eerdere metingen):

- faster-whisper large-v3 deed op de L40S 27,6 min audio in ±25 s: **±65× realtime**;
- de hele applicatie op de L4 was ±6× realtime;
- voor 25 u audio × L1–L3 × 2 modellen ≈ **±5 GPU-uur op een L40S** ($1,09/uur);
- L4 (live) moet realtime lopen: daarom alleen een deel (±3 u per taal), met kanalen tegelijk;
- de contextstap (L5) kostte ±21 min per uur gehoor op de L40S;
- 24 GB (4090/L4) is genoeg voor L1–L4; voor L5 met een lokaal taalmodel is de L40S (46 GB) nodig.

**Vóór de eerste GPU-run** komt een kort plan met de gekozen sets, criteria, snelheid en kosten, voor jouw akkoord.
Zo werken we bij elke nieuwe fase.

## 8. Risico's en beperkingen

- **De licentie bepaalt de bruikbaarheid.** Niet-commerciële sets (Casablanca, SADA) mogen hooguit voor intern
  onderzoek. Of dat binnen jullie bedrijfsvorm "niet-commercieel" is, is een juridische vraag. Tot die beantwoord is,
  gebruiken we ze niet voor productbeslissingen.
- **Telefoongeluid (8 kHz)** geeft slechtere scores dan onze microfoons. Die cijfers zijn geen voorspelling voor een
  gehoor. Ze tellen alleen in vergelijkingen tussen versies op dezelfde set.
- **CGN is 20+ jaar oud,** en tv-series zijn gespeeld. Beide zijn beter dan computerstemmen, maar geen gehoor.
- **Eigen opnames** zijn het meest representatief, maar klein. Uitspraken daarover krijgen ruime marges.
- **Gemiste spraak blijft blokkerend.** In elke laag en elke set telt een extra gemiste uiting als regressie, zoals
  in het meetplan.

## 9. Bronnen

- CGN Commercieel (INT): <https://taalmaterialen.ivdnt.org/download/tstc-corpus-gesproken-nederlands-c/>
- CGN projectinformatie: <https://tsg-humlab.pages.science.ru.nl/cgn/doc_English/topics/project/pro_info.htm>
- JASMIN-CGN: <https://aclanthology.org/L08-1195/> · bias-studie (anderstaligen): <https://arxiv.org/pdf/2103.15122>
- Veteraneninterviews (CLARIN): <https://applejack.science.ru.nl/collbank/collection/view/24>
- ISSAI Turkish Speech Corpus: <https://huggingface.co/datasets/issai/Turkish_Speech_Corpus> · licentieverschil: <https://arxiv.org/pdf/2611.03605>
- Common Voice Spontaneous Speech 3.0 Turks: <https://prod.datacollective.mozillafoundation.org/datasets/cmn1pleap00tho107nvvwnbyj> · Scripted 25.0 Turks: <https://datacollective.mozillafoundation.org/datasets/cmn2e7kbl01k2mm07gm5n1bc9> · releases: <https://github.com/common-voice/cv-dataset>
- Babel Turks: <https://catalog.ldc.upenn.edu/LDC2016S10> · prijzen 2016: <https://ldc-upenn.blogspot.com/2016/10/ldc-october-2016-newsletter.html> · commercieel gebruik non-members: <https://www.ldc.upenn.edu/node/12782>
- Turkish Broadcast News: <https://catalog.ldc.upenn.edu/LDC2012S06> · Spoken Turkish Corpus: <https://std.metu.edu.tr/?p=2>
- Casablanca: <https://huggingface.co/datasets/UBC-NLP/Casablanca> · <https://aclanthology.org/2024.emnlp-main.1211>
- SADA: <https://arxiv.org/abs/2508.12968> · MGB-2: <https://arxiv.org/pdf/1609.05625> · MGB-5: <https://user.phil-fak.uni-duesseldorf.de/~samih/wp-content/uploads/2020/01/mgb5.pdf> · QASR/overzicht: <https://arxiv.org/pdf/2106.13000.pdf>
- Iraaks telefoon: <https://catalog.ldc.upenn.edu/LDC2006S45> · Fisher Levantijns: <https://catalog.ldc.upenn.edu/LDC2007T04>
- Spontaneous Persian Speech: <https://aclanthology.org/2026.sigul-1.26/> · ManaTTS/VirgoolInformal: <https://arxiv.org/html/2505.21230v1> · LDC MATERIAL Farsi: <https://catalog.ldc.upenn.edu/docs/LDC2024S13/README.pdf> · Appen Farsi: <https://www.appen.com/data-catalog/audio-catalogue/far-asr002>
- Dari: <https://www.appen.com/data-catalog/audio-catalogue/dar-asr001> · <https://www.github.com/Nexdata-AI/330-Hours-Dari-Conversational-Speech-Data-by-Telephone>
- Somalisch: <https://datacollective.mozillafoundation.org/datasets/cmmng8btl000yl807k8qtx891> · <https://catalog.ldc.upenn.edu/LDC2024S10> · <https://www.appen.com/data-catalog/audio-catalogue/som-asr001>
- Tolkcorpora: ComInDat <https://www.fdr.uni-hamburg.de/record/1478> · overzicht dialoogtolken: <https://iris.unito.it/retrieve/e27ce42c-589d-2581-e053-d805fe0acbaa/2017_Bendazzoli_IN22_editorial.pdf> · TIPp: <https://ddd.uab.cat/pub/artpub/2018/201587/Intralinea_2018_Orozco-Jutoran.pdf>
- Eigen eerdere metingen: `docs/reviews/2026-12-20-nulmeting-stap-a.md`, `docs/reviews/2026-12-21-meting-onprem-context.md`,
  `docs/reviews/2026-12-20-voorstel-meetplan-kwaliteitsmodel.md`.
