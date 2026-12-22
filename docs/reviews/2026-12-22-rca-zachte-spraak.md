# Oorzaakanalyse zachte, afgewende spraak — "Heel stroperig, kijk je mee?"

Datum: 22-12-2026 · Status: **analyse + advies, geen functionele wijziging**
Testcase: eigen opname van de gebruiker, sessie `f880180d…`, kanaal employee (ingebouwde pc-microfoon,
niet naar de microfoon gericht). WAV sha256 `0d008f57fbd71d2e93837b8a0f17b6827dbd2c54118323bf543cf1c9cf6b4863`,
402,1 s, 16 kHz mono. Audio en uitvoer staan alleen op het podvolume (`/workspace/rca/`), niet in Git.
Scripts: `2026-12-22-rca-zachte-spraak/` (`rca_kijkhier.py`, `rca2.py`, `rca3.py`).
Hardware: NVIDIA L4. Model large-v3 float16, beam 7, temperatuur 0, geen prompt, taal nl — identiek
aan de Ververs-run `r20261222T092914Z-f836f0`.

## 1. Wat er gezegd is en wat Trivias ervan maakte

Gezegd, rond 193–206 s (bevestigd door de gebruiker): *"…live transcriptie aan het testen en gaat
allemaal heel stroperig. Kijk je mee in de logs?"*

| Bron | Uitvoer in 193–206 s |
|---|---|
| Trivias Ververs, definitief | `test` (196,73–197,53) · `En strook.` (200,51–201,33) · `Kijk hier.` (203,00–203,90); alle drie aandachtspunt (`tweede_luisterronde`) |
| Trivias incrementeel | `Acha.` (197,9–199,1) · `Kijk hier.` (202,95–204,21) |
| Live | niets: de live-spraakdetectie meldde 100% stilte van 171 tot 211 s |
| **Kaal Whisper, heel bestand, zonder VAD** | `live transcriptie aan het testen en gaan we al heel stroberig, kijk je mee in de logs.` (193,4–205,7; woordkans meestal 0,9+) |
| Kaal Whisper, alleen 198–208 s | `En ga al heel stroberig, kijk je mee in de nacht.` |
| Kaal Whisper, clip 200–206 s | `Heel stroberig, kijk je mee in de locht.` |

Het model zelf verstaat de uiting dus grotendeels. De informatie gaat verloren in onze keten, vóór
het model.

## 2. De keten stap voor stap (aangetoond, nagespeeld met dezelfde code)

De naspeling gaf exact dezelfde regio's, clips, segmenten en tijden als de echte run.

1. **WAV.** De opname is compleet. Van 194,0 tot 205,7 s ligt de energie in het spraakbereik
   (300–3400 Hz) doorlopend **8–17 dB boven de ruisvloer**; vanaf 206,5 s valt ze terug naar de
   vloer. Er is geen oversturing.
2. **Browser.** Automatische versterking, ruisonderdrukking en echo-onderdrukking staan bewust uit
   (`app.js`). Resamplen gebeurt met een polyfase-filter met afsnijding op 7,5 kHz en raakt het
   spraakbereik niet; `test_browser_echt` controleert dat de WAV byte-gelijk is aan wat de pagina
   stuurt.
3. **Anti-lek.** Niet van invloed. Live stond `gate_dicht=0%`; bij Ververs
   `anti_leak.toegepast=false` ("één kanaal").
4. **Spraakdetectie, hoofdpass (Silero ≥ 0,5).** Geen enkel frame tussen 170,7 en 217,2 s haalde
   de drempel; de hoogste waarde was **0,45**. Er is dus geen decodeerclip voor deze 13 s spraak.
   Daarmee is het grootste deel van de zin weg zonder enig spoor.
5. **Dekkingscontrole (Silero ≥ 0,35).** Vond drie snippers echte spraak van **0,06 s, 0,10 s en
   0,26 s**. Met marge worden dat drie losse stukken: 196,78–197,65, 200,56–201,46 en
   202,77–203,82. Elk stuk werd als **aparte clip** gedecodeerd (± 0,2 s): 196,58–197,85,
   200,36–201,66 en 202,57–**204,02**.
6. **Aan Whisper aangeboden audio.** faster-whisper knipt per clip de audio af op het clipeinde
   (`segment_size = min(…, seek_clip_end − seek)`). Whisper hoorde dus nooit wat na 204,02 s kwam
   ("…je mee in de logs"), en elke clip was te kort voor context.
7. **Ruwe uitvoer.** `Kijk`: 202,85–203,45, kans 0,76. `hier.`: 203,45–203,75, kans 0,35. Met de
   clip verlengd tot 206 s (variant D) wordt het `Kijk je mee in de locht.`.
   **Het afgekapte clipeinde is daarmee de aangetoonde oorzaak van "hier" in plaats van "je mee"
   en van het eind op 203,9 s.**
8. **Nabewerking.** `refine_segments` verschuift woordtijden 0,15 s (LEAD_S): 203,75 wordt 203,90.
   Het splitsen op woordgaten veranderde hier niets.
9. **Keuring.** `coverage_redecode` maakt het een aandachtspunt (`tweede_luisterronde`); `test` is
   daarnaast `likely_noise`. Dat werkte zoals ontworpen: de drie stukken waren als onzeker
   herkenbaar.
10. **Afspeelvenster.** Segment ± 0,25 s = 202,75–204,15 s. Een afgeleide van stap 6–8; daardoor
    hoor je het einde van de zin niet.

## 3. Is het "een zacht signaal"? Deels — onderbouwing

| Opname | Spraakbereik p90 | SNR spraakbereik | Energie < 300 Hz | Frames Silero ≥ 0,5 |
|---|---|---|---|---|
| Deze opname (hele sessie) | −57,9 dB | 21,8 dB | **96%** | 20,8% |
| AMI dasspeldmicrofoon (echte vergadering, 600 s) | −61,2 dB | 18,9 dB | 67% | 38,5% |
| Echte Turkse spraak (live_tr_youtube) | −42,1 dB | 33,9 dB | 34% | 36% |
| e2e nl_basis (TTS) | −27,7 dB | 92 dB | 29% | 58% |

- **Aangetoond:** over de hele opname is het spraakniveau vergelijkbaar met de AMI-dasspeld, waarop
  de keten goed werkt.
- **Aangetoond:** binnen de gewone clips heeft Trivias evenveel woorden als kaal Whisper.
- **Aangetoond:** het verlies zit volledig in stukken die de spraakdetectie niet als spraak zag:
  29 woorden van kaal Whisper vallen buiten elke detectie. Voorbeelden naast deze zin: "Niet"
  (147,5), "Nee," (160,9), "Niet klomp" (242,6) en "verbeteringen want" (256–266).
- **Aangetoond:** dit fragment is 5–15 dB zachter dan de rest van de spraak van dezelfde persoon.
  Dat past bij het wegdraaien van de microfoon.
- **Aangetoond:** een kopie met hoogdoorlaat 150 Hz verhoogt de hoogste Silero-waarde in het
  fragment van 0,45 naar 0,65. Met hoogdoorlaat plus 12 dB wordt 202,74–205,2 s gewone spraak. Op
  AMI en YouTube komt er 2–7% spraaktijd bij, op muziek niets. Of dat meer verzinsels geeft, is
  **niet** gemeten.
- **Vermoeden:** het sterke laagfrequente geluid van de pc (ventilator of brom; 96% van de energie)
  drukt Silero's oordeel bij zachte spraak. Ondersteund door het hoogdoorlaateffect, niet sluitend.
- **Vermoeden:** het begin van de zin (193–200 s) is ook na filtering en versterking voor Silero
  nauwelijks spraak, terwijl de energie in het spraakbereik er duidelijk is. Silero lijkt voor
  zachte, afgewende spraak structureel ongevoelig. Een detector op energie in het spraakbereik ziet
  het wel.

**Conclusie.** Het zachte signaal is de aanleiding. De oorzaak van het **ongemerkte** verlies zit in
Trivias: de keten laat alleen Silero bepalen wat Whisper hoort. De dekkingscontrole hakt een
doorlopende uiting in snippers van een seconde en sluit het einde van de zin uit, terwijl het model
de uiting met context wel verstaat.

**Model- en opnamegrenzen.** Ook met volle context hoort Whisper hier "stroberig" en "locht/nacht".
Bij dit signaal blijft herkenning dus foutgevoelig; dat lost geen keten op. Kaal Whisper zonder
spraakdetectie is geen alternatief: het verzon op dezelfde opname een herhaling van 222 woorden en
"Dank u wel." in stilte.

## 4. Verbeteradvies (geprioriteerd)

Uitgangspunten: alles op een afgeleide kopie, de WAV blijft ongewijzigd, tijden blijven kanaaltijd.
Nieuwe tekst uit deze routes blijft altijd "aandacht" (nooit automatisch geaccepteerd). Waar de
hoofdpass al tekst heeft, verandert niets, zodat goede opnames identiek blijven.

| # | Verbetering | Pakt aan | Risico | MVP? |
|---|---|---|---|---|
| **1** | **Dekkingsstukken als één uiting decoderen.** Aanwijzingen die minder dan ~2 s uit elkaar liggen samenvoegen (zoals de hoofdpass met MERGE_GAP_S), en het clipeinde laten doorlopen zolang de energie in het spraakbereik boven de ruisvloer blijft, begrensd door de volgende tekst. | afgekapt einde, losse snippers, laatste lettergrepen | klein: alleen de dekkingsroute, uitvoer blijft aandacht. Wel meer kans op tekst over geluid, en die is te meten. | **ja** |
| **2** | **Geen stil verlies: tweede aanwijzing op energie in het spraakbereik** (boven de lokale ruisvloer, minimale duur). Waar zo'n stuk na alle passes geen tekst heeft: decoderen als dekking (zoals 1). Komt er niets uit, dan een zichtbare markering `[mogelijk onverstaanbare spraak]` met nieuwe reden `geluid_zonder_tekst`, oordeel aandacht en herkomst markering. | ongemerkt ontbrekende tekst, zachte en wegstervende spraak | middel: deuren en typen geven ook energie. Daarom altijd aandacht, nooit een vinkje, en eerst meten op de stresssets. | **ja** (markering), decoderen na meting |
| 3 | **Afspelen = het stuk geluid, niet de woordtijden.** Het detailvenster speelt de clip of het energiestuk waar het segment uit komt, met de gewone marge. | volledig terugluisteren | klein; aanvullend op 1 en 2, geen vervanging | ja, als 1 en 2 er zijn |
| 4 | Spraakdetectie op een afgeleide kopie: hoogdoorlaat ~150 Hz plus niveaunormalisatie, alleen voor de beslissing wat Whisper hoort. | zachte spraak bij laagfrequent geluid | middel: raakt ook goede opnames (2–7% meer spraaktijd). Volledige meting nodig. | nee, na meting |
| 5 | Opnamekwaliteit per kanaal vastleggen bij Ververs (aandeel energie zonder detectie, spraakniveau, aandeel < 300 Hz) als kwaliteitsmetadata van de run, en tonen als één regel in het detailvenster en verslag. | signalering na afloop | klein | na 2 |
| 6 | Live-melding "De spraak van deze deelnemer komt onvoldoende duidelijk binnen. Controleer de microfoonpositie." | preventie | zie §5 | nee, eerst kalibreren |

**Waarom niet alleen het afspeelvenster verruimen.** Dat verbergt het symptoom. De medewerker hoort
dan wel meer, maar 193–200 s blijft een onzichtbaar gat in het transcript en de tekst blijft
"Kijk hier.". 3 is alleen zinnig samen met 1 en 2.

**Aansluiting bij de statusscheiding.**
- Nieuwe stukken krijgen `verwerking.herkomst_tekst` `ververs` of `markering`, `kwaliteit.oordeel`
  `aandacht` en een eigen redencode (`geluid_zonder_tekst`, plus bestaand `tweede_luisterronde`).
  Ze tellen mee in de teller ‹ ›.
- De AI krijgt ze als `technisch_onzeker`. Een medewerker kan ze afhandelen met Corrigeren of
  Geen spraak.
- Run-herkomst: de nieuwe drempels komen in `refresh.models.<kanaal>` en `REGELS_VERSIE` gaat
  omhoog.

## 5. Signalering tijdens het gehoor (haalbaarheid)

- **Technisch haalbaar.** `audio_processor` berekent per kanaal al elke 10 s `LIVEFEED`
  (niveau, aandeel VAD-stilte, live-stappen). Wat ontbreekt is de energie in het spraakbereik ten
  opzichte van de ruisvloer.
- **Onderscheid dat nodig is:**
  - *stilte*: geen energie boven de vloer, geen melding;
  - *incidenteel zacht*: korte stukken energie zonder detectie, geen melding;
  - *structureel*: over een glijdend venster van ≥ 60 s spraakactiviteit is een groot deel
    (bijvoorbeeld > 30%) energie zonder detectie, of spraak ligt structureel < X dB boven de vloer.
    Dan één rustige melding per kanaal, die verdwijnt zodra het beter gaat.
- **Kalibratie** (zonder nieuw onderzoek) op bestaande opnames:
  - deze opname (moet melden);
  - AMI-dasspeld en -headset, live_tr_youtube, e2e-scenario's (mogen niet melden);
  - stresssets `ruis_0dB`, `alleen_geluid` (alleen geluid mag niet melden als "deelnemer onduidelijk").
- **Advies:** eerst 5 (na afloop, in de metadata). Dezelfde maat daarna live tonen als die op deze
  set geen valse meldingen geeft. Niet in de MVP van deze ronde.

## 6. Hoe we aantonen dat het helpt (bestaande voorzieningen)

1. **Deze opname als testcase** (alleen op het podvolume; in Git alleen hash en verwachting):
   - 193–206 s mag niet meer geruisloos verdwijnen: óf tekst met "kijk je mee", óf een markering
     over 194–205,7 s;
   - het afspeelvenster dekt ≥ 200,2–205,7 s;
   - alles in dat stuk blijft aandacht.
2. **Snel offline vóór elke commit:** `tests/e2e/offline_refresh.py` op deze opname, AMI en de
   e2e-scenario's.
3. **Goede opnames blijven identiek:**
   - de inhoudshash van `tests/e2e/nulmeting.py` op de vijf echte Turkse opnames;
   - het tekstdeel buiten dekkingsstukken moet gelijk blijven;
   - het aantal dekkings- en markeringsregels rapporteren.
4. **Geen extra verzinsels:**
   - `tests/e2e/stress_test.py` (alleen_geluid, geluiden, ruis): het aantal regels zonder spraak
     mag niet stijgen. Nieuwe aandachtsregels apart tellen;
   - gehoorkamer (`gehoorkamer/`): korte antwoorden en overspraak blijven minstens gelijk.
5. **Slotcontrole:** de e2e-suite op de pod (`run_e2e.py`), naast de basislijn van vandaag.

**Kosten:** L4 ≈ $0,69/u; de offline stappen 2–4 kosten samen naar schatting ≤ 1 uur GPU.

## 7. Aangetoond vs. vermoeden — samenvatting

| Bewering | Status |
|---|---|
| De WAV bevat de hele uiting, 194–205,7 s duidelijk boven de ruisvloer | aangetoond |
| Browserbewerking, resamplen en anti-lek spelen geen rol | aangetoond |
| Silero (hoofdpass) zag niets (max 0,45) | aangetoond |
| De dekkingscontrole splitste de uiting en het clipeinde knipte "je mee in de logs" af | aangetoond (variant D) |
| "Kijk hier." en het eind op 203,9 s volgen uit dat clipeinde plus LEAD_S | aangetoond |
| Het afgekapte afspelen volgt uit de segmentgrenzen | aangetoond |
| Whisper verstaat de uiting met context grotendeels | aangetoond (A, C, F) |
| Laagfrequent pc-geluid drukt Silero | vermoeden (hoogdoorlaat 0,45 → 0,65) |
| Silero is structureel ongevoelig voor afgewende spraak | vermoeden; één opname |
| Verbetering 1 en 2 helpen zonder meer verzinsels | te meten (§6) |
