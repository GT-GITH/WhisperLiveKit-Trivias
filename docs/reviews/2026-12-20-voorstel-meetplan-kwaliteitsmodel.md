# Voorstel: meetplan en kwaliteitsmodel per segment

Datum: 2026-12-20. Status: **keuzes 1 t/m 4 akkoord, stap A in uitvoering**; aan het product is niets gewijzigd. Aangevuld met de zes punten van de opdrachtgever (2.1, 2.2, 2.5 en 3.6). Vervolg op de [beoordeling van de externe review](2026-12-20-beoordeling-externe-review.md).

## 1. Voorstel in het kort

1. **Eerst meten, dan opslaan.** De nulmeting kan zonder wijziging in het product: `tests/e2e/offline_refresh.py` geeft per regel al de reden, de scores en de woordkansen. In de beoordeling schreef ik dat dit pas na het opslaan kon; dat klopt niet.
2. **Daarna per segment bewaren** wat de spraakherkenning nu al weet maar weggooit. Alleen toevoegen: tekst, vinkjes en drempels blijven gelijk.
3. **Geen betrouwbaarheidspercentage**, nergens. Wel een status met een reden.

De centrale vraag van de meting: **hoeveel regels met een vinkje zijn fout, en om welke soort fout gaat het?**

## 2. Meetplan

### 2.1 Wat we meten

Elke regel krijgt één uitkomst, door hem naast de bekende tekst te leggen:

| Uitkomst | Betekenis |
|---|---|
| Goed | Zelfde inhoud; alleen spelling, leestekens of notatie verschilt |
| Kleine fout | Woord fout, betekenis gelijk |
| **Betekenisfout** | Ander werkwoord, andere persoon, ontkenning, naam, plaats, getal of datum |
| **Verzonnen** | Tekst waar niets of iets heel anders is gezegd |

Los daarvan tellen we **gemiste spraak**: gezegd, maar nergens in het transcript.

| Maat | Berekening |
|---|---|
| **Onterecht geaccepteerd** (hoofdmaat) | Regels met vinkje die een betekenisfout hebben of verzonnen zijn, als deel van alle regels met vinkje |
| Onterecht afgekeurd | Goede regels zonder vinkje, als deel van alle goede regels |
| Vangst | Deel van alle ernstige fouten dat géén vinkje kreeg |
| Gemiste spraak | Aantal uitingen en seconden per uur |
| Verzonnen regels | Aantal per uur ruis of stilte |
| Ontkenning, namen, getallen | Elk apart: goed, fout, gemist |
| Taalkeuze tolkkanaal | Deel van de stukken in de juiste taal, met korte wissels apart |

De eerste twee maten horen altijd bij elkaar. Alles afkeuren geeft anders een perfecte hoofdmaat.

| Automatisch geaccepteerd | Regels met vinkje, als deel van alle regels |
| Menselijke controle | Regels zonder vinkje per uur gehoor (alle kanalen samen) |

**Ook per vaste uiting.** Elke maat wordt twee keer berekend: per transcriptregel, en per uiting uit de bekende tekst. Een uiting ligt vast in de testset. Knipt de app regels later anders, dan verschuift het cijfer per regel, maar het cijfer per uiting niet. Voor vergelijkingen telt daarom het cijfer per uiting. Het oordeel hangt aan de afwijking zelf (bekend stukje tekst met wat er herkend is), zodat het bruikbaar blijft na zo'n wijziging.

We rapporteren per taal en per kanaal, met **aantallen en een onzekerheidsmarge**. Bij 100 regels zonder één fout kan het werkelijke foutpercentage nog steeds 3% zijn. Eén totaalcijfer over alle talen maken we niet.

### 2.2 Hoe we fouten beoordelen

1. De computer legt elke regel naast de bekende tekst en schrijft getallen eerst gelijk ("bin dokuz yüz seksen üç" = 1983).
2. Gelijke regels zijn goed. Alleen afwijkende regels gaan naar een beoordelaar, **zonder** te tonen of ze een vinkje hadden.
3. De Turkse afwijkingen beoordeelt de opdrachtgever, in een bestand met bekende tekst, herkende tekst en audiofragment. Daarin staan geen vinkjes, scores of voorlopige indeling. De overige talen deel ik voorlopig in.
4. De indeling wordt opgeslagen, zodat een volgende meting alleen nieuwe afwijkingen hoeft te beoordelen.

### 2.3 Waarop we meten

| Set | Inhoud | Stand |
|---|---|---|
| Testgehoren Turks | Alevitisch (82 beurten), dienstweigeraar (84), leraar (70) | Aanwezig |
| **Blinde set** | Bedreigde vrouw (156 beurten) | Aanwezig, blijft dicht tot een slotmeting |
| Tolk Turks, Arabisch, Farsi | 20 beurten per taal, echte stemmen | Aanwezig |
| Ruis, muziek, lange pauze | Stresstest en bestaande scenario's | Aanwezig |
| Overspraak tussen microfoons | AMI-opnames van echte vergaderingen | Aanwezig |
| **Onderbreking op één kanaal** | Gat van 2, 10 en 30 s, met antwoorden erna | **Nieuw, als eerste nodig** voor de tijdlijn |
| **Korte taalwissels** | Wissels van 0,5 tot 3 s, pauzes van 0,2 tot 1 s | Nieuw |
| **Korte antwoorden** | "Ja", "nee" en "hm", los en vlak na andere tekst | Nieuw |
| **Namen, getallen, ontkenning** | Gerichte zinnen, Nederlands en Turks | Nieuw |
| Koppeling van beurten | "Hm" ertussen, wedervraag, dubbele vraag, overlap | Nieuw, pas bij de beurtkoppeling |

**Beperking.** De gehoren en de meeste nieuwe sets hebben computerstemmen. Daarmee zien we of een wijziging iets verbetert of verslechtert, niet hoe goed het in een echt gehoor gaat. Voor Arabische dialecten hebben we te weinig materiaal (20 zinnen per dialect) voor een uitspraak over vinkjes.

### 2.4 Regels bij elke latere wijziging

- Eén wijziging per keer, vergeleken met de nulmeting op dezelfde audio.
- **Harde grens:** geen extra gemiste uitingen en geen extra verzonnen regels met vinkje, in geen enkele set.
- De hoofdmaat moet verbeteren, zonder dat "onterecht afgekeurd" merkbaar stijgt.
- Ook rekentijd en geheugen vergelijken.
- Drempels worden gekozen op de open sets en één keer getoetst op de blinde set.

Tweemaal dezelfde versie meten hoort dezelfde uitkomst te geven. Dat controleren we bij de nulmeting als eerste; zonder dat zegt een verschil niets.

### 2.5 Herhaalbaar en zonder blinde set

- Elke meting bewaart de versie van de code, de modelbestanden met controlegetal, alle instellingen en drempels, de pakketversies, en de gegevens van GPU, stuurprogramma en besturingssysteem. Van elk audiobestand ligt een controlegetal vast.
- De meting loopt via dezelfde route als Ververs in de server, inclusief anti-lek en modelkeuze per taal.
- De blinde set staat niet in de lijst van het meetscript, en het script weigert hem ook als iemand hem opgeeft. Hij wordt niet gedraaid, gelezen of gerapporteerd.
- Een meting wordt nooit overschreven.

## 3. Kwaliteitsmodel per segment

### 3.1 Uitgangspunten

- Het segment bewaart **feiten over hoe de tekst ontstond**, geen oordeel over de waarheid.
- Wat een mens besluit, blijft in het correctiebestand. Dat wordt niet gekopieerd.
- Een ontbrekend veld betekent **onbekend**, niet "in orde". Oude sessies blijven werken.
- Bestaande velden en het bestaande `id` veranderen niet.

### 3.2 Wat we toevoegen

```json
{
  "id": "refresh_83120",
  "text_batch": null,
  "text_final": "[geen betrouwbare tekst]",
  "start_ms": 83120,
  "end_ms": 84900,

  "kwaliteit": {
    "versie": 1,
    "run_id": "a1b2c3d4e5f6",
    "geaccepteerd": false,
    "reden": "bekend_verzinsel",
    "verworpen_tekst": "Teşekkürler.",
    "vondst": "normaal",
    "taal": {"gekozen": "tr", "gemeten": {"tr": 0.91, "nl": 0.02}, "tegen_meting": false},
    "signalen": {"logprob": -0.48, "compressie": 1.1, "geen_spraak": 0.12},
    "laagste_woordkans": 0.41
  }
}
```

| Veld | Waarvoor |
|---|---|
| `run_id` | Koppelt het segment aan de run in de runhistorie (3.6), met model, versie en instellingen. Elke Ververs krijgt een nieuw nummer |
| `reden` | Vaste code waarom er geen vinkje is: bekend verzinsel, lage score, herhaling, te weinig tekst, waarschijnlijk ruis, of pas bij de tweede poging gevonden |
| `verworpen_tekst` | Wat de herkenning eerst gaf. Nu verdwijnt dat |
| `vondst` | Normaal, of pas gevonden bij de extra dekkingscontrole |
| `taal` | Gekozen en gemeten taal, alleen op het tolkkanaal. `tegen_meting` maakt het probleem uit 2.4 van de review zichtbaar |
| `signalen` | Ruwe waarden, alleen voor onderzoek en ijking |
| `laagste_woordkans` | Eén getal in plaats van alle woorden |

Let op: `geen_spraak` geldt voor een blok van circa 30 seconden, en een gesplitste zin erft de scores van het geheel. Dat leggen we vast in de beschrijving van het formaat, zodat niemand ze leest als waarde van die ene regel.

**Per kanaal** komen er twee dingen bij:
- `niet_uitgeschreven`: stukken waar spraak is gehoord, maar ook de tweede poging geen tekst gaf (begin en einde).
- `anti_lek`: TOEGEPAST, DEELS, NIET_INGEGREPEN, MISLUKT of NIET_VAN_TOEPASSING, met reden. Nu lijkt "mislukt" op "niets te onderdrukken".

### 3.3 Status voor scherm, verslag en AI

De status wordt **berekend bij het lezen**, op één plek, en niet opgeslagen. Zo kan hij nooit achterlopen op een correctie.

| Status | Wanneer |
|---|---|
| Door mens bevestigd | Bevestigd of gecorrigeerd door een medewerker |
| Automatisch | Vinkje, niemand heeft het nageluisterd |
| Onbevestigd | Geen vinkje |
| Conflict | Correctie past niet meer bij de nieuwe tekst |
| Onderbreking | Audio ontbreekt |

### 3.4 Wat bewust niet wordt opgenomen

- **Een totaalscore of percentage.** Op 618 Turkse woorden bleek een lage woordkans maar 19% van de fouten te vinden.
- **Kansen en tijden van elk woord.** Dat maakt het bestand veel groter zonder dat er nu een gebruik voor is. De meting kan ze apart uit het meetscript halen.
- **Een apart kwaliteitsbestand.** Dat kan losraken van de tekst.
- **Het live-transcript.** Dat is voorlopig en wordt vervangen. Alleen de volledige herbouw krijgt deze gegevens.

### 3.5 Gevolgen

- **Scherm:** in deze stap verandert er niets.
- **Verwijderen:** `verworpen_tekst` is gesproken inhoud en staat in het transcriptbestand, dus hij gaat mee bij het verwijderen.
- **Extern delen:** `kwaliteit` gaat niet mee naar externen of het verslag.
- **Vaststellen:** de controle loopt over het hele bestand en dekt de nieuwe velden dus vanzelf. Al vastgestelde versies veranderen niet.

### 3.6 Historische configuraties blijven herleidbaar

**Dat is nu niet zo.** Model en instellingen staan in `meta.json` onder `refresh.models`, en elke Ververs overschrijft dat blok. Van een eerdere run is dan niet meer te zien waarmee hij gemaakt is. Alleen `run_id` aan een segment toevoegen lost dat niet op.

Daarom hoort bij stap C ook een **runhistorie** per sessie: een bestand waar regels alleen bij komen, net als bij de vertaalvergelijking. Elke run krijgt één regel per kanaal:

- `run_id`, begin- en eindtijd, aanleiding (na Stop of met de knop) en uitkomst, ook bij een mislukte run;
- model, controlegetal van het modelbestand, gekozen route en eventuele terugval met reden;
- talen, beam, precisie, drempels, versie van de code en van faster-whisper/CTranslate2;
- controlegetal van de WAV en van het gemaakte transcript.

Eisen voor de test: na drie keer Ververs met verschillende instellingen zijn alle drie de configuraties terug te vinden; elk segment verwijst naar een bestaande run; een vastgestelde versie verwijst naar de run waar hij uit kwam; en verwijderen van de sessie verwijdert ook de historie. Voor sessies van vóór deze wijziging blijft de oudere configuratie onbekend. Dat wordt ook zo getoond.

## 4. Volgorde

| Stap | Wat | Raakt het product? | Klaar als |
|---|---|---|---|
| A | Nulmeting op bestaande sets, met herhaalbaarheidscontrole | Nee | Twee runs zijn gelijk en de hoofdmaat is per taal bekend |
| B | Scenario's voor onderbreking op één kanaal | Nee | Het tijdlijnprobleem is via de server nagebootst |
| C | Kwaliteitsgegevens bewaren (hoofdstuk 3) | Ja, alleen toevoegen | Tekst, tijden en vinkjes exact gelijk aan A |
| D | Tijdlijn na onderbreking herstellen | Ja | B slaagt, overige sets gelijk |
| E | Overige nieuwe sets: taalwissel, korte antwoorden, namen | Nee | Nulmeting aangevuld |
| F | Beurtkoppeling | Ja | Eigen voorstel vooraf |

Na A leg ik de cijfers aan je voor, voordat er iets aan het product verandert. Voor A is een GPU-pod nodig (de L4 kost $0,69 per uur); hoe lang één run duurt, meten we daar meteen.

## 5. Keuzes voor jou

| # | Vraag | Mijn advies |
|---|---|---|
| 1 | Eerst de nulmeting, dan pas opslaan? | Ja |
| 2 | Verworpen tekst bewaren? Het is nuttig bewijs, maar het kan onzin zijn die iemand later als uitspraak leest | Ja, wel in het bestand, niet op het scherm, in het verslag of naar de AI |
| 3 | Tellen fouten in namen en plaatsen als betekenisfout? | Ja, maar apart geteld; puur spelling (Diyarbakir) niet |
| 4 | Wie kijkt de Turkse afwijkingen na? | Iemand die goed Turks leest. Zonder dat blijft het cijfer voorlopig |
