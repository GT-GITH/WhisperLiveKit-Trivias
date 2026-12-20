# Contextexperiment: volledig resultaat

Datum: 2026-12-20. Offline; niets gewijzigd aan applicatie of spraakherkenning. Blinde testset niet gebruikt.
Drie open synthetische gehoren (236 uitingen, 41 ernstig afwijkend) plus 40 controle-uitingen, vier varianten, 1.104 losse sessies met Claude Opus 5.5. Opzet en vooraf vastgelegde categorieën: [proefverslag](2026-12-20-contextproef.md). Cijfers: `nulmeting-2026-12-20/contextexperiment-cijfers.json`. Script: `tests/e2e/context_rapport.py`.

## Antwoord op de kernvraag

Wie alleen betekenisveranderende meldingen nakijkt, beoordeelt met de variant **omgeving** 41 van de 236 uitingen (17%). Daarin zitten 40 van de 41 ernstig afwijkende uitingen. Eén blijft onopgemerkt: "sorum yok" (ik heb geen vraag) werd "sorun yok" (geen probleem).

Een mens blijft nodig bij elke melding. Op onverwachte of tegenstrijdige, maar juiste uitspraken stelde dezelfde variant bij 5 van de 40 een verkeerde wijziging voor, waaronder het omdraaien van een ontkenning.

## Als alle voorstellen worden overgenomen (236 uitingen)

| | Zin | Omgeving | Volledig | Domein |
|---|---|---|---|---|
| Ernstig afwijkend vooraf | 41 | 41 | 41 | 41 |
| Volledig hersteld (naar betekenis) | 32 | 38 | 34 | 36 |
| Volledig hersteld (letterlijk) | 30 | 36 | 32 | 34 |
| Resterend | 9 | 3 | 7 | 5 |
| Nieuwe betekenisfouten | 4 | 0 | 1 | 0 |
| Uitingen die daardoor nieuw ernstig worden | 3 | 0 | 1 | 0 |
| **Ernstig afwijkend achteraf** | **12** | **3** | **8** | **5** |

38 van 41 is 93%, met een marge van 81 tot 97%. Het verschil tussen omgeving en domein (38 tegen 36) kan toeval zijn.

## Controleset (40 juiste uitspraken)

| | Zin | Omgeving | Volledig | Domein |
|---|---|---|---|---|
| Uiting zou verkeerd gewijzigd worden | 0 | 5 | 13 | 7 |
| waarvan tegenstrijdig (20) | 0 | 1 | 8 | 1 |
| waarvan onverwacht (20) | 0 | 4 | 5 | 6 |
| Uiting gemeld (met of zonder voorstel) | 0 | 7 | 20 | 9 |

Voorbeelden: "Ik had **geen** paspoort" werd "een paspoort"; "Anlamadım" (niet begrepen) werd "Anladım" (begrepen); "Ik ben **wel** naar mijn eenheid gegaan" werd "niet" (alleen volledig). Het hele gesprek meegeven maakt het model geneigd tegenstrijdigheden weg te werken.

De 40 uitingen zijn bewust moeilijk. Het percentage (5 van 40, marge 5 tot 26%) zegt dus niet hoe vaak dit in een echt gehoor gebeurt.

## Taal en kanaal: ernstig vooraf → achteraf

| | Uitingen | Zin | Omgeving | Volledig | Domein |
|---|---|---|---|---|---|
| Nederlands | 118 | 12 → 3 | 12 → 0 | 12 → 4 | 12 → 2 |
| Turks | 118 | 29 → 9 | 29 → 3 | 29 → 4 | 29 → 3 |
| Medewerker (NL) | 60 | 3 → 0 | 3 → 0 | 3 → 0 | 3 → 0 |
| Tolk (NL) | 58 | 9 → 3 | 9 → 0 | 9 → 4 | 9 → 2 |
| Tolk (TR) | 60 | 15 → 7 | 15 → 2 | 15 → 2 | 15 → 2 |
| Aanvrager (TR) | 58 | 14 → 2 | 14 → 1 | 14 → 2 | 14 → 1 |

## Voorstellen per uur en precisie

Per cel: voorstellen per uur, en juist van totaal.

| | Zin | Omgeving | Volledig | Domein |
|---|---|---|---|---|
| Spelling | 30 (12/12) | 27 (11/11) | 27 (11/11) | 27 (11/11) |
| Grammatica | 7 (3/3) | 17 (6/7) | 20 (7/8) | 22 (8/9) |
| Betekenis | 37 (9/15) | 22 (9/9) | 22 (9/9) | 22 (9/9) |
| Kritiek | 64 (26/26) | 82 (33/33) | 77 (30/31) | 74 (30/30) |
| **Totaal** | **139 (50/56)** | **149 (59/60)** | **146 (57/59)** | **146 (58/59)** |
| Melding zonder voorstel | 7 | 2 | 5 | 2 |

De synthetische gehoren duren samen 24 minuten en zijn zonder pauzes ingesproken: ongeveer 585 uitingen per uur. In een echt gehoor ligt het aantal per uur lager. Het aandeel (17% van de uitingen) is daarom bruikbaarder dan het aantal per uur.

De precisie geldt voor de gehoren, niet voor de controleset; daar is per definitie elk voorstel onjuist.

## Was de proef representatief?

| Ernstig hersteld | Proef (30) | Overige (206) |
|---|---|---|
| Zin | 4 van 9 | 28 van 32 |
| Omgeving | 8 van 9 | 30 van 32 |
| Volledig | 7 van 9 | 27 van 32 |
| Domein | 7 van 9 | 29 van 32 |

Voor de drie varianten met context wel. Voor de losse zin niet: de proef was daar te somber. Het voordeel van context is dus kleiner dan de proef liet denken, maar vooral zichtbaar in minder nieuwe fouten.

## Zekerheid

- **Score van de spraakherkenning.** Van de 44 ernstige afwijkingen hadden er 20 een woordscore van 0,8 of hoger. Omgeving vond er daarvan 18. Reconstructie werkt dus ook waar de herkenning geen twijfel toont; alleen op lage score zoeken zou bijna de helft missen.
- **Eigen inschatting van het model.** Alle 27 voorstellen over betekenis met "hoog" waren juist bij omgeving, en in de controleset kreeg geen enkel onterecht voorstel "hoog". Dit is geen gekalibreerde kans en te weinig om er iets automatisch op te laten gebeuren.

## Oorzaak: Whisper of computerstem

Dat is niet per fout vast te stellen zonder te luisteren. De opdrachtgever hoorde zelf "Yitmedin" waar het script "Gitmedim" zegt: daar schreef Whisper op wat er klonk. Het contextmodel stelt dan het bedoelde woord voor, niet het gesproken woord. Een herstel ten opzichte van het script is dus niet altijd een herstel ten opzichte van de audio. Volgens ADR-001 gaat de audio voor.

## Latere fase: voorstel toetsen aan de audio (alleen concept)

Laat het lokale spraakmodel hetzelfde fragment twee keer scoren: één keer met de herkende tekst en één keer met het voorstel. Dan zijn er drie uitkomsten: de audio steunt het voorstel, de audio steunt de herkende tekst, of onbeslist. De medewerker ziet die uitkomst naast het fragment. "Geen paspoort" tegenover "een paspoort" is precies het soort voorstel dat zo tegengehouden kan worden. Of dat betrouwbaar genoeg werkt, is niet gemeten. Het kan volledig on-premises.

## Beperkingen

- Alleen synthetische spraak en verzonnen gehoren. Echte sprekers maken andere fouten.
- De categorieën, de oordelen en de controleset zijn van Claude, en het beoordeelde model is ook Claude. Een onafhankelijke controle ontbreekt.
- Elke vraag is één keer gesteld; spreiding tussen herhalingen is onbekend.
- Claude Opus 5.5 draait in de cloud. Of een lokaal model dit haalt, is niet gemeten. Dat is voor de uiteindelijke oplossing wel een eis.
- Weggevallen woorden kan deze opzet nauwelijks aanwijzen.

## Verbruik

Volledig experiment: 984 vragen, 2,44 miljoen tokens, omgerekend $16,14 tegen API-prijs (niet in rekening gebracht). De proef kostte daarnaast $2,00. Domein kost ongeveer de helft.
