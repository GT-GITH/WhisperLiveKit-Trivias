# Proef automatische contextcorrectie op de pod (2026-12-23, nacht)

Doel: de automatische modus (`--context-modus automatisch`, 8ffdfcb) voor het eerst met een echt taalmodel en
echte (gesynthetiseerde en menselijke) spraak door de hele app halen, zonder de gebruiker. Alleen tellingen en
patronen; datasetteksten en transcripten staan niet in Git (`tests/e2e/results/proef-automatisch/`).

> **Gecorrigeerd op 2026-12-25.** De eerste conclusie ("inhoudelijk netto positief") was te gunstig. Zij telde alleen
> woordfouten: een fout die in een andere, ernstigere fout veranderde, stond daardoor als "gelijk" (6 keer) of zelfs als verbetering (2 keer). Alle 49 aanpassingen
> zijn opnieuw op betekenis nagelopen; zie "Herbeoordeling op betekenis" en de nieuwe conclusie.

## Opzet

- Pod L40S 46 GB (US-IL-1, $1,09/u, ±2,3 u, ±$2,50), na afloop verwijderd.
- Gemma 4 31B QAT w4a16 (revisie 52f3f65b) op vLLM 0.35 naast Trivias (Whisper large-v3, Ververs met lekmodel).
  Alles lokaal, geen externe aanroep.
- Scripts: `scripts/context/proef_automatisch.sh` (fasen vllm/gehoren/server/draai), `tests/e2e/proef_verzamel.py`,
  analyse lokaal met `tests/e2e/proef_analyse.py`.
- Gehoren in realtime gestreamd zoals de browser (run_e2e), Stop → automatische Ververs → contextrun:
  - 3 Turkse testgehoren (Piper-stemmen, 3 kanalen, ±8–9 min elk; 82/84/70 tolkbeurten-vragen);
  - 4 FLEURS-scenario's met echte menselijke stemmen (tolk_tr, tolk_fa, tolk_ar, gehoor_tr_3kanaal) + nl_basis.

## Resultaten

### Werking en stabiliteit
- Serverlog: 0 fouten, geen OOM. GPU-piek 38,5 GB (Whisper + Gemma samen) van 46 GB.
- Contextcontrole startte steeds vanzelf na de Ververs en **pauzeerde terwijl een volgend gehoor opnam**.
- Doorlooptijd zonder opname ernaast: 7,5–9,5 min voor een gehoor van ±9 min (L40S, nadenkprofiel).
- Hergebruik: handmatige Ververs op een ongewijzigd gehoor → nieuwe run, 8/8 antwoorden hergebruikt, 0 s,
  dezelfde 4 aanpassingen.
- Ververs op een vastgesteld gehoor → 409 (terecht geweigerd).
- Vaststellen + verify: 3/3 ok; verslag met bijlage automatische aanpassingen: 3/3 aanwezig.
- **Twee mislukkingen, beide bij één zeer lange beurt** (20 losse FLEURS-zinnen op één tolkkanaal, ±3,7 min):
  tolk_tr eerste keer "onleesbaar antwoord: meer dan 5 meldingen" (tweede poging na Ververs wel klaar),
  tolk_ar "antwoord afgebroken (te lang)". Fail-safe: run zichtbaar mislukt, geen tekst gewijzigd. In echte
  gehoren zijn tolkbeurten veel korter; toch een gat: een lange beurt levert dan géén voorstellen op.

### Testgehoren (Piper) tegen het script — aanwijzing, niet het oordeel
Het script is niet de audio (Piper wijkt soms af); per kanaal over de hele tekst uitgelijnd.

| | aantal |
|---|---|
| automatische aanpassingen | 49 |
| woordfouten t.o.v. script minder | 35 aanpassingen |
| woordfouten t.o.v. script meer | 4 |
| gelijk (bv. ander-maar-ook-fout, betekenis gelijk) | 10 |
| kritieke aanpassingen (namen/negatie/getallen/personen) | 18, alle 18 bleven aandachtspunt |
| woordfouten totaal (2678 scriptwoorden) | 224 → 186 |

Per categorie: kritiek 16 dichter / 0 verder / 2 gelijk; naam 6 / 0 / 2; betekenis 13 / **4** / 6.
Alle 4 "verder" zijn in categorie betekenis en hebben hetzelfde patroon: een **juist verstaan maar minder
gangbaar woord wordt vervangen door een gangbaarder synoniem** (gehoor→verhoor, opkomen→opdagen,
hoormedewerker→gehoormedewerker, "vandaar"→"vanaf daar").

### Herbeoordeling op betekenis (2026-12-25)
Dezelfde 49 aanpassingen, stuk voor stuk naast het script gelegd (door Claude, niet beluisterd):

| | aantal | waarvan zonder aandachtspunt |
|---|---|---|
| betekenis van het script hersteld | 37 | 21 |
| fout vervangen door een andere fout | 8 | 6 |
| goede tekst verslechterd | 4 | 4 |
| **totaal** | **49** | **31** |

**12 van de 49 aanpassingen (1 op de 4) zijn dus fout, en 10 daarvan gaven geen aandachtspunt.** Voorbeelden:

| Script | Herkend | Automatisch gemaakt |
|---|---|---|
| Gülenbeweging | groelenbeweging | guerrillabeweging |
| Eskişehir | Esquiché | Turkije |
| Kayseri | K-serie | Turkije |
| Darbe girişiminden (na de couppoging) | Davet işiminden | Devlet işinden (na het overheidswerk) |
| Molaya (een pauze) | olaya | tutanağa (het verslag) |

Dit is schadelijker dan de oorspronkelijke fout: "groelenbeweging" valt een lezer op, "guerrillabeweging" niet.
Alle 8 aangepaste namen stonden zonder aandachtspunt, want de categorie naam geldt niet als kritiek.

### Echte stemmen (FLEURS) — referentie = wat de spreker voorlas
9 automatische aanpassingen in 4 scenario's (nl_basis: 0):
- 7 herstellen een verstaanfout (o.a. Turkse woordvormen, eigennamen, een Nederlands woord);
- 1 herstelt de betekenis maar niet woordelijk;
- 2 nieuwe afwijkingen, allebei weer **"normaliseren" van wat werkelijk gezegd werd** (verkleinwoord → grondwoord;
  ongebruikelijk voornaamwoord → gangbaar lidwoord); beide kritiek gemarkeerd en dus aandachtspunt.

### Beluisterde fragmenten (de echte maatstaf, ADR-003)
Niet bruikbaar in deze proef: de testgehoren zijn op de pod opnieuw gesynthetiseerd, waardoor Whisper 10 van de
15 fragmenten anders verstond en 5 nu al goed. Het oordeel van de gebruiker hoort bij de oude audio. Voor een
audio-oordeel moeten dezelfde WAV's opnieuw door de keten (of nieuwe fragmenten beluisterd worden).

## Conclusie (netto, ADR-003; herzien 2026-12-25)
- Technisch: de automatische modus werkt end-to-end met een lokaal model op één L40S naast de ASR, stabiel,
  met hergebruik, pauzeren, vaststellen/verify en verslagbijlage.
- Inhoudelijk: er wordt meer hersteld (37) dan fout gemaakt (12), maar 10 van die 12 fouten staan ongemerkt in de tekst en
  een deel is ernstiger dan de oorspronkelijke fout. **Automatisch toepassen met dit model is daarmee niet verantwoord.**
- **Twee terugkerende patronen**, niet één:
  1. een onherkenbaar woord wordt een gangbaar, aannemelijk maar verkeerd woord (vooral namen en kernbegrippen);
  2. een juist verstaan woord wordt een gangbaarder synoniem (gehoor→verhoor, opkomen→opdagen).
- Als **advies** blijven de voorstellen bruikbaar: de medewerker ziet herkende tekst en voorstel naast elkaar en luistert terug.
- De standaard blijft `advies`. Automatisch opnieuw overwegen heeft pas zin met een sterker lokaal model, en na akkoord.
- Lange beurten lieten de beurt mislukken; opgelost in 226e8e4 (stukken van hooguit 250 tekens).
- Open: een oordeel op de audio zelf ontbreekt nog.
