# Offline meting verbeteringen zachte spraak: samenvoegen, hoogdoorlaat, combinatie

Datum: 2026-12-22 · Branch: `feature/status-scheiding` · Vervolg op
`2026-12-22-rca-zachte-spraak.md` (§4, verbetering 1 en 2 + hoogdoorlaat als gerichte variant).
**Geen functionele wijziging.** Alles is offline gemeten op afgeleide kopieën; WAV's en de audio
voor Whisper zijn niet aangeraakt (behalve in variant hp/beide: daar alleen de invoer van de
spraakdetectie).

## 1. Wat is gemeten

| Variant | Wat er anders is dan nu |
|---|---|
| **ref** | huidige Ververs-verwerking (`transcribe_full` → `_decode`, codeversie 81aa3d6) |
| **samen** | alleen de dekkingspass (tweede spraakdetectie, drempel 0,35): stukken verlengd zolang de energie in het spraakbereik (300–3400 Hz) boven de lokale ruisvloer blijft (max 3 s per kant, nooit over bestaande tekst heen) en samengevoegd als ze < 2 s uit elkaar liggen zonder tekst ertussen |
| **hp** | alleen de invoer van de spraakdetectie (Silero, beide passes) gaat door een hoogdoorlaatfilter 150 Hz (Butterworth 4e orde), hetzelfde filter als in de oorzaakanalyse. Whisper krijgt de originele audio |
| **beide** | samen + hp |

Daarnaast per variant de voorgestelde **signalering** (verbetering 2): een markering "mogelijk
ontbrekende spraak" op elk stuk energie in het spraakbereik ≥ 0,5 s waar binnen 0,3 s geen tekst
staat.

**Materiaal** (bestaande testvoorzieningen, niets nieuws):
- jouw opname f880180d (employee, 402 s; WAV sha256 `0d008f57…4863`);
- de e2e-scenario's (19 kanalen; `ar_ma_routering` niet, die gebruikt een ander model);
- de stresssets uit de nulmeting (schoon, ruis 10/0 dB, geluiden, alleen geluid ×2, mic ver weg,
  zacht −30 dB; nl/tr/ar/fa + korte antwoorden);
- AMI ES2004a/IS1008a, dasspeld + headset, 4 kanalen × 600 s;
- 5 YouTube-opnames zonder referentie (alleen verschillen geteld).

Scripts: `2026-12-22-rca-zachte-spraak/rca_varianten.py` (meting, GPU) en
`rca_varianten_analyse.py` (analyse, lokaal). Ruwe uitvoer, analyse en jouw opname staan lokaal
buiten Git in `tests/e2e/scenarios/eigen_zachte_spraak_f880180d/` (ruw.json sha256
`150fdbdf…0619`), met `verwachting.json` als permanente regressietest.

**Hoe ingedeeld.** Een regel die in een variant nieuw is (niet in ref met dezelfde tekst en tijd):
- *teruggewonnen*: ≥ 50% van de woorden staat in de referentie op die plek;
- *mogelijk spraak*: er is referentiespraak op die plek, maar de tekst klopt grotendeels niet;
- *hallucinatie*: geen referentiespraak binnen 0,3 s.
"(herschreven)" = de regel vervangt een andere regel op dezelfde plek. Een regel die alleen in
tijd verschoof (zelfde tekst) telt niet als nieuw.

**Kosten en snelheid.** L4, 1 uur 46 minuten voor alle 4 varianten (≈ $1,25, met proef ≈ $1,50; plafond $5).
Rekentijd per variant gelijk binnen ruis (ref 42 s, samen 40 s, hp 31 s, beide 35 s op jouw
opname). Pod gestopt.

## 2. Jouw opname (193,7–206,0 s: "…transcriptie aan het testen en gaat allemaal heel stroperig. Kijk je mee in de logs?")

| Variant | Wat in het transcript staat | Oordeel | Markeringen in dit stuk |
|---|---|---|---|
| ref | "test" · "En strook." · "Kijk hier." | alle aandacht | 4 (over de gaten) |
| samen | "live transcriptie aan het testen" · "en ga al heel stroberig" · "kijk je mee" · "nog eens" (fout; is "in de logs") | alle aandacht | 0 (niet meer nodig) |
| hp | "test" · "En strook." · **"Kijk je mee in..."** | laatste automatisch geaccepteerd | 4 |
| beide | "live transcriptie aan het testen" · "en gaan we" · "heel stroberig" · **"Kijk je mee in..."** | laatste automatisch geaccepteerd | 1 |

- **Teruggewonnen gesproken tekst:** samen wint de hele zin vrijwel terug (als aandacht); hp
  herkent alleen "Kijk je mee in…" maar dan wel goed genoeg voor de hoofdpass.
- **Nieuwe fout tekst:** samen "nog eens" voor "in de logs" (aandacht).
- **Elders in jouw opname:**
  - samen verandert niets buiten dit stuk, behalve één nieuwe aandachtregel "...kans..." (95 s)
    en één verdwenen "GELACH" (251 s).
  - hp verandert 4 automatisch geaccepteerde regels: "live transcripts 3" → "Lifetranscripts 3",
    "halottolk" → "halal tolk", één zin in tweeën gesplitst ("Niet hallo Tonk." +
    "Hoe kom je daar nou weer bij?"), en "Kloot. …" → "klomp. Klot. …". Daarnaast: nieuw
    "GELUID VAN MACHINES" (85 s) en "Ah." → "ZE ZUCHT" (175 s).
  - hp laat de aandachtregel **"Ja." (1:51) verdwijnen, zonder markering**. Ik weet niet of daar
    echt "ja" gezegd is; als dat zo is, is dat een stil verlies. Graag even terugluisteren.

## 3. Alle sets met referentie (scenario's + stress + AMI; 15.679 referentiewoorden)

| | ref | samen | hp | beide |
|---|---|---|---|---|
| Woorden weg (niet herkend) | 567 | 566 | 559 | 562 |
| Woorden fout | 1805 | 1809 | 1830 | 1834 |
| Woorden extra | 3705 | 3678 | 3675 | 3645 |
| Uitingen helemaal gemist | 4 | **5** | 4 | **5** |
| Regels zonder spraak ("verzonnen") | 720 | 706 | 708 | 694 |
| …daarvan automatisch geaccepteerd | 249 | 249 | 247 | 247 |
| Automatisch geaccepteerde regels veranderd (weg / nieuw) | – | **0 / 0** | 235 / 250 | 236 / 250 |
| Regels alleen in tijd verschoven | – | 86 | 797 | 809 |

Zonder AMI (alleen scenario's + stress, 10.039 woorden): samen weg 147→147, fout 1334→1334; hp
weg 147→**152**, fout 1334→1338; 70 geaccepteerde regels veranderd.

### 3.1 Per categorie zoals gevraagd

**1. Daadwerkelijk teruggewonnen gesproken tekst**
- samen: jouw opname, plus 1 nieuw + 3 herschreven in AMI en 1 herschreven in stress. In
  scenario's en de rest van stress niets teruggewonnen; daar ontbrak, op een paar korte
  antwoorden na, ook niets.
- hp: 8 nieuw + 153 herschreven, maar per saldo gaan er net zoveel goede woorden af als bij
  (fout +25, weg −8). Op scenario's en stress zonder AMI per saldo **meer** weggevallen
  woorden (147 → 152).
- beide: als hp.

**2. Mogelijk gesproken tekst die een aandachtspunt krijgt** (regel op spraak, tekst klopt niet)
- samen: 3 nieuw + 17 herschreven, alle aandacht (vrijwel alles AMI: overspraak van andere
  sprekers in dasspeld/headset).
- hp: 12 + 65; beide: 12 + 75.

**3. Nieuwe hallucinaties** (regel waar geen spraak is)
- samen: 5 nieuw + 37 herschreven, **allemaal aandacht**. Bijna alles op `alleen_geluid` en AMI.
  Het totaal aan verzonnen regels daalt (720 → 706): samenvoegen vervangt snippers door minder
  maar langere stukken.
- hp: 73 + 154. In AMI zijn 3 nieuwe hallucinaties automatisch geaccepteerd, en 66
  herschreven regels ook (die vervangen een al geaccepteerde verzonnen regel; netto
  249 → 247). Opvallend: in `muziek_zacht_tr` 9 extra regels
  "[geen betrouwbare tekst]" over de muziek, en in `alleen_geluid` meer van dezelfde.

**4. Onterechte detectie van achtergrondgeluid als spraak**
- samen: verandert de spraakdetectie niet, alleen de lengte van de dekkingsstukken; zie 3.
- hp: ja, meetbaar. De gefilterde detectie laat muziek en machinegeluid vaker door
  (muziek_zacht_tr: 7 → 16 regels; jouw opname: "GELUID VAN MACHINES"). Logisch: het filter
  haalt juist het laagfrequente deel weg dat de detectie nu helpt "geen spraak" te zeggen.

**5. Verslechtering van bestaande correcte transcripties**
- samen: **geen enkele automatisch geaccepteerde regel veranderd**, scenario's identiek.
  **Wél één regressie:** in `stress:schoon/kort_fa` verdween op 4,4 s de enige regel bij het
  korte antwoord "نه" ("nee", 0,13 s). In ref stond daar een foute aandachtregel
  ("موسیقی", "muziek"). Door het samenvoegen met het volgende stuk liet Whisper het korte
  woord weg, en de markering vangt het niet omdat het korter is dan 0,5 s. Een aandachtspunt
  verdween dus stil. Dat is precies het soort verlies dat niet mag.
- hp: 235 geaccepteerde regels gewijzigd (70 buiten AMI), op scenario's en stress licht slechter
  (zie tabel). Alleen al op jouw opname 4 gewijzigde geaccepteerde zinnen en 1 mogelijk
  verdwenen "Ja.".

## 4. Signalering "mogelijk ontbrekende spraak" (los van herkenning)

| Set | Markeringen | op echte spraak | op geen spraak |
|---|---|---|---|
| jouw opname 193–206 s | 4 | 4 (dekken precies de gaten) | 0 |
| scenario's | 4 | 1 | 3 |
| stress schoon / ruis / zacht / mic ver weg | 0 | 0 | 0 |
| stress geluiden | 50 | 6 | 44 |
| stress alleen geluid (×2) | 197 | 0 | 197 |
| AMI | 635 | 38 | 597 |
| **Totaal met referentie (ref)** | **886** | **45** | **841** |

- Op jouw opname doet de signalering wat ze moet: 4 markeringen precies over de stukken die
  zonder tekst waren.
- Daarbuiten vooral vals alarm. Deuren, typen, muziek en (bij AMI) andere sprekers geven
  energie in het spraakbereik. 45 van de 886 markeringen staan op echte spraak van het kanaal.
- Ze **mist** de echt gemiste uitingen in de stresssets (4–5 korte antwoorden < 0,5 s, zoals het
  Perzische "nee" hierboven).
- Met samen/hp/beide verandert dit nauwelijks (881 / 876 / 866 markeringen).
- **Oordeel:** in deze vorm niet bruikbaar als zichtbare markering in het transcript. De
  enkele terechte markering verdwijnt tussen tientallen valse, en de kortste antwoorden worden
  niet gevangen. Een energiemaat alleen kan spraak niet van geluid onderscheiden.

**Teruggewonnen tekst en waarschuwing apart:** in deze meting levert alleen *samen* op jouw
opname echte teruggewonnen tekst; de waarschuwing (markering) leverde alleen op jouw opname
iets terechts op. Beide zijn hierboven apart geteld.

## 5. Conclusie en advies

| Variant | Wint terug | Risico | Advies |
|---|---|---|---|
| samen | jouw zin vrijwel helemaal, als aandacht | 1 stil verloren aandachtspunt (kort antwoord); hallucinaties blijven aandacht | **ja, met één voorwaarde** (hieronder) |
| hp | "Kijk je mee in…" goed en zelfs geaccepteerd | verandert honderden geaccepteerde regels, meer geluid als spraak, licht slechter op scenario's/stress | **nee**, niet in deze vorm |
| beide | het meest op jouw opname | erft alle risico's van hp + de regressie van samen | nee |
| signalering (energie) | – | 841 van 886 markeringen vals | **nee**, niet als markering in het transcript |

**Voorwaarde bij samen:** geen stil verlies door samenvoegen. Elk oorspronkelijk dekkingsstuk
(dat de tweede spraakdetectie wél als spraak zag) dat na het samengevoegde decoderen geen
tekst heeft, krijgt alsnog een aandachtsregel, of wordt apart gedecodeerd zoals nu. Daarmee
was "نه" weer een aandachtspunt geweest.

Deze markering steunt op de spraakdetectie (drempel 0,35) en niet op energie, dus het
vals-alarmprobleem van §4 speelt hier niet op dezelfde manier. **Wel ongemeten.** Eén
herhaalmeting van samen + voorwaarde op dezelfde sets (≈ 2 uur L4, ≈ $1,50) toont of dat klopt.

**Wat dit niet oplost:**
- dat "in de logs" fout als "nog eens" verschijnt; het blijft wel aandacht;
- het onderscheid tussen spraak en geluid voor een signalering. Dat hoort bij de
  kwaliteitsmaat per kanaal (§4 punt 5 van de RCA). Niet in deze ronde.

## 6. Aangetoond vs. vermoeden

- **Aangetoond:**
  - samen verandert op 15.679 referentiewoorden geen enkele automatisch geaccepteerde regel;
  - samen laat één kort antwoord stil verdwijnen;
  - hp verandert honderden geaccepteerde regels en laat meer muziek door als spraak;
  - de energiesignalering geeft vooral vals alarm.
- **Vermoeden:**
  - dat de voorwaarde de regressie van samen opheft zonder nieuwe valse aandachtsregels;
  - of "Ja." op 1:51 in jouw opname echt gezegd is (terugluisteren).
