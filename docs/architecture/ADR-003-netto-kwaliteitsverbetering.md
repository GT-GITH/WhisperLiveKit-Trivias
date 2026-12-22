# ADR-003 — Netto kwaliteitsverbetering tegenover de audio als primair kwaliteitscriterium

- **Status:** Accepted
- **Datum:** 2026-12-22
- **Besluit van:** opdrachtgever (chat 22-12-2026)
- **Hangt samen met:** ADR-001 (audio is leidend; AI stelt voor, de mens beoordeelt), contextcontrole
  (`docs/reviews/2026-12-22-voorstel-automatische-contextcorrectie.md`,
  `docs/reviews/2026-12-22-voorstel-audiotoetsing-contextcorrectie.md`)

## Context

De herkende tekst van Whisper bevat zelf ernstige herkennings- en betekenisfouten. Die ongewijzigd laten is geen
neutrale keuze: elke fout die we hadden kunnen herstellen en laten staan, is een risico voor het gehoor.

Tot nu toe werden verbeterstrategieën (contextcorrectie, regels voor automatisch toepassen) vooral beoordeeld op
de fouten die ze *toevoegen*. Eén nieuwe fout kon een hele strategie blokkeren, terwijl tientallen bestaande
fouten bleven staan. Bovendien was de referentie het testscript en niet de audio. Het script week regelmatig af
van wat er werkelijk werd uitgesproken
(`docs/reviews/2026-12-22-vergelijking-claude-gemma-automatisch.md`).

## Beslissing

**Het primaire kwaliteitscriterium voor Trivias is de netto verbetering van de transcriptiekwaliteit tegenover
wat er werkelijk in de audio is uitgesproken.**

Elke verbeterbeslissing weegt de volgende punten samen af:

1. hoeveel bestaande fouten worden hersteld;
2. hoeveel bestaande ernstige fouten blijven bestaan;
3. hoeveel nieuwe fouten ontstaan;
4. wat de inhoudelijke ernst en de gevolgen van die fouten zijn;
5. hoeveel menselijk controlewerk uiteindelijk nodig is.

Daarbij gelden deze uitgangspunten:

- **Gelijke maat.** Een nieuwe fout weegt niet per definitie zwaarder dan een bestaande fout die we hadden kunnen
  herstellen. Beide worden op dezelfde ernstschaal gewogen, naar inhoud en gevolg.
- **Geen veto door één fout.** Eén nieuwe fout is geen reden om een hele verbeterstrategie af te wijzen.
  Beslissend zijn de totale kwaliteitsverbetering en de aard van de fouten.
- **Kritieke passages luistert de medewerker altijd terug.** Trivias ondersteunt dat werk zo goed mogelijk en
  houdt de totale foutlast zo laag mogelijk. Een verbetering in een kritieke passage blijft daarom een
  aandachtspunt, ook als ze automatisch is toegepast.
- **De audio is de maatstaf** (ADR-001). Juist volgens een script, volgens een model of volgens een tweede
  transcriptie telt niet als juist. Bij validaties wordt onderscheid gemaakt tussen correct uitgesproken en
  correct herkend, afwijkend uitgesproken maar correct herkend, werkelijk verkeerd herkend, contextueel correct
  hersteld en ten onrechte contextueel gewijzigd.

## Hoe ernst wordt bepaald

Eén schaal voor bestaande en nieuwe fouten:

| Ernst | Voorbeelden |
|---|---|
| **Kritiek** | ontkenning of ja/nee omgedraaid; andere persoon; getal, datum of tijd; naam of plaats; juridisch relevant begrip; identiteit (nationaliteit, religie, groep); een tegenstrijdigheid die verdwijnt of ontstaat |
| **Betekenis** | ander woord met andere betekenis, onbegrijpelijke passage |
| **Klein** | spelling, notatie, vorm zonder betekenisverschil |

Bij gevolgen telt ook **hoe goed een fout opvalt**, en dat geldt voor bestaande en nieuwe fouten gelijk. Een
onbegrijpelijke herkenning ("vliegvot") valt de medewerker op. Een vloeiende maar verkeerde zin ("wel
vastgezeten") valt minder op, of hij nu van de ASR komt of van een correctie. Dit is geen extra gewicht voor
nieuwe fouten. Het is een reden om kritieke passages altijd als aandachtspunt te tonen, en om een automatische
wijziging altijd zichtbaar en terug te draaien te houden.

## Toepassing bij beslissingen

- **Vergelijken.** Een strategie wordt vergeleken met de herkende tekst zonder verbetering, en met de andere
  strategieën. Dat gebeurt per taal, kanaal en model, en altijd tegenover de audio. Voor elke strategie worden
  vijf cijfers gerapporteerd:
  - hersteld (naar ernst);
  - blijvend (naar ernst);
  - nieuw (naar ernst);
  - aandachtspunten per gehoorUUR;
  - menselijke handelingen.
- **Accepteren.** Een strategie wordt geaccepteerd als ze netto duidelijk verbetert, vooral op het kritieke
  niveau, zonder het controlewerk onevenredig te verhogen.
- **Bijsturen op patronen.** Een terugkerend patroon van nieuwe fouten (bijvoorbeeld systematisch omgedraaide
  ontkenningen) is een reden om die *deelcategorie* uit te sluiten of als aandachtspunt te houden, niet de hele
  strategie. Een losse fout leidt tot analyse, niet tot een automatisch veto.
- **Kleine aantallen.** Bij kleine aantallen wordt de onzekerheid genoemd. "0 fouten" in een kleine set is geen
  bewijs, en één fout in een kleine set is geen weerlegging.
- **Wie besluit.** De opdrachtgever keurt per combinatie (strategie, model, taal) de validatie goed. Ongevalideerd
  blijft automatisch toepassen uit.

## Wat ongewijzigd blijft

- ADR-001 in zijn geheel:
  - de WAV wordt nooit gewijzigd;
  - elke wijziging blijft herleidbaar naar audio, tijd, kanaal, model en regelversie;
  - een automatische correctie is nooit een menselijke beoordeling;
  - een menselijke beslissing gaat altijd voor;
  - de oorspronkelijke herkenning blijft altijd te reconstrueren.
- Een correctie mag de verklaring niet inhoudelijk veranderen:
  - geen tegenstrijdigheden gladstrijken;
  - geen aanvullingen;
  - geen aanpassing aan de tolk;
  - een verspreking wegwerken telt als ten onrechte gewijzigd.
- Een fout die de audio tegenspreekt, is een fout, ook als ze met het script of de context klopt.

## Gevolgen

- De acceptatiecriteria in de lopende voorstellen voor contextcorrectie worden vervangen door deze afweging. Dat
  geldt voor "elke nieuwe kritieke fout blokkeert de categorie" en "0 wijzigingen in de controleset".
- Validaties tellen voortaan bestaande en nieuwe fouten op één ernstschaal tegenover de audio, en rapporteren de
  controlelast ernaast.
- **Automatische contextcorrectie (besluit opdrachtgever 22-12-2026).** In de modus *automatisch* worden alle
  actuele, geldig gekoppelde contextvoorstellen met vervangende tekst toegepast, ook als ze over namen,
  woordvormen, personen, getallen of ontkenningen gaan. Er zijn geen aparte uitsluitingen voor automatisch
  toepassen. Kritieke wijzigingen (de bestaande indeling: ontkenning, persoon, getal, woordvorm, ongevalideerde
  taal) blijven herkenbaar als aandachtspunt, zodat de medewerker ze terugluistert. Daarvoor is geen aparte
  bevestiging nodig. Welke wijziging automatisch is gedaan, blijft herleidbaar en terug te draaien (ADR-001).
- **Productie.** *Advies* blijft de standaard. De modus *automatisch* wordt in productie pas aangezet na een
  validatie volgens deze ADR (tegenover de audio, per taalmodel en taal) en na goedkeuring door de
  opdrachtgever. In een testomgeving kan hij vrij worden aangezet om in de praktijk te beoordelen.
