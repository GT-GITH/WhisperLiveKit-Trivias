# Selecties

Eén JSON-bestand per selectie (`<naam>_dev.json` / `<naam>_blind.json`), gemaakt door `benchmark/bronnen.py`.
Hierin staan **alleen** id's, tijden, sprekerpseudoniemen, taal/dialect/soort en sha256-hashes van audio en
referentietekst. Audio en tekst staan in de datamap (`TRIVIAS_BENCH_DATA`, standaard `~/trivias_bench_data`,
op de pod `/workspace/bench_data`), nooit in git.
