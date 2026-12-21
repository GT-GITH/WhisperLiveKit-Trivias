# Implementatievoorstel — productverbetering 1: anti-lekvariant −4 dB

- **Datum:** 21-12-2026
- **Status:** gemeten 21-12-2026: toetskader niet gehaald, advies niet implementeren (zie `2026-12-21-antilek-min4db-resultaten.md`). De applicatie is ongewijzigd.
- **Aanleiding:** ronde 3 (`2026-12-21-ami-ronde3-asr-resultaten.md`, P3). Op dasspelden laat het huidige
  anti-lek 31 % van de tekst van andere sprekers staan. De variant "meer paren" haalt daarvan 77–83 % weg.
- **Volgorde volgens de opdrachtgever:** eerst valideren op onafhankelijke echte opnames met de volledige
  ASR-keten, dan pas het product aanpassen.
- **Beoordeling:** primair op transcriptiekwaliteit en juiste sprekerstoewijzing. Het aantal vinkjes is
  secundair.

## 1. Wat er precies verandert

| Instelling (`whisperlivekit/leak_model.py`) | Nu | Variant zoals gemeten | Betekenis |
|---|---|---|---|
| `MAX_GAIN_DB` | −7 | −4 | Ook sprekerparen die tussen −7 en −4 dB doorklinken worden behandeld |
| `TOLERANCE_DB` | 4 | 2 | Een moment blijft open (telt als eigen spraak) als het meer dan deze waarde boven het verwachte lek uitkomt. Lager = sneller open = **minder** demping per moment (gecontroleerd in `leak_model._block_masks`; een eerdere versie van dit voorstel zei het omgekeerde) |

De gemeten variant verandert **twee** instellingen tegelijk. Het voorstel hieronder meet ze ook los, zodat
we weten welke van de twee de winst geeft en welke het risico draagt. Dat extra deel is optioneel; zie §2.

**Waarom −7 nu de grens is:** bij de bouw (9729381, 7-12-2026) vielen in een nagebootste kamer met onder
meer tafelmicrofoons eigen woorden weg bij −5 dB. Dat is het belangrijkste risico en wordt apart gemeten
(criterium G2b).

## 2. Validatie op onafhankelijke echte opnames

**Opnames:**
- De vier AMI-validatievergaderingen: ES2006a, ES2007a, IS1006a, IS1007a.
- Ze zijn alleen gebruikt om de simulator te toetsen, nooit om iets aan het anti-lek of de ASR-keten te
  kiezen. Hun deelnemers overlappen niet met de ijkset.
- Voorstel: de **volledige lengte** ophalen. Nu staan alleen de eerste 10 minuten lokaal; volledig geeft
  ongeveer 2–3× zoveel korte reacties.
- Lukt de download niet (de Edinburgh-server geeft vaak 503), dan gebruiken we de 10 minuten die er al
  zijn.

**Verwerking:** volledig Ververs-pad, dezelfde opzet als ronde 3 (`gehoorkamer/asr_meting.py`, large-v3,
Engels):

| Arm | Instelling | Nodig? |
|---|---|---|
| geen | zonder anti-lek | ja (referentie) |
| huidig | −7 dB / 4 dB | ja |
| variant | −4 dB / 2 dB (zoals gemeten) | ja |
| alleen grens | −4 dB / 4 dB | optioneel: laat zien welke instelling de winst geeft |

- **Microfoons:** dasspeld (primair: het dichtst bij de productieopstelling) en headset (ter controle).
- **Uitvoer:** beide leeswijzen, "in transcript" en "met vinkje", plus de analyse van ronde 3 (sprekers,
  korte reacties, betekenis, gemiste uitingen, verzinsels).

**Beslisregels.** Deze worden vastgelegd en gecommit vóór de meting, net als `grenzen_ami.json`. Ze gelden
voor de variant tegenover "huidig", op dasspelden, over alle vier de vergaderingen:

| | Criterium | Grens | Gemeten in ronde 3 (ijkset) |
|---|---|---|---|
| G1 | Woorden van een andere spreker | ≥ 50 % minder | −77 % / −83 % |
| G2a | Eigen woorden weg | hoogstens +1,0 procentpunt | +0,2 / +0,6 |
| G2b | Eigen woorden weg op de kanalen waar een nieuw behandeld paar (−7 tot −4 dB) aan de ontvangende kant zit | hoogstens +2,0 procentpunt | nog niet apart gemeten |
| G3 | Gemiste uitingen (≥ 3 woorden) | hoogstens +10 % ten opzichte van huidig | 33 → 24 / 39 → 37 |
| G4a | Ja/nee-reacties: van goed naar fout verstaan | niet meer dan van fout naar goed | 7 tegen 48 (ten opzichte van geen anti-lek) |
| G4b | Goed verstane ja/nee die verdwijnt door volledige demping van de reactie zelf | 0. Elk geval leg ik met audiofragment aan jou voor; jij oordeelt | 0 |
| G5 | WER, in transcript en met vinkje | niet hoger | 108 → 63 / 89 → 39 |

- **Secundair, alleen rapporteren:** vinkjes, verzinsels, rekentijd en hardware.
- **Headset:** dezelfde maten, ter informatie.
- **Kanttekening bij de ijkcijfers:** die komen van de ijkset. De cijfers in de laatste kolom staan in de
  volgorde in transcript / met vinkje en zijn alleen indicatief.

**Kosten en tijd:**
- GPU-pod RTX 4090 ($0,89/u), ongeveer 2 uur inclusief installatie: ≈ $1,80. Het restbudget van deze fase
  is ≈ $7,50.
- Analyse en rapport: ongeveer een halve dag.

## 3. Implementatie in het product (alleen bij "go")

1. **`leak_model.py`:** de instellingen aanpassen naar de gevalideerde waarde(n), met in het commentaar de
   meting en de datum. De live-light-versie (`web_trivias/leak_gate.js`, grens −6 dB) blijft ongewijzigd.
   Live is alleen voor het overzicht tijdens het gehoor; aanpassen daarvan is een aparte afweging met een
   eigen meting.
2. **Herkomst vastleggen (ADR-001, invariant 6):** de Ververs-herkomst per kanaal (`meta.json` →
   `refresh`) legt nu alleen `anti_leak_suppressed_pct` vast. Toevoegen: `anti_leak` met de naam en versie
   (hash) van het lekmodel en de gebruikte instellingen. Dan blijft altijd na te gaan welke instelling een
   transcript maakte, ook na deze wijziging.
3. **Bestaande sessies:** blijven zoals ze zijn. Een nieuwe Ververs gebruikt de nieuwe instelling en legt
   die vast. Ik stel geen automatische herberekening en geen "verouderd"-melding voor. Dit is een keuze,
   geen noodzaak: als je wilt, kan een gewijzigde lekmodelversie het definitieve transcript als verouderd
   markeren, zoals nu al bij een gewijzigde tijdlijn.
4. **Tests:**
   - `tests/test_leak_model.py`: een paar op −5 dB wordt nu behandeld, en eigen spraak bij zo'n paar blijft
     staan;
   - `tests/test_gehoorkamer.py` en de bestaande e2e-toetsen (`room_test.py`, `ami_test.py`) op de pod;
   - tot slot een echte Ververs op een opgenomen testsessie.
5. **Documentatie:** CLAUDE.md (Refresh-paragraaf) en de tabel met bekende gaten in ADR-001 bijwerken.

Inspanning: ongeveer een halve dag bouwen en testen, plus één testronde op de pod.

## 4. Risico's

| Risico | Kans | Gevolg | Maatregel |
|---|---|---|---|
| Eigen woorden vallen weg bij paren tussen −7 en −4 dB (eerder gezien in een nagebootste kamer) | middel | eigen spraak kwijt | G2b apart meten; de optionele arm laat zien of de grens of de tolerantie de oorzaak is |
| Grensvlakmicrofoons lekken sterker dan dasspelden, waardoor meer paren in het nieuwe bereik vallen (ADR-002) | middel–hoog | groter effect, positief én negatief | AMI-validatie is een algoritmetoets. In de fysieke validatie (ADR-002) is deze variant een verplichte arm, vóór een hardwareadvies |
| Meer gedempte stilte, dus meer verzinsels ("thank you") | hoog (ronde 3: +268 per 4,4 u, bijna alle zonder vinkje) | meer onbevestigde ruis in het transcript | Productverbetering 2 (verzinsels na demping voorkomen) lost dit structureel op; tot dan rapporteren |
| Korte reacties raken hun vinkje kwijt door de regel "los fragment" | hoog | meer luisterwerk | Productverbetering 3; vinkjes zijn hier secundair |
| Te weinig "nee" in AMI om ontkenningen te beoordelen | zeker | blinde vlek | Nederlandse spraak (CGN, vanaf 4 jan 2027) en de fysieke validatie |

## 5. Aanvullingen van de opdrachtgever (21-12-2026, vastgelegd vóór inzage van de resultaten)

- **Vier combinaties** van grens en tolerantie: −7/4 (huidig), **−4/2 (primaire kandidaat)**, −4/4 en −7/2. De
  laatste twee dienen alleen ter verklaring van de effecten; ze zijn geen kandidaat.
- **G4a** vergelijkt met de huidige instelling, net als de andere criteria.
- **G4b:** elke ja/nee-reactie die met de huidige instelling goed verstaan werd en in de variant verdwijnt of van
  betekenis verandert, wordt afzonderlijk voorgelegd, ongeacht de technische oorzaak.
- **G4c (nieuw):** nieuwe betekenisveranderende fouten worden afzonderlijk gerapporteerd.
- **Per vergadering én geaggregeerd**, zodat lokale verslechteringen zichtbaar blijven.
- **Verzonnen tekst:** de toename gaat expliciet mee in het implementatieadvies, inclusief de gevolgen voor
  menselijke controle.
- **Herleidbaarheid** (§3, punt 2): akkoord in principe. Bestaande sessies worden niet automatisch opnieuw
  verwerkt of als verouderd gemarkeerd.
- **Besluit** over implementatie neemt de opdrachtgever na de resultaten.

Vastgelegd in `gehoorkamer/beslisregels_min4db.json` (versie 2).

## 6. Oorspronkelijke vraag om akkoord

Akkoord op:
1. de beslisregels G1–G5;
2. de meting (≈ $1,80), met of zonder de optionele arm;
3. bij "go": de implementatie volgens §3.
