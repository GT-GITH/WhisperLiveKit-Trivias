# Productverbetering 2: verzonnen tekst en herkenningsverlies rond gedempte audio — implementatievoorstel

- **Datum:** 21-12-2026
- **Status:** voorstel, ter beoordeling. De applicatie is ongewijzigd, behalve de herleidbaarheid van het lekmodel
  (24826e6, alleen vastleggen).
- **Basis:** de meting van productverbetering 1 (`2026-12-21-antilek-min4db-resultaten.md`). Daarvoor is geen nieuwe
  meting gedaan: alle cijfers hieronder komen uit de transcripties en maskers die daar al zijn gemaakt.
- **Leidend:** behoud van wat werkelijk gezegd is, de oorspronkelijke audio en de tijdlijn.

## 1. Verduidelijkingen bij de meting van verbetering 1

### 1.1 Wat telt als "verzonnen tekst" (805 en 919)

**Definitie.** Een vaste zin die Whisper bekend genoeg op stilte verzint: "thank you", "thanks for watching" of
"bye". Die telt als verzonnen als niemand in de vergadering het eerste woord ervan ("thank", "thanks", "bye")
binnen 2 seconden zei. "Niemand" betekent hier: geen van de sprekers in de handmatige AMI-uitschrift, met de
tijden per woord. Een "thank you" die een ander wel zei en die doorlekt, telt dus als lek, niet als verzonnen tekst.

**Detectie** (`gehoorkamer/asr_analyse.py`, `verzinsels()`): de woorden van het transcript (met hun tijden) worden
op volgorde afgelopen. Elke plek waar zo'n zin begint, wordt vergeleken met de referentiewoorden van alle sprekers
binnen ±2 s van het midden van het eerste woord. Elke treffer telt één keer.

**Telling.** De 805 en 919 zijn de dasspeld, 16 kanalen (4 vergaderingen × 4 sprekers), alle tekst in het transcript
(ook zonder vinkje). Een losse "you" wordt ook gevonden, maar telt niet mee: die is te vaak echt.

| | thank you | thanks for watching | bye | totaal | daarvan met vinkje |
|---|---|---|---|---|---|
| zonder anti-lek | 539 | 9 | 9 | 557 | 21 |
| huidig (−7/4) | 777 | 13 | 15 | **805** | 27 |
| kandidaat (−4/2) | 896 | 12 | 11 | **919** | 30 |

Van de 805 kreeg 97 % geen vinkje: 436 als "los fragment" (likely_noise), 334 als "alleen door de ruimere
spraakdetectie gevonden" (coverage), en 6 om een andere reden.

**Grenzen van deze maat.** Het is een ondergrens. Andere verzonnen zinnen worden niet geteld, zoals
"It's crazy what's happening, buddy." of "You're going to win." uit de gevallen hieronder.

**Waar ze vallen.** Ik heb per verzonnen zin gekeken hoeveel van de audio binnen ±1 s gedempt was, en dat
vergeleken met hoe de hele opname verdeeld is:

| Omgeving van de verzonnen zin | huidig: zinnen | huidig: deel van de opnametijd | kandidaat: zinnen | kandidaat: opnametijd |
|---|---|---|---|---|
| grotendeels gedempt (> 50 %) | 35 % | 46 % | 35 % | 48 % |
| **deels gedempt (rand van een gedempt stuk)** | **38 %** | **18 %** | **43 %** | **20 %** |
| niets gedempt | 27 % | 37 % | 22 % | 32 % |

Verzonnen tekst zit dus **ruim twee keer zo vaak aan de rand van een gedempt stuk** als je op grond van de tijd zou
verwachten. Diep in een gedempt stuk zit er juist minder: daar vindt de spraakdetectie niets om te decoderen.

### 1.2 Eén ja/nee-omkering bij G4b tegenover vier bij G4c

De twee criteria tellen iets anders, en één geval valt onder beide.

- **G4b** telt alleen reacties waarvan de **referentie** een ja of nee is en die de huidige instelling goed
  verstond. Eén daarvan wordt bij de kandidaat een "nee": IS1006a, spreker D, 278 s. De referentie is "yeah well",
  de huidige instelling geeft "yeah …", de kandidaat "yeah not".
- **G4c** telt elke plek waar de kandidaat een ja/nee-betekenis geeft die niet klopt en die de huidige instelling
  niet gaf, **ongeacht de referentie**. Daar staan vier keer "nee":
  1. hetzelfde geval IS1006a D 278 s (dus dubbel geteld);
  2. ES2007a B 1076 s: referentie "mm", huidig "yeah mm hmm", kandidaat "yeah no";
  3. IS1006a A 800 s: referentie "mm hmm", huidig "yeah", kandidaat "no";
  4. IS1006a A 792 s: referentie "mm", huidig een langere zin met lek en "yeah", kandidaat een zin met "no" en "thank you".

Er zijn dus **vier verschillende omkeringen naar "nee"**. Eén heeft een echte ja als referentie. Drie hebben een
instemmend geluid ("mm", "mm hmm") als referentie. Dat geluid telde in de meting niet als "ja": de woordenlijst kende
wel "mm-hmm" als één woord, maar niet "mm hmm" als twee woorden. Dat is een beperking van de meting. Functioneel is
"mm hmm" een ja, en dan zijn ook die drie omkeringen van betekenis. In de beslisregels voor verbetering 2 (§4)
tellen "mm hmm" en "uh huh" daarom als ja.

**Oorzaak van het G4b-geval.** In de kandidaat kwamen "yeah" (278 s) en het latere "not me" van dezelfde spreker
(283 s) samen in één segment van 4,4 s. Dat segment kwam uit de ruimere spraakdetectie (coverage) en werd opnieuw
gedecodeerd. Daarbij worden de woordtijden over het segment uitgesmeerd, zodat "not" binnen het tijdvak van "yeah"
viel. Het tweede G4b-geval van die spreker ("not me", 283 s) komt hier ook vandaan: de tekst staat er wel, maar op
de verkeerde tijd, en telde daarom als "weg".

### 1.3 Woordfouten opgesplitst

Dasspeld, 16 kanalen, 9.307 referentiewoorden. Percentages van het aantal referentiewoorden.

| Alle tekst | vervangen (S) | weggevallen (D) | ingevoegd (I) | WER |
|---|---|---|---|---|
| zonder anti-lek | 1.506 (16,2 %) | 577 (6,2 %) | 21.727 (233,4 %) | 255,8 % |
| **huidig −7/4** | **1.396 (15,0 %)** | **767 (8,2 %)** | **7.523 (80,8 %)** | **104,1 %** |
| kandidaat −4/2 | 1.364 (14,7 %) | 813 (8,7 %) | 6.350 (68,2 %) | 91,6 % |
| −4/4 | 1.387 (14,9 %) | 916 (9,8 %) | 5.467 (58,7 %) | 83,5 % |
| −7/2 | 1.417 (15,2 %) | 681 (7,3 %) | 8.602 (92,4 %) | 115,0 % |

| Alleen bevestigd | S | D | I | WER |
|---|---|---|---|---|
| zonder anti-lek | 1.456 (15,6 %) | 776 (8,3 %) | 17.287 (185,7 %) | 209,7 % |
| **huidig −7/4** | **1.183 (12,7 %)** | **1.181 (12,7 %)** | **4.378 (47,0 %)** | **72,4 %** |
| kandidaat −4/2 | 1.064 (11,4 %) | 1.315 (14,1 %) | 3.027 (32,5 %) | 58,1 % |

Ter vergelijking de headset, huidig: alle tekst S 9,4 %, D 7,1 %, I 31,9 % (WER 48,4 %); bevestigd S 7,6 %,
D 10,8 %, I 10,9 % (WER 29,3 %).

**Lezing.** De WER boven 100 % komt bijna helemaal van **ingevoegde woorden**: lek van andere sprekers en verzonnen
tekst. Vervangen en weggevallen woorden liggen bij alle instellingen in dezelfde orde. De winst van de kandidaat op
de WER zit alleen in minder ingevoegde woorden. Daar staan méér weggevallen eigen woorden tegenover. Dat is precies
waarom WER geen goede hoofdmaat is voor dit product.

### 1.4 De negen verloren reacties waarvan het eigen geluid niet gedempt was

Per geval heb ik naast elkaar gelegd: de segmenten van de huidige instelling en de kandidaat, de demping van de
reactie zelf, en de demping binnen ±2 s en ±10 s. De negen vallen in drie groepen.

**a. Dezelfde audio, andere tekst: "Thank you." in plaats van de reactie (4 gevallen).**
ES2006a B 1115 s ("Okay." → "Thank you.", zelfde segmenttijden), ES2007a D 645 s, IS1006a A 711 s
(vier keer "Yeah." → twee keer "Thank you.", **met vinkje**) en IS1006a C 270 s. De reactie zelf is niet gedempt.
Het is telkens een kort, los geluid tussen gedempte stukken: binnen ±2 s is 21–64 % gedempt. Whisper heeft een
bekende neiging om een kort geluid tussen stilte als "Thank you." uit te schrijven. Bij ES2006a is de demping rond
de reactie bijna gelijk (±2 s: 53 % tegen 51 %). Het verschil zit verder weg, binnen hetzelfde decodeerblok van
maximaal 30 s. Whisper kijkt naar het hele blok, dus een andere demping elders in het blok verandert de uitkomst.

**b. De reactie valt buiten de gewone spraakstukken en komt alleen via de ruimere spraakdetectie terug
(4 gevallen).** ES2007a B 679 s (wordt "It's crazy what's happening, buddy."), IS1006a D 278 s en 283 s (samen één
segment met uitgesmeerde woordtijden, zie 1.2) en IS1007a B 456 s ("That's all." in plaats van de reactie in een
langere, bevestigde zin). Zo'n stuk wordt los gedecodeerd, krijgt nooit een vinkje, en de woordtijden worden zonder
pauze-informatie bepaald. De demping elders verschoof waar de gewone spraakstukken begonnen en eindigden.

**c. Het begin van de reactie is deels gedempt (1 geval).** IS1006a A 408 s: 14 % van de reactie gedempt, het
segment verschuift, en de tekst wordt "You're going to win.".

**Vermoedelijke technische oorzaak.** Niet het dempen van de reactie zelf, maar **wat de rest van de keten met
gedempte audio doet**. Gedempte audio wordt nu exact nul, met een harde rand. De spraakdetectie en de segmentering
lopen daarna op die audio. Whisper decodeert stukken met nul erin en eromheen. Groep a past bij Whispers gedrag op
digitale stilte. Groep b komt uit de segmentering en de ruimere spraakdetectie.

## 2. Hoe de keten nu loopt (Ververs-pad)

| Stap | Code | Wat er met gedempte audio gebeurt |
|---|---|---|
| 1. Anti-lek | `leak_model.leak_masks` → `TriviasServer.rebuild_channel_transcript` | Masker op een raster van 20 ms. In de kopie voor het model worden de gedempte samples **exact 0,0**, zonder overgang. De WAV blijft ongewijzigd. |
| 2. Spraakdetectie | `chunked_vad.frame_probs` → `intervals_from_probs` | Silero op de gedempte kopie, drempel 0,5, marge 0,4 s aan beide kanten |
| 3. Spraakstukken | `clips_from_speech` | Stukken met een gat tot **2,0 s** worden samengevoegd. Een stuk kan daardoor tot ongeveer 2,8 s digitale nul bevatten. |
| 4. Whisper | `BatchFasterWhisperASR._decode` | faster-whisper over die stukken (`clip_timestamps`), blokken van maximaal 30 s, aangevuld met nul; beam 5, geen vorige tekst als context |
| 5. Hervatten | `uncovered_tails` | Spraak na de laatste tekst opnieuw decoderen |
| 6. Woordtijden | `refine_segments` | Met pauze-informatie |
| 7. Ruimere detectie | coverage (drempel 0,35) | Spraak zonder tekst los decoderen. **Nooit een vinkje.** Woordtijden zonder pauze-informatie. |
| 8. Bevestiging | `isolated_noise_ids`, `gate_batch_sentence` | Een los kort fragment met no_speech > 0,65 krijgt geen vinkje |

## 3. Voorstel

### 3.1 Afgewogen en afgevallen

| Mogelijkheid | Waarom niet |
|---|---|
| **Volgorde omdraaien:** Whisper op de ongedempte audio, daarna de woorden weghalen die in lek vallen | Nagebootst met de al gemeten transcriptie zonder anti-lek en de huidige maskers: verzonnen tekst 805 → 287, maar korte reacties herkend 159 → 125, goed verstane ja/nee 113 → 87, woorden van andere sprekers 3.321 → 3.861. Kost eigen spraak, dus strijdig met "behoud van uitgesproken tekst" |
| Spraakstukken afknippen bij elk gedempt stuk | Maakt meer losse korte stukken: juist de situatie van groep a |
| Drempels van spraakdetectie of bevestigingsregel bijstellen | Bestrijdt het symptoom en verschuift het probleem |
| "Thank you" uit de tekst filteren | Symptoombestrijding en haalt ook echt gezegde dank weg |
| Coverage-woordtijden met pauze-informatie (groep b) | Eerder bewust weggehaald (een woord schoof ruim 1 s op). Hoort bij een apart voorstel, niet hier |

### 3.2 Voorgestelde wijziging: kamerruis in plaats van digitale stilte, met zachte overgang

Alleen stap 1 verandert, en alleen in de kopie voor het model. Het masker zelf (−7 dB / 4 dB) blijft gelijk. De
spraakdetectie, segmentering, Whisper-instellingen en de bevestigingsregel blijven ook ongewijzigd.

1. **Kamerruis van hetzelfde kanaal.** Gedempte samples worden niet nul, maar krijgen het eigen achtergrondgeluid
   van dezelfde microfoon. Dat geluid komt uit stukken van datzelfde kanaal waar het masker open is en het niveau
   op de ruisvloer ligt. Het lekmodel gebruikt al dezelfde ruisvloer (10e percentiel). De keuze ligt vast, zonder
   toeval, zodat Ververs herhaalbaar blijft. Is er minder dan 1 s bruikbare kamerruis, dan blijft het bij nul (het
   huidige gedrag), en dat wordt vastgelegd.
2. **Zachte overgang van 20 ms** aan elke rand, helemaal binnen het gedempte deel. Elk open sample blijft
   **bit-gelijk aan de WAV**.
3. **Tijdlijn ongewijzigd.** Er wordt niets weggeknipt of verschoven. De lengte is gelijk en elk sample staat op
   zijn eigen plek. De tijden blijven dus kanaaltijd, net als nu.
4. **Herleidbaar.** In `anti_leak` komt `vulling` bij: methode, overgang in ms en de hoeveelheid gebruikte
   kamerruis, of "nul" met de reden.
5. **Zelfde functie voor de spraakcontrole** (`_speech_ms_after_gate`), zodat die controleert wat het model
   werkelijk kreeg.
6. **Live blijft ongewijzigd** (`audio_processor` en `leak_gate.js`). Live is situationeel; dat pas aanpassen na
   bewezen effect in Ververs.

**Verwachting, met de onzekerheid erbij.** De wijziging richt zich op groep a en op de ophoping aan de randen. Het
uitgangspunt: Whisper is getraind op echte opnames, en digitale stilte komt daarin niet voor. Zonder anti-lek (dus
zonder nulstukken) was er 557 keer verzonnen tekst, met de huidige instelling 805. Groep b (de ruimere detectie) en
het effect van demping elders in een blok van 30 s lost dit niet zeker op. Dat wordt apart gerapporteerd.
**Risico's:** kamerruis kan de spraakdetectie meer laten vinden (meer stukken, meer tekst), of zacht lek bevatten.
Beide worden gemeten (H1 en H3).

## 4. Validatiemeting en beslisregels (vast te leggen vóór de meting)

**Opzet.** Zelfde vier validatievergaderingen op volledige lengte, zelfde omgeving en code-stand. Huidig en "zonder
anti-lek" zijn al gemeten en worden hergebruikt. Nieuw: **kamerruis + overgang (primair)** en **alleen kamerruis**
(verklarend), elk op dasspeld en headset: 64 transcripties. De variant zit alleen in de meetcode
(`gehoorkamer/`); de applicatie blijft ongewijzigd tot het besluit. Kanttekening: de oorzaken zijn gevonden op
deze vier vergaderingen. Dat maakt de meting minder onafhankelijk dan die van verbetering 1. Dat vermeld ik bij de
uitslag.

| | Criterium (primair dasspeld, tegenover huidig) | Grens |
|---|---|---|
| H1 | Verzonnen tekst (definitie 1.1), alle tekst | ten minste 30 % minder (805 → ≤ 563, ongeveer het niveau zonder anti-lek); met vinkje niet meer |
| H2 | Eigen woorden weggevallen | ≤ +0,5 pp, in beide leeswijzen |
| H3 | Woorden van andere sprekers | ≤ +5 % |
| H4a | Korte reacties herkend | niet minder |
| H4b | Ja/nee goed → fout tegenover fout → goed ("mm hmm" en "uh huh" tellen als ja) | goed→fout ≤ fout→goed |
| H4c | Elke goed verstane ja/nee die verdwijnt of een andere betekenis krijgt | elk geval afzonderlijk voorleggen |
| H4d | Nieuwe betekenisveranderende fouten | afzonderlijk rapporteren |
| H5 | Gemiste uitingen (3+ woorden) | ≤ +5 % |
| H6 | WER | niet hoger; S, D en I apart rapporteren |
| H7 | Tijdlijn | lengte gelijk en open samples bit-gelijk (controle in code); woordtijden van ongewijzigde woorden verschuiven in de mediaan ≤ 20 ms |

Alles per vergadering én geaggregeerd, in beide leeswijzen, met de headset als aparte rapportage.

**Kosten en tijd.** 1 RTX 4090, ongeveer 1 uur (64 transcripties plus de opnames opnieuw ophalen), **≈ $1,10**.
Besteed in deze fase: ≈ $4,10 van $10.

## 5. Implementatie bij "go" (na jouw besluit)

- Functie `vul_gedempt(audio, masker)` (kamerruis + overgang + terugval) naast `leak_masks`, dezelfde code als in de meting.
- `rebuild_channel_transcript` en `_speech_ms_after_gate` gebruiken die functie in plaats van `= 0`.
- `anti_leak.vulling` in de provenance. Bestaande sessies worden niet opnieuw verwerkt of als verouderd gemarkeerd.
- Tests: open samples bit-gelijk, lengte gelijk, herhaalbaar, terugval bij te weinig kamerruis, de WAV ongewijzigd.
- Docs: CLAUDE.md en de tabel met gaten in ADR-001.

## 6. Gevolgen voor menselijke controle

Nu staat er per vergadering van ongeveer een kwartier gemiddeld zo'n 200 keer verzonnen "thank you"-achtige tekst
in het transcript, vrijwel allemaal zonder vinkje. De medewerker moet die herkennen. Lukt H1, dan zakt dat
ongeveer naar het niveau zonder anti-lek, terwijl het lek weg blijft. De verzinsels met vinkje (27) zijn
gevaarlijker dan die zonder, omdat ze er als betrouwbaar uitzien. Die worden apart gevolgd.

## 7. Wat ik nodig heb

Akkoord op:
1. de aanpak in §3.2;
2. de beslisregels H1–H7 in §4, en de meting (≈ $1,10);
3. bij "go": de implementatie volgens §5, maar pas na jouw besluit over de uitslag.
