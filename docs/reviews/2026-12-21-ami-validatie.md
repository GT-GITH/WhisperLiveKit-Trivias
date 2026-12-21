# Virtuele gehoorkamer — onafhankelijke validatie op AMI

- **Datum:** 21-12-2026
- **Code:** `b2201d6` (criteria en bevroren opstelling in `gehoorkamer/grenzen_ami.json`, eerst gecommit)
- **Vergaderingen:** ES2006a, ES2007a, IS1006a, IS1007a. Telkens de eerste 10 minuten, 4 sprekers met
  dasspeld en headset. Geen deelnemer overlapt met de ijkset (programmatisch gecontroleerd).
- **Bevroren opstelling:** tafelbreedte 1,5 m, zitafstand 0,7 m, RT60 0,3 s, beweging aan. Daarnaast
  dasspeld 25 cm onder de mond, versterkingsspreiding 1,7 dB en mondrichting p = 0,7. Lekmodel: huidige
  instelling, versie `dfa54cf8077b9172`.
- **Eenmalig gedraaid.** Na het resultaat is niets aangepast.
- **Kosten:** CPU-pod (8 vCPU, 32 GB) ongeveer 10 minuten, ≈ $0,07. Hele fase ≈ $2,50 van $10.
- **Verwerking van de audio:** de validatie-audio is als tar overgezet (sha256 `6ff262ee…`). Resultaten
  staan buiten Git: `trivias_bench_data/ami_resultaten/validatie/` (sha256 `96dea31d…`).

## Oordeel

| Criterium | Grens | ES2006a | ES2007a | IS1006a | IS1007a | Gehaald |
|---|---|---|---|---|---|---|
| A7 overspraak | ≤ 3 dB | 0,53 | **4,06** | 2,19 | 1,09 | **nee** (3 van 4) |
| A8 vertraging | ≤ 2 ms | 1,10 | 1,70 | 0,17 | 0,86 | ja |
| A9 anti-lekgedrag, gemiddeld | ≤ 10 pp | 9,71 | **11,81** | **10,52** | 3,70 | **nee** (2 van 4) |
| A9 streefwaarde | ≤ 5 pp | — | — | — | 3,70 | 1 van 4 |

**De simulator haalt de validatie niet.** A8 houdt stand. A7 faalt op één vergadering en A9 op twee, beide
nipt of matig. Het gemiddelde van A9 over de vier vergaderingen is 8,9 pp: vergelijkbaar met de ijking
(8,2), maar per vergadering niet onder de grens.

## Afwijking per categorie

Percentage dat het anti-lek wegneemt, echt (dasspeld) tegenover simulatie, en het verschil in
procentpunt:

| Categorie | ES2006a echt / sim / Δ | ES2007a | IS1006a | IS1007a |
|---|---|---|---|---|
| Eigen spraak, alleen | 2,0 / 1,4 / 0,6 | 2,6 / 0,2 / 2,4 | 2,8 / 5,4 / 2,6 | 1,7 / 4,2 / 2,5 |
| Korte reacties | 6,2 / 0,5 / 5,8 | 1,3 / 0,0 / 1,3 | 14,2 / 4,3 / 9,8 | 12,2 / 0,9 / 11,3 |
| Zachte reacties | 14,0 / 0,0 / 14,0 | 0,4 / 0,0 / 0,4 | 18,8 / 25,0 / 6,3 | 0,0 / 0,0 / 0,0 |
| Lek weg, 1 ander | 84,7 / 66,2 / 18,5 | 75,9 / 32,7 / **43,2** | 57,9 / 34,5 / 23,4 | 31,2 / 30,3 / 1,0 |
| Eigen spraak, door elkaar | niet meetbaar in de simulatie (geen overlap zonder voorvallen) | | | |
| Lek weg, ≥ 2 anderen | idem | | | |

Wat opvalt:
- **Lekverwijdering:** de simulatie onderschat hoeveel lek het anti-lek weghaalt, tot 43 pp bij ES2007a.
  Dat past bij de oorzaken uit ronde 3: het lek in de simulatie is te helder en te stabiel, en de
  modelwinsten liggen anders.
- **Korte reacties:** op echte dasspelden wordt 1 tot 14 % van het signaal van korte reacties
  weggedempt, in de simulatie 0 tot 4 %. Voor korte reacties is de simulator dus te optimistisch. Dat
  bevestigt de gebruiksregel: besluiten over korte reacties alleen op echte spraak.
- **Eigen spraak, alleen:** blijft op echt én simulatie onder 6 %. Dit is de enige categorie die
  overal binnen 5 pp blijft.

## Wat dit betekent

- **Status van de simulator:** niet gevalideerd als kwaliteitsmeting. Bruikbaar voor functionele toetsen
  (determinisme, superpositie, synthetische gevallen, O1 = O) en om varianten verkennend te vergelijken op
  grote effecten. Daarvoor gaf ronde 3 41 van de 48 keer de goede richting. Geen bewijs voor
  productbesluiten.
- **Gebruiksregel aangescherpt:** de simulator onderschat het wegdempen van korte reacties. Waar de
  simulator "geen verlies" laat zien, is dat geen geruststelling.
- **Afronding:** zoals afgesproken stopt hiermee de ontwikkeling en ijking van de simulator. Er volgen geen
  optimalisatierondes meer. De code blijft staan, met deze status.
- **Opbrengst voor het vervolg:** de validatievergaderingen zijn niet gebruikt voor een keuze in het
  anti-lek of de ASR-keten. Ze blijven daardoor onafhankelijk voor de ASR-validatie van de −4 dB-variant;
  zie `2026-12-21-voorstel-antilek-min4db.md`.

## Reproduceren

```
TRIVIAS_BENCH_DATA=<data> python -m gehoorkamer.ami_meting validatie --uit <map> --werkers 4
```

De stap weigert als `grenzen_ami.json` niet ongewijzigd in Git staat, als een criterium niet vastgesteld is,
als de code afwijkt van de bevroren opstelling of als deelnemers overlappen met de ijkset.
