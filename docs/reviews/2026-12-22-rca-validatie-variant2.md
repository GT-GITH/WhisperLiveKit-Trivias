# Validatie variant 2 + beveiliging tegen stil verlies — afronding onderzoek zachte spraak

Datum: 2026-12-22 · Branch: `feature/status-scheiding` · Vervolg op
`2026-12-22-rca-varianten-meting.md`. **Geen functionele wijziging.** De meting is offline gedaan
met een kopie van `_decode` in het meetscript; de applicatie is niet aangeraakt. Laagfrequent
filteren, de combinatie en de losse energiesignalering zijn afgewezen en niet meer gemeten.

## 1. Wat is gemeten

**ref** = huidige Ververs-verwerking. **samen2** = variant 2 (dekkingsstukken verlengen op
energie in het spraakbereik en samenvoegen), plus de beveiliging:

1. Na het samengevoegde decoderen wordt **elk oorspronkelijk dekkingsstuk** opnieuw getoetst
   (stuk van de tweede spraakdetectie, drempel 0,35). Het is niet afgedekt als er nog
   ≥ 0,1 s echte spraak (zonder VAD-marge) buiten de tekst ± 0,3 s ligt, of als de helft van het
   stuk nog zonder tekst is.
2. Niet afgedekt: dat deel **apart decoderen zoals nu** (`coverage_clips`, dezelfde marges).
   Tekst die binnen 1 s al in een naburige regel staat, wordt weggegooid (geen dubbele tekst).
3. Nog steeds niet afgedekt: een **aandachtspunt** `[mogelijk onverstaanbare spraak]` over dat
   stuk, ongeacht de duur. Aandachtspunten die minder dan 0,5 s uit elkaar liggen worden er één.
   Er komt geen aandachtspunt waar al tekst of een andere aandachtsregel ligt (geen dubbele
   aandachtspunten).

**Materiaal:** dezelfde sets als de vorige meting, met dezelfde L4 en dezelfde code
(f5017f9 op de pod; 81aa3d6 voegde alleen documentatie toe). Script
`2026-12-22-rca-zachte-spraak/rca_validatie.py`, analyse `rca_validatie_analyse.py`.
Uitvoer lokaal buiten Git in `tests/e2e/scenarios/eigen_zachte_spraak_f880180d/validatie/`.

**Kosten en snelheid:**
- Rekentijd 50 minuten op een L4 voor beide varianten. Ververs-tijd per opname gelijk binnen ruis.
- Onderzoek totaal ≈ $2,25 van de $5.
- Op dit moment was er in EU-RO-1 ruim 20 minuten geen enkele GPU vrij, ook geen H100. Uiteindelijk
  is via de wachtrij een L4 gekregen. Die blijft draaien voor de implementatietest (afgesproken,
  automatische stop 19:20 UTC).

## 2. Ongewijzigd gebleven (geverifieerd)

| Wat | Uitkomst |
|---|---|
| Automatisch geaccepteerde regels, alle sets (incl. AMI en YouTube) | **0 weg, 0 nieuw, 0 gewijzigd** |
| WAV en tijdlijnlog van jouw opname | sha256 vóór en na gelijk (`0d008f57…4863`, `3d3827d6…96fb`) |
| ref t.o.v. de vorige meting | **identiek** (0 afwijkende regels): de meting is herhaalbaar |
| e2e-scenario's (19 kanalen) | samen2 **identiek** aan ref |
| Tijdlijn/naden | niet geraakt: de wijziging zit alleen in de dekkingspass binnen één stuk tussen naden |

## 3. Perzisch "nee" (stress `schoon/kort_fa`, 4,37–4,50 s)

| | ref | vorige meting (samen) | **samen2** |
|---|---|---|---|
| regel op die plek | "موسیقی" (aandacht, tekst fout) | *geen regel, geen markering — stil verloren* | "موسیقی" (aandacht, tekst fout) |

De beveiliging zag het stuk als niet afgedekt en decodeerde het apart zoals nu. Daarmee is het
aandachtspunt **behouden**. Herkend is het nog steeds niet: de tekst is even fout als nu. De
mens hoort bij terugluisteren wel dat er iets gezegd is.

## 4. Jouw opname (193,7–206,0 s)

| ref | samen2 |
|---|---|
| "test" (196,73–197,53) | "live transcriptie aan het testen" (193,77–197,79) |
| "En strook." (200,51–201,33) | "en ga al heel stroberig" (197,79–202,23) |
| "Kijk hier." (203,00–203,90) | "kijk je mee" (202,23–204,51) |
| — | "nog eens" (204,51–205,93; gezegd is "in de logs") |

Alles blijft aandacht. Het resultaat is identiek aan de proef en aan variant 2 zonder
beveiliging.

**Terugluisteren.** Het detailvenster speelt het stuk van de regel met 250 ms marge.
- De vier regels sluiten op elkaar aan. Samen beslaan ze 193,52–206,18 s, dus het volledige
  uitgesproken fragment (193,7–206,0) is terug te luisteren zonder gat.
- "kijk je mee" speelt nu 201,98–204,76 s. Voorheen speelde "Kijk hier." 202,75–204,15 s en
  kapte het eind af.
- Eén regel speelt alleen zijn eigen stuk. Voor de hele zin in één keer gebruik je de gewone
  afspeler, of je klikt de regels na elkaar.

**Elders in jouw opname:**
- De beveiliging greep in op 2 stukken:
  - 94–96 s: apart gedecodeerd, levert "Transis…" + "…kans…" op, net als nu;
  - 377,5 s: geen bruikbare tekst. Daar staat nu `[mogelijk onverstaanbare spraak]`, waar ref
    `[geen betrouwbare tekst]` gaf; hetzelfde aandachtspunt, andere aanduiding.
- Aandachtsregels 14 → 15, luisterduur 19 → 29 s.

## 5. Uitkomst per uiting (sets met referentie)

Status per referentie-uiting (AMI: per woord):
- **correct**: ≥ 50% van de woorden herkend;
- **aandachtspunt**: er ligt een aandachtsregel over, maar de tekst klopt niet;
- **verloren**: geen enkele regel over de uiting.

| Set | Correct teruggewonnen | Aandachtspunt behouden of erbij | Verloren erbij | Verslechterd (correct → alleen aandachtspunt) |
|---|---|---|---|---|
| scenario's | 0 | 0 | **0** | 0 |
| stress (alle 8 condities, 4 talen) | 0 | 0 (het "nee" blijft aandachtspunt, zie §3) | **0** | 0 |
| AMI (crosstalk, per woord) | 3 woorden (verloren → correct, aandacht) | 4 verloren → aandachtspunt; 3 fout-geaccepteerd → aandachtspunt | **0** | 4 woorden (correct in aandachtsregel → aandachtsregel met andere tekst) |
| jouw opname | de zin (als aandacht), op "in de logs" na | 1 (377,5 s) | **0** | 0 |

**Verloren in AMI:** van 44 naar 37 woorden. Er is **nergens een uiting bijgekomen die verloren
gaat.** Bij variant 2 zonder beveiliging was dat er één.

**Zonder referentie (YouTube, 26 min):**
- Op 3 plekken veranderen aandachtsregels in tekst of in indeling. Bij yt1 106–135 s wordt een
  lang dekkingsstuk anders opgeknipt, met andere woorden.
- Op één plek is niet uit te sluiten dat een kort woord wegviel: "Evet." (9,53–10,03 s in yt1)
  staat er niet meer. Het nieuwe aandachtspunt begint op 10,19 s; met 250 ms marge speelt dat
  vanaf 9,94 s, dus het begin van "Evet." valt buiten het terugluisteren.
- Zonder referentie is niet vast te stellen of daar echt gesproken werd. **Dit is het enige
  open risicopunt.** Het hoort in de implementatietest (zie §7).

## 6. Onterechte aandachtspunten en controlelast

Onterecht = aandachtsregel waar volgens de referentie niemand spreekt (± 0,3 s). Luisterduur =
regelduur + 0,5 s marge.

| Set (audio) | Onterecht ref → samen2 | Extra luistertijd | Per uur audio |
|---|---|---|---|
| scenario's (1,6 u) | 3 → 3 | 0 s | 0 |
| stress zonder alleen-geluid (1,2 u) | 9 → 8 | −1 s | ≈ 0 |
| stress alleen geluid ×2 (0,3 u) | 83 → 86 (waarvan 4 nieuwe aandachtspunten) | +9 s | ≈ +10 regels, +30 s |
| AMI, overspraak (2,7 u) | 411 → 437 (waarvan 20 aandachtspunten) | +68 s | ≈ +10 regels, +25 s |
| YouTube, geen referentie (0,44 u) | aandachtsregels 76 → 100 (6 aandachtspunten) | +25 s | ≈ +55 regels, +57 s |
| jouw opname (0,11 u) | aandachtsregels 14 → 15 | +10 s | — |

**Wat dit betekent voor de medewerker:**
- Bij een gehoor dat lijkt op de scenario's (eigen microfoon per deelnemer, ADR-002) verandert
  de controlelast **niet**.
- Bij veel bijgeluid of overspraak komen er ongeveer 10 aandachtsregels per uur bij, samen
  ongeveer een halve minuut luisteren. Dat zijn bijna allemaal regels op plekken waar nu al een
  aandachtsregel in de buurt staat.
- Bij YouTube (rumoerig, spontaan) is de toename het grootst: ongeveer een minuut luisteren per uur.
  Dat komt vooral doordat lange dekkingsstukken in meer, kortere regels worden opgedeeld.
- **Nergens komt er een automatisch geaccepteerde regel bij.** De extra last is altijd
  zichtbaar en terug te luisteren.

## 7. Conclusie en implementatieadvies

**Positief, met één open punt.** Variant 2 + beveiliging:
- wint jouw zin vrijwel helemaal terug als aandacht, en het volledige fragment is terug te
  luisteren;
- laat op geen enkele set met referentie een uiting stil verdwijnen (het Perzische "nee" is weer
  een aandachtspunt);
- verandert geen enkele automatisch geaccepteerde regel, en ook niet de audio of de tijdlijn;
- kost bij normale opnames geen extra controle, en bij rumoerige opnames ongeveer een halve tot
  een hele minuut per uur.

**Open punt:** "Evet." in yt1 (§5), zonder referentie niet te beoordelen. Voorstel: bij de
implementatietest even terugluisteren. Is het echte spraak, dan toetst de beveiliging met
te grove grenzen, en dat is dan een fout in de implementatie, geen nieuw onderzoek.

### Wat te bouwen (na akkoord)

1. **`chunked_vad.py`**: `speech_band_activity(audio)` (300–3400 Hz, vloer p20 ± 30 s,
   ≥ +6 dB) en `merged_coverage_clips(regions, spans, duration_s, activity)` (max 3 s
   verlengen, nooit over tekst heen, samenvoegen < 2 s zonder tekst ertussen). Pure functies,
   eenheidstests.
2. **`backend._decode`, dekkingspass**:
   - samengevoegde clips decoderen;
   - de beveiliging zoals in §1 (`unresolved_coverage()`, apart decoderen met de bestaande
     `coverage_clips`, dubbele tekst weg);
   - aandachtspunten als segment zonder tekst, met `placeholder=True`.

   **Alleen voor Ververs** (`transcribe_full`, parameter `merge_coverage=True`). Het incrementele
   pad blijft zoals het is, want dat is niet gemeten.
3. **`TriviasServer.rebuild_channel_transcript`**:
   - een aandachtspunt wordt een regel met `text_final` `[mogelijk onverstaanbare spraak]` en
     `text_batch` leeg (het model gaf niets);
   - reden `spraak_zonder_tekst`, oordeel aandacht, `verwerking.herkomst_tekst` `markering`;
   - zelfde behandeling als `[geen betrouwbare tekst]`: telt mee in de teller ‹ ›, afhandelen via
     Corrigeren of Geen spraak, de AI krijgt het als `technisch_onzeker`.
4. **Herkomst:**
   - `refresh.models.<kanaal>.coverage` krijgt de instellingen (verleng-max, samenvoeggrens,
     energiedrempels, beveiliging aan) en de versie;
   - `REGELS_VERSIE` → `kwaliteit-2`;
   - ADR-001-tabel, API.md (reden-code), FO §13.8 en CLAUDE.md bijwerken.
5. **Tests:**
   - eenheidstests voor 1 en de beveiliging (incl. het geval "samengevoegd decoderen laat kort
     woord weg → apart → aandachtspunt");
   - op de pod: `rca_validatie.py` met variant ref tegen de nieuwe code. De uitkomst moet
     samen2 van deze meting zijn;
   - de regressietest `eigen_zachte_spraak_f880180d/verwachting.json`;
   - e2e-suite als slotcontrole;
   - daarna een echte Ververs van jouw sessie in de browser: terugluisteren van 193–206 s en
     van "Evet."

Niet in deze stap:
- het afspeelvenster verruimen (niet nodig: de regels sluiten aan);
- de signalering tijdens het gehoor en de kwaliteitsmaat per kanaal (§5 RCA).
