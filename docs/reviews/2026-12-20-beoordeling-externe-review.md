# Beoordeling externe review: architectuur en ASR-kwaliteit

Datum: 2026-12-20. Branch `feature/tolkcontrole-v1`, commit `a705fa0`. Er is geen programmacode gewijzigd.

## 1. Kern

De review klopt grotendeels. Van de zeven bevindingen zijn er zes bevestigd en één gedeeltelijk. Twee problemen zijn ernstiger dan de review beschrijft, en een paar risico's ontbreken erin.

| # | Bevinding | Oordeel | Prioriteit |
|---|---|---|---|
| 2.1 | Kwaliteitsgegevens gaan verloren | Bevestigd; de scores zijn wel minder waard dan de review suggereert | P1 |
| 2.2 | Onbevestigde tekst in de vertaalvergelijking | Bevestigd; het geldt ook voor conflicten en onderbrekingen | P1 |
| 2.3 | Koppeling bronbeurt en tolkbeurt | Bevestigd, ernstiger | P1 |
| 2.4 | Korte taalwissels | Bevestigd, ernstiger: verzonnen tekst mét vinkje | P1: eerst meten |
| 2.5 | Gemiste spraak niet zichtbaar | Gedeeltelijk bevestigd | P2 |
| 2.6 | Mislukte anti-lek onzichtbaar | Bevestigd | P2 |
| 2.7 | Verouderde AI-resultaten | Bevestigd | P1 (kleine ingreep) |
| N1 | **Nieuw:** sessie verwijderen laat de hoortekst achter | Bevestigd | P1 (kleine ingreep) |
| N2 | **Nieuw:** onderbreking op één kanaal verschuift de tijdlijn | Bevestigd in code en nagebootst | P1 |

**Belangrijkste conclusie.** Het vinkje betekent nu "er is geen technisch alarmsignaal", niet "deze tekst klopt". De controle vangt herhalingen, bekende verzinsels en ruis, maar geen vloeiende tekst met een verkeerd woord. De AI-module krijgt dat onderscheid niet te zien.

**Eigen fout.** De uitslag "13 van de 15 gevonden, 0 onterecht" zegt niets over de koppeling van beurten. Alle testgehoren wisselen strikt af, zonder overlap en zonder onderbreking. Dat had ik er destijds bij moeten zeggen.

### Wat deze beoordeling niet aantoont

- De proeven draaiden op de pc, met het kleine model `small` en beam 2. Ze tonen het gedrag van onze eigen logica, niet de foutkans met `large-v3`.
- Er is geen taalmodel aangeroepen. Of het taalmodel een verkeerde koppeling herstelt of versterkt, is dus niet gemeten.
- De hoorzittingen in de test zijn voorgelezen door computerstemmen. Opnames van echte gehoren met een tolk ontbreken.
- De Turkse fouten heb ik zelf gelezen; een moedertaalspreker heeft ze niet nagekeken.
- `tests/test_live_clock.py` kon lokaal niet draaien (torch ontbreekt). De andere lokale unittests slaagden. De pod-suite is niet gedraaid.
- Het aandeel foute regels dat toch een vinkje krijgt, is nooit per regel vastgelegd. Dat cijfer bestaat dus niet.

## 2. Bevindingen uit de review

### 2.1 Verlies van ASR-kwaliteitsgegevens — bevestigd, P1

**Onderbouwing.** `transcribe_full` (`backend.py:329`) levert per zin logprob, compressie, no-speech, dekking en een ruisvlag. `rebuild_channel_transcript` (`TriviasServer.py:702`) bewaart daarvan alleen tekst, status en tijden. Verloren gaan:
- de scores en de reden van afkeuring;
- de verworpen tekst (`mark_unreliable`, `backend.py:440`, houdt die alleen in het geheugen);
- de vlaggen voor dekking en ruis;
- de gekozen taal per segment en de zekerheid daarvan;
- woordkansen en woordtijden, die `transcribe_full` al niet doorgeeft.

Model, versie, precisie en beam worden wel bewaard, per kanaal in `meta.json`.

**Ontwerphistorie.** Het opslagformaat stamt uit de tijd dat alleen het scherm het las. ADR-001 noemt het gat al ("afgekeurde inhoud alleen in logs", "geen herkomst per segment").

**Reproduceerbaar.** Altijd, bij elke Ververs.

**Impact.** Achteraf is niet vast te stellen waarom een regel onbevestigd is. Drempels zijn niet te ijken zonder alles opnieuw te draaien. 2.2, 2.4 en 2.5 zijn zonder deze gegevens niet goed op te lossen.

**Nuance.** De scores voorspellen fouten matig. Op 618 Turkse woorden (42 fout) vond "woordkans onder 0,7" 19% van de fouten, en "onder 0,9" 57%, waarbij 62% van de gemarkeerde woorden gewoon goed was. Het foute woord "cevap" scoorde 0,99. Opslaan is nodig voor herleidbaarheid en ijking, niet omdat we er een betrouwbaarheidsmeter van kunnen maken.

**Oplossing.** Extra, optionele velden per segment: ruwe signalen, reden, vlaggen, taal met taalkansen, run-id. Ontbreekt een veld in een oud bestand, dan betekent dat "onbekend". Geen percentages op het scherm.
*Alternatief:* een los kwaliteitsbestand per run. Dat houdt het transcript klein, maar kan losraken van de tekst en botst daarmee met ADR-001. Ik raad het af. Woordgegevens kunnen eventueel later volgen; die maken het bestand veel groter.

**Regressierisico.** Laag: alleen toevoegen. Let op de hash bij vaststellen en op wie ruwe velden te zien krijgt.

**Validatie.** Tekst en status vóór en na exact gelijk op alle scenario's; oude sessies openen nog; elke onbevestigde regel heeft een reden.

### 2.2 Onbevestigde tekst in de vertaalvergelijking — bevestigd, P1

**Onderbouwing.** Het eindpunt (`TriviasServer.py:2067`) geeft alleen kanaal, tijden en `effective_text` door. Getest: een afgekeurde regel, de tekst "[geen betrouwbare tekst]" en een segment met een correctieconflict gaan allemaal ongemarkeerd mee. Onderbrekingen gaan helemaal niet mee, dus het model weet niet dat er audio ontbreekt. Het gehoorverslag markeert onbevestigde tekst wel; de AI krijgt dus minder informatie dan de lezer.

**Ontwerphistorie.** Het scherm kreeg de markering op 7 december, de module kwam later. Dit is een omissie, geen afweging.

**Reproduceerbaar.** Altijd zodra er een onbevestigd segment is.

**Impact.** Het model kan een verzinsel als uitspraak vergelijken (onterechte signalering) of tekst missen die er wel was.

| Optie | Oordeel |
|---|---|
| Uitsluiten | Afgeraden: een echte uitspraak verdwijnt, en de vertaling ervan lijkt dan overbodig |
| **Markeren in de vraag** | **Aanbevolen:** door mens bevestigd, automatisch, onbevestigd, conflict, onderbreking |
| Signalering meemarkeren | Aanbevolen, samen met het vorige: "berust op onbevestigde tekst" |
| Opnieuw decoderen met andere instellingen | Alleen als proef; terugvallen op temperatuur is eerder verwijderd wegens wisselende uitkomsten |
| Mens eerst laten controleren | Als vrije keuze, niet als verplichting |

**Regressierisico.** Middel: een andere vraag kan de 13/15 veranderen.

**Validatie.** Dezelfde drie hoorzittingen opnieuw, plus varianten met onbevestigde regels. De blinde hoorzitting blijft dicht tot de slotmeting.

### 2.3 Koppeling bronbeurt en tolkbeurt — bevestigd, ernstiger, P1

**Onderbouwing.** `bouw_beurten` (`tolkcontrole.py:91`) koppelt een tolkbeurt aan de laatste beurt van een ander kanaal. De taal van de tolk wordt afgeleid als het tegendeel van die bron, niet gemeten. `maak_prompt` (`:124`) zet het als feit in de vraag: "vertaalt beurt N".

**Nagebootst met de echte code:**

| Situatie | Uitkomst |
|---|---|
| "Gitmedim." / "Hm." / "Ik ben niet gegaan." | Gekoppeld aan "Hm." én als Turks bestempeld |
| "Ja." midden in een tolkbeurt | Tweede helft wordt "Turks, vertaalt 'Ja.'" |
| Tolk vraagt zelf "Hangi köye?" | Bestempeld als Nederlandse vertaling |
| Twee vragen achter elkaar | Alleen de laatste wordt gekoppeld |
| Tolk vertaalt en vraagt daarna iets in de andere taal | Eén beurt met twee talen |
| Overlap | Taal en bron verkeerd |

**Vangt het taalmodel dit op?** Onbekend. Het ziet het hele gehoor en kan de fout herstellen, maar krijgt haar als feit aangereikt. Eén gevolg kan het sowieso niet herstellen: het audiofragment van de spreker komt uit onze koppeling (`lees_antwoord`, `:149`). Een terechte signalering kan dus het geluid van "Hm." als bewijs tonen. Dat raakt de bewijsketen.

**Ontwerphistorie.** De eenvoudige regel voldeed omdat alle testgehoren (70 tot 156 beurten) strikt afwisselen.

**Oplossing.**
1. Gebruik de taal die de ASR per stuk al meet en splits de tolkbeurt daarop (vereist 2.1).
2. Koppel op richting en tijd. Sta meerdere bronnen toe, geen bron, en "onzeker".
3. Laat de bewering "vertaalt beurt N" weg als de koppeling onzeker is.
4. Laat het model het beurtnummer van de bron noemen, controleer dat nummer en kies daarmee het audiofragment.

*Snelle proef vooraf:* de bewering helemaal weglaten en meten. Mogelijk is dat al genoeg.
*Alternatief:* een apart koppelmodel op betekenis. Nu niet: zwaarder, en nog een bron van fouten. Een uitgebreid koppelmodel met zekerheidspercentages is evenmin nodig; "zeker / onzeker / geen" volstaat.

**Regressierisico.** Middel. Bij strikt afwisselende gehoren moet de uitkomst gelijk blijven.

**Validatie.** Nieuwe scenario's met "hm", onderbreking, wedervraag, dubbele vraag en overlap. Meet de koppeling los van het taalmodel.

### 2.4 Korte taalwissels — bevestigd, ernstiger, P1: eerst meten

**Onderbouwing.** In `language_turns.py:15-19` kost een taalwissel zonder pauze 2,0 en telt één stuk audio hooguit 4,0 mee. Heen en terug wisselen kost ook 4,0. Gevolg: **één stuk tussen twee korte pauzes (onder 0,7 s) kan nooit van taal wisselen**, hoe zeker de meting ook is. In de nagebootste berekening gold dat nog bij 20 seconden.

**Proef met geluid** (Turkse zin tussen Nederlandse zinnen op het tolkkanaal, model `small`):

| Pauze | Gesproken | Gemeten kans op Nederlands | Resultaat |
|---|---|---|---|
| 0,45 s | "O zaman ne oldu?" | 0,0 | "O, z'n man, ja, o, do." **met vinkje** |
| 0,45 s | "Gitmemenin sonuçları ne oldu?" | 0,0 | "Lief mij in zo'n schleunen oude." **met vinkje** |
| 1,0 s | "O zaman ne oldu?" | 0,0 | Juist |
| 1,0 s | "Gitmemenin sonuçları ne oldu?" | 0,0 | Juiste taal, klein foutje in de tekst |

De taalmeting was dus goed; onze eigen regel heeft haar overstemd.

**Kansmassa.** `_p_first` (`backend.py:128`) rekent p1/(p1+p2). Bij 0,002 tegen 0,0001 wordt dat 95%, terwijl het model eigenlijk "geen van beide" zegt. Bevestigd. De absolute kans moet als signaal bewaard worden.

**Ontwerphistorie.** Viterbi was een duidelijke verbetering: fout op het tolkkanaal van 27,4 naar 7,9% (Arabisch), 36,3 naar 15,5% (Farsi) en 25,9 naar 7,1% (Turks), met 60 van 60 beurten in de juiste taal. Twijfelachtige korte stukjes hun buren laten volgen was de bedoeling. Dat ook een zeker stuk niet kán wisselen, is een gevolg dat ik niet had onderkend. De testrecepten bevatten geen enkele beurt met aan beide kanten een korte pauze.

**Hoe vaak in de praktijk?** Onbekend. Bij gewoon consecutief tolken zijn de pauzes op het tolkkanaal meestal lang. Het risico zit bij een tolk die snel wisselt of een korte wedervraag stelt.

**Oplossing.** Eerst scenario's maken, dan kiezen uit:
- (a) een lang en zeker stuk meer gewicht geven;
- (b) bij onenigheid tussen meting en buren in beide talen decoderen en vergelijken;
- (c) bij onenigheid alleen als onzeker markeren.

Mijn voorkeur is (a), met (c) als vangnet. Optie (b) kost rekentijd en vergelijkt scores van twee talen die niet onderling geijkt zijn.

**Regressierisico.** Hoog zonder meting: te soepel wisselen brengt de oude fouten terug. Geen waarde aanpassen op basis van deze proef.

**Validatie.** Bestaande 60 beurten blijven 60/60; nieuwe reeks met wissels van 0,5 tot 3 s en pauzes van 0,2 tot 1 s, op `large-v3`.

### 2.5 Ontbrekende spraak en volledigheid — gedeeltelijk bevestigd, P2

**Al geregeld.** Niet-gedekte spraak wordt opnieuw gedecodeerd, afgekeurde tekst blijft zichtbaar, en een heel leeg kanaal met spraak laat Ververs mislukken in plaats van stil door te gaan.

**Niet geregeld:**
- Levert de tweede poging ook niets op, dan staat dat alleen in het log.
- De dekking vergelijkt met zinsgrenzen, niet met woorden. Drie seconden gemiste spraak **binnen** een zin wordt niet gezien.
- Een "nee" van 0,25 s op 0,4 s na andere tekst wordt niet gezien; los of op 0,8 s wel.
- De controle kijkt naar het geluid ná de anti-lek. Ten onrechte gedempte spraak is dus ook hier onzichtbaar.
- faster-whisper kan een blok zelf stil overslaan (no-speech boven 0,9 en lage logprob).

**Oplossing.** Het voorstel "[Spraak gedetecteerd – geen betrouwbare transcriptie beschikbaar]" is zinvol, maar eerst als opgeslagen gegeven. Daarna op ruis- en stilteopnames tellen hoeveel markeringen ontstaan en pas dan beslissen over het scherm. Eerdere pogingen om meer te dekken leverden extra verzinsels op. *Alternatief:* alleen een teller per sessie. Dekking op woordniveau is een aparte vervolgstap, omdat woordtijden van Whisper onnauwkeurig zijn.

**Regressierisico.** Laag bij opslaan, middel bij tonen (te veel meldingen worden genegeerd).

**Validatie.** Gemiste spraak per uur, en valse markeringen per uur op ruis.

### 2.6 Anti-lek — bevestigd, P2

**Onderbouwing.** Bij een fout in `leak_masks` gaat `_run_refresh_inner` (`TriviasServer.py:1478-1490`) verder zonder filter. In de herkomst staat dan 0,0% onderdrukt, precies hetzelfde als "niets te onderdrukken". Ook een kanaal dat niet kon worden uitgelijnd of te hard lekt (boven -7 dB) staat alleen in het log. De interface toont niets.

**Ontwerphistorie.** Doorgaan zonder filter is een bewuste en juiste keuze: liever dubbele tekst dan verwijderde spraak. Alleen de zichtbaarheid ontbreekt.

**Reproduceerbaar.** Vaststaand in de code; hoe vaak het voorkomt is niet gemeten.

**Hoeveel echte spraak verdwijnt?** Op echte AMI-opnames werd 1,6% van de eigen woorden gedempt bij dasspeldmicrofoons en 0,1% bij headsets. Geen enkel woord was op alle kanalen weg. Regels van een ander met vinkje daalden van 188 naar 28. Voor de eigen opstelling is dit niet gemeten.

**Impact.** Zonder filter kan de vraag van de medewerker op het kanaal van de vreemdeling staan: een verkeerde spreker.

**Oplossing.** Status per kanaal: TOEGEPAST, DEELS, NIET_INGEGREPEN (met reden), MISLUKT, NIET_VAN_TOEPASSING. Alleen bij DEELS, NIET_INGEGREPEN en MISLUKT een korte melding. DEELS en NIET_INGEGREPEN ontbreken in het voorstel van de review, maar zijn nodig. *Alternatief:* Ververs laten mislukken. Afgeraden: dan is er geen transcript.

**Regressierisico.** Laag. **Validatie.** Een fout afdwingen, twee kanalen zonder overeenkomst en een gewone opname; het transcript blijft gelijk.

### 2.7 Geldigheid van eerdere AI-resultaten — bevestigd, P1

**Onderbouwing.** Na een correctie bleef de status in de test gewoon "klaar". De opgeslagen hash week wel af, maar wordt nergens vergeleken (`tolkcontrole.py:313, 333`).

| Gebeurtenis | Nu |
|---|---|
| Correctie | Oud resultaat blijft als geldig staan |
| Nieuwe Ververs of hervatte opname | Idem |
| Heropenen na vaststellen | Op zichzelf geen tekstwijziging; pas een correctie daarna maakt het oud |
| Gewijzigde taal | Niet herkend |
| Correctie of vaststellen tijdens een lopende vergelijking | Niet geblokkeerd; resultaat is meteen oud |

Ook verdwijnt een signalering stil van het scherm als haar beurt niet meer bestaat (`plaatsSignaleringen`, `app.js:3661`), terwijl de teller haar blijft tellen.

**Oplossing.** Bereken bij het ophalen de vraag opnieuw en vergelijk de hash. Afwijkend betekent VEROUDERD. Dat werkt ook voor bestaande runs met dezelfde promptversie. Oude resultaten blijven staan als historie, met een knop om opnieuw te vergelijken; nooit automatisch. Niet-plaatsbare signaleringen apart tonen. *Alternatief:* bij elke gebeurtenis een vlag zetten. Minder goed, want één vergeten gebeurtenis geeft een stille fout. Beter op termijn is een eigen hash over de tekst, want de huidige omvat ook de vraagstelling: een nieuwe promptversie lijkt nu op een tekstwijziging.

**Regressierisico.** Laag. **Validatie.** Een test per rij uit de tabel, plus "niets gewijzigd blijft geldig".

## 3. ASR-keten

### 3.1 Per onderdeel

| Onderdeel | Oordeel |
|---|---|
| Opname en resampling | Goed. Geen automatische volumeregeling of ruisfilter van de browser. Test: afwijking hooguit 4,5 ms na 5 minuten |
| Spraakdetectie | Goed na de herziening: weggevallen woorden 140 → 68, gemiste uitingen 9 → 3. Prijs: meer onbevestigde regels (67 → 88) en extra woorden (143 → 181) |
| Contextverlies tussen vensters | Reëel, maar bewust: `condition_on_previous_text=False` voorkomt dat een fout zich voortplant. Behouden |
| Beam en temperatuur | Beam 7 en temperatuur 0 geven herhaalbare uitkomsten. Behouden |
| Precisie | float16; int8 liet uitingen vallen. Behouden |
| Hallucinaties | Vaste zinnenlijst en ruisregel werken: verzonnen regels met vinkje 22 → 1. Vloeiende verzinsels passeren (zie 2.4) |
| Taalafhankelijke drempels | Alle talen delen dezelfde drempels. Er zijn geen gegevens om dat te onderbouwen of te wijzigen. Niet aanpassen zonder ijking |
| Korte antwoorden | Kwetsbaar: 'nee' direct na andere tekst wordt niet gecontroleerd |
| Code-switching | Alleen het tolkkanaal kan wisselen, tussen twee talen. Een vreemdeling die "ja" of "nee" in het Nederlands zegt, wordt in de eigen taal gedecodeerd. Niet gemeten |
| Model per kanaal | Een Marokkaanse of Algerijnse vreemdeling krijgt het dialectmodel; de **tolk** die hetzelfde spreekt niet (`core.py:277`) |
| Veel lawaai | Bij ruis even hard als de spraak was bijna de helft van de woorden fout, terwijl 51 van 55 regels een vinkje kregen |

### 3.2 Tekstfouten in drie testgehoren (`large-v3`, computerstemmen)

| Kanaal | Woordfout |
|---|---|
| Medewerker, Nederlands | 3,0% |
| Tolk, Nederlands | 3,5% |
| Tolk, Turks | 12,9% |
| Vreemdeling, Turks | 17,4% (te hoog: deels notatie, zoals uitgeschreven jaartallen tegenover "1983") |

- **Betekenis:** naar eigen lezing heeft ongeveer 25 van 118 Turkse en 5 van 118 Nederlandse beurten een fout die de betekenis verandert. Voorbeelden: terk → takip (verlaten → volgen), geri → ileri (terug → vooruit), korktum → korktun (ik → jij was bang), bang → boon.
- **Ontkenningen:** de automatische telling vond 1 gewijzigde van 57, maar mist er zeker: "gitmedim" werd elders "yitmedin".
- **Getallen:** 14 beurten met cijfers, geen echte fout.
- **Namen:** zwakste punt. 28 van 114 afwijkend, deels alleen spelling. Echt fout: Van Dijk → Andişk, ByLock → "bir yozg", Eskişehir → "Esquise heer".

### 3.3 Per taal

| Taal | Stand |
|---|---|
| Nederlands | Goed op schone spraak. Dialect, accent en emotie niet gemeten |
| Turks | 6,2–6,3% op voorgelezen tekst, 10,7% parlement, 12,0% media. Betekenisfouten in gewone zinnen blijven voorkomen |
| Arabisch, dialecten | Woordfout 44% (Jordanië), 45% (Palestina), 57% (Jemen), 64% (Marokko, dialectmodel), 74% (Algerije, dialectmodel). Slechts 20 zinnen per dialect. **Niet letterlijk citeerbaar** |
| Somalisch | Niet ondersteund; de server weigert het. Getest: 92% fout, beste alternatief 60%, op 10 zinnen |

### 3.4 Modelgrens of eigen verlies

| Grens van het model | Verlies door onze eigen code |
|---|---|
| Verkeerd maar vloeiend woord | Korte taalwissel overstemd (2.4) |
| Namen en plaatsen | Reden, score en taal weggegooid (2.1) |
| Arabische dialecten | Dialecttolk krijgt het standaardmodel |
| Hard lawaai | Gemiste spraak binnen een zin niet gezien (2.5) |
| Scores die fouten slecht voorspellen | Koppeling van beurten (2.3) en tijdlijn na onderbreking (N2) |

### 3.5 Wat de review heeft gemist

1. **N1. Verwijderen is niet volledig (P1).** `delete_session` (`TriviasServer.py:992`) zoekt op `session_<id>_*` en enkele losse bestanden. `session_<id>.tolkcontrole.jsonl` valt daarbuiten. Daarin staat de volledige vraag aan het taalmodel, dus de tekst van het hele gehoor. De gebruiker krijgt "permanent verwijderd". Nagegaan met de bestandsnamen; het bestand blijft staan. Bestaande achterblijvers moeten apart worden opgezocht.
2. **N2. Onderbreking op één kanaal (P1).** Ontbrekende audio wordt bewust niet opgevuld; opvullen zou geluid verzinnen. Maar daardoor loopt dat kanaal daarna voor op de andere. Sorteren gebeurt op kanaaltijd (`_load_merged_transcript`, `:1065`). Bij een nagebootst gat van 30 s kwamen antwoorden vóór de vragen. Boven 5 s (`MAX_LAG_S`) kan de anti-lek ook niet meer uitlijnen. Oplossing: WAV ongemoeid laten, maar per onderbreking een tijdverschuiving vastleggen en die gebruiken voor volgorde, koppeling en uitlijning. Het audiofragment blijft op de oorspronkelijke kanaaltijd berusten.
3. **Dialecttolk krijgt het standaardmodel** (zie 3.1).
4. **Vaststellen legt de AI-runs niet vast** in het manifest (P2).
5. **Woordfoutpercentage misleidt** bij getallen en zegt weinig over betekenis.

## 4. Architectuur

**Oordeel: de modulaire monoliet behouden.** De losse modules (`corrections.py`, `leak_model.py`, `language_turns.py`, `tolkcontrole.py`) zijn zuiver en los te testen.

| Bestand | Beoordeling |
|---|---|
| `TriviasServer.py` (2675 regels) | Te veel taken: websocket, opslag, Ververs en eindpunten. Bedrijfsregels zitten in eindpunten en zijn daardoor slecht te testen |
| `audio_processor.py` (2526) | Twee functies van circa 400 regels. Riskant om aan te raken; alleen de live-kant |
| `backend.py` (934) | `_decode` combineert zes stappen, maar is samenhangend. Moet meer teruggeven, niet opgeknipt |
| `app.js` (3751) | Groot, zonder tests voor het scherm. Splitsen mag bij gelegenheid |
| `corrections.py` (307) | Goed, behouden |
| `tolkcontrole.py` (354) | Goede omvang; koppeling los van de vraagtekst zetten |

- **Scheiding audio, machinetekst, correctie, AI:** in opzet goed. Het lekt op één plek: `effective_text` levert kale tekst, en daarna weet niemand meer waar die vandaan komt.
- **Centrale Transcript Quality Service:** nu niet. Er is één plek die beoordeelt (`evaluate_batch_segment`) en die wordt al gedeeld. Een dienst eromheen voegt niets toe.
- **Uniform transcriptmodel:** ja, maar klein: één functie die een segment opbouwt en één die het leest, met status, reden, taal en herkomst. Scherm, verslag en AI lezen daar hetzelfde uit.
- **Stabiele sleutels:** `refresh_<start_ms>` verandert mee met de segmentgrens. Een vast `event_id` is nodig volgens ADR-001.
- **Geen grote verbouwing.** Alleen verplaatsen wat een verbetering toch al raakt: Ververs naar een eigen module zodra 2.1 en 2.6 worden gebouwd.

## 5. Metingen en regressietests

Nu aanwezig: woord- en tekenfout, gemiste en verzonnen segmenten, terugval op live, tijdstempels.

| Maat | Meetbaar met huidige gegevens? | Advies |
|---|---|---|
| **Onterecht geaccepteerd** (fout met vinkje) | Ja, na 2.1 | **Belangrijkste ontbrekende maat** |
| Onterecht afgekeurd (goed zonder vinkje) | Ja, na 2.1 | Altijd samen met de vorige rapporteren |
| Weglatingen | Ja | Apart van de totale woordfout |
| Ontkenningen | Deels | Per taal een nagekeken lijst; Turks zit in het werkwoord |
| Namen, getallen, datums | Ja | Getallen eerst gelijk schrijven |
| Spraakdekking | Ja | Gemiste seconden per uur |
| Verzinsels | Ja | Per uur ruis of stilte |
| Juiste spreker | Ja, met AMI | Regels op het verkeerde kanaal |
| Taalherkenning | Ja | Inclusief korte wissels (2.4) |
| Koppeling van beurten | Nee | Nieuwe scenario's nodig |

**Hoeveel foute regels worden nu geaccepteerd?** Onbekend. Aanwijzingen: in hard lawaai 51 van 55 regels met vinkje bij bijna de helft foute woorden. In de testgehoren circa 30 van 236 beurten met een betekenisfout, waarvoor de controle geen mechanisme heeft. Dat wijst op een aanzienlijk aandeel in het Turks, maar is geen meting.

**Ontbrekende gegevens, op volgorde van belang:**
1. Echte of nagespeelde gehoren met een echte tolk.
2. Turks en Arabisch, nagekeken door moedertaalsprekers.
3. Meer dan 20 zinnen per Arabisch dialect.
4. Opnames met de beoogde microfoonopstelling.

## 6. Verbeterplan

| Stap | Maatregel | Winst | Complexiteit | Risico |
|---|---|---|---|---|
| 1 | Tolkcontrolebestand mee verwijderen (N1) | Hoog (privacy) | Klein | Laag |
| 1 | VEROUDERD tonen, verdwenen signaleringen zichtbaar (2.7) | Hoog | Klein | Laag |
| 2 | Kwaliteitsgegevens per segment bewaren (2.1), met opslag van dekkingsgaten (2.5) en anti-lekstatus (2.6) | Hoog, basis voor de rest | Middel | Laag |
| 2 | Meetlat: onterecht geaccepteerd, taalwissel, koppeling, namen, ontkenning | Hoog | Middel | Geen |
| 3 | Status meegeven aan het taalmodel (2.2) | Hoog | Klein | Middel |
| 3 | Koppeling op gemeten taal en tijd (2.3) | Hoog | Middel | Middel |
| 3 | Tijdverschuiving na onderbreking (N2) | Hoog bij onderbreking | Middel | Middel |
| 4 | Korte taalwissels (2.4), keuze op basis van de meetlat | Mogelijk hoog | Middel | Hoog |
| 4 | Dialectmodel voor de tolk, eerst meten | Middel | Middel | Middel |
| 5 | Markering voor gemiste spraak op het scherm (2.5) | Middel | Klein | Middel |

Nu niet doen: aparte kwaliteitsdienst, drempels per taal, betrouwbaarheidspercentages, tweede ASR-model als scheidsrechter. Dat laatste halveerde de onterechte meldingen (46 → 22 per uur) maar deelt veel fouten met Whisper en kost zwaardere hardware.

## 7. Antwoorden op de centrale vragen

**1. Hoe betrouwbaar is het definitieve transcript als basis voor AI?**
Voor zoeken, navigeren en signaleren bruikbaar, mits elk resultaat naar de audio verwijst. Voor zelfstandige conclusies niet. Nederlands is op schone spraak sterk; in het Turks heeft naar schatting één op de vijf beurten een betekenisfout; Arabisch dialect is niet letterlijk citeerbaar. Een vinkje is geen bewijs van juistheid.

**2. Waar verliezen we aantoonbaar kwaliteit door onze eigen code?**
Korte taalwissels, het weggooien van kwaliteitsgegevens, de koppeling van beurten, de tijdlijn na een onderbreking, en gemiste spraak binnen een zin.

**3. Welke beperkingen komen vooral van de modellen?**
Vloeiende maar verkeerde woorden, namen, Arabische dialecten, hard lawaai, en scores die fouten slecht voorspellen.

**4. Welke drie verbeteringen leveren het meest op?**
1. Kwaliteitsgegevens per segment bewaren, samen met een meetlat voor onterecht geaccepteerde regels.
2. Status en juiste koppeling meegeven aan de vertaalvergelijking.
3. De tijdlijn na een onderbreking en korte taalwissels herstellen, dat laatste pas na meting.

De twee kleine ingrepen uit stap 1 gaan hieraan vooraf: ze verbeteren de ASR niet, maar zijn snel en nodig.

**5. Wat behouden?**
Onaangetaste WAV, volledige herbouw na Stop, één gedeelde beoordeling, herhaalbare decodering, zichtbare onbevestigde tekst, logboeken waarin niets wordt overschreven, versies bij vaststellen, het lekmodel dat bij twijfel niet ingrijpt, en de vergelijking met één vraag over het hele gehoor.

**6. Wat heeft de review gemist?**
De achterblijvende hoortekst na verwijderen, de verschoven tijdlijn na een onderbreking, het ontbrekende dialectmodel voor de tolk, dekking die binnen zinnen blind is, en testgehoren die zo regelmatig zijn dat ze de koppeling nooit op de proef stelden.
