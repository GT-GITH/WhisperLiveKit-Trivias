# Voorstel: contextcorrecties toetsen aan de audio (2026-12-22)

Vervolg op `2026-12-22-vergelijking-claude-gemma-automatisch.md` en op het voorstel voor automatische correctie
(`2026-12-22-voorstel-automatische-contextcorrectie.md`, dat blijft gelden met de wijzigingen hieronder).
Niets gebouwd, geen modelaanroep, geen pod. Alleen bestaande antwoorden en bestaande akoestische scores opnieuw
doorgerekend (`tests/e2e/context_modellen.py`, tellingen in `nulmeting-2026-12-20/modellen-cijfers.json`).

## 1. Kern

- Het script is geen betrouwbare referentie voor wat er gezegd is. Daarom wordt **de audio de maatstaf**: in het
  product (een correctie moet door de audio gesteund worden voordat ze automatisch mag) en in de validatie (vijf
  klassen ten opzichte van wat er werkelijk klonk).
- De bestaande akoestische toets keek naar **de hele zin** en blijkt, ook tegen jouw oren gelegd, niet te
  onderscheiden. Dat zegt iets over die methode, niet over akoestische toetsing als zodanig.
- Voorstel: een **klanktoets per afwijkend woord**: alleen het stukje audio rond het woord, twee
  lezingen (herkend en voorstel), en een fonetisch model zonder taalmodel ernaast, zodat het niet "het
  logische woord" kan kiezen. Altijd lokaal, ook als het taalmodel ooit extern draait.
- Eerst een kleine haalbaarheidscheck op het bestaande materiaal, lokaal op de pc, zonder kosten. Pas daarna
  bouwen.

## 2. Tussenweg woordvorm en namen (verkennend, eenmalig)

Tussenweg: woordvorm mag als **de uitgang gelijk blijft** (het verschil zit in de stam: klank of spelling, geen
andere persoon, ontkenning of tijd; *görevisiyim → görevlisiyim* wel, *doğdu → doğdum* niet); een naam mag als hij
**elders in hetzelfde gehoor** al zo in de herkende tekst staat. Verder als regel 4 (zin = omgeving).

| Regel | Claude r1 hersteld (van 41) | Gemma r1 / r2 / r3 | Nieuwe fout | Correct ten onrechte veranderd (Claude · Gemma) | Toegepast tegen de audio (van jouw 15) |
|---|---|---|---|---|---|
| Strenge regel A | 6 | 2 / 2 / 3 | 0 | 0 · 0 / 1 / 1 | 0 |
| Regel 4: betekenis + zin = omgeving | 11 | 4 / 4 / 6 | 0 | 0 · 1 | 0 |
| **Tussenweg + zin = omgeving** | **16** | **5 / 6 / 8** | 0 | 0 · 2 / 2 / 1 | Claude 2 · Gemma 1 |
| Tussenweg zonder zin-eis | 19–20 | 13 / 13 / 14 | 0 | 5–6 · 5–7 (controle 4–5 · 1) | Claude 3 · Gemma 2 |

De tussenweg verdubbelt ongeveer de opbrengst van de strenge regel, zonder nieuwe betekenisfouten en zonder
wijziging in de controleset. Maar er gaan ook correcties door die tegen de audio ingaan. Volgens afspraak
optimaliseer ik hier niet verder op: het script is de verkeerde maatstaf. De tussenweg is een **kandidaat** voor de
validatie tegen de audio (§6), geen besluit.

## 3. Waarom de bestaande akoestische toets niet werkte

De toets van 21 december vergeleek de kans op **de hele zin** met de herkende tekst tegenover de hele zin met het
voorstel (Whisper large-v3 en Qwen3-ASR, gecorrigeerd voor ruis). Nu jouw 15 beluisterde Turkse fragmenten
ernaast liggen:

| | Jouw oor: herkende tekst (8) | Jouw oor: voorstel (7) |
|---|---|---|
| Whisper zegt "steunt herkend" | 1 | 1 |
| Whisper zegt "onbeslist" | 7 | 6 |
| Qwen3-ASR zegt "steunt herkend" | 2 | 3 |
| Qwen3-ASR zegt "steunt voorstel" | 2 | 0 |
| Qwen3-ASR zegt "onbeslist" | 4 | 4 |

Geen van beide modellen onderscheidt wat jij hoorde. Op de minimale paren (een zin met één woord anders, waarvan
bekend is wat de stem zei) herkende Whisper ook maar 18% van de verkeerde lezingen. Drie oorzaken:

1. **Verdunning.** Eén afwijkend woord is een klein deel van de kans op een hele zin; de rest van de zin domineert.
2. **Taalmodel in de toets.** Whisper en Qwen3-ASR hebben zelf een ingebouwd taalmodel. Dat geeft het
   logische woord een hogere kans, juist wat de toets moet tegenhouden.
3. **Selectie.** De 15 waren de gevallen waarin de toets het sterkst "herkend" zei; dat is geen doorsnede.

Wat dus níet is aangetoond: dat akoestisch toetsen per woord niet kan.

## 4. Voorstel: klanktoets per afwijkend woord

**Waar.** Alleen bij een contextvoorstel, alleen voor de woorden die verschillen. Per gehoorUUR zijn dat er
ongeveer 50–60 (fase 0), dus weinig rekenwerk.

**Hoe.**

1. *Plaats.* Ververs levert woordtijden (faster-whisper `word_timestamps`; `transcribe_full` gebruikt ze al
   intern voor het opsplitsen). De klanktoets knipt het afwijkende woord met één woord ervoor en erna, plus
   0,2 s marge, uit een kopie in het geheugen. De WAV blijft onaangeroerd. Het fragment volgt uit ms → byte
   (×32), dus het is herleidbaar.
2. *Twee lezingen naar klanken.* Herkende woorden en voorstel worden met een uitspraakregel (espeak-ng, lokaal,
   nl en tr ondersteund) omgezet in klankreeksen.
3. *Fonetisch model, zonder taalmodel.* Een meertalig klankherkenningsmodel (CTC op klanken, bijvoorbeeld
   wav2vec2-XLSR fonemen, ≈300M, draait op CPU) bepaalt hoe goed elke klankreeks bij het fragment past. Er zit
   geen woordenboek en geen zinsbegrip in. Het kan dus niet het "logische" woord verkiezen, alleen het
   gehoorde. Dat is precies het verschil met §3.
4. *Uitkomst*, met vaste, geversioneerde grenzen: **steunt voorstel**, **steunt herkende tekst** of
   **onbeslist**. Nooit een percentage.

**Hoe de uitkomst meetelt.**

| Klanktoets | Advies-modus | Automatisch-modus |
|---|---|---|
| steunt voorstel | aandachtspunt zoals nu | voorwaarde voor A (samen met de regels) |
| onbeslist | aandachtspunt zoals nu | nooit A, wel aandachtspunt (B) |
| steunt herkende tekst | aandachtspunt met "klinkt als herkend" | nooit A. Het transcript blijft wat er klonk; het voorstel staat als *mogelijk bedoeld* in het detailvenster |

De laatste rij is het geval "afwijkend uitgesproken maar correct herkend": de spreker zei het zo. Het transcript
behoudt de verklaring (ADR-001); de medewerker kan zien wat mogelijk bedoeld was.

**Herleidbaarheid.** In het bestaande `beurt_beoordeeld`-event komt per voorstel `klanktoets: {uitkomst,
versie, model, model_sha, uitspraak_versie, fragment_ms, scores}`. De uitkomst gaat mee naar `context_auto`, het
manifest en de technische details in het detailvenster. Een andere klanktoetsversie maakt een automatische
correctie verouderd, net als een andere regelversie.

**Lokaal en extern (punt 7).** De klanktoets is een vervangbare verwerker achter een eigen kleine interface
(`whisperlivekit/klanktoets.py`), los van het taalmodel. Hij draait **altijd lokaal**: ook als een klant later een
extern taalmodel toestaat, gaat er alleen tekst naar buiten en nooit audio. De validatie geldt per combinatie van
taalmodel, klanktoets, taal en regelversie.

**Kosten.** CPU of een klein deel van de GPU naast de ASR; geschat enkele seconden per gehoorUUR. Dat wordt gemeten
in de haalbaarheidscheck. Het ASR-pad wordt niet aangeraakt.

## 5. Haalbaarheidscheck (klein, lokaal, gratis), vóór er iets gebouwd wordt

Op bestaand materiaal, op deze pc, zonder pod:

| Materiaal | Wat bekend is | Eis voor "kansrijk" |
|---|---|---|
| Jouw 15 beluisterde Turkse fragmenten | wat er werkelijk klonk | klanktoets kiest in ≥ 10 van 15 jouw kant of zegt onbeslist, en zegt nooit "steunt voorstel" bij de 8 waar jij de herkende tekst hoorde |
| 60 minimale paren (nl/tr) | de stem las de herkende tekst | "steunt voorstel" bij ≤ 1 van 60 |
| 48 juiste voorstellen op de gehoren | onbekend (script) | alleen ter informatie: hoe vaak beslist hij |

Stoppunt: haalt hij de eerste twee regels niet, dan stop ik en meld ik dat. Ik ga niet aan grenzen of modellen
draaien. Duur: ongeveer een halve dag, inclusief het installeren van espeak-ng en het klankmodel (open licentie,
eenmalige download van ≈1,2 GB). Klein materiaal, dus de uitkomst zegt "kansrijk" of "niet kansrijk",
niet "betrouwbaar".

## 6. Volgende validatie: vijf klassen tegenover de audio

Per uiting twee referenties: **gesproken** (wat er klonk, door luisteren vastgesteld) en **bedoeld** (het script,
waar dat bestaat). Per woord dat ergens verschilt:

| Klasse | Definitie |
|---|---|
| 1. correct uitgesproken en correct herkend | herkend = gesproken = bedoeld |
| 2. afwijkend uitgesproken maar correct herkend | herkend = gesproken ≠ bedoeld |
| 3. werkelijk verkeerd herkend | herkend ≠ gesproken |
| 4. contextueel correct hersteld | klasse 3, en na correctie = gesproken |
| 5. ten onrechte contextueel gewijzigd | herkend = gesproken, en na correctie ≠ gesproken. **Hieronder valt ook klasse 2 → bedoeld**: een verspreking wegwerken is een onterechte wijziging |

**Netto kwaliteit (punt 6)** per variant (ASR, advies, automatisch met strenge regel, automatisch met tussenweg),
per taal en per kanaal:

- resterende fouten tegenover gesproken, naar ernst (kritiek: ontkenning, persoon, getal, naam; betekenis;
  klein);
- nieuw ingevoerde fouten (klasse 5), naar ernst;
- menselijke controlelast: aandachtspunten per gehoorUUR, en hoeveel daarvan iets opleverden.

Acceptatie voor automatisch: volgens ADR-003. Netto verbetering tegenover gesproken, bestaande fouten (klasse 3 die
blijft) en nieuwe fouten (klasse 5) op één ernstschaal, met de controlelast ernaast. Een terugkerend patroon van
klasse 5 sluit een deelcategorie uit; een losse fout is geen veto.

**Hoe we aan "gesproken" komen, praktisch.** Luisteren alleen waar iets verschilt: script ≠ herkend, of er is een
voorstel. De rest geldt als klasse 1, met een kleine steekproef ter controle. Met het bestaande luisterblad
(`turks_beoordelen.html`, blind A/B, uitgebreid met "anders: …") is dat:

- **Nu, zonder kosten:** de bestaande testset opnieuw labelen. Dat zijn ongeveer 60–80 fragmenten (nl en tr), dus
  ongeveer een uur luisteren voor jou. Daarmee worden de 41 "ernstige fouten" gesproken-ernstig of geen fout, en
  zijn alle cijfers hierboven tegen de audio opnieuw te tellen zonder één modelaanroep.
- **Fase 3 (apart akkoord):** hetzelfde op echtere opnames. Bij voorkeur door mensen ingesproken in plaats van
  een computerstem, omdat die laatste uitspraakfouten maakt die geen echte spreker zo maakt.

## 7. Aansluiting op MVP en bestaande architectuur

| Stap | Wat | Wanneer |
|---|---|---|
| 0 | Haalbaarheidscheck klanktoets (§5) + herlabelen bestaande set (§6, jouw uur luisteren) | na akkoord, gratis |
| 1 | Klanktoets als **signaal in advies-modus**: "klinkt als herkend / als voorstel / onbeslist" in het detailvenster. Direct nut voor de medewerker, geen automatische wijziging | als stap 0 kansrijk is |
| 2 | Automatisch-modus uit het eerdere voorstel, met A = regels + klanktoets "steunt voorstel"; standaard uit | daarna |
| 3 | Validatie tegen gesproken (§6) per taalmodel, klanktoets en taal; pas dan iets in de validatietabel | fase 3, apart akkoord |

De rest van het eerdere voorstel (aparte laag, mens wint altijd, terugdraaien, geen stille tekstwijziging,
verslag, vertaalvergelijking, manifest) blijft ongewijzigd.

## 8. Keuzes voor jou

1. Akkoord met de **haalbaarheidscheck klanktoets** (§5): lokaal, gratis, ongeveer een halve dag, met een vast stoppunt?
2. Wil je de **bestaande testset herlabelen** tegen de audio (≈60–80 fragmenten, ≈1 uur luisteren)? Dan worden alle
   cijfers in deze reeks een keer eerlijk geteld.
3. Bij "steunt herkende tekst": het voorstel als *mogelijk bedoeld* laten zien (voorstel), of helemaal verbergen?
