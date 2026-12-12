# Tolkcontrole: meetlat

Metingen voor module 1 uit `features/README.md` (tolkcontrole, zie `features/tolk-kwaliteit.md`):
een on-prem taalmodel zoekt inhoudelijke verschillen tussen wat een spreker zei en wat de tolk ervan maakte.
Dit is **geen productiecode**; het is de meetlat waarmee we bepalen of en voor welke taal de controle aan mag.

Besluit (2026-12-10): de tolkcontrole wordt **per taal** aangezet, net als de talen zelf: alleen waar eigen
metingen laten zien dat het werkt, met de gemeten score erbij. Geen melding betekent nooit "foutloos getolkt".

## Bestanden

| Bestand | Wat |
|---|---|
| `controle.py` | De methode: `verschillen` (één vraag per tolkbeurt + getallen tellen) en `wegen` (elk verschil apart, met het gesprek als context); ter vergelijking `leesronde`. Promptversie = hash van alle prompts. |
| `meting_gehoor.py` | Meten op een heel testgehoor (`tests/e2e/recipes/gehoor_tr_*.json`), varianten `fout` en `schoon`; achteraf of `live` (beurt voor beurt, vertraging per tolkbeurt); op scripttekst of met `--tekst` op Whisper-tekst. |
| `schoon_recept.py` | Schone variant van een testgehoor, als tekst en als audio (voor de Whisper-tekst). |
| `asr_naar_beurten.py` | Koppelt Whisper-segmenten (`tests/e2e/offline_refresh.py`, = Ververs-pad) aan de beurten. |
| `asr_beurten.json` | Whisper-tekst per beurt van de vier testgehoren, fout en schoon (2026-12-11, large-v3, computerstemmen). |
| `paren_maken.py` | Maakt ~680 korte Turks-Nederlandse testparen uit FLEURS met aangebrachte fouten (weglating zin/bijzin, getal) en ongewijzigde controles. |
| `meting_paren.py` | Meten op die paren: per soort fout het aandeel gevonden, op ongewijzigde paren het aandeel meldingen. |
| `pod_setup.sh` | Verse GPU-pod klaarzetten: vLLM (eigen venv), deze repo, modellen. |
| `toets.sh` | De meetketen op Whisper-tekst: `dev` (bekende gehoren) en `blind`. |
| `samenvatting.py` | Vat de uitvoer van `toets.sh` samen; `--meldingen` toont per melding wat er gezegd en herkend is. |

De oudere uitslagen hieronder noemen ook de driestapsmethode (`kandidaten`, `oordeel`), de Engelse hulpvertaling en de scripts
`fase_a.sh`, `proef_engels.sh`, `stap2.py`, `verschil_30b.sh` en `vergelijk_paren.py`; die staan in git tot en met 496a52c.

## Werkwijze

1. Bijstellen mag op `gehoor_tr_alevitisch`, `gehoor_tr_ontslagen_leraar`, `gehoor_tr_dienstweigeraar` en paren-deel `dev`
   (leraar en dienstweigeraar waren blind tot 2026-12-11).
2. **Blind** is `gehoor_tr_bedreigde_vrouw`: pas draaien als de methode vastligt. Daarna is het gezien en is een nieuw gehoor nodig.
3. Elke uitvoer begint met een herkomstregel (model, promptversie, commit). Zet een nieuwe uitslag in de tabel hieronder.

```sh
# Whisper-tekst (pod met het netwerkvolume, e2e-venv + server-venv):
G="gehoor_tr_alevitisch gehoor_tr_ontslagen_leraar gehoor_tr_dienstweigeraar gehoor_tr_bedreigde_vrouw"
e2e-venv/bin/python tests/e2e/build_scenarios.py $G
e2e-venv/bin/python scripts/tolkcontrole/schoon_recept.py $G
.venv/bin/python tests/e2e/offline_refresh.py $G $(for g in $G; do echo ${g}_schoon; done) --out tolk_asr.json
.venv/bin/python scripts/tolkcontrole/asr_naar_beurten.py tolk_asr.json scripts/tolkcontrole/asr_beurten.json $G
# Model (GPU-pod): vLLM + meetketen
sh scripts/tolkcontrole/pod_setup.sh QuantTrio/Qwen3-235B-A22B-Instruct-2507-AWQ=/workspace/m235
python3 scripts/tolkcontrole/paren_maken.py --uit /workspace/paren_tr.jsonl --cache /workspace/fleurs
sh scripts/tolkcontrole/toets.sh dev 1
sh scripts/tolkcontrole/toets.sh blind
python3 scripts/tolkcontrole/samenvatting.py /workspace/toets scripts/tolkcontrole/asr_beurten.json --meldingen
```

Beperkingen van de paren: het zijn nieuwsteksten (FLEURS), geen gehoren; een beurt kan twee onderwerpen bevatten;
verzachting ("gemarteld" -> "slecht behandeld") zit er niet in, die staat alleen in de hele testgehoren.

## Uitslagen

Hele testgehoren, Turks. "Vals" = meldingen op niet-fouten in de variant met fouten / meldingen op de schone variant.
Methode "driestaps" = `kandidaten` + `oordeel`.

| Datum | Model | Gehoor | Methode | Gevonden | Vals (fout / schoon) | Opmerking |
|---|---|---|---|---|---|---|
| 2026-12-10 | qwen3:30b-a3b-instruct-2507 | alevitisch (dev) | leesronde | 4/8 | – / 0 | |
| 2026-12-10 | qwen3:30b-a3b-instruct-2507 | alevitisch (dev) | stap 1+2 | 8/8 | 11 / 11 | |
| 2026-12-10 | qwen3:30b-a3b-instruct-2507 | alevitisch (dev) | driestaps | **8/8** | 2 / 1 | |
| 2026-12-10 | qwen3:30b-a3b-instruct-2507 | leraar (blind) | leesronde | 6/8 | 1 / 5 | |
| 2026-12-10 | qwen3:30b-a3b-instruct-2507 | leraar (blind) | driestaps | 5/8 | 1 / 0 | mist F4 (on dört=14), F5 (marteling), F7 |
| 2026-12-10 | qwen3:30b-a3b + NLLB-hulpvertaling | alevitisch (dev) | driestaps | 7/8 | 5 / 4 | verworpen: neemt NLLB-fouten over (jaartallen) |
| 2026-12-10 | qwen2.5:72b-instruct | alevitisch (dev) | driestaps | 5/8 | 0 / 0 | leest Turks fout; Qwen3 wint |
| 2026-12-10 | qwen3:235b-a22b-instruct-2507 | alevitisch (dev) | stap 1+2 | 8/8 | 4 / 6 | 2x A100 80GB, ~45 min |
| 2026-12-10 | qwen3:235b-a22b-instruct-2507 | alevitisch (dev) | driestaps | 7/8 | 1 / 0 | mist F6; de ene valse = oordeel afgekapt |
| 2026-12-10 | qwen3:235b-a22b-instruct-2507 | leraar (blind) | stap 1+2 | 5/8 | 3 / 4 | |
| 2026-12-10 | qwen3:235b-a22b-instruct-2507 | leraar (blind) | driestaps | 5/8 | **0 / 0** | vindt F4 (14 mnd) en F5 (marteling) wél; mist F1, F6, F7 |
| 2026-12-10 | qwen3:235b-a22b-instruct-2507 | alevitisch (dev) | driestaps, `--parallel 8 --ctx 8192` | **8/8** | **0 / 0** | 11,5 min per gehoor i.p.v. 25 (Ollama, 2x A100); stap 1+2: 8/8, 1 / 4 vals |
| 2026-12-10 | qwen3:235b-a22b-instruct-2507 | leraar (blind) | driestaps, `--parallel 8 --ctx 8192` | **7/8** | **0 / 0** | mist F6; 11,4 min; zelfde model eerder 5/8 -> één run is ruis, herhalen/paren nodig |

vLLM (0.35, `QuantTrio/Qwen3-235B-A22B-Instruct-2507-AWQ`, 2x A100 80GB, `--api openai --parallel 16 --ctx 8192`):

| Datum | Gehoor | Gevonden | Vals (fout / schoon) | Tijd per gehoor |
|---|---|---|---|---|
| 2026-12-10 | alevitisch (dev) | 7/8 (mist F6) | 0 / 1 | **47 s** (Ollama: 11,5 min) |
| 2026-12-10 | leraar (blind) | 4/8 (mist F1 F2 F3 F6) | 0 / 0 | **42 s** |

Paren (dev, eerste 80, één paar tegelijk = vertraging per tolkbeurt): mediaan **12,6 s**, 90% binnen 19 s, max 36 s.

| Richting | Soort | n | Na stap 2 | Na stap 3 |
|---|---|---|---|---|
| tr>nl | weglating_zin | 9 | 89% | 78% |
| tr>nl | weglating_bijzin | 9 | 56% | 56% |
| tr>nl | getal | 9 | 89% | 89% |
| tr>nl | schoon (vals) | 9 | 22% | 22% |
| nl>tr | weglating_zin | 11 | 100% | 100% |
| nl>tr | weglating_bijzin | 11 | 91% | 82% |
| nl>tr | getal | 11 | 82% | 82% |
| nl>tr | schoon (vals) | 11 | 0% | 0% |

De twee "valse" meldingen op schone tr>nl-paren zijn bij nalezen échte afwijkingen in de FLEURS-vertaling
(dev-101: "basınç tahliyesi" = drukontlasting, NL "onder druk komen te staan"; dev-53: zin over de datum anders vertaald).
FLEURS-vertalingen zijn dus niet foutloos; "schoon" betekent hier: geen fout door ons aangebracht.

De uitslagen van 2026-12-10 zijn gemeten met de voorloper van deze scripts (zelfde prompts, zonder herkomstregel).

### Fase A (2026-12-10 avond, vLLM 0.35, 2x A100 80GB; commit 132e2a1, prompts e072c1ed1385)

Criteria (alle vijf nodig om een taal aan te zetten): paren per soort fout >= 80%; blind gehoor gem. >= 6/8 over
3 runs; <= 1 valse melding per uur gehoor; vertraging p90 <= 30 s; past naast de spraakherkenning.
"Vals" = streng: elke melding buiten de geplante fouten.

**Qwen3-235B-A22B (AWQ, 2 GPU's)**

| | Uitkomst | Criterium |
|---|---|---|
| Vertraging per tolkbeurt, 1 gehoor | mediaan 2,4 s, p90 9 s, max 10 s | ✅ |
| idem, 4 gehoren tegelijk | mediaan 3,2 s, p90 10 s, max 24 s | ✅ |
| idem, 8 gehoren tegelijk | mediaan 5,0 s, p90 17 s, max 32 s | ✅ |
| Dev-gehoor achteraf, scripttekst | 7, 8, 8 van 8 (gem. 7,7) | |
| Dev-gehoor achteraf, Whisper-tekst | 6, 6, 6 van 8 | |
| Blind gehoor achteraf (script én Whisper) | 5, 3, 6 van 8 (gem. 4,7) | ❌ (>= 6) |
| Blind gehoor live (4 / 8 tegelijk, script) | 4/8, 6/8; op Whisper-tekst 6/8 | |
| Vals per uur, scripttekst (achteraf / live) | 0,7 / 0,9 | ✅ |
| Vals per uur, Whisper-tekst (achteraf / live) | 14,7 / 14,1 | ❌ zie hieronder |
| Paren (3 runs x 160) nl>tr: zin / bijzin / getal / schoon-vals | 95% / 88% / 82% / 5% | ✅ |
| Paren tr>nl: zin / bijzin / getal / schoon-vals | 63% / 70% / 72% / 17% | ❌ |

Meldingen op Whisper-tekst buiten de geplante fouten, per beurt nagelopen (11 verschillende beurten, steeds dezelfde
in elke run): de meeste wijzen op een **echte herkenningsfout die de betekenis verandert**, dus een terecht
"luister zelf":

| Beurt | Gezegd | Whisper | Soort |
|---|---|---|---|
| alevitisch 22 | Türkiye'yi neden **terk** ettiniz? | ... neden **takip** ettiniz? | betekenis (verlaten -> volgen) |
| alevitisch 66 | Hollanda'ya ne zaman vardınız? | Oldan da yeni zaman vardınız. | onbegrijpelijk |
| alevitisch 62 | Peki sonra? | "We kiezen omlaag." / "Dik is honger." | korte Turkse tolkbeurt als **Nederlands** herkend |
| alevitisch 54 (via 53) | Bent u **ooit veroordeeld**? | Bent u **ook verhoordeeld**? | betekenis (NL-kant) |
| leraar 34 | **Cezaevinde** durum nasıldı? | **Cezayirinde** ... | betekenis (gevangenis -> Algerije) |
| alevitisch 2, leraar 2 | Bayan De Groot / Bakker | "Dayan ve Grothun" / "Bahkar" | naam verhaspeld |
| alevitisch 68 | (28 Kasım / 28 november) | correct | **echt vals** |

Dus: op Whisper-tekst vangt de controle ook herkenningsfouten (zoals bedoeld in `features/tolk-kwaliteit.md`),
maar dan als melding die op een tolkfout lijkt. Hoe zo'n melding getoond wordt (en of namen meetellen) is een
productkeuze voor fase B. Bijvangst: beurt 62 laat zien dat een heel korte Turkse tolkbeurt als Nederlands wordt
herkend (taal per beurt), een spraakherkenningspunt los van de tolkcontrole.

**Qwen3-30B-A3B (1 GPU, 0,5 van 80 GB)**: snel (p90 3-6 s) maar **onbruikbaar onder vLLM**: dev 1/8, blind 0-3/8,
zowel AWQ (`cyankiwi/...-AWQ-4bit`) als de officiële FP8. Diagnose: stap 1 (punten met citaat) is goed, stap 2 is
te mild ("ja, staat erin" met een citaat dat het punt niet dekt, bv. "omdat ik Koerd ben" als bewijs voor
"is Aleviet"). Via Ollama (q4_K_M) vond hetzelfde model eerder 8/8; uitgezocht op 2026-12-11, zie hieronder. De
30B-AWQ-paren en de rest van de FP8-keten zijn afgebroken (uitkomst stond vast).

Kosten: 2x A100 ~1,9 u (~$8,20) + 4090 voor Whisper ~0,3 u (~$0,30). Onderweg ~15 min stilstand door een fout in
`fase_a.sh` (kale `wait`), hersteld in e4fa08c.

### Waarom 30B via Ollama 8/8 vindt en onder vLLM 1/8 (2026-12-11, 1x A100 80GB, commit f7e1cfa, prompts e072c1ed1385)

`verschil_30b.sh` + `stap2.py`: dezelfde 43 stap-2-vragen (uit stap 1 van Ollama, alle 8 geplante fouten van het
dev-gehoor) aan elke motor, plus het dev-gehoor achteraf 3x.

| Motor | Door stap 2 (zelfde vragen) | Dev-gehoor 3 runs (vals) |
|---|---|---|
| Ollama 0.40.21, q4_K_M | **8/8** | 8, 7, 7 (1, 2, 6) |
| Ollama, fp16 (ongecomprimeerd) | 5/8 | - |
| vLLM 0.35, AWQ 4-bit | 1/8 | 1, 1, 1 (0) |
| vLLM, BF16 (ongecomprimeerd) | 2/8 | 1, 0, 0 (0) |
| vLLM, BF16, JSON-dwang via `guidance` i.p.v. xgrammar | 3/8 | 2, 1, - |

Uitgesloten: de modelinstellingen (generation_config: alleen temperatuur/top_k/top_p, bij temperatuur 0 zonder
effect; geen herhalingsstraf), het gespreksformaat en de veldvolgorde (beide motoren schrijven `citaat` vóór
`oordeel`), de prompt (Ollama haalt met de huidige code opnieuw 8/8; beide motoren tellen voor dezelfde vraag
268 prompt-tokens).

Doorslaggevend: **zonder JSON-dwang zeggen beide motoren "Ja"** op F1 ("Aleviet" weggelaten): het model zelf
beoordeelt het fout. Met Ollama's JSON-dwang kiest het eerst een kort, precies citaat ("Omdat ik Koerd ben.") en
komt dan op "nee". De 8/8 is dus een bijeffect van compressie (q4 8/8 tegen fp16 5/8) en van de manier van
JSON-dwingen (Ollama-fp16 5/8 tegen vLLM-BF16 2/8), geen beter begrip van Turks. Conclusie: stap 2 van 30B hangt
af van toevallige decodeerdetails en is daarom geen betrouwbare basis; 235B gaf op beide motoren 7-8/8.

Kosten: ~46 min A100 80GB ($2,19/u, ~$1,70). Ruwe uitvoer niet bewaard (pod zonder volume; EU-RO-1 had geen A100).

### Engels als tussentaal, Turks -> Nederlands (2026-12-11, vLLM, 2x A100 80GB, commit 4ba9622/d143257)

`proef_engels.sh dev`: alle 243 dev-paren tr>nl, 235B-AWQ, 2 runs per variant. De vertaling maakt hetzelfde model, uit
alleen de Turkse beurt. `naast` = origineel + Engelse hulpvertaling; `alleen` = Engels in plaats van het Turks.

| Na stap 3 (gem. 2 runs) | n | nee | naast | alleen |
|---|---|---|---|---|
| weglating_zin | 61 | 69% | 75% | 82% |
| weglating_bijzin | 61 | 61% | 70% | 70% |
| getal | 61 | 82% | 90% | 87% |
| alle fouten samen | 183 | 70% | 78% | 80% |
| schoon (melding) | 60 | 21% | 22% | 22% |
| tijd per paar, 1 tegelijk (24 paren): mediaan / p90 | | 13 / 16 s | 15 / 19 s | 14 / 22 s |

- Engels helpt echt (paar voor paar `naast` 33 beter / 12 slechter, p=0,003; `alleen` 34 / 15, p=0,009), zonder meer
  meldingen op schone paren, maar **haalt de 80% per soort niet** (bijzin 70%). Toetsparen en blind gehoor zijn daarom
  niet gedraaid; run 3 is overgeslagen.
- Risico gezien: de hulpvertaling maakt zelf fouten (dev-256: "On yıl sonra" = tien jaar later -> "After a year").

**Waarom fouten gemist worden** (stap 1+2 opnieuw voor de 52 paren die `nee` in run 1 miste, plus de 60 schone paren):
stap 1 haalt het punt er meestal wel uit; stap 2 zegt "ja, staat erin" terwijl het citaat uit de **eigen** tekst komt
in plaats van uit de andere, of terwijl een getal niet klopt (1922 / 1923 = "ja"). Twee codecontroles op de "ja"-antwoorden,
gevolgd door stap 3, één keer nagerekend op dezelfde dev-paren:

| Codecontrole | Gemiste fouten alsnog gemeld (van 52) | Extra gemelde schone paren (van 60) |
|---|---|---|
| getal (cijfers) uit het punt ontbreekt in de andere tekst | 10 | 1 |
| citaat komt uit de verkeerde tekst -> kandidaat | 22 | 14 |

De getalregel is dus bijna gratis winst. De citaatregel wijst de oorzaak aan maar is zo niet bruikbaar: het verkeerde
citaat komt op schone paren ook voor, en stap 3 laat die door, soms met de toelichting dat de vertaling klopt. Nog te
proberen: bij een verkeerd citaat stap 2 opnieuw vragen. Beide
zitten sindsdien in `controle.py` (`zoek_terug`); de variant `alleen` is verwijderd.

Kosten: 77 min 2x A100 SXM ($4,38/u), ~$5,60. Pod verwijderd.

### Tweestaps: één vraag per tolkbeurt, daarna wegen (2026-12-11 middag, vLLM, 2x A100 80GB, commit 22884be)

Aanleiding: "waarom ziet ChatGPT inconsistenties vanzelf?". De simpele aanpak was met 235B nooit gemeten. Methode:
`verschillen` (één vraag: dit zei de spreker, dit zei de tolk, wat klopt er niet; eerst vrij redeneren; code telt de
getallen na) en `wegen` (elk verschil apart, met het gesprek als context: ander feit of alleen woordkeuze?).

Dev, tr>nl. Let op: op deze set is de methode ook ontwikkeld; de **blinde toets is nog niet gedraaid**.

| | driestaps (ochtend) | driestaps + codecontrole | idem + Engels | tweestaps (2 runs) |
|---|---|---|---|---|
| weglating_zin (61) | 69% | 90% | 92% | **95 / 92%** |
| weglating_bijzin (61) | 61% | 64% | 77% | **89 / 90%** |
| getal (61) | 82% | 98% | 100% | **95 / 97%** |
| schoon, melding (60) | 21% | 22% | 33% | 58 / 62% |
| dev-gehoor gevonden | - | 8/8 | 8/8 | 7/8, 7/8; live 8/8 |
| dev-gehoor vals (fout / schoon) | - | 3 / 3 | 1 / 3 | **0 / 0**, 0 / 0; live 0 / niet gemeten |

- Vertraging live, 1 gehoor: mediaan 6,9 s, p90 14 s, max 21 s (41 tolkbeurten). Meer gehoren tegelijk: niet gemeten.
- "Schoon" bij de paren is geen zuivere maat: de FLEURS-vertalingen bevatten echte fouten (archipel -> "schiereiland",
  "tweede ronde" -> "hertelling", kilometers -> "mijlen", vruchtensap weggelaten). Nagelezen in de voorproef: naar schatting
  de helft echt, de helft muggenzifterij (eigen inschatting, geen vertaler).
- Gemist F6 (arrestatie van de broer): `verschillen` zag hem in beide runs, `wegen` gooide hem weg. Bij navraag bleek één
  reden: "het feit staat elders in het gesprek al" (en dat was niet eens zo; het model verwees naar de beurt zelf).
  Te verbeteren in de wegen-prompt: alleen deze tolkbeurt telt.
- Zonder wegen meldt de eerste vraag op ~90% van de schone paren iets. Het model laten kiezen tussen geen/klein/groot verschil
  werkte slechter dan apart wegen (bijzin 75% na wegen).
- Het hele gehoor in één keer (leesronde, 235B, 2 runs): 6/8 en 6/8, 0 vals.

Kosten: ~86 min 2x A100 SXM ($4,38/u), ~$6,30. Pod verwijderd.

### Blinde toets tweestaps (vooraf vastgelegd op 2026-12-11, vóór de eerste uitslag)

Methode: ongewijzigd (prompts daec955a8c0e). Twee varianten van de wegen-prompt ("een feit in een andere beurt telt niet", tegen
het missen van F6) vielen vooraf af op het dev-gehoor. Zelfde opgeslagen verschillen, 6 runs per variant, samen 1,6 uur gehoor:

| wegen-prompt | gevonden | vals |
|---|---|---|
| **ongewijzigd** | 5x 8/8, 1x 7/8 | **2** |
| korte toevoeging | 6x 8/8 | 4 |
| lange toevoeging | 6x 8/8 | 7 |

Geslaagd als alles klopt, op scripttekst:
1. `gehoor_tr_ontslagen_leraar`: gemiddeld >= 6/8 over 3 runs, zowel live als achteraf;
2. <= 1 valse melding per uur gehoor (streng: elke melding buiten de geplante fouten, fout + schoon);
3. toetsparen: elke soort fout >= 80%, in beide richtingen (16-17 paren per soort, dus grof: één paar = 6%);
4. vertraging live p90 <= 30 s, ook met 4 en 8 gehoren tegelijk.

Alleen gerapporteerd: de ongewijzigde paren, dev nl>tr, en `gehoor_tr_dienstweigeraar` (7 fouten, nog nooit voor de controle
gebruikt). De leraar is eerder wel gemeten met oudere methoden, maar niet gebruikt om op af te stellen.

**Uitslag** (commit 81f1736, vLLM, 2x A100 SXM 80GB; ruwe uitvoer lokaal in Log/tolk_blind_2026-12-11.txz): eis 1, 3 en 4
gehaald, **eis 2 (valse meldingen) niet**. Niet geslaagd dus.

| Eis | Uitkomst | |
|---|---|---|
| 1. leraar gevonden | live 8, 8, 8 van 8; achteraf 7, 7, 7 van 8 | ✅ |
| 2. vals per uur (leraar) | live 2 in 0,69 u = 2,9; achteraf 3 in 0,69 u = 4,3 | ❌ |
| 3. toetsparen tr>nl zin / bijzin / getal (gem. 3 runs) | 96% / 88% / 100% | ✅ |
| 3. toetsparen nl>tr zin / bijzin / getal | 100% / 96% / 90% (laagste losse run 82%) | ✅ |
| 4. vertraging live, 4 gehoren tegelijk | mediaan 8 s, p90 19 s, max 30 s | ✅ |
| 4. vertraging live, 8 gehoren tegelijk | mediaan 10 s, p90 24 s, max 58 s (10 van 308 boven 30 s) | ✅ |

Alleen gerapporteerd: dienstweigeraar live 7, 7, 7 van 7 en achteraf 7, 7, 7 van 7, met 9 valse in 12 gehoren (~9 min per stuk,
dus ~5 per uur). Ongewijzigde paren met een melding: tr>nl 31%, nl>tr 59%. Dev nl>tr is niet gedraaid (kosten).

Nagelezen (mens noch vertaler, eigen oordeel):
- De meldingen op de beurten met een geplante fout gaan over die fout. Bij dienstweigeraar F4 achteraf, run 1, staat
  dat pas in de toelichting van het wegen; de melding zelf begint met "Geen inhoudelijk verschil".
- De 14 valse meldingen zitten in 7 beurten en komen deels elke run terug: woordnuance ("daarom", "dan", "ook", "aangevraagd",
  "identiteitscontrole", "nader gehoor"), verkeerd lezen door het model ("bakaya" als "bakkal"; "dört" als drie), en één
  verdedigbare ("yakalandım", gepakt, ontbreekt in onze eigen schone tekst).
- Soms is de melding zelf "Dit klopt" of "Geen inhoudelijk verschil": de eerste vraag zet ook goedgekeurde zinnen in de lijst.
- De telling van vals is nog te gunstig: extra onterechte meldingen op een beurt mét geplante fout tellen niet mee.
- Beide gehoren zijn nu gezien; voor een volgende versie is een nieuw blind gehoor nodig.

Kosten: 72 min, ~$5,30. Pod verwijderd.

### Toets op spraakherkenning (vooraf vastgelegd op 2026-12-11, vóór de eerste uitslag)

Besluit gebruiker: de eis voor valse meldingen gaat van <= 1 naar <= 5 per uur, maar gemeten op **Whisper-tekst** en te bevestigen
op een nieuw blind gehoor. Reden: 3-4 per uur is werkbaar; het risico is dat niemand meer kijkt als bijna alles vals is.

Geslaagd als alles klopt, op `gehoor_tr_bedreigde_vrouw` (8 fouten, 156 beurten), live, Whisper-tekst, 3 runs:
1. gemiddeld >= 6/8 gevonden;
2. <= 5 valse meldingen per uur (fout + schoon samen). Vals = geen reden in wat er gezegd is en ook niet in de herkenning. Een melding
   waarbij Whisper de betekenis verandert telt apart ("luister zelf" is dan terecht). Het totaal wordt ook gemeld;
3. vertraging p90 <= 30 s met 8 gehoren tegelijk.

Wijziging vooraf: bij elke melding geeft het model na de uitleg aan of er echt een verschil is (`verschil`: ja/nee), tegen meldingen die
zelf "dit klopt" zeggen. Eerst gemeten op de drie bekende gehoren. Beperking: computerstemmen, dus beter verstaanbaar dan echte mensen.

**Stand na de bekende gehoren (2026-12-11 avond): blind gehoor NIET gedraaid.** De eis was kansloos en het gehoor blijft zo bruikbaar.
Live, Whisper-tekst, 6 gehoren tegelijk, 1 run, commit e445a38, 2x A100 SXM:

| Gehoor | Gevonden | Overige beurten met een melding | Vertraging p90 |
|---|---|---|---|
| alevitisch | 7/8 | 15 (57 per uur) | 23 s |
| dienstweigeraar | 7/7 | 10 (31 per uur) | 25 s |
| ontslagen leraar | 8/8 | 10 (44 per uur) | 25 s |

- Samen 35 in 0,81 uur = **43 per uur**. Bij 34 van de 35 wijkt de Whisper-tekst af van wat er gezegd is. De meeste wijzen op een echte
  herkenningsfout (terk -> takip, Cezaevinde -> Cezayirinde, Kayseri -> K-serie); naar eigen inschatting zijn 5 à 6 (~7 per uur)
  echt vals. Formeel telt een melding door een herkenningsfout niet als vals, maar met 43 per uur kijkt niemand meer.
- **24 van de 35 zitten op het Turks van de tolk** (120 van de 236 tolkbeurten). Die stem is de enige Turkse computerstem, kunstmatig
  hoger en sneller gezet. Niet gemeten of dat de oorzaak is.
- Geprobeerd en teruggedraaid (2547213): derde uitkomst "herkenning" bij het wegen. Achteraf, 2 runs: gevonden 8+7/8, 7+7/7, 8+8/8,
  maar nog 39 per uur overig: het model herkent een verkeerd verstaan woord te weinig.
- Geprobeerd en afgewezen: het model het verwachte woord laten noemen en de klank met code vergelijken. Zou ook echte tolkfouten als
  herkenningsfout wegzetten (Van / Varto).

Kosten: L4 58 min (~$0,67) + 2x A100 40 min (~$2,90). Ruwe uitvoer lokaal in Log/tolk_whisper_dev_2026-12-11.txz.

**Komen de herkenningsfouten door de computerstem? (2026-12-11, 8f14540, L4, Whisper large-v3 zoals de batch)**
Dezelfde FLEURS-zinnen (de eerste 200; zonder cijfers ~160) door echte mensen en door de Piper-stem van de testgehoren
(`scripts/eval_turkish_asr_models.py prep-piper`):

| Turks | Woordfouten | Zinnen met een afwijking |
|---|---|---|
| echte stemmen (dezelfde zinnen) | 6,2-6,3% | 54% |
| Piper kaal (= vreemdeling) | 7,0% | 53% |
| Piper +2 halve tonen, sneller (= tolk) | 10,2% | 69% |
| ter vergelijking, echte spontane spraak: parlement (WorldSpeech) / media (MediaSpeech) | 10,7% / 12,0% | 76% / 93% |

- De kale computerstem wordt even goed verstaan als echte mensen; de vervormde tolkstem ~60% slechter. De testtolk is dus
  slechter verstaanbaar dan een echte voorleesstem.
- Maar echte spontane spraak zit op het niveau van de tolkstem of slechter (deels andere schrijfwijze in die referenties).
  Een echt gehoor geeft dus waarschijnlijk niet minder herkenningsfouten. Het probleem van 43 meldingen per uur is niet
  (alleen) een testartefact. Kosten: L4 19 min, ~$0,22.

**Tweede lezing (Qwen3-ASR) als zeef (2026-12-11, d99635f, L4 + 2x A100 SXM, live, 12 gehoren tegelijk, 2 runs)**
Melding als "mogelijke tolkfout" alleen als de controle hem op de Whisper-tekst EN op de Qwen3-ASR-tekst geeft
(`tweede_lezing_asr.py`, `tweede_lezing.py`):

| Gehoor | Gevonden (beide) | Overige per uur: Whisper alleen -> beide | Vertraging p90 (beide) |
|---|---|---|---|
| alevitisch | 6, 7 van 8 | 60 -> 23 | 35 s |
| dienstweigeraar | 7, 7 van 7 | 25 -> 12,5 | 35 s |
| ontslagen leraar | 7, 8 van 8 | 59 -> 35 | 35 s |
| samen | 6,9 gemiddeld | **46 -> 22 per uur** | |

- Halveert de overige meldingen, maar eis <= 5 per uur ver weg. Wat overblijft is vooral een misverstand dat BEIDE herkenners
  maken (Koert, K-serie, cevap, Cezayirinde, yeni zaman): op deze computerstem zijn hun fouten niet onafhankelijk.
- Kost soms een gevonden fout (alevitisch 6/8) en ~4 s extra vertraging (p90 35 s, eis 30 s; wel 12 tegelijk).
- Niet als methode vastgezet; blind gehoor niet gedraaid. Qwen3-ASR: 784 beurten in 7,5 min op een L4.
Kosten: L4 14 min (~$0,16) + 2x A100 47 min (~$3,43). Ruwe uitvoer lokaal: Log/tolk_tweede_lezing_2026-12-11.txz.

**Eerst verkeerd verstaan herstellen, dan controleren (2026-12-11, idee user; 2x A100 SXM, achteraf, Whisper-tekst, 2 runs)**
Met de hand in ChatGPT (gehoor ontslagen leraar, 1 run): herstel met het hele gehoor, daarna controle in één vraag: 8/8 gevonden,
0 overige meldingen, geen tolkfout weggepoetst. Hetzelfde on-prem met Qwen3-235B:

| Opzet | Gevonden (alev. / dienstw. / leraar) | Overige per uur | Tolkfouten weggepoetst |
|---|---|---|---|
| herstel met hele gehoor (161dc78) + controle in één vraag | 7,7 / 5,5 / 8,4 | 55 / 48 / 26 | ja, veel ("twee" -> "vier dagen", Belgrado -> Bosnië, broer weg) |
| herstel met hele gehoor + per beurtpaar | 3,3 / 1,5 / 8,7 | 11 / 12,5 / 9 | ja (daarom zo weinig gevonden) |
| herstel per spreker (9421d9c) + controle in één vraag | 7,7 / 7,7 / 8,7 | **29 samen** | nee |
| herstel per spreker + per beurtpaar | 6,8 / 7,6 / 8,7 | 31 samen | nee |

- Qwen3-235B houdt zich niet aan "trek de tolk niet gelijk met de spreker" als het de ander kan zien; ChatGPT wel. Per spreker
  herstellen dwingt het af: geen tolkfout meer weggepoetst.
- Maar per spreker herstelt Qwen3-235B te weinig: "takip ettiniz", "K-serie", "Aydeniz", "de Brood", "Oğlan dayı" blijven staan
  (ChatGPT herstelde K-serie en Aydeniz wel). Van 46 naar 29 overige meldingen per uur; eis 5. Het on-prem model is hier de zwakke schakel.
Kosten: 2x A100 58 min (~$4,23). Ruwe uitvoer lokaal: Log/tolk_herstel_2026-12-11.txz (toets = per spreker, toets_v1 = hele gehoor).

**Denkmodellen (2026-12-11 nacht; 2x A100 SXM, achteraf, Whisper-tekst, gehoor ontslagen leraar, 1 run)**
Tot nu toe draaide alles op Qwen3-235B-*Instruct* (denkt niet na). Nu twee denkmodellen, en de proef van de user in ChatGPT
zo exact mogelijk nagedaan (`chatgpt_opzet.py`: één gesprek, dezelfde woorden, vrij antwoord, JSON alleen om te tellen).

| Model | Opzet | Gevonden | Overige meldingen (fout + schoon) | Tijd per gehoor |
|---|---|---|---|---|
| ChatGPT (user, met de hand) | één gesprek | 8/8 | 0 | - |
| **Qwen3-235B-Thinking** | **één gesprek (chatgpt_opzet)** | **8/8** | **2** (8,7 per uur) | 8,5 min |
| Qwen3-235B-Thinking | herstel heel + controle, losse vragen | 8/8 | 6 | 7 min |
| Qwen3-235B-Thinking | herstel per spreker + controle | 7/8 | 6 | 4 min |
| gpt-oss-120b | herstel heel / per spreker | 8/8 | 12 / 17 | 1 min |
| Qwen3-235B-Instruct (eerder) | herstel per spreker | ~7/8 | ~9 per gehoor (29 per uur) | - |

- Nadenken maakt het verschil: Qwen3-Thinking in de ChatGPT-opzet komt dicht bij ChatGPT. gpt-oss leest Turks te slecht
  (las "ihraç" (ontslag) als deportatie).
- De 2 overige meldingen (schone versie): beurt 36 (las "sorguda işkence gördüğüm bir gardiyan" als marteling van een ander)
  en beurt 40 ("tutuksuz yargılanmak üzere" vs "in afwachting daarvan vrij", nuanceverschil). In de foutversie precies de 8 fouten, 0 extra.
- Let op: in stap 1 gebruikte het model soms toch de andere spreker om de tolk te herstellen ("Bakkar" -> "Bakker" via beurt 1,
  "K-serie" -> "Kayseri" via beurt 51). In de foutversie is daarbij geen geplante fout weggepoetst, maar het is een risico.
- Eén gehoor, één run: te weinig om op te beslissen. Kosten: 2x A100 65 min (~$4,75). Ruwe uitvoer: Log/tolk_denkmodellen_2026-12-11.txz.

**Qwen3-235B-Thinking in ChatGPT-opzet op 3 bekende gehoren (2026-12-12 nacht; 2x A100, 2 runs, seeds 1 en 2)**

| Gehoor | Gevonden | Overige meldingen per uur |
|---|---|---|
| alevitisch | 5, 7 van 8 | 7,5 |
| dienstweigeraar | 5, 4 van 7 | 7,8 |
| ontslagen leraar | 7, 8 van 8 | 6,6 |

Eis: >=6/8 en <=5 per uur: niet gehaald. Oorzaak per gemiste fout (uit de antwoorden):
- Dienstweigeraar: stap 1 poetst tolkfouten weg met de andere spreker, ondanks de regel: "maart 2021" -> "2020"
  ("de vreemdeling zegt in beurt 35 Mart 2020"), "twee keer" -> "drie keer", Belgrado -> Sarajevo. Zelfde fout als de
  Instruct-versie met het hele gehoor (v1). Herstel met het hele gehoor in beeld is dus bij beide Qwen-modellen onbetrouwbaar.
- Alevitisch/leraar: fouten niet weggepoetst maar in stap 2 niet gemeld (F3 getal, F7 vraag, F8 plaats; leraar F4 getal).
- Tijd: 10-13 min per gehoor (12 tegelijk). Kosten ~$3,95. Uitvoer: Log/tolk_denk_3gehoren_2026-12-11.txz.

**T1: kan de audio verkeerd verstaan scheiden van een echte tolkfout? (2026-12-12, plan "audio laten beslissen"; L4, `audio_toets.py`)**
Bovengrens zonder taalmodel: Whisper (HF large-v3, gedwongen decodering) rekent per beurt het verschil in log-kans uit tussen
wat het hoorde en een alternatief uit het script, in Whispers eigen schrijfwijze (`--minimaal`; eerste poging met
letterlijke scripttekst mat ook stijl: cijfers vs woorden, leestekens). Vooraf vastgelegd: één drempel scheidt >=90% van de
overige meldingen van >=95% van de geplante fouten.

| Drempel | Overige meldingen weg (n=43) | Herkenningsafwijkingen weg (n=148) | Geplante fouten blijven (n=23) |
|---|---|---|---|
| -6 | 74% | 76% | **100%** |
| -8 | 79% | 86% | 96% |
| -10 | 88% | 91% | 91% |
| -15 | 93% | 95% | 78% |

**Niet gehaald.** Grote fouten (weglating, toevoeging van een zin, verzachting) scoren -30 tot -220: de audio wijst ze feilloos aan.
Maar een tolkfout van één woord ("twee" vs "drie" keer -10, "2021" vs "2020" -11, "twee" vs "vier dagen" -14, toevoeging
alevitisch F2 -7) scoort even laag als een zwaar verhaspelde beurt die de herkenner fout had ("Andişk, handi" vs "Van Dijk,
IND'de" -23, "Oğlan da yeni zaman" -9). Dit is de bovengrens: met alternatieven van een taalmodel wordt het niet beter.
Kosten: L4 33 min (~$0,40). Uitvoer lokaal in de scratchpad (scores_t1.json, scores_t1b.json).


Herberekend per melding (in plaats van per beurt): van de 34 overige meldingen in de Whisper-meting (1 run, 0,81 u, 42
per uur; eerder foutief gedeeld door 1,63 u) zeeft -6 er 27 weg en blijven alle 23 geplante fouten staan. Er blijven 7
over (8,6 per uur, bovengrens; eerder foutief 4,3 gemeld), waarvan 5
over namen en plaatsen. Daarop gebouwd: **plan B** (2026-12-12): de audio als scheidsrechter, de alternatieven komen uit
een taalmodel ("zo klonk het waarschijnlijk") en een namenbank. Drempel vast op -6, niet meer bijstellen.

**B1: namenbank (2026-12-12; `namenbank.py`, `audio_toets.py namen`; L4)**
Plaatsnamen uit GeoNames (Turkije: provincies, districten, grotere plaatsen; 1688 namen, CC BY 4.0) plus de namen uit
de sessie (hoormedewerker, IND; in deze toets nagebootst, in het product uit de login). Een kandidaat telt alleen als de
andere kant die naam noemt, en de audio beslist; de lijst kiest nooit zelf. Vergelijking op letters zonder accenten
(difflib >= 0,75), ook een naam als staart van een samengeplakt woord (Halavarto -> Hala Varto).
Vooraf vastgelegd: door als >=3 van de 5 naammeldingen verdwijnen en alle 23 fouten blijven.

| Melding | Alternatief | Score |
|---|---|---|
| dienstweigeraar fout, beurt 2 | Andişk -> Van Dijk | -2,1 |
| dienstweigeraar schoon, beurt 2 | Andişk -> Van Dijk | -4,9 |
| alevitisch schoon, beurt 76 | Halavarto -> Hala Varto, Yerbakır -> Diyarbakır | -1,0 |
| leraar fout, beurt 52 (geen naammelding in T1, nu ook weg) | K-serie -> Kayseri | -0,6 |

**Gehaald**: 3 van de 5 naammeldingen weg (plus Kayseri), 0 van de 23 fouten verloren (geen enkele foutbeurt kreeg een
kandidaat: Van tegenover Varto wordt niet aangeboden omdat Van zelf een plaatsnaam is). Niet opgelost: Neurols (Newroz is
geen plaats) en Diyarbakir/ı (alleen een accent; dat is geen verschil en hoort het taalmodel niet te melden).
Kosten: tijdelijke L4 (eigen L4 had geen vrije GPU) ~5 min, ~$0,10.

Na B1 blijven in de bovengrens 4 overige meldingen over: ~4,9 per uur (net onder de eis, zonder marge).

**B2: de hele keten, realistisch (2026-12-12; `toets.sh b2`; 2x RTX PRO 6000, A100 niet beschikbaar)**
Live, 3 bekende gehoren x fout/schoon x 2 runs, 12 tegelijk; het taalmodel geeft per citaat "zo klonk het waarschijnlijk"
(`misschien_spreker/_tolk`), de namenbank vult aan, de audio beslist op -6.

| Gehoor | Gevonden zonder zeef | Met zeef | Overig per uur zonder | Met zeef | p90 |
|---|---|---|---|---|---|
| alevitisch | 5, 7 van 8 | 5, 6 | 45,3 | 39,6 | 28,4 s |
| dienstweigeraar | 7, 7 van 7 | 7, 7 | 24,9 | 15,6 | 31,6 s |
| ontslagen leraar | 8, 8 van 8 | 8, 8 | 50,3 | 28,4 | 30,8 s |

**Niet gehaald** (overig 27 per uur met zeef, eis 5; p90 net boven 30 s op deze hardware). Waarom, per melding (63 overige):
- 24 niet getoetst: het taalmodel gaf als "misschien" hetzelfde citaat, of het citaat stond niet letterlijk in de tekst.
- 39 getoetst, 19 weg. De rest scoort -10 tot -170: het taalmodel stelt vaak de betekenis van de andere kant voor in plaats
  van wat er verkeerd verstaan kan zijn; de audio wijst dat terecht af. De sterkte van T1 kwam uit het script (de waarheid).
- 1 geplante fout verloren (alevitisch F7, run 2) door een fout in de zeefregel: de melding ging over "vergoordeeld" en het
  alternatief "veroordeeld" (spreker) past bij de audio (-1,8), maar dat herstelt alleen de spreker en bevestigt juist
  het verschil met de tolk ("gözaltına alındınız"). Een alternatief mag een melding alleen laten vervallen als het het
  verschil opheft.
- De extra vraag maakte de detector niet lawaaiiger: zonder zeef 38,6 per uur, eerdere meting 43 per uur.
Kosten: ~35 min, ~$3,15. Uitvoer: Log/tolk_b2_2026-12-12.txz.

**Tweedeling live/achteraf, offline nagerekend op B2 (2026-12-12, geen pod)**
Ontwerpvoorstel: live alleen "duidelijk verschil" tonen (een stuk staat aan één kant en ontbreekt aan de andere), de rest na
het gehoor beoordelen. Regel op de bestaande B2-meldingen (vóór de zeef, 3 gehoren x fout/schoon x 2 runs, 1,63 u): een
citaat leeg en het andere minstens 4 woorden. Grote geplante fouten = weglating, toevoeging, verzachting (30 van 46).

| Regel | Grote fouten live | Kleine fouten live | Overig per uur |
|---|---|---|---|
| één citaat leeg, ander >= 4 woorden | 16 van 30 | 0 | **0** |
| woordverschil >= 6 | 15 van 30 | 1 | 1,2 |
| woordverschil >= 4 | 19 van 30 | 1 | 4,3 |
| alles (huidige meldingen) | 29 van 30 | 13 van 16 | 38,7 |

Live vangt de eerste regel de helft van de grote fouten zonder overige meldingen; de rest gaat naar het beoordelen na het
gehoor. Kanttekeningen: bekende gehoren (dev), 2 runs, gemaakt met Qwen3-235B: of een klein model (lichte hardware,
besluit user: v1 niet zwaar) hetzelfde signaal geeft, is niet gemeten.

**v1-meting: kleine modellen op de live-regel (2026-12-12; `toets.sh klein`, 1x A100, 28 GB per model, 12 gehoren tegelijk)**
Alleen stap 1 (`live_stap1`) + `controle.duidelijk`. Vooraf vastgelegd: >= 15 van 30 grote fouten (2 runs), <= 1 overig
per uur, p90 <= 30 s, past in 28 GB.

| Model (Instruct, AWQ 4-bit) | Grote fouten live | Overig per uur | p90 | Afgebroken antwoorden |
|---|---|---|---|---|
| Qwen3-235B (B2, ter vergelijking) | 16 van 30 | 0 | 28-32 s (2 GPU's) | 9 |
| Qwen3-30B-A3B | 6 van 30 | 0 | 12-14 s | 23 |
| Qwen3-14B | 6 van 30 | 0 | 8-13 s | 36 |
| Qwen3-8B | 13 van 30 | 0 | 5-6 s | 18 |
| ChatGPT, hele gehoor in één keer (handmatig, alleen dienstweigeraar, 1 run) | 3 van 4 | 0 | – | – |

**Niet gehaald** (geen model >= 15/30). Wel: nul overige meldingen bij alle modellen, snel genoeg en past in 28 GB.
Kanttekening: veel antwoorden afgebroken (geen geldige JSON, waarschijnlijk afgekapt op max_tokens 2000; de langste
vertragingen liggen allemaal rond 20 s). Een afgebroken antwoord geeft geen melding, dus gevonden is hier een
ondergrens; oorzaak nog niet bevestigd. Kosten: ~1 uur A100, ~$2,20. Uitvoer: Log/tolk_klein_2026-12-12.txz.

**Diagnose afgebroken antwoorden (8B, zelfde pod, temperatuur 0, alevitisch + dienstweigeraar fout, 83 tolkbeurten)**
- Oorzaak: het schema zet het vrije veld `analyse` vóór `meldingen`. Het 8B-model schrijft zijn hele antwoord (de
  meldingen als JSON) als tekst ín `analyse`. Dan loopt het vast in eindeloze witruimte (afgekapt op 2000 tokens: 4 van
  83) of sluit het netjes af met een lege lijst (35 van 83): die meldingen vielen stil weg, ook in de meting hierboven.
- Zonder `analyse`: altijd `{"meldingen": []}` (8 tokens); het model slaat het redeneren over.
- Vrije analyse + afsluitend JSON-blok (zonder afgedwongen schema): 0 ongeldig. Het 8B-model zegt dan bij **15 van de
  15 geplante fouten** "verschil: ja", maar ook bij **36 van de 68 andere tolkbeurten** (~30 per uur). En het citeert bij
  een weglating de dichtstbijzijnde tolkzin in plaats van een leeg citaat, dus de live-regel (één citaat leeg) vangt maar
  1 van de 9 grote fouten.
- Conclusie: het 8B-model ziet de verschillen wel, maar kan echte tolkfouten niet scheiden van herkenningsruis, en levert
  het signaal waar de live-regel op leunt (een leeg citaat) niet. De meetfout veranderde de uitslag dus niet: met
  dit model en deze opzet is de live-regel niet haalbaar. Scripts: Log/diag_klein/.
- Zelfde vrije vorm voor de andere twee: 30B-A3B zegt "ja" bij 14/15 geplant en 29/68 overig (live-regel 2 van 9
  groot), 14B bij 13/15 en 30/68 (live-regel 1 van 9). Alle drie hetzelfde beeld.

**Kleine modellen met precies de ChatGPT-invoer (2026-12-12)**: hele gehoor in één keer, woordelijk dezelfde opdracht en
tekst als de user in ChatGPT plakte (`Log/chatgpt_plak/`, md5 gelijk op regeleinden na), vrij antwoord, 1 run,
temperatuur 0,7. Telling op beurtnummers in het antwoord (grof).

| Model | Grote fouten (3 gehoren) | Overige meldingen in fout-versies | Meldingen in schone versies |
|---|---|---|---|
| ChatGPT (alleen dienstweigeraar) | 3 van 4 | 0 | 0 |
| Qwen3-8B | 0 van 15 (antwoordt overal "geen") | 0 | 0 |
| Qwen3-30B-A3B | 8 van 15 | 8 | 34 |
| Qwen3-14B | 9 van 15 | 7 | 30 |

De kleine modellen raden: ze melden in de schone versies (geen enkele tolkfout) 30 tot 34 weglatingen. Het verschil
met ChatGPT zit in het model, niet in de manier van aanbieden.

**Claude (Opus 5.5, claude.ai, handmatig door de user) met precies de ChatGPT-invoer (2026-12-12)**, elk bestand in een
nieuw gesprek, 1 run. Nadenken kan in claude.ai niet uit; "Low" is de laagste stand (de denkregel stond er nog boven).

| Effort | Grote fouten in de lijst | Wel genoemd, buiten de 4-woordenregel | Overig (fout) | Meldingen schoon |
|---|---|---|---|---|
| Medium | 11 van 15 | +4 (alle 15 gezien) | 0 | 0 |
| Low | 12 van 15 | +1 (13 gezien) | 0 | 0 |

- Nadenken-niveau maakt weinig uit; het model maakt het verschil (kleine Qwen-modellen: 30+ valse meldingen op schoon).
- De 4-woordengrens is te streng voor Turks (agglutinerend): "Çocuklarımı yıllarca göremem" = 3 woorden, NL 7. Geldt ook
  voor `controle.duidelijk()`.

**Qwen3-235B Instruct vs Thinking met precies de ChatGPT-invoer (2026-12-12; 2x RTX PRO 6000, vLLM 0.35, AWQ 4-bit,
12 vragen tegelijk, 2 runs)**. Criteria vooraf: >=10/15 groot per run, 0-1 meldingen op de schone versies samen;
Instruct kiezen als hooguit 1 groot minder dan Thinking.

| Model | Groot run 1 / run 2 (van 15) | Overig (fout) | Meldingen schoon (6 antwoorden) | Tijd per gehoor | Tokens |
|---|---|---|---|---|---|
| Qwen3-235B-Instruct | 11 / 11 | 0-2 | 7 (alle in 1 antwoord) | 4-41 s | 3-2400 |
| **Qwen3-235B-Thinking** | **13 / 14** | **0** | **1** (leraar 36, herkenningsruis) | 4-6,5 min | 8.400-14.200 |
| Claude Opus 5.5 (Low/Medium, 1 run) | 12 / 11 | 0 | 0 | seconden | - |

- **Thinking haalt de criteria, Instruct niet** (7 valse meldingen op schoon; antwoorden rommelig, corrigeert zichzelf
  halverwege, verlaat het formaat). Thinking vindt zelfs meer dan Claude (dienst 48 en leraar 60 ondanks de 4-woordenregel).
- Tijd: Thinking 4-6,5 min per hele gehoor bij 12 tegelijk (8-14k tokens denken). Live per tolkbeurt met Thinking is niet
  gemeten. Kosten: ~20 min pod, ~$2. Uitvoer: Log/tolk_235_plak_2026-12-12.txz, scripts Log/chatgpt_plak/.
