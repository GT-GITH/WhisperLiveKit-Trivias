# AMI-ijking van de virtuele gehoorkamer: meetplan (21-12-2026)

Akkoord van de opdrachtgever op 21-12-2026. Er draait geen GPU en er komt geen ASR aan te pas. De applicatie en het anti-lekalgoritme blijven ongewijzigd. Alle audio staat buiten git.

## Data

- **Bron:** AMI Meeting Corpus, licentie CC BY 4.0. Gebruikt worden de handmatige annotaties 1.6.2 (sha256 `b56e5bab…f9d`), plus per vergadering 4 headsets en 4 dasspelden.
- **Omvang:** de ijkset ±1,1 GB (volledige vergaderingen), de validatieset ±0,6 GB (de eerste 10 minuten per kanaal, opgehaald via een HTTP-bereikverzoek). Alles staat in `~/trivias_bench_data/ami_bron/`. De hashes staan in `audio_hashes.json`.

Herzien op 21-12-2026 op verzoek van de opdrachtgever. De vergaderingen die al op het RunPod-netwerkvolume staan, worden de ijkset. De nog op te halen vergaderingen worden de onafhankelijke validatieset.

| | Edinburgh | IDIAP | Herkomst |
|---|---|---|---|
| **IJking** | ES2004a (2 v, 2 m; 17 % overlap), ES2011a (4 v; 15 %) | IS1008a (2 v, 2 m; 5 %), IS1009a (4 v; 15 %) | netwerkvolume, volledige vergaderingen, via de S3-API |
| **Validatie** | ES2006a (3 v, 1 m; 10 %), ES2007a (2 v, 2 m; 11 %) | IS1006a (1 v, 3 m; 24 %), IS1007a (4 m; 16 %) | officiële AMI-server, eerste 10 minuten |

- **Gescheiden op deelnemer:** ijking en validatie hebben geen deelnemer gemeen. Dat is gecontroleerd met `ami.deelnemers_gescheiden()`.
- **TNO (TS) valt af:** die vergaderingen hebben geen dasspelden.
- **Uitgesloten volgens de AMI-lijst met opnameproblemen:**
  - ES2002a: een headset werd niet goed gedragen;
  - ES2005a: het begin van de vergadering ontbreekt.
- **Twee ruimtes:** beide zitten aan elke kant. Een derde ruimte met dasspelden bestaat in AMI niet.

## Metingen (`gehoorkamer/ijking.py`, `ami_meting.py`)

1. **Overspraak per microfoonpaar (12 paren per vergadering), op de echte dasspelden.**
   - Per solo-stuk (≥ 0,5 s, niemand anders binnen ±0,3 s) het niveau na aftrek van de ruisvloer.
   - Per paar: gemiddelde, spreiding, mediaan, P90, P95 en uitschieters (Tukey). Stukken onder de ruisvloer worden apart geteld.
   - De vertraging per paar met GCC-PHAT.
2. **Bestaande overspraak in de headsets**, op dezelfde manier gemeten. Dat zijn de bronopnames van de virtuele gesprekken.
   - Daarom gebruiken de virtuele gesprekken alleen headsetfragmenten waarin niemand anders spreekt (±0,3 s).
   - Wat dan nog lekt, is geen spraak van een ander. De headsetmeting laat zien hoe groot het lek zou zijn als je dat niet deed.
3. **Anti-lek (`whisperlivekit/leak_model.py`, ongewijzigd) op de echte dasspelden.** Gemeten:
   - eigen spraak die onterecht wegvalt: als de eigenaar alleen spreekt, en als er door elkaar gesproken wordt;
   - korte reacties (≤ 1 s) en zachte reacties (≥ 6 dB onder de mediaan van die spreker);
   - lek dat wegvalt: bij 1 andere spreker, en bij ≥ 2 anderen tegelijk.
   - Op echte opnames is de annotatie de waarheid. Woordgrenzen zitten tientallen ms naast de werkelijkheid, dus deze cijfers zijn een bovengrens.
4. **Virtuele gesprekken.**
   - De zuivere headsetfragmenten blijven op de oorspronkelijke tijdlijn.
   - Ze worden gerenderd in de standaardopstelling (dasspeld per persoon), over een rooster van afstand (0,8–2,0 m) × nagalm (0,3–0,8 s).
   - De ruis volgt de gemeten signaal-ruisverhouding van de echte dasspelden.
   - Er wordt dezelfde schatter gebruikt als op de echte opnames, zodat echt en simulatie op dezelfde manier gemeten worden.
   - Gekozen wordt de opstelling met de kleinste gemiddelde afwijking van de mediaan van de overspraak.
   - Op die opstelling meten we de anti-lek op twee manieren: met de schatter (vergelijkbaar met echt) en exact uit de losse onderdelen. Dat laatste gebeurt in de condities L1 en O1.
5. **Bruikbaarheid:** per vergadering hoeveel spreektijd en hoeveel woorden na de selectie overblijven, en waarom de rest afvalt.

## Volgorde voor de acceptatiegrenzen

1. IJking draaien, resultaten en grafieken bekijken.
2. Ik stel A7–A9 voor met een onderbouwing uit de ijking. De opdrachtgever beslist.
3. De vastgestelde grenzen gaan in `gehoorkamer/grenzen_ami.json`, met `goedgekeurd_door` en `goedgekeurd_op`, en worden gecommit.
4. Pas dan de validatie. `ami_meting.py validatie` weigert te draaien als:
   - het bestand niet ongewijzigd in git staat;
   - het niet is goedgekeurd.
5. De validatie wordt eenmalig gedraaid en ongeacht de uitkomst gerapporteerd. Een nieuwe poging vraagt nieuwe vergaderingen.

## Beperkingen

- AMI is Engels en een vergadering, geen gehoor. Beide zijn voor overspraak en akoestiek ondergeschikt; het gaat hier om het geluid.
- De AMI-dasspelden zijn draadloze omni-microfoons (MKE 2-EW) aan de kleding. Dat is een redelijke benadering van onze opstelling, maar niet dezelfde.
- De simulatie heeft een rechthoekige kamer en een vaste tafelopstelling. Dat AMI-sprekers bewegen, zit er niet in.
- 10 minuten per vergadering: de spreiding per paar berust op tientallen solo-stukken, niet op honderden.
