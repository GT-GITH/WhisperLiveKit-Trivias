# Eerste GPU-meting: FLEURS Nederlands en Turks (21-12-2026)

Uitgevoerd volgens het meetplan `2026-12-21-meetplan-eerste-gpu-meting.md`, na akkoord met een plafond van $10.
Common Voice deed niet mee. De applicatie en de installatie zijn niet gewijzigd.

## Opzet

- **Pod:** één RTX 4090 (Secure Cloud, EU-RO-1, $0,89/u), `xo1ccka0esym9x`.
  - Draaide van 12:48 tot 14:22 UTC en is daarna verwijderd, samen met de containerschijf (data, venv, code).
  - Op het netwerkvolume is niets van de meting gezet. Wel zijn in de bestaande repository daar git-refs opgehaald, om de code te kunnen klonen.
- **Kosten:** ±$1,43 (saldo $56,56 → $55,13).
- **Omgeving:** apart van de app, met de versies van de nulmeting.
  - uv-venv met Python 3.11.13 en de volledige freeze van de nulmeting: faster-whisper 1.2.1, CTranslate2 4.9.0, onnxruntime 1.32.0, numpy 1.26.4, torch 2.4.1+cu121.
  - Model large-v3, met dezelfde hashes als bij de nulmeting.
- **Code:** commit `a5e44d8`. In `run.json` staat die commit als "gewijzigd!". Dat komt alleen doordat de selectiebestanden `benchmark/sets/fleurs_*.json` op de pod pas tijdens de meting ontstonden en nog niet in git stonden. De code zelf was ongewijzigd. Die selecties staan nu in git: alleen tijden en hashes.
  - Daarna is de pod naar `8dbe321` gezet, uitsluitend voor het beoordelingsblad.
- **Data:** FLEURS test-split, verdeeld in dev en blind. **Alleen dev is gemeten.** De blinde helft bleef dicht.
  - nl: 250 uitingen, 0,65 u;
  - tr: 499 uitingen, 1,75 u.
- **Varianten:**
  - L1 (kaal model op de referentiestukken), L2 (kaal model op het hele bestand), L3 (Ververs-pad);
  - zes keer "L3 zonder één stap";
  - de trap trap0–trap5 (stappen één voor één erbij).
- **Snelheid:** ±27–30× realtime, piek 4,4 GB GPU-geheugen.
  - nl duurde 27 min, tr 59 min.
- **Resultaten** staan buiten git op de laptop: `C:\Users\topcu\trivias_bench_resultaten\2026-12-21-fleurs\`.
  - `alles.tgz`, sha256 `89c80c9b…0cfe`;
  - daarin `res/` (per variant hyp, scores, per uiting), `blad_tr/`, `blad_nl/`, de logs en `sets/`.
  - Overgehaald met `runpodctl send/receive` (v1.14.15); de hash na overdracht is gecontroleerd.

## Resultaten per taal

| | nl WER | nl CER | tr WER | tr CER |
|---|---|---|---|---|
| L1 | 5,0 % (4,2–5,8) | 1,4 % | 4,7 % (3,8–5,6) | 1,3 % |
| L2 | 5,0 % | 1,4 % | 4,7 % | 1,3 % |
| L3 | 5,1 % (4,3–5,9) | 1,5 % | 5,0 % (4,1–5,9) | 1,4 % |

- **Gemiste uitingen:** 0 van 250 (nl) en 0 van 499 (tr), in alle varianten.
- **Verzonnen tekst** (tekst waar niemand sprak): 0 in alle varianten.
- **Toerekening:**
  - knippen door het model (L2 − L1) is +0,0 punt in beide talen;
  - onze verwerking (L3 − L2) is +0,2 punt (nl) en +0,3 punt (tr).
  - Beide verschillen vallen binnen de 95 %-intervallen.

## Effect per verwerkingsstap

Het getal is de WER zonder de stap min de WER met de stap. Negatief betekent: zonder de stap iets beter.

| Stap | nl zonder | nl trap | tr zonder | tr trap | oordeel |
|---|---|---|---|---|---|
| VAD | −0,1 | −0,1 | −0,2 | −0,2 | geen meetbaar effect |
| splitsen | 0,0 | 0,0 | 0,0 | 0,0 | geen meetbaar effect |
| woordtijden | 0,0 | 0,0 | 0,0 | 0,0 | geen meetbaar effect |
| hervatten | −0,1 | −0,1 | 0,0 | 0,0 | geen meetbaar effect |
| dekking | 0,0 | 0,0 | −0,1 | −0,1 | geen meetbaar effect |
| nabewerking | 0,0 | 0,0 | 0,0 | 0,0 | geen meetbaar effect |

- **Geen interactie gezien.** "Zonder" en "trap" geven per stap hetzelfde getal. Geen stap is dus "niet eenduidig".
- **Gemiste uitingen:** geen enkele stap maakt op FLEURS een verschil.

**Wat de kleine verschillen zijn.** Per uiting nagekeken:

- **VAD.** Het knippen geeft het model een ander stuk audio. Daardoor vallen spellingskeuzes bij namen en zeldzame woorden net anders uit, bv. "Springboks"/"Spring Box", "Bişkek'in"/"Bishkek'in", "Zagrosgebergte"/"Zagosgebergte".
  - tr: in 38 uitingen verschilt de uitkomst; 15 keer beter met VAD, 23 keer slechter;
  - nl: 7 uitingen.
  - Het is ruis rond nul, geen systematische fout.
- **Hervatten (nl) en dekking (tr).** Na het einde van de zin komen een paar losse stukjes extra tekst.
  - Voorbeelden: "1663", "In 1963.", "TV Gelderland 2021" (nl), en "1880", "Aerosmith", "O." (tr).
  - Ze staan **zonder vinkje** als onbevestigd: nl 3, tr 5.
  - De benchmark telt ze als fout. Dat is zo bedoeld: wat op het scherm staat, telt mee. In de app is zichtbaar dat ze onbevestigd zijn.
  - Zonder hervatten (nl) worden deze stukjes "[geen betrouwbare tekst]".

## Conclusie

- Op voorgelezen FLEURS kost en levert onze verwerking (L3) niets meetbaars op ten opzichte van het kale model.
- Er wordt niets gemist en niets verzonnen.
- Het enige zichtbare verschil zijn een paar onbevestigde stukjes na het zinseinde. Die worden correct zonder vinkje getoond.

**Dit is geen bewijs dat de stappen nutteloos zijn.** FLEURS bestaat uit korte, voorgelezen, schone fragmenten van één spreker: één zin per bestand, gemiddeld 9 s (nl) en 13 s (tr). Daardoor:

- komt splitsen en woordtijden bijstellen vrijwel niet aan bod;
- valt er weinig te dekken of te hervatten;
- vinden de VAD-staartbug en de dekkingsfouten die we eerder vonden (lange spontane opnames met stiltes) hier geen houvast;
- is L1 ≈ L2 per definitie.

**Verdere beperkingen:**

- FLEURS heeft geen sprekerkenmerk. De zin-id is gebruikt als groep, dus de intervallen zijn over zinnen, niet over sprekers.
- Alle Turkse en Nederlandse rijen dragen het label MALE. Of dat klopt is niet na te gaan.
- Referenties hebben eigen fouten, bv. "Brzezinksi". Die staan in het beoordelingsblad onder "fout in referentie".

**De echte toets voor de stappen** is spontane, langere spraak:

- CGN (wacht op de downloadlink);
- eigen Turkse opnames;
- de virtuele gehoorkamer.

## Turkse afwijkingen ter beoordeling

`blad_tr/beoordelen.html` bevat 217 afwijkingen in L3, met de referentie en de herkende tekst naast elkaar, het verschil gemarkeerd en een audiofragment (±0,3 s). Bij elke afwijking staat of het kale model (L1) dezelfde fout maakt.

- **Het vinkje staat er bewust niet bij.**
- **Invullen:** `beoordelen.csv` (opent in Excel, `;`-gescheiden), met de kolommen:
  - betekenis_anders;
  - fout_in_referentie;
  - naam_plaats_getal_datum_fout;
  - ontkenning_of_persoon_fout;
  - opmerking.
- De oordelen worden bij een volgende meting op dezelfde sleutel hergebruikt.

Voor Nederlands staat hetzelfde klaar: `blad_nl/`, 145 afwijkingen.
