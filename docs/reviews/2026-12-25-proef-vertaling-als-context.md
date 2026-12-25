# Proef: vertaling als extra context voor de contextcontrole

**Uitkomst: niet invoeren.** Met de vertaling ernaast vindt Gemma meer herkenningsfouten, maar past het ook goed
herkende verklaringen aan een vertaalfout aan. De app is niet gewijzigd.

## Opzet
- Drie fictieve testgehoren (computerstem), 236 beurten, 23 opzettelijke vertaalfouten; transcript via de Ververs-route.
- Gemma 4 31B (profiel `gemma-4-31b-nadenken`), lokaal op een L40S; elke versie twee rondes.
- *Zonder*: de vraag van de app. *Met*: dezelfde vraag plus de aangrenzende beurt in de andere taal, met de uitdrukkelijke
  opdracht dat de vertaling fout kan zijn en dat verschil in betekenis niet gemeld mag worden.
- Vooraf vastgelegd: invoeren alleen als in beide rondes meer echte fouten hersteld worden, er niet meer onterechte
  voorstellen bijkomen en geen opzettelijke vertaalfout wordt weggepoetst.
- 103 unieke voorstellen door Claude beoordeeld tegen het script, zonder te zien uit welke versie ze kwamen. Niet beluisterd.

## Resultaat (ronde 1 / ronde 2)
| | Zonder | Met |
|---|---|---|
| Juist | 32 / 28 | 39 / 38 |
| Echte fout, voorstel (deels) verkeerd | 5 / 11 | 4 / 3 |
| Echte fout alleen gemeld | 4 / 2 | 0 / 0 |
| Goede tekst ten onrechte aangepakt | 4 / 3 | 4 / 6 |
| **Naar de vertaalfout toe veranderd** | **0 / 0** | **5 / 6** |

Eén antwoord *met* (ronde 1) was ongeldig. In totaal werden 7 van de 23 opzettelijke vertaalfouten geraakt:

| Goed herkend | Voorstel met vertaling |
|---|---|
| tolk: vier maanden vastgezeten | veertien maanden |
| aanvrager: 14 ay (14 maanden) | 4 ay |
| tolk: twee keer | drie keer |
| tolk: maart 2021 | 2020 |
| tolk: Belgrado | Sarajevo |
| aanvrager/tolk: Varto / Van | gelijkgetrokken |
| tolk: paspoort kwijtgeraakt | ingetrokken / geannuleerd |
| aanvrager: Başka bir şey olmadı (verder gebeurde er niets) | Kardeşim de alındı (mijn broer is ook opgepakt) |

Extra gevonden met vertaling, onder meer: Kayseri, Edirne, Ter Apel, IND, gewetensbezwaar, reddedersem.

## Conclusie
- Criterium 1 gehaald, 2 en 3 niet. De opdracht "meld geen verschil in betekenis" houdt het model niet tegen.
- De laatste regel van de tabel legt de aanvrager woorden in de mond. Dat verbergt juist wat de vertaalvergelijking moet
  tonen. De afspraak dat spreker en tolk niet elkaars context zijn, blijft staan.
- Beperkingen: computerstem, veel vertaalfouten per gehoor (dus meer risico dan gemiddeld), één opdrachttekst.

Script: `tests/e2e/context_vertaling.py`; antwoorden en oordelen lokaal in `tests/e2e/results/context-vertaling` (niet in Git).
