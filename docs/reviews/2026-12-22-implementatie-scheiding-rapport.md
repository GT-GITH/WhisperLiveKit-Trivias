# Implementatierapport – scheiding verwerkingsstatus, technische kwaliteit en menselijke beoordeling

Datum: 22-12-2026 · Branch: `feature/status-scheiding` · Ontwerp: `2026-12-22-voorstel-scheiding-verwerking-kwaliteit-beoordeling.md` (0bdd13e)
Omvang: fase 1 + fase 2 als één MVP, plus het fase-4-deel "technische onzekerheid doorgeven aan AI".
Niet gedaan: fase 3 (runhistorie) en de overige fase-4-verfijningen.

## 1. Wat er is gewijzigd

**Eén afleiding.** `whisperlivekit/segment_status.py` (puur Python) leidt alles af wat scherm,
verslag, manifest, auditlog en AI gebruiken: aandachtspunt, vinkje, functionele uitleg, tellingen en
het AI-kenmerk. Er wordt niets afgeleids opgeslagen.

**Drie gescheiden gegevens.**

| | Waar | Door wie | Inhoud |
|---|---|---|---|
| Verwerking | segment (`verwerking`) | server | stap (live_voorlopig / live_afgerond / batch / ververs), herkomst van de tekst (live / batch / ververs / markering), `run_id`, `batch_job`, eventuele fout |
| Technische kwaliteit | segment (`kwaliteit`) | automatische controle | oordeel (geen_bijzonderheden / aandacht; ontbreekt = **onbekend**), redencode, `regels_versie` (kwaliteit-1), gevolg (tekst_gebruikt / tekst_vervangen), signalen |
| Menselijke beoordeling | correctielaag (`corrections.jsonl`) | medewerker | akkoord, correctie of geen spraak, met `bij_beoordeling` (het technische oordeel dat de medewerker voor zich had) |

**Tekstvelden.** `text_batch` is weer de werkelijke batchuitvoer, ook als die is afgekeurd of door
een markering vervangen. Die tekst staat alleen in het bestand, als bewijs. `text_final` is de enige
machinetekst die functioneel wordt gebruikt. Een statische test (`tests/test_segment_status.py`)
faalt zodra code buiten de schrijvers `text_batch` leest. Het `all`-transcript stuurt het veld niet
meer mee.

**Keuring ongewijzigd.** `gate_batch_sentence` en `evaluate_batch_segment` zijn niet aangeraakt. Hun
uitkomst wordt alleen vertaald naar vaste codes. Elke bestaande reden heeft een eigen code; de test
leest de redenen rechtstreeks uit de broncode.

**Correctielaag, manifest, verslag en audit.**
- Nieuwe soort `akkoord` ("beluisterd, tekst klopt"). Die wordt geweigerd op een markering en op een
  regel die al is beoordeeld.
- Manifest `trivias.vaststelling/2` legt per segment vast: verwerking, kwaliteit, reden, regels,
  `run_id`, beoordeling en aandachtspunt. Daarnaast tellingen: open aandachtspunten, akkoord,
  gecorrigeerd, technische aandacht en onbekend. Het auditlog krijgt dezelfde tellingen.
- Verslag:
  - "[controleer de audio]" alleen bij een open aandachtspunt;
  - "[gecorrigeerd]" bij een correctie;
  - een akkoord krijgt geen markering in de tekst, maar staat wel in de correctiebijlage als
    "[beluisterd, akkoord]".
- Het voorblad heeft een eigen regel "Door een medewerker beluisterd", met de zin: "Vaststellen
  betekent niet dat elke passage is beluisterd."

**AI (vertaalvergelijking).**
- `segment_status.ai_invoer()` levert per segment de effectieve tekst (inclusief correcties) en één
  van vijf kenmerken: technisch_ongemarkeerd, technisch_onzeker, kwaliteit_onbekend,
  menselijk_bevestigd, menselijk_gecorrigeerd. Het oorspronkelijke technische oordeel blijft
  ernaast staan.
- In de vraag aan het model:
  - staat onzekere tekst tussen ⟦ ⟧;
  - verschijnt een markering als ⟦onverstaanbaar⟧;
  - vraagt een extra alinea het model om zo'n stuk niet aan te vullen of te verbeteren.
- Niets wordt weggelaten.
- Of een melding op onzekere tekst steunt, bepalen wij zelf, niet het model. Dat staat in
  `transcriptie_onzeker`.
- Het scherm toont dan: "Mogelijk een verschil in de herkende tekst, niet in wat er gezegd is …
  Controleer eerst de opname."
- Geen scores. De provenance telt `onzekere_beurten`.

**UI.**

Live:
- ongewijzigd voorlopig (grijs) / afgerond;
- geen vinkjes en geen kwaliteitsindicatoren.

Na het gehoor:
- gewone tekst;
- één teller "N aandachtspunten ‹ ›";
- een dunne, gedempte amberlijn (3 px, inset, zonder verschuiving) bij open punten;
- een klein grijs ✓ alleen na akkoord of correctie;
- geen achtergrondkleuren en geen niveaus.

Iconen:
- vertalen en corrigeren verschijnen bij aanwijzen of toetsenbordfocus, op een vaste plek rechts;
- een klik op een icoon speelt de regel niet af.

Detailvenster, onder de regel (geen dialoog):
- uitleg, bijvoorbeeld "Mogelijk onduidelijke spraak. Controleer de opname.";
- Afspelen (alleen deze spreker), Tekst klopt, Corrigeren, Geen spraak, Vertalen;
- ingeklapt: Technische details.

Navigatie:
- geopend via ‹ ›: na afhandelen gaat het automatisch door naar het volgende punt;
- zelf geopend: het blijft op de regel staan;
- Enter opent, Esc sluit.

**Benchmarks en meetscripts.** Overal staat nu "automatisch geaccepteerd" / "technische aandacht" in
plaats van "vinkje" / "(on)bevestigd" (`scoring.technisch_geaccepteerd()`). Oude meetresultaten
blijven opnieuw te scoren. In `gehoorkamer/` blijft de uitvoersleutel `bevestigd`, omdat die
studies zijn afgesloten en hun beslisregels zijn bevroren; alleen de labels zijn aangepast.

**Docs.** ADR-001 (tabel bekende gaten: drie rijen gesloten of bijgewerkt), FO §13.7–13.8,
`docs/API.md`, CLAUDE.md.

## 2. Testresultaten

| Test | Uitkomst |
|---|---|
| Alle unit tests (`python tests/test_*.py`) | geslaagd, behalve `test_live_clock` (heeft torch nodig; faalde vóór deze wijziging al lokaal, draait op de pod) |
| Nieuw: `test_segment_status.py` (8) | alle combinaties kwaliteit × beoordeling × verwerkingsstap; ontbrekend = onbekend; elke keuringsreden gecodeerd; ruwe tekst nooit in status of AI-invoer; text_batch-leesbewaking |
| `test_corrections.py` (11, 3 nieuw) | machinetekst = text_final; akkoord laat het technische oordeel staan; manifest telt open punten en onbekend; correcties overleven Ververs met verschoven tijden; conflicten blijven zichtbaar (ook los) |
| `test_tolkcontrole.py` (14, 1 nieuw) | onzekere tekst herkenbaar en niet weggelaten; markering → ⟦onverstaanbaar⟧; ruwe tekst niet in de vraag; `transcriptie_onzeker` klopt; menselijk bevestigd/gecorrigeerd is niet onzeker |
| `test_gehoorverslag.py` (9, 1 nieuw) | markeringen in het verslag; voorblad scheidt beluisterd van vaststellen |
| `test_server_tijdlijn.py` | één `run_id` per Ververs voor alle kanalen |
| `test_benchmark.py` | Ververs van de server = laag L3 (tekst, tijd, automatische acceptatie), ook met verzinsel en lekmasker |
| `tests/e2e/test_scoring.py` (14) | geslaagd |
| Echte browsertest (`test_browser_echt.py`, headless Chrome + Edge, 44,1/48 kHz, echte AudioProcessor) | **5/5**; nieuw gecontroleerd: geen ✓ zonder mens, aandachtspunten alleen bij de keuring, teller = aantal lijnen, ‹ › opent het detailvenster, "Tekst klopt" geeft ✓ en gaat door naar het volgende punt |
| Toetsenbord (handmatig, ingebouwde browser) | focus toont iconen; Enter opent; Esc sluit en zet de focus terug |
| GPU-regressie Ververs (L4, 5 echte Turkse opnames) | zie §2.1 |
| E2E incrementeel + Ververs (pod) | zie §2.2 |

### 2.1 GPU-regressie: tekst, tijden en keuring identiek

**Opzet.**
- Dezelfde NVIDIA L4-pod als de nulmeting van 20-12.
- De vijf echte Turkse opnames uit `zonder_ref` (446 regels) gaan door de echte Ververs-route
  (`tests/e2e/nulmeting.py`): één keer met de oude code (0bdd13e), één keer met de nieuwe
  (f5017f9).
- De inhoudshash dekt start, eind, `text_final` en de automatische acceptatie per regel.

| Run | inhoud_sha256 | Rekentijd |
|---|---|---|
| 20-12 echt1 / echt2 (nulmeting) | `6d1101406a4f…f9000ec` | 214 s / 200 s |
| oud 0bdd13e (vandaag) | `6d1101406a4f…f9000ec` | 238 s |
| nieuw f5017f9 (vandaag) | `6d1101406a4f…f9000ec` | 212 s |

**Uitkomst.** De tekst, segmentatie, tijdstempels en kwaliteitsbeslissingen zijn identiek.

**Scheiding in de nieuwe uitvoer:**
- 370 regels geen_bijzonderheden en 76 aandacht. Redenen: 39 tweede_luisterronde, 32
  bekend_verzinsel, 5 los_fragment.
- Alle 32 markeringen hebben `text_final` = "[geen betrouwbare tekst]", de ruwe uitvoer in
  `text_batch`, `herkomst_tekst: markering` en `gevolg: tekst_vervangen`.
- Bij de 414 overige regels is ruw gelijk aan functioneel.
- `run_id` ontbreekt in deze uitvoer, omdat de meetscript Ververs zonder server aanroept. Via de
  server wordt hij meegegeven (`test_server_tijdlijn`).

**Kosten.** L4 à $0,69/uur.

### 2.2 E2E op de pod: echte server, incrementeel + Ververs

**Opzet.**
- `tests/e2e/run_e2e.py` met nl_basis, tolk_tr, muziek_tr en gehoor_tr_3kanaal (6 kanalen),
  gestreamd zoals de browser doet.
- Server gestart met `init.sh --start` op f5017f9.

**Uitkomst.**
- Geen fouten in de run.
- Live-achterstand mediaan 1,1–1,3 s.
- Definitief transcript klaar 2,5–10 s na Stop.

**Definitief transcript identiek.** Het transcript dat de echte server na Stop maakte, is voor alle
6 kanalen identiek aan de nulmeting van 20-12 met de oude code: dezelfde segmenten, begin, eind en
tekst.

**Opgeslagen segmenten.**
- Elk segment heeft `verwerking` en `kwaliteit`.
- Het definitieve transcript heeft per sessie één `run_id`.
- Markeringen bewaren de ruwe uitvoer in `text_batch`.

**De run meldt zeven "regressies" ten opzichte van de basislijn van 15-11. Geen daarvan komt van
deze wijziging.**
- De vier meldingen over Ververs zijn met de oude code van 20-12 exact gelijk:
  - muziek_tr: "Hoşçakalın." op 7710 ms, toen en nu niet automatisch geaccepteerd.
  - gehoor_tr_3kanaal: dezelfde tijden.
- De meldingen op het incrementele pad (nl_basis WER 0,044 → 0,079, ts_max 516 ms) gaan over live
  timing. Die verschilt per run en wordt door deze wijziging niet geraakt; de keuring is gelijk.
- De basislijn van november is dus verouderd. Ik heb hem niet overschreven, omdat dat een aparte
  keuze is.

## 3. Afwijkingen van het voorstel

1. **`vondst` vervalt.** `reden` en `redenen` dekken het; een apart veld voegde niets toe.
2. **Incrementeel pad.** Daar stond afgekeurde batchtekst al in `text_final`. "Tekst vervangen"
   komt op dat pad dus alleen voor als er geen zinnen zijn, en bij de live-terugval.
3. **Aandachtspunten alleen op het definitieve transcript (Ververs).** Een sessie zonder definitief
   transcript krijgt één melding "Nog geen definitief transcript" in plaats van regels die aandacht
   vragen.
4. **Geen akkoord op een markering.** "[geen betrouwbare tekst]" kan niet kloppen: corrigeren of
   "Geen spraak".
5. **Signalen** (logprob, compressie, geen-spraak) worden opgeslagen, maar nergens getoond, ook niet
   onder Technische details: geen scores in de UI.
6. **Een akkoord maakt een eerdere vertaalvergelijking niet verouderd.** De tekst verandert niet;
   een correctie maakt hem wel verouderd, zoals voorheen.
7. **Oude correctiesoort "bevestigd" wordt niet meer ondersteund.** Dat mocht volgens de opdracht:
   geen compatibiliteit met testsessies.
8. **Gevonden en meteen opgelost.**
   - Segment-id's (`refresh_<start_ms>`) zijn alleen per kanaal uniek. Het scherm zocht alleen op
     id, waardoor een handeling op de verkeerde regel terecht kon komen als twee sprekers op
     dezelfde milliseconde begonnen. Het scherm zoekt nu op id + kanaal; de server deed dat al.
   - De browsertest liet headless Edge-processen achter (199 stuks sinds 21-12), waardoor latere
     runs "browser niet bereikbaar" gaven. De test ruimt nu zijn eigen browserprofiel op.

## 4. Beperkingen

- **Runhistorie (fase 3)** is niet gebouwd. Wel liggen `run_id`, model, route, instellingen,
  anti-lekmodel en regelversie per run vast, en draagt elk segment zijn `run_id`.
- **De vertaalvergelijking met onzekerheid** is alleen met een nep-model getest. Op de pod staat
  geen taalmodel aan. De opbouw van de vraag en de verwerking van het antwoord zijn getest, het
  gedrag van een echt model niet.
- **Schermafdruk live-scherm.** Die komt van een proefserver met de fictieve demotekst, omdat
  live-ASR met echte spraak een GPU en inloggen op de pod vraagt. De terugluisterschermen tonen de
  echte UI en server met een fictieve testsessie waarin de statusvelden zijn gezet zoals Ververs ze
  schrijft. De echte Ververs-uitvoer is apart op de GPU gecontroleerd (§2.1).
- **De amberkleur** (#d9a648, 3 px) is niet met gebruikers getoetst.

## 5. Schermafdrukken

Map `docs/reviews/2026-12-22-schermafdrukken/`:

1. `1-live.jpg`: live transcriptie; afgerond gewoon, voorlopig grijs, geen ✓.
2. `2-definitief-in-rust.jpg`: definitief transcript in rust; teller, amberlijn (00:35), grijs ✓ na akkoord (00:32).
3. `3-hover.jpg`: aanwijzen; vertaal- en correctie-icoon rechts.
4. `4-open-aandachtspunt-via-teller.jpg`: open aandachtspunt geopend via ›.
5. `5-detailvenster-technische-details.jpg`: detailvenster met uitgeklapte technische details.
6. `6-akkoord-en-gecorrigeerd.jpg`: menselijk bevestigd (00:32) en gecorrigeerd (00:38) naast een open punt.
7. `7-detail-gecorrigeerd.jpg`: het onderscheid "Gecorrigeerd · door · wanneer" en Geschiedenis.
