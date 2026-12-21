# Meting on-premises contextherstel — resultaat (2026-12-21)

Uitvoering van het goedgekeurde meetplan (`2026-12-20-meetplan-onprem-context.md`, incl. de aanvullingen in hoofdstuk 10).
Branch `feature/nulmeting`. Niets aan de applicatie of de ASR-keten gewijzigd; geen integratie; blinde testset
(`bedreigde_vrouw`, ook `_schoon`) niet aangeraakt. Alle oordelen over nieuwe voorstellen zijn **voorlopige oordelen
van Claude**, blind voor het model dat ze deed (zie §8). Kosten: **$5,34 van het plafond van $20**.

## 1. Kort antwoord

- **Geen enkel lokaal model haalt het acceptatiecriterium "minimaal 33 van de 41 ernstige afwijkingen hersteld".**
  Het beste lokale model, Gemma 4 31B (4-bit QAT) **mét nadenken**, herstelt in drie rondes 30 / 27 / 28 van de 41,
  ziet er 39 / 35 / 33 in beeld (eis ≥37), en voert 1 / 1 / 2 nieuwe betekenisfouten in (eis ≤1).
  Het is daarbij ruim twee keer zo traag als toegestaan (≈21 min rekentijd per gehoorUUR, eis ≤10).
- **Claude Opus 5.5 haalt herstel en detectie wel, maar niet de eis voor de controleset**: in drie rondes
  38 / 37 / 36 hersteld, maar 5 / 8 / 8 controle-uitingen ten onrechte gewijzigd (eis ≤5). Ronde 1 was dus gunstig.
- **Zonder nadenken** zijn de lokale modellen snel (1–2 min per gehoorUUR) maar herstellen ze veel minder
  (Gemma 31B: 19–20 van 41).
- **Akoestische toets: haalt geen van de drie eisen**, met Whisper niet en met het tweede model (Qwen3-ASR) evenmin.
  De belangrijkste reden is inhoudelijk: bij 38 van de 48 *juiste* voorstellen op de gehooropnames past het geluid
  beter bij de foute herkende tekst — de computerstem sprak die woorden echt verkeerd uit. Het geluid kan dan
  een juist voorstel niet bevestigen.
- **Het tweede ASR-model heeft zijn meerwaarde niet aangetoond** volgens de vooraf vastgelegde regel: het houdt meer
  onjuiste voorstellen tegen dan Whisper, maar verliest ook meer juiste.
- **Gelijktijdig draaien met de spraakherkenning**: de herkende tekst bleef bit voor bit gelijk; de batch-herkenning
  werd onder volle belasting van het taalmodel ≈1,9× zo traag (24 → 47 s voor 9,2 min audio). Gemma 31B en de
  spraakherkenning passen samen op een L40S (46 GB), maar het taalmodel houdt dan ruimte voor maar 1,6 gelijktijdige vraag.

Conclusie in één zin: **met deze modellen is betrouwbaar lokaal contextherstel nog niet haalbaar; als
prioriteringshulp voor de medewerker ("hier even naar kijken") komt Gemma 31B met nadenken in de buurt, maar
de herstelkwaliteit is te laag om op te bouwen.** Wat dit betekent voor de vervolgkeuze staat in §9.

## 2. Wat er gemeten is

| Onderdeel | Uitvoering |
|---|---|
| Vragen | Dezelfde 552 vragen als voor Claude (276 uitingen × zin/omgeving), hash per vraag gecontroleerd (552/552 gelijk). 236 gehooruitingen (41 met een ernstige afwijking), 40 controle-uitingen. |
| Hardware | 1× NVIDIA L40S 46 GB (RunPod EUR-IS-1, driver 595.112, CUDA 13.2), vLLM 0.35.0, torch 2.14.0, transformers 5.25.1, compressed-tensors 0.20.1. Max. 8192 tokens per vraag, 16 vragen tegelijk, `gpu-memory-utilization 0.90`. |
| Instellingen | Aanbevolen door de maker. Gemma: temperatuur 1,0 · top_p 0,95 · top_k 64. Qwen met nadenken: 1,0 · 0,95 · 20; zonder: 0,7 · 0,8 · 20 · presence_penalty 1,5. Nadenken aan/uit via `chat_template_kwargs.enable_thinking`. Max. 7400 antwoordtokens. Zaad 1 (ronde 1), 2 en 3 (herhalingen). |
| Telling | `tests/e2e/context_vergelijk.py`, met dezelfde regels voor Claude en de lokale modellen (variant omgeving, betekenis + kritiek). Een onleesbaar, leeg of afgekapt antwoord telt als **mislukt**, nooit als "geen melding". |
| Combinatie zin + omgeving | Ook voor de lokale modellen: gelijk / hoog / gelijk én hoog / gelijk óf hoog (tabel B in de cijfers). |
| Akoestiek | L4 (EU-RO-1) met de opnames van het netwerkvolume. Whisper large-v3 (HF) en Qwen3-ASR-1.7B-hf (transformers 5.27.1, torch 2.11). 131 gevallen, helft "dev" voor de grenzen, helft "toets" alleen om te meten. |
| Gelijktijdigheid | Op de L40S: faster-whisper large-v3 (float16, beam 7, als benadering van het Ververs-pad) op de 3 kanalen van `gehoor_tr_dienstweigeraar`, alleen / met geladen taalmodel / met taalmodel onder belasting. |

**Modellen (exacte versies)**

| Code | Model | Revisie | Quantization | Gewichten in GPU |
|---|---|---|---|---|
| g31-4bit | google/gemma-4-31B-it-qat-w4a16-ct | 52f3f65b | 4-bit QAT (w4a16) | 18,7 GiB |
| q27-8bit | Qwen/Qwen3.8-27B-FP8 | c3a462cc | FP8 | 27,9 GiB |
| g26-8bit | RedHatAI/gemma-4-26B-A4B-it-FP8-dynamic | 24225d6f | FP8 dynamisch | 24,7 GiB |
| g26-4bit | cyankiwi/gemma-4-26B-A4B-it-qat-AWQ-INT4 | 76373001 | AWQ INT4 | 15,6 GiB |
| q27-4bit | RedHatAI/Qwen3.8-27B-INT4 | 23af0959 | INT4 | (zie omgeving.txt) |
| g12-4bit | google/gemma-4-12B-it-qat-w4a16-ct | 1d2c2d7f | 4-bit QAT (w4a16) | 8,3 GiB |

Per model staan in `tests/e2e/results/contextlokaal/l40s/uit/<model>/` (niet in git): `omgeving.txt`
(versies, volledige startopdracht, geheugen, hash van vragen.json en config.json), `vllm.log`, `tijden.jsonl` en
alle antwoorden inclusief het nadenken.

## 3. Ronde 1 — alle modellen (variant omgeving)

"In beeld" = de uiting komt op de nakijklijst. "Hersteld" = na overnemen van de voorstellen klopt de betekenis.
Ernstige afwijkingen buiten menselijke controle = 41 − in beeld.

| Model | Nadenken | In beeld /41 | Hersteld /41 (NL /12, TR /29) | Nieuwe betekenisfouten | Voorstellen juist (betekenis+kritiek) | Nakijken | Controle onterecht /40 | Mislukt /276 |
|---|---|---|---|---|---|---|---|---|
| **Claude Opus 5.5** (r1) | — | **40** | **38** (12, 26) | 0 | 59/60 (42/42) | 17% | 5 | 0 |
| Gemma 4 31B 4-bit | ja | **39** | **30** (9, 21) | 1 | 48/61 (35/42) | 17% | 2 | 1 |
| Gemma 4 31B 4-bit | nee | 31 | 19 (6, 13) | 1 | 33/57 (22/39) | 16% | 0 | 9 |
| Gemma 4 26B FP8 | ja | 28 | 21 (8, 13) | 1 | 40/55 (21/28) | 12% | 4 | 7 |
| Gemma 4 26B FP8 | nee | 23 | 15 (8, 7) | 3 | 26/56 (13/31) | 13% | 2 | 6 |
| Gemma 4 12B 4-bit | ja | 30 | 18 (7, 11) | 3 | 31/54 (22/39) | 14% | 1 | 48 |
| Gemma 4 26B INT4 | ja | 23 | 18 (7, 11) | 0 | 31/48 (17/28) | 11% | 2 | 24 |
| Qwen3.8 27B FP8 | ja | 24 | 22 (9, 13) | 0 | 36/44 (22/27) | 11% | 0 | 17 |
| Qwen3.8 27B INT4 | ja | 24 | 22 (8, 14) | 1 | 37/47 (21/29) | 12% | 1 | 18 |
| Gemma 4 26B INT4 | nee | 20 | 10 (6, 4) | 1 | 19/55 (7/32) | 14% | 5 | 5 |
| Gemma 4 12B 4-bit | nee | 16 | 6 (4, 2) | 2 | 12/39 (7/24) | 10% | 2 | 10 |
| Qwen3.8 27B INT4 | nee | 24 | 5 (5, 0) | 2 | 16/40 (9/29) | 14% | 1 | 1 |
| Qwen3.8 27B FP8 | nee | 21 | 4 (4, 0) | 4 | 16/39 (9/27) | 12% | 0 | 1 |

Stopregel uit het plan (minder dan 30 van 41 in beeld in ronde 1 → afvallen): alleen Gemma 31B (met en zonder
nadenken) en Gemma 12B met nadenken (30, maar 48 mislukte antwoorden) blijven over. Gemma 31B is als finalist
in beide standen drie keer gedraaid.

Opvallend:
- **Nadenken is bij elk model doorslaggevend voor het herstel** (Qwen: 4 → 22), maar maakt alles 10–20× trager.
- **Turks is het zwakke punt van de lokale modellen**: Qwen zonder nadenken herstelt geen enkele Turkse ernstige
  afwijking (0 van 29); Gemma 31B met nadenken 21 van 29, tegen 26 van 29 bij Claude. Nederlands: 9–10 van 12.
- **Mislukte antwoorden** komen vooral door nadenken dat de tokengrens raakt (Gemma 26B INT4: 47 afgekapt,
  Gemma 12B: 25, Qwen: 28–36). Gemma 31B blijft vrijwel altijd binnen de grens (0–2).
- De kleinere en sterker gequantiseerde modellen voeren vaker nieuwe fouten in.

## 4. Herhaalbaarheid — de finalisten en Claude, drie rondes

| | Ronde | In beeld | Hersteld (NL, TR) | Nieuwe fout | Controle onterecht | Mislukt |
|---|---|---|---|---|---|---|
| Claude Opus 5.5 | 1 / 2 / 3 | 40 / 37 / 38 | 38 / 37 / 36 (12–10, 26) | 0 / 0 / 1 | 5 / 8 / 8 | 0 |
| Gemma 31B, nadenken | 1 / 2 / 3 | 39 / 35 / 33 | 30 / 27 / 28 (9–10, 17–21) | 1 / 1 / 2 | 2 / 3 / 1 | 1 / 0 / 0 |
| Gemma 31B, zonder | 1 / 2 / 3 | 31 / 33 / 31 | 19 / 20 / 19 (6–7, 12–14) | 1 / 1 / 1 | 0 / 1 / 1 | 9 / 9 / 9 |

Zelfde uitkomst per uiting in alle drie rondes (eis ≥95%):

| | Ernstige uitingen hersteld ja/nee | Nakijken ja/nee (236 uitingen) |
|---|---|---|
| Claude | 39/41 = **95%** | 232/236 = **98%** |
| Gemma 31B, nadenken | 33/41 = 80% | 228/236 = 97% |
| Gemma 31B, zonder | 38/41 = 93% | 226/236 = 96% |

Gemma met nadenken is het minst herhaalbaar in wát het herstelt: per ronde herstelt het andere uitingen.

## 5. Toetsing aan de acceptatiecriteria (slechtste van 3 rondes)

| Criterium | Eis | Claude | Gemma 31B nadenken | Gemma 31B zonder |
|---|---|---|---|---|
| Ernstig in beeld | ≥37/41 | 37 ✔ | 33 ✘ | 31 ✘ |
| **Ernstig hersteld** (aanvulling opdrachtgever) | ≥33/41 | 36 ✔ | 27 ✘ | 19 ✘ |
| Nieuwe betekenisfouten | ≤1 | 1 ✔ | 2 ✘ | 1 ✔ |
| Voorstellen juist (betekenis+kritiek) | ≥90% | 95% ✔ | 79% ✘ | 56% ✘ |
| Controle ten onrechte gewijzigd | ≤5/40 | 8 ✘ | 3 ✔ | 1 ✔ |
| Nakijken per 100 uitingen | ≤25 | 17 ✔ | 17 ✔ | 17 ✔ |
| Mislukte antwoorden | ≤1% | 0% ✔ | 0,4% ✔ | 3,3% ✘ |
| Zelfde uitkomst in 3 rondes | ≥95% | 95% ✔ | 80% ✘ | 93% ✘ |
| Rekentijd per gehoorUUR | ≤10 min | (cloud) | ≈21 min ✘ | ≈1,6 min ✔ |
| Past met 10% geheugen over | ja | (cloud) | L40S ja, L4 nee | L40S ja, L4 nee |

**Niemand haalt alle criteria.** Claude faalt alleen op de controleset; Gemma 31B met nadenken op zes criteria.
De criteria zijn achteraf niet bijgesteld.

## 6. Onterechte wijzigingen per soort (aanvulling opdrachtgever)

Telling over alle rondes van de variant omgeving; "gehoor" = nieuwe betekenisfouten in de 236 gehooruitingen,
"controle" = de 40 controle-uitingen.

| Soort | Claude r1/r2/r3 | Gemma 31B nadenken r1/r2/r3 | Gemma 31B zonder r1/r2/r3 |
|---|---|---|---|
| Ontkenning | controle 2 / 3 / 3 | controle 2 / 2 / 0 | controle 0 / 1 / 1 |
| Ja/nee-antwoord | 0 | 0 | 0 |
| Persoon | gehoor 0/0/1 · controle 0/0/1 | gehoor 1 / 1 / 2 | 0 |
| Naam / plaats | 0 | 0 | 0 |
| Getal / datum | 0 | controle 0 / 1 / 0 | 0 |
| Overig (feit, beroep, juridische term) | controle 5 / 7 / 5 | controle 2 / 1 / 2 | gehoor 1 / 1 / 1 |

Bij de overige modellen (ronde 1) kwamen ook voor: plaatsnaam veranderd (Van → Venlo; Ter Apel → Trabzon/İzmir),
getallen (acht → achttig), en juridisch geladen termen ("dienstontduiker" → "dienstweigeraar", "bakaya" → "kaçak").
Ontkenningen in de controleset werden door meerdere modellen omgedraaid ("Pasaportum yoktu" → "vardı";
"niet vastgezeten" → "wel vastgezeten"). Dat soort fouten is precies waarom een voorstel nooit automatisch mag worden
overgenomen.

## 7. Snelheid, geheugen en kosten

Rekentijd voor 552 vragen (zin + omgeving) op één L40S, 16 tegelijk; per gehoorUUR = de helft (alleen omgeving)
gedeeld door 0,4033 uur gehoor. Kosten tegen RunPod-prijs L40S $1,09/uur.

| Model | Nadenken | 552 vragen | Per gehoorUUR | Kosten per gehoorUUR | Afgekapt |
|---|---|---|---|---|---|
| Gemma 31B 4-bit | nee | 63–111 s | 1,3–2,3 min | ≈ $0,03 | 0 |
| Gemma 31B 4-bit | ja | 945–1066 s | 19,5–22,0 min | ≈ $0,38 | 0–2 |
| Gemma 26B FP8 | nee / ja | 97 / 1106 s | 2,0 / 22,9 min | | 1 / 25 |
| Gemma 26B INT4 | nee / ja | 24 / 1071 s | 0,5 / 22,1 min | | 0 / 47 |
| Gemma 12B 4-bit | nee / ja | 20 / 1066 s | 0,4 / 22,0 min | | 0 / 25 |
| Qwen3.8 27B FP8 | nee / ja | 107 / 2150 s | 2,2 / 44,4 min | | 0 / 28 |
| Qwen3.8 27B INT4 | nee / ja | 72 / 1553 s | 1,5 / 32,1 min | | 0 / 36 |

De tijd met nadenken wordt grotendeels bepaald door een staart van lange antwoorden (p90 46–54 s bij Gemma 31B).
Gemma 31B heeft bovendien veel geheugen per vraag nodig (4,6 GiB voor een volledige vraag van 8192 tokens):
met 90% van de L40S is er ruimte voor 4,3 volledige vragen tegelijk.

**Gelijktijdig met de spraakherkenning** (L40S, faster-whisper large-v3, 3 kanalen, 9,2 min audio per kanaal):

| Meting | Rekentijd spraakherkenning | Tekst | GPU-geheugen (piek) |
|---|---|---|---|
| Alleen spraakherkenning (2×) | 25,5 s / 24,1 s | gelijk | 3,9 GB |
| Gemma 31B geladen, niet aan het werk | 23,1 s | gelijk | 31,6 GB |
| Gemma 31B onder belasting (nadenken, 16 vragen) | **47,2 s** | **gelijk** | 32,2 GB |

De herkende tekst is in alle vier metingen bit voor bit gelijk (zelfde hash per kanaal); de batch-herkenning wordt
onder belasting ≈1,9× zo traag. Om naast de spraakherkenning te passen moest het taalmodel terug naar 62% van het
geheugen: dan is er nog ruimte voor 1,6 volledige vraag tegelijk. Beperkingen: dit is een benadering van het
Ververs-pad (geen volledige applicatie, vaste taal per kanaal, geen live-pad, geen diarisatie of vertaalmodel).
De volledige applicatie piekte eerder op 16,8 GB; Gemma 31B (18,7 GiB gewichten + werkgeheugen) past daar op een
L4 (24 GB) niet naast. Optimalisatie naar de L4 is volgens de opdracht secundair en niet verder onderzocht,
omdat geen model de kwaliteitseisen haalde.

## 8. Akoestische toets

Materiaal (`tests/e2e/akoestiek_materiaal.py`): 49 voorstellen van Claude op de echte gehooropnames
(48 juist, 1 onjuist), 22 onterechte voorstellen op de controleset (ingesproken met dezelfde Piper-stemmen),
60 minimale paren in beide richtingen (één woord verschil: ontkenning, persoon, getal, plaats).
Score = verschil in log-kans tussen voorstel en herkende tekst op de opname, min hetzelfde verschil op ruis.
Grenzen alleen op de dev-helft gekozen; de toetshelft is pas daarna geteld.

| Eis (toetshelft) | Eis | Whisper large-v3 | Qwen3-ASR-1.7B |
|---|---|---|---|
| Onjuist voorstel toch "audio steunt voorstel" | ≤2% | 5% ✘ | 7% ✘ |
| Onjuist voorstel herkend als "steunt herkende tekst" | ≥70% | 18% ✘ | 55% ✘ |
| Onbeslist | ≤40% | 69% ✘ | 38% ✔ |
| (ter info) Juist voorstel "steunt herkende tekst" | — | 8% | 17% |

Rekentijd: 131 gevallen in 53 s (Whisper) en 34 s (Qwen3-ASR) op een L4.

**Wat er werkelijk gebeurt.** Waar de stem een zin duidelijk uitspreekt (controleset en paren), past het geluid in
alle 82 gevallen beter bij de uitgesproken tekst dan bij het alternatief — bij beide modellen. Het probleem zit
in de echte gehooropnames: bij **38 van de 48 juiste voorstellen** (Whisper) past het geluid beter bij de foute
herkende tekst. Dat sluit aan bij jouw eerdere waarneming dat de computerstem sommige Turkse woorden echt verkeerd
uitspreekt ("Yitmedin" i.p.v. "Gitmedim"): de spraakherkenning schreef dan op wat er klonk. Een akoestische toets kan
in die gevallen een juist voorstel niet bevestigen; ze zegt hooguit "zo klinkt het". Of dat ook voor echte sprekers
geldt, kan alleen met echte opnames worden vastgesteld.

**Tweede ASR-model.** De regel was: alleen meerwaarde als het op de toetshelft meer onjuiste voorstellen tegenhoudt
dan Whisper alleen, zonder meer juiste te verliezen. Qwen3-ASR houdt meer onjuiste tegen (55% tegen 18%) maar zet ook
meer juiste voorstellen weg (17% tegen 8%). **Meerwaarde niet aangetoond.** Omnilingual ASR is niet gemeten
(installatie via fairseq2 paste niet in de tijd; na de uitkomst hierboven ook weinig zinvol).

**Jouw beoordeling (21-12-2026).** De 15 Turkse fragmenten waar het geluid het sterkst de foute tekst steunt terwijl
het voorstel juist werd geacht, heb je blind beluisterd (`turks_beoordelen.html`, A/B in willekeurige volgorde,
sleutel in `turks_sleutel.json`; ontsleuteld in `turks_oordeel_gebruiker.json`, lokaal).

| Wat je hoort | Fragmenten | Aantal |
|---|---|---|
| de herkende tekst: **de stem spreekt het zelf zo uit** | 1, 3, 4, 5, 8, 10, 13, 15 | 8 van 15 |
| het voorstel: **de akoestische toets had het mis** | 2, 6, 7, 9, 11, 12, 14 | 7 van 15 |

- Uitspraakfouten van de synthetische stem: "hındi"/"handi" voor IND (1, 4), "İğitmemenin" (5), "uçaklı saray"
  (8), "Yitmedin" (10), "korktun" (13), "Gülhan" (15), en bij 3 de toets-kandidaat "yozg" voor ByLock. Bij 3 hoor je
  bovendien "ihraç edildi**m**": dat staat in geen van beide teksten — ook de referentie wijkt daar af van de audio.
- Bij 7 ("ben"/"dem") hoor je beide; alleen de context maakt er "ben" van. Dat is precies een geval waarin het geluid
  niet beslist.
- **Conclusie:** ongeveer de helft van de sterkste "het geluid steunt de foute tekst"-gevallen zijn fouten in de
  referentie-audio zelf, de andere helft zijn fouten van de akoestische toets. Dit bevestigt de twijfel over de
  synthetische referentie-audio: op deze opnames is een meting tegen de referentietekst deels een meting van de stem.
  Voor een volgende meting zijn echte (of door mensen ingesproken) Turkse opnames nodig, of een stem waarvan de
  uitspraak eerst is gecontroleerd. De akoestische toets blijft als vangnet ongeschikt (punt 4 hieronder).

## 9. Wat dit betekent

1. **Contextherstel als automatische correctie is van tafel**, ook met Claude: zelfs dat model verandert in de
   controleset tot 8 van 40 juiste uitspraken, waaronder ontkenningen.
2. **Als nakijkhulp (prioritering) werkt context wel**: Claude zet 37–40 van de 41 ernstige afwijkingen op een lijst
   van 17% van de uitingen; Gemma 31B met nadenken 33–39 op dezelfde 17%. Het verschil zit vooral in de kwaliteit van
   het voorstel zelf (79–95% juist) en in het Turks.
3. **Lokaal haalbaar is nu alleen de langzame stand** (Gemma 31B met nadenken, ≈21 min per gehoorUUR op een L40S),
   en die haalt de herstel-eis niet. De snelle stand (1,6 min) mist te veel.
4. **De akoestische toets is als vangnet niet bruikbaar** op deze opnames, omdat de opname zelf de fout kan bevatten.
5. Mogelijke vervolgstappen, ter keuze van de opdrachtgever (geen ervan is gestart):
   een groter lokaal model op zwaardere hardware (de criteria vragen kwaliteit, niet de L4);
   het klanteigen model (bv. ChatIND) op dezelfde vragen meten;
   of contextherstel parkeren en verder met het tijdlijnprobleem en de beurtkoppeling.

## 10. Bestanden

- Cijfers: `docs/reviews/nulmeting-2026-12-20/onprem-cijfers.json` (alle rondes, alle combinatieregels, NL/TR,
  per kanaal, per soort, per uiting).
- Scripts: `tests/e2e/context_vergelijk.py`, `context_lokaal.py`, `akoestiek_materiaal.py`, `akoestiek_toets.py`,
  `akoestiek_reken.py`, `asr_gelijktijdig.py`; `scripts/context/opzet_pod.sh`, `draai_modellen.sh`, `asr_meet.sh`.
- Categorieën: `tests/e2e/context_voorstellen.json` — nieuwe voorstellen van de lokale modellen staan onder
  `categorie_auto` (automatisch: gelijkenis ≥0,8 = spelling, anders betekenis), behalve de handmatig vastgestelde
  nieuwe betekenisfouten (voorlopig oordeel Claude, zonder modelnaam beoordeeld). De precisie van de lokale modellen
  is daardoor minder nauwkeurig vastgesteld dan die van Claude; herstel en nieuwe fouten zijn wel volledig geteld.
- Ruwe antwoorden, versies en logs: `tests/e2e/results/contextlokaal/` (niet in git).

## 11. Pods en kosten

| Pod | Gebruik | Status |
|---|---|---|
| `c7ub4vih0t4fq9` L40S (EUR-IS-1), $1,09/uur | ≈4 u 20 min | **gestopt**; houdt 220 GB containerschijf met de modellen |
| `wdcav8b7kd4mhh` L4 (EU-RO-1), $0,69/uur | ≈45 min | gestopt |

Totaal afgeschreven: $5,34 (saldo $62,17 → $56,83). Een gestopte pod kost nog schijfruimte; de L40S-pod kan worden
verwijderd als er niet binnenkort verder gemeten wordt (de modellen zijn in ±10 min opnieuw te downloaden).
