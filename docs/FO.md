# Trivias STT – Audio-First Evidence Platform
## Functioneel Ontwerp

---

## 1. Doel van dit document

Dit document legt het **vaste ontwerp- en denkraam** vast voor het Trivias-STT-platform, zodat discussies over live vs batch, transcriptie als bron, en complexiteit **niet telkens opnieuw gevoerd hoeven te worden**.

Het document beschrijft:
- het **waarom** (product & markt)
- het **wat** (scope & capabilities)
- het **hoe** (architectuur & ontwerpprincipes)
- het **wat niet** (bewuste afbakening)

Dit is een **levend ontwerpdocument**, bedoeld voor productbeslissingen, uitleg aan stakeholders/klanten, en consistentie bij doorontwikkeling.

---

## 2. Productvisie (niet-onderhandelbaar)

### 2.1 Kernvisie

Trivias STT is **geen transcriptietool**.

Trivias STT is een:

> **On-prem, evidence-first analyseplatform voor gehoor- en verhoorsituaties**

waarbij:
- **audio** de primaire waarheid is
- **tekst** een afgeleide interpretatielaag is
- **bewijsbaarheid** (tijd + audio) altijd behouden blijft

### 2.2 Doelklanten

Organisaties die:
- formele gesprekken voeren (gehoren, verhoren, interviews)
- met tolken werken
- juridisch moeten kunnen verantwoorden **wat, wanneer, door wie** is gezegd
- **niet naar de cloud mogen**

Voorbeelden: migratie- en asieldiensten, politie/opsporing, rechtspraak, toezichthouders.

---

## 3. Fundamentele ontwerpprincipes

**Principe 1 — Audio is de grondstof**
- De opname zelf is het bewijs
- Transcriptie is metadata over audio
- Geen enkele analyse mag bestaan zonder verwijzing naar audio + tijd

**Principe 2 — Tijdlijn boven tekst**
- Alles is tijd-gebaseerd
- Segmenten/events zijn de ruggengraat
- Tekst kan veranderen; tijd + audio niet

**Principe 3 — Transcriptie is interpretatie, geen waarheid**
- Live transcriptie = snelle, optimistische interpretatie
- Batch transcriptie = langzamere, conservatievere interpretatie
- Beide zijn feilbaar

**Principe 4 — Evidence-first explainability**
- Elke bevinding moet herleidbaar zijn naar: `event_id`, `start/end timestamp`, `audiofragment`

---

## 4. Datamodel (conceptueel)

### 4.1 SpeechEvent (kernentiteit)

Een SpeechEvent vertegenwoordigt een uitspraak in de tijd.

| Veld | Beschrijving |
|------|-------------|
| `event_id` | Stabiel, deterministisch ID |
| `start_ms / end_ms` | Tijdsgrenzen in milliseconden |
| `speaker_id` | Uit diarization of kanaal-mapping |
| `speaker_role` | vreemdeling / tolk / medewerker / onbekend |
| `text_live` | Live decoder output |
| `text_batch` | Batch decoder output |
| `text_final` | Display tekst (batch indien geaccepteerd) |
| `audio_ref` | session.wav + byte offsets |

Afgeleide relaties: `translations`, `inconsistency_flags`, `legal_references`

### 4.2 Invariant

> **Geen SpeechEvent mag bestaan zonder audio-referentie.**

---

## 5. Live transcriptie (situational awareness)

- Streaming / lage latency
- Segmentatie via VAD
- Tekststatus: `LIVE → FINAL`
- **Niet juridisch definitief** — mag fouten bevatten
- Wordt **niet** gebruikt als eindbron voor analyse

---

## 6. Batch transcriptie (kwaliteitslaag)

- Batch windows van **±30 seconden**, gesloten op eerstvolgende stilte (VAD close)
- Hard cap: 45s
- Output geprojecteerd op bestaande SpeechEvents (geen nieuwe segmentstructuur)
- Batch mag kwaliteit verbeteren, maar: **mag geen bewijs verwijderen**, audio blijft leidend

### Parameters (aanbevolen defaults)
```
TARGET_WINDOW_MS = 30_000
MIN_WINDOW_MS    = 15_000
HARD_CAP_MS      = 45_000
CONTEXT_PAD_MS   = 600 (pre/post)
```

---

## 7. Diarization en rollen

### Beslisregel (hard vastgelegd)
```
If number_of_channels >= number_of_speakers → diarization disabled
```

- **Kanaal-gebaseerde toewijzing is het preferred path**: `channel_id → speaker_id → speaker_role`
- Diarization is een **fallback-mechanisme**, geen kernvereiste

---

## 8. Vreemdeling ↔ Tolk inconsistentie-analyse

Automatisch signaleren van: inhoudelijke afwijkingen, weglatingen, toevoegingen, betekenisverschuivingen.

Werkwijze: align op tijdlijn → normaliseer taal → vergelijk semantiek + harde feiten → flag inconsistenties.

Resultaat: **geen oordeel, maar signalen** — altijd met verwijzing naar audio.

---

## 9. Juridische AI-agent

- Koppelt uitspraken aan relevante wetgeving
- Redeneert **alleen** op basis van citeerbare SpeechEvents
- RAG tegen on-prem wetgeving
- Output: relevante wetten + motivatie + verwijzing naar events + audio
- **Geen claims zonder bewijs**

---

## 10. On-prem only (productkeuze)

Geen afhankelijkheid van cloud-SaaS. Gebruik van on-prem modellen en infrastructuur. Modulaire architectuur.

> Dit is geen beperking, maar een **concurrentievoordeel**.

---

## 11. Wat Trivias STT expliciet níet is

- Geen generieke transcriptie-app
- Geen SaaS meeting-tool
- Geen black-box AI
- Geen juridisch beslissingssysteem

> Het systeem **ondersteunt** besluitvorming, het **vervangt** die niet.

---

## 12. Samenvattende ontwerpregels (checklist)

- [ ] Audio is altijd leidend
- [ ] Alles is tijd-gebaseerd
- [ ] Transcriptie is vervangbaar
- [ ] Segmentstructuur is stabiel
- [ ] Batch corrigeert, herschrijft niet blind
- [ ] Analyse is citeerbaar
- [ ] On-prem is verplicht

---

## 13. Technisch ontwerp – Batch transcriptie (Window + Projectie)

### 13.4 Invarianten (niet-onderhandelbaar)

- Audio blijft leidend: batch wijzigt **nooit** audio of timing
- Segmentstructuur is stabiel: batch creëert **geen** nieuwe events in V1
- Batch wijzigt alleen: `text_batch`, optioneel `text_final`
- Elk batch-resultaat is traceerbaar: `batch_job_id`, model/config fingerprint, window start/end

### 13.5 Window-closure regels

Een window sluit wanneer:
1. `(now_ms - w_start_ms) >= TARGET_WINDOW_MS`
2. én een silence-close optreedt (VAD close / segment FINAL event)

Uitzonderingen:
- Geen stilte en `>= HARD_CAP_MS` → force close
- Stilte te vroeg (`< MIN_WINDOW_MS`) → window nog niet sluiten

### 13.6.5 Acceptatie naar text_final

Batch wordt als "verdacht" beschouwd (→ `text_final` blijft live) als:
- `batch token count < 0.8 * live token count`
- of batch empty terwijl live non-empty

### 13.7 WS contract: segment_update

```json
{
  "type": "segment_update",
  "session_id": "...",
  "event_id": "...",
  "start_ms": 1820,
  "end_ms": 4740,
  "text_batch": "...",
  "text_final": "...",
  "batch_job_id": "...",
  "verwerking": {"stap": "batch", "herkomst_tekst": "batch", "batch_job": "..."},
  "kwaliteit": {"regels_versie": "kwaliteit-1", "oordeel": "aandacht", "reden": "onzekere_herkenning", "...": "..."}
}
```

UI gedrag: vervang tekst in bestaand UI-blok (zelfde event_id), geen nieuwe blokken, geen scroll jump.
`text_batch` is sinds 2026-12-22 de werkelijke batchuitvoer (ook afgekeurd); de UI toont alleen
`text_final` (zie §13.8).

### 13.8 Verwerking, technische kwaliteit en menselijke beoordeling (sinds 2026-12-22)

Drie gescheiden dingen; ontwerp in `docs/reviews/2026-12-22-voorstel-scheiding-verwerking-kwaliteit-beoordeling.md`,
afleiding centraal in `whisperlivekit/segment_status.py`.

- **Verwerking** (stap en herkomst van de tekst) en **technische kwaliteit** (automatisch oordeel,
  redencode, versie van de regels) staan op het segment. Een ontbrekend oordeel is *onbekend*, nooit
  "in orde".
- **Menselijke beoordeling** (Tekst klopt / Corrigeren / Geen spraak) staat alleen in de
  correctielaag en overleeft Ververs. Een menselijke handeling overschrijft nooit de technische
  bevinding.
- **Live:** alleen voorlopig/afgerond is zichtbaar; geen vinkjes, geen kwaliteitsindicatoren.
- **Na het gehoor (definitief transcript):** gewone tekst. Open aandachtspunten krijgen een dunne,
  gedempte amberlijn in de marge; één teller met vorige/volgende. Geen achtergrondkleuren, geen
  niveaus, geen scores of percentages. Een klein grijs ✓ verschijnt **alleen** na een menselijke
  handeling (akkoord of correctie); openen of beluisteren geeft geen ✓.
- **Detailvenster** (onder de regel): Afspelen (alleen deze spreker), Tekst klopt, Corrigeren, Geen
  spraak, Vertalen, en ingeklapt Technische details. Uitleg is functioneel ("Mogelijk onduidelijke
  spraak. Controleer de opname."). Via de teller geopend: na afhandelen door naar het volgende punt;
  handmatig geopend: op de regel blijven.
- **Iconen** vertalen/corrigeren verschijnen bij aanwijzen of toetsenbordfocus op een vaste plek
  rechts. Vertalen kan bij elke daarvoor in aanmerking komende definitieve regel, los van het
  kwaliteitsoordeel (kanaalrestrictie blijft).
- **Verslag:** "[controleer de audio]" alleen bij een open aandachtspunt; "[gecorrigeerd]" bij een
  correctie; een akkoord geeft geen markering (wel in de correctiebijlage). Het voorblad noemt apart
  hoeveel passages zijn beluisterd: **vaststellen betekent niet dat elke passage is beluisterd**.
- **AI** (vertaalvergelijking en latere modules) krijgt per segment de effectieve tekst plus een van
  vijf kenmerken (ongemarkeerd, technisch onzeker, onbekend, menselijk bevestigd, menselijk
  gecorrigeerd). Onzekere tekst is herkenbaar en wordt nooit weggelaten of gladgestreken; een
  signalering die op onzekere tekst steunt, zegt dat zelf. Nooit ruwe of afgekeurde tekst.
- **Spraak zonder tekst** (sinds 2026-12-22, alleen definitief transcript): waar spraak is gevonden
  maar geen bruikbare tekst herkend, staat een regel "[geen betrouwbare tekst]" als gewoon
  aandachtspunt ("Hier is mogelijk spraak gehoord, maar geen tekst herkend. Controleer de opname."),
  terug te luisteren via Afspelen. Ververs voegt nabije tweede-luisterstukken samen tot één venster en
  controleert daarna elk stuk afzonderlijk, zodat niets stil verdwijnt; live en het incrementele
  transcript veranderen niet. Rapporten: `docs/reviews/2026-12-22-rca-*.md`.
- **Benchmarks** spreken van "automatisch geaccepteerd", nooit van "bevestigd": dat woord is
  voorbehouden aan een menselijke handeling.

### 13.9 Contextcontrole (optioneel, sinds 2026-12-22)

Een taalmodel leest het definitieve transcript per beurt met drie beurten ervoor en erna van dezelfde
spreker en wijst plekken aan waar mogelijk iets anders is gezegd dan er staat. Ontwerp:
`docs/reviews/2026-12-22-voorstel-contextcontrole.md`; bouwverslag fase 1 en 2:
`docs/reviews/2026-12-22-contextcontrole-fase1-2.md`.

- **Ontlast, verplicht niets.** Start vanzelf na Stop en na handmatig Ververs, op de achtergrond. Niemand
  hoeft te wachten, iets te beoordelen, te beluisteren of af te handelen; Vaststellen kan met open
  contextpunten. Opname en live-transcriptie gaan voor.
- **Geen extra scherm.** Een open contextvoorstel is een gewoon aandachtspunt (dezelfde amberlijn, dezelfde
  teller, hetzelfde detailvenster). Is een regel zowel technisch als contextueel twijfelachtig, dan is het
  één punt met beide uitleggen. Geen iconen of labels per regel, geen scores of percentages.
- **Detailvenster:** "Mogelijke herkenningsfout" (of "Mogelijke fout in naam of plaats") met *Herkend* en
  *Voorstel*, knoppen Overnemen, Negeren, Zelf corrigeren. **Kritieke passages** (ontkenning, persoon,
  getal of datum, woordvorm, of een taal waarvan de woordlijsten nog niet door een moedertaalspreker zijn
  gecontroleerd: Arabisch, Perzisch) heten "Controleer deze passage", tonen het alternatief als
  *Mogelijk gezegd* en hebben géén knop Overnemen. Zelf corrigeren opent het correctieveld met de huidige
  tekst. Technische herkomst (model, revisie, promptversie, run, contextbeurten) ingeklapt.
- **Beslissingen** staan alleen in de correctielaag. Overnemen = een gewone correctie met verwijzing naar
  het voorstel; Negeren sluit alleen het contextpunt en is geen akkoord (een technisch aandachtspunt blijft
  open, geen ✓). Een voorstel vervalt alleen door iets op de regel zelf (andere herkende tekst,
  taal, indeling of een menselijke beslissing); de server weigert een vervallen voorstel.
- **Voorstellen blijven staan** (sinds 2026-12-25, modus advies) als de medewerker een andere regel verbetert, en
  ook een tweede voorstel op dezelfde regel zolang dat stuk tekst er nog staat (✓ pas als alles is afgehandeld).
  Een nieuwe analyse start alleen na Ververs, niet na een correctie. In modus automatisch blijft een
  veranderde context wel gelden als reden om te vervallen en opnieuw te analyseren.
- **Elders:** open voorstellen komen nooit als tekst in verslag, vertaling, vertaalvergelijking of AI; een
  open contextpunt geeft "[controleer de audio]" in het verslag. Een correctie na het maken van het verslag
  maakt het verslag verouderd.
- **Externe verwerking** staat standaard uit en kan alleen per klantomgeving worden toegestaan; nooit een
  automatische terugval naar een externe provider.
- **Voortgang** (sinds 2026-12-25): één regel direct boven het transcript, die bij scrollen in beeld blijft:
  bezig (met draaiend teken, "x van y stukken klaar", aantal voorstellen en een grove schatting van de
  resterende tijd), gepauzeerd tijdens opname of Ververs, klaar, of niet
  gelukt met reden. De schatting verschijnt pas na drie beantwoorde vragen.
- **Voorstellen verschijnen zodra een stuk klaar is**, niet pas aan het eind. Het scherm wordt niet
  bijgewerkt terwijl de medewerker typt, een fragment beluistert of tekst selecteert.
- **Drie modi** (per klantomgeving): *uit*, *advies* (standaard, zoals hierboven) en *automatisch*. Welke
  modus gold, staat per analyse vast; een latere instelling verandert een eerdere analyse niet.
- **Automatisch** (sinds 2026-12-23; alleen in een testomgeving tot validatie en akkoord, ADR-003): elk
  actueel, geldig gekoppeld voorstel met vervangende tekst wordt toegepast, ook bij namen, woordvormen,
  personen, getallen en ontkenningen. Geen bevestiging nodig. De lijst toont gewoon de aangepaste tekst,
  zonder icoon; de voortgangsregel zegt "N regels automatisch aangepast". Het detailvenster toont
  "Automatisch aangepast op basis van de context" met *Herkend* en *Aangepast* en de knop
  **Terugdraaien** (daarna "Automatische aanpassing teruggedraaid · Opnieuw toepassen"). Een kritieke
  aanpassing blijft een aandachtspunt met "Luister deze passage terug". Een menselijke correctie gaat
  altijd voor; machinetekst en audio blijven ongewijzigd. Verslag: aangepaste tekst plus een bijlage
  met elke automatische aanpassing (herkend → aangepast). Verandert een open regel doordat de analyse
  klaar is, dan zegt het detailvenster "Deze regel is intussen aangepast".
- **Praktijkrapport** (`/context/rapport`): wat medewerkers deden (niet beoordeeld, teruggedraaid,
  akkoord, gecorrigeerd) los van wat zij als juist of onjuist beoordeelden. Niet terugdraaien telt nooit
  als juist; de eindbeoordeling volgt ADR-003 tegen de audio.

---

## 14. Slot

> Complexiteit in dit platform is geen gevolg van over-engineering, maar van juridische eisen, bewijsbaarheid en productverkoopbaarheid.
>
> **Afwijken van deze principes betekent een ander product bouwen.**
