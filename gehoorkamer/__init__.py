"""Virtuele gehoorkamer: meerkanaals benchmark met echte menselijke stemmen.

Volledig los van de productieapplicatie (`whisperlivekit/`): deze map importeert de app nergens, op één
uitzondering na. `antilek.TriviasLekmodel` laadt `whisperlivekit/leak_model.py` als los bestand, alleen lezend,
om het te kunnen meten. Eigen afhankelijkheden: `gehoorkamer/requirements.txt`.

Drie lagen, strikt gescheiden (docs/reviews/2026-12-21-haalbaarheid-virtuele-gehoorkamer.md):
- R  referentie: menselijke tekst, spreker en tijden, ongewijzigd uit het corpus (`bron.Fragment.tekst`);
- B  brongeluid per spreker: uit een echt eigen kanaal of "zuiver volgens annotatie" (`bron.CATEGORIEEN`);
     nooit uit een scheidingsmodel;
- V  verstoringen: door ons toegevoegd, met parameters en zaadwaarde (`scenario.Scenario`).

Modules: bron (selectie + bruikbaarheid), scenario (opstelling, verstoringen, voorvallen), simuleer (render met
losse onderdelen), antilek (uitwisselbare algoritmen), meten (signaal- en tekstmetingen), naar_benchmark
(export naar `benchmark/` voor de ASR-lagen).
"""
