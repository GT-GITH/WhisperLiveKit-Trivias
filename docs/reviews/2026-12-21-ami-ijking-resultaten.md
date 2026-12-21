# AMI-ijking van de virtuele gehoorkamer: resultaten en voorstel A7–A9 (21-12-2026)

Dit rapport hoort bij het meetplan `2026-12-21-ami-ijking-meetplan.md`.

- **Gemeten:** alleen het geluid. Geen ASR, geen GPU.
- **Ongewijzigd:** de applicatie en het anti-lekalgoritme `leak_model.py`, versie `dfa54cf8077b9172`.
- **Rekenwerk en kosten:** op twee CPU-pods in EU-RO-1, samen ±$0,21. Beide pods zijn verwijderd; het netwerkvolume is behouden.
- **Opslag:**
  - resultaten in `~/trivias_bench_data/ami_resultaten/ijking_v2/resultaten.json` (sha256 `a137089f…`);
  - de grafieken staan ook in `docs/reviews/figuren/ami-ijking/`.
- **Data:** de 4 ijkvergaderingen staan volledig op het netwerkvolume: ES2004a, ES2011a, IS1008a en IS1009a, samen 66 minuten. De controlecodes zijn na de overdracht gelijk.
- **Validatieset nog dicht:** ES2006a, ES2007a, IS1006a en IS1007a. De AMI-server geeft de bestanden met tussenpozen; er zijn er nu een paar binnen.

## 1. Echte overspraak (dasspelden)

![overspraak per paar](figuren/ami-ijking/overspraak_per_paar.png)

| Vergadering | Mediaan overspraak | Spreiding tussen paren (sd) | P95 hoogste paar | Vertraging (mediaan) | Uitschieters | Onder ruisvloer |
|---|---|---|---|---|---|---|
| ES2004a | −11,5 dB | 1,8 dB | −1,3 dB | 4,4 ms | 23 / 474 stukken | 11 |
| ES2011a | −10,7 dB | 1,9 dB | +5,5 dB | 4,3 ms | 24 / 444 | 2 |
| IS1008a | −8,1 dB | 2,6 dB | −2,7 dB | 3,1 ms | 17 / 375 | 0 |
| IS1009a | −10,7 dB | 3,9 dB | +1,1 dB | 3,5 ms | 33 / 348 | 3 |

- **Niveau:** op de dasspelden is overspraak fors, ±−8 tot −12 dB in de mediaan.
- **Uitschieters:** bij korte stukken komt het lek soms boven de eigen spraak uit (P95 boven 0 dB). Dat gebeurt bij harde sprekers en wanneer iemand vooroverbuigt.
- **Bestaande overspraak in de headsets** (het groene in de grafiek): in Edinburgh ±−30 dB, in IDIAP maar ±−17 dB. De headsets zijn dus geen schone bron.
  - Daarom gebruiken de virtuele gesprekken uitsluitend headsetstukken waarin niemand anders spreekt (±0,3 s).
  - Wat er dan nog doorklinkt, is geen spraak van een ander.

## 2. Afstemming van de simulatie

![ijkrooster](figuren/ami-ijking/ijkrooster.png)

Het rooster bestond uit afstand (0,6–2,0 m) × nagalm (0,3 en 0,6 s) × dasspeld (15 en 30 cm onder de mond). Daarbij gold:
- de vertraging moet gemiddeld binnen 1 ms kloppen;
- binnen die grens wint de kleinste afwijking in overspraak.

| | Gekozen |
|---|---|
| Afstand tussen sprekers | 1,6 m |
| Nagalm (RT60) | 0,3 s |
| Dasspeld | 30 cm onder de mond |
| Verschil in versterking per kanaal | sd 1,7 dB |
| Afwijking in overspraak | 1,2 dB |
| Afwijking in vertraging | 0,5 ms |

- De eerste ronde koos 0,6 m, omdat die alleen naar de overspraak keek. Dat paste wel bij het niveau (1,0 dB), maar de vertraging was 1,25 ms tegen 3–4 ms echt. Een te dichte tafel past dus niet bij de echte opnames.
- Wat de geometrie aan spreiding tussen paren niet verklaart, wordt opgevangen door een kleine versterkingsafwijking per kanaal. Echte dasspelden zijn niet geijkt.

**Bruikbaar bronmateriaal** na de selectie per woord (geen ander binnen ±0,3 s, minimaal 0,1 s, zodat korte reacties blijven):

| Vergadering | Spreektijd | Woorden |
|---|---|---|
| ES2004a | 57 % | 63 % |
| ES2011a | 62 % | 66 % |
| IS1008a | 82 % | 86 % |
| IS1009a | 60 % | 62 % |

Wat afvalt, is overlap. Die wordt in de referentie gemarkeerd en telt bij het meten niet mee.

## 3. Wat de anti-lek doet

**Op de echte dasspelden** (annotatie als waarheid). Woordgrenzen in de annotatie liggen tientallen ms naast de werkelijkheid, dus de cijfers voor eigen spraak zijn een bovengrens. Op de simulatie, waar de waarheid exact bekend is, geeft dezelfde schatter 0–4 % waar exact 0 % weg is.

![anti-lek echt en simulatie](figuren/ami-ijking/antilek.png)

| Eigen spraak weggehaald | Echt |
|---|---|
| Spreker alleen | 0–1 % |
| Door elkaar heen | 1–11 % |
| Korte reacties (≤ 1 s) | 2–10 % |
| Zachte reacties | 4–22 % |

| Lek weggehaald | Echt |
|---|---|
| 1 andere spreker | 50–85 % |
| ≥ 2 andere sprekers | 51–87 % |

**In de virtuele gesprekken, exact gemeten** (gekozen opstelling, met per vergadering 25 ingevoegde korte reacties en 2–11 onderbrekingen):

![exact](figuren/ami-ijking/exact_simulatie.png)

- **O1** (geen overspraak in het geluid): 0,0 % eigen spraak weg in alle vergaderingen. **De anti-lek veroorzaakt zonder lek zelf geen schade.**
- **L1, spreker alleen:** 0,0 % eigen spraak weg.
- **L1, door elkaar:** 0,2–6,1 % van de eigen spraakenergie weg.
- **L1, korte reacties:** 29 van de 229 (13 %) zijn voor meer dan 30 % gedempt. Per vergadering is dat 4–18 %. Het gaat om korte reacties die midden in de beurt van een ander vallen.
- **L1, lek weg terwijl de eigenaar zwijgt:** 67–85 %.

**Bevinding voor de anti-lek (niet aangepast).** Korte reacties die over een ander heen vallen, zoals "ja" of "nee" midden in een vraag, worden in ±1 op de 8 gevallen grotendeels gedempt. Dat geldt alleen voor de kopie die naar ASR gaat, niet voor de WAV. Of de tekst daardoor ook wegvalt, moet een ASR-meting uitwijzen: L3 met en zonder lek op de export van de gehoorkamer, met een GPU. Een gemiste korte reactie is voor de doelgroep blokkerend, dus dit verdient voorrang.

## 4. Simulatie tegen werkelijkheid: voorstel A7–A9

Simulatie en echt zijn met dezelfde schatter gemeten. Per vergadering (echt / simulatie):

| Vergadering | Overspraak (dB) | Vertraging (ms) | Eigen alleen (%) | Eigen overlap (%) | Kort (%) | Zacht (%) | Lek, 1 ander (%) | Lek, ≥ 2 (%) |
|---|---|---|---|---|---|---|---|---|
| ES2004a | −11,5 / −10,6 | 4,4 / 3,8 | 0,8 / 4,5 | 10 / 15 | 8 / 12 | 22 / 25 | 85 / 73 | 87 / 71 |
| ES2011a | −10,7 / −10,5 | 4,3 / 3,8 | 1,3 / 1,1 | 11 / 26 | 10 / 22 | 7 / 29 | 60 / 70 | 76 / 75 |
| IS1008a | −8,1 / −10,8 | 3,1 / 3,8 | 0,4 / 1,8 | 1 / 10 | 2 / 9 | 5 / 30 | 56 / 75 | 58 / 75 |
| IS1009a | −10,7 / −11,1 | 3,5 / 3,8 | 0,7 / 0,0 | 5 / 2 | 8 / 4 | 4 / 4 | 50 / 69 | 51 / 90 |

**Wat de simulatie goed nadoet:**
- het overspraakniveau: per vergadering 0,2–2,7 dB verschil;
- de vertraging: 0,2–0,8 ms verschil.

**Wat ze niet goed nadoet:**
- het gedrag van de anti-lek. Het lek gaat er in de simulatie meestal makkelijker uit: gemiddeld +8 procentpunt, uitlopend van −16 tot +39.
- Zachte reacties en overlap komen er in de simulatie juist slechter af.
- Een grens van ±5 procentpunt (het oorspronkelijke A9) wordt al op de ijkset niet gehaald.
- Waarschijnlijke oorzaak: de simulatie is te statisch. Er zijn vaste posities, een gelijkzijdige tafel, een vaste kamer, en niemand beweegt of draait zijn hoofd.

**Voorstel, vast te stellen vóór de validatie:**

| | Grens per validatievergadering | Op de ijkset |
|---|---|---|
| A7 | Mediaan overspraak: \|sim − echt\| ≤ 3 dB | max 2,7 dB, gehaald |
| A8 | Vertraging: \|sim − echt\| ≤ 2 ms | max 0,8 ms, gehaald |
| A9 | Gedrag van de anti-lek: **geen grens van ±5 procentpunt**. De verschillen per categorie worden gerapporteerd. Absolute uitspraken over de anti-lek komen alleen uit echte opnames (AMI-dasspelden, later de fysieke validatie). De simulatie wordt voor de anti-lek alleen vergelijkend gebruikt: versie A tegen versie B in dezelfde scenario's, en voor exacte metingen van schade aan eigen spraak (O1/L1). | ±5 procentpunt niet gehaald |

**Alternatief voor A9:** eerst één verbeterronde aan de simulatie. Daarbij komen:
- een rechthoekige tafel zoals bij AMI (twee aan twee tegenover elkaar);
- kleine bewegingen via de dynamische akoestiek die al gebouwd is;
- dan opnieuw ijken op dezelfde 4 vergaderingen, en pas daarna A9 vaststellen (bv. ±10 procentpunt voor lek weg en eigen spraak weg).

Kosten zijn ±$0,30 aan pods en een paar uur werk. Komt het verschil daarna niet binnen ±10 procentpunt, dan blijft de simulatie voor de anti-lek alleen vergelijkend.

Het slot op de validatie (`ami_meting.py validatie`) blijft dicht tot de grenzen in `gehoorkamer/grenzen_ami.json` staan, met goedkeuring, gecommit.
