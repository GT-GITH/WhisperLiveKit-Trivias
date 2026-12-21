"""Open sets ophalen en er selecties van maken: bedoeld voor de pod, NIET in de repository.

    # FLEURS (CC BY 4.0, geen account): alleen de test-split, nl ±159 MB, tr ±464 MB
    python -m benchmark.haal_open_sets fleurs nl
    python -m benchmark.haal_open_sets fleurs tr

    # Common Voice via Mozilla Data Collective: eerst ZELF in de browser de voorwaarden van die dataset
    # accepteren en een API-sleutel maken (profiel -> credentials); de sleutel staat alleen in de omgeving.
    MDC_API_KEY=... python -m benchmark.haal_open_sets cv <dataset-id> tr "Spontaneous Speech 3.0" --max-gb 1
    MDC_API_KEY=... python -m benchmark.haal_open_sets cv <dataset-id> tr "Scripted Speech 24.0" --max-gb 5 --max-n 1500

Wat het doet:
- download in een eigen, nieuwe map `<datamap>/_bron/<naam>/` (buiten git), met een grens op de grootte die
  vóór het downloaden wordt getoetst;
- legt herkomst vast in `<datamap>/_bron/<naam>/herkomst.json`: url, grootte, sha256 van het archief, tijd,
  en bij Common Voice de opgegeven controlesom (het algoritme is niet gedocumenteerd; komt die niet overeen met
  sha256, dan stopt het script en wordt er niets verwerkt);
- pakt archieven uit met het tarfilter 'data' (geen absolute paden, geen '..', geen links naar buiten);
- maakt dev/blinde selecties in `benchmark/sets/` (alleen id's, tijden, pseudoniemen en hashes); voorgelezen
  en spontaan altijd in aparte selecties;
- bij `--max-n`: een vaste, herhaalbare deelverzameling (geordend op hash van de bestandsnaam), alleen uit de
  officiële test-split.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import json
import os
import sys
import tarfile
import urllib.request
from pathlib import Path

from . import bronnen as BR
from .manifest import datamap

HF = "https://huggingface.co/datasets/google/fleurs/resolve/main/data"
FLEURS_TAAL = {"nl": "nl_nl", "tr": "tr_tr"}
MDC = os.environ.get("MDC_API_URL", "https://mozilladatacollective.com/api")
SETS = Path(__file__).resolve().parent / "sets"


def _haal(url: str, doel: Path, max_bytes: int, headers=None) -> dict:
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=60) as r:
        grootte = int(r.headers.get("Content-Length") or 0)
        if grootte and grootte > max_bytes:
            raise SystemExit(f"{url}: {grootte / 1e9:.2f} GB is meer dan de grens {max_bytes / 1e9:.2f} GB; niets gedownload")
        h, n = hashlib.sha256(), 0
        with open(doel, "wb") as f:
            while True:
                blok = r.read(1 << 20)
                if not blok:
                    break
                n += len(blok)
                if n > max_bytes:
                    f.close()
                    doel.unlink()
                    raise SystemExit(f"{url}: groter dan de grens; afgebroken en verwijderd")
                h.update(blok)
                f.write(blok)
    return {"url": url.split("?")[0], "bytes": n, "sha256": h.hexdigest()}


def _uitpakken(archief: Path, map_: Path):
    map_.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archief) as t:
        t.extractall(map_, filter="data")


def _nieuwe_map(naam: str) -> Path:
    m = Path(datamap()) / "_bron" / naam
    if m.exists() and any(m.iterdir()):
        raise SystemExit(f"{m} bestaat al en is niet leeg: eerst zelf nakijken en opruimen")
    m.mkdir(parents=True, exist_ok=True)
    return m


def _deel(tsv: Path, max_n: int, kolom: str, filter_split: str = None) -> Path:
    """Vaste deelverzameling: rijen geordend op sha256 van de bestandsnaam, de eerste max_n."""
    with open(tsv, encoding="utf-8") as f:
        r = csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)
        rijen = [x for x in r if not filter_split or (x.get("split") or "").strip() == filter_split]
        velden = r.fieldnames
    rijen.sort(key=lambda x: hashlib.sha256((x.get(kolom) or "").encode()).hexdigest())
    uit = tsv.with_name(tsv.stem + f".deel{max_n}.tsv")
    with open(uit, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, velden, delimiter="\t", quoting=csv.QUOTE_NONE, escapechar="\\", lineterminator="\n")
        w.writeheader()
        w.writerows(rijen[:max_n])
    return uit


def fleurs(taal: str, max_gb: float):
    code = FLEURS_TAAL[taal]
    m = _nieuwe_map(f"fleurs_{taal}")
    herkomst = {"bron": "google/fleurs", "licentie": "CC BY 4.0", "tijd": datetime.datetime.now().isoformat()}
    herkomst["tsv"] = _haal(f"{HF}/{code}/test.tsv", m / "test.tsv", 10 << 20)
    herkomst["audio"] = _haal(f"{HF}/{code}/audio/test.tar.gz", m / "test.tar.gz", int(max_gb * 1e9))
    _uitpakken(m / "test.tar.gz", m / "audio")
    (m / "herkomst.json").write_text(json.dumps(herkomst, indent=1), encoding="utf-8")
    wavs = {p.name: p.parent for p in (m / "audio").rglob("*.wav")}
    if not wavs:
        raise SystemExit("geen wav-bestanden in het archief: formaat anders dan verwacht, niets gemaakt")
    map_ = next(iter(wavs.values()))
    paden = BR.fleurs(m / "test.tsv", map_, taal, f"fleurs_{taal}", None, SETS)
    (m / "test.tar.gz").unlink()
    print("selecties:", *paden, sep="\n  ")


def cv(dataset_id: str, taal: str, versie: str, max_gb: float, max_n: int = None):
    sleutel = os.environ.get("MDC_API_KEY")
    if not sleutel:
        raise SystemExit("MDC_API_KEY ontbreekt (eerst zelf de voorwaarden van de dataset accepteren en een sleutel maken)")
    info = json.load(urllib.request.urlopen(f"{MDC}/datasets/{dataset_id}", timeout=60))
    print(f"{info.get('name')} | {info.get('licenseAbbreviation')} | {int(info.get('sizeBytes') or 0) / 1e9:.2f} GB")
    if int(info.get("sizeBytes") or 0) > max_gb * 1e9:
        raise SystemExit(f"groter dan de grens {max_gb} GB: niets gedownload")
    req = urllib.request.Request(f"{MDC}/datasets/{dataset_id}/download", method="POST",
                                 headers={"Authorization": f"Bearer {sleutel}"})
    antwoord = json.load(urllib.request.urlopen(req, timeout=60))
    naam = f"cv_{taal}_{'spontaan' if 'spontan' in versie.lower() else 'voorgelezen'}"
    m = _nieuwe_map(naam)
    herkomst = {"bron": info.get("name"), "dataset_id": dataset_id, "versie": versie,
                "licentie": info.get("licenseAbbreviation"), "tijd": datetime.datetime.now().isoformat(),
                "opgegeven_controlesom": antwoord.get("checksum")}
    herkomst["archief"] = _haal(antwoord["downloadUrl"], m / "archief.tar.gz", int(max_gb * 1e9))
    (m / "herkomst.json").write_text(json.dumps(herkomst, indent=1), encoding="utf-8")
    if antwoord.get("checksum") and antwoord["checksum"].lower() != herkomst["archief"]["sha256"]:
        raise SystemExit("controlesom wijkt af van sha256 (algoritme niet gedocumenteerd): niets verwerkt, eerst nakijken")
    _uitpakken(m / "archief.tar.gz", m / "uit")
    (m / "archief.tar.gz").unlink()
    spontaan = "spontan" in versie.lower()
    if spontaan:
        tsv = next((m / "uit").rglob(f"ss-corpus-{taal}.tsv"))
        clips = next((m / "uit").rglob("audios"))
        if max_n:
            tsv = _deel(tsv, max_n, "audio_file", filter_split="test")
    else:
        tsv = next((m / "uit").rglob("test.tsv"))
        clips = tsv.parent / "clips"
        if max_n:
            tsv = _deel(tsv, max_n, "path")
    paden = BR.commonvoice(tsv, clips, taal, naam, None, SETS, versie)
    print("selecties:", *paden, sep="\n  ")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="bron", required=True)
    f = s.add_parser("fleurs")
    f.add_argument("taal", choices=sorted(FLEURS_TAAL))
    f.add_argument("--max-gb", type=float, default=1.0)
    c = s.add_parser("cv")
    c.add_argument("dataset_id")
    c.add_argument("taal")
    c.add_argument("versie", help="bijv. 'Spontaneous Speech 3.0' of 'Scripted Speech 24.0'")
    c.add_argument("--max-gb", type=float, default=1.0)
    c.add_argument("--max-n", type=int)
    a = p.parse_args()
    if a.bron == "fleurs":
        fleurs(a.taal, a.max_gb)
    else:
        cv(a.dataset_id, a.taal, a.versie, a.max_gb, a.max_n)


if __name__ == "__main__":
    sys.exit(main())
