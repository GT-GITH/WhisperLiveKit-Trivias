# Voorstel: automatische contextuele correctie (2026-12-22)

Architectuur- en implementatievoorstel voor de "Aanvulling contextlaag – automatische contextuele correctie".
Er is **niets aan de applicatie veranderd**. Er is geen model aangeroepen en geen pod gestart. Wel zijn de
bestaande antwoorden opnieuw doorgerekend: Gemma 4 31B met nadenken in drie rondes, en Claude in één ronde, telkens
in de varianten "zin" en "omgeving". Daarvoor is `tests/e2e/context_automatisch.py` gebruikt, op dezelfde
referentie en met dezelfde oordelen als fase 0. De tellingen staan in
`docs/reviews/nulmeting-2026-12-20/automatisch-cijfers.json`.

Het voorstel bouwt voort op de contextlaag uit fase 1 en 2 (`2026-12-22-contextcontrole-fase1-2.md`).

## 1. Kern in vijf zinnen

1. De contextlaag krijgt een derde bedrijfsmodus, *automatisch*. Daarin worden voorstellen die aan een vaste,
   geversioneerde regel voldoen (categorie A) direct in de getoonde tekst toegepast. Twijfelgevallen (B) en
   inhoudelijk risicovolle voorstellen (C) blijven aandachtspunten zoals nu.
2. Een automatische correctie is **een afgeleide laag**: het machinetranscript, de technische kwaliteit en de
   menselijke beslissingen blijven ieder apart bestaan. Een automatische correctie wordt nooit als menselijke
   handeling vastgelegd en wint nooit van een menselijke beslissing.
3. Of een voorstel A is, bepaalt **code en geen model**. Daarvoor gelden vijf eisen: de categorie, de
   overeenstemming tussen twee onafhankelijke vragen (zin en omgeving), uitsluiting van risicowoorden en
   tegenstellingen, de omvang van de wijziging en de klankgelijkenis. De eigen zekerheid van het model telt niet
   mee.
4. De herrekening laat zien dat zo'n strenge regel in deze testset **geen enkele fout** maakte, maar **weinig
   oplevert**: 2 tot 3 van de 41 ernstige fouten worden automatisch hersteld, en per gehoor van 24 minuten
   vervallen ongeveer 5 tot 7 aandachtspunten. Een ruimere regel levert meer op, maar maakte in de controleset
   een onwaarschijnlijke uitspraak aannemelijker. Dat is precies wat niet mag.
5. Daarom komt de modus *automatisch* er wel, maar staat hij **uit** totdat een regel per model en taal in fase 3
   is gevalideerd, met strengere criteria en een toets tegen de audio en niet alleen tegen het script.

## 2. Wat de bestaande meetresultaten zeggen

Basis: 236 uitingen uit drie gehoren (0,40 uur), 41 met een ernstige afwijking, plus een controleset van 40
onverwachte of tegenstrijdige uitspraken die juist moeten blijven. De tabel geeft per kandidaatregel de waarden
voor Gemma 31B nadenken, ronde 1 / 2 / 3, en tussen haakjes Claude ronde 1.

| Regel voor automatisch toepassen | Automatisch | Daarvan juist | Nieuwe betekenisfout | Ernstig hersteld (van 41) | Controleset gewijzigd (van 40) | Aandachtspunten over |
|---|---|---|---|---|---|---|
| Niets (huidige stand, alleen advies) | 0 | – | 0 | 0 | 0 | ≈55–60 |
| Volledig automatisch (elk voorstel) | 61 / 59 / 55 (60) | 48 / 46 / 44 (59) | **1 / 1 / 2** (0), allemaal gevoelig | 30 / 27 / 28 (38) | **2 / 3 / 1** (5) | 3 |
| Alleen categorie *betekenis* | 29 / 27 / 23 (22) | 20 / 19 / 18 (21) | 0 | 12 / 10 / 10 (14) | **1 / 1 / 1** (4) | ≈32 |
| *betekenis* + zin = omgeving | 10 / 10 / 11 (17) | 8 / 9 / 9 (17) | 0 | 4 / 4 / 6 (11) | 0 (0) | ≈44–50 |
| + geen risicowoord | 8 / 8 / 9 (15) | 6 / 7 / 7 (15) | 0 | 3 / 3 / 5 (10) | 0 (0) | ≈46–52 |
| **A** + één woord + gelijkenis ≥ 0,5 | **5 / 6 / 7** (10) | 4 / 5 / 5 (10) | 0 | **2 / 2 / 3** (6) | 0 (0) | ≈48–55 |
| A + model zegt "hoog" | 5 / 6 / 6 (9) | 4 / 5 / 5 (9) | 0 | 2 / 2 / 3 (6) | 0 (0) | ≈48–55 |
| A + gelijk in 3 rondes (kost 3 vragen) | 4 / 6 / 6 (6) | 4 / 5 / 5 (6) | 0 | 2 / 2 / 3 (4) | 0 (0) | ≈49–56 |

"Aandachtspunten over" telt uitingen met nog een open contextvoorstel of een technisch aandachtspunt.

Wat daar inhoudelijk achter zit:

- **Volledig automatisch is uitgesloten.** In de controleset zou Gemma ontkenningen omdraaien ("niet
  vastgezeten" → "wel vastgezeten", "meteen gaan" → "niet meteen gaan") en een maand vervangen. Daarmee worden
  tegenstrijdige verklaringen weggewerkt. Alle drie de rondes gaven ook nieuwe, gevoelige betekenisfouten.
- **Alleen de categorie is niet genoeg.** Binnen *betekenis* veranderde Gemma in alle drie de rondes een correct
  herkende maar onwaarschijnlijke uitspraak in een waarschijnlijke ("in een circus gewerkt, voor olifanten
  gezorgd" → "bij een bedrijf gewerkt, met zaken bezig"). Dat is het aannemelijker maken van een
  onwaarschijnlijke uitspraak. Volgens de opdracht is dat blokkerend.
- **De overeenstemming tussen "zin" en "omgeving" haalt dat eruit.** Met die eis werd in de controleset niets meer
  gewijzigd. Dit is de "47 van 47" uit het contextexperiment, maar bij Gemma minder schoon dan bij Claude: van
  de 31 overeenstemmende *betekenis*-voorstellen over drie rondes waren er 26 juist en 5 zonder herstel. Een
  daarvan verandert een correct woord ("hoormedewerker" → "gehoormedewerker"). Dat is geen betekenisfout, maar
  wel een onnodige wijziging van wat er gezegd is.
- **Tegenstellingen ontbreken nog in de regels.** In ronde 3 zou regel A "İleri" → "Geri" (vooruit → terug)
  automatisch hebben toegepast. Volgens het script was dat juist, maar het is een omkering van betekenis. Die
  hoort in C. Er is dus een lijst met tegenstellingen nodig (zie §4).
- **Script en audio lopen uiteen.** Bij de 15 Turkse fragmenten die je zelf hebt beluisterd, zei de computerstem
  in 8 gevallen wat de ASR schreef. Bij volledig automatisch zouden 6 van de toegepaste voorstellen tegen de
  audio ingaan, bij alleen *betekenis* 1, bij regel A 0. Een correctie die met het script klopt, kan dus van de
  opname afwijken. Op deze synthetische set is automatisch herstel daarom niet tegen de audio te valideren.
- **De zekerheid van het model voegt niets toe** ("hoog" schrapt hooguit één juist voorstel) en wordt dus niet
  gebruikt. Stabiliteit over drie rondes voegt nauwelijks iets toe en kost drie vragen. Akoestische
  ondersteuning was al gemeten als niet bruikbaar op deze opnames. Technische ASR-signalen helpen niet: het
  vinkje onderscheidde in de nulmeting niets.
- **Steekproef.** 0 nieuwe betekenisfouten in 18 automatische toepassingen (drie rondes samen; 14 juist, 4 zonder
  herstel) zegt weinig. Pas na ongeveer 60
  toepassingen zonder fout is met redelijke zekerheid te zeggen dat minder dan 1 op de 20 fout gaat.

**Conclusie voor het ontwerp:** een strenge regel A is te verdedigen en veilig in deze set, maar de besparing
is klein. De winst van automatisch herstel hangt dus af van fase 3: daar blijkt of regel A op echte(re)
opnames meer oplevert en of een ruimere regel verantwoord is. Het ontwerp hieronder maakt dat mogelijk zonder
nu iets automatisch te laten gebeuren.

## 3. De drie categorieën

| | Wanneer (regels `auto-regels-1`, deterministisch) | Wat de medewerker ziet |
|---|---|---|
| **A – automatisch** | *Alleen in modus automatisch en alleen voor een gevalideerde combinatie van model, taal en regelversie.* Categorie *betekenis* volgens `context_indeling`; de zin-vraag levert precies dezelfde tekst op; geen risicowoord en geen tegenstelling (§4); één woord vervangen door één woord; klankgelijkenis ≥ 0,5; geen menselijke beslissing op het segment; het segment is geen markering. | Verbeterde tekst in de gewone weergave, zonder icoon of label. Geen aandachtspunt. Inzien en terugdraaien in het detailvenster. |
| **B – voorleggen** | Al het overige met categorie *betekenis* of *naam*, en A-kandidaten zolang de modus niet *automatisch* is of de combinatie niet gevalideerd. | Zoals nu: aandachtspunt met Overnemen, Negeren, Zelf corrigeren. |
| **C – alleen menselijk** | Categorie *kritiek* (ontkenning, persoon, getal of datum, woordvorm, ongevalideerde taal), plus de nieuwe uitsluitingen uit §4. | Zoals nu: "Controleer deze passage", *Mogelijk gezegd*, geen Overnemen. |

Het verschil met nu: categorie B blijft gelijk, categorie C wordt ruimer (§4) en A is nieuw. In de modi *uit*
en *advies* verandert er niets aan wat de medewerker nu ziet. Wel krijgt C in alle modi de extra uitsluitingen.

## 4. Bescherming van de oorspronkelijke verklaring

Wat de opdracht als risicovol noemt, wordt een uitsluiting voor A (dus C) in `context_indeling.py`. De meeste
regels bestaan al:

| Risico | Hoe uitgesloten | Nieuw? |
|---|---|---|
| Ontkenningen, ja/nee | woordlijst ontkenning (bestaat); ja/nee-woorden toevoegen | aanvulling |
| Personen, persoonswisseling | woordlijst persoon + persoonsuitgang (bestaat) | – |
| Namen, plaatsnamen | categorie *naam* (bestaat). **Nooit A**, ook niet als de gelijkenis hoog is | regel |
| Getallen, bedragen, datums, tijdstippen | getal/datum-regel (bestaat); maanden, weekdagen en kloktijden aanvullen | aanvulling |
| Juridisch relevante begrippen | nieuwe woordlijst per taal (vervolging, gevangen, leger, paspoort, …) | **nieuw** |
| Nationaliteit, etniciteit, religie, groepsidentiteit | nieuwe woordlijst per taal | **nieuw** |
| Betekenisdragende vervoegingen en uitgangen | woordvormregel (bestaat) | – |
| Tegenstellingen (vooruit/terug, binnen/buiten, voor/na, eerst/later) | nieuwe lijst met woordparen per taal | **nieuw**, gevonden in §2 |

De lijsten worden net als de ar/fa-lijsten als "voorlopig" gemarkeerd. Een taal zonder gecontroleerde lijsten
kan nooit A zijn. De voorlopige nl/tr-lijsten in `context_automatisch.py` zijn het startpunt.

Daarnaast gelden drie structurele waarborgen. Die gelden niet per woord, maar volgen uit de opzet:

- **Alleen herkenningsfouten.** A vereist één woord vervangen door één woord met klankgelijkenis. Iets
  toevoegen, weglaten, zinnen herschrijven of de stijl gladstrijken kan daardoor nooit automatisch.
- **Geen gladstrijken van inhoud.** Overeenstemming tussen zin en omgeving betekent dat de zin zelf het voorstel
  al draagt. Een voorstel dat alleen ontstaat doordat de omgeving het "aannemelijker" maakt, wordt geen A. Dat
  is precies het circus-voorbeeld uit §2.
- **Nooit naar de tolk toe.** Context komt alleen van dezelfde spreker (zo gebouwd). De vertaling van de tolk
  gaat nooit mee als context, dus een correctie kan niet op de tolk zijn afgestemd. Zie verder §7 voor de
  vertaalvergelijking.

## 5. Architectuur en herleidbaarheid

Vier lagen per segment, elk apart te reconstrueren:

```
audio (WAV)            ── nooit gewijzigd
machinetekst           ── text_final + kwaliteit (Ververs, ongewijzigd)
contextuele correctie  ── afgeleid uit context.jsonl: alleen A, alleen in modus automatisch     (NIEUW)
menselijke beslissing  ── corrections.jsonl: correctie, akkoord, geen spraak, negeren, terugdraaien
effectieve tekst       = mens ?? context-automatisch ?? machine
```

- **Geen nieuw bestand.** De run schrijft al per voorstel de indeling. Daar komen bij: de zin-vraag (variant
  `zin`, apart antwoord en eigen vraagsleutel), `auto_regels_versie`, `auto_gronden` (welke eisen gehaald zijn,
  bijvoorbeeld `{categorie, zin_gelijk, risico: false, woorden: 1, gelijkenis: 0.83}`) en `auto: true|false`. De
  modus en de validatietabel die gebruikt zijn, staan in `run_gestart`.
- **Afgeleid, niet opgeslagen.** De automatisch verbeterde tekst wordt net als de status bij elke GET afgeleid
  (`contextcontrole.annoteer`). Ze geldt alleen zolang het voorstel actueel is, met dezelfde zes toetsen als nu.
  Wordt een voorstel verouderd, dan vervalt de automatische correctie vanzelf en verschijnt weer de
  machinetekst.
- **Nooit menselijk.** Er komt geen correctie-event, geen vinkje en geen `beoordeling` bij. `segment_status`
  krijgt `context_auto: {voorstel_id, herkend, aangepast, run_id, auto_regels_versie, gronden}` en `tekst` wordt
  de effectieve tekst. `beoordeling` blijft `niet_beoordeeld`. Een technisch aandachtspunt blijft gewoon
  bestaan: automatisch herstel sluit geen technisch punt.
- **Terugdraaien** is een menselijke beslissing: in de correctielaag de bestaande gebeurtenis `contextvoorstel`
  met `besluit: teruggedraaid`. Dat betekent: niet toepassen, en ook geen akkoord met de machinetekst. Daarna is
  het segment beschermd, en een volgende run past daar niets meer automatisch toe. Ongedaan maken kan met de
  bestaande undo.
- **Menselijke beslissingen hebben voorrang.** Een segment met een correctie, akkoord, geen spraak of
  terugdraaien wordt niet meer beoordeeld (zoals nu), dus een nieuwe analyse kan het niet overschrijven.
- **Geen tekst die ongemerkt verandert onder de handen van de medewerker.** Automatische correcties worden alleen
  van kracht als de run is afgerond (`run_klaar`), dus niet per beurt tussendoor. De app ververst niet zolang
  er een correctie wordt getypt (bestaat). Zelf corrigeren en Overnemen sturen `expected_text` mee: is de tekst
  intussen veranderd, dan weigert de server met 409 en ziet de medewerker de nieuwe tekst (bestaat). Nieuw: een
  open detailvenster toont "Deze regel is intussen aangepast" in plaats van stil te verspringen.
- **Modellen blijven vervangbaar** (ADR-001 regel 6). Regel en validatie gelden per model, revisie, taal en
  regelversie. Een ander model valt automatisch terug op *advies* totdat het zelf is gevalideerd. Dat is een
  terugval in modus en nooit in provider, en wordt in `run_gestart` vastgelegd met de reden.

## 6. Bedrijfsmodi en configuratie

`--context-modus uit|advies|automatisch` of `"modus"` in `--context-config`; alleen per klantomgeving, nooit
via de UI.

| Modus | Gedrag |
|---|---|
| `uit` | Geen contextlaag (zoals zonder taalmodel). |
| `advies` | Wat nu gebouwd is. **Standaard** als er een model is ingesteld. |
| `automatisch` | Als advies, plus A voor combinaties in de validatietabel. |

De **validatietabel** `whisperlivekit/taalmodel/auto_validatie.json` bevat per model, revisie, taal en
regelversie de status (`gevalideerd` of niet), het meetverslag en de datum. In de repository is hij leeg:
automatisch toepassen gebeurt pas na een validatie die in Git staat en die je hebt goedgekeurd. Een klant kan
geen eigen combinatie "valideren" zonder dat verslag. Modus `automatisch` zonder gevalideerde combinatie werkt
als `advies`, en de server meldt dat bij het opstarten.

## 7. Gevolgen voor bovenliggende functies

| Functie | Gebruik van automatisch verbeterde tekst |
|---|---|
| **Gehoorverslag** | Gebruikt de effectieve tekst, zonder markering in de lopende tekst (minimalistisch). Een nieuwe bijlage "Automatische aanpassingen op basis van de context" noemt per aanpassing tijd, spreker, herkend, aangepast en regelversie, naast de bestaande correctiebijlage. Het voorblad telt ze apart van menselijke correcties. *Keuze voor jou:* liever ook een kleine markering in de tekst, zoals bij "[gecorrigeerd]"? |
| **Vertaling (NLLB)** | Vertaalt de effectieve tekst. Het detailvenster toont de oorspronkelijke herkenning. |
| **Vertaalvergelijking** | Krijgt de effectieve tekst, maar op een automatisch aangepaste plek staat beide: `bang ⟦herkend: boon⟧`, zoals onzekere tekst nu al gemarkeerd wordt. Zo kan een automatische correctie een verschil tussen verklaring en vertaling niet stil wegnemen: het model ziet beide lezingen. Een signalering op zo'n plek toont dat in de herkomst. Een veranderde automatische correctie verandert de brontekst, dus de vergelijking wordt "Verouderd" via het bestaande mechanisme. |
| **Overige AI** | `ai_invoer()` krijgt een zesde kenmerk, `contextueel_hersteld`, met het herkende woord erbij. Nooit alleen de aangepaste tekst zonder herkomst. |
| **Vaststellen, manifest, verify** | Het manifest krijgt per segment `context_auto` (voorstel_id, herkend, aangepast, regelversie, gronden) en bevriest de effectieve tekst. De validatietabel en modus staan in de runs. Verify herberekent de afleiding uit het bevroren begin van `context.jsonl`, zoals nu. Vaststellen wordt niet geblokkeerd. |
| **Verwijderen** | Ongewijzigd: alles weg. |

## 8. Gebruikersinterface

- Een automatisch aangepaste regel ziet eruit als elke andere regel: geen icoon, geen label, geen aandachtspunt.
- Het detailvenster (dat de medewerker zelf opent) toont bovenaan, gedempt:
  "Automatisch aangepast op basis van de context · Herkend: *boon* → *bang*", met de knop **Terugdraaien**.
  De gronden (regelversie, zin = omgeving, gelijkenis, model, run) staan in Technische details.
- Een stille regel in de vaststellingsbalk naast "Contextcontrole afgerond": "· 6 automatisch aangepast".
  Klikken toont een lijst (met dezelfde ‹ › als de teller), alleen als iemand dat wil. *Keuze voor jou:* deze
  regel weglaten als je hem te veel vindt.
- Geen verplichte stappen. Vaststellen werkt ongeacht automatische aanpassingen.

## 9. Fase 3 uitgebreid: meten van de automatiseringswinst

Bovenop het plan voor fase 3 (één L40S, Gemma 4 31B nadenken, echte applicatie) komen de vragen uit de
opdracht. Ze worden gerapporteerd per taal, kanaal, foutcategorie en model, met drie varianten naast elkaar:
ASR, volledig automatisch en selectief (regel A).

| Vraag | Hoe gemeten |
|---|---|
| Hoeveel automatisch toepasbaar | telling `auto` |
| Hoeveel inhoudelijk juist | tegen het script **én** tegen de audio (zie onder) |
| Ernstige fouten echt hersteld | per uiting, zoals nu |
| Correcte uitspraken ten onrechte aangepast | controleset + niet-ernstige uitingen met een automatische wijziging |
| Nieuwe betekenisfouten | zoals nu; elke nieuwe kritieke fout blokkeert de betrokken categorie |
| Aandachtspunten over | per uur gehoor |
| Bespaarde handelingen | aantal A × 1 handeling (Overnemen), apart van het aantal nog te beoordelen punten |
| Rekentijd | omgeving + zin per gehoorUUR; de zin-vraag is nieuw en moet gemeten worden |

**Script en audio.** Elke automatische toepassing in de meting wordt beluisterd door een moedertaalspreker
(voor Turks: jij, zoals de 15 fragmenten). Een HTML-luisterblad zoals `turks_beoordelen.html` bestaat al. Bij
ongeveer 5–10 automatische toepassingen per gehoor is dat een beperkte klus. Wat de audio tegenspreekt, telt als
fout.

**Strengere acceptatiecriteria voor A** (voorstel, ter goedkeuring):
1. **0** nieuwe kritieke betekenisfouten. Eén keer is blokkerend voor de betrokken combinatie van categorie en taal.
2. **0** wijzigingen in de controleset (onverwachte en tegenstrijdige uitspraken).
3. Hooguit 1 op 20 automatische toepassingen zonder herstel, en **geen** die de audio tegenspreekt.
4. Genoeg toepassingen om iets te zeggen: per taal ten minste ongeveer 60 automatische toepassingen beluisterd.
   Met de huidige opbrengst (≈5–7 per 0,4 uur) betekent dat zo'n 4 uur gehoor per taal. Dat is een
   afweging die bij jou ligt (§11).
5. Rekentijd met de zin-vraag binnen de bestaande eis (≤10 min per gehoorUUR), of je accepteert expliciet meer.

## 10. Implementatieplan (na goedkeuring)

Alleen uitbreidingen op wat er is. Geen GPU nodig voor de bouw; alle tests met het nep-taalmodel.

| Stap | Wat | Bestanden |
|---|---|---|
| 1 | Uitsluitingslijsten (juridisch, identiteit, ja/nee, datums en tijden, tegenstellingen) nl/tr, voorlopig ar/fa; *naam* nooit A; `auto_regel()` met gronden; versie `auto-regels-1` | `context_indeling.py`, `tests/test_context_indeling.py` (de voorbeelden uit §2 als regressie, waaronder İleri→Geri, circus, hoormedewerker) |
| 2 | Zin-vraag per beurt (variant `zin`, de gemeten prompt), opslaan en hergebruiken zoals omgeving; modus en validatietabel | `contextcontrole.py`, `taalmodel/auto_validatie.json`, `parse_args.py` |
| 3 | Afleiding effectieve tekst en `context_auto`; terugdraaien als besluit; `segment_status` + `ai_invoer` (kenmerk 6) | `contextcontrole.py`, `segment_status.py`, `corrections.py` |
| 4 | Server: modus, terugdraai-endpoint (of `negeren` met besluit), manifest + verify | `TriviasServer.py`, `corrections.py` |
| 5 | Verslagbijlage, vertaalvergelijking met `⟦herkend: …⟧`, NLLB via effectieve tekst | `gehoorverslag`, `tolkcontrole.py` |
| 6 | UI: detailvenster, stille balkregel, "intussen aangepast" | `app.js`, `style.css` |
| 7 | Tests: modus uit/advies identiek aan nu, A alleen bij gevalideerde combinatie, nooit bij menselijke beslissing, terugdraaien is beschermd, verouderd → machinetekst terug, geen tekstwijziging tijdens bewerken (409), manifest/verify, verslag en AI met herkomst, vertaalvergelijking ziet beide lezingen; analysescript als regressietest op de cijfers uit §2 | `tests/…` |
| 8 | Fase 3 meting zoals §9 (apart akkoord, L40S) | `tests/e2e/context_automatisch.py` uitbreiden met audio-oordelen |

## 11. Keuzes voor jou

1. **Verslag:** automatische aanpassingen alleen in een bijlage (voorstel), of ook gemarkeerd in de lopende tekst?
2. **Balkregel** "x automatisch aangepast": tonen (voorstel) of weglaten?
3. **Validatieomvang:** per taal ongeveer 60 beluisterde automatische toepassingen (≈4 uur gehoor), of eerst een
   kleinere proef (één gehoor per taal) om te zien of regel A op echte(re) opnames meer oplevert dan hier?
4. **Ruimere regel later:** wil je dat fase 3 ook de ruimere regel "*betekenis* + zin = omgeving" (zonder de eis
   van één woord en gelijkenis) meet, als kandidaat voor een tweede versie van regel A? Volgens de cijfers is hij
   twee keer zo productief en in deze set zonder fouten, maar hij heeft meer onterechte wijzigingen.

## 12. Beperkingen van deze onderbouwing

- Synthetische spraak, drie gehoren, 41 ernstige gevallen. De aantallen voor A zijn klein (5–7 per ronde). "0
  fouten" is hier geen bewijs van veiligheid.
- "Juist" betekent hier: in overeenstemming met het script. Voor Turks is van 15 fragmenten bekend wat er
  werkelijk klonk. De rest is niet tegen de audio getoetst.
- De risicolijsten in het analysescript zijn een eerste versie. Ze haalden hier per ronde 2 voorstellen extra uit
  A, maar misten de tegenstelling İleri→Geri.
- Klankgelijkenis is hier tekstgelijkenis van letters, geen echte fonetiek. Voor nl en tr ging dat redelijk; voor
  ar en fa (ander schrift, korte klinkers niet geschreven) niet bruikbaar zonder aanpassing.
