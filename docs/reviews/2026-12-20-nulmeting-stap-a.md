# Nulmeting (stap A)

Datum: 2026-12-20. Hoort bij het [meetplan](2026-12-20-voorstel-meetplan-kwaliteitsmodel.md). Aan de applicatie, de spraakherkenning en de drempels is niets gewijzigd.

## 1. Uitkomst

1. **Het vinkje zegt in de testgehoren niets over de juistheid.** 322 van de 323 regels kregen een vinkje. Daarvan bevatten er 44 een ernstige fout: **13,7%** (marge 10,3 tot 17,9%). Alle 44 ernstige fouten hadden een vinkje.
2. **Er is niets weggevallen.** Alle 236 uitingen van de drie gehoren staan in het transcript. Alle getallen en datums kwamen goed over.
3. **De fouten zitten in verkeerd verstane woorden en namen**, niet in verzonnen zinnen. Veel ervan ziet een lezer uit de context ("Was u niet boon om op het vliegvot aangehouden te worden?").
4. **Het vinkje werkt wel tegen geluid zonder spraak.** In ruim 17 minuten geluid zonder spraak ontstonden 86 regels. 83 daarvan kregen geen vinkje, 3 wel (losse kreten).
5. **Herhaalbaar:** twee volledige rondes gaven 2289 regels met exact dezelfde tekst, tijden, vinkjes en scores.

**Belangrijk: 13,7% is geen foutpercentage van Whisper.** Het is de afwijking ten opzichte van het *script*. De opdrachtgever hoort bij sommige Turkse afwijkingen letterlijk wat er herkend is, bijvoorbeeld "Yitmedin" waar het script "Gitmedim" zegt. Daar sprak de computerstem het mogelijk verkeerd uit en schreef Whisper op wat te horen was. Welk deel dat is, weten we nog niet. Extra voorzichtigheid is nodig omdat **alle Turkse spraak in de drie gehoren van dezelfde computerstem komt**.

**De indeling van de fouten is voorlopig en door Claude gedaan**, ook voor het Turks, Arabisch en Farsi. De percentages "ernstig" hangen daarvan af. De overige cijfers zijn automatisch geteld.

## 2. Testgehoren: Nederlands en Turks

Drie verzonnen gehoren met computerstemmen, samen 24 minuten. Ernstig = afwijking van het script waarbij de betekenis anders is, of een naam, plaats, getal of datum fout. Puur een andere spelling telt niet mee.

**Per transcriptregel**

| Kanaal | Regels | Met vinkje | Ernstig fout met vinkje | Marge (95%) |
|---|---|---|---|---|
| Medewerker, Nederlands | 70 | 69 | 3 (4,3%) | 1,5 - 12,0% |
| Tolk, Nederlands | 80 | 80 | 9 (11,2%) | 6,0 - 20,0% |
| Tolk, Turks | 75 | 75 | 16 (21,3%) | 13,6 - 31,9% |
| Vreemdeling, Turks | 98 | 98 | 16 (16,3%) | 10,3 - 24,9% |
| **Samen** | **323** | **322 (99,7%)** | **44 (13,7%)** | **10,3 - 17,9%** |

**Per vaste uiting** (dit cijfer gebruiken we voor vergelijkingen later)

| Kanaal | Uitingen | Goed | Kleine fout | Ernstig | Gemist |
|---|---|---|---|---|---|
| Medewerker, Nederlands | 60 | 52 | 5 | 3 (5,0%) | 0 |
| Tolk, Nederlands | 58 | 45 | 4 | 9 (15,5%) | 0 |
| Tolk, Turks | 60 | 39 | 6 | 15 (25,0%) | 0 |
| Vreemdeling, Turks | 58 | 39 | 5 | 14 (24,1%) | 0 |
| **Samen** | **236** | **175** | **20** | **41 (17,4%)** | **0** |

Onterecht afgekeurd: geen enkele goede uiting. De ene regel zonder vinkje was een dubbel "35." aan het eind van een zin.

**Letterlijk terug in de tekst** (automatisch geteld, dus inclusief spellingverschillen): getallen 81 van 81, ontkenningen 76 van 79, namen 87 van 110. Op het tolkkanaal werd elke regel waarvan de taal vast te stellen was in de juiste taal herkend. Korte taalwissels zitten niet in deze sets.

**Soorten fouten**

| Patroon | Voorbeeld |
|---|---|
| Ander woord dat erop lijkt | "bang" werd "boon"; "üye misiniz" (bent u lid) werd "bir yenisiniz" |
| **Turkse persoonsuitgang** | "korktum" (ik was bang) werd "korktun" (jij was bang); ook bij "sorum" en "durumum" |
| Namen en plaatsen | "Izmir" werd "Ismeer", "ByLock" werd "Biloc" |
| "Hollanda'ya" | Op het tolkkanaal drie keer van de drie verkeerd |
| Koerd | Twee keer "Koert" |

Bij de persoonsuitgang gingen 11 van de 132 woorden op "-m" mis. Dat is in een gehoor gevoelig, want de uitgang bepaalt over wie iets gezegd wordt. Juist hier is de computerstem een mogelijke oorzaak ("Gitmedim" hoort bij dit patroon). Voordat we er iets aan verbinden, moet dit met echte stemmen of een andere computerstem worden nagegaan.

## 3. Echte stemmen, ruis en korte antwoorden

Kleine aantallen, dus alleen richting. Ingesproken losse zinnen, geen gehoren.

| Set | Uitingen | Ernstig | Regels met vinkje |
|---|---|---|---|
| Tolk Turks: Turks / Nederlands | 10 / 10 | 2 / 2 | 27 van 27 |
| Tolk Arabisch: Arabisch / Nederlands | 10 / 10 | 2 / 4 | 22 van 22 |
| Tolk Farsi: Farsi / Nederlands | 10 / 10 | 5 / 4 | 28 van 28 |
| Nederlands | 12 | 0 | 14 van 14 |
| Turks met muziek | 11 | 5 | 14 van 17 |
| Marokkaans | 5 | niet ingedeeld (woordfout 63%) | 5 van 6 |

Bij **zeer harde ruis** (even hard als de spraak) is 34 tot 60% van de woorden fout, en toch kreeg in het Nederlands, Turks en Arabisch elke regel een vinkje. In Farsi was dat 12 van 16.

**Korte losse antwoorden** (computerstemmen):

| Taal | Schoon: ernstig | Met bijgeluid: ernstig |
|---|---|---|
| Nederlands | 0 van 18 | 1 van 18 |
| Turks | 0 van 6 | 1 van 6 |
| Arabisch | 5 van 12 | 2 van 12 |
| Farsi | 8 van 12, en 1 gemist | 5 van 12 |

**Het Arabische "nee" (لا) werd in geen van de vier gevallen herkend**, en drie keer stond er met vinkje een ander woord. Eén keer werd het "ja", zonder vinkje. Dat zijn losse woorden met een computerstem. Het moet met echte stemmen worden nagegaan voordat we er iets aan verbinden.

## 4. Hoeveel wordt automatisch geaccepteerd

| Opnames | Geaccepteerd | Te controleren regels per uur |
|---|---|---|
| Testgehoren, computerstemmen, 3 kanalen | 99,7% | 2,5 |
| Echte Turkse spraak (5 YouTube-fragmenten, 27 min, 1 kanaal) | 83,0% | 171 |
| Echte Engelse vergaderingen, 4 hoofdtelefoons | 55,8% | 828 |
| Echte Engelse vergaderingen, 4 reversmicrofoons | 58,4% | 990 |

De 2,5 per uur is dus **geen verwachting voor de praktijk**. Bij echte opnames krijgen veel meer regels geen vinkje. Of dat terecht is, is daar niet gemeten: bij de Turkse fragmenten ontbreekt een betrouwbare uitgeschreven tekst. Ook betekent een laag aantal te controleren regels niet dat het transcript klopt: in de testgehoren zitten ongeveer 109 regels per uur met een ernstige fout **en** een vinkje.

**Overspraak in de vergaderingen.** Regels met vinkje die bij iemand staan die toen volgens de handmatige uitschrijving niets zei:

| Vergadering | Hoofdtelefoons | Reversmicrofoons |
|---|---|---|
| ES2004a | 3 van 143 | 25 van 165 |
| IS1008a | 60 van 206 | 162 van 299 |

In de tweede vergadering staat dus veel tekst bij de verkeerde persoon. Het gaat om vier mensen aan één tafel met open microfoons. Hoe dit in een echte gehoorkamer uitpakt, is niet gemeten.

## 5. Tijd en geheugen

De drie gehoren (24 minuten, 3 kanalen) kostten 226 seconden rekentijd op de L4: ruim 6 keer sneller dan de duur van het gehoor. Het GPU-geheugen stond op 14,7 GB, met het live-model en het Arabische model geladen.

## 6. Vastgelegd om te herhalen

- Code `8aac976` (applicatie ongewijzigd), meetscript, alle instellingen en drempels, 153 pakketversies.
- Controlegetallen van beide modellen en van elk audiobestand.
- NVIDIA L4, stuurprogramma 595.112.07, CTranslate2 4.9.0, faster-whisper 1.2.1, float16, beam 7, temperatuur 0.
- Alles in `omgeving.json` per ronde, op het netwerkvolume in `/workspace/nulmeting` en lokaal in `tests/e2e/results/nulmeting-2026-12-20/` (niet in git).
- De cijfers staan ook in git: `docs/reviews/nulmeting-2026-12-20/`.

**Blinde set:** niet gedraaid, niet gelezen en niet gerapporteerd. Het meetscript weigert hem.

## 7. Wat deze meting niet zegt

- **Wie de fout maakte:** computerstem of Whisper. Zie hoofdstuk 1.
- De gehoren hebben computerstemmen en één verloop per gesprek. Echte stemmen, accenten, emotie en door elkaar praten ontbreken.
- De indeling is van één beoordelaar (Claude), die de vinkjes niet per regel te zien kreeg. Omdat bijna alles een vinkje had, was dat wel te raden.
- De schone varianten van de gehoren zijn weggelaten, omdat ze grotendeels dezelfde tekst hebben. De sets met zeer harde ruis en Marokkaans zijn niet per fout ingedeeld.
- Het live-transcript is niet gemeten.
- **Historische configuraties zijn in de applicatie nog niet herleidbaar:** elke Ververs overschrijft de vorige. De oplossing staat in 3.6 van het meetplan.

## 8. Volgende stap: contextexperiment (akkoord, offline)

> Uitgevoerd op 2026-12-20, met vier in plaats van drie varianten: zie [contextexperiment](2026-12-20-contextexperiment.md).

Vraag: hoeveel kwaliteitswinst geeft contextuele en semantische analyse van het bestaande transcript?

| Variant | Wat het model krijgt |
|---|---|
| 1 | Alleen de zin |
| 2 | De zin met de omliggende beurten |
| 3 | Het hele gehoor plus domeinkennis (begrippen, plaatsen, instanties) |

- Alleen de drie open, volledig synthetische gehoren. De blinde set blijft dicht.
- **Spreker en tolk blijven gescheiden:** het model ziet nooit de tekst van de één bij het beoordelen van de ander, ook niet in variant 3.
- **Signaleren en corrigeren apart gemeten:** fouten gevonden, juiste alternatieven voorgesteld, goede tekst ten onrechte gewijzigd, en nieuwe betekenisfouten daardoor.
- **Alle regels gaan mee**, ongeacht de score van Whisper. Apart gemeten: werkt het ook als het herkende woord op zichzelf aannemelijk klinkt?
- **Per afwijking twee losse vragen:** wie maakte de fout (Whisper, computerstem, of niet vast te stellen), en verraadt de context het bedoelde woord? Het tweede kan bij beide oorzaken voorkomen. De waarneming van de opdrachtgever telt hierbij als bron; een tweede, onafhankelijk herkenningsmodel kan aanwijzingen geven, geen bewijs.
- De domeinkennis wordt vooraf opgesteld, zonder de fouten uit deze meting erin te verwerken.
- Het akoestisch toetsen van alternatieven aan de audio wordt alleen conceptueel uitgewerkt.
- Geen wijziging aan applicatie of spraakherkenning, geen automatische correcties. Claude alleen op synthetische tekst; de uiteindelijke oplossing moet volledig on-premises kunnen draaien.
