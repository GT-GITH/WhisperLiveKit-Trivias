# Meetplan: contextueel woordherstel volledig on-premises

Datum: 2026-12-20. Status: **akkoord opdrachtgever 2026-12-20**, met de aanvullingen in hoofdstuk 10. Die gaan voor waar ze afwijken. Vastgelegd vóór de eerste lokale meting.
Vervolg op het [contextexperiment](2026-12-20-contextexperiment.md).

## Samenvatting

1. **Twee varianten laten overeenstemmen werkt als sterk signaal, niet als filter.** Alle 47 gelijke voorstellen waren juist en geen van de 5 onterechte wijzigingen kwam erdoor. Maar wie alleen daarnaar kijkt, mist 8 in plaats van 1 van de 41 ernstige uitingen.
2. **Op één L4 past een taalmodel niet naast een lopend gehoor.** Onze eigen meting: de applicatie gebruikt daar tot 16,8 van de 24 GB. De kleinste serieuze kandidaat met voldoende kwaliteit vraagt ongeveer 17 GB. Op een L4 kan het dus alleen na afloop, of op een tweede kaart. Op een L40S (48 GB) past het wel ernaast.
3. **Shortlist:** Gemma 4 26B-A4B en Qwen3.8 27B (L4), Gemma 4 31B (L40S), met Gemma 4 12B als lichte ondergrens. Alle vier Apache 2.0.
4. **Akoestische toets:** het bestaande Whisper kan een voorstel wel weerleggen, maar nauwelijks onafhankelijk bevestigen. Daarvoor is een tweede model nodig.
5. **Geschatte kosten: $8 tot $11**, met een plafond van $20.

## 1. Aanvullende analyse: zin en omgeving gecombineerd

Script: `tests/e2e/context_combinatie.py`. Cijfers: `nulmeting-2026-12-20/contextcombinatie-cijfers.json`. Twee voorstellen gelden als gelijk als ze dezelfde tekst opleveren.

**Overlap op de 236 uitingen:** zin deed 56 voorstellen, omgeving 60. Daarvan zijn er **47 gelijk, en alle 47 juist**. Over betekenis of iets kritieks gaan er 35, ook alle 35 juist.

Alleen meldingen over betekenis of iets kritieks:

| Regel | Na te kijken uitingen | Per 100 | Per uur | Ernstig in beeld (41) | Buiten beeld | Voorstellen juist | Controleset onterecht (40) |
|---|---|---|---|---|---|---|---|
| Alleen zin | 40 | 17 | 99 | 36 | 5 | 35 van 41 | 0 |
| **Omgeving (nu)** | 41 | 17 | 102 | **40** | **1** | 42 van 42 | 5 |
| Gelijk in beide | 33 | 14 | 82 | 33 | 8 | 35 van 35 | 0 |
| Omgeving met "hoog" | 26 | 11 | 64 | 26 | 15 | 27 van 27 | 0 |
| Gelijk én "hoog" | 23 | 10 | 57 | 23 | 18 | 24 van 24 | 0 |
| **Gelijk óf "hoog"** | 36 | 15 | 89 | 36 | 5 | 38 van 38 | 0 |

- **De vijf onterechte wijzigingen** (waaronder "geen paspoort" → "een paspoort") worden door elke combinatieregel alle vijf voorkomen. De variant zin deed op de controleset geen enkel voorstel.
- **Als filter levert het weinig op.** Van omgeving naar "gelijk óf hoog" scheelt 5 uitingen nakijken, maar kost 4 extra gemiste ernstige fouten. Onder meer "celp" → "cevap" en "ByLock" → "Biloc" vallen dan weg: juist fouten die alleen context aan het licht brengt.
- **Advies: als volgorde gebruiken.** De medewerker ziet alle 41, met de 36 sterke bovenaan. De overige krijgen het label "zwak vermoeden". De onterechte wijzigingen vallen allemaal in die zwakke groep.

**Voorbehoud.** Deze regels zijn bedacht nadat de uitkomsten bekend waren, op dezelfde gegevens. Beide varianten komen bovendien van hetzelfde model, dus ze zijn niet onafhankelijk. In het vervolg liggen de regels vooraf vast en moeten ze bij een ander model standhouden. "Hoog" is een eigen inschatting van het model, geen gekalibreerde kans, en kan per model iets anders betekenen.

## 2. Keuze van lokale taalmodellen

Licentie, versie en bestandsgrootte komen van de officiële Hugging Face-pagina's op 2026-12-20. Geheugen en snelheid zijn **schattingen**; die meten we.

### Shortlist

| Model | Versie (commit) | Licentie | Bestand | L4 (24 GB) | L40S (48 GB) | Rol |
|---|---|---|---|---|---|---|
| **Gemma 4 26B-A4B**, 4-bit QAT | `cyankiwi/…-qat-AWQ-INT4` (76373001) | Apache 2.0 | 17,2 GB | ja, alleen zonder ASR | ja, naast ASR | Eerste keus: klein actief deel, dus snel |
| **Qwen3.8 27B**, 4-bit | `RedHatAI/Qwen3.8-27B-INT4` (23af0959) | Apache 2.0 | 18,6 GB | krap, zonder ASR | ja, naast ASR | Andere modelfamilie, trager |
| **Gemma 4 31B**, 4-bit QAT | `google/…-qat-w4a16-ct` (52f3f65b) | Apache 2.0 | 23,3 GB | nee | ja, krap naast ASR | Hoogste kwaliteit van Gemma 4 |
| **Gemma 4 12B**, 4-bit QAT | `google/…-qat-w4a16-ct` (1d2c2d7f) | Apache 2.0 | 10,3 GB | ja; naast een lopend gehoor niet | ja | Ondergrens: hoe klein kan het? |

De eerste twee 4-bit-versies zijn door derden gemaakt; de andere twee komen van Google zelf. Van Gemma 4 26B bestaat ook een officiële 4-bit-versie van Google in een ander formaat (GGUF, 15,6 GB). Wijkt de versie van derden af, dan is dat de controle.

### Talen

| | Nederlands | Turks | Arabisch | Farsi | Somalisch |
|---|---|---|---|---|---|
| Gemma 4 | ja* | ja* | ja* | ja* | niet bevestigd |
| Qwen3.8 | ja* | ja* | ja* | ja* | niet bevestigd |

\* Verwachting. De modelkaarten noemen deze talen **niet** bij naam: Gemma 4 vermeldt 35+ ondersteunde talen en 140+ in de voortraining, Qwen3.8 noemt geen lijst. Over Arabische dialecten vond ik geen toezegging. Dit is dus iets om te meten, niet om aan te nemen.

Wat er openbaar over kwaliteit te vinden is:
- **Nederlands:** een blog die de EuroEval-ranglijst van september 2026 overneemt, zet Qwen3.6 27B op 3 en Gemma 4 31B op 4. Qwen3.8 staat er niet in. Niet bij EuroEval zelf gecontroleerd.
- **Turks:** geen actuele vergelijking met deze modellen gevonden.
- **Onze taak** (verkeerd verstane woorden herstellen) staat op geen enkele ranglijst. Onze eigen meting telt.

Arabisch, Farsi en Somalisch vallen buiten dit experiment: er is geen gehoormateriaal met vastgestelde tekst. Somalisch wordt in het product niet ondersteund.

### Afgevallen

| Model | Reden |
|---|---|
| Aya, Tiny Aya, North Translate (Cohere) | Sterke talenlijst, maar licentie verbiedt commercieel gebruik |
| Qwen4 35B-A3B (3 december 2026) | Apache 2.0, maar feitelijk 57 miljard parameters door een extra tabel. 4-bit is 34 tot 47 GB: past niet op een L4 en niet naast ASR op een L40S. Reserve |
| Mistral Small 4 (119B) | 121 GB; te groot. Turks staat wel in de talenlijst |
| Ministral 3 14B, Granite 4.2 30B | Turks staat niet in de talenlijst |
| EuroLLM 22B | Nederlands, Turks en Arabisch, Apache 2.0, maar geen Farsi of Somalisch. Reserve |
| Qwen3 8B, 14B, 30B (2025) | Eerder door ons gemeten op een verwante taak en te zwak: 30 of meer valse meldingen op foutloze gehoren |

Die laatste regel is een waarschuwing: kleine modellen vielen eerder door op precisie, niet op vinden. De nieuwe generatie kan beter zijn, maar dat is niet vanzelfsprekend.

### Quantization

Onderzoek laat zien dat 4-bit bij grote modellen en veelgebruikte talen meestal weinig schaadt, maar bij kleinere talen duidelijk meer ([55 talen, vertaling](https://arxiv.org/abs/2508.20893)), en dat automatische maten die schade onderschatten ([meertalige studie](https://arxiv.org/html/2407.03211v1)). Over Turks of Nederlands met deze modellen vond ik niets.

Daarom meten we het: Qwen3.8 27B en Gemma 4 26B elk ook in 8-bit op de L40S (30,9 en 28,6 GB). Zelfde model, zelfde vragen; het verschil is het effect van 4-bit.

### Geheugen: wat past naast de applicatie?

| | Applicatie (gemeten piek) | + Gemma 4 26B | + Qwen3.8 27B | + Gemma 4 31B |
|---|---|---|---|---|
| Geschat totaal | 16,8 GB | ~37 GB | ~38 GB | ~43 GB |
| L4 (24 GB) | past | nee | nee | nee |
| L40S (48 GB) | past | past | past | krap |

Gerekend met ongeveer 3 GB werkruimte voor het taalmodel. Op een L4 blijven twee routes over: het taalmodel pas laden na Stop, nadat het spraakmodel vrijgegeven is, of een tweede kaart.

## 3. Vergelijkbaarheid en herhaalbaarheid

- **Materiaal:** dezelfde 236 uitingen en 40 controle-uitingen, uit dezelfde bestanden (hash vastgelegd). De blinde testset blijft dicht.
- **Opdracht:** woordelijk dezelfde systeemtekst en dezelfde opbouw van de vraag. Alleen het technische berichtformaat verschilt per model.
- **Varianten:** omgeving is de hoofdmaat. Zin loopt mee voor de combinatieregels. Volledig gesprek en domeinkennis vallen weg.
- **Nadenken aan en uit** worden apart gemeten. Bij eerdere metingen maakte dat veel uit. Claude draaide op niveau "medium".
- **Antwoordvorm:** vrij antwoord met JSON aan het eind, niet afgedwongen. Afdwingen gaf eerder stil verlies van meldingen. Een onleesbaar of afgekapt antwoord telt als **mislukt**, nooit als "geen melding".
- **Herhaalbaarheid:** de finalisten draaien drie keer met verschillende startwaarden, met de door de maker aanbevolen instellingen. Gerapporteerd worden het slechtste en het gemiddelde resultaat, en het aandeel uitingen met steeds dezelfde uitkomst.
- **Claude:** is één keer gemeten, dus de spreiding is onbekend. Voor een eerlijke vergelijking zijn twee extra rondes omgeving nodig (552 vragen, ongeveer $5 aan API-waarde binnen je abonnement). Dit is een keuze voor jou.
- **Vastleggen per ronde:** modelnaam, commit en hash, 4- of 8-bit-methode, vLLM-versie, alle instellingen, startwaarde, kaart, driver, CUDA, hash van opdracht en invoer, ruwe antwoorden. Een nieuwe ronde overschrijft nooit een oude.
- **Beoordeling:** dezelfde telregels. Nieuwe voorstellen deel ik in zonder te zien van welk model ze komen.

**Beperking.** Met 41 ernstige uitingen is een verschil van een paar uitingen niet te onderscheiden van toeval. En wie zes instellingen probeert op dezelfde 41, vindt altijd een gelukkige winnaar. De uiteindelijke keuze moet daarom later één keer op de blinde set bevestigd worden, na jouw aparte akkoord.

## 4. Akoestische verificatie (afzonderlijk experiment)

**Vraag:** steunt de opname de herkende tekst, het voorstel, of geen van beide?

### Wat we al weten

In de meting van 12 december rekende Whisper per beurt uit hoe goed een alternatief bij de audio paste. Grote verschillen (hele zinnen) scheidde het feilloos, maar een verschil van één woord viel samen met gewone herkenningsfouten. De toen vastgelegde eis werd niet gehaald. Onze voorstellen zijn vrijwel altijd één woord. Het uitgangspunt is dus voorzichtig.

### Kan het bestaande spraakmodel dit?

Technisch wel. De gebruikte bibliotheek (CTranslate2) kan een opgegeven tekst tegen de audio leggen en geeft per woorddeel een kans terug, met het model dat al geladen is.

Beperkingen:
1. **Het oordeelt over zijn eigen werk.** Het koos de herkende tekst al als beste. Het voorstel zal dus zelden winnen. Bruikbaar is vooral: "voorstel past bijna even goed" tegenover "voorstel past helemaal niet".
2. **Het raadt ook met taal.** Whisper geeft gangbare woorden een hogere kans, los van de klank. Daarom trekken we de score af die dezelfde tekst krijgt op ruis.
3. **Het deelt zijn blinde vlekken.** Wat het structureel verkeerd hoort, hoort het bij de controle weer verkeerd.

### Meerwaarde van een tweede model

| Model | Licentie | Talen | Geheugen | Rol |
|---|---|---|---|---|
| **Omnilingual ASR CTC 1B v2** (Meta) | Apache 2.0 | Nederlands, Turks, Farsi, Marokkaans en Algerijns Arabisch, Koerdisch, Somalisch in de taallijst | ~3 GB (opgave maker) | Eerste keus: leunt door zijn opbouw meer op klank dan op taal |
| **Qwen3-ASR 1.7B** | Apache 2.0 | Nederlands, Turks, Farsi, Arabisch | 4,1 GB bestand | Tweede stem; gebruikt wel taalkennis |

Cohere Transcribe 2.0 valt af omdat Turks ontbreekt.

### Beslisregel

Per model het scoreverschil tussen voorstel en herkende tekst, met twee grenzen:

| Whisper | Onafhankelijk model | Uitkomst |
|---|---|---|
| niet duidelijk tegen het voorstel | duidelijk vóór het voorstel | Audio steunt het voorstel |
| duidelijk voor de herkende tekst | duidelijk voor de herkende tekst | Audio steunt de herkende tekst |
| al het andere | | Onbeslist |

Onbeslist is de standaard. De medewerker krijgt altijd het fragment te horen. De uitkomst verandert nooit de tekst.

### Materiaal

| Groep | Aantal | Juiste uitkomst |
|---|---|---|
| Voorstellen van omgeving op de gehoren | 60 | Meestal het voorstel |
| Controle-uitingen, nog in te spreken met dezelfde computerstemmen | 40 | Herkende tekst |
| Paren die één klank of woord verschillen: geen/een, wel/niet, namen, getallen, Turkse persoonsvormen | 60, elk in beide richtingen | Afwisselend |

De grenzen stel ik vast op de ene helft en toets ik op de andere.

**Een lastig punt:** waar de computerstem het woord zelf verkeerd uitspreekt ("Yitmedin"), hóórt de audio de herkende tekst te steunen, ook al was het script anders. Ik heb geen betrouwbare bron voor wat er werkelijk klinkt. Voor hooguit 15 Turkse fragmenten waar de modellen het oneens zijn, zou jouw oor beslissend zijn. Dat kost je ongeveer tien minuten en is niet verplicht.

### Belasting

Schatting op een L4: minder dan een seconde rekentijd per voorstel, dus onder de twee minuten per uur gehoor. Extra geheugen: niets voor Whisper, ongeveer 3 GB voor het tweede model. Naast de applicatie op een L4 (16,8 GB) zou dat wél passen.

## 5. Wat er gerapporteerd wordt

Per model, per taal, per kanaal, en voor 4- en 8-bit; steeds naast Claude:

- ernstige uitingen hersteld, resterend, en nieuw geïntroduceerde betekenisfouten;
- onterechte wijzigingen op de controleset, apart voor onverwacht en tegenstrijdig;
- precisie per categorie (spelling, grammatica, betekenis, kritiek) en detectiegraad;
- resultaat bij alleen "hoog", bij gelijke voorstellen, en bij de combinatie;
- te beoordelen voorstellen en uitingen per uur **en per 100 uitingen** (de testgehoren hebben geen pauzes, dus per 100 is eerlijker);
- ernstige uitingen die buiten de menselijke controle blijven, met de voorbeelden erbij;
- mislukte antwoorden, herhaalbaarheid;
- rekentijd, piek GPU-geheugen en kosten per uur gehoor.

## 6. Acceptatiecriteria (voorstel, vooraf vast te stellen)

Gemeten op omgeving, betekenis en kritiek, in de **slechtste** van drie rondes:

| Criterium | Eis | Claude |
|---|---|---|
| Ernstige uitingen in beeld | minstens 37 van 41 | 40 |
| Nieuwe betekenisfouten in de gehoren | hoogstens 1 | 0 |
| Juiste voorstellen | minstens 90% | 42 van 42 |
| Onterechte wijzigingen controleset | hoogstens 5 van 40 | 5 |
| Na te kijken | hoogstens 25 per 100 uitingen | 17 |
| Mislukte antwoorden | hoogstens 1% | 0% |
| Zelfde uitkomst in drie rondes | minstens 95% van de uitingen | onbekend |
| Rekentijd | hoogstens 10 minuten per uur gehoor | n.v.t. |
| Geheugen | past op de doelkaart met 10% ruimte over | n.v.t. |

Akoestische toets, op de achtergehouden helft:

| Criterium | Eis |
|---|---|
| "Audio steunt het voorstel" bij een onterecht voorstel | hoogstens 2% |
| Onterechte voorstellen herkend als "steunt herkende tekst" | minstens 70% |
| Onbeslist | hoogstens 40% |

**Haalt geen model de eis,** dan is de conclusie dat dit op deze hardware nog niet kan. Ik stel de eisen achteraf niet bij.

## 7. Uitvoering en kosten

| Stap | Wat | Kaart | Duur | Kosten |
|---|---|---|---|---|
| 0 | Opzet en 10 proefvragen per model: leesbaar antwoord, past het, hoe snel | L4 | ~1 u | ~$0,70 |
| 1a | Gemma 4 26B, Qwen3.8 27B en Gemma 4 12B, 4-bit, één ronde met en zonder nadenken | L4 | 3 tot 4 u | $2,10 tot $2,80 |
| 1b | Gemma 4 31B 4-bit; Gemma 4 26B en Qwen3.8 27B in 8-bit | L40S | ~2,5 u | ~$2,70 |
| 2 | Twee finalisten, nog twee rondes | L4 of L40S | 1 tot 2 u | $0,70 tot $2,20 |
| 3 | Akoestische toets | L4 | 2 tot 3 u | $1,40 tot $2,10 |
| | **Totaal** | | **~10 tot 12 u** | **~$8 tot $11** |

Prijzen RunPod 2026-12-20: L4 $0,69, L40S $1,09 per uur. De duur is geschat; stap 0 geeft de eerste echte snelheid en daarna pas ik de schatting aan. Per model komt het neer op ongeveer $0,70 tot $1,30.

**Stopregels**
- Plafond $20. Bij $12 meld ik me eerst.
- Meldt een model in ronde 1 meer dan 40 per 100 uitingen, of vindt het minder dan 30 van de 41, dan gaat het niet door.
- Haalt niets in stap 1 de ondergrens, dan vervalt stap 2.
- De pod stopt na elke stap. Alleen verzonnen gehoren gaan naar de pod.

**Beschikbaarheid:** L4 is op dit moment gemiddeld beschikbaar, L40S laag.

## 8. Architectuur: wat dit vastlegt

| Uitgangspunt | Uitwerking |
|---|---|
| Audio is leidend | Elk voorstel verwijst naar kanaal, tijd en fragment. Bij twijfel beslist luisteren |
| Machinetranscriptie blijft | Een voorstel is een aparte, toevoegende laag; de herkende tekst wordt niet overschreven |
| Geen automatische correctie | Er komt geen instelling om voorstellen automatisch over te nemen |
| Spreker en tolk onafhankelijk | Het model krijgt alleen beurten van hetzelfde kanaal. Wat de ander zei, komt niet in de vraag |
| On-premises | Open gewichten, lokaal draaiend, geen netwerk nodig |
| Niet afhankelijk van één model | Aanroep via de bestaande OpenAI-compatibele koppeling. Model, versie en instellingen worden per voorstel bewaard |
| Bestaande werking behouden | Pas na een geslaagde meting komt er een apart ontwerp. Dit plan wijzigt niets aan de applicatie |

Een aandachtspunt: de tolk spreekt twee talen op één kanaal. De beurten daarvoor en erna zijn dus deels zijn vertaling van de ander. Dat was in het vorige experiment ook zo en blijft gelijk, maar volledig onafhankelijk van de inhoud van het gesprek is die context niet.

## 9. Besluiten

Modellen, criteria en plafond van $20 akkoord. Twee extra Claude-rondes (omgeving) akkoord. De opdrachtgever beoordeelt zelf hooguit 15 Turkse fragmenten. Combinaties van varianten dienen voor volgorde, niet als filter.

## 10. Aanvullingen van de opdrachtgever

1. **Extra eis: minstens 33 van de 41 ernstige uitingen daadwerkelijk hersteld** (naar betekenis, omgeving, slechtste van drie rondes). Claude: 38.
2. Nederlands en Turks apart.
3. Onterechte wijzigingen apart voor: ontkenning, ja/nee, persoon (wie), naam of plaats, getal of datum. Gemeten op gehoren én controleset.
4. Zin en omgeving gecombineerd, ook per lokaal model. Regels liggen vast: gelijk, "hoog", gelijk én "hoog", gelijk óf "hoog".
5. Eerst de maximaal haalbare kwaliteit op de L40S, in deze volgorde: Gemma 4 31B 4-bit, Qwen3.8 27B 8-bit, Gemma 4 26B 8-bit. Daarna de 4-bit-versies en Gemma 4 12B. De L4 is secundair.
6. Invloed van gelijktijdig draaien op de spraakherkenning: dezelfde opname met en zonder belast taalmodel, zolang het budget het toelaat.
7. Per model vastgelegd: versie, quantization, instellingen, rekentijd, resultaten.
8. Het tweede spraakmodel is een experiment. Het heeft pas meerwaarde als het op de achtergehouden helft meer onterechte voorstellen tegenhoudt dan Whisper alleen, zonder meer juiste voorstellen te verliezen.

De overige eisen blijven gelijk. De blinde testset blijft dicht, er komt geen integratie, de pod stopt na afronding.

## Bronnen

[Gemma 4](https://ai.google.dev/gemma/docs/core/model_card_4) · [Qwen3.8 27B](https://huggingface.co/Qwen/Qwen3.8-27B) · [Qwen4 35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) · [Omnilingual ASR](https://github.com/facebookresearch/omnilingual-asr) · [Qwen3-ASR](https://huggingface.co/Qwen/Qwen3-ASR-1.7B-hf) · [EuroEval via DataNorth](https://datanorth.ai/blog/which-ai-models-are-actually-good-at-dutch) · eigen metingen: `scripts/tolkcontrole/README.md`
