# Fase 0 — Trivias ASR Benchmark: wat gereed is en de vervolgstappen

Datum: 21-12-2026 · Vervolg op `2026-12-21-onderzoek-asr-benchmark-natuurlijke-spraak.md`.

**Afbakening aangehouden:**

- de applicatie is niet gewijzigd: de benchmark staat in een eigen map en leest de app alleen;
- geen downloads van datasets, geen GPU-pod, geen betaalde diensten;
- geen aanvragen verstuurd.

## 1. Samenvatting

1. **Technisch gereed: de offline benchmark voor L1, L2 en L3** (`benchmark/`), met varianten waarin elke stap
   tussen L2 en L3 **los** uit kan.
   - Het bewijs dat L3 echt het Ververs-pad meet: een test legt de uitkomst naast de functie van de server zelf
     (`rebuild_channel_transcript`), ook met hallucinatie en lekmasker. Die is gelijk.
   - Het model en de decodeerinstellingen zijn in elke laag identiek. Ze komen uit één functie, en een test
     controleert dat.
   - 8 tests, zonder GPU en zonder downloads: allemaal geslaagd.
2. **De CGN-aanvraag staat klaar** (`docs/aanvragen/2026-12-21-cgn-commercieel.md`).
   - De licentietekst zelf staat achter een inlog. Daarom bevat de aanvraag de stappen, een begeleidende e-mail
     met zeven vragen (cloudverwerking, GitHub, publicatie, levering, AVG, JASMIN) en een checklist.
   - Ik heb **geen** account aangemaakt en niets verstuurd.
3. **SpeechData.ai is niet wat de datasetkaart belooft.**
   - De Hugging Face-kaart noemt 2.000 uur spontaan Turks met gratis proefmateriaal. De eigen website van het
     bedrijf zegt: *"We hold no Turkish dataset today: it is recorded to order"*, en dat er nog geen Turks
     voorbeeld is.
   - Er is geen licentietekst gepubliceerd, en een rechtspersoon of adres heb ik niet gevonden.
   - De vragen staan klaar (`docs/aanvragen/2026-12-21-speechdata-ai.md`). Mijn advies: niets bestellen voordat
     er een schriftelijke licentie en een proef zijn.
4. **Licenties en gegevensbeheer** (§4): datasetinhoud komt **nooit** in git, ook als de licentie het zou
   toestaan. In git staan alleen id's, tijden, sprekerpseudoniemen, instellingen en hashes. Of CGN op RunPod
   verwerkt mag worden, is pas na het lezen van de licentie of het antwoord van het INT bekend.
5. **Bijvangst, voor jouw beslissing** (§6): op deze laptop staat faster-whisper 1.2.0. Daarmee faalt de
   spraakdetectie van het Ververs-pad (`chunked_vad`). De versie staat niet vast in `pyproject.toml`. Of de pod
   hetzelfde risico loopt, zie ik bij de eerste pod-run.

## 2. Wat technisch gereed is

| Onderdeel | Bestand | Stand |
|---|---|---|
| Selectie en lokale gegevens: hashes van audio en tekst, blinde set geweigerd (openen alleen met reden, vastgelegd) | `benchmark/manifest.py` | getest |
| Normalisatie v1 (dezelfde als de nulmeting; vingerafdruk van de code in elke run) | `benchmark/normaliseer.py` | getest |
| Bron-adapters: FLEURS, Common Voice (voorgelezen en spontaan), CGN (Praat-TextGrid) | `benchmark/bronnen.py` | getest op **nagemaakte** bestanden in het documentformaat; CGN nakijken bij levering |
| Splitsing dev/blind: opnames die een spreker delen, gaan samen naar één kant | `benchmark/bronnen.py` (`splits`) | getest |
| Lagen L1, L2, L3, "zonder"-varianten en de trap | `benchmark/lagen.py` | getest, incl. trouw aan de server |
| Scoring (zie §3.3) | `benchmark/score.py` | getest |
| Run met herkomst: commit, modelhash, versies, hardware, rekentijd, piek-GPU-geheugen; samenvatting met toerekening | `benchmark/run.py` | getest met een nagemaakt model |
| Gepaard vergelijken van varianten of runs, met interval over sprekers; weigert bij een andere selectie of normalisatie | `benchmark/vergelijk.py` | gebouwd |
| Tests | `tests/test_benchmark.py` | 8/8 geslaagd, ±15 s op de laptop |
| Echte rooktest (tiny-model, CPU) | `tests/test_benchmark.py echt` | **overgeslagen**: versieprobleem, zie §6 |

## 3. Architectuur

### 3.1 Lagen en losse stappen

| Stap (naam) | Onderdeel uit de opdracht | Hoe uitgezet | Los uit te voeren? |
|---|---|---|---|
| `vad` | VAD | één clip over het hele bestand i.p.v. de spraakstukken | ja |
| `splitsen` | segmentering | niet splitsen op woordgaten | ja |
| `woordtijden` | segmentering | woordtijden niet bijstellen op pauzes | ja; zonder `splitsen` verandert alleen de tijd, niet de tekst |
| `hervatten` | coverage recovery | overgeslagen staart niet opnieuw decoderen | ja; werkt op de clips van `vad`, dus met `vad` uit grijpt het zelden in |
| `dekking` | coverage recovery | geen dekkingscontrole | ja; heeft een eigen spraakdrempel |
| `nabewerking` | nabewerking | geen markering "[geen betrouwbare tekst]" bij een hallucinatiepatroon | ja; het vinkje wordt altijd berekend, het verandert de tekst niet |
| `lek` | overspraakonderdrukking | geen lekmasker | alleen bij opnames met **meer kanalen** van hetzelfde gesprek |

Er zijn drie soorten varianten:

- **"L3-zonder-X":** precies één stap uit. Het verschil met L3 is wat die stap bijdraagt.
- **"Trap":** van alles uit naar alles aan, één stap per keer.
- **"Alles uit":** gelijk aan L2. Een test bewijst dat.

Zo is het verschil tussen L2 en L3 volledig over de stappen te verdelen. Waar stappen op elkaar inwerken, zie
je dat als een verschil tussen "zonder" en "trap".

### 3.2 Gelijke instellingen

- Eén functie (`lagen.opties`) maakt de decodeeropties voor alle lagen. Hij neemt de instellingen over uit
  `simul_whisper/config.py`: beam 7, temperatuur 0,0, geen vorige tekst, geen prompt, `no_speech_threshold`
  0,9.
- De test vergelijkt de opties van elke aanroep naar het model in L1, L2 en L3: gelijk, op de clipgrenzen na.
- Een stap wordt uitgezet door tijdens de meting één naam in de backend te vervangen. Na afloop staat alles
  terug; de test controleert dat voor elke stap.

### 3.3 Wat er gemeten wordt

**Per uiting en per spreker opgeteld:**

- WER en CER, met een 95 %-interval via bootstrap over sprekers;
- vervangen, weggelaten en ingevoegd;
- **volledig gemiste uitingen**;
- **verzonnen tekst** waar niemand sprak, en hoeveel daarvan een vinkje kreeg;
- markeringen "[geen betrouwbare tekst]";
- kandidaten voor ontkennings- en persoonsfouten (tellingen, geen oordeel);
- namen, plaatsen, getallen en datums, als ze in de referentie gemarkeerd zijn;
- regels met vinkje, en regels zonder vinkje per uur;
- rekentijd, ×realtime en piek-GPU-geheugen.

**Wat de computer niet kan beslissen.** Betekenisfout, en of een regel onterecht een vinkje kreeg: dat gaat naar
`beoordelen.jsonl`. Daar staat **zonder vinkje** in en met een vaste sleutel, zodat een oordeel bij een volgende
meting hergebruikt wordt.

**Rapportage** per taal × dialect × soort spraak, nooit één totaal over talen heen.

**Niet gescoord:** stukken waar sprekers door elkaar praten op één gemengd kanaal, en onverstaanbare stukken
(CGN-code `xxx`). Daar ligt de woordvolgorde niet eenduidig vast.

## 4. Licenties en gegevensbeheer

**Vaste regel in de code:**

- Audio en tekst staan in een datamap **buiten** de repository: `~/trivias_bench_data`, op de pod
  `/workspace/bench_data`.
- In `benchmark/sets/*.json` staan alleen id's, tijden, sprekerpseudoniemen (een hash), taal, dialect, soort en
  hashes.
- Een test controleert dat de referentietekst niet in dat bestand terechtkomt.
- Resultaten met herkende tekst gaan naar een resultatenmap buiten git.

| Dataset | Verwerking op RunPod | Referentietekst in private GitHub | Bron |
|---|---|---|---|
| CGN commercieel | **onbekend**: licentie achter inlog; gevraagd (vraag 1) | **onbekend**; gevraagd (vraag 2); tot dan niet | INT-pagina, licentiebeleid INT (april 2026) |
| JASMIN commercieel | onbekend; het INT noemt "sensitive personal data" als reden voor een getekende licentie | onbekend; niet | licentiebeleid INT |
| FLEURS | ja (CC BY 4.0 legt geen plaats van verwerking op) | zou mogen (CC BY 4.0, met naamsvermelding); wij doen het niet | datasetkaart |
| Common Voice | verwerking door onszelf: ja; de voorwaarden verbieden opnieuw publiceren/delen en sprekers identificeren | niet doen: een repository kan als "opnieuw delen" gelden | Mozilla Data Collective |
| ISSAI TSC | ja (CC BY 4.0 bij ISSAI; de Hugging Face-kopie zegt "MIT") | zou mogen; wij doen het niet | ISSAI |
| SpeechData.ai | onbekend; gevraagd | onbekend; gevraagd | eigen website |

**AVG.** Stemopnames zijn persoonsgegevens. RunPod is een Amerikaans bedrijf; het netwerkvolume staat in de EU
(EU-RO-1).

- Vóór de eerste run met CGN, JASMIN of gekochte data: nagaan of er een verwerkersovereenkomst (DPA) met RunPod
  is, en of de licentie verwerking daar toestaat.
- Tot die tijd draait de pod alleen op open sets (FLEURS, Common Voice, ISSAI).
- Na elke meting de datamap op de pod leegmaken, tenzij je anders besluit.

## 5. SpeechData.ai en andere aanbieders

| Punt | Bevinding |
|---|---|
| Beschikbaarheid Turks | Kaart: 2.000 u, 200 sprekers, twee kanalen. Website: *"recorded to order"*, geen Turkse dataset op voorraad. **Tegenstrijdig.** |
| Proefmateriaal | Kaart: gratis op verzoek. Website: *"no Turkish sample yet, so the pilot is the sample"*. |
| Prijs / minimum | Website: op bestelling $60–95 per uur (Midden-Oosten $65–95), offerte per specificatie, altijd een pilot vooraf. Geen minimum genoemd. |
| Licentie | "speechdata-commercial", commercieel gebruik incl. evalueren. **Geen licentietekst gevonden**; niets over cloudverwerking of opslag. |
| Betrouwbaarheid | Geen nauwkeurigheidscijfers, geen samplefrequentie, geen dialectverdeling. Geen adres of rechtspersoon gevonden; "part of Spirelight", eigen claim van subsidie uit Denemarken. HF-organisatie ±2 maanden oud, 1 volger. |
| Arabisch | Kaarten voor MSA, Golf, Egyptisch, Levantijns en Marokkaans (Darija). Prijzen vanaf $65 (Levantijns/Egyptisch) tot $90 (MSA/Golf). Of die op voorraad zijn: niet duidelijk. **Geen Syrisch of Iraaks apart.** |
| Farsi / Dari | Een kaart voor Farsi, zonder prijs en uren. **Geen Dari.** |
| Somalisch | **Niet aangeboden.** |

**Conclusie.** Bruikbaar als **opnamedienst** voor de talen waar niets open bestaat, als de licentie en een proef
goed zijn. Niet als kant-en-klare dataset.

Bij $65–95 per uur kost een evaluatieset van 5–10 uur per taal $325–950, plus de pilot. Dat is een
productbeslissing voor jou. De andere betaalde bronnen (LDC, Appen, Nexdata) staan in het onderzoeksrapport.

## 6. Bijvangst: versie van faster-whisper

- Op deze laptop staat faster-whisper **1.2.0**. Daarin eist de Silero-spraakdetectie 2D-invoer, terwijl het
  Ververs-pad (`chunked_vad._silero_probs`) 1D aanlevert. Gevolg: een `AssertionError` bij elke Ververs. Gezien
  in de rooktest; de test meldt het nu in plaats van vast te lopen.
- `pyproject.toml` pint faster-whisper niet. Een nieuwe installatie kan dus 1.2.0 binnenhalen.
- Welke versie op de pod staat, heb ik niet gecontroleerd: geen pod gestart. Bij de eerste pod-run kijk ik dat
  na.
- Is de pod ouder, dan is **vastpinnen** (of de app laten omgaan met beide vormen) een app-wijziging. Die doe ik
  alleen na jouw akkoord.

## 7. Concrete vervolgstappen

| # | Stap | Wie | Wat ervoor nodig is |
|---|---|---|---|
| 1 | ~~INT-account aanmaken, `BP_CGN_C.zip` downloaden, licentie lezen, versturen~~ **gedaan 21-12-2026: ondertekend en verstuurd, wacht op downloadlink** | jij | `docs/aanvragen/2026-12-21-cgn-commercieel.md` |
| 2 | Besluiten of de vragen aan SpeechData.ai verstuurd worden | jij | `docs/aanvragen/2026-12-21-speechdata-ai.md` |
| 3 | Open sets klaarzetten (ik bouw de selecties, de download doe ik op de pod): FLEURS nl + tr (test-split, ±1 GB), Common Voice tr (een deel van ±2.000 clips, ±150 MB), ISSAI TSC test-split; samen ±3–4 u audio | ik, na jouw akkoord op de downloads | — |
| 4 | Eerste meting op één GPU-pod: L1–L3 + "zonder" + "trap" op de open sets, large-v3 | ik, na een kort plan met kosten en jouw akkoord | schatting: ±1 u L40S/4090 ≈ $1–2 |
| 5 | faster-whisper-versie op de pod nagaan (§6), en bij een risico een voorstel | ik, bij stap 4 | — |
| 6 | Zodra het CGN binnen is: adapter nakijken op de echte bestanden, selectie bouwen (±10 u dev, ±3 u blind), meten | ik | licentie getekend, en antwoord over RunPod |
| 7 | Overspraak meten (`lek`) | later | opnames met meer kanalen: AMI (al gebruikt) of eigen opnames bij de praktijkvalidatie |

## 8. Beperkingen

- De adapters zijn getoetst op nagemaakte bestanden in het gedocumenteerde formaat, niet op echte downloads.
  De CGN-componentindeling (welke letter spontaan of voorgelezen is) moet ik bij levering nakijken.
- De benchmark scoort één kanaal per opname. Sprekertoewijzing komt pas met data met meer kanalen.
- Het oordeel over betekenisfouten blijft mensenwerk. Voor Turks ben jij dat; voor Arabisch, Farsi en Somalisch
  is een moedertaalbeoordelaar nodig.
- L4 (live pad) en L5 (contextuele controle) zijn nog niet gebouwd, zoals afgesproken.
