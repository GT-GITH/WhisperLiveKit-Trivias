# Automatische contextcorrectie: implementatieverslag (2026-12-23)

Branch `feature/status-scheiding`. Opdracht: de oorspronkelijke contextstrategie als instelbare automatische
correctielaag, zonder extra modelvragen, klankmodellen, gelijkeniscriteria of uitsluitingsregels (akkoord
gebruiker 22-12-2026). Kwaliteitscriterium: ADR-003 (netto verbetering tegenover de audio). Geen GPU-pod
gestart, geen extern model aangeroepen; alle tests met het nep-taalmodel.

## 1. Wat er gebouwd is

| Onderdeel | Waar |
|---|---|
| Drie modi `uit` / `advies` (standaard) / `automatisch`, per run vastgelegd (`modus`, `auto_versie: auto-1`) | `contextcontrole.py`, `parse_args.py` (`--context-modus`), `TriviasServer._context_configureer` |
| Toepassen: alle actuele, geldig gekoppelde voorstellen met vervangende tekst, ook namen, woordvormen, personen, getallen, ontkenningen; overlappende: van links naar rechts, overlap overgeslagen | `contextcontrole._automatisch_toepassen`, `annoteer` |
| Tekstvolgorde mens > automatisch > machine; model ziet nooit automatische tekst | `segment_status.effective_text`, `tekst_zonder_context` |
| Kritieke automatische wijziging blijft aandachtspunt, zonder verplichte bevestiging | `segment_status.segment_status` |
| Terugdraaien (menselijk besluit, 409 bij verouderde weergave) + ongedaan maken | `POST /sessions/{id}/context/{vid}/terugdraaien`, correctielaag |
| Praktijkrapport: gedrag los van beoordeelde kwaliteit | `contextcontrole.praktijkrapport`, `GET /sessions/{id}/context/rapport` |
| Verslag: aangepaste tekst, voorbladregel, bijlage herkend → aangepast; verslag verouderd na een automatische run | `gehoorverslag.py`, verslagbouwer + `_verslag_verouderd` |
| Vertaalvergelijking: `⟦herkend: …⟧` na een aangepast stuk + uitlegregel alleen als die voorkomt | `tolkcontrole.py` (`CONTEXT_UITLEG`, nieuwe `PROMPT_VERSIE`) |
| AI-invoer: zesde kenmerk `contextueel_aangepast` + `herkend` | `segment_status.ai_invoer` |
| Vaststellen: `context_auto` per segment en modus per run in het manifest; vastgestelde versie leest alleen het bevroren deel | `corrections.build_manifest`, `_manifest_context` |
| UI: lijst toont de aangepaste tekst zonder icoon; stille teller "N regels automatisch aangepast"; detailvenster herkend/aangepast + Terugdraaien; "Opnieuw toepassen"; "Deze regel is intussen aangepast" | `app.js` (`contextAutoHtml`, `getoondeTekst`), `style.css` |
| Testomgeving aanzetten | `scripts/init.sh`: `CONTEXT_LLM_URL` + `CONTEXT_MODUS`, of `echo automatisch > /workspace/.trivias_context_modus` |

De machinetekst (`text_final`, `text_batch`) en de WAV's worden nooit aangeraakt. De aangepaste tekst wordt
bij elke GET opnieuw afgeleid uit het append-only contextbestand en de correctielaag.

## 2. Keuzes die ik zelfstandig heb gemaakt (de veiligste optie)

1. **Modus per run, niet per omgeving.** Een instelling omzetten verandert eerdere analyses niet. Wie na een
   wijziging de nieuwe modus wil, doet Ververs (of de volgende Stop).
2. **Terugdraaien geldt voor de hele regel.** Na terugdraaien wordt op die regel niets meer automatisch
   aangepast, ook niet bij een latere run. Opnieuw toepassen kan via "Opnieuw toepassen".
3. **Akkoord op een automatisch aangepaste regel** legt de aangepaste tekst vast als menselijke beslissing
   (zoals "Tekst klopt" bij elke andere regel).
4. **Overlappende voorstellen:** het eerste van links wordt toegepast, het overlappende niet. Dat blijft
   zichtbaar als gewoon open voorstel. Geen nieuwe regel, alleen een technische noodzaak.
5. **Arabisch en Perzisch:** voorstellen zijn daar altijd kritiek (woordlijsten nog niet gecontroleerd). Ze
   worden in modus automatisch toegepast zoals gevraagd, maar blijven aandachtspunt.
6. **Notatieverschillen, signaleringen en niet te plaatsen opmerkingen** worden nooit toegepast. Ze hebben
   geen vervangende tekst of zijn niet geldig gekoppeld; dit was al zo in fase 1+2.
7. **Praktijkrapport:** "niet teruggedraaid" en "niet beoordeeld" tellen nooit als juist. "Onjuist" en
   "deels" zijn het oordeel van de medewerker, geen meting tegen de audio.
8. **Vertaalvergelijking:** de uitlegregel komt alleen in de vraag als er aangepaste tekst in staat. Zonder
   automatische tekst is de vraag dus ongewijzigd, maar de promptversie-hash is wel nieuw. Gevolg: eerdere
   vergelijkingen worden niet als verouderd gemarkeerd, want de bronhash staat los van de promptversie.

## 3. Tests

- `tests/test_contextcontrole.py`: 20 tests geslaagd. Zes nieuw: alles toepassen, advies ongewijzigd en
  modus per run, model ziet geen automatische tekst, terugdraaien/mens wint/ongedaan maken, overlap,
  praktijkrapport.
- `tests/test_server_contextcontrole.py`: 15 tests geslaagd. Drie nieuw:
  - modusconfiguratie;
  - automatisch na Stop en na handmatig Ververs: audio ongewijzigd, machinetekst ongewijzigd, kritiek blijft
    aandachtspunt, vertaalvergelijking met `⟦herkend⟧`, verslagbijlage;
  - terugdraaien (409/200/ongedaan), akkoord en correctie gaan voor, praktijkrapport, vaststellen bevroren
    na modus- en runwijziging, verify ok.
- Volledige regressie: alle `tests/test_*.py` geslaagd behalve `test_dekking_samenvoegen.py` en
  `test_live_clock.py`. Die twee vragen torch en falen lokaal ook zonder deze wijziging; ze draaien op de pod.
  Verder geslaagd: `node tests/test_tijdlijn_browser.js` en `tests/test_browser_echt.py` (headless Chrome + Edge).
- Browser, handmatig met `python tests/browser_context_server.py 8767 0.3 automatisch`: teller, detailvenster,
  Terugdraaien (teller 4 → 3, tekst terug, aandachtspunt dicht), Opnieuw toepassen. Geen consolefouten.
  Schermafbeeldingen in `2026-12-23-automatische-contextcorrectie/` (fictief gehoor, stille WAV's).

## 4. Niet gedaan

- Geen meting met echte spraak of een echt taalmodel. De nauwkeurigheid van automatisch toepassen is dus
  onbekend; de demo laat alleen de werking zien.
- Productie: advies blijft standaard. Automatisch alleen na validatie en akkoord (ADR-003).
