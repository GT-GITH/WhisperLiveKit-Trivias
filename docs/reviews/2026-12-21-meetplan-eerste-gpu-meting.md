# Meetplan eerste GPU-meting (benchmark L1–L3) + voorstel versiebeheer

Datum: 21-12-2026 · Vervolg op `2026-12-21-fase0-benchmark.md`.

**Afbakening aangehouden:**

- de applicatie is niet gewijzigd;
- geen pod gestart;
- geen datasets gedownload, op twee FLEURS-tekstbestanden na (samen 0,7 MB, gebruikt voor de formaatcontrole);
- SpeechData.ai geparkeerd: geen offerte, geen proefmateriaal.

## 1. Samenvatting

1. **De configuratie van de nulmeting is nagebouwd en de rooktest slaagt.**
   - In een aparte omgeving staan faster-whisper 1.2.1, CTranslate2 4.9.0, onnxruntime 1.32.0 en de rest van de
     batchketen, op de versies die de pod op 20-12 gebruikte.
   - Daarmee draait de rooktest met het echte tiny-model: **geslaagd**. Alle 10 benchmarktests slagen daar.
   - De oorzaak is bevestigd: faster-whisper 1.2.0 eist 2D-invoer voor de spraakdetectie, 1.2.1 eist 1D, en de app
     levert 1D. Met 1.2.0 werkt Ververs dus niet.
2. **Voorstel versiebeheer** (§2): versies vastzetten met een constraints-bestand, gemaakt uit de pakketlijst van
   de pod van de nulmeting. Dat raakt `init.sh` en `pyproject.toml`, dus ik wacht op jouw akkoord.
3. **Datasets** (§3):
   - FLEURS nl/tr: voorwaarden en formaat gecontroleerd. De echte TSV's gaan correct door de adapter.
   - Common Voice Turks, voorgelezen en spontaan: de adapter volgt nu het gedocumenteerde formaat. Downloaden kan
     pas nadat jij in de browser de voorwaarden van de dataset accepteert en een API-sleutel maakt.
   - **De spontane Turkse set van Common Voice is heel klein: hooguit ±1 uur, 8–10 sprekers.** Jouw eigen spontane
     opnames zijn dus geen luxe; de adapter voor eigen opnames staat klaar.
4. **Benchmark** (§4): voorgelezen en spontaan kunnen technisch niet meer samen in één rapport.
   - Per stap komt er een oordeel uit twee onafhankelijke metingen: "winst", "verlies", "geen meetbaar effect" of
     "niet eenduidig (interactie)".
   - Elke run legt de volledige pakketlijst vast.
5. **Kosten** (§6): ±3–5 GPU-uur op een RTX 4090 in Secure Cloud ($0,89/u), dus **naar schatting $3–5**. Ik stel
   een harde grens van $10 voor.

## 2. Versiebeheer

### 2.1 Wat ik deed

| Stap | Uitkomst |
|---|---|
| Versies van de nulmeting opgezocht | `tests/e2e/results/nulmeting-2026-12-20/run1/omgeving.json`: 153 pakketten, Python 3.11.13, CUDA 12.8 (driver 595), torch 2.4.1+cu121 |
| Aparte omgeving op de laptop | Python 3.13 (3.11 staat hier niet). Batchketen op de pod-versies: faster-whisper 1.2.1, ctranslate2 4.9.0, onnxruntime 1.32.0, av 18.1.0, tokenizers 0.22.2, huggingface_hub 0.36.2, scipy 1.17.1, librosa 0.11.0, fastapi 0.163.0. Uitzondering: numpy 2.5.5, omdat 1.26.4 niet op Python 3.13 bestaat. |
| Rooktest (tiny, CPU, 60 s) | **geslaagd**: 9 varianten, modelhash vastgelegd; daarnaast alle 9 overige benchmarktests geslaagd |
| Oorzaak van de eerdere fout | faster-whisper 1.2.0: `audio.ndim == 2`; 1.2.1: `audio.ndim == 1`. `chunked_vad._silero_probs` levert 1D. |

De omgeving staat in de scratchmap, buiten de repository.

### 2.2 Wat nu niet vastligt

| Pakket | In `pyproject.toml` | In `init.sh` | Risico |
|---|---|---|---|
| faster-whisper | los | los | **aangetoond**: 1.2.0 breekt Ververs |
| ctranslate2 | los (via faster-whisper) | los | bepaalt de rekenuitkomst en CUDA-compatibiliteit |
| onnxruntime | los | los | Silero-spraakdetectie |
| numpy | los (`numpy<2` uitgecommentarieerd) | los | torch 2.4.1 en pyannote zijn gebouwd op numpy 1.x; pod draait 1.26.4 |
| av | los | los | 18.1.0 is door de maker ingetrokken (*"Memory corruption (double free)"* bij afwijkende kanaalindeling) |
| huggingface_hub | `>=0.25` | `pip install -U` | haalt altijd de nieuwste |
| torch / torchaudio / torchvision | `>=2.0` | **vast** 2.4.1+cu121 | goed |
| transformers | – | `>=4.46,<5` | goed |
| NeMo | – | **vast** v2.6.1 | goed |

### 2.3 Voorstel (wacht op akkoord; raakt de app-installatie, niet de app-code)

**Verplicht** (anders is een meting niet te herhalen, en 1.2.0 breekt Ververs aantoonbaar):

1. Een bestand `constraints/pod-cu121.txt` met de 153 versies van de nulmeting-pod. `init.sh` installeert met
   `pip install -c constraints/pod-cu121.txt …`.
   - Een nieuwe pod krijgt zo precies de geteste set.
   - Een upgrade wordt een bewuste wijziging van één regel, met een meting erbij.
2. In `pyproject.toml` alleen ondergrenzen die we kennen, geen exacte versies (de app moet installeerbaar blijven):
   - `faster-whisper>=1.2.1,<1.3`;
   - `ctranslate2>=4.9,<5`;
   - `numpy<2`, zolang torch 2.4.1 vastligt.
3. Elke benchmarkrun legt de volledige pakketlijst en de Python-versie vast. **Dat is al gebouwd.**

**Optioneel** (productkeuze):

4. `av` naar 18.1.1, de versie die de maker aanwijst.
   - Of ons pad de getroffen code raakt (decoderen met een afwijkende kanaalindeling) weet ik niet zeker. Ververs
     leest WAV, maar `decode_audio` gebruikt av.
   - Als we het doen: eerst de bestaande suites en één benchmark-run.
5. De torch/CUDA-upgrade die op de TODO-lijst staat als verplicht vóór productie. Dat is een eigen fase met een
   eigen meting, niet in deze stap.

Een upgrade naar een nieuwere faster-whisper of ctranslate2 doe ik pas als de benchmark (L1–L3 op de dev-sets)
geen slechtere uitkomst geeft.

## 3. Datasets: voorwaarden, privacy en formaat

### 3.1 Voorwaarden en privacy per set

| Set | Licentie | Verwerking op RunPod | Privacy | Bron |
|---|---|---|---|---|
| FLEURS nl/tr (test) | CC BY 4.0, geen inlog | toegestaan; CC BY stelt geen eis aan de plaats | de kaart zegt niets over toestemming of persoonsgegevens; stemmen blijven persoonsgegevens | huggingface.co/datasets/google/fleurs |
| Common Voice voorgelezen tr | CC0 (eerdere versies; de huidige pagina is niet te lezen) | **na te lezen bij het accepteren** | Mozilla: verdeeld zonder persoonsgegevens, sprekers *"not reasonably linkable"*; verbod op heridentificatie | mozilladatacollective.com/terms, /privacy |
| Common Voice spontaan tr | CC0 | idem | idem; gemelde clips met persoonsgegevens zitten nog in het archief, wij gebruiken alleen de hoofdlijst | idem |
| ISSAI TSC | CC BY 4.0 (ISSAI), "MIT" op Hugging Face: tegenstrijdig | – | – | niet in dit plan: 21 GB in één archief, geen test-split voor TSC gevonden |

**Aandachtspunt Common Voice.** De algemene voorwaarden van Mozilla Data Collective (28-10-2026) verbieden
*"hosting, storing or making the Dataset available on any platform, server or repository other than the
Platform"*, tenzij de licentie van de dataset het uitdrukkelijk toestaat.

- Letterlijk geldt dat ook voor je eigen laptop. De bedoeling lijkt opnieuw publiceren te zijn, maar dat staat er
  niet.
- Lees bij het accepteren of de dataset-licentie (CC0) verwerking op eigen of gehuurde servers toestaat.
- Twijfel je, dan neem ik Common Voice niet mee op RunPod, en meet ik alleen FLEURS plus jouw eigen opnames.

**RunPod.**

- Er is een standaard verwerkersovereenkomst (DPA) als onderdeel van de Master Services Agreement. Een DPA op maat
  krijgen alleen klanten vanaf $3.000 per maand.
- RunPod zegt AVG-conform te zijn voor EU-datacenters. Een deel van de GPU's draait bij externe hosts (Community
  Cloud).
- Voor stemopnames stel ik voor: **alleen Secure Cloud, alleen EU-RO-1**, data na de meting van de pod-schijf.
  Of de DPA ook voor Community Cloud geldt, heb ik niet gevonden.

### 3.2 Formaat (eerste echte bestanden)

| Set | Gecontroleerd | Uitkomst |
|---|---|---|
| FLEURS nl test.tsv | echte TSV (gedownload, 227 kB) door de adapter, met lege WAV's van de juiste lengte | 364 rijen, 7 kolommen, 251 verschillende zinnen, 0,97 u; tekst = kolom 3, duur = kolom 6: **klopt** |
| FLEURS tr test.tsv | idem (448 kB) | 743 rijen, 329 zinnen, 2,61 u: **klopt** (25 rijen door de volledige adapter, tekst niet in git) |
| Common Voice spontaan | gedocumenteerde kolommen (`ss-corpus-tr.tsv`: client_id, audio_file, transcription, split, …) | adapter aangepast: alleen rijen met split train/dev/test (= gevalideerde transcriptie); `[disfluency]`/`[noise]` uit de referentie, aantal vastgelegd. **Op het echte bestand nog te controleren.** |
| Common Voice voorgelezen | `test.tsv` met client_id, path, sentence | **Op het echte bestand nog te controleren.** |

**Opvallend bij FLEURS:**

- In beide test-TSV's staat bij elke rij geslacht MALE. Dat is waarschijnlijk zo, maar dan zijn het alleen
  mannenstemmen.
- FLEURS geeft geen spreker-id. De dev/blind-splitsing en het interval gaan daarom per zin, niet per spreker.
  Dezelfde lezer kan dus in dev én blind zitten.
- Dat maakt de blinde FLEURS-set minder streng dan die van Common Voice of van eigen opnames.

Op de pod draait na elke download eerst `python -m benchmark.controleer_set <selectie>`. Dat script controleert
hashes, 16 kHz mono, duur, lege referenties en aantallen, en toont een vaste steekproef van 8 uitingen. De Turkse
steekproef leg ik aan jou voor om na te luisteren, vóór de meting.

### 3.3 Eigen spontane Turkse opnames

Klaar: `bronnen.eigen()`.

- Per opname een audiobestand en een referentie: TSV met begin, eind, spreker, tekst en optioneel markeringen
  (`naam:…|plaats:…|getal:…`), of een Praat-TextGrid.
- Meer kanalen van hetzelfde gesprek kunnen samen (groep + kanaal), en dan doet het lekmodel mee.
- Onverstaanbaar (`xxx`) en door elkaar praten op één kanaal worden niet gescoord.
- Opnames van één gesprek gaan altijd samen naar dev of samen naar blind.
- Audio en tekst blijven in de datamap buiten git.

Wat ik van jou nodig heb als je opneemt:

- toestemming van de deelnemers voor gebruik als testmateriaal;
- jouw handmatige transcriptie;
- liefst één microfoon per spreker.

## 4. Benchmark: wat gemeten en gerapporteerd wordt

- **L1, L2 en L3 met dezelfde model- en decodeerinstellingen.** Large-v3 in float16, beam 7, temperatuur 0, geen
  vorige tekst, geen prompt, `no_speech_threshold` 0,9. Uit één functie, en getest.
- **Varianten:** "zonder" (6 stappen; `lek` alleen bij meer kanalen) en "trap" (6 treden). Met L1–L3 zijn dat 15
  doorgangen per selectie.
- **Per stap een oordeel uit twee metingen** van hetzelfde effect, gepaard over dezelfde uitingen, met een
  95 %-interval over sprekers:
  - *zonder* = alles aan behalve deze stap;
  - *trap* = deze stap erbij op de eerdere.

  | Oordeel | Wanneer |
  |---|---|
  | winst / verlies | beide intervallen aan dezelfde kant van 0 |
  | geen meetbaar effect | beide intervallen om 0 |
  | **niet eenduidig (interactie)** | anders: het effect hangt af van welke andere stappen aan staan. Dat staat dan ook zo in het rapport; ik wijs het niet alsnog aan één stap toe. |

  Hetzelfde per stap voor gemiste uitingen en verzonnen woorden.
- **Per variant:**
  - WER en CER met interval;
  - vervangen, weggelaten en ingevoegd;
  - volledig gemiste uitingen;
  - verzonnen tekst buiten spraak;
  - markeringen;
  - rekentijd, ×realtime en piek-GPU-geheugen.
- **Betekenisfouten** alleen waar betrouwbaar te beoordelen:
  - het script telt kandidaten (ontkenning, persoon, gemarkeerde namen en getallen);
  - het oordeel komt van een mens via `beoordelen.jsonl`, zonder vinkje;
  - voor Turks ben jij dat, voor Nederlands kan ik een eerste schifting voorleggen;
  - in het rapport komt geen percentage betekenisfouten zonder dat oordeel.
- **Strikt gescheiden:** één taal en één soort spraak per selectie en per rapport. De run weigert een gemengde
  selectie. Een bron met meerdere soorten (CGN, eigen opnames) wordt bij het maken al gesplitst.

**Beperking van deze open sets — belangrijk voor de lezing.** FLEURS en Common Voice zijn korte losse uitingen
van een paar seconden, elk in een eigen bestand. Daardoor:

- is L1 vrijwel gelijk aan L2: knippen op referentietijden is daar knippen op het hele bestand;
- zeggen spraakdetectie, splitsen en dekking weinig over hun gedrag in een gehoor van een uur.

De eerste meting zegt dus vooral iets over het model en over hoe ons pad met korte uitingen omgaat. Voor het
gedrag op lange bestanden zijn nodig: het CGN (interviews, gesprekken), jouw eigen opnames, of — optioneel —
aaneengeschakelde clips van dezelfde spreker met pauzes ertussen. Die laatste moeten dan duidelijk als
half-synthetisch gemarkeerd zijn; dat is jouw keuze.

## 5. Uitvoering op de pod (na akkoord)

| # | Stap | Stopt bij |
|---|---|---|
| 1 | Pod aanmaken: RTX 4090, Secure Cloud, EU-RO-1, met netwerkvolume n402ezgu2a; `git pull` + `init.sh` | – |
| 2 | Versies controleren tegen de nulmeting-lijst (faster-whisper, ctranslate2, onnxruntime, numpy, torch) | een afwijking in de batchketen: eerst melden |
| 3 | `haal_open_sets fleurs nl` en `fleurs tr` (±0,6 GB, grens 1 GB per archief) | grens, of formaat anders dan verwacht |
| 4 | Alleen als jij de voorwaarden accepteerde en een sleutel gaf: `haal_open_sets cv <id> tr "Spontaneous Speech …"` (heel klein) en `… "Scripted Speech …" --max-n 1500` (archief naar schatting 3 GB; de API meldt de grootte vóór de download; grens 5 GB) | grens, of controlesom wijkt af |
| 5 | `controleer_set` per selectie; Turkse steekproef naar jou | fouten > 0 |
| 6 | `benchmark.run --varianten alles` op de **dev**-selecties (blind blijft dicht) | – |
| 7 | Resultaten (samenvatting, `run.json`, `beoordelen.jsonl`) naar de laptop, buiten git; pod stoppen, bron-audio van de pod-schijf verwijderen | – |
| 8 | Rapport: per taal en per soort spraak gescheiden, oordeel per stap, beperkingen | – |

Je API-sleutel voor Mozilla geef je op de pod zelf op als omgevingsvariabele. Ik zet hem niet in een bestand of in
git.

## 5a. CGN (stand 21-12-2026: licentie ondertekend en verstuurd, wacht op downloadlink)

Het CGN is de eerste bron met **lange, natuurlijke Nederlandse spraak**: interviews, gesprekken en
telefoongesprekken. Daarop worden spraakdetectie, segmentering en dekking pas echt gemeten. Daarom komt het als
tweede meting direct na de open sets, of eerder als de link er eerder is.

Zodra de link er is:

1. **Voorwaarden eerst.** Ik lees de ondertekende licentie na op:
   - verwerking op RunPod (Secure Cloud, EU-RO-1);
   - opslag van id's en hashes in de private GitHub-repository;
   - het publiceren van totaalcijfers.

   Staat er iets onduidelijks, dan blijft het CGN op de laptop en vraag ik het INT eerst om uitleg.
2. **Download naar een eigen map buiten git** (`<datamap>/_bron/cgn/`), met herkomst en hashes. Het volledige
   corpus is groot (±96 GB in de niet-commerciële variant), dus ik haal alleen de benodigde componenten op. De
   lijst daarvan stel ik op na het lezen van de documentatie bij de levering.
3. **Adapter nakijken op de echte bestanden:**
   - TextGrid-formaat en tekencodering;
   - de codes `*x`, `ggg` en `xxx`;
   - overlap;
   - de indeling in componenten (welke letter spontaan of voorgelezen is: nu een aanname);
   - Vlaams en Nederlands gescheiden.

   Daarna `controleer_set` met een steekproef voor jou.
4. **Selectie:** ±10 u dev en ±3 u blind, per component en soort gescheiden; geen spreker in beide.
   Overlappende spraak wordt niet gescoord.
5. **Meting:** zelfde opzet als §5 (alleen dev; 15 doorgangen). Een nieuw kort plan met kosten volgt dan; bij
   ±10 u dev schat ik nu ±$10–15.

CGN-audio is één gemengd kanaal per opname. Het lekmodel (overspraak) is er dus niet mee te meten; daarvoor
blijven opnames met één microfoon per spreker nodig.

## 6. Kosten en tijd

| Post | Schatting |
|---|---|
| Audio, dev-deel (±70 %) | FLEURS ±2,5 u; Common Voice voorgelezen ±1,4 u (van 1.500 clips); Common Voice spontaan < 1 u. Samen ±4–5 u |
| Doorgangen | 15 per selectie (L1–L3, 6× zonder, 6× trap) → ±65–75 u audio verwerken |
| Snelheid | Nulmeting op de L4: 72 min kanaal-audio in 226 s (±19× realtime, live-pass inbegrepen). Op een 4090, alleen batch, verwacht ±20–30×. |
| GPU-tijd | ±2,5–4 u rekenen + ±1 u opzetten, downloaden en controleren → **±3–5 u** |
| Prijs | RTX 4090 Secure Cloud EU-RO-1 **$0,89/u** (vandaag gelezen, beschikbaarheid "LOW"). Alternatief bij geen voorraad: RTX PRO 4000 Blackwell $0,57/u (24 GB, beschikbaarheid "HIGH"). Die vraagt de nieuwere torch/CUDA, dus dat is een andere meting. |
| Totaal | **±$3–5**, plus het bestaande netwerkvolume. Harde grens voorstel: **$10**; daarboven stop ik en meld ik. |

Wat ik vóór de pod nog van jou nodig heb:

1. Akkoord op dit plan, met de grens van $10.
2. Een besluit over het versievoorstel (§2.3). De meting kan ook zonder: dan controleer ik in stap 2 of de pod de
   nulmeting-versies heeft, en zet ik ze anders in een aparte omgeving op de pod. De app verandert dan niet.
3. Common Voice: of jij de voorwaarden in de browser accepteert en een API-sleutel maakt, of dat we de eerste
   meting met alleen FLEURS doen.
