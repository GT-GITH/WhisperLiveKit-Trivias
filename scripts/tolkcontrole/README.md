# Tolkcontrole: meetlat

Metingen voor module 1 uit `features/README.md` (tolkcontrole, zie `features/tolk-kwaliteit.md`):
een on-prem taalmodel zoekt inhoudelijke verschillen tussen wat een spreker zei en wat de tolk ervan maakte.
Dit is **geen productiecode**; het is de meetlat waarmee we bepalen of en voor welke taal de controle aan mag.

Besluit (2026-12-10): de tolkcontrole wordt **per taal** aangezet, net als de talen zelf: alleen waar eigen
metingen laten zien dat het werkt, met de gemeten score erbij. Geen melding betekent nooit "foutloos getolkt".

## Bestanden

| Bestand | Wat |
|---|---|
| `controle.py` | De methoden: `leesronde`, `kandidaten` (stap 1+2), `oordeel` (stap 3). Promptversie = hash van alle prompts. |
| `meting_gehoor.py` | Meten op een heel testgehoor (`tests/e2e/recipes/gehoor_tr_*.json`), varianten `fout` en `schoon`; achteraf of `live` (beurt voor beurt, vertraging per tolkbeurt); op scripttekst of met `--tekst` op Whisper-tekst. |
| `schoon_recept.py` | Bouwt de schone variant van een testgehoor als audio (voor de Whisper-tekst). |
| `asr_naar_beurten.py` | Koppelt Whisper-segmenten (`tests/e2e/offline_refresh.py`, = Ververs-pad) aan de beurten. |
| `paren_maken.py` | Maakt ~680 korte Turks-Nederlandse testparen uit FLEURS met aangebrachte fouten (weglating zin/bijzin, getal) en schone controles. |
| `meting_paren.py` | Meten op die paren: per soort fout het aandeel gevonden, op schone paren het aandeel valse meldingen. |
| `pod_setup.sh` | Verse GPU-pod klaarzetten: vLLM (eigen venv), deze repo, modellen. |
| `fase_a.sh` | De hele meetketen voor één model op vLLM (live 1/4/8 gehoren, achteraf 3 runs, paren 3 runs). |
| `samenvatting.py` | Vat `fase_a.sh`-uitvoer samen en toetst aan de criteria (`features/tolk-kwaliteit.md`). |

## Werkwijze

1. Bijstellen alleen op de **ontwikkelsets**: `gehoor_tr_alevitisch` en paren-deel `dev`.
2. De **blinde toetsen** (`gehoor_tr_ontslagen_leraar`, paren-deel `toets`) één keer draaien als de methode vastligt.
3. Elke uitvoer begint met een herkomstregel (model, promptversie, commit). Zet een nieuwe uitslag in de tabel hieronder.

```sh
# Whisper-tekst (pod met het netwerkvolume, e2e-venv + server-venv):
e2e-venv/bin/python tests/e2e/build_scenarios.py gehoor_tr_alevitisch gehoor_tr_ontslagen_leraar
e2e-venv/bin/python scripts/tolkcontrole/schoon_recept.py gehoor_tr_alevitisch gehoor_tr_ontslagen_leraar
.venv/bin/python tests/e2e/offline_refresh.py gehoor_tr_alevitisch gehoor_tr_alevitisch_schoon     gehoor_tr_ontslagen_leraar gehoor_tr_ontslagen_leraar_schoon --out tolk_asr.json
.venv/bin/python scripts/tolkcontrole/asr_naar_beurten.py tolk_asr.json /workspace/asr_beurten.json     gehoor_tr_alevitisch gehoor_tr_ontslagen_leraar
# Model (GPU-pod): vLLM + meetketen
sh scripts/tolkcontrole/pod_setup.sh QuantTrio/Qwen3-235B-A22B-Instruct-2507-AWQ=/workspace/m235
python3 scripts/tolkcontrole/paren_maken.py --uit /workspace/paren_tr.jsonl --cache /workspace/fleurs
sh scripts/tolkcontrole/fase_a.sh qwen3-235b-awq /workspace/m235 '--tensor-parallel-size 2 --gpu-memory-utilization 0.92'
python3 scripts/tolkcontrole/samenvatting.py /workspace/fase_a /workspace/asr_beurten.json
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
"is Aleviet"). Via Ollama (q4_K_M) vond hetzelfde model eerder 8/8; dat verschil is niet onderzocht. De
30B-AWQ-paren en de rest van de FP8-keten zijn afgebroken (uitkomst stond vast).

Kosten: 2x A100 ~1,9 u (~$8,20) + 4090 voor Whisper ~0,3 u (~$0,30). Onderweg ~15 min stilstand door een fout in
`fase_a.sh` (kale `wait`), hersteld in e4fa08c.

