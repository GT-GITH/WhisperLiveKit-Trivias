# ADR-002 — Productieopstelling: één microfoon en één kanaal per deelnemer

- **Status:** Accepted
- **Datum:** 2026-12-21
- **Besluit van:** opdrachtgever (chat 21-12-2026)
- **Hangt samen met:** ADR-001, invariant 3 (kanaalidentiteit is onderdeel van het bewijsmodel)

## Beslissing

Iedere deelnemer aan een gehoor krijgt een **eigen microfoon op tafel**, met een **eigen audiokanaal**. De
voorkeur gaat uit naar een **richtingsgevoelige grensvlakmicrofoon** (boundary microphone).

| Rol | Microfoon | Kanaal |
|---|---|---|
| Hoormedewerker | eigen tafelmicrofoon | eigen kanaal |
| Tolk | eigen tafelmicrofoon | eigen kanaal |
| Aanvrager | eigen tafelmicrofoon | eigen kanaal |
| Advocaat (als aanwezig) | eigen tafelmicrofoon | eigen kanaal |

**De fysieke koppeling microfoon → kanaal → rol is een fundamenteel architectuurprincipe.** Wie sprak, volgt
uit het kanaal en niet uit AI. De primaire sprekerstoewijzing blijft onafhankelijk van AI-diarisatie.
Diarisatie mag hooguit aanvullen, bijvoorbeeld om te signaleren dat een tweede stem op een kanaal klinkt. Ze
vervangt de kanaalkoppeling nooit.

## Gevolgen

- **Overspraak blijft een afzonderlijk kwaliteitsrisico.** Een tafelmicrofoon hoort ook de anderen. Dat
  geluid mag nooit leiden tot tekst op het verkeerde kanaal, en de onderdrukking ervan mag nooit eigen spraak
  wegnemen, zeker geen korte, betekenisdragende antwoorden ("ja", "nee"). Behoud van eigen spraak gaat vóór
  onderdrukking van lek.
- **Kwaliteitsmetingen en de virtuele gehoorkamer gaan uit van deze opstelling.** Ze houden rekening met:
  - de afstand tussen mond en tafelmicrofoon;
  - de onderlinge afstand en positie van de deelnemers;
  - de richtingskarakteristiek van de microfoons;
  - de akoestische eigenschappen van het tafeloppervlak (grensvlak, reflectie);
  - wisselende spreekrichting, lichaamshouding en spreekvolume;
  - contactgeluiden, papiergeritsel en andere tafelgeluiden.
- **Metingen met andere microfoons gelden als algoritmetoets, niet als productiemeting.** AMI-headsets en
  -dasspelden blijven bruikbaar om het algoritme te beoordelen. Ze zijn niet representatief voor de uiteindelijke
  productieopstelling: een dasspeld zit dichter bij de mond, beweegt mee met het lichaam en heeft geen
  grensvlak. Rapporten vermelden dit onderscheid.
- Een minimum-hardwarespecificatie (microfoontype, richtingskarakteristiek, plaatsing) hoort bij de productie-
  inrichting. Die wordt vastgesteld met metingen in deze opstelling.

## Zie ook

- `docs/architecture/ADR-001-audio-first-evidence-model.md`
- `gehoorkamer/README.md` — virtuele gehoorkamer
- `docs/reviews/2026-12-21-ami-ijking-resultaten.md` — AMI-ijking (algoritmetoets, geen productieopstelling)
