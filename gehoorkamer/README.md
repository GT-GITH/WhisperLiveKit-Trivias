# Virtuele gehoorkamer (G1)

Meerkanaals benchmark met echte menselijke stemmen. Ontwerp, beperkingen en acceptatiecriteria:
`docs/reviews/2026-12-21-haalbaarheid-virtuele-gehoorkamer.md`.

**Los van de productieapplicatie.** Niets in deze map importeert `whisperlivekit`. Het enige contact is
`antilek.TriviasLekmodel`, dat `whisperlivekit/leak_model.py` als los bestand inleest om het te meten. Het
wijzigt niets. Eigen afhankelijkheden staan in `requirements.txt`. De app-installatie verandert niet.

## Drie lagen

| Laag | Wat | Waar |
|------|-----|------|
| R referentie | menselijke tekst, spreker en tijden, ongewijzigd uit het corpus | `bron.Fragment.tekst`, `waarheid.json` |
| B brongeluid | per spreker, uit een echt eigen kanaal of "zuiver volgens annotatie"; **nooit** uit een scheidingsmodel (`bron.Gesprek` weigert dat) | `bron.selecteer` |
| V verstoringen | opstelling, lek, galm, ruis, volume, dynamiek, voorvallen; met zaadwaarde | `scenario.Scenario` (JSON) |

## Stroom

1. `bron.selecteer(gesprek)`: zuivere fragmenten, verwijderde-overlapzones, bruikbaarheidsrapport
   (hoeveel tijd en hoeveel woorden over blijven, en per reden hoeveel wegvalt).
2. `scenario.standaardopstelling(...)`, of zelf een scenario opbouwen.
   - De standaard is 3 personen aan tafel op 1,2 m van elkaar, met een dasspeld per persoon.
   - De kamer is 5 × 4 × 2,8 m met RT60 0,5 s en roze ruis bij 30 dB.
   - Alles is instelbaar. Het is géén echte gehoorkamer.
3. `simuleer.render(selectie, scenario, laad)`: per microfoon het eigen geluid, het lek per spreker, de ruis en
   het mengsel. Alles is exact op te tellen en levert bij hetzelfde zaad bit-gelijke uitvoer.
4. Meten.
   - `meten.signaal(render, maskers, "O1"|"L1")` meet zonder ASR:
     - hoeveel lek er weg is (los voor momenten waarop de eigen spreker stil is en waarop die spreekt);
     - hoeveel eigen spraak er weg is;
     - welke fragmenten, woorden en korte antwoorden zijn aangetast.
   - Na ASR meten:
     - `meten.toewijzing`: tekst bij de verkeerde spreker;
     - `meten.betekenis`: kandidaten voor betekenisfouten bij ontkenning, persoon, getal, naam en kort antwoord. Het oordeel blijft bij een mens.
5. `naar_benchmark.exporteer(...)`: maakt de selecties `<naam>_O` en `<naam>_L`. `benchmark.run` draait daarop
   L1–L3 en alle stapvarianten. Condities:

   | | anti-lek uit (`L3-zonder-lek`) | anti-lek aan (`L3`) |
   |---|---|---|
   | geen overspraak (`_O`) | **O** | **O1**: schade door de anti-lek zelf |
   | met overspraak (`_L`) | **L0** | **L1** |

## Overspraakmodi

- **fysiek**: lek en galm volgen uit de kamer, de posities en het type microfoon (pyroomacoustics, MIT).
- **parametrisch**: per paar een vaste sterkte (dB) en vertraging (ms), zonder galm. Bedoeld voor exacte losse metingen.

## Dynamiek en voorvallen

- `Wijziging(vanaf_s, veld, waarde)` verandert iets midden in het gesprek, met een overvloeiing van 50 ms. Voorbeelden:
  - `sprekers.aanvrager.niveau_db`;
  - `ruis.0.snr_db`;
  - `kamer.rt60_s`;
  - `sprekers.tolk.positie`;
  - `parametrisch.a->mic_b.gain_db`.
- `Voorval("kort_antwoord", fragment, tijd_s=...)` plaatst een kort antwoord midden in de beurt van een ander.
- `Voorval("onderbreking", fragment, eerder_ms=...)` laat een beurt eerder beginnen.
- Beide staan in de waarheid (`ingevoegd`). De referentietekst blijft die van het corpus.

## Uitwisselbaar

- **Anti-lek:** elk object met `naam`, `versie` en `maskers(audio, sr)`. Beschikbaar:
  - `Geen`;
  - `Vast` (bv. orakel);
  - `TriviasLekmodel` (versie = hash van `leak_model.py`).
- **ASR:** via `benchmark/` (`--model`). De simulator weet niets van ASR.

## Tests

```
python tests/test_gehoorkamer.py
```

De tests zijn synthetisch: geen corpus, geen ASR, geen GPU. Ze controleren:

- A1: determinisme;
- A2: superpositie (≤ 1 LSB);
- A5: zuiverheid van de selectie;
- A6: synthetische gevallen exact (orakel, O1, parametrisch lek);
- dynamiek, voorvallen, toewijzing, betekenis en export;
- dat de map los staat van de app.

Kanttekening: het lekmodel van Trivias is op spraak gebouwd. Op de sinustonen uit de tests zegt de uitkomst niets.
De echte meting gebeurt pas met spraak: eerst de AMI-ijking (G3), daarna het CGN (G0/G4).

## AMI-meting (G3)

- `ami_meting.py`: ijking (rooster van opstellingen tegen echte AMI-overspraak, grenzen A7–A9 in
  `grenzen_ami.json`), gekozen simulatie, validatie (weigert zolang een criterium open is).
- `oorzaken.py`: waarom simulatie en werkelijkheid verschillen (modelwinsten, klankkleur, schommeling).
- `asr_meting.py` (GPU): dezelfde audio door de echte ASR-keten, per variant en per uitgezette stap.
- `asr_analyse.py` (lokaal): woordfouten, tekst bij verkeerde spreker, korte reacties, gemiste uitingen,
  verzinsels; telkens voor alle tekst en voor alleen automatisch geaccepteerde tekst (in de
  uitvoer heet die modus historisch "bevestigd": geen menselijke bevestiging); richting simulatie ↔ echt.
- `grafieken.py`: figuren voor de rapporten.

Resultaten: `docs/reviews/2026-12-21-ami-ijking-resultaten.md`,
`docs/reviews/2026-12-21-ami-ronde3-asr-resultaten.md` en `docs/reviews/2026-12-21-ami-validatie.md`.

**Status (21-12-2026): afgerond, niet gevalideerd als kwaliteitsmeting.** De onafhankelijke validatie haalde A8,
maar A7 (3 van 4 vergaderingen) en A9 (2 van 4) niet. Gebruik: functionele toetsen en verkennend vergelijken van
varianten op grote effecten. Nooit als bewijs voor productbesluiten, en niet voor korte reacties (de simulator
onderschat het wegdempen daarvan). Geen verdere optimalisatierondes (besluit opdrachtgever).

## Nog niet in G1

- **G0:** CGN-inlezer. Die wacht op het corpus.
- **G3:** AMI-ijking. Kalibratie- en validatievergaderingen apart, en de grenzen A7–A9 pas na de eerste meting. Een GPU-pod pas na akkoord.
- **Microfoonkenmerken:**
  - aanwezig: richting (`omni`/`dasspeld` bolkarakteristiek, `cardioide` via pyroomacoustics), eigenruis en een
    frequentiekarakteristiek (hoog- en laagdoorlaat, standaard 80 Hz hoogdoorlaat);
  - nog niet: gemeten karakteristieken van echte dasspelden (bv. kledinggeruis, de borstkasresonantie).
