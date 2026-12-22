"""Proef automatische contextcorrectie (scripts/context/proef_automatisch.sh): na de gehoren alles vastleggen en
tegen het script en de 15 door de gebruiker beluisterde fragmenten leggen. Draait op de pod, alleen stdlib.

    python tests/e2e/proef_verzamel.py <uitmap> [turks_oordeel_gebruiker.json]

Leest <uitmap>/sessies.txt ("<gehoor> <sessie>" per regel). Schrijft per sessie de serverantwoorden en
samenvatting.json (alleen tellingen) en wijzigingen.json (met tekst; niet voor Git).

Tegen het SCRIPT is dit alleen een aanwijzing: de computerstem wijkt soms af van het script (ADR-003: maatstaf is
de audio). Tegen de AUDIO alleen de fragmenten die de gebruiker zelf beluisterde; de audio is opnieuw gebouwd
(Piper heeft ruis), dus de herkenning kan daar iets anders uitvallen.
"""

import difflib
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER))
from run_e2e import http_json, login, _OPENER  # noqa: E402

SERVER = "http://127.0.0.1:8000"
UIT = Path(sys.argv[1])
OORDEEL = Path(sys.argv[2]) if len(sys.argv) > 2 else UIT / "turks_oordeel_gebruiker.json"
REC = HIER.parent.parent / "recordings"


def woorden(t):
    t = unicodedata.normalize("NFKC", t or "").replace("İ", "i").replace("I", "ı").lower()
    return re.findall(r"\w+", t)


def wer_tellingen(hyp, ref):
    """(fouten, referentiewoorden) via woordniveau-uitlijning."""
    h, r = woorden(hyp), woorden(ref)
    sm = difflib.SequenceMatcher(a=r, b=h, autojunk=False)
    fout = sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != "equal")
    return fout, len(r)


def wacht_klaar(sid, max_s=5400):
    t0 = time.time()
    while time.time() - t0 < max_s:
        st = http_json("GET", f"{SERVER}/sessions/{sid}/context")
        if st.get("status") in ("klaar", "mislukt", "afgebroken", "uit"):
            return st
        time.sleep(10)
    return {"status": "timeout"}


def runs(sid):
    p = REC / f"session_{sid}.context.jsonl"
    ev = [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []
    uit = {}
    for e in ev:
        r = uit.setdefault(e.get("run_id"), {"vragen": 0, "hergebruikt": 0, "mislukt": 0})
        if e["type"] == "run_gestart":
            r.update(trigger=e.get("trigger"), modus=e.get("modus"), start=e.get("ts"))
        elif e["type"] == "beurt_beoordeeld":
            r["hergebruikt" if e.get("hergebruikt_van") else "vragen"] += 1
            r.setdefault("duur_s", []).append(e.get("duur_s"))
        elif e["type"] == "beurt_mislukt":
            r["mislukt"] += 1
        elif e["type"] in ("run_klaar", "run_mislukt", "run_afgebroken"):
            r.update(einde=e.get("ts"), afloop=e["type"])
    for r in uit.values():
        d = [x for x in r.pop("duur_s", []) if isinstance(x, (int, float))]
        r["modeltijd_s_totaal"] = round(sum(d), 1)
    return uit


def main():
    login(SERVER)
    oordelen = json.loads(OORDEEL.read_text(encoding="utf-8")) if OORDEEL.exists() else []
    samen, alle_wijz, frag = {"gehoren": {}}, [], []
    for regel in (UIT / "sessies.txt").read_text().split("\n"):
        if not regel.strip():
            continue
        gehoor, sid = regel.split()
        d = UIT / gehoor
        d.mkdir(exist_ok=True)
        st = wacht_klaar(sid)
        tr = http_json("GET", f"{SERVER}/sessions/{sid}/transcript?channel_id=all")
        rap = http_json("GET", f"{SERVER}/sessions/{sid}/context/rapport")
        for naam, obj in (("context.json", st), ("transcript.json", tr), ("rapport.json", rap)):
            (d / naam).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
        with _OPENER.open(f"{SERVER}/sessions/{sid}/gehoorverslag", timeout=300) as resp:
            docx = resp.read()
        (d / "verslag.docx").write_bytes(docx)
        import io
        import zipfile
        xml = zipfile.ZipFile(io.BytesIO(docx)).read("word/document.xml").decode("utf-8")
        ref = json.loads((HIER / "scenarios" / gehoor / "reference.json").read_text(encoding="utf-8"))
        utt = {ch: c["utterances"] for ch, c in ref["channels"].items()}
        g = {"sessie": sid, "context_status": st.get("status"), "runs": runs(sid), "rapport_gedrag": rap.get("gedrag"),
             "aandachtspunten": rap.get("aandachtspunten"), "verslag_bijlage": "automatische aanpassingen" in xml,
             "tegen_script": {"machine": [0, 0], "automatisch": [0, 0]},
             "wijzigingen": {"totaal": 0, "dichter_bij_script": 0, "verder_van_script": 0, "gelijk": 0,
                             "per_categorie": {}}}
        for s in tr["segments"]:
            sst = s.get("status") or {}
            if "text_final" not in s or not sst:
                continue
            ch, a, b = s.get("channel_id"), s.get("start_ms") or 0, s.get("end_ms") or 0
            r_tekst = " ".join(u["text"] for u in utt.get(ch, []) if u["start_ms"] < b and u["end_ms"] > a)
            if not r_tekst:
                continue
            machine = s.get("text_final") or ""
            auto = (sst.get("context_auto") or {}).get("tekst")
            f0, n0 = wer_tellingen(machine, r_tekst)
            f1, _ = wer_tellingen(auto or machine, r_tekst)
            g["tegen_script"]["machine"][0] += f0
            g["tegen_script"]["automatisch"][0] += f1
            g["tegen_script"]["machine"][1] += n0
            g["tegen_script"]["automatisch"][1] += n0
            if auto:
                w = g["wijzigingen"]
                w["totaal"] += 1
                soort = "dichter_bij_script" if f1 < f0 else "verder_van_script" if f1 > f0 else "gelijk"
                w[soort] += 1
                for x in sst["context_auto"].get("wijzigingen") or []:
                    pc = w["per_categorie"].setdefault(x.get("categorie"), {"dichter_bij_script": 0,
                                                                            "verder_van_script": 0, "gelijk": 0})
                    pc[soort] += 1
                alle_wijz.append({"gehoor": gehoor, "kanaal": ch, "start_ms": a, "herkend": machine, "aangepast": auto,
                                  "script": r_tekst, "oordeel_script": soort,
                                  "categorieen": [x.get("categorie") for x in sst["context_auto"].get("wijzigingen") or []],
                                  "kritiek": sst["context_auto"].get("kritiek")})
            # beluisterde fragmenten (alleen het dienstweigeraar-gehoor had ze)
            for o in oordelen:
                if difflib.SequenceMatcher(a=woorden(machine), b=woorden(o["herkend"])).ratio() >= 0.8:
                    toegepast = bool(auto) and difflib.SequenceMatcher(
                        a=woorden(auto), b=woorden(o["voorstel"])).ratio() >= 0.9
                    frag.append({"fragment": o["fragment"], "gehoor": gehoor, "gehoord": o["gehoord"],
                                 "toegepast": toegepast,
                                 "uitkomst_tegen_audio": ("hersteld" if o["gehoord"] == "voorstel" else "nieuwe_fout")
                                 if toegepast else ("blijft_fout" if o["gehoord"] == "voorstel" else "blijft_juist")})
        # vaststellen + verify: vastgesteld transcript moet stabiel zijn
        v = http_json("POST", f"{SERVER}/sessions/{sid}/vaststellen")
        g["vastgesteld_versie"] = (v.get("vaststelling") or {}).get("version")
        g["verify_ok"] = http_json("GET", f"{SERVER}/sessions/{sid}/verify").get("ok")
        samen["gehoren"][gehoor] = g
        print(gehoor, json.dumps({k: g[k] for k in ("context_status", "wijzigingen", "tegen_script", "verify_ok")},
                                 ensure_ascii=False), flush=True)
    gezien = {}
    for f in frag:  # per fragment één uitkomst (de eerste passende regel)
        gezien.setdefault(f["fragment"], f)
    tel = {}
    for f in gezien.values():
        tel[f["uitkomst_tegen_audio"]] = tel.get(f["uitkomst_tegen_audio"], 0) + 1
    samen["beluisterde_fragmenten"] = {"gevonden": len(gezien), "van": len(oordelen), "uitkomst": tel,
                                       "per_fragment": sorted(gezien.values(), key=lambda f: f["fragment"])}
    (UIT / "samenvatting.json").write_text(json.dumps(samen, ensure_ascii=False, indent=1), encoding="utf-8")
    (UIT / "wijzigingen.json").write_text(json.dumps(alle_wijz, ensure_ascii=False, indent=1), encoding="utf-8")
    print("beluisterde fragmenten:", json.dumps(samen["beluisterde_fragmenten"]["uitkomst"]), flush=True)
    print("VERZAMEL-KLAAR", flush=True)


if __name__ == "__main__":
    main()
