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
| `meting_gehoor.py` | Meten op een heel testgehoor (`tests/e2e/recipes/gehoor_tr_*.json`), varianten `fout` en `schoon`. |
| `paren_maken.py` | Maakt ~680 korte Turks-Nederlandse testparen uit FLEURS met aangebrachte fouten (weglating zin/bijzin, getal) en schone controles. |
| `meting_paren.py` | Meten op die paren: per soort fout het aandeel gevonden, op schone paren het aandeel valse meldingen. |
| `pod_setup.sh` | Verse GPU-pod klaarzetten: Ollama, modellen, deze repo. |

## Werkwijze

1. Bijstellen alleen op de **ontwikkelsets**: `gehoor_tr_alevitisch` en paren-deel `dev`.
2. De **blinde toetsen** (`gehoor_tr_ontslagen_leraar`, paren-deel `toets`) één keer draaien als de methode vastligt.
3. Elke uitvoer begint met een herkomstregel (model, promptversie, commit). Zet een nieuwe uitslag in de tabel hieronder.

```sh
sh scripts/tolkcontrole/pod_setup.sh qwen3:30b-a3b-instruct-2507-q4_K_M
cd scripts/tolkcontrole
python3 meting_gehoor.py ../../tests/e2e/recipes/gehoor_tr_alevitisch.json qwen3:30b-a3b-instruct-2507-q4_K_M kandidaten oordeel
python3 paren_maken.py --uit /workspace/paren_tr.jsonl --cache /workspace
python3 meting_paren.py /workspace/paren_tr.jsonl qwen3:30b-a3b-instruct-2507-q4_K_M --deel dev --max 160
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
