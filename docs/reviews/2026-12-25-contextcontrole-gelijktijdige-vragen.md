# Contextcontrole: hoeveel vragen tegelijk (25 december 2026)

Aanleiding: de contextcontrole duurt ongeveer even lang als het gehoor. Gemeten op een L40S (48 GB) waarop ook
Whisper large-v3 draait; Gemma 4 31B (profiel `gemma-4-31b-nadenken`) in vLLM met `--gpu-memory-utilization 0.62`
(6 GB werkgeheugen, 10.375 tokens). 40 van de 236 beurten van drie voorgelezen Turkse testgehoren, steeds dezelfde.

| Tegelijk | Duur 40 vragen | Tekstdeeltjes per s | Helft klaar na | Geheugen vol (vraag deels opnieuw) |
|---|---|---|---|---|
| 4 (was) | 177 s | 110 | 64 s | 0 |
| 8 | 138 s | 141 | 45 s | 16 |
| **13 (nu)** | **100 s** | **183** | **32 s** | 10 |

- De meting met 8 overlapte met een contextcontrole van een gebruiker en is dus iets te ongunstig. 4 en 13 niet.
- Eén meting per aantal. Meer dan 13 is niet gemeten.
- De vragen en het model zijn gelijk; alleen het aantal tegelijk verschilt. Eén vraag duurt gemiddeld ongeveer even
  lang (16 en 18 s). Een korte opname met weinig beurten wordt daardoor nauwelijks sneller: daar bepaalt de
  langzaamste vraag de duur.

**Invloed op de spraakherkenning.** Tijdens opname en Ververs stelt de app geen nieuwe vragen, maar lopende vragen
maken zich af. 10 s audio herkennen: 300 ms in rust, 698 ms met 4 en 700 ms met 13 vragen erbij (mediaan). Het
uitlopen duurde 64 en 71 s. Meer vragen tegelijk maakt dit dus niet slechter, maar de vertraging na de start van een
opname bestaat wel. Gemeten met losse stukken audio, niet met een volledige live-opname.

**Afhankelijk van de hardware.** 13 geldt voor deze kaart, dit model en deze verdeling van het geheugen. Op andere
hardware opnieuw meten en instellen met `--context-max-parallel` of `max_parallel` in `--context-config`.

**Eindproef met de gebouwde versie** (43 beurten van een testgehoor, 13 tegelijk): 101 s, 0 mislukt, de eerste
voorstellen na 24 s, 42 van de 43 beurten klaar na 66 s; de laatste vraag duurde nog ruim een halve minuut. De getoonde
resttijd was in het begin ongeveer de helft te laag (47 s getoond, 84 s echt): het blijft een grove schatting.
