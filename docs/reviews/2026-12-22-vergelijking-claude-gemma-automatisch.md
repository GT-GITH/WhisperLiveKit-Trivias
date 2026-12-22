# Waar blijft het herstel? Claude Opus 5.5 en Gemma 4 31B met dezelfde regels (2026-12-22)

Alleen bestaande antwoorden opnieuw doorgerekend: geen modelaanroep, geen pod, niets gebouwd.
Script: `tests/e2e/context_modellen.py`; tellingen: `nulmeting-2026-12-20/modellen-cijfers.json`.
Dezelfde testset (236 uitingen uit drie synthetische gehoren, 41 ernstig afwijkend, plus 40 controle-uitspraken
die juist moeten blijven), dezelfde beoordeling ("juist" = dichter bij het script, zoals in fase 0) en dezelfde
beslisregels voor beide modellen. Claude: de antwoorden uit het contextexperiment (ronde 1 heeft zin én
omgeving; rondes 2 en 3 alleen omgeving). Gemma 4 31B met nadenken: drie rondes, telkens zin én omgeving.

## 1. Je herinnering klopt

- **Signaleren:** Claude (omgeving) gaf bij 40 van de 41 ernstige uitingen een voorstel; Gemma bij 36–40.
- **Herstellen als je alles zou overnemen:** Claude 36–38 van 41, Gemma 27–30.
- **47 van 47:** klopt als telling (zie §4), maar betekent minder dan het lijkt.

Het verschil met "2–3 van 41" zit dus niet in één oorzaak. Het grootste deel komt van onze eigen regels, een
kleiner deel van het model.

## 2. De vergelijkende tabel

Per regel: ernstige uitingen **hersteld / blijvend** (van 41), **nieuwe betekenisfouten**, en **correcte
uitspraken ten onrechte veranderd** (controleset + gewone uitingen waarin iets werd veranderd zonder iets te
herstellen). Claude = ronde 1; Gemma = ronde 1 / 2 / 3.

| Beslisregel voor automatisch toepassen | Claude hersteld / blijft | Gemma hersteld / blijft | Nieuwe fout Claude · Gemma | Ten onrechte veranderd Claude · Gemma |
|---|---|---|---|---|
| 1. Alles automatisch | **38** / 3 | **30 / 27 / 28** · 11–14 blijft | 0 · 1 / 1 / 2 | **6** (5 controle) · 8 / 9 / 5 |
| 2. Alleen zin = omgeving (alle categorieën) — de "47 van 47" | **32** / 9 | **18 / 15 / 16** | 0 · 1 / 1 / 1 | 0 · 2 / 2 / 1 |
| 7. Zin = omgeving, alleen ontkenning, persoon en getal uitgesloten (woordvorm en namen mogen) | **30** / 11 | **18 / 15 / 16** | 0 · 1 / 1 / 1 | 0 · 2 / 2 / 1 |
| 3. Zin = omgeving, niets kritieks (namen mogen) | 19 / 22 | 8 / 8 / 8 | 0 · 0 | 0 · 1 |
| 4. Ruimere regel: betekenis + zin = omgeving | 11 / 30 | 4 / 4 / 6 | 0 · 0 | 0 · 1 |
| 5. Strenge regel A (4 + geen risicowoord + één woord + klankgelijkenis) | **6** / 35 | **2 / 2 / 3** | 0 · 0 | 0 · 0 / 1 / 1 |
| 6. Alleen kritiek uitsluiten, geen zin-eis | 24 / 17 | 18 / 17 / 16 | 0 · 0 | 5 (4 controle) · 6 / 6 / 4 |

Claude rondes 2 en 3 (alleen regel 1 en 6 te berekenen): alles automatisch 37 en 36 hersteld, 1 nieuwe fout in
ronde 3, 9 ten onrechte veranderd (8 in de controleset). Regel 6: 22 en 23 hersteld.

## 3. Waar het verlies zit

Waterval van 41 naar regel A, regels in vaste volgorde toegevoegd (verlies per stap):

| Stap | Claude | Gemma (r1 / r2 / r3) | Oorzaak |
|---|---|---|---|
| Niet hersteld, zelfs als alles wordt overgenomen | 3 | 11 / 14 / 13 | **taalmodel** |
| Eis zin = omgeving | −6 | −12 / −12 / −12 | **vooral taalmodel**: Gemma vindt met alleen de zin veel minder dan met omgeving, dus de twee lezingen komen minder vaak overeen |
| Geen kritiek (vooral *woordvorm*) | −13 | −10 / −7 / −8 | **onze regel** |
| Geen namen | −8 | −4 / −4 / −2 | **onze regel** |
| Geen risicowoord | −1 | −1 / −1 / −1 | onze regel |
| Eén woord + klankgelijkenis | −4 | −1 / −1 / −2 | onze regel |
| **Over: regel A** | **6** | **2 / 2 / 3** | |

Samengevat, van de ≈36 ernstige fouten die Claude met alles automatisch méér herstelt dan regel A bij Gemma:

- **≈10 door het taalmodel** (Claude 38 tegenover Gemma ≈28 bij alles automatisch), plus **≈6 extra** doordat
  Gemma's zin- en omgevingslezing minder vaak overeenkomen. Samen ≈16.
- **≈20 door onze eigen veiligheidsregels**: ≈6 door de eis zin = omgeving (verliest Claude ook) en ≈14 door de
  uitsluitingen, vooral door twee regels:
  - **woordvorm** (Turkse uitgangen zoals *doğdu → doğdum*, *edildi → edildim*, *görevisiyim → görevlisiyim*):
    bij beide modellen de grootste groep herstellende voorstellen (Claude 13+2, Gemma 12+2 bij de ernstige
    uitingen);
  - **namen** (plaatsnamen als *Ismeer → İzmir*, *Eskizeheer → Eskişehir*, organisaties als *Biloc → ByLock*):
    Claude 11+3, Gemma 5+2.

Juist die twee groepen staan in jouw opdracht als risicovol ("betekenisdragende vervoegingen en uitgangen",
"namen en plaatsnamen"). Dat is terecht voor een deel: *doğdu → doğdum* is "hij/zij werd geboren" → "ik werd
geboren", een persoonswissel. Maar het betekent ook dat bijna alle herstelwinst in het Turks in die twee groepen
zit. Hoeveel je wint, hangt dus vooral af van hoe je die twee groepen behandelt, niet van het model.

Ter controle, één regel tegelijk weglaten uit regel A (de rest blijft):

| Weggelaten | Claude hersteld | Gemma hersteld |
|---|---|---|
| (niets: regel A) | 6 | 2 / 2 / 3 |
| zin = omgeving | 7 | 5 / 4 / 4 |
| geen kritiek | 13 | 8 / 6 / 9 |
| geen namen | 12 | 5 / 5 / 5 |
| geen risicowoord | 6 | 2 / 2 / 3 |
| één woord + gelijkenis | 10 | 3 / 3 / 5 |

## 4. Wat "47 van 47" precies betekende

- **Wat het is:** Claude, ronde 1. Twee losse vragen per uiting: alleen de zin, en de zin met omgeving. Zin deed
  56 voorstellen, omgeving 60. **47 waren letterlijk gelijk**, en die 47 waren allemaal juist volgens het script.
  Ze herstelden 32 van de 41 ernstige uitingen (regel 2 in de tabel reproduceert dat exact), zonder dat één
  controle-uitspraak veranderde.
- **Wat het niet is:**
  - **Eén model, één ronde.** Claude r2 en r3 hebben geen zin-variant; herhaalbaarheid is dus niet gemeten.
  - **Niet overdraagbaar naar Gemma.** Met dezelfde regel doet Gemma 28–30 gelijke voorstellen, waarvan 25–26
    juist, 1 met een nieuwe betekenisfout (in alle drie de rondes) en 1–2 die correcte uitingen veranderen.
  - **Niet onafhankelijk.** Script, categorieën, controleset en beoordelaar komen allemaal uit dezelfde
    voorbereiding; de gehoren zijn synthetisch.
  - **Juist volgens het script, niet volgens de audio.** Zie §5.
  - **Klein:** 47 voorstellen zonder fout sluit niet uit dat in de praktijk 1 op de 15 fout gaat.

## 5. Juist volgens het script tegenover juist volgens de audio

Van de 15 Turkse fragmenten die jij hebt beluisterd (14 daarvan ernstig), hoorde je in 8 wat de ASR schreef en
in 7 wat het script zegt. De computerstem sprak dus soms niet uit wat in het script stond, en Whisper schreef
correct op wat er klonk.

| | Beluisterd en toegepast | Audio = voorstel | Audio = herkende tekst |
|---|---|---|---|
| Claude, de 47 gelijke voorstellen | 10 | **4** | **6** |
| Claude, alles automatisch | 14 | 7 | 7 |
| Gemma, gelijke voorstellen (r1 / r2 / r3) | 7 / 6 / 6 | 2 / 2 / 3 | 5 / 4 / 3 |
| Regel A (beide modellen) | 0 | – | – |

Dus: van de 47 "juiste" voorstellen zijn er 10 tegen de audio te toetsen, en daarvan klopten er 6 **niet** met
wat er werkelijk klonk. Overeenstemming tussen zin en omgeving filtert dat niet weg, en kan het ook niet: beide
lezingen kiezen het woord dat in de context past, niet het woord dat gesproken is. Op deze synthetische set komt
dat door de computerstem. Bij echte sprekers kan het ook voorkomen (versprekingen, dialect), en dan is het
precies het verschil dat ADR-001 wil bewaren. Regel A is hier "veilig" vooral omdat hij geen van die gevallen
raakt; met zo weinig toepassingen bewijst dat niets.

Gevolg: **geen enkel getal in dit document is gemeten tegen de audio, behalve deze 15.** Script-juist is een
bovengrens voor audio-juist.

## 6. Wat dit betekent voor je doel

Je doel is het totaal aan ernstige fouten zo laag mogelijk, met behoud van de verklaring. Drie dingen volgen
uit de cijfers:

1. **Automatisch toepassen is niet de enige weg naar minder fouten.** In advies-modus staan Claude's 40 en
   Gemma's 36–40 signaleringen gewoon als aandachtspunt in beeld; wat de medewerker overneemt of zelf verbetert,
   is ook hersteld. De strenge regel A schakelt die winst niet uit, hij bepaalt alleen hoeveel ervan zonder
   handeling gebeurt. Wat regel A laat liggen, gaat naar de medewerker, niet verloren.
2. **De grootste hefboom voor automatisch herstel zijn onze eigen regels** (≈20 van de ≈36, waarvan ≈12 door
   woordvorm en namen en ≈6 door de eis zin = omgeving), niet het model (≈16). Regel 7 (alleen ontkenning, persoon en getal uitsluiten) haalt bij Claude 30 van 41 en
   bij Gemma 15–18, met 0 controlewijzigingen, maar met de nieuwe betekenisfout van Gemma en met 6 van 10
   beluisterde toepassingen die tegen de audio ingaan.
3. **Het modelverschil is reëel maar niet beslissend.** Gemma herstelt ≈10 minder als alles wordt overgenomen,
   en zijn zin- en omgevingslezing komen veel minder vaak overeen (bij de herstellende voorstellen over
   betekenis: 5 van 14 tegenover Claude 12 van 15). Dat laatste maakt "zin = omgeving" bij Gemma een duur filter.

Wat ik daaruit **niet** concludeer: dat woordvorm en namen automatisch mogen. Het voorbeeld *doğdu → doğdum*
(persoonswissel) en de 6 van 10 tegen de audio laten zien dat juist daar de verklaring verschuift. Een
tussenweg die op deze data te verkennen is, zonder nieuwe meting:

- woordvorm alleen automatisch als de **persoon en de ontkenning gelijk blijven** (alleen spelling/klank van de
  uitgang, bijvoorbeeld *görevisiyim → görevlisiyim*), en anders voorleggen;
- namen alleen automatisch als de naam **elders in hetzelfde gehoor** door dezelfde of een andere spreker al zo
  voorkomt, en anders voorleggen.

Of dat op deze set iets oplevert, kan ik op dezelfde bestaande antwoorden doorrekenen. Het blijft gemeten tegen
het script; tegen de audio kan het pas in fase 3.

## 7. Beperkingen

- Synthetische spraak, drie gehoren, 41 ernstige gevallen; Claude met zin-variant maar één ronde.
- "Ten onrechte veranderd" telt bij gewone uitingen alleen wijzigingen zonder herstel in uitingen zonder ernstige
  afwijking; kleine afwijkingen kunnen meetellen.
- De watervalverdeling hangt af van de volgorde; de tabel "één regel weglaten" is de controle daarop.
- Rekentijd: Claude in de cloud; Gemma ≈21 min per gehoorUUR op een L40S voor omgeving alleen. Zin = omgeving
  vraagt een tweede vraag per beurt (korter, niet gemeten).
