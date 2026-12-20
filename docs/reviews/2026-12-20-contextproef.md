# Contextexperiment: proef met 30 uitingen

Datum: 2026-12-20. Offline, alleen de drie open synthetische gehoren. Geen wijziging aan applicatie of spraakherkenning. Script: `tests/e2e/context_experiment.py`. Model: Claude Opus 5.5, effort medium, één sessie per beoordeling.

Steekproef: 15 uitingen met een afwijking (18 afwijkingen, 9 uitingen ernstig) en 15 zonder.

| Variant | Afwijkingen gevonden | Hersteld | Ernstige uitingen volledig hersteld | Voorstellen (juist) | Goede uiting ten onrechte gewijzigd |
|---|---|---|---|---|---|
| Zin | 12 van 18 | 8 | 4 van 9 | 12 (8) | 0 van 15 |
| Omgeving (3 beurten ervoor en erna) | 15 van 18 | 14 | 8 van 9 | 16 (14) | 1 van 15 |
| Volledig (hele kanaal) | 14 van 18 | 12 | 7 van 9 | 16 (12) | 1 van 15 |
| Domein (omgeving + domeinkennis) | 15 van 18 | 14 | 7 van 9 | 16 (14) | 1 van 15 |

De verschillen tussen omgeving, volledig en domein berusten op één of twee uitingen en kunnen toeval zijn. Elke vraag is één keer gesteld.

Het ene onterechte voorstel is in alle drie gelijk: "günlükçü" werd "gündelikçi". Dat is een ongebruikelijk maar juist woord, gladgestreken tot het gangbare.

## Verbruik

120 vragen: 224.148 nieuwe invoertokens, 65.162 uit de cache, 9.750 uitvoertokens. Omgerekend $2,00 tegen API-prijs (niet in rekening gebracht bij een abonnement). Domein kost de helft daarvan ($1,03).

## Eisen voor het vervolg (opdrachtgever)

- Waarom wijkt de Nederlandse tolk vaker ernstig af (15,5%) dan de medewerker (5%)? Model-, stem-, inhouds- en pipeline-effect uit elkaar houden.
- Onderscheid tussen een onwaarschijnlijk woord herkennen en een echte tegenstrijdigheid ten onrechte gladstrijken.
- Synthetische controleset met onverwachte maar juiste uitspraken en feitelijke tegenstrijdigheden.
- Per variant: hoeveel van de 41 ernstig afwijkende uitingen volledig hersteld, en hoeveel nieuwe ernstige afwijkingen.
- Precisie van de voorstellen en aantal voorstellen per uur.
- Blinde set erbuiten.

Eerste telling tolk tegenover medewerker: de tolkbeurten zijn bijna twee keer zo lang (16,7 tegen 8,9 woorden) en bevatten vooral meer Turkse namen. Zonder namen en "Koerd" blijven er 2 ernstige fouten over bij de medewerker en 1 bij de tolk. De twee hebben elk een eigen computerstem (ronnie en pim); dat effect is nog niet te scheiden.

## Vastgelegd voor het volledige experiment (vooraf, zonder uitkomsten te kennen)

Overige 206 uitingen en 40 controle-uitingen (`tests/e2e/context_controleset.json`: 20 onverwacht, 20 tegenstrijdig; 20 Nederlands, 20 Turks), vier varianten, samen 984 vragen. De eerste 492 vanaf 19:30, de rest na de volgende reset.

Elk voorstel krijgt een categorie, naar wat het in de tekst zou veranderen:

| Categorie | Wat |
|---|---|
| Spelling | Zelfde woord, andere schrijfwijze |
| Grammatica | Vorm of klein woord anders, betekenis gelijk |
| Betekenis | De inhoud verandert |
| Kritiek | Betekenis verandert bij wie (persoon), ontkenning, ja/nee, naam, plaats, datum, getal, groep, of een juridisch feit (opgepakt, veroordeeld, opgeroepen) |

Nieuw geïntroduceerde fout = een goed woord dat door een voorstel niet meer klopt. Netto = herstelde ernstige uitingen min uitingen met een nieuwe ernstige fout. Rapportage per variant, taal en kanaal; proef (30) en rest (206) ook apart; kernvraag is hoeveel menselijke controle overblijft bij alleen Betekenis en Kritiek.
