# Implementatie: dekkingsstukken samenvoegen + beveiliging (Ververs) — 2026-12-22

Uitvoering van hoofdstuk 7 van `2026-12-22-rca-validatie-variant2.md`, na akkoord. Hiermee is het
verbetertraject zachte/afgewende spraak afgesloten; geen verdere onderzoeksvarianten.

## Wat is gebouwd

- **Alleen het definitieve transcript.** `rebuild_channel_transcript()` roept
  `transcribe_full(..., merge_coverage=True)` aan. Beide definitieve routes lopen daar doorheen:
  handmatig Ververs (`POST /sessions/{id}/refresh_transcript`, trigger `manual`) en de automatische
  verwerking na Stop (`_auto_refresh_after_stop`, trigger `auto_after_stop`), allebei via
  `_run_refresh` → `_run_refresh_inner`. Live (`audio_processor.py`) en de incrementele batch
  (`transcribe()`) roepen dit niet aan en zijn ongewijzigd. Dit wordt in de code bewaakt door
  `test_alleen_definitieve_verwerking_en_beide_routes` en is op de pod met beide triggers gemeten
  (zie onder).
- **Samenvoegen** (`chunked_vad.merged_coverage_clips`): elk tweede-luisterstuk wordt verlengd op
  energie in het spraakbereik (300–3400 Hz, vloer = 20e percentiel binnen ±30 s, actief ≥ vloer + 6 dB,
  max 3 s per kant, nooit over bestaande tekst), stukken < 2 s uit elkaar zonder tekst ertussen
  worden één decodeervenster.
- **Beveiliging** (`BatchFasterWhisperASR._guard_merged_coverage`): na het samengevoegde decoderen
  wordt elk oorspronkelijk stuk apart gecontroleerd. Niet afgedekt (≥ 0,1 s spraak zonder tekst, of
  ≥ 50 % van het stuk) → los decoderen zoals vroeger; tekst die er al staat (alle woorden binnen ±1 s)
  wordt niet dubbel toegevoegd. Nog steeds niets → aandachtspunt.
- **Kwaliteitsmodel** (`segment_status.py`, `REGELS_VERSIE = "kwaliteit-2"`): nieuwe redencode
  `spraak_zonder_tekst`, uitleg "Hier is mogelijk spraak gehoord, maar geen tekst herkend. Controleer
  de opname." Alle tekst uit de tweede luisterronde blijft `aandacht` (zoals voorheen).
- **Geen nieuwe visuele indicator.** Het aandachtspunt is een gewone regel met de bestaande markering
  `[geen betrouwbare tekst]` (`herkomst_tekst: markering`, `text_batch: ""`). Daardoor werken
  teller, amberlijn, detailvenster, Afspelen, Geen spraak, Corrigeren, verslag ("[controleer de
  audio]"), AI-invoer (onzeker) en de e2e-scoring zonder wijziging.
  *Afwijking van het rapport:* daar stond als werktitel "[mogelijk onverstaanbare spraak]"; ik heb de
  bestaande markering hergebruikt zodat er geen tweede markeringstekst in UI, verslag en AI bestaat.
  Het onderscheid zit in de redencode en de uitleg.
- **Herkomst per kanaal:** `meta.json` → `refresh.models.<kanaal>.coverage` = versie
  (`dekking-samen-1`), alle instellingen en tellers (`dekkingsstukken`, `samengevoegde_clips`,
  `na_samenvoegen_onbedekt`, `apart_tekst`, `apart_dubbel`, `aandachtspunten`).
- **WAV, tijdlijn en geaccepteerde regels** worden niet aangeraakt: alleen de kopie in het geheugen
  gaat naar het model; regels die al automatisch geaccepteerd werden blijven identiek (gemeten).

## Tests (pod 9o1wj5ll7xt1us, L4)

| test | uitkomst |
|---|---|
| `tests/test_dekking_samenvoegen.py` (11, incl. routecontrole) | 11/11 |
| `tests/test_segment_status.py`, `tests/test_corrections.py` | 8/8, 11/11 |
| `tests/e2e/regressie_zachte_spraak.py` — eigen opname f880180d | OK: 193,7–206,0 s volledig onder 4 aandacht-regels ("live transcriptie aan het testen", "en ga al heel stroberig", "kijk je mee", "nog eens") |
| idem — Perzisch "nee" (schoon/kort_fa, 4,37–4,50 s) | OK: regel 3,93–4,65 s, aandacht |
| Handmatig Ververs via de echte server op f880180d | trigger `manual`, 34 s; coverage-herkomst aanwezig; geaccepteerde regels 44 → 44, 0 verschillen; WAV en tijdlijn sha256 gelijk |
| Echte browser (UI van deze branch, sessie f880180d) | detailvenster speelt `start−250 … end+250 ms`; de vier vensters sluiten aaneen over 193,52–206,18 s; geleverd fragment byte-gelijk aan de WAV |
| e2e-suite (echte server, automatisch na Stop) | zie "E2E" hieronder |

De regressietest leest de WAV uit de map buiten Git
(`tests/e2e/scenarios/eigen_zachte_spraak_f880180d/`) en controleert de sha256; in Git staan alleen
script, hash en verwachtingen.

## Turks "Evet" (live_tr_youtube, 9,5 s)

Zonder samenvoegen: "Evet." 8,29–8,75 en 9,53–10,03 s (beide aandacht). Met samenvoegen: "Evet."
8,29–8,75 en een aandachtspunt 10,19–11,99 s; het tweede "Evet." staat er niet meer als tekst.
Gemeten op de opname: spraakkans boven 0,35 alleen in twee korte flitsen (8,74 en 9,98 s, elk
~0,03 s), niveau rond 9,3 en 9,8–9,9 s ca. −35 dB tegen −45 dB eromheen; de spraakbereik-energie
wordt pas vanaf 10,05 s actief. Het detailvenster van het aandachtspunt speelt 9,94–12,24 s af, dus
het stuk 9,80–9,94 s valt erbuiten. Of daar echt "Evet" klinkt of dat het model het eerder verzon
(het staat ook al bij 8,29 s, en een herhaald "Evet." in een tweede luisterronde is een bekend
verzinselpatroon) is uit de signalen niet te beslissen. Het fragment (8,0–11,5 s) is aan de
gebruiker voorgelegd; staat lokaal buiten Git in `…/eigen_zachte_spraak_f880180d/evet/`.

**Uitkomst na beluisteren door de gebruiker:** op 9,3–10,0 s is alleen harde muziek te horen, geen
"Evet". Het tweede "Evet." in de oude uitvoer was dus een verzinsel van de tweede luisterronde; dat
het nu ontbreekt is een verbetering, geen verlies. Er valt geen spraak buiten een terugluisterbaar
fragment.

## E2E

Echte server op de pod, realtime, 12 scenario's (de Turkse gehoren, tolk tr/ar/fa, nl, muziek,
live YouTube), met de automatische verwerking na Stop. De eerste poging viel na 20 min weg doordat
ik de server met een tijdslimiet had gestart (afgesloten om 17:57:48, geen fout in de code); de
overige scenario's zijn daarna opnieuw gedraaid (rapporten `tests/e2e/results/20261222-174045` en
`…-181140` op de pod).

- Elk scenario kreeg na Stop automatisch zijn definitieve transcript (`trigger: auto_after_stop`,
  nergens de noodgreep "handmatig uitgevoerd"); alle 17 kanalen hebben `coverage` met versie
  `dekking-samen-1` in de herkomst. Daarmee is ook de automatische route met dezelfde logica
  aangetoond.
- Definitief transcript: **0 gemiste uitingen** in alle scenario's. live_tr_youtube: incrementeel 1/60
  gemist ("Kız Kulesi"), definitief 0/60 (teruggevonden als aandacht).
- Ten opzichte van de (oudere) basislijn: in muziek_tr staat in de muziek een verzonnen
  "Hoşçakalın." op 7,7 s, in het incrementele én het definitieve transcript; in het definitieve als
  aandachtspunt (tweede luisterronde), niet automatisch geaccepteerd. De overige gemelde
  basislijnverschillen zitten in het ongewijzigde incrementele pad of in tijdstempels (ts_max
  gehoor_tr_3kanaal) en hangen niet met deze wijziging samen.
- live_tr_youtube definitief: 3 aandachtsregels zonder referentie ("Evet." 8,3 s, "Aynen." 294,8 s,
  "Peki." 296,1 s), alle aandacht; het eerdere tweede "Evet." (muziek) is weg.

## Resterende beperkingen

- Een spraakflits die korter is dan 0,1 s spraak en buiten bestaande tekst valt, wordt door de
  beveiliging bewust niet als "niet afgedekt" gezien (drempel uit de validatie).
- Het aandachtspunt dekt het oorspronkelijke tweede-luisterstuk; het afspeelvenster voegt 250 ms toe.
  Spraak die net vóór het stuk begint, hoort men dan alleen via de gewone speler, niet via Afspelen
  in het detailvenster. In de gemeten gevallen kwam dit niet voor (het "Evet"-twijfelgeval bleek
  muziek).
- Bestaande sessies veranderen pas bij een nieuwe Ververs; hun oude transcript heeft `kwaliteit-1`
  en geen `coverage`-herkomst.
- Live en het incrementele transcript missen zachte spraak nog steeds op dezelfde manier; dat is
  bewust buiten dit traject gehouden.
