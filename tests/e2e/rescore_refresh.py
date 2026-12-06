"""Ververs een bestaande e2e-sessie opnieuw en scoor alleen het refresh-pad.

Voor snelle iteratie op de Ververs-code zonder het hele scenario opnieuw in
realtime te streamen (de WAV's van de sessie staan al op schijf):

    .venv/bin/python tests/e2e/rescore_refresh.py <scenario> <session_id>
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from run_e2e import http_json, login  # noqa: E402
from scoring import score_channel  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario")
    ap.add_argument("session_id")
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--show", type=int, default=0, help="toon de eerste N segmenten per kanaal")
    args = ap.parse_args()

    login(args.server)
    ref = json.loads((HERE / "scenarios" / args.scenario / "reference.json").read_text(encoding="utf-8"))
    t = time.monotonic()
    data = http_json("POST", f"{args.server}/sessions/{args.session_id}/refresh_transcript")
    print(f"Ververs: {time.monotonic() - t:.1f} s")
    print("| kanaal | WER | CER | gemist | spurious |")
    print("|---|---|---|---|---|")
    for ch in ref["channels"]:
        segs = [s for s in data.get("segments", []) if s.get("channel_id") == ch]
        m = score_channel(ref["channels"][ch]["utterances"], segs)
        print(f"| {ch} | {m['wer']:.1%} | {m['cer']:.1%} | {m['missed']}/{m['n_ref_utterances']} | {m['spurious']} |")
        for txt in m.get("missed_utterances", []):
            print(f"    gemist: {txt}")
        for s in segs[: args.show]:
            print(f"    {s.get('start_ms')}: {(s.get('text_final') or s.get('text_batch') or '')[:110]}")


if __name__ == "__main__":
    main()
