# Voorstel: contextuele en semantische transcriptiecontrole (2026-12-22)

Architectuur- en implementatievoorstel voor een optionele, on-premises component die met een lokaal taalmodel
mogelijk verkeerd verstane woorden aanwijst en een voorstel doet. De medewerker beslist. Dit document is de
gevraagde eerste oplevering: **er is niets gebouwd, geen model aangeroepen en geen pod gestart**.

> **Stand 2026-12-22 (later):** fase 0 is af (`2026-12-22-contextcontrole-fase0.md`), fase 1 en 2 zijn gebouwd
> (`2026-12-22-contextcontrole-fase1-2.md`). Fase 3, 4 en 5 wachten op afzonderlijk akkoord.

Basis, zonder herhaling van de modelvergelijking:
- `2026-12-20-contextproef.md` en `2026-12-20-contextexperiment.md`: de varianten; "omgeving" (3 beurten
  ervoor en erna van dezelfde spreker) is het best. Met deze variant komen 40 van de 41 ernstige afwijkingen
  in beeld op een nakijklijst van 17 % van de uitingen. Het volledige gesprek meegeven strijkt tegenstrijdigheden glad.
- `2026-12-21-meting-onprem-context.md`: Gemma 4 31B (4-bit QAT) mét nadenken; in drie rondes 39 / 35 / 33 in beeld,
  30 / 27 / 28 hersteld, 1–2 nieuwe betekenisfouten, controleset 2 / 3 / 1 onterecht, ≈ 21 min rekentijd per
  gehoorUUR op een L40S. De herkende tekst bleef bit voor bit gelijk toen dit naast de spraakherkenning draaide;
  de batch werd ≈ 1,9× trager. Akoestische toets: niet bruikbaar. Bij 8 van de 15 beluisterde Turkse
  twijfelgevallen sprak de computerstem het woord echt verkeerd uit, dus het script is niet altijd de audio.

> **Status (bijgewerkt 2026-12-22, na akkoord).** Voorstel goedgekeurd, inclusief de drie keuzes, met
> aanvullingen van de opdrachtgever. Die zijn hieronder verwerkt: provider-onafhankelijke opzet (§7, nieuw
> §7a), beveiliging (§7b), indeling zonder gelijkenisdrempel (§1.2, gemeten in fase 0), kritieke passages
> zonder ingevuld alternatief (§5), en scherpere begrippen in de criteria (§8). Besluiten in §11. Fase 0 is
> uitgevoerd: `2026-12-22-contextcontrole-fase0.md`.

Kernkeuze: **het taalmodel signaleert en stelt voor, het verandert nooit tekst.** Alleen een menselijke handeling in
de bestaande correctielaag verandert de geldende tekst. De technische kwaliteitsbeoordeling blijft ongemoeid.

---

## 1. Doelarchitectuur en integratie

```
 Stop / Ververs (handmatig)                          (bestaand, ongewijzigd)
        │
        ▼
 rebuild_channel_transcript ──► <wav_stem>.json  (machinetekst + verwerking + kwaliteit)
        │                              │
        │  na succesvolle Ververs      │  gelezen, nooit geschreven
        ▼                              ▼
 ┌────────────────────────── contextcontrole (nieuw, optioneel) ──────────────────────────┐
 │ wachtrij (1 per server) ─► werker ─► per beurt één vraag aan ContextLLM (on-prem)       │
 │   pauzeert tijdens opname/Ververs      │                                               │
 │                                        ▼                                               │
 │                     session_<id>.context.jsonl  (append-only: runs, vragen, antwoorden, │
 │                                                  voorstellen, herkomst)                │
 └────────────────────────────────────────────────────────────────────────────────────────┘
        │ afgeleid bij elke GET (niet opgeslagen): open / verouderd / genegeerd / overgenomen
        ▼
 segment_status.py ──► scherm (teller + detailvenster), verslag, AI-invoer, manifest
        ▲
        │ beslissingen (overnemen / zelf corrigeren / negeren)
 session_<id>.corrections.jsonl  (bestaande correctielaag, één plek voor menselijke beslissingen)
```

| Onderdeel | Nieuw / bestaand | Wat |
|---|---|---|
| `whisperlivekit/contextcontrole.py` | nieuw | beurten bouwen (zelfde kanaal), vraag maken (gemeten prompt, ongewijzigd), antwoord lezen, voorstel aan segment koppelen, categorie bepalen, opslag, actualiteitstoets. Puur Python, los te testen (net als `tolkcontrole.py`). |
| `whisperlivekit/taalmodel/` | nieuw (generiek) | één interface `Taalmodel.vraag(opdracht) -> Antwoord` met verwisselbare provideradapters (§7a). MVP: alleen de lokale adapter (OpenAI-compatibel: vLLM, Ollama, intern klantplatform). Externe adapters (Anthropic, OpenAI) passen erin, maar worden in de MVP niet gebouwd. Later ook voor de vertaalvergelijking (nu `TolkLLM`). |
| Werker + wachtrij | nieuw, in `TriviasServer.py` | één asynchrone werker per server; gestart na elke geslaagde Ververs (trigger `manual` en `auto_after_stop`). |
| `corrections.py` | uitgebreid | overnemen/zelf corrigeren = gewone correctie met verwijzing naar het voorstel; negeren = nieuwe gebeurtenis `contextvoorstel` (verandert tekst noch beoordeling). |
| `segment_status.py` | uitgebreid | extra afgeleid veld `context`; `aandachtspunt` ook bij een open voorstel; technische `kwaliteit` ongewijzigd. |
| `app.js` | uitgebreid | blok in het bestaande detailvenster; teller telt ook open voorstellen. |
| Vaststellen / verify | uitgebreid | contextherkomst en open voorstellen in het manifest. |
| Verwijderen | geen wijziging nodig | `session_<id>.context.jsonl` valt al onder `session_files.py` (naamgebaseerd). |

**Uit = niets anders.** Zonder `--context-llm-*` start er geen werker en gedraagt de applicatie zich exact
zoals nu. Is het model onbereikbaar, dan mislukt de run, staat er "Contextcontrole niet beschikbaar", en de
rest werkt gewoon door.

### 1.1 Wat er wordt beoordeeld

- **Eenheid = beurt**, niet segment. Ververs knipt op woordpauzes, dus een segment is vaak korter dan een
  uiting. Een beurt is een reeks opeenvolgende segmenten van één kanaal zonder spraak van een ander kanaal
  ertussen (bestaande `tolkcontrole.bouw_beurten`). Dat sluit aan op de gemeten "uitingen".
- **Alle beurten met inhoud**, ongeacht technische kwaliteit of Whisper-zekerheid. Uit de meting: 20 van de 44
  ernstige fouten hadden een woordscore ≥ 0,8.
  - **Niet beoordeeld:** markeringen (`[geen betrouwbare tekst]`), en segmenten die al menselijk beoordeeld of
    gecorrigeerd zijn (beschermd). Die gaan wel mee als context, met hun effectieve tekst.
- **Context = de gemeten variant "omgeving"**: 3 beurten ervoor en 3 erna, **alleen van hetzelfde kanaal**.
  - De vertaling van de tolk dient dus nooit om de verklaring van de aanvrager te reconstrueren, en andersom.
  - Het tolkkanaal bevat zowel Nederlands als de vreemde taal. Ook dat is zoals gemeten: de context is het
    eigen kanaal, beide talen.
  - Alleen dezelfde taal als context is een latere optie, nog niet gemeten.
- **Prompt = de gemeten opdracht en berichtvorm** uit `tests/e2e/context_experiment.py` (`SYSTEEM` +
  `bericht(variant="omgeving")`), letterlijk overgenomen. `prompt_versie` = sha256 van die tekst.
  - Elke wijziging is een nieuwe versie en vraagt een nieuwe meting. Daarom laat ik het model **geen categorie
    of toelichting** schrijven (zie 1.2).
  - De opdracht verbiedt al stijl- en spellingsmeldingen, laat onlogisch praten toe en vraagt `voorstel: null`
    bij twijfel. Dat dekt "geen gladstrijken" en "afzien bij te weinig aanwijzingen".
  - Inhoudelijke aanscherping (expliciet "tegenstrijdigheden niet oplossen") is een latere optie met eigen meting.

### 1.2 Categorie en toelichting: deterministisch, niet door het model

De categorie wordt na het antwoord **door code** bepaald uit het verschil tussen herkend stuk en voorstel.
Dat is herhaalbaar, toetsbaar en kost geen prompt-wijziging. **Gelijkenis is géén reden om te verbergen.**
Dat is besloten door de opdrachtgever en bevestigd in fase 0: de oorspronkelijke drempel van 0,8 zou per
ronde 16–18 inhoudelijk relevante voorstellen wegfilteren. Prototype: `tests/e2e/context_classificatie.py`.

| Categorie (intern) | Regel (eerste regel die past) | Getoond als | Standaardtekst |
|---|---|---|---|
| `notatie` | na normalisatie (hoofdletters, leestekens, spaties, schrijfwijze van getallen) verandert er niets | — **niet getoond** (wel bewaard) | — |
| `kritiek` | een gewijzigd woord: bevat een cijfer; staat op een korte lijst ontkenning/ja-nee, voornaamwoord of datum/tijd (nl, tr; in het Turks ook met uitgang: yok-tu, var-dı); of is **een woordvorm van hetzelfde woord** (zelfde stam ≥ 3 tekens, alleen de uitgang anders, ≤ 5 tekens: korktum/korktun, sorum/sorun, gitmedim/gitmedin, geldim/geldin, anlamadım/anladım) | **Controleer deze passage** (+ soort) | "Hier staat mogelijk iets anders dan er is gezegd. Luister de opname terug voordat u iets wijzigt." |
| `naam` | een gewijzigd woord staat met hoofdletter (niet als eerste woord) of is een afkorting | **Mogelijke fout in naam of plaats** | "De gesprekscontext geeft aanleiding deze naam of plaats te controleren." |
| `betekenis` | al het overige | **Mogelijke herkenningsfout** | "De gesprekscontext geeft aanleiding om dit woord te controleren." |

- De woordvormregel is één taalonafhankelijke regel voor persoonsuitgangen, ontkenning als uitgang,
  bezitsvormen en vervoegingen. Er komt geen verzameling uitzonderingen per taal. De lijsten zijn kort
  (ongeveer 20 woorden per taal).
  Talen zonder lijst (ar, fa) vallen terug op de woordvormregel, cijfers en hoofdletters.
- Fase 0: alle onterechte voorstellen die een ontkenning, persoon of getal raakten, zijn als kritiek ingedeeld,
  in alle rondes van Claude en Gemma.
  Prijs van deze voorzichtigheid: ook enkele zuivere spellingsherstellingen ("vliegvot" → "vliegveld") worden
  kritiek, dus handwerk.
- Alleen `notatie` wordt verborgen. Kleinere maar juiste herstellingen worden dus wel getoond: ongeveer 12 per
  236 uitingen. Zie fase 0 §4.
- `voorstel: null` (het model ziet dat iets niet klopt, maar weet niet wat) wordt een signalering zonder voorstel.
- De **zekerheid** die het model zelf opgeeft wordt bewaard, nooit getoond en nergens voor gebruikt.
  Ze is niet gekalibreerd.

### 1.3 Voorstel koppelen aan een segment

Het model noemt een letterlijk `stuk`; de code zoekt dat op in de machinetekst van de beurt.
- **Precies één keer gevonden binnen één segment:** voorstel met positie (begin- en eindteken) in dat segment.
- **Over een segmentgrens heen, of meer dan eens gevonden:** alleen signalering, zonder knop "Voorstel overnemen".
  Een correctie werkt per segment; gokken op een plek is uitgesloten.
- **Niet gevonden:** het antwoord wordt bewaard en geteld als "niet te plaatsen", maar niet getoond.

---

## 2. Gegevensmodel (JSON)

Eén nieuw bestand `recordings/session_<id>.context.jsonl`, alleen toevoegen, zoals de vertaalvergelijking.
Menselijke beslissingen staan **niet** hier maar in de correctielaag. Status (open/verouderd/…) wordt **niet**
opgeslagen maar bij elke GET afgeleid, zodat er nooit tegenstrijdige statusinformatie op schijf staat.

**Run gestart**
```json
{"type": "run_gestart", "run_id": "c7f3a1e2b9d0", "ts": "2026-12-22T19:40:02Z",
 "trigger": "auto_after_stop", "ververs_run_id": "r20261222T174152Z-b3a081",
 "module_versie": "context-1", "prompt_versie": "4be0c2a91f7d",
 "variant": {"naam": "omgeving", "beurten_voor": 3, "beurten_na": 3, "context_bron": "zelfde_kanaal"},
 "llm": {"aanbieder": "openai", "on_prem": true, "endpoint": "http://127.0.0.1:8001/v1",
         "model": "google/gemma-4-31B-it-qat-w4a16-ct", "model_antwoordde": "google/gemma-4-31B-it-qat-w4a16-ct",
         "revisie": "52f3f65b", "engine": "vLLM 0.35.0", "nadenken": true,
         "temperatuur": 1.0, "top_p": 0.95, "top_k": 64, "max_antwoordtokens": 7400, "max_parallel": 4},
 "bron_sha256": "9d41…", "tijdlijn_sha256": "77ac…",
 "te_beoordelen_beurten": 142, "overgeslagen": {"menselijk_beoordeeld": 4, "markering": 3}}
```

**Beurt beoordeeld** (één per vraag; bij herstart worden beantwoorde vragen met dezelfde `vraag_sha256` hergebruikt)
```json
{"type": "beurt_beoordeeld", "run_id": "c7f3a1e2b9d0", "vraag_id": "c7f3a1e2b9d0-0057",
 "channel_id": "interpreter", "rol": "tolk", "taal": "nl",
 "segmenten": [{"id": "refresh_412300", "start_ms": 412300, "end_ms": 415900,
                "machine_tekst_sha256": "e3b1…", "effectief_tekst_sha256": "e3b1…"}],
 "context": {"voor": [{"channel_id": "interpreter", "start_ms": 388100, "end_ms": 392400}, "…"],
             "na":   [{"channel_id": "interpreter", "start_ms": 431800, "end_ms": 436000}, "…"],
             "tekst_sha256": "5a90…"},
 "vraag_sha256": "c0de…", "duur_s": 41.2, "verbruik": {"invoer": 812, "uitvoer": 2950},
 "antwoord": "{\"meldingen\":[{\"stuk\":\"boon\",\"voorstel\":\"bang\",\"zekerheid\":\"midden\"}]}",
 "voorstellen": [
   {"voorstel_id": "cv_9f2e41aa", "segment_id": "refresh_412300", "channel_id": "interpreter",
    "start_ms": 412300, "end_ms": 415900,
    "machine_tekst": "Was u niet boon om aangehouden te worden?",
    "stuk": {"tekst": "boon", "van": 11, "tot": 15}, "voorstel": "bang",
    "categorie": "betekenis", "soort": null, "zekerheid_model": "midden", "getoond": true}
 ]}
```
Het nadenken van het model wordt niet bewaard: het kan de hele context herhalen en het bestand wordt er groot
van. Antwoord, vraag-hash en instellingen zijn genoeg om de vraag opnieuw te stellen.

**Run einde**
```json
{"type": "run_klaar", "run_id": "c7f3a1e2b9d0", "ts": "2026-12-22T20:21:40Z", "duur_s": 2498.0,
 "beoordeeld": 142, "mislukt": 0, "voorstellen": 11, "getoond": 8, "onderdrukt": {"notatie": 3}, "niet_te_plaatsen": 0}
{"type": "run_afgebroken", "run_id": "c7f3a1e2b9d0", "ts": "…", "reden": "nieuwe_ververs"}
{"type": "run_mislukt",   "run_id": "c7f3a1e2b9d0", "ts": "…", "fout": "taalmodel niet bereikbaar"}
```
Een onleesbaar of afgebroken antwoord op een vraag telt als **mislukt voor die beurt**, nooit als "geen melding".
De run telt ze en het detailvenster van zo'n beurt zegt "contextcontrole mislukt".

**Menselijke beslissingen (in de bestaande `corrections.jsonl`)**
```json
{"event_id": "e5c1…", "type": "correction", "ts": "2026-12-23T09:12:03Z", "user": "jdevries", "role": "hoormedewerker",
 "channel_id": "interpreter", "start_ms": 412300, "end_ms": 415900, "segment_id": "refresh_412300",
 "original_text": "Was u niet boon om aangehouden te worden?",
 "new_text": "Was u niet bang om aangehouden te worden?", "kind": null, "reason": "contextvoorstel overgenomen",
 "bij_beoordeling": {"run_id": "r20261222T174152Z-b3a081", "kwaliteit": "geen_bijzonderheden", "kwaliteit_reden": null},
 "contextvoorstel": {"voorstel_id": "cv_9f2e41aa", "context_run_id": "c7f3a1e2b9d0", "besluit": "overgenomen"}}

{"event_id": "a812…", "type": "contextvoorstel", "ts": "2026-12-23T09:14:40Z", "user": "jdevries", "role": "hoormedewerker",
 "channel_id": "foreign_tr", "start_ms": 98100, "end_ms": 101400, "segment_id": "refresh_98100",
 "original_text": "Pasaportum yoktu.", "voorstel_id": "cv_31d07b12", "context_run_id": "c7f3a1e2b9d0",
 "besluit": "genegeerd"}
```
- **Zelf corrigeren** = gewone correctie met `"besluit": "zelf_gecorrigeerd"`.
- **Negeren** verandert de tekst niet en is géén akkoord: de beoordeling van het segment blijft "niet beoordeeld",
  en een technisch aandachtspunt blijft open.
- Ongedaan maken werkt voor alle drie via het bestaande `undo`.

**Afgeleid, per tekstsegment in `GET /sessions/{id}/transcript?channel_id=all`** (niet opgeslagen)
```json
"status": {"…bestaande velden…": "…",
  "aandachtspunt": true,
  "context": {"status": "open", "voorstel_id": "cv_9f2e41aa", "categorie": "betekenis", "soort": null,
              "stuk": "boon", "voorstel": "bang", "context_run_id": "c7f3a1e2b9d0"}}
```
`context.status`: `geen` | `open` | `genegeerd` | `overgenomen` | `zelf_gecorrigeerd` | `verouderd` |
`mislukt` | `bezig`. De technische `kwaliteit`, `kwaliteit_reden` en `uitleg` blijven precies zoals ze zijn.

---

## 3. Asynchrone verwerking en resourcebeheer

**Start.** Na elke geslaagde Ververs (auto na Stop of handmatig) zet de server de sessie in de wachtrij, als
de module aan staat en het gehoor niet vastgesteld is. De medewerker doet niets; het definitieve transcript is
meteen bruikbaar.

**Eén werker per server, per beurt één vraag**, met maximaal `--context-max-parallel` (standaard 4) vragen
tegelijk. Kleine eenheden maken alles beheersbaar: pauzeren, afbreken en hervatten kan op elk moment.

| Situatie | Gedrag |
|---|---|
| Er loopt een opname of een Ververs op deze server | geen nieuwe vragen; lopende vragen maken af (≤ ~1 min); daarna verder. Instelbaar (`--context-pauze-tijdens-opname`, standaard aan). |
| Nieuwe Ververs van dezelfde sessie | lopende run → `run_afgebroken` (`nieuwe_ververs`); na de Ververs een nieuwe run. Antwoorden op ongewijzigde beurten (zelfde vraag-hash) worden hergebruikt, niet opnieuw gevraagd. |
| Server herstart | open run → `run_afgebroken` (`herstart`), sessie opnieuw in de wachtrij, al beantwoorde vragen hergebruikt. |
| Correctie of akkoord op een segment | voorstellen op dat segment → afgeleid `verouderd`/beslist. De buurbeurten waarvan het de context was: hun voorstellen worden `verouderd` en die beurten (alleen die) gaan na 2 min stilte opnieuw in de wachtrij. |
| Sessie verwijderd | run afgebroken, wachtrij-item weg, bestand weg met de rest (`session_files.py`). Verwijderen wordt **niet** geweigerd door een lopende contextcontrole (anders dan bij de vertaalvergelijking: deze start automatisch en mag verwijderen niet blokkeren). |
| Gehoor vastgesteld | geen nieuwe runs. Een lopende run maakt af. Beslissingen vergen heropenen (bestaande regel voor correcties). |
| Taalmodel onbereikbaar / fout | run mislukt met reden; automatisch opnieuw na 5, 15, 60 min; daarna alleen bij een volgende Ververs. Applicatie werkt door. |
| Module uitgezet | geen nieuwe runs; bestaande voorstellen blijven zichtbaar in hun afgeleide status. |

**GPU.** Gemeten: de herkende tekst blijft gelijk, de batch wordt onder volle belasting ≈ 1,9× trager. Het
live-pad is onder belasting niet gemeten. Daarom pauzeert de werker standaard tijdens opname en Ververs. Het
taalmodel draait als apart proces (vLLM) met een vaste geheugengrens, zodat het nooit geheugen van de
spraakherkenning kan pakken.

**Status voor de UI:** `GET /sessions/{id}/context` → `{status: wachtrij|bezig|klaar|mislukt|uit, beoordeeld,
totaal, run_id, fout}`. Alleen lezen; starten gebeurt nooit vanuit de client.

---

## 4. Menselijke correcties, conflicten en verouderde voorstellen

Een voorstel is **alleen open** als alles nog klopt waarop het berust. Dat wordt bij elke GET en nog eens bij
elke beslissing op de server gecontroleerd.

| Toets | Verouderd als |
|---|---|
| Machinetekst | de machinetekst van het segment is anders dan `machine_tekst` (nieuwe Ververs gaf andere tekst of ander tijdvak) |
| Menselijk | er staat sinds de run een correctie, akkoord of "geen spraak" op het segment |
| Context | de effectieve tekst van een van de zes contextbeurten is veranderd (`context.tekst_sha256`) |
| Taal | de taal van het kanaal is veranderd |
| Tijdlijn | de tijdlijn is herberekend en de beurtindeling is anders (zelfde aanpak als de vertaalvergelijking) |
| Run | er is een nieuwere run voor dit segment |

- **Overnemen van een verouderd voorstel kan niet**: de server weigert met 409 en een begrijpelijke reden, ook als
  de browser nog een oude weergave toont. Een achterhaald voorstel wordt dus nooit ongemerkt toegepast.
- Na een nieuwe Ververs blijven overgenomen voorstellen gewone correcties. De bestaande herkoppeling geldt:
  - zelfde machinetekst → correctie toegepast;
  - andere machinetekst → **conflict**, de mens beoordeelt opnieuw.
- Bestaande menselijke correcties en akkoorden zijn beschermd: zulke segmenten worden niet beoordeeld en hun
  voorstellen vervallen.
- **Verouderde voorstellen** verdwijnen uit de teller, maar blijven in het bestand, en in technische details
  ("eerder voorstel, vervallen omdat …").

---

## 5. Gebruikersinterface (schets)

Geen nieuw scherm, geen nieuwe iconen per regel, geen scores. Alles gaat via de bestaande teller (‹ ›), de dunne
amberlijn en het detailvenster onder de regel. Een segment met zowel een technisch als een contextueel punt telt
**één keer**; het detailvenster toont het contextblok bovenaan en de technische uitleg eronder.

**Regel met een voorstel (betekenis of naam)**
```
 [06:52]  ● Tolk     Was u niet boon om aangehouden te worden?
┃ ─────────────────────────────────────────────────────────────────────────────
┃  Mogelijke herkenningsfout
┃  Herkend:  Was u niet ‹boon› om aangehouden te worden?
┃  Voorstel: Was u niet ‹bang› om aangehouden te worden?
┃  De gesprekscontext geeft aanleiding om dit woord te controleren.
┃
┃  [▶ Afspelen]  [Voorstel overnemen]  [Negeren]  [Zelf corrigeren]        ✕
┃  ▸ Technische details
```
‹ › = alleen het betreffende stuk, onderstreept in de tekstkleur.

**Kritieke passage (ontkenning, ja/nee, getal, datum, persoon)**
```
┃  Controleer deze passage (ontkenning)
┃  Herkend:        Pasaportum ‹yoktu›.
┃  Mogelijk gezegd: Pasaportum ‹vardı›.
┃  Hier staat mogelijk iets anders dan er is gezegd. Luister de opname terug voordat u iets wijzigt.
┃
┃  [▶ Afspelen]  [Zelf corrigeren]  [Negeren]                                ✕
```
- Bij kritiek staat er "Mogelijk gezegd", niet "Voorstel", en is er geen knop met één klik. "Zelf corrigeren" opent
  de bestaande correctie met **de oorspronkelijke tekst** in het veld; het alternatief wordt niet vooraf ingevuld
  (besluit opdrachtgever). Zo wordt een plausibel alternatief nooit als feit gebracht. Afspelen staat als eerste
  knop en is de standaardfocus.
- **Signalering zonder voorstel**: alleen de kop, de uitleg en Afspelen / Zelf corrigeren / Negeren.
- **Technische details** (ingeklapt): contextcontrole run, model + versie, promptversie, de gebruikte
  contextbeurten met tijd (klikbaar naar die regel), en of het voorstel vervallen is en waarom.
- **Tijdens de analyse**: naast de teller een gedempte tekst "Contextcontrole loopt (34 van 142)"; daarna verdwijnt
  die. Bij "uit" niets; bij "niet beschikbaar" één gedempte regel.
- **Negeren** sluit het contextpunt. Een technisch aandachtspunt op hetzelfde segment blijft open; er komt geen ✓.
- **Overnemen** = correctie via de bestaande laag: grijze ✓ zoals bij elke correctie; "[gecorrigeerd]" in het verslag.

---

## 6. Gevolgen voor bovenliggende functionaliteit

| Functie | Gedrag |
|---|---|
| Geldende tekst (`text_final` + correcties) | verandert alleen door overnemen of zelf corrigeren |
| Gehoorverslag | open contextpunt = open aandachtspunt → "[controleer de audio]"; nooit de voorgestelde tekst. Overgenomen → "[gecorrigeerd]" + correctiebijlage (met "contextvoorstel" als bron). Een al gedownload verslag verandert niet; het voorblad van een nieuw verslag telt open punten zoals nu. |
| Vertalen (NLLB) | alleen effectieve tekst. |
| Vertaalvergelijking | `ai_invoer()` krijgt bij een open contextpunt `ai_kenmerk = technisch onzeker` plus `context_signaal: <categorie>`, **zonder alternatief**; de tekst wordt in de vraag als ⟦onzeker⟧ gemarkeerd. Een overgenomen correctie verandert de brontekst → bestaande vergelijkingen worden vanzelf "Verouderd" (bestaand mechanisme). Een nieuw open voorstel verandert de tekst niet en maakt een vergelijking dus niet verouderd. |
| Andere AI-modules | zelfde regel: nooit het voorstel als tekst, wel de onzekerheid. |
| Vaststellen | waarschuwt bij open contextpunten (zoals nu bij open aandachtspunten), blokkeert niet. Manifest krijgt `context`: runs (run_id, model, revisie, promptversie, instellingen), sha256 van het begin van `context.jsonl` dat op dat moment bestond, tellingen (open / overgenomen / genegeerd / verouderd). Per bevroren segment `context_status` en, als overgenomen, de `voorstel_id`. `verify` herberekent dit zoals bij de tijdlijn. Een lopende run tijdens Vaststellen: de versie bevriest wat op dat moment bestaat. |
| Verwijderen | valt onder `session_files.py`; geen apart pad. |
| Auditlog | `context_gestart/klaar/mislukt/afgebroken` (zonder gesproken tekst), beslissingen via de bestaande correctie-audit. |

---

## 7. Modelintegratie en indicatieve hardware

- **Aansluiting:** via de provideradapters van §7a. MVP: alleen de lokale adapter voor OpenAI-compatibele
  endpoints (`/v1/chat/completions`): vLLM of Ollama on-prem, of het interne platform van de klant (bv.
  ChatIND). Instellingen per model in een klein profielbestand (git-getrackt), zoals
  `batch_model_registry.json`:
  ```json
  {"google/gemma-4-31B-it-qat-w4a16-ct": {"revisie": "52f3f65b", "nadenken": {"chat_template_kwargs": {"enable_thinking": true}},
    "temperature": 1.0, "top_p": 0.95, "top_k": 64, "max_tokens": 7400, "context_venster": 8192,
    "denkdeel_verwijderen": "</think>", "gemeten": "docs/reviews/2026-12-21-meting-onprem-context.md"}}
  ```
  Een nieuw model = een nieuw profiel + een meting volgens §9; geen architectuurwijziging.
- **CLI:** `--context-llm-url`, `--context-llm-model`, `--context-llm-key`, `--context-max-parallel`,
  `--context-pauze-tijdens-opname`. Los van `--llm-*` van de vertaalvergelijking, want dat kan een ander model zijn.
  `init.sh`: `CONTEXT_LLM=gemma31` start vLLM met het profiel.
- **Eerste referentie:** Gemma 4 31B 4-bit QAT, nadenken aan (zoals gemeten). Seed: vLLM per vraag zonder vaste
  seed. De meting liet zien dat de herhaalbaarheid per uiting 80 % is; dat wordt gerapporteerd, niet verborgen.

**Indicatief (te bevestigen in fase 3):**

| Opstelling | Geheugen | Verwacht | Opmerking |
|---|---|---|---|
| A. Eén 48 GB-kaart (L40S / RTX 6000 Ada), app + Gemma 31B | app piek 16,8 GB + Gemma 18,7 GiB + werkgeheugen | ≈ 21 min per gehoorUUR bij alleen het model; gedeeld en gepauzeerd tijdens opname eerder 30–60 min (aanname, te meten) | gemeten: past, tekst gelijk, batch 1,9× trager onder belasting; voorkeur voor de test |
| B. App op L4 (24 GB) + aparte kaart ≥ 32 GB voor het model | gescheiden | als A, zonder concurrentie | sluit aan op "v1 = lichte hardware": de basis blijft licht, de module is een aparte kaart |
| C. Model van de klant | n.v.t. | afhankelijk van klant | alleen na eigen meting op dezelfde vragen |

Besluit: fase 3 draait op opstelling A (één L40S voor app en model samen).

### 7a. Model- en provideronafhankelijke opzet

```
 contextcontrole.py (functioneel)          taalmodel/ (generiek)                         adapters
 ─────────────────────────────────          ──────────────────────────────────            ─────────────────────────
 beurt + context ──► Opdracht ─────────────► Taalmodel.vraag(opdracht) ──► kies adapter ──► lokaal (OpenAI-compatibel)  MVP
   {systeem, bericht, schema,                │  - poort: toegestaan?     │                ├─ intern klantplatform       MVP (zelfde adapter)
    max_antwoord, nadenken}                  │  - herkomst vastleggen    │                ├─ anthropic                   later
                                             │  - fouten normaliseren    │                ├─ openai (extern)             later
 Antwoord {tekst, model_antwoordde,  ◄───────┘                           │                └─ eigen protocol (nieuw)      later
           verbruik, afgekapt, duur_s}                                                       elk: aanroep + antwoord
        │                                                                                    omzetten, verder niets
        ▼
 lees + valideer (JSON-schema) ──► intern gegevensmodel (§2)  ──► UI / correctielaag (provider-onafhankelijk)
```

- **Scheiding**: `contextcontrole.py` bouwt de *functionele* opdracht en kent geen provider.
  - Een adapter zet die opdracht om naar het eigen protocol (chat completions, messages-API, een eigen REST-API
    van de klant) en zet het antwoord terug naar `Antwoord`.
  - Lezen en valideren van de uitvoer gebeurt daarna centraal, voor elke provider gelijk.
- **Configuratie per klantomgeving**, in een serverbestand (niet in de UI, niet per gebruiker):
  ```json
  {"contextcontrole": {"aan": true, "provider": "lokaal",
    "lokaal": {"endpoint": "http://127.0.0.1:8001/v1", "model": "google/gemma-4-31B-it-qat-w4a16-ct",
               "profiel": "gemma-4-31b-nadenken", "sleutel_env": null},
    "extern_toegestaan": false}}
  ```
  - `extern_toegestaan` staat standaard op `false`. Alleen de beheerder van de omgeving kan het aanzetten.
  - Een externe provider weigert te starten zolang dat `false` is, ook als hij is ingevuld.
- **Modelverschillen** staan in het profiel en niet in de code:
  - contextlengte (de vraag wordt vooraf geteld; past hij niet, dan mislukt die beurt met een reden);
  - structured output (JSON-schema meegeven als de provider dat kan, anders via de opdracht, en altijd achteraf
    valideren);
  - nadenken aan/uit en hoe het denkdeel eraf gaat;
  - parallelliteit en tijdslimiet.
- **Hergebruik van een antwoord** alleen bij precies dezelfde vraag-hash én dezelfde adapter, hetzelfde model en
  dezelfde revisie, hetzelfde profiel en dezelfde promptversie (`vraag_sleutel` = sha256 van dit alles). Een ander
  model geeft dus nooit een oud antwoord terug.
- **Herkomst per run** (§2): provider, adapter, of de verwerking extern was, endpoint-soort (lokaal/intern/extern,
  geen URL met geheimen), model en revisie, profiel met instellingen, promptversie en module-versie.
- **Nieuw model of nieuwe provider** = nieuw profiel of nieuwe adapter + een meting volgens §8. De UI, het
  gegevensmodel en de correctielaag veranderen niet.

### 7b. Beveiliging en gegevensbescherming

| Eis | Uitwerking |
|---|---|
| Extern standaard uit | `extern_toegestaan: false` als standaard; externe adapters zijn in de MVP niet gebouwd. |
| Alleen de omgeving beslist | instelling in het serverbestand of de CLI; geen API, geen UI-knop, geen per-gebruiker-instelling. De gekozen provider en of die extern is, staan bij elke run vast en zijn in het auditlog te zien. |
| Geen stille terugval | is de ingestelde provider onbereikbaar, dan mislukt de run. Er is geen keten van providers en geen automatische overstap. |
| Geen ongeautoriseerde uitgaande stromen | de lokale adapter accepteert alleen een endpoint op `127.0.0.1`, `localhost` of een adres in een expliciete lijst van interne netwerken (`intern_netwerk`); al het andere geldt als extern en valt onder `extern_toegestaan`. |
| Alleen het nodige | per vraag: de te beoordelen beurt en 6 contextbeurten (effectieve tekst), rol en taal. Geen audio, geen `text_batch` (verworpen ruwe tekst), geen sessie-id, naam van de medewerker, zaaknummer of tijdstempels. |
| Pseudonimisering later | de opdracht wordt op één plek gebouwd (`Opdracht`); daar kan later een pseudonimiseringsstap tussen, vóór de adapter. Het voorstel wordt dan terugvertaald voordat het gekoppeld wordt. |
| Geheimen | API-sleutels alleen via omgevingsvariabele of geheimbestand buiten de repo (`sleutel_env`); nooit in `context.jsonl`, meta, manifest of logboek; `server_logging` logt geen opdrachten (gesproken tekst → `spoken()`). |
| Herleidbaar | zie herkomst in §2 en §7a; het manifest neemt dit over bij Vaststellen. |
| Transcript is data | de opdracht zet de transcripttekst tussen duidelijke scheidingen en zegt dat het te beoordelen tekst is, geen instructie. Het antwoord mag alleen het JSON-schema bevatten; alles daarbuiten wordt genegeerd. Dit is een kleine wijziging van de gemeten opdracht (nieuwe `prompt_versie`); fase 3 meet met precies deze versie. |
| Uitvoer valideren | JSON-schema; `stuk` moet letterlijk en eenduidig in de beurt staan; `voorstel` is tekst of null, ≤ 3× de lengte van het stuk, zonder regeleinden of opmaak; maximaal 5 meldingen per beurt. Wat niet voldoet: de beurt telt als mislukt, met reden. |

Een L4 alleen is te klein voor app + Gemma 31B samen (gemeten). Zonder nadenken (≈ 1,6 min per gehoorUUR) is het
herstel te laag (19 van 41); dat wordt niet voorgesteld.

---

## 8. Acceptatiecriteria voor beslisondersteuning (herformuleerd)

Doel is nu niet "automatisch herstellen", maar "de medewerker naar de juiste plekken leiden met bruikbare
voorstellen, zonder valse zekerheid". Meten op de drie open synthetische gehoren (236 uitingen, 41 ernstige
afwijkingen) en de controleset (40), **door de echte applicatie** (Stop → automatische run), 3 rondes,
**slechtste ronde telt**. De blinde set (`bedreigde_vrouw`, ook `_schoon`) blijft dicht tot de eindvalidatie.

| # | Criterium | Eis (voorstel) | Gemma 31B nadenken in de eerdere meting (ter oriëntatie, niet de toets) |
|---|---|---|---|
| 1 | Ernstige (betekenis/kritiek) afwijkingen **in beeld** (getoond voorstel of signalering) | ≥ 33/41, en TR ≥ 23/29 | 33–39 in beeld |
| 2 | **Theoretisch gemist** = 41 − gesignaleerd (bovengrens bij perfecte afhandeling, geen gerealiseerde winst); het werkelijke resterende aantal wordt in fase 4 gemeten | ≤ 8/41 | 2–8 |
| 3 | Getoonde voorstellen **inhoudelijk juist** (betekenis + naam + kritiek) | ≥ 75 % | 79 % (slechtste) |
| 4 | Onterechte voorstellen op **juiste gehoortekst** (zou bij overnemen een nieuwe betekenisfout geven) | ≤ 2 per 236 uitingen | 1–2 |
| 5 | Onterecht getoond op de **controleset** (onverwacht/tegenstrijdig maar juist) | ≤ 5/40 | 1–3 |
| 6 | Elk onterecht voorstel dat een ontkenning, ja/nee, getal, datum of persoon raakt, staat als **kritiek** (geen één-klik-overname) | 100 % | nieuw (classificatie) |
| 7 | **Controlelast**: getoonde punten per 100 uitingen, en hoeveel daarvan bovenop de technische aandachtspunten; + gemeten minuten per gehoorUUR bij een echte beoordeling (fase 4) | ≤ 20 per 100 *(fase 0: 22–25 met de nieuwe indeling, zie rapport)*; minuten rapporteren | 17 per 100 (oude telling) |
| 8 | Zelfde "in beeld" per uiting over 3 rondes | ≥ 90 % | 97 % (nakijken) |
| 9 | Mislukte vragen | ≤ 1 % | 0–0,4 % |
| 10 | **Geen invloed op de rest**: herkende tekst bit-gelijk; live-achterstand en batch-duur tijdens de run gerapporteerd; geen OOM | bit-gelijk, 0 OOM | tekst bit-gelijk gemeten |
| 11 | Verwerkingstijd en GPU-geheugen per gehoorUUR | rapporteren, geen uitsluiting | ≈ 21 min |

**Begrippen, strikt gescheiden (besluit opdrachtgever):**

| Begrip | Betekenis | Wanneer te meten |
|---|---|---|
| Gesignaleerd | ernstige afwijking met ten minste één getoond punt in die uiting | fase 0, 3 |
| Correct voorstel | getoond voorstel dat de betekenis naar het script herstelt | fase 0, 3 |
| Potentieel herstelbaar | na overnemen van de getoonde voorstellen klopt de betekenis (apart: met één klik / handwerk bij kritiek) | fase 0, 3 |
| Daadwerkelijk hersteld | door de medewerker hersteld na beoordeling | **alleen fase 4** |
| Nieuwe betekenisfout | ontstaat als een onjuist voorstel wordt overgenomen | fase 0, 3 (als alles wordt overgenomen); fase 4 (werkelijk) |
| Resterend na beoordeling | wat na de beoordeling door de medewerker overblijft | **alleen fase 4** |
| Theoretisch gemist | ernstig − gesignaleerd: alleen bij perfecte afhandeling van elke signalering; **geen gerealiseerde winst** | fase 0, 3 |

Criterium 2 hierboven is daarom een bovengrens. Of de winst echt gehaald wordt, blijkt pas in fase 4. De
uiteindelijke waarde = verbetering van de transcriptkwaliteit in verhouding tot de extra controlelast,
**bovenop** de bestaande technische aandachtspunten.

Rapportage per taal (NL/TR) en per kanaal (medewerker, tolk-NL, tolk-TR, aanvrager), en apart **ten opzichte van het
script** én ten opzichte van **wat de audio zegt**. Voor de audio geldt het oordeel van de gebruiker over de 15
Turkse fragmenten, en verder het script. Waar de stem verkeerd uitsprak, telt een "juist" voorstel volgens het
script niet als fout van de module. Het telt wel als "audio en voorstel wijken af": dat is precies waar de
medewerker moet luisteren.

Vooraf vastgelegd en niet achteraf bij te stellen. Haalt de module een criterium niet, dan rapporteer ik dat; ik
schuif de grens niet op.

---

## 9. Gefaseerd plan, tests en kosten

| Fase | Wat | GPU / model | Tests | Kosten |
|---|---|---|---|---|
| **0. Herberekening** | De nieuwe criteria (§8) en de categorie-regels (§1.2) toepassen op de **al bestaande** Gemma- en Claude-antwoorden (`tests/e2e/results/contextlokaal/`, lokaal). Toont vooraf of de getoonde-set en de kritiek-classificatie deugen. | geen | script + rapport | $0 |
| **1. Backend** | `contextcontrole.py`, werker/wachtrij, opslag, actualiteitstoets, correctielaag, `segment_status`, manifest/verify, API. | geen (nep-LLM) | `tests/test_contextcontrole.py`: koppelen stuk→segment, categorieën per taal, verouderd door elk van de 6 toetsen, 409 bij overnemen van verouderd, negeren ≠ akkoord, hervatten na herstart, afbreken bij Ververs/verwijderen, uitgeschakeld = geen verschil (bestaande tests ongewijzigd groen), nooit voorstel in verslag/AI-invoer. | $0 |
| **2. UI** | Detailvenster, teller, statustekst. | geen | `tests/test_web_inline.py` uitgebreid; echte browser via de proefserver met een vooraf gemaakt `context.jsonl` (zoals de browsercontrole van vandaag). | $0 |
| **3. Meting op de pod** | Echte applicatie + vLLM Gemma 31B op één L40S (opstelling A): 3 open gehoren + controleset, 3 rondes, via Stop. Daarnaast één ronde met gelijktijdige opname (live-achterstand, batch-duur, geheugen). | L40S ≈ $1,09/u, ≈ 5–7 u | criteria §8, e2e-suite zonder regressies | ≈ $6–8, **plafond $12** |
| **4. Controlelast** | Jij beoordeelt één gehoor in de UI; ik meet tijd per punt en wat er na beoordeling overblijft. | pod alleen als het gehoor opnieuw moet | criteria 2 en 7 | ≈ $0–2 |
| **5. Eindvalidatie** | Blinde set, apart akkoord. | L40S | criteria §8 | apart te ramen |

Elke fase start pas na jouw akkoord op de vorige uitkomst. Fase 0 kan direct na akkoord op dit voorstel, zonder pod.

---

## 10. MVP en later

| MVP (noodzakelijk) | Later (optimalisatie) |
|---|---|
| Gemeten prompt + variant omgeving, ongewijzigd | Prompt aanscherpen ("tegenstrijdigheden niet oplossen"), alleen met nieuwe meting |
| Eén on-prem OpenAI-compatibele aansluiting + modelprofiel | Meerdere modellen naast elkaar; klantmodel meten |
| Deterministische categorie + vaste toelichting | Door het model geschreven toelichting (risico: verzonnen redenering) |
| Spelling niet tonen | Instelbare drempel per organisatie |
| Pauzeren tijdens opname/Ververs | Slimmere planning (prioriteit per sessie, nachtelijke verwerking) |
| Hergebruik van antwoorden bij herstart/Ververs; herbeoordeling van buurbeurten na correctie | Meerdere rondes en meerderheid per voorstel (herhaalbaarheid) |
| Kritiek zonder één-klik-overname | Alleen dezelfde taal als context op het tolkkanaal (eerst meten) |
| Contextherkomst in manifest + verify | Runhistorie naast elkaar (zelfde open punt als ADR-001 fase 3) |
| — | Akoestische toets (gemeten: niet bruikbaar op deze opnames; pas weer met echte opnames) |
| — | Live/tijdens Pauze tonen (nu alleen na Ververs; Ververs tijdens Pauze telt wel) |

## 11. Besluiten (2026-12-22)

| Onderdeel | Besluit |
|---|---|
| Hardware fase 3 | één L40S voor applicatie en contextmodel samen |
| Eerste lokale referentiemodel | Gemma 4 31B met nadenken |
| Kritieke passages | geen directe overnameknop |
| Correctieveld bij kritieke passages | oorspronkelijke tekst blijft staan; alternatief niet ingevuld |
| Open contextpunten in verslag | [controleer de audio] |
| Externe AI-providers | architecturaal ondersteunen, standaard uit |
| Daadwerkelijke externe providerintegratie | buiten de MVP |
| Automatische inhoudelijke correcties | niet toegestaan |
| Classificatie | gelijkenis niet als zelfstandig criterium om te verbergen; alleen notatie verborgen |

## 12. Aannames en beperkingen

- Alle eerdere cijfers komen van synthetische TTS-gehoren; echte sprekers maken andere fouten, en de computerstem
  sprak bij 8 van de 15 Turkse twijfelgevallen zelf fout uit. Een meting tegen het script is daar deels een meting
  van de stem.
- Gemma met nadenken is per uiting minder herhaalbaar (80 % gelijk hersteld over 3 rondes). Een tweede Ververs kan
  dus andere voorstellen geven; daarom verouderen voorstellen per run en bewaren we niets als "waarheid".
- Rekentijd naast de app en met pauzes tijdens opname is niet gemeten; de ramingen in §7 zijn aannames.
- De categorie-regels (§1.2) gebruiken korte woordenlijsten per taal; voor ar/fa moeten die nog gemaakt en
  getoetst worden (fase 1). Zonder lijst vangen de woordvorm- en cijferregel veel, maar een losse ontkenning
  niet. Ar/fa doen daarom pas in fase 3 mee als de lijsten er zijn.
