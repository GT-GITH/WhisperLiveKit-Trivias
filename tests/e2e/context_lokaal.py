"""Contextexperiment met lokale modellen: dezelfde vragen als aan Claude, aan een OpenAI-compatibele server.

    python context_lokaal.py vragen <proef> <volledig> <map>        (lokaal: 276 uitingen, zin + omgeving)
    python context_lokaal.py draai  <vragen.json> <uit.jsonl> --model M [--denk] [--zaad N]   (op de pod; alleen stdlib)

Een afgekapt of leeg antwoord blijft als zodanig in het bestand staan en telt later als mislukt.
"""
import argparse
import concurrent.futures as cf
import hashlib
import json
import shutil
import time
import urllib.request
from pathlib import Path


def vragen(a):
    from context_experiment import SYSTEEM, bericht
    items, ref = [], {}
    for m in (a.proef, a.volledig):
        items += json.loads((m / "items.json").read_text(encoding="utf-8"))
        ref.update(json.loads((m / "referentie.json").read_text(encoding="utf-8")))
    a.map.mkdir(parents=True, exist_ok=True)
    uit = [{"id": i["id"], "variant": v, "tekst": bericht(i, v, "")} for v in ("omgeving", "zin") for i in items]
    for v in uit:
        v["vraag_sha"] = hashlib.sha256((SYSTEEM + v["tekst"]).encode()).hexdigest()[:16]
    (a.map / "vragen.json").write_text(json.dumps({"systeem": SYSTEEM, "vragen": uit}, ensure_ascii=False), encoding="utf-8")
    (a.map / "items.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    (a.map / "referentie.json").write_text(json.dumps(ref, ensure_ascii=False), encoding="utf-8")
    shutil.copyfile(a.proef / "domein.txt", a.map / "domein.txt")
    print(len(items), "uitingen,", len(uit), "vragen")


def draai(a):
    d = json.loads(Path(a.vragen).read_text(encoding="utf-8"))
    vr = [v for v in d["vragen"] if v["variant"] in a.varianten][:a.max]
    extra = json.loads(a.instelling)

    def een(v):
        t = time.time()
        body = {"model": a.model, "messages": [{"role": "system", "content": d["systeem"]}, {"role": "user", "content": v["tekst"]}],
                "max_tokens": a.max_tokens, "seed": a.zaad, "chat_template_kwargs": {"enable_thinking": a.denk}, **extra}
        q = urllib.request.Request(a.url + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
        r = json.load(urllib.request.urlopen(q, timeout=1800))
        c = r["choices"][0]
        m = c["message"]
        return {"id": v["id"], "variant": v["variant"], "vraag_sha": v["vraag_sha"], "antwoord": m.get("content") or "",
                "gedachte": m.get("reasoning") or m.get("reasoning_content"), "einde": c["finish_reason"], "usage": r["usage"],
                "s": round(time.time() - t, 2), "model": a.model, "denk": a.denk, "zaad": a.zaad, "instelling": extra}
    t0 = time.time()
    with cf.ThreadPoolExecutor(a.parallel) as ex, open(a.uit, "w", encoding="utf-8") as f:
        rs = []
        for r in ex.map(een, vr):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            rs.append(r)
    s = time.time() - t0
    tijd = sorted(r["s"] for r in rs)
    print(json.dumps({"uit": str(a.uit), "vragen": len(rs), "s": round(s, 1), "uit_tokens": sum(r["usage"]["completion_tokens"] for r in rs),
                      "in_tokens": sum(r["usage"]["prompt_tokens"] for r in rs), "afgekapt": sum(r["einde"] != "stop" for r in rs),
                      "leeg": sum(not r["antwoord"].strip() for r in rs), "p50": tijd[len(tijd) // 2], "p90": tijd[int(len(tijd) * .9)],
                      "parallel": a.parallel}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="wat", required=True)
    v = sub.add_parser("vragen")
    for n in ("proef", "volledig", "map"):
        v.add_argument(n, type=Path)
    d = sub.add_parser("draai")
    d.add_argument("vragen")
    d.add_argument("uit")
    d.add_argument("--model", required=True)
    d.add_argument("--url", default="http://localhost:8001")
    d.add_argument("--denk", action="store_true")
    d.add_argument("--zaad", type=int, default=1)
    d.add_argument("--parallel", type=int, default=16)
    d.add_argument("--max", type=int, default=10 ** 6)
    d.add_argument("--max-tokens", type=int, default=7400)
    d.add_argument("--varianten", nargs="+", default=["omgeving", "zin"])
    d.add_argument("--instelling", default="{}", help="JSON: temperature, top_p, top_k, ...")
    a = ap.parse_args()
    {"vragen": vragen, "draai": draai}[a.wat](a)
