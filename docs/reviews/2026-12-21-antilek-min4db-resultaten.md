# Productverbetering 1: anti-lekvariant −4 dB / 2 dB — resultaten validatiemeting

- **Datum:** 21-12-2026
- **Status:** afgesloten 21-12-2026. Besluit opdrachtgever: −7 dB / 4 dB behouden; alleen de herleidbaarheid van het lekmodel geïmplementeerd (24826e6). Het onderzoek naar de anti-lekinstellingen is afgesloten. Vervolg: `2026-12-21-voorstel-verbetering2-verzinsels-na-demping.md`.
- **Toetskader:** `gehoorkamer/beslisregels_min4db.json` versie 2 (vastgelegd in 2e7da57 en 4c65a7a, vóór inzage).
- **Voorstel:** `docs/reviews/2026-12-21-voorstel-antilek-min4db.md`.

## 1. Conclusie

**De primaire kandidaat −4 dB / 2 dB haalt het toetskader niet.** Op de dasspeld (primair) zakt hij geaggregeerd
op G1, G2b, G3 (alle tekst), G4b en G4c, en in de modus "alleen bevestigd" ook op G2a en G4a. Alleen de WER (G5)
verbetert. **Advies: de huidige instelling (−7 dB / 4 dB) houden en −4 dB / 2 dB niet implementeren.**

De vier combinaties verklaren waarom. De twee instellingen werken tegen elkaar in:

- **De grens −4 dB** neemt meer sprekersparen mee. Dat haalt meer woorden van andere sprekers weg, maar kost op de
  nieuw behandelde kanalen duidelijk eigen spraak: op één kanaal viel 26 % van de eigen woorden weg, tegen 6 % nu.
  Dat is het risico dat bij de oorspronkelijke keuze van −7 dB al was gezien.
- **De tolerantie 2 dB** laat per moment méér open (lager = minder demping; zie de correctie in het voorstel). Daardoor
  komt er meer lek terug in de tekst (+11 %) en neemt verzonnen tekst toe.

Samen leveren ze minder winst dan de ijkingsmeting liet zien, met verlies van eigen spraak op juist de kanalen waar
de grens iets verandert.

## 2. Opzet

| | |
|---|---|
| Opnames | AMI-validatievergaderingen ES2006a, ES2007a, IS1006a, IS1007a, **volledige lengte** (16–21 min). Andere deelnemers dan de ijking. Per spreker de dasspeld (primair) en de headset. |
| Keten | Ververs-pad (`transcribe_full` + bevestigingsregel), large-v3, Engels; anti-lek alleen in de eigen kopie van de module (`gehoorkamer/antilek.py`) |
| Armen | geen · **huidig −7/4 (vergelijkingsbasis)** · **−4/2 (primaire kandidaat)** · −4/4 en −7/2 (alleen verklarend) |
| Leeswijzen | "alle" = alle tekst in het transcript; "bevestigd" = alleen tekst met vinkje |
| Hardware/tijd | 1× RTX 4090 (RunPod), 160 transcripties in 1 u 40 min; kosten ≈ $1,60 |

## 3. Primaire kandidaat −4/2 tegenover huidig −7/4 (dasspeld, geaggregeerd)

| Criterium | Grens | Alle tekst | Gehaald | Alleen bevestigd | Gehaald |
|---|---|---|---|---|---|
| G1 woorden andere spreker | ≥ 50 % minder | 3.321 → 2.207 (−34 %) | nee | 2.908 → 1.811 (−38 %) | nee |
| G2a eigen woorden weg | ≤ +1,0 pp | 8,2 → 8,7 % (+0,5) | ja | 12,7 → 14,1 % (+1,4) | nee |
| G2b idem, nieuw behandelde kanalen (5) | ≤ +2,0 pp | 8,3 → 13,1 % (+4,9) | nee | 13,3 → 22,5 % (+9,2) | nee |
| G3 gemiste uitingen | ≤ +10 % | 46 → 52 (+13 %) | nee | 63 → 68 (+8 %) | ja |
| G4a ja/nee goed→fout ≤ fout→goed | | 11 ≤ 15 | ja | 15 > 11 | nee |
| G4b goed verstane ja/nee verdwenen of andere betekenis | elk geval voorleggen | 11 gevallen | voorleggen | 15 gevallen | voorleggen |
| G4c nieuwe betekenisveranderende fouten | apart melden | 10 | melden | 1 | melden |
| G5 WER | niet hoger | 104 → 92 % | ja | 72 → 58 % | ja |

Secundair, ter informatie: korte reacties herkend 159 → 167 (alle) en 96 → 102 (bevestigd); verzonnen tekst
(zonder "you") **805 → 919 (+14 %)** in alle tekst en 27 → 30 in de bevestigde tekst.

De WER boven 100 % komt door ingevoegde woorden: lek en verzonnen tekst in stiltes. Alleen de verschillen
tussen armen zijn hier zinvol.

## 4. Per vergadering (primaire kandidaat, dasspeld)

Gehaald (✓) of niet (✗), met de belangrijkste waarde.

| Vergadering | G1 | G2a | G2b | G3 | G4a | G4b | G4c | G5 |
|---|---|---|---|---|---|---|---|---|
| ES2006a, alle | ✗ +65 % meer lek | ✓ | – | ✓ | ✓ | 1 | 0 | ✗ 46 → 55 % |
| ES2007a, alle | ✗ −35 % | ✓ | – | ✓ | ✓ | 2 | 4 | ✓ |
| IS1006a, alle | ✓ −67 % | ✗ +2,1 pp | ✗ +2,1 pp (4 kanalen) | ✓ | ✓ | 7 | 6 | ✓ 144 → 91 % |
| IS1007a, alle | ✗ −16 % | ✗ +1,4 pp | ✗ **+19,8 pp** (1 kanaal) | ✗ +33 % | ✓ | 1 | 0 | ✓ |
| ES2006a, bevestigd | ✗ +46 % meer lek | ✓ | – | ✓ | ✓ | 0 | 0 | ✗ 24,2 → 24,6 % |
| ES2007a, bevestigd | ✗ −42 % | ✓ | – | ✗ +14 % | ✓ | 4 | 0 | ✓ |
| IS1006a, bevestigd | ✓ −72 % | ✗ +5,5 pp | ✗ +5,5 pp | ✓ | ✗ 7 > 6 | 7 | 1 | ✓ 104 → 59 % |
| IS1007a, bevestigd | ✗ −18 % | ✗ +2,9 pp | ✗ **+29,1 pp** | ✗ +31 % | ✗ 4 > 1 | 4 | 0 | ✓ |

**Lokale verslechteringen:** in ES2006a wordt het lek juist groter (114 → 188 woorden) en de WER slechter. Daar
verandert de grens niets (geen nieuw behandelde kanalen), dus dit komt alleen van de tolerantie 2 dB. In IS1007a
verliest het ene nieuw behandelde kanaal een groot deel van de eigen spraak. IS1006a laat de grootste winst zien
(lek −67 %, WER 144 → 91 %), maar daar vallen ook eigen woorden weg en verdwijnen ja/nee-reacties.

## 5. De vier combinaties (dasspeld, alle tekst; tegenover huidig −7/4)

| Combinatie | Lek andere spreker | Eigen woorden weg | G2b (5 kanalen) | Gemiste uitingen | WER | Verzonnen tekst |
|---|---|---|---|---|---|---|
| geen anti-lek | 15.254 | 6,2 % | – | 43 | 256 % | 557 |
| **huidig −7/4** | **3.321** | **8,2 %** | **8,3 %** | **46** | **104 %** | **805** |
| −7/2 (alleen tolerantie) | 3.695 (+11 %) | 7,3 % | 7,6 % | 48 | 115 % | 931 |
| −4/4 (alleen grens) | 1.941 (−42 %) | 9,8 % | 14,6 % | 54 | 83 % | 769 |
| **−4/2 (kandidaat)** | 2.207 (−34 %) | 8,7 % | 13,1 % | 52 | 92 % | 919 |

Lezing:
- De **tolerantie 2 dB** spaart iets eigen spraak (−0,9 pp), maar laat meer lek door en geeft de meeste verzonnen
  tekst.
- De **grens −4 dB** haalt het meeste lek weg en verbetert de WER het meest. Maar op de nieuw behandelde kanalen
  kost hij eigen spraak (+6,3 pp) en mist hij meer uitingen (+17 %). Ook −4/4 zou G2b, G3 en G1 (−42 %, grens 50 %)
  niet halen.
- Geen enkele combinatie haalt het toetskader. −4/4 is ook geen kandidaat (vooraf vastgelegd).

**Headset** (verklarend): op de headset lekt geen paar tussen −7 en −4 dB, dus de grens verandert daar niets
(−4/4 = identiek aan huidig). De tolerantie 2 dB maakt het daar slechter: lek 602 → 734, WER 48 → 52 %.

## 6. Ja/nee-reacties (G4b en G4c)

Elke ja/nee-reactie die met de huidige instelling goed verstaan werd en in de kandidaat verdwijnt of een andere
betekenis krijgt, staat in `betekenisgevallen_D_streng_{alle,bevestigd}.csv` (lokaal; niet in Git, omdat er
AMI-tekst in staat). Per geval: vergadering, spreker, tijd, referentiebetekenis, tekst huidig/variant en
dempingsaandeel.

Eerste indeling, op basis van het dempingsaandeel van de uiting zelf:

| | Alle tekst (11) | Bevestigd (15) |
|---|---|---|
| Reactie zelf grotendeels gedempt (> 50 %) | 2 (IS1006a, beide op nieuw behandelde kanalen) | 1 |
| Niet gedempt, maar de herkenning valt anders uit (vaak "thank you" i.p.v. "okay/yeah") | 9 | – |
| Niet gedempt, maar valt uit de bevestigde tekst (13) of wordt anders herkend (1) | – | 14 |

Ongeacht de oorzaak tellen ze allemaal mee (aanvulling opdrachtgever). Eén geval verandert van "ja" naar "nee"
(IS1006a, 278 s). De meeste gevallen komen niet van het dempen van de reactie zelf, maar van een **andere
herkenning van dezelfde audio**: de demping eromheen verandert de context van het model. Dat is precies het tweede
verbeterpunt: verzonnen tekst na demping voorkomen. Het is een ketenprobleem, geen probleem van één instelling.

**G4c, nieuwe betekenisfouten:** 10 in alle tekst, waarvan 4 van "ja" naar "nee" en 6 een "ja" waar geen ja/nee
gezegd werd. Ze zitten allemaal in ES2007a en IS1006a. In de bevestigde tekst is er 1 (IS1006a, een "ja" uit een "mm huh").

De gevallen kan ik met audiofragment voorleggen. Daarvoor moet ik de dasspeldopnames van de vier vergaderingen
opnieuw ophalen (openbaar, ±0,6 GB); ze staan na de meting niet meer lokaal.

## 7. Verzonnen tekst en menselijke controle

In alle tekst stijgt verzonnen tekst met de kandidaat van 805 naar 919 fragmenten (+14 %), met −7/2 zelfs naar 931.
In de bevestigde tekst blijft het klein (27 → 30): de bevestigingsregel houdt het grootste deel tegen.

Gevolg voor de controle: het meeste verzinsel komt zonder vinkje in het transcript. De medewerker moet het herkennen
en wegstrepen. Met de kandidaat komen er over de vier vergaderingen (samen ruim een uur) 114 fragmenten bij die nagelopen moeten
worden. En
in de 9 G4b-gevallen hierboven vervangt het verzinsel een goed verstane reactie: dan ontbreekt de reactie en staat
er onzin. Dat is lastiger te zien dan een ontbrekend woord.

## 8. Advies aan de opdrachtgever

1. **−4 dB / 2 dB niet implementeren.** Hij haalt G1, G2b, G3, G4 niet en verslechtert lokaal (ES2006a, IS1007a).
2. **Huidige instelling −7 dB / 4 dB houden.** De meting bevestigt de oorspronkelijke keuze van −7 dB: tussen −7 en
   −4 dB kost demping aantoonbaar eigen spraak.
3. **Herleidbaarheid van het lekmodel** (naam, versiehash, instellingen in de Ververs-provenance) staat los van de
   variant. Je gaf er in principe akkoord op. Dit kan apart worden gebouwd, zonder het algoritme te veranderen.
4. **Volgende verbetering:** de meeste ja/nee-verliezen en de groei in verzonnen tekst komen van de herkenning rond
   gedempte stukken, niet van de demping zelf. Daarmee wordt verbeterpunt 2 (verzonnen tekst na demping voorkomen,
   tijdlijn behouden) het meest kansrijk. Dat vraagt een eigen voorstel en akkoord.

## 9. Herleidbaarheid van deze meting

- Code: `4c65a7a` (toetskader + meetcode; −4/2, −4/4 en −7/2 alleen in `gehoorkamer/antilek.py`).
- Omgeving: Python 3.11.13, vaste pakketlijst van de nulmeting, faster-whisper 1.2.1, ctranslate2 4.9.0, large-v3 float16.
- Ruwe resultaten (lokaal, buiten Git): `trivias_bench_data/ami_resultaten/min4db/min4.tgz`, sha256 begint met
  `db7934f021f02a2c`; daarin 160 transcripties, maskers en lekwinsten per vergadering.
- Analyse: `python -m gehoorkamer.asr_analyse <map>` en `python -m gehoorkamer.beslis_min4db <map>` → `analyse.json`, `beslissing.json`.
- Kosten deze fase: ijking ronde 3 ≈ $2,15, validatie simulator ≈ $0,07, deze meting ≈ $1,60; samen ≈ $4,10 van $10.
