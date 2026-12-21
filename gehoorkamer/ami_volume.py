"""De vier AMI-ijkvergaderingen van het RunPod-netwerkvolume naar de laptop, via de S3-compatibele API van RunPod.
Geen pod nodig; de S3-API kost niets extra (alleen de opslag van het volume, die al loopt).

Sleutel: een S3 API key, aangemaakt door de opdrachtgever in de RunPod-console (Settings → S3 API keys), in het
bestand %USERPROFILE%\\.aws\\credentials onder het profiel [runpod]:

    [runpod]
    aws_access_key_id = user_...
    aws_secret_access_key = rps_...

Dit script leest de sleutel alleen via boto3 en toont of logt hem nooit. Alleen lezen: het schrijft niets op het
volume.

    python -m gehoorkamer.ami_volume lijst      # wat staat er in /workspace/ami
    python -m gehoorkamer.ami_volume ophalen    # 4 vergaderingen × 8 wav naar <datamap>/ami_bron/audio/
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from . import ami

VOLUME = "n402ezgu2a"
DATACENTER = "EU-RO-1"
ENDPOINT = "https://s3api-eu-ro-1.runpod.io/"
PREFIX = "ami/"


def _client():
    import boto3
    s = boto3.Session(profile_name="runpod")
    return s.client("s3", region_name=DATACENTER, endpoint_url=ENDPOINT)


def lijst() -> list:
    c = _client()
    uit, token = [], None
    while True:
        kw = {"Bucket": VOLUME, "Prefix": PREFIX, "MaxKeys": 1000}
        if token:
            kw["ContinuationToken"] = token
        r = c.list_objects_v2(**kw)
        uit += [(o["Key"], o["Size"]) for o in r.get("Contents", [])]
        if not r.get("IsTruncated"):
            return uit
        token = r.get("NextContinuationToken")


def ophalen() -> dict:
    c = _client()
    doel = ami.bronmap() / "audio"
    aanwezig = dict(lijst())
    hashes = {}
    for m in ami.IJKING:
        for k in [f"Headset-{i}" for i in range(4)] + [f"Lapel-{i}" for i in range(4)]:
            sleutel = f"{PREFIX}{m}.{k}.wav"
            if sleutel not in aanwezig:
                raise SystemExit(f"niet op het volume: {sleutel}")
            p = doel / m / f"{m}.{k}.wav"
            p.parent.mkdir(parents=True, exist_ok=True)
            if not (p.exists() and p.stat().st_size == aanwezig[sleutel]):
                c.download_file(VOLUME, sleutel, str(p))
                print("ok", p.name, p.stat().st_size, flush=True)
            hashes[f"{m}/{p.name}"] = hashlib.sha256(p.read_bytes()).hexdigest()
    pad = ami.bronmap() / "audio_hashes.json"
    oud = json.loads(pad.read_text()) if pad.exists() else {}
    oud.update(hashes)
    pad.write_text(json.dumps(oud, indent=1), encoding="utf-8")
    return hashes


if __name__ == "__main__":
    if sys.argv[1:] == ["lijst"]:
        for k, n in lijst():
            print(n, k)
    else:
        print(len(ophalen()), "bestanden")
