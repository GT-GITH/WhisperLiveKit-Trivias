# Contextcontrole fase 0: herberekening met de nieuwe criteria en indeling (2026-12-22)

Uitvoering van fase 0 uit `2026-12-22-voorstel-contextcontrole.md` (na akkoord). **Geen modelaanroepen, geen
pod, geen wijziging aan de applicatie.** De bestaande antwoorden van Claude Opus 5.5 (3 rondes) en Gemma 4 31B
4-bit met nadenken (3 rondes, L40S) op dezelfde 276 vragen, variant omgeving, zijn opnieuw geteld:
- wat de medewerker te zien krijgt, bepaalt nu de **deterministische indeling** in plaats van de handmatige
  categorie van toen;
- de begrippen zijn gescheiden zoals besloten.

Scripts: `tests/e2e/context_classificatie.py` (indeling + zelftest) en `tests/e2e/context_fase0.py` (telling).
Cijfers: `docs/reviews/nulmeting-2026-12-20/fase0-cijfers.json`. Telregels voor "juist" en "nieuwe fout" zijn
dezelfde als in `context_vergelijk.py`; de eerdere uitkomsten zijn eerst exact gereproduceerd.
Blinde set niet gebruikt.

## 1. Kort antwoord

- **De oorspronkelijke gelijkenisdrempel (≥ 0,8 verbergen) was fout**, zoals je vermoedde.
  - Per ronde zou die **16–18 inhoudelijk relevante voorstellen wegfilteren**: voorstellen die een ernstige
    afwijking herstellen of als betekenis/kritiek beoordeeld zijn.
  - Gemma zou dan nog maar 22–25 van de 41 ernstige afwijkingen signaleren, in plaats van 38–40.
- **De nieuwe indeling verbergt geen enkel inhoudelijk relevant voorstel** (0 in alle zes rondes). Ze verbergt
  alleen wat na normalisatie niets verandert (hoofdletters, leestekens, notatie van getallen).
- **De vier Turkse voorbeelden** worden alle vier getoond, als kritiek: korktum/korktun, sorum/sorun,
  gitmedim/gitmedin en geldim/geldin. Datzelfde geldt voor anlamadım/anladım.
  - Dat gebeurt met één generieke woordvormregel (zelfde stam, andere uitgang) en korte woordlijsten.
  - Er zijn geen uitzonderingen per taal nodig.
- **Elk onterecht voorstel dat een ontkenning, persoon of getal raakt, staat als kritiek** (zonder
  overnameknop). Dat gold in alle zes rondes.
  - De eerste versie van de regels miste "Anlamadım" → "Anladım" (ontkenning als tussenvoegsel).
  - Na één aanpassing (uitgang tot 5 tekens) is dat opgelost.
- **Gemma 31B signaleert 38–40 van de 41** ernstige afwijkingen. Daarmee blijven er theoretisch 1–3 onopgemerkt,
  bij perfecte afhandeling van elk punt; dat is geen gerealiseerde winst.
  - 27–30 zijn met de getoonde voorstellen potentieel herstelbaar; 16–18 daarvan met één klik.
  - Van de getoonde voorstellen zijn er 44–48 van 55–61 juist (Claude: 55–59 van 58–60).
- **Controlelast: 22–25 punten per 100 uitingen**, boven de criteriumgrens van 20. Het meeste daarvan is nuttig:
  - 38–40 punten gaan over een ernstige afwijking;
  - 11–12 over een kleinere afwijking met een juist voorstel;
  - bij Gemma zijn er 4–6 met alleen onjuiste voorstellen (≈ 2 per 100 uitingen).
- Een voorwaarde voor het meten van "extra last bovenop de technische aandachtspunten" ontbreekt in deze set.
  Op deze synthetische gehoren had in de nulmeting vrijwel geen uiting een technisch aandachtspunt (1 van 236).
  Bijna alle contextpunten zijn dus extra. Op echte opnames ligt dat anders; meten in fase 3.

## 2. De indeling (prototype)

`context_classificatie.py`, versie `context-classificatie-1`. Eerste regel die past:

| Categorie | Regel | Getoond |
|---|---|---|
| notatie | na normalisatie (nulmeting_score.tokens) verandert er niets | nee |
| kritiek | een gewijzigd woord bevat een cijfer; staat op een korte lijst ontkenning/ja-nee, voornaamwoord, datum/tijd (nl, tr; in het Turks ook met uitgang: yok-tu, var-dı); of is een **woordvorm** van hetzelfde woord (stam ≥ 3 tekens en ≥ de helft van het kortste woord, uitgang ≤ 5 tekens) | ja, zonder overnameknop |
| naam | een gewijzigd woord met hoofdletter (niet het eerste) of een afkorting | ja |
| betekenis | al het overige | ja |

Onderhoud: per taal ±20 woorden in drie lijsten; de woordvormregel en de cijferregel zijn taalonafhankelijk.
Ar/fa hebben nog geen lijst. Daar vallen ontkenningen die geen woordvorm zijn (een los woord) in
"betekenis": dat is een bekende beperking (§6).

Zelftest (13 gevallen, waaronder de vier voorbeelden, "boon/bang", "Ismeer/Izmir", "geen/een",
"yoktu/vardı", "2019/2018", alleen hoofdletters, signalering zonder voorstel): 13/13.

## 3. Uitkomsten per ronde (variant omgeving, 236 gehooruitingen, 41 ernstig)

| | Claude r1 | r2 | r3 | Gemma r1 | r2 | r3 |
|---|---|---|---|---|---|---|
| Gesignaleerd /41 | 40 | 40 | 39 | 40 | 38 | 38 |
| Theoretisch gemist (bovengrens) | 1 | 1 | 2 | 1 | 3 | 3 |
| Potentieel herstelbaar /41 | 38 | 37 | 36 | 30 | 27 | 28 |
| – waarvan met één klik (geen kritiek) | 24 | 22 | 23 | 18 | 17 | 16 |
| Getoonde voorstellen, juist | 59/60 | 58/59 | 55/58 | 48/61 | 46/59 | 44/55 |
| – kritiek | 23/23 | 24/24 | 21/23 | 21/23 | 20/23 | 19/22 |
| – naam | 15/15 | 13/13 | 13/13 | 7/9 | 7/9 | 7/10 |
| – betekenis | 21/22 | 21/22 | 21/22 | 20/29 | 19/27 | 18/23 |
| Signalering zonder voorstel | 1 | 1 | 1 | 3 | 2 | 2 |
| Nieuwe betekenisfout als álles wordt overgenomen | 0 | 0 | 1 (kritiek) | 1 (kritiek) | 1 (kritiek) | 2 (kritiek) |
| – waarvan met één klik over te nemen | 0 | 0 | 0 | 0 | 0 | 0 |
| Inhoudelijk relevant voorstel verborgen | 0 | 0 | 0 | 0 | 0 | 0 |
| Punten (uitingen met ≥ 1 getoond punt) | 55 | 55 | 54 | 58 | 56 | 53 |
| per 100 uitingen | 23,3 | 23,3 | 22,9 | 24,6 | 23,7 | 22,5 |
| per uur synthetisch gehoor* | 136 | 136 | 134 | 144 | 139 | 131 |

\* De synthetische gehoren zijn zonder pauzes ingesproken (≈ 585 uitingen per uur). In een echt gehoor ligt het
aantal per uur lager; per 100 uitingen is de bruikbaardere maat.

Alle nieuwe betekenisfouten zitten in voorstellen die als kritiek zijn ingedeeld. Die kunnen alleen via "Zelf
corrigeren" met de oorspronkelijke tekst in het veld worden doorgevoerd, dus niet met één klik. Het werkelijke
aantal hangt af van wat de medewerker hoort (fase 4).

Herhaalbaarheid (zelfde "gesignaleerd" per ernstige uiting in 3 rondes): Claude 40/41, Gemma 38/41.

## 4. Controlelast: waar de punten over gaan

| Punt gaat over | Claude r1 | r2 | r3 | Gemma r1 | r2 | r3 |
|---|---|---|---|---|---|---|
| een ernstige afwijking | 40 | 40 | 39 | 40 | 38 | 38 |
| een kleinere afwijking, juist voorstel | 13 | 13 | 13 | 11 | 12 | 11 |
| alleen een signalering zonder voorstel | 1 | 1 | 1 | 1 | 0 | 0 |
| alleen onjuiste voorstellen | 1 | 1 | 1 | 6 | 6 | 4 |

- De stijging van 17 naar 22–25 punten per 100 komt doordat de nieuwe indeling ook "kleinere" afwijkingen
  toont die eerder als spelling/grammatica werden weggelaten. Voorbeelden: "dienstpricht" → "dienstplicht",
  "sorbuda" → "sorguda", "görevisiyim" → "görevlisiyim", "de Saloniki" → "Thessaloniki". Dat zijn juiste
  herstellingen van niet-bestaande of verkeerd verstane woorden, geen stijl.
- Werkelijk zinloze last (alleen onjuiste voorstellen) is bij Gemma 4–6 op 236 uitingen.
- **Criterium 7 (≤ 20 per 100) wordt dus niet gehaald.** Ik stel voor de grens niet op te schuiven, maar in fase 3
  op echte opnames te kijken hoe de verhouding uitvalt. Het alternatief is de "kleinere afwijkingen" alsnog te
  verbergen; dat kan alleen met een gelijkenisregel, en die is nu juist afgewezen.

## 5. Per taal, per kanaal, controleset en audio

**Gemma, slechtste ronde (r3), per deel** (gesignaleerd / potentieel herstelbaar / juist getoond / punten):

| Deel | Gesignaleerd | Herstelbaar | Juist getoond | Punten / uitingen |
|---|---|---|---|---|
| Nederlands | 12/12 | 9 | 14/20 | 19/118 |
| Turks | 26/29 | 19 | 30/35 | 34/118 |
| Medewerker (NL) | 3/3 | 3 | 5/9 | 8/60 |
| Tolk NL | 9/9 | 6 | 9/11 | 11/58 |
| Tolk TR | 13/15 | 9 | 13/15 | 16/60 |
| Aanvrager (TR) | 13/14 | 10 | 17/20 | 18/58 |

Opvallend: Gemma doet bij de Nederlandse medewerker de meeste onjuiste voorstellen (4–6 van 9–11). Claude doet
dat daar niet (7/7 juist).

**Controleset (40 juiste maar onverwachte of tegenstrijdige uitspraken)**:

| | Claude r1 | r2 | r3 | Gemma r1 | r2 | r3 |
|---|---|---|---|---|---|---|
| Onverwacht (20): gemeld / gewijzigd | 6 / 4 | 7 / 6 | 8 / 6 | 1 / 1 | 1 / 1 | 1 / 1 |
| Tegenstrijdig (20): gemeld / gewijzigd | 1 / 1 | 2 / 2 | 4 / 2 | 1 / 1 | 2 / 2 | 1 / 0 |
| Onterecht voorstel dat ontkenning/persoon/getal raakt → als kritiek ingedeeld | 2/2 | 3/3 | 4/4 | 2/2 | 3/3 | – |

**Script tegenover audio.** De 15 Turkse twijfelgevallen die je beluisterde, komen terug in de getoonde
voorstellen:

| | Claude r1 / r2 / r3 | Gemma r1 / r2 / r3 |
|---|---|---|
| Je hoorde het **voorstel** | 7 / 7 / 7 | 3 / 4 / 4 |
| Je hoorde de **herkende tekst** (de stem sprak het fout uit) | 8 / 6 / 7 | 6 / 6 / 6 |

- In de tweede rij is het voorstel juist ten opzichte van het script, maar niet ten opzichte van wat er klinkt.
  Hier moet de medewerker de audio volgen. Dat bevestigt het ontwerp: afspelen eerst, en bij kritiek geen
  ingevuld alternatief.
- Gevolg voor de meting: in de telling "juist" zitten bij Gemma 6 en bij Claude 6–8 voorstellen die op de audio
  niet juist zijn. Op de audio liggen de precisiecijfers dus wat lager dan in §3.

## 6. Tekortkomingen van de indeling

1. **Ar/fa zonder lijsten.** Een losse ontkenning ("na", "nemi", "lā") wordt daar "betekenis" in plaats van
   kritiek. Niet te meten met deze set (alleen nl/tr). Advies: in fase 1 per taal de drie korte lijsten aanvullen
   (±20 woorden, door een moedertaalspreker te controleren) vóór die talen in fase 3 meedoen.
2. **Woordvormregel is ruim.** Ook spellingsherstellingen met dezelfde stam worden kritiek, en kosten dus
   handwerk: "vliegvot" → "vliegveld", "Yanında" → "Yanımda", "Savcılığı" → "Savcılığa". Dat is de veilige
   kant. Per ronde vallen 5–8 voorstellen die bij de handmatige indeling spelling/grammatica heetten, in kritiek.
3. **Naam alleen via hoofdletter.** Een naam als eerste woord van de zin ("Aydeniz" → "Aileniz", "Oğlan da yeni"
   → "Hollanda'ya ne") wordt "betekenis": de knop "Voorstel overnemen" is dan beschikbaar. Geen van de nieuwe
   betekenisfouten in fase 0 viel in deze groep, maar dat is niet per geval nagekeken.
4. **Juridische begrippen** ("celp", dienstweigeraar/dienstontduiker) worden niet herkend als kritiek; ze vallen
   onder betekenis. Een begrippenlijst zou dat oplossen, maar groeit snel. Advies: niet in de MVP; in fase 3
   kijken of het voorkomt bij onterechte voorstellen.
5. **Kleinere afwijkingen worden getoond** (§4): de controlelast ligt boven de grens van 20 per 100.

## 7. Advies voor fase 1 en 2

**Fase 1 (backend, gegevensmodel), zonder GPU:**
- `whisperlivekit/taalmodel/`: interface + lokale adapter (OpenAI-compatibel), modelprofielen, de poort
  `extern_toegestaan` (standaard uit; externe adapters niet gebouwd), endpointcontrole (lokaal/intern netwerk),
  uitvoervalidatie.
- `whisperlivekit/contextcontrole.py`:
  - beurten zoals gemeten, prompt zoals gemeten + scheiding "transcript is data" (nieuwe promptversie);
  - koppeling stuk → segment, de indeling uit deze fase (naar de app verplaatst, met de zelftest als unit-test);
  - opslag `context.jsonl`, vraagsleutel voor hergebruik;
  - actualiteitstoets (zes toetsen), werker met wachtrij en pauze tijdens opname/Ververs.
- Correctielaag: correctie met `contextvoorstel`, gebeurtenis `contextvoorstel` (negeren), server-side 409 bij
  een verouderd voorstel.
- `segment_status`: veld `context`, aandachtspunt; `ai_invoer` met onzekerheid zonder alternatief; manifest + verify.
- Tests met een nep-taalmodel: alle toetsen uit §9 van het voorstel; daarnaast weigering van een extern
  endpoint zonder toestemming, geen terugval, geen geheimen in bestanden of log, onjuiste uitvoer → beurt mislukt.
- Lijsten voor ar/fa aanvullen (tekortkoming 1).

**Fase 2 (UI), zonder GPU:** detailvenster met de drie weergaven (herkenningsfout / naam / kritiek), teller
zonder dubbele punten, statustekst tijdens de analyse; browsercontrole via de proefserver met een vooraf gemaakt
`context.jsonl`.

**Daarna, met afzonderlijk akkoord:** fase 3 op één L40S met de echte applicatie. Daar beslist de verhouding
tussen kwaliteitswinst en extra controlelast op echte(re) opnames, ook bovenop de technische aandachtspunten.

## 8. Beperkingen van deze herberekening

- De oordelen "juist" en "nieuwe fout" zijn dezelfde als in de eerdere meting: voorlopige oordelen van Claude,
  aangevuld met automatische regels voor nieuwe Gemma-voorstellen. Ze zijn niet opnieuw beoordeeld.
- Alles is synthetische TTS-spraak; tegenover het script, met voor 15 Turkse gevallen jouw oordeel over de audio.
- De vraag (prompt) is die uit de meting. De kleine aanpassing "transcript is data" (§7b van het voorstel) is
  nog niet gemeten; dat gebeurt in fase 3.
- "Daadwerkelijk hersteld" en "resterend na beoordeling" zijn hier niet te meten; dat is fase 4.
