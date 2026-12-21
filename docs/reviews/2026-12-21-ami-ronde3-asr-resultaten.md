# AMI-ronde 3 en spraakherkenning op echte spraak — resultaten en verbeterplan

- **Datum:** 21-12-2026
- **Branch:** `feature/tijdlijn` (code `f0278bd` op de pod; analyse en grafieken daarna lokaal)
- **Opdracht:** verbeterronde A9, oorzaken simulatie ↔ werkelijkheid, impact van anti-lek op de transcriptie
  met de echte ASR-keten, afsluitend verbeterplan. Geen wijzigingen aan applicatie of anti-lekalgoritme.
- **Voorganger:** `docs/reviews/2026-12-21-ami-ijking-resultaten.md` (ronde 1–2)
- **Productieopstelling:** zie ADR-002. AMI-vergaderingen met headsets en dasspelden zijn een
  **algoritmetoets**, geen meting van de productieopstelling. Waar dit rapport iets zegt over grensvlak-
  microfoons, is dat een verwachting, geen meting.

## Kern

1. **Anti-lek verbetert de transcriptie op echte spraak sterk.** Op dasspelden daalt het aantal woorden
   van andere sprekers op een kanaal met 69 %, op headsets met 96 %. Er gaat 0,6–3,6 procentpunt eigen
   woorden extra verloren.
2. **Geen enkele juist verstane "ja"/"nee"-reactie ging verloren doordat anti-lek haar wegdempte.**
   20 van de 350 korte reacties (5,7 %, alleen dasspeld, allemaal door elkaar gesproken) worden volledig
   gedempt. Daarvan waren er 2 vooraf goed verstaan, beide geen ja/nee.
3. **Het grootste verlies van korte reacties zit in de bevestigingsregel, niet in anti-lek.** Op headsets
   staan 224 van de 350 korte reacties goed in het transcript, maar slechts 149 met vinkje. De regel
   "los fragment, waarschijnlijk geen spraak" kost de meeste vinkjes. Anti-lek maakt dat erger, omdat eigen
   korte reacties na het wegdempen van de omgeving alleen komen te staan.
4. **Anti-lek laat bij dasspelden nog 5.218 woorden van anderen staan** (31 % van het lek). Oorzaak:
   paren die harder dan −7 dB lekken behandelt het model bewust niet. Een variant die paren tot −4 dB
   meeneemt, haalt 83 % van die rest weg. Korte reacties verslechteren daarbij niet; eigen woorden
   verliezen 0,2–0,6 procentpunt extra.
5. **Gemaskeerde stukken worden digitale stilte, en daarop verzint Whisper "thank you".** Hoe meer
   gemaskeerd, hoe meer verzinsels (424 → 581 → 692). De bevestigingsregel vangt ruim 95 % af; ze blijven
   wel zichtbaar als onbevestigde tekst.
6. **De Ververs-verwerking zelf helpt duidelijk.** Tegenover het kale model halveert het aantal gemiste
   uitingen op headsets ongeveer, en het aantal herkende korte reacties verdubbelt. Zonder VAD gaat de
   bevestigde tekst sterk achteruit.
7. **A9:** de streefwaarde ±5 procentpunt is niet gehaald (beste toegestane opstelling 8,2). ±10 wordt
   gemiddeld gehaald, maar niet per categorie (81 % van de categorieën). Ronde 3 is niet beter dan ronde 2.
   Oorzaken: het lek in de simulatie is te helder (+6 tot +9 dB naar de hoge tonen, echt vlak) en
   schommelt te weinig in de tijd.
8. **De simulatie voorspelt de richting van grote effecten goed**: woordfouten, tekst van andere sprekers,
   verzinsels, verloren korte reacties met vinkje. Ze voorspelt slecht hoeveel korte reacties herkend
   worden en hoeveel uitingen gemist worden. Juist die maten wegen het zwaarst.
9. **Headset tegenover dasspeld** (zelfde sprekers, zelfde verwerking): op de dasspeld blijft 13× zoveel
   tekst van anderen over, en worden 35 % minder korte reacties met vinkje herkend. Afstand tot de mond
   weegt zwaar. Voor grensvlakmicrofoons, verder van de mond, is meer overspraak te verwachten.
10. **Voorstel A9 (definitief):** gemiddeld ≤ 10 procentpunt; ±5 blijft streefwaarde. Gebruiksregel: de
    simulator mag alleen de richting van grote effecten voorspellen; besluiten over korte reacties en
    gemiste uitingen nemen we altijd op echte spraak.

## 1. Wat is gemeten

| | |
|---|---|
| Materiaal | 4 AMI-ijkvergaderingen (ES2004a, ES2011a, IS1008a, IS1009a), 16 sprekers, 4,38 uur kanaalaudio per opnamesoort |
| Referentie | AMI-handmatige woordtijden per spreker |
| Opnamesoorten | headset (H) en dasspeld (D) per spreker; simulatie O/L met de gekozen opstelling van ronde 3 |
| Verwerking | L2 = kaal faster-whisper large-v3; L3 = Ververs-pad (`transcribe_full` + bevestiging per zin), met anti-lekmasker uit `leak_model.py` |
| Varianten anti-lek | geen / huidig (Trivias-instelling: grens −7 dB, tolerantie 4 dB) / meer paren (grens −4 dB, tolerantie 2 dB) / strenger per moment (tolerantie 7 dB, band 10 dB). Let op: een moment blijft open als het meer dan de tolerantie boven het verwachte lek uitkomt; een lagere tolerantie dempt dus minder, een hogere meer (gecorrigeerd 21-12, zie de voetnoot). Alleen in een eigen kopie van de module; de applicatie is ongewijzigd |
| Stappen uitgezet | D-L3 zonder VAD, zonder splitsen, zonder hervatten, zonder dekking, zonder nabewerking |
| Twee leeswijzen | **in transcript** = alle tekst, ook "niet bevestigd"; **met vinkje** = alleen bevestigde tekst |
| Hardware en kosten | RTX 4090 (RunPod, EU-RO-1), 2 ASR-processen naast elkaar. Ververs met anti-lek: 14× sneller dan realtime per proces. Pod 2 u 25 min ≈ $2,15; hele fase ≈ $2,40 van $10 |

Maten:
- **Eigen woorden weg:** percentage van de woorden van de spreker zelf dat niet terugkomt.
- **Woorden andere spreker:** herkende woorden die op dat moment (±0,5 s) door een ander gezegd zijn. Dit is
  tekst op het verkeerde kanaal, dus bij de verkeerde rol.
- **WER:** telt die woorden als invoegingen en komt daardoor boven 100 %. Voor eigen spraak is "eigen
  woorden weg" de zuiverste maat.
- **Korte reactie:** ≤ 2 woorden in de referentie (350 op echt, 196 in de simulatie). Status: herkend /
  deels / anders (iets anders verstaan) / weg.
- **Gemiste uiting:** een uiting van ≥ 3 woorden waarvan niets goed terugkomt (473 echt, 458 simulatie).
- **Verzinsel:** "thank you", "thanks for watching" of "bye" terwijl niemand dat binnen ±2 s zei.

Grafieken: `docs/reviews/figuren/ami-ronde3/`. Datasetinhoud (transcripten, korte reacties) staat buiten
Git in `trivias_bench_data/ami_resultaten/ronde3/eind/`.

## 2. Resultaten op echte spraak

![woordfouten en korte reacties, met vinkje](figuren/ami-ronde3/asr_echt_bevestigd.png)

| Opname | Verwerking | Eigen woorden weg | Woorden andere spreker | Gemiste uitingen (van 473) | Korte reacties herkend (van 350) | Korte reacties weg |
|---|---|---|---|---|---|---|
| headset | kaal model | 11,3 % | 8.560 | 35 | 58 | 183 |
| headset | Ververs | 6,6 % / 9,2 % | 9.851 / 9.351 | 14 / 22 | 171 / 118 | 38 / 127 |
| headset | Ververs + anti-lek | 7,2 % / 10,3 % | 601 / 403 | 8 / 17 | 224 / 149 | 29 / 140 |
| dasspeld | kaal model | 9,8 % | 15.498 | 52 | 63 | 118 |
| dasspeld | Ververs | 6,0 % / 8,2 % | 17.871 / 16.900 | 30 / 37 | 109 / 85 | 35 / 96 |
| dasspeld | Ververs + anti-lek | 7,4 % / 11,8 % | 5.540 / 5.218 | 33 / 39 | 141 / 97 | 53 / 167 |
| dasspeld | idem, meer paren | 7,5 % / 12,4 % | 1.247 / 909 | 24 / 37 | 170 / 98 | 49 / 182 |
| dasspeld | idem, strenger per moment | 8,9 % / 13,0 % | 4.163 / 3.887 | 31 / 45 | 145 / 95 | 70 / 183 |

Notatie: *in transcript / met vinkje*. Het kale model heeft geen vinkje, daar is het één getal.

### Waar onze verwerking helpt of schaadt (dasspeld, Ververs + anti-lek; met één stap uit)

| Stap uit | Eigen woorden weg (met vinkje) | Gemiste uitingen (met vinkje) | Korte reacties herkend (in transcript / met vinkje) | Verzinsels in transcript | Oordeel |
|---|---|---|---|---|---|
| — (alles aan) | 11,8 % | 39 | 141 / 97 | 598 | |
| VAD | 15,9 % | 69 | 122 / 59 | 445 | **VAD helpt sterk** |
| dekking | 11,8 % | 39 | 117 / 97 | 344 | Dekking vindt 24 extra korte reacties en 55 die anders weg waren, maar nooit met vinkje. Ook ruim 250 verzinsels, alle zonder vinkje |
| hervatten | 12,4 % | 39 | 134 / 88 | 466 | Klein, gemengd: minder verzinsels, 9 minder korte reacties met vinkje |
| splitsen | 11,8 % | 39 | 141 / 97 | 599 | Geen effect op dit materiaal |
| nabewerking | 11,8 % | 39 | 141 / 97 | 598 | Geen effect op dit materiaal (Engels) |

"Verzinsels in transcript" telt hier alleen "thank you", "thanks for watching" en "bye".

## 3. De vragen uit de opdracht

### 3.1 25 ingevoegde korte reacties tegenover 229 gerapporteerde

Per vergadering zijn 25 korte antwoorden ingevoegd (4 × 25 = 100). Het getal 229 telt alle korte stukken.
Dat zijn de 100 ingevoegde, 11 stukjes van ≤ 2 woorden die ontstaan waar een ingevoegde onderbreking een
uiting afkapt, en 118 natuurlijke AMI-uitingen van ≤ 2 woorden. Dat stond niet duidelijk in het vorige
rapport.

### 3.2 Gedeeltelijke demping, volledige demping, echt verlies

Echte dasspeld, huidige instelling, 350 korte reacties:

| Demping van de reactie zelf | Aantal | Nu weg | Was goed verstaan, nu niet | Nu wél goed verstaan |
|---|---|---|---|---|
| niet gedempt | 291 | 18 | 18 | 48 |
| ≤ 30 % | 24 | 0 | 3 | 5 |
| 30–90 % | 15 | 0 | 0 | 2 |
| > 90 % (volledig) | 20 | 18 | 2 | 0 |

- **Demping is meestal alles of niets.** Gedeeltelijke demping kost op echte spraak geen enkele korte
  reactie.
- **Volledige demping:** alle 20 vallen in door elkaar praten. 16 van de 18 die verdwijnen werden zonder
  anti-lek al verkeerd verstaan. Er gaat dus 2 keer goed verstane tekst verloren (0,6 %).
- **Op headsets** wordt geen enkele korte reactie volledig gedempt.
- **Verlies zonder demping** (18): de reactie zelf is niet aangeraakt, maar Whisper verstaat het blok
  anders omdat de omgeving veranderde. Daar staan 48 verbeteringen tegenover. Elke verandering in de keten
  geeft zulk heen-en-weer: VAD uitzetten gaf bijvoorbeeld 23 ja/nee-reacties van goed naar fout.

### 3.3 O, O1, L0, L1 met de echte ASR-keten (simulatie, identieke audio)

| Conditie | Eigen woorden weg | Woorden andere spreker | Gemiste uitingen (van 458) | Korte reacties herkend (van 196) |
|---|---|---|---|---|
| O (geen lek, geen anti-lek) | 9,5 % / 12,7 % | 0 | 11 / 20 | 74 / 48 |
| O1 (geen lek, anti-lek) | identiek aan O | 0 | identiek | identiek |
| L0 (lek, geen anti-lek) | 6,9 % / 8,9 % | 12.986 / 12.412 | 29 / 41 | 55 / 38 |
| L1 (lek, anti-lek) | 8,1 % / 10,5 % | 3.363 / 3.127 | 20 / 30 | 60 / 43 |

- **O1 = O, tot op het woord.** Zonder lek doet anti-lek niets. Dat is bewezen, ook voor korte reacties.
- **Lek** kost in de simulatie 19 korte reacties en levert ruim 12.000 woorden van anderen op.
- **Anti-lek** haalt 75 % daarvan weg en wint 5 korte reacties terug.

### 3.4 Welke korte reacties verdwijnen of veranderen van betekenis, en andersom

Echte spraak, 170 reacties met de betekenis "ja" of "nee" (163 ja, 7 nee):

| Overgang | Betekenis goed → fout | Fout → goed | Waarvan door demping van de reactie zelf |
|---|---|---|---|
| dasspeld: geen → huidig anti-lek (in transcript) | 11 | 39 | 0 |
| dasspeld: idem, met vinkje | 21 | 38 | 0 |
| headset: geen → huidig anti-lek (in transcript) | 7 | 30 | 0 |
| headset: idem, met vinkje | 10 | 29 | 0 |
| dasspeld: geen → meer paren (in transcript) | 7 | 48 | 0 |

- **Ja ↔ nee omgedraaid:** 2 keer met de huidige instelling, beide een *verbetering*. Zonder anti-lek kwam
  "not" van een ander in de tekst; met anti-lek staat er weer "okay" en "yeah yeah". Met "meer paren" gaat
  één "no okay" verloren (IS1009a, reactie zelf niet gedempt).
- **Kanttekening:** er zitten maar 7 nee-reacties in dit materiaal. Over het behoud van "nee" is hier
  niets betrouwbaars te zeggen.
- **Met vinkje** verliezen meer reacties hun goede betekenis (21 tegen 11) dan in het transcript. Dat komt
  door de bevestigingsregel, zie 3.9.

### 3.5 Hoeveel verkeerde sprekerstoewijzingen voorkomt anti-lek?

| | Zonder | Huidig | Voorkomen | Meer paren |
|---|---|---|---|---|
| dasspeld, in transcript | 17.871 | 5.540 | 12.331 (69 %) | 1.247 (93 %) |
| dasspeld, met vinkje | 16.900 | 5.218 | 11.682 (69 %) | 909 (95 %) |
| headset, in transcript | 9.851 | 601 | 9.250 (94 %) | — |
| headset, met vinkje | 9.351 | 403 | 8.948 (96 %) | — |

Het gaat om woorden van een andere spreker die anders op dit kanaal, dus bij deze rol, terecht waren
gekomen. Zonder anti-lek staat er op dasspelden meer tekst van anderen dan van de spreker zelf.

### 3.6 Treden de problemen uit de simulatie ook op bij echte AMI?

| Probleem | Simulatie | Echt (dasspeld) | Echt (headset) |
|---|---|---|---|
| Korte reacties volledig gedempt | 24 van 196 (vooral ingevoegde) | 20 van 350, allemaal in overlap | 0 |
| Waarvan vooraf goed verstaan | 1 | 2 | — |
| Eigen spraak weg in O1 | 0 | n.v.t. | n.v.t. |
| Korte reacties zonder vinkje door anti-lek | ja | ja (4 → 20 met reden "los fragment") | ja (27 → 47) |
| Meer verzinsels door maskeren | ja (O 43 → L1 403) | ja (424 → 581) | — |

Ja, dezelfde soorten problemen treden op, maar het directe wegdempen van goed verstane reacties is in
werkelijkheid kleiner dan de simulatie liet zien.

### 3.7 Voorspelt de simulator de richting van verschillen tussen varianten?

![richting echt tegenover simulatie](figuren/ami-ronde3/asr_richting_bevestigd.png)

Voor elk paar varianten (geen, huidig, meer paren, strenger per moment) en elke maat is vergeleken of simulatie en
werkelijkheid dezelfde kant op wijzen.

| Maat | Zelfde richting (met vinkje) |
|---|---|
| WER, ingevoegde woorden, woorden andere spreker | 6/6 elk |
| verzinsels, korte reacties weg | 6/6 elk |
| eigen woorden weg | 5/6 |
| korte reacties herkend | 4/6 |
| gemiste uitingen | 2/6 |
| **totaal** | **41/48** (in transcript: 39/48) |

- **Betrouwbaar voor grote effecten:** hoeveel lek een variant weghaalt en wat dat met woordfouten doet.
- **Niet betrouwbaar voor korte reacties en gemiste uitingen.** Op echte spraak wint anti-lek 12 korte
  reacties met vinkje, de simulatie voorspelt +5. Bij "strenger per moment" voorspelt de simulatie zelfs een
  achteruitgang. Gemiste uitingen nemen in de simulatie af, echt nemen ze iets toe.

### 3.8 Headset tegenover dasspeld (ADR-002)

Dezelfde 16 sprekers, dezelfde verwerking (Ververs + huidig anti-lek, met vinkje):

| | Headset | Dasspeld |
|---|---|---|
| Eigen woorden weg | 10,3 % | 11,8 % |
| Woorden andere spreker | 403 | 5.218 (13×) |
| Gemiste uitingen | 17 | 39 |
| Korte reacties met vinkje | 149 | 97 |
| WER | 27 % | 89 % |

- **Afstand tot de mond is de grootste factor** voor wat er van overspraak overblijft.
- **Grensvlakmicrofoon (verwachting, niet gemeten):** die staat verder van de mond dan een dasspeld. Het
  lek wordt dan relatief sterker, en meer paren komen boven de −7 dB-grens van het lekmodel.
- **Wat de fysieke validatie moet laten zien:** of een richtingsgevoelige grensvlakmicrofoon dat genoeg
  compenseert.

### 3.9 De bevestigingsregel en korte reacties

| | Korte reacties herkend in transcript | Waarvan met vinkje | Zonder vinkje door "los fragment" | door "dekking" |
|---|---|---|---|---|
| headset, Ververs | 171 | 118 | 27 | 24 |
| headset, + anti-lek | 224 | 149 | 47 | 27 |
| dasspeld, Ververs | 109 | 85 | 4 | 18 |
| dasspeld, + anti-lek | 141 | 97 | 20 | 24 |
| dasspeld, meer paren | 170 | 98 | 39 | 31 |

- **Hoe de regel werkt** (`isolated_noise_ids`): een fragment dat alleen staat in zijn decodeerblok, met
  hoogstens een paar woorden en een hoge kans op "geen spraak", krijgt geen vinkje.
- **Waarom anti-lek dat verergert:** het haalt het lek rond een eigen "yeah" weg, waardoor die "yeah" alleen
  komt te staan.
- **Wat de regel goed doet:** hij houdt van de 581 verzonnen "thank you"'s er 563 zonder vinkje.

## 4. A9 en de oorzaken van het verschil tussen simulatie en werkelijkheid

![ijkrooster](figuren/ami-ronde3/ijkrooster.png)

Ronde 3 heeft 16 roosterpunten doorgerekend: tafelbreedte 1,0/1,5 m × zitafstand 0,7/1,1 m × nagalm
0,3/0,6 s × beweging aan/uit, plus het punt uit ronde 2.

| Opstelling | A7 max (dB) | A8 max (ms) | A9 gemiddeld (pp) | A9 max (pp) | Categorieën binnen ±5 | binnen ±10 |
|---|---|---|---|---|---|---|
| **gekozen: 1,5 m / 0,7 m / 0,3 s / beweging** | 2,67 | 0,90 | **8,17** | 36,2 | 50 % | 81 % |
| zelfde zonder beweging | 2,66 | 0,88 | 8,25 | 33,5 | 44 % | 81 % |
| ronde 2 (gelijkzijdig) | 2,75 | 0,64 | 6,20 | 19,5 | 56 % | 75 % |
| beste A9 (1,0 / 1,1 / 0,3 / beweging) | 3,45 ✗ | 2,01 ✗ | 6,18 | 26,4 | 56 % | 88 % |

- **±5 pp** is nergens gehaald.
- **±10 pp** wordt gemiddeld gehaald door elke opstelling die A7 en A8 haalt, maar per categorie door geen
  enkele.
- **Beweging** helpt nauwelijks: 8,25 → 8,17.

![oorzaken](figuren/ami-ronde3/oorzaken.png)

| Oorzaak | Echt | Simulatie ronde 3 | Gevolg |
|---|---|---|---|
| Klankkleur van het lek (hoog − laag) | −0,1 tot +0,8 dB | +6,2 tot +7,2 dB (ronde 2: +8 tot +9) | Het bandcriterium van het lekmodel werkt anders |
| Schommeling van het lek in de tijd (IQR per paar, mediaan) | 1,4–3,6 dB | 1,3 dB | Echt lek wisselt meer; het model, dat per blok één waarde neemt, zit er vaker naast |
| Aandeel paren dat het model behandelt (≤ −7 dB) | 63–96 % | 50–75 % | Per vergadering een ander aandeel, dus een andere verwijdering |

- **Wat de simulatie mist:** de vlakke klankkleur van echt lek (waarschijnlijk dasspeld onder kleding en
  het lichaam als scherm). Daarnaast mist ze de grote schommelingen door hoofddraaien en voorover leunen.
  Kleine bewegingen van 5 cm en 20° zijn te weinig.
- **Gevolg:** verdere verfijning loont alleen met een ander bronmodel. Dat valt buiten de afgesproken
  verbeterronde.

### Voorstel definitief criterium A9

| Criterium | Waarde | Status |
|---|---|---|
| A7 overspraak | ≤ 3 dB per vergadering | vastgesteld |
| A8 vertraging | ≤ 2 ms per vergadering | vastgesteld |
| **A9 anti-lekgedrag** | **gemiddeld ≤ 10 pp over de zes categorieën, per vergadering**; ±5 pp blijft streefwaarde | voorstel |
| Gebruiksregel | De simulator voorspelt alleen de richting van grote effecten (lekverwijdering, woordfouten, tekst bij verkeerde spreker). Besluiten over korte reacties en gemiste uitingen alleen op echte spraak | voorstel |

Met dit criterium haalt de gekozen opstelling de ijkset. De validatie toetst daarna op de vier
onafhankelijke vergaderingen (ES2006a, ES2007a, IS1006a, IS1007a) of dat standhoudt. Die audio is binnen,
maar nog niet geopend.

## 5. Bevindingen

**Aangetoond** = gemeten in deze ronde op echte spraak. **Theoretisch** = verwacht, niet gemeten.

| Nr | Bevinding | Aard | Ernst | Frequentie | Vermoedelijke oorzaak | Mogelijke oplossing |
|---|---|---|---|---|---|---|
| B1 | Zonder anti-lek staat op elk kanaal veel tekst van anderen | aangetoond | hoog (verkeerde rol) | dasspeld: meer dan eigen tekst; headset: ~1,2× eigen tekst | overspraak | anti-lek (bestaat) |
| B2 | Na anti-lek blijft bij dasspelden 31 % van die tekst staan | aangetoond | hoog | 5.218 woorden in 4,4 u | paren boven −7 dB worden niet behandeld | "meer paren" (−4 dB), na validatie |
| B3 | Goed verstane korte reacties krijgen geen vinkje (regel "los fragment") | aangetoond | middel–hoog: tekst staat er, maar als onzeker | headset 75 van 350; anti-lek vergroot het deel "los fragment" (headset 27 → 47, dasspeld 4 → 20) | regel kijkt naar alleen-staan in het blok; anti-lek maakt eigen reacties eenzaam | regel aanpassen voor korte eigen spraak, zie P1 |
| B4 | Maskeren tot digitale stilte lokt "thank you"-verzinsels uit | verband aangetoond, oorzaak waarschijnlijk | middel (bijna altijd zonder vinkje, wel ruis in het transcript) | +157 per 4,4 u (huidig), +268 (meer paren); met vinkje 16 → 18 | Whisper verzint op digitale stilte | niet nullen maar wegknippen of zacht ruisniveau, zie P2 |
| B5 | Korte reacties in overlap volledig gedempt | aangetoond | laag–middel | 20 van 350 (dasspeld), 2 daarvan vooraf goed; headset 0 | lekmodel verklaart het frame als lek van de luidere spreker | korte eigen uitbarstingen beschermen, zie P4 |
| B6 | Indirecte verschuivingen: reactie niet gedempt, toch anders verstaan | aangetoond | laag (netto positief: 18 verloren, 48 gewonnen) | ~5 % van de reacties | Whisper verstaat een blok anders als de omgeving verandert | geen aparte actie; meewegen in elke evaluatie |
| B7 | Ververs-pad beter dan het kale model | aangetoond (positief) | — | gemiste uitingen headset 35 → 22, korte reacties met vinkje 58 → 118 | VAD, dekking, bevestiging per zin | behouden |
| B8 | VAD onmisbaar | aangetoond (positief) | — | zonder VAD: gemiste uitingen met vinkje 39 → 69 | — | behouden |
| B9 | Dekking vindt korte reacties, maar alleen zonder vinkje | aangetoond | laag–middel | 55 reacties die anders weg waren; ~250 verzinsels zonder vinkje | bewuste keuze: dekking nooit automatisch bevestigd | samen met P1 bekijken |
| B10 | Splitsen en nabewerking: geen effect | aangetoond (op Engels) | — | — | regels zijn taal- en situatiespecifiek | geen actie |
| B11 | De simulator voorspelt korte reacties en gemiste uitingen slecht | aangetoond | middel (voor ons proces) | 6 van 12 vergelijkingen fout | lek te helder, te stabiel | gebruiksregel bij A9 |
| B12 | Grensvlakmicrofoon geeft meer overspraak dan dasspeld | **theoretisch** | mogelijk hoog | — | grotere afstand tot de mond | fysieke validatie (ADR-002) |
| B13 | Behoud van "nee" | **niet te beoordelen** | mogelijk hoog | 7 voorbeelden | AMI bevat weinig nee | CGN (Nederlands) na 4 jan 2027 |

## 6. Geprioriteerd verbeterplan (niet uitgevoerd)

De applicatie blijft ongewijzigd tot je per punt akkoord geeft.

| Prio | Verbetering | Verwachte winst (gemeten op AMI) | Risico | Inspanning |
|---|---|---|---|---|
| **P1** | **Bevestigingsregel voor korte eigen reacties.** Een kort fragment (≤ 2 woorden) krijgt wél een vinkje als het eigen kanaal op dat moment duidelijk het luidst is (anti-lekmasker of energie) en het fragment niet op de lijst bekende verzinsels staat | Tot +75 korte reacties met vinkje op headset (+21 pp), tot +44 op dasspeld (+13 pp) | Meer verzinsels met vinkje als de uitzondering te ruim is; "thank you" valt precies onder deze regel | Klein: regel + offline herberekening op deze opnames, waarschijnlijk zonder GPU (segmentgegevens staan al in de uitvoer) |
| **P2** | **Gemaskeerde stukken niet als digitale stilte aan Whisper geven**, maar wegknippen (met tijdomrekening) of vullen met zacht ruisniveau. Alleen de kopie voor het model; de WAV blijft ongemoeid | Minstens −157 onbevestigde verzinsels per 4,4 u; mogelijk ook minder indirecte verschuivingen (B6) | Tijdomrekening bij wegknippen moet exact zijn (invariant 4); ruisvulling kan zelf iets uitlokken | Middel: 1–2 dagen + GPU-herberekening (~$2) |
| **P3** | **Meer paren behandelen** (grens −7 → −4 dB) | Dasspeld: woorden andere spreker −83 % (5.218 → 909), WER 89 → 39 %; korte reacties met vinkje gelijk; eigen woorden +0,2–0,6 pp weg | Op grensvlakmicrofoons met sterker lek kan eigen spraak meer geraakt worden. Wijzigt het anti-lekalgoritme | Klein in code, groot in validatie: eerst de validatieset, dan de fysieke praktijk |
| P4 | Korte eigen uitbarstingen (< 1 s) in overlap niet volledig dempen als het eigen kanaal in een deel van de banden boven het verwachte lek uitkomt | Hoogstens +2 goed verstane korte reacties per 350 (0,6 %) op dasspeld, 0 op headset | Meer lek terug in overlap | Middel; pas zinvol als de fysieke validatie meer gevallen laat zien |
| P5 | Hardwareadvies volgens ADR-002 | Headset tegenover dasspeld: 13× minder tekst van anderen, +54 % korte reacties met vinkje | — | Fysieke validatie (apparatuur nodig) |

P1 en P2 raken het anti-lekalgoritme niet: ze gaan over wat er daarna met de tekst en de modelkopie
gebeurt. P3 en P4 veranderen het algoritme wel.

## 7. Voorstellen voor aanvullend onderzoek (niet gestart)

| Voorstel | Kosten | Productbeslissing die het mogelijk maakt |
|---|---|---|
| O1. P1 offline doorrekenen op deze opnames | < 1 dag, geen GPU | Bevestigingsregel aanpassen: ja/nee, en met welke grens |
| O2. P2 offline doorrekenen (nullen / wegknippen / ruis) | 1–2 dagen, ~$2 GPU | Hoe de anti-lekkopie aan Whisper wordt gegeven |
| O3. Validatie A7–A9 op de vier onafhankelijke vergaderingen (al gepland) | ~1 uur CPU-pod, ~$1 | Of de simulator gebruikt mag worden om varianten vooraf te kiezen (alleen voor grote effecten) |
| O4. Fysieke praktijkvalidatie met grensvlak, zwanenhals, dasspeld en headset (ADR-002) | apparatuur + opnamedagen | Hardwareadvies aan de klant; of P3 in het product gaat |
| O5. Nederlandse spraak (CGN, vanaf 4 jan 2027) | 1–2 dagen | Of deze bevindingen gelden voor Nederlandse gehoren, met name voor "nee" en korte ontkenningen |

## 8. Beperkingen

- **Taal en situatie:** AMI is Engels en een vergadering, geen gehoor met tolk. Korte reacties zijn vooral
  "yeah"/"okay"; er zijn maar 7 nee-reacties.
- **Microfoons:** dasspeld en headset zijn niet de productiemicrofoon (ADR-002).
- **Eén meting per variant:** Whisper is bij dezelfde invoer deterministisch. Verschillen van 1–3 korte
  reacties vallen binnen het heen-en-weer dat elke ketenwijziging geeft.
- **Verzinselmaat:** "you" telt niet mee, omdat losse "you" vaak een verkeerd verstaan woord is en geen
  verzinsel.
- **Rekentijd:** gemeten met twee processen tegelijk op één GPU. Per proces ligt die dus hoger dan bij één
  gehoor.

## 9. Reproduceren

```
# pod (RTX 4090): ijking + gekozen simulatie + ASR
python -m gehoorkamer.ami_meting maskers --uit /root/res
python -m gehoorkamer.ami_meting ijking --uit /root/res --werkers 5
python -m gehoorkamer.asr_meting echt --uit /root/res --deel 0 --delen 2   # en deel 1
python -m gehoorkamer.asr_meting sim  --uit /root/res --deel 0 --delen 2   # en deel 1
# lokaal
python -m gehoorkamer.asr_analyse <map>
python -m gehoorkamer.grafieken <map>/analyse.json
python -m gehoorkamer.grafieken <map>/resultaten.json
```

Overdracht pod → lokaal: `eind.tgz`, sha256 begint met `b9c3d2c26b8b1a1d` (gecontroleerd), 304
transcriptiebestanden. Lekmodel: `leak_model.py`, versie `dfa54cf8077b9172`.

---

**Correctie 21-12-2026.** In een eerdere versie van dit rapport en van de grafiek "richting" heette de variant met
tolerantie 7 dB "ruimer", en stond bij "meer paren" dat die "strikter per moment" is. Dat was omgekeerd. In
`leak_model.py` (`_block_masks`) blijft een moment open als het niveau meer dan `TOLERANCE_DB` boven het
verwachte lek uitkomt. Tolerantie 2 dB laat dus meer open (milder per moment), 7 dB minder (strenger). De
meetwaarden veranderen niet, alleen de benaming.
