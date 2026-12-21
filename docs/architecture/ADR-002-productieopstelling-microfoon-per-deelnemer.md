# ADR-002 — Productieopstelling: één microfoon en één kanaal per deelnemer

- **Status:** Accepted (genuanceerd 2026-12-21: het microfoontype ligt nog niet vast)
- **Datum:** 2026-12-21
- **Besluit van:** opdrachtgever (chat 21-12-2026)
- **Hangt samen met:** ADR-001, invariant 3 (kanaalidentiteit is onderdeel van het bewijsmodel)

## Beslissing

**Vast (de architectuurkeuze):** iedere deelnemer aan een gehoor krijgt een **eigen microfoon** met een **eigen
audiokanaal**.

| Rol | Microfoon | Kanaal |
|---|---|---|
| Hoormedewerker | eigen microfoon | eigen kanaal |
| Tolk | eigen microfoon | eigen kanaal |
| Aanvrager | eigen microfoon | eigen kanaal |
| Advocaat (als aanwezig) | eigen microfoon | eigen kanaal |

**Nog niet vast: het microfoontype.** De voorlopige voorkeur is een richtingsgevoelige grensvlakmicrofoon
(boundary microphone) op tafel, om het gebruiksgemak. Welk type de beste transcriptiekwaliteit geeft, wordt
objectief vastgesteld in de latere fysieke praktijkvalidatie. Daar worden vergeleken:

| Configuratie | Te wegen |
|---|---|
| Grensvlakmicrofoon (tafel, richtingsgevoelig) | transcriptiekwaliteit, overspraak, gebruiksgemak, kosten |
| Zwanenhalsmicrofoon (tafel) | idem |
| Lavalier / dasspeld | idem |
| Headset | idem |

Einddoel: een empirisch onderbouwd hardwareadvies aan de klant, met de afweging tussen transcriptiekwaliteit,
overspraak, gebruiksgemak en kosten. Bestaande metingen (AMI: headsets en dasspelden) geven alvast het verschil
tussen die twee typen voor het algoritme, maar geen productieadvies.

**De fysieke koppeling microfoon → kanaal → rol is een fundamenteel architectuurprincipe.** Wie sprak, volgt
uit het kanaal en niet uit AI. De primaire sprekerstoewijzing blijft onafhankelijk van AI-diarisatie.
Diarisatie mag hooguit aanvullen, bijvoorbeeld om te signaleren dat een tweede stem op een kanaal klinkt. Ze
vervangt de kanaalkoppeling nooit.

## Gevolgen

- **Overspraak blijft een afzonderlijk kwaliteitsrisico.** Een tafelmicrofoon hoort ook de anderen. Dat
  geluid mag nooit leiden tot tekst op het verkeerde kanaal, en de onderdrukking ervan mag nooit eigen spraak
  wegnemen, zeker geen korte, betekenisdragende antwoorden ("ja", "nee"). Behoud van eigen spraak gaat vóór
  onderdrukking van lek.
- **Kwaliteitsmetingen en de virtuele gehoorkamer gaan uit van deze opstelling** (één microfoon per deelnemer;
  het type is een variabele). Ze houden rekening met:
  - de afstand tussen mond en microfoon;
  - de onderlinge afstand en positie van de deelnemers;
  - de richtingskarakteristiek van de microfoons;
  - de akoestische eigenschappen van het tafeloppervlak (grensvlak, reflectie);
  - wisselende spreekrichting, lichaamshouding en spreekvolume;
  - contactgeluiden, papiergeritsel en andere tafelgeluiden.
- **Metingen buiten een echte gehoorsituatie gelden als algoritmetoets, niet als productiemeting.** AMI-headsets
  en -dasspelden zijn vergaderopnames: geschikt om het algoritme te beoordelen en om headset en dasspeld met
  elkaar te vergelijken, maar niet representatief voor een gehoor (andere ruimte, gesprek, tafel). Rapporten
  vermelden dit onderscheid.
- Het hardwareadvies (microfoontype, richtingskarakteristiek, plaatsing, minimumspecificatie) volgt uit de
  fysieke praktijkvalidatie van de vier configuraties hierboven.

## Zie ook

- `docs/architecture/ADR-001-audio-first-evidence-model.md`
- `gehoorkamer/README.md` — virtuele gehoorkamer
- `docs/reviews/2026-12-21-ami-ijking-resultaten.md` — AMI-ijking (algoritmetoets, geen productieopstelling)
