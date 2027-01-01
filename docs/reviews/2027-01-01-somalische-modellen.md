# Somalische herkenningsmodellen: Ogaal-ASR en BuzzASR naast Whisper large-v3

2027-01-01. Script: `tests/e2e/somalisch_modellen.py` (eisen stonden vast vóór de meting). Ruwe uitvoer en spraak staan
buiten Git (`tests/e2e/results/somalisch-2027-01-01`). Pod: A40, CA-MTL-1, $0,59 per uur.

## Uitkomst

**Geen van beide modellen is goed genoeg; Somalisch blijft niet ondersteund.** Op voorgelezen zinnen zijn ze duidelijk
beter dan onze huidige Whisper. Op gewone, ongescripte spraak halen ze E1 (letterfouten) en E2 (onbruikbare opnames) bij
lange na niet.

| | Voorgelezen (FLEURS, 295) letterfouten / woordfouten | Ongescript (499) letterfouten | Ongescript, alleen passende teksten (298) |
|---|---|---|---|
| Whisper large-v3 | 34,2 % / 92,7 % | 87,0 % | 63,4 % |
| Ogaal-ASR | 24,2 % / 54,1 % | 77,8 % | 58,8 % |
| BuzzASR | **19,7 % / 51,2 %** | 69,2 % | **53,2 %** |

Alles greedy via transformers, zelfde opnames, spaties tellen niet mee bij letterfouten.

| Eis op ongescripte spraak | Ogaal | BuzzASR |
|---|---|---|
| E1 letterfouten ≤ 20 % | nee | nee |
| E2 ≤ 5 % onbruikbaar (> 50 % letterfouten) | nee (75,6 %) | nee (68,1 %) |
| E3 beter dan large-v3 (95 %-interval verschil) | ja (−15,6 tot −2,8 punt) | ja (−22,6 tot −13,4 punt) |

Ogaal geeft zelf 22,8 % woordfouten op; wij meten 54,1 % op FLEURS. BuzzASR geeft 51,0 % op en wij meten 51,2 %: dat cijfer
klopt dus.

## Ogaal in onze eigen keten (faster-whisper): verzonnen tekst

Via faster-whisper, zoals wij modellen draaien, plakt Ogaal bij **472 van de 794 opnames (59 %) "waan ka xumahay" ("het
spijt me")** aan de tekst. Dat staat in geen enkele referentietekst; large-v3 doet het nooit. De letterfouten op FLEURS
stijgen daardoor van 24,2 naar 61,2 % (large-v3 in dezelfde keten: 32,1 %) en 19 % van de woorden heeft geen duur.

Waarschijnlijke oorzaak, niet verder uitgezocht: het model lijkt zonder tijdstempels getraind, waardoor faster-whisper het
laatste restje van elke opname nog eens los laat herkennen. Rechtstreeks via transformers gebeurt het bij 11 van de 794.
Mogelijk te verhelpen, maar dat verandert het oordeel niet: ook zonder dit probleem haalt Ogaal E1 en E2 niet.
BuzzASR is niet via faster-whisper gedraaid.

## De ongescripte testset is deels onbetrouwbaar

`badrex/afri-voices-somali-speech`: mensen beschrijven een foto. Bij een deel horen tekst en geluid niet bij elkaar: alle
drie de modellen horen dan hetzelfde, iets heel anders dan de tekst. Bij 298 van de 499 opnames lijkt de modeluitvoer het
meest op de eigen tekst; bij 113 duidelijk niet. Bij FLEURS is dat 98 %, dus het ligt niet aan het script.

De cijfers over alle 499 zijn daarom te somber. De kolom met 298 passende teksten is juist te gunstig, omdat die opnames
zijn gekozen op herkenbaarheid. Ook daar blijft het beste model boven 50 % letterfouten, en haalt hoogstens 6 % van de
opnames de 20 %. Zonder referentietekst wijst het in dezelfde richting: Ogaal en BuzzASR verschillen onderling 25,7 % van de
letters op FLEURS en 64,7 % op de ongescripte spraak.

## Wat dit niet zegt

- Geen opnames van gehoren, en geen controle door iemand die Somalisch spreekt.
- De opnames zijn met telefoons gemaakt; een goede eigen microfoon per spreker kan beter uitpakken.
- FLEURS zit in de training van BuzzASR (trainingsdeel, niet het testdeel); bij Ogaal is de trainingsdata niet openbaar.

## Wanneer opnieuw kijken

Bij een model dat op ongescripte Somalische spraak is getraind én gemeten. Het script is dan direct te hergebruiken; eerst
is wel een betrouwbaar uitgeschreven ongescripte testset nodig (bijvoorbeeld de set van Digital Divide Data, toegang op
aanvraag).
