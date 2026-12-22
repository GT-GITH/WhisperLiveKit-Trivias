# Architectuurvoorstel: verwerkingsstatus, technische kwaliteit en menselijke beoordeling gescheiden

- **Datum:** 22-12-2026
- **Status:** voorstel, ter beoordeling. Er is niets gewijzigd aan de applicatie.
- **Uitgangspunten:** FO §4.1 en §13, ADR-001 (audio-first, invariant 6), ADR-002 (microfoon per deelnemer), het
  kwaliteitsmodel per segment (`2026-12-20-voorstel-meetplan-kwaliteitsmodel.md`, §3) en het onderzoek naar het
  vinkje van 21-12-2026.
- **Afbakening:** alleen architectuur. De ASR-kwaliteitsverbetering loopt los hiervan door. Geen nieuwe onderzoeksrichting.

## 1. Samenvatting

Elk transcriptsegment krijgt **drie onafhankelijke soorten gegevens**, elk met één eigenaar en één betekenis:

| | Vraag | Wie legt vast | Waar |
|---|---|---|---|
| **Verwerking** | Welke stappen heeft dit segment doorlopen, en waar komt de getoonde tekst vandaan? | De server, bij elke stap | In het segment: `verwerking` |
| **Technische kwaliteit** | Zag de automatische controle iets wat een mens zou moeten naluisteren? | De automatische controle | In het segment: `kwaliteit` |
| **Menselijke beoordeling** | Heeft een medewerker geluisterd, akkoord gegeven of gecorrigeerd? | De medewerker | Alleen in de correctielaag (`corrections.jsonl`) |

Wat de gebruiker ziet (een aandachtspunt, een vinkje, een teller) wordt **niet opgeslagen** maar bij het lezen
afgeleid, door **één functie op de server**. Scherm, verslag, manifest, auditlog en AI gebruiken die functie
allemaal.

Voor de gebruiker wordt het scherm **rustiger dan nu**:
- het automatische vinkje verdwijnt;
- het label "niet bevestigd" per regel verdwijnt;
- een regel die aandacht vraagt krijgt alleen een subtiele markering;
- één teller met vorige/volgende vervangt de twee tellers van nu;
- een vinkje betekent voortaan alleen: **een mens heeft dit beluisterd**.

## 2. Huidige situatie en afwijkingen

### 2.1 Zo werkt het nu

| Veld/mechanisme | Bedoeld (FO §4.1) | Werkelijk |
|---|---|---|
| `text_live` | Live-uitvoer | Bestaat in het FO, niet in het opgeslagen transcript |
| `text_batch` | **Batchuitvoer** | Sinds 08-06-2026 (19f6f53) **alleen gevuld als de automatische controle slaagt**, anders `null`. Werkt in de praktijk als kwaliteitsvlag |
| `text_final` | Getoonde tekst (batch indien geaccepteerd) | Ververs: altijd de batchtekst, ook als die is afgekeurd. Live: batch of live-terugval |
| Vinkje | Live/batch-onderscheid ("Bevestigd door batch-pass") | Betekent "automatische controle gehaald". Na Stop is elke regel batch, dus zegt het niets meer over verwerking |
| "niet bevestigd" | – | Label, teller, waarschuwing bij Vaststellen en markering in het verslag. Klinkt als een ontbrekend menselijk oordeel, maar is de automatische controle |
| Reden van afkeuren | – | Alleen in de serverlog |
| Menselijk akkoord | – | Correctie van soort `bevestigd` (knop "Tekst klopt"), alleen mogelijk bij regels zonder vinkje |

### 2.2 Afwijkingen

| # | Afwijking | Gevolg |
|---|---|---|
| A1 | `text_batch` betekent "goedgekeurd" in plaats van "batchuitvoer" (FO §4.1) | Afgekeurde batchuitvoer verdwijnt; de reden is alleen in de log te vinden (ADR-001, invariant 6) |
| A2 | Eén veld draagt verwerkingsstatus én kwaliteitsoordeel | Live is "geen vinkje" dubbelzinnig: nog niet verwerkt, of afgekeurd |
| A3 | "bevestigd" heeft twee betekenissen: automatisch (vinkje) en menselijk (`kind: bevestigd`) | Het verslag zegt "niet bevestigd -- controleer de audio" bij tekst die alleen de automatische controle niet haalde |
| A4 | De beslisregel staat op 7 plekken, elk met een eigen afleiding uit `text_batch`: de UI-weergave, `isUnconfirmedLine`, de bevestig-check op de server, het manifest, het verslag, het auditlog en het live-filter | Ze kunnen uiteenlopen; elke nieuwe functie bouwt er een bij |
| A5 | `machine_text()` kiest `text_batch` boven `text_final` | Na de terugzetting van `text_batch` (punt 1 van de opdracht) zou de correctielaag afgekeurde tekst als machinetekst zien. Moet mee veranderen |
| A6 | Ververs zet afgekeurde tekst in `text_final`, en die gaat naar verslag en AI | Afgekeurd wordt toch gebruikt, zonder vastgelegde regel waarom wel of niet |
| A7 | Bestaande herkomst van model en instellingen per kanaal wordt bij elke Ververs overschreven (`meta.json`) | Kwaliteitsmodel §3.6, nog open |
| A8 | De gatentabel in ADR-001 zegt "geen review-status", maar een menselijk akkoord bestaat sinds 07-12 | Documentatie loopt achter |

## 3. Doelarchitectuur

### 3.1 Principes

1. **Feiten opslaan, oordelen afleiden.** Segment en correctielaag bevatten alleen feiten: wat het systeem deed en
   wat een mens deed. Statussen voor scherm en verslag worden bij het lezen berekend.
2. **Eén afleiding.** De functie `segment_status()` (in `corrections.py`, dat al puur Python is) is de enige plek
   die bepaalt wat "aandachtspunt", "akkoord" of "definitief" betekent.
3. **Elke laag heeft één eigenaar.** Verwerking en kwaliteit schrijft de server bij elke (her)verwerking. Menselijke
   beoordeling schrijft alleen de correctielaag. Een Ververs kan dus nooit een menselijke handeling overschrijven,
   en een mens kan nooit een technische bevinding wissen.
4. **Ontbreken is onbekend, nooit goed.** Een segment zonder `kwaliteit` heeft oordeel `onbekend`.
5. **Geen percentage, geen score in beeld.** De automatische controle geeft een oordeel met een reden, geen
   betrouwbaarheid. "Geen bijzonderheden" betekent "de controle vond niets", niet "de tekst klopt".
6. **De audio blijft de bron.** Niets hieraan raakt de WAV, de tijden of de tijdlijn.

### 3.2 Drie velden voor tekst, elk met één betekenis

| Veld | Betekenis | Wanneer gevuld |
|---|---|---|
| `text_live` | Wat de live-herkenning gaf | Live en incrementeel; leeg na Ververs (Ververs kent geen live) |
| `text_batch` | **De werkelijke batchuitvoer, ook als de controle die afkeurt** | Na incrementele batch en na Ververs; leeg als er geen batch was |
| `text_final` | **De machinetekst die het product gebruikt** (scherm, correctielaag, verslag, AI) | Altijd, volgens één regel (3.3) |

De effectieve tekst (wat iemand leest) is `text_final` met een toegepaste correctie erover. Die wordt berekend
(`effective_text()`) en niet opgeslagen. Dat werkt nu al zo.

### 3.3 De regel voor `text_final`, met herkomst

Het gevolg van de controle ligt vast in `kwaliteit.gevolg`, en de herkomst van `text_final` in
`verwerking.herkomst_tekst`:

| Situatie | `text_final` | `herkomst_tekst` | `kwaliteit.gevolg` |
|---|---|---|---|
| Batch, geen bijzonderheden | batchtekst | `batch` of `ververs` | `tekst_gebruikt` |
| Batch, aandacht nodig maar mogelijk echte spraak (tweede luisterronde, los fragment, lage score, herhaling, te weinig tekst) | batchtekst | `batch` of `ververs` | `tekst_gebruikt` |
| Batch met bekend verzinselpatroon | `[geen betrouwbare tekst]` | `markering` | `tekst_vervangen` |
| Live, batch afgekeurd (incrementeel) | live-tekst | `live` | `tekst_vervangen` |
| Live, batch niet mogelijk of mislukt | live-tekst | `live` | – (`kwaliteit` ontbreekt: onbekend) |
| Live, nog voorlopig | live-tekst | `live` | – |

Waarom aandacht-tekst wel blijft staan: de tweede luisterronde en losse fragmenten vinden ook echte korte
antwoorden. Weglaten zou gesproken tekst laten verdwijnen, en ADR-001 en eerdere besluiten zeggen nadrukkelijk "nooit
stil verwijderen". Zo'n stuk blijft staan, krijgt een aandachtspunt, en wordt nooit als probleemloos gepresenteerd.

**Afgekeurde tekst die vervangen is** (`tekst_vervangen`) staat alleen in `text_batch`. Geen enkele functie buiten
de afleiding leest `text_batch`. Dat bewaakt een test (§7).

### 3.4 Waar wat staat

```
recordings/
  session_<id>_<kanaal>_<ts>.wav          audio (bron, ongewijzigd)
  session_<id>_<kanaal>_<ts>.json         segmenten: tekst + verwerking + kwaliteit   (per Ververs vervangen)
  session_<id>.corrections.jsonl          menselijke handelingen (alleen toevoegen)
  session_<id>.runs.jsonl                 verwerkingsruns (alleen toevoegen)          [fase 3]
  versions/session_<id>_v<N>.json         vastgestelde versies (bevroren)
```

Geen apart kwaliteitsbestand: dat kan losraken van de tekst (kwaliteitsmodel §3.4).

## 4. Gegevensmodel

### 4.1 Segment na Ververs, geen bijzonderheden

```json
{
  "id": "refresh_83120",
  "start_ms": 83120,
  "end_ms": 84900,
  "state": "FINAL",
  "text_live": null,
  "text_batch": "Waar bent u geboren?",
  "text_final": "Waar bent u geboren?",
  "verwerking": {
    "stap": "ververs",
    "herkomst_tekst": "ververs",
    "run_id": "r20261222T101500Z-3f9a"
  },
  "kwaliteit": {
    "regels_versie": "kwaliteit-1",
    "oordeel": "geen_bijzonderheden",
    "reden": null,
    "gevolg": "tekst_gebruikt",
    "vondst": "normaal",
    "signalen": {"logprob": -0.21, "compressie": 1.3, "geen_spraak_blok": 0.08}
  }
}
```

### 4.2 Segment na Ververs, aandacht nodig (tekst blijft staan)

```json
{
  "id": "refresh_95410",
  "start_ms": 95410,
  "end_ms": 95830,
  "state": "FINAL",
  "text_live": null,
  "text_batch": "Ja.",
  "text_final": "Ja.",
  "verwerking": {"stap": "ververs", "herkomst_tekst": "ververs", "run_id": "r20261222T101500Z-3f9a"},
  "kwaliteit": {
    "regels_versie": "kwaliteit-1",
    "oordeel": "aandacht",
    "reden": "tweede_luisterronde",
    "gevolg": "tekst_gebruikt",
    "vondst": "tweede_luisterronde",
    "signalen": {"logprob": -0.62, "compressie": 0.9, "geen_spraak_blok": 0.55}
  }
}
```

### 4.3 Segment na Ververs, bekend verzinsel (tekst vervangen door markering)

```json
{
  "id": "refresh_120300",
  "start_ms": 120300,
  "end_ms": 122100,
  "state": "FINAL",
  "text_live": null,
  "text_batch": "Altyazı M.K.",
  "text_final": "[geen betrouwbare tekst]",
  "verwerking": {"stap": "ververs", "herkomst_tekst": "markering", "run_id": "r20261222T101500Z-3f9a"},
  "kwaliteit": {
    "regels_versie": "kwaliteit-1",
    "oordeel": "aandacht",
    "reden": "bekend_verzinsel",
    "gevolg": "tekst_vervangen",
    "vondst": "normaal",
    "signalen": {"logprob": -0.95, "compressie": 1.1, "geen_spraak_blok": 0.81}
  }
}
```

### 4.4 Tijdens het gehoor: live, daarna incrementele batch afgekeurd

```json
{
  "id": "bg_41",
  "start_ms": 30100,
  "end_ms": 33900,
  "state": "FINAL",
  "text_live": "Ik kom uit Gaziantep.",
  "text_batch": "Ik kom uit Gaziantep. Thank you.",
  "text_final": "Ik kom uit Gaziantep.",
  "verwerking": {"stap": "batch", "herkomst_tekst": "live", "batch_job_id": "b17"},
  "kwaliteit": {"regels_versie": "kwaliteit-1", "oordeel": "aandacht", "reden": "bekend_verzinsel",
                "gevolg": "tekst_vervangen", "vondst": "normaal", "signalen": {"logprob": -0.4}}
}
```

Een voorlopig live-segment heeft `"state": "LIVE"`, `"verwerking": {"stap": "live_voorlopig", "herkomst_tekst":
"live"}` en geen `kwaliteit`. Mislukte batch: `"verwerking": {"stap": "live_afgerond", "herkomst_tekst": "live",
"fout": {"stap": "batch", "reden": "venster_buiten_wav"}}`.

### 4.5 Menselijke handeling (correctielaag, bestaand formaat, twee aanvullingen)

```json
{
  "event_id": "c-7b1e…",
  "type": "correction",
  "ts": "2026-12-22T10:31:07Z",
  "user": "j.devries",
  "role": "hoormedewerker",
  "channel_id": "foreign_tr",
  "start_ms": 95410,
  "end_ms": 95830,
  "segment_id": "refresh_95410",
  "original_text": "Ja.",
  "new_text": "Ja.",
  "kind": "akkoord",
  "reason": null,
  "supersedes": null,
  "bij_beoordeling": {"run_id": "r20261222T101500Z-3f9a", "kwaliteit_reden": "tweede_luisterronde"}
}
```

- `kind`: `null` = gecorrigeerd (andere tekst), `geen_spraak` = gecorrigeerd: hier is niets gezegd, **`akkoord`**
  (was `bevestigd`) = beluisterd, tekst klopt.
- `bij_beoordeling` legt vast wat de medewerker op dat moment voor zich had. Daarmee blijft de technische bevinding
  na de beoordeling herleidbaar, ook als een latere Ververs het segment vervangt.

### 4.6 Afgeleide status (niet opgeslagen; uitvoer van `segment_status()`)

```json
{
  "tekst": "Ja.",
  "definitief": true,
  "kwaliteit": "aandacht",
  "kwaliteit_uitleg": "Alleen gevonden bij een tweede, gevoeliger luisterronde. Luister terug.",
  "beoordeling": "akkoord",
  "aandachtspunt": false,
  "toon_vinkje": true
}
```

### 4.7 Run (fase 3, kwaliteitsmodel §3.6)

```json
{"run_id": "r20261222T101500Z-3f9a", "kanaal": "foreign_tr", "aanleiding": "na_stop",
 "begin": "2026-12-22T10:15:00Z", "eind": "2026-12-22T10:16:12Z", "uitkomst": "gelukt",
 "model": {"naam": "large-v3", "sha256": "…", "route": "standaard", "precisie": "float16", "beam": 5},
 "anti_leak": {"model": "leak_model", "versie": "dfa54cf8077b9172", "toegepast": true, "gedempt": true},
 "kwaliteit_regels": "kwaliteit-1", "code": "24826e6", "wav_sha256": "…", "transcript_sha256": "…"}
```

### 4.8 Vaste lijsten

**Verwerkingsstap:** `live_voorlopig` → `live_afgerond` → `batch` → `ververs`, plus `fout` bij een mislukte stap.

**Kwaliteitsoordeel:** `geen_bijzonderheden` · `aandacht` · `onbekend` (afgeleid als `kwaliteit` ontbreekt).

**Redenen voor `aandacht`**, met de uitleg op het scherm (geen scores):

| Code | Nu (log) | Uitleg voor de medewerker |
|---|---|---|
| `bekend_verzinsel` | hallucination_pattern | Het systeem herkende hier geen betrouwbare tekst. Luister terug. |
| `tweede_luisterronde` | coverage_redecode | Alleen gevonden bij een tweede, gevoeliger luisterronde. Luister terug. |
| `los_fragment` | likely_noise | Kort los geluid; mogelijk geen spraak. Luister terug. |
| `onzekere_herkenning` | logprob | Het systeem was onzeker over deze tekst. Luister terug. |
| `herhaling` | compr | De tekst herhaalt zich onnatuurlijk. Luister terug. |
| `te_weinig_tekst` | implausibly_short | Weinig tekst voor de lengte van de spraak; mogelijk mist er iets. |
| `geen_spraak_kans` | no_speech_prob (alleen live) | Mogelijk geen spraak. Luister terug. |
| `lege_uitvoer` | empty_text | Spraak gehoord, geen tekst herkend. |

**Menselijke beoordeling:** `niet_beoordeeld` · `akkoord` · `gecorrigeerd` (andere tekst of geen spraak) ·
`conflict` (een eerdere handeling past niet meer bij de huidige tekst).

## 5. Statussen, relaties en overgangen

### 5.1 Verwerking

```
live_voorlopig ──► live_afgerond ──► batch ──► ververs ──► ververs (nieuwe run)
                        │               │
                        └── fout ◄──────┘    (batch onmogelijk/mislukt: tekst blijft live)

Ververs is alles-of-niets per sessie: mislukt hij, dan blijven de segmenten wat ze waren
en meldt de sessie "definitief transcript niet gemaakt" (bestaande refresh_status).
```

### 5.2 Menselijke beoordeling (afgeleid uit de correctielaag)

```
niet_beoordeeld ──"Tekst klopt"──► akkoord
niet_beoordeeld ──corrigeren────► gecorrigeerd
akkoord/gecorrigeerd ──ongedaan maken──► niet_beoordeeld
akkoord/gecorrigeerd ──Ververs met andere tekst──► conflict ──opnieuw beoordelen──► akkoord/gecorrigeerd
                                                         └──laten vervallen──► niet_beoordeeld
```

Een Ververs met **dezelfde tekst** laat akkoord en correctie staan (bestaande koppeling op kanaal, tijd en
machinetekst). Met **andere tekst** wordt het conflict, nooit stil vervallen en nooit op andere tekst toegepast. Dat
werkt al zo. Het enige verschil: de koppeling gebruikt voortaan `text_final` in plaats van `text_batch`.

### 5.3 Aandachtspunt (de enige afgeleide status die de medewerker ziet)

```
aandachtspunt = beoordeling == conflict
             of (beoordeling == niet_beoordeeld
                 en definitief transcript aanwezig
                 en kwaliteit ∈ {aandacht, onbekend})
```

- Onderbrekingen (ontbrekende audio) zijn geen aandachtspunt. Er is geen handeling die ze oplost; ze blijven een regel
  in het transcript, zoals nu.
- Ontbreekt het definitieve transcript (Ververs mislukt of nog bezig), dan geldt één melding voor de hele sessie en
  niet een markering op elke regel.
- Een afgehandeld aandachtspunt (akkoord of gecorrigeerd) verdwijnt uit beeld en uit de teller. In de gegevens blijft
  het staan: `kwaliteit` blijft in het segment, de handeling in de correctielaag.

### 5.4 Vaststellen

Vaststellen is een handeling op de **hele versie**, los van de beoordeling per segment. Het manifest legt per
segment vast wat er op dat moment was (oordeel, reden, beoordeling) en voor de hele versie het aantal open
aandachtspunten. "Vastgesteld" zegt dus niet dat elk segment is beluisterd. Het verslag en de verify-pagina zeggen
dat ook zo.

## 6. Gebruikersinterface

### 6.1 Tijdens het gehoor

```
NU                                                    VOORSTEL
[00:12] Medewerker  Waar bent u geboren?    ✓         [00:12] Medewerker  Waar bent u geboren?
[00:15] Vreemdeling Ik kom uit Gaziantep.   ✓         [00:15] Vreemdeling Ik kom uit Gaziantep.
[00:19] Tolk        Ik kom uit Gazi…  (grijs, live)   [00:19] Tolk        Ik kom uit Gazi…  (grijs, live)
```

Het onderscheid tussen voorlopig (grijs) en afgerond blijft gelijk. Het vinkje verdwijnt, omdat er tijdens het
gehoor nog geen mens heeft beoordeeld. Live worden geen aandachtspunten getoond: die horen bij het definitieve
transcript.

### 6.2 Na het gehoor (terugluisteren)

```
NU
 Gehoor 22-12  ·  Concept  ·  [ 4 niet bevestigd ]  [ 1 correctie(s) met conflict ]
 [00:12] Medewerker   Waar bent u geboren?                              ✓  🌐  ✎
 [00:15] Vreemdeling  Ja.                         niet bevestigd          🌐  ✎
 [00:18] Tolk         Ja.                                               ✓      ✎
 [00:21] Vreemdeling  Ik kom uit Gaziantep.       gecorrigeerd          ✓  🌐  ✎

VOORSTEL
 Gehoor 22-12  ·  Concept  ·  5 aandachtspunten  ‹ ›
 [00:12] Medewerker   Waar bent u geboren?
 [00:15] Vreemdeling ▏Ja.                                   ← dunne lijn in de marge = aandachtspunt
 [00:18] Tolk         Ja.
 [00:21] Vreemdeling  Ik kom uit Gaziantep.  ✓              ← alleen na menselijk akkoord of correctie
```

- **Eén teller** met vorige/volgende vervangt "niet bevestigd" en "conflict". Conflicten zijn ook aandachtspunten.
- **Eén subtiele markering** (een dunne lijn in de marge, geen kleur per niveau) voor een open aandachtspunt.
- **Het vinkje** betekent alleen: een mens heeft dit beluisterd (akkoord of gecorrigeerd). Klein en grijs.
- **Geen iconen meer per regel in rust.** Vertalen en corrigeren zitten in het bestaande detailvenster dat opent als
  je op een regel klikt (de clip-speler). Daar staat ook de uitleg van het aandachtspunt, de knoppen "Tekst klopt",
  "Corrigeren" en "Geen spraak", en onder een uitklapper "Technische details" (reden, run, signalen).
- **Of correctie zichtbaar blijft** is een keuze (§12, vraag 2). Mijn advies: het vinkje voor beide, en het
  onderscheid akkoord/gecorrigeerd in het detailvenster en in de bijlage van het verslag.

### 6.3 Detailvenster na klikken op een aandachtspunt

```
 ┌─────────────────────────────────────────────────────────────┐
 │ 00:15  Vreemdeling                              ▶ afspelen  │
 │ Ja.                                                         │
 │ Alleen gevonden bij een tweede, gevoeliger luisterronde.    │
 │ Luister terug.                                              │
 │ [ Tekst klopt ]  [ Corrigeren ]  [ Geen spraak ]  Vertalen  │
 │ ▸ Technische details                                        │
 └─────────────────────────────────────────────────────────────┘
```

Na "Tekst klopt" springt de teller naar het volgende aandachtspunt. Er komt geen extra dialoogvenster bij. De
bestaande waarschuwing bij Vaststellen blijft de enige, met de nieuwe tekst: "5 aandachtspunten zijn niet
beoordeeld. Vaststellen kan; in het verslag staat er 'controleer de audio' bij."

## 7. Impactanalyse

### 7.1 Alle plekken die nu op `text_batch`, `batch_confirmed` of het vinkje beslissen

| Plek | Nu | Straks |
|---|---|---|
| `app.js` regelweergave (`isBatchConfirmed`, `seg-batch`, `seg-confirmed`) | Vinkje = controle gehaald | Weg; het vinkje volgt uit `beoordeling` |
| `app.js` `isUnconfirmedLine`, `unconfirmedCount`, `gotoNextUnconfirmed` | Afleiding in JS | Weg; de teller komt uit `segment_status().aandachtspunt` (server) |
| `app.js` label "niet bevestigd" (`seg-unconfirmed-badge`) | Label per regel | Subtiele markering |
| `app.js` vertaalicoon alleen bij vinkje | Kwaliteit bepaalt of vertalen kan | In het detailvenster, op elk definitief segment behalve een markering |
| `app.js` `hasLiveContent` ("Spreekt…") | `!text_batch` = live | `state == "LIVE"` |
| `app.js` regeltekst `text_batch || text` | Toont batchtekst eerst | Toont alleen `text_final` (of de afgeleide `tekst`) |
| `app.js` knop "Tekst klopt" alleen zonder vinkje | Kwaliteit bepaalt de handeling | Op elk tekstsegment, in het detailvenster |
| `TriviasServer` bevestig-check (`seg.get("text_batch")`) | Weigert bij vinkje | Weigert alleen bij een al toegepaste handeling (bestaand) |
| `TriviasServer` rapport `batch_confirmed` | Verslagmarkering | `aandachtspunt` uit `segment_status()` |
| `TriviasServer` auditlog bij vaststellen `unconfirmed` | Telling uit `batch_confirmed` | `aandachtspunten_open`, `akkoord`, `gecorrigeerd` |
| `corrections.machine_text()` | `text_batch or text_final` | `text_final` |
| `corrections.build_manifest` `batch_confirmed` | Kwaliteitsvlag | `kwaliteit` (oordeel, reden, versie) + `beoordeling` per segment; manifestformaat 2 |
| `gehoorverslag.py` "[niet bevestigd -- controleer de audio]" | Uit `batch_confirmed` | "[controleer de audio]" alleen bij een open aandachtspunt |
| `tokens_alignment` live-hallucinatiefilter (`text_batch` = al gefilterd) | Aanwezigheid = gekeurd | `herkomst_tekst`/`kwaliteit.gevolg` |
| `audio_processor` batch-worker (3 plekken) | `text_batch = geaccepteerd of None` | `text_batch` = uitvoer; `kwaliteit` + `verwerking` erbij |
| `TriviasServer.rebuild_channel_transcript` | `text_batch = tekst of None` | Idem |

### 7.2 Per functionaliteit

| Functionaliteit | Gevolg |
|---|---|
| **Live-transcriptie** | Weergave voorlopig/afgerond ongewijzigd; geen vinkje meer. WS `segment_update` krijgt `verwerking` en `kwaliteit` (alleen toevoegen) |
| **Definitieve transcriptie en Ververs** | Schrijft `text_batch` (ruw), `text_final` (regel 3.3), `verwerking` en `kwaliteit`. Afkeuren gebeurt in dezelfde functie als nu, alleen de reden wordt bewaard. Tekst, tijden en segmentering blijven exact gelijk |
| **Terugluisteren en navigatie** | Eén teller, subtiele markering, acties in het detailvenster |
| **Correcties en akkoord** | Correctielaag blijft de enige bron. `bevestigd` wordt `akkoord`; akkoord kan op elk segment; `bij_beoordeling` erbij. Koppeling na Ververs op `text_final` |
| **Vertaling (NLLB, op verzoek)** | Beschikbaar op elk definitief segment behalve een markering, via het detailvenster. Vertaalt de effectieve tekst |
| **Vertaalvergelijking** | Krijgt de effectieve tekst, zonder markeringen. Een akkoord verandert de tekst niet en maakt een vergelijking dus niet verouderd; een correctie wel (bestaand gedrag) |
| **Vaststellen** | Mag met open aandachtspunten (zoals nu, alleen waarschuwen). Manifest legt per segment kwaliteit en beoordeling vast |
| **Manifest en integriteit** | Formaat 2. Verify controleert alleen de hash van het opgeslagen manifest en de audio, dus oude versies blijven verifieerbaar |
| **Auditlog** | Bestaande correctie- en vaststelgebeurtenissen; tellingen herzien |
| **Gehoorverslag en exports** | Effectieve tekst; "[controleer de audio]" alleen bij open aandachtspunten. Nooit `text_batch`, `kwaliteit` of signalen |
| **AI (vertaalvergelijking, latere modules)** | Krijgt alleen effectieve tekst. Of een open aandachtspunt als "onzeker" mee mag in de vraag aan het model, staat in §11 (later; verandert de promptversie) |
| **Benchmarks en metingen** | `tests/e2e` (scoring, nulmeting, stress, AMI) leest "geaccepteerd" uit `text_batch` → leest `kwaliteit.oordeel`. De leeswijze "bevestigd" heet voortaan "zonder aandachtspunt". `gehoorkamer` gebruikt zijn eigen uitvoer en verandert niet. De nulmeting blijft vergelijkbaar, omdat de beslisregel zelf niet verandert |
| **Verwijderen van een sessie** | `text_batch` met verworpen tekst en `kwaliteit` staan in het transcriptbestand, `runs.jsonl` heeft het voorvoegsel `session_<id>`: beide vallen onder `session_files.py`. De test op achtergebleven bestanden moet ze ook vinden |

### 7.3 Bestaande testsessies

Er zijn geen productiegehoren, dus geen migratie. Een sessie zonder `kwaliteit` heeft oordeel `onbekend`. Elke
regel wordt dan een aandachtspunt, en de sessie toont één melding: "Gemaakt met een oudere versie. Opnieuw Ververs
voor de aandachtspunten." Vastgestelde versies blijven bevroren en verifieerbaar.

## 8. Fasering

| Fase | Inhoud | MVP? |
|---|---|---|
| **1. Gegevens** | `verwerking` en `kwaliteit` in het segment (Ververs en incrementele batch); `text_batch` weer ruw; regel 3.3 voor `text_final`; `segment_status()` als enige afleiding; `machine_text()` naar `text_final`; manifest formaat 2; verslag en auditlog via `segment_status()`; `kind: akkoord` met `bij_beoordeling`; live-filter en e2e-scoring omgezet | **Ja** |
| **2. Scherm** | Vinkje alleen menselijk; subtiele markering; één teller ‹ ›; acties en uitleg in het detailvenster; iconen per regel weg; "Spreekt…" op `state` | **Ja** |
| **3. Herleidbaarheid** | `runs.jsonl` met `run_id` per segment (kwaliteitsmodel §3.6); per kanaal `niet_uitgeschreven` en anti-lekstatus; manifest verwijst naar run | Later |
| **4. Verfijning** | Losse conflicten (zonder segment) als punt in de teller; AI krijgt het kenmerk "onzeker"; ADR-001-gatentabel bijwerken (kan al in fase 1) | Later |

Elke fase wordt afgerond met de bestaande e2e-suite. De MVP (fase 1 en 2) is één samenhangende wijziging: na fase 1
is het vinkje anders tijdelijk betekenisloos.

### 8.1 Risico's

| Risico | Gevolg | Maatregel |
|---|---|---|
| Een plek blijft `text_batch` als kwaliteitsvlag lezen | Verworpen tekst duikt op in scherm, verslag of AI | Een test die faalt zodra `text_batch` buiten de toegestane modules wordt gelezen (zoals `test_server_logging` dat voor spraak doet); de lijst in 7.1 als checklist |
| De Ververs-tekst verandert per ongeluk mee | De nulmeting is niet meer vergelijkbaar | Eis van fase 1: tekst, tijden en segmentering bit-gelijk aan de huidige code op de nulmetingsset |
| Akkoord en correctie raken los na Ververs | Een menselijke handeling verdwijnt | Bestaande conflictregels; nieuwe test: akkoord → Ververs met zelfde tekst → nog akkoord; met andere tekst → conflict |
| Te veel aandachtspunten | Werklast en ergernis | Dezelfde regels als nu bepalen het aantal (het huidige aantal "niet bevestigd"). De UI wordt niet strenger; de teller laat het werk zien |
| Oude manifesten | Verify faalt | Verify is formaat-onafhankelijk; test met een bestaand v1-manifest |

### 8.2 Regressietests

- Bestaand: `test_corrections`, `test_server_tijdlijn(_f3)`, `test_web_inline`, `test_browser_echt`,
  `test_gehoorverslag`, `test_server_logging`, `lifecycle_corrections` en `permissions_check` (e2e), de e2e-suite
  en de nulmeting.
- Nieuw:
  1. `segment_status()` over alle combinaties: verwerking × kwaliteit (incl. ontbrekend) × beoordeling;
  2. ontbrekende `kwaliteit` geeft nooit `geen_bijzonderheden`;
  3. `text_batch` met verworpen tekst komt niet in verslag, export, manifest-tekst of AI-invoer;
  4. leesbewaking van `text_batch`;
  5. Ververs-uitvoer bit-gelijk (tekst, tijden) voor en na;
  6. akkoord en correctie over Ververs heen;
  7. vaststellen met open aandachtspunten: manifest telt ze, verslag markeert ze;
  8. sessie verwijderen laat niets achter;
  9. UI (headless): geen vinkje zonder menselijke handeling, teller gelijk aan de server.

## 9. Wat kan vervallen

| Mechanisme | Waarom het weg kan |
|---|---|
| `isBatchConfirmed`, CSS `seg-batch`/`seg-final`-onderscheid na Stop, `seg-confirmed` met "Bevestigd door batch-pass" | Vervangen door het menselijke vinkje |
| `isUnconfirmedLine`, `unconfirmedCount`, `gotoNextUnconfirmed` in JS | De afleiding zit op de server |
| Label `seg-unconfirmed-badge` "niet bevestigd" | Vervangen door de subtiele markering |
| Tweede teller "correctie(s) met conflict" (`vaststellingConflicts`) | Opgenomen in de ene teller (het modaal voor losse conflicten blijft tot fase 4) |
| Iconen per regel (vertalen, bewerken, correctielabel) | Naar het detailvenster |
| `batch_confirmed` in manifest, rapport en auditlog | Vervangen door `kwaliteit` + `beoordeling` |
| `text_batch or text_final`-keuzes (`machine_text`, `app.js`) | `text_final` is de enige machinetekst |
| De regel "Tekst klopt alleen zonder vinkje" (UI en server) | Akkoord kan op elk segment |
| De term "bevestigd" voor de automatische controle | Er is nog maar één betekenis: menselijk akkoord |
| `meta.json → refresh.models` als enige herkomst (fase 3) | Vervangen door `runs.jsonl`; `meta` houdt alleen de status |

## 10. Wat bewust niet

- Geen betrouwbaarheidspercentage, geen niveaus (laag/midden/hoog), geen kleuren per niveau.
- Geen verplichte beoordeling per regel; Vaststellen blijft mogelijk met open aandachtspunten.
- Geen nieuwe regels voor de automatische controle: alleen opslaan wat nu weggegooid wordt.
- Geen apart kwaliteitsbestand en geen kopie van menselijke handelingen in het segment.
- Geen woordkansen per woord in het transcript (kwaliteitsmodel §3.4).

## 11. Later

- AI-invoer met het kenmerk "onzeker" bij open aandachtspunten. Dat verandert de promptversie en vraagt een eigen
  meting van de vertaalvergelijking.
- Live-aandachtspunten tijdens het gehoor (bewust niet in de MVP: live is situationeel).
- Verslagbijlage met het aantal beluisterde segmenten per kanaal.

## 12. Keuzes voor jou

| # | Vraag | Mijn advies |
|---|---|---|
| 1 | Aandacht-tekst die mogelijk echte spraak is (tweede luisterronde, los fragment, onzeker) blijft staan met een aandachtspunt, en alleen bekende verzinsels worden een markering (3.3)? | Ja. Weglaten kost echte korte antwoorden |
| 2 | Vinkje ook na een correctie, met het onderscheid in het detailvenster? Of correcties zichtbaar anders? | Vinkje voor beide; correctie blijft herleidbaar in detailvenster en verslagbijlage |
| 3 | Is de runhistorie (fase 3) MVP? | Nee: MVP legt `run_id` al vast; de historie volgt direct daarna |
| 4 | Vertalen en corrigeren alleen nog via het detailvenster? | Ja: geen iconen per regel |
