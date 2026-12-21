# Trivias ASR Benchmark (offline, L1–L3)

Meet ASR-kwaliteit op natuurlijke menselijke spraak en wijst verlies toe aan het model of aan onze eigen
implementatie. Staat los van de applicatie: leest alleen, verandert niets. Rapport en ontwerp:
`docs/reviews/2026-12-21-onderzoek-asr-benchmark-natuurlijke-spraak.md`, stand fase 0:
`docs/reviews/2026-12-21-fase0-benchmark.md`.

| Laag | Wat |
|---|---|
| L1 | kaal model op de referentiestukken |
| L2 | kaal model op het hele bestand |
| L3 | ons Ververs-pad (zelfde code als `TriviasServer.rebuild_channel_transcript`; getoetst) |
| `L3-zonder-<stap>` | L3 met één stap uit: `vad`, `splitsen`, `woordtijden`, `hervatten`, `dekking`, `nabewerking`, `lek` |
| `trap<i>` | van alles uit (= L2) stap voor stap naar alles aan |

```
# selectie maken uit een gedownloade bron (voorbeeld FLEURS)
python -c "from benchmark.bronnen import fleurs; from pathlib import Path; fleurs(Path('test.tsv'), Path('audio/test'), 'tr', 'fleurs_tr', None, Path('benchmark/sets'))"
# meten (op de pod)
python -m benchmark.run --set benchmark/sets/fleurs_tr_dev.json --model large-v3 --varianten alles --uit /workspace/bench_results
# twee varianten of runs gepaard vergelijken
python -m benchmark.vergelijk <run>/L2 <run>/L3 --set benchmark/sets/fleurs_tr_dev.json
# tests (geen GPU, geen downloads)
python tests/test_benchmark.py [echt]
```

Regels: model en decodeerinstellingen zijn in elke laag identiek (`lagen.opties`, overgenomen uit
`simul_whisper/config.py`); blinde sets worden geweigerd; een afwijkende hash van audio of tekst breekt de run af;
elke run legt commit, modelhash, versies, hardware, rekentijd en piek-GPU-geheugen vast.
