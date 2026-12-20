"""Maakt van de Turkse afwijkingen een beoordelingsbestand: één HTML-pagina met audio erin.

    python tests/e2e/nulmeting_beoordeling.py <analyse.json> --audio <map met scenarios/> --out <map>

Bewust blind: geen vinkjes, scores, redenen of voorlopige indeling, en een willekeurige (vaste)
volgorde. Welke uiting bij welk nummer hoort staat alleen in sleutel.json, niet op de pagina.
"""

import argparse
import base64
import html
import json
import random
import subprocess
from pathlib import Path


KEUZES = [("schrijfwijze", "Alleen schrijfwijze"), ("klein", "Kleine fout, betekenis gelijk"), ("betekenis", "Betekenis anders"),
          ("naam", "Naam of plaats fout"), ("getal", "Getal of datum fout"), ("onduidelijk", "Weet ik niet")]

PAGINA = """<!doctype html><html lang="nl"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Turkse afwijkingen beoordelen</title><style>
body{font:16px/1.5 system-ui,sans-serif;max-width:860px;margin:0 auto;padding:16px;color:#1b1b1b;background:#fff}
header{position:sticky;top:0;background:#fff;border-bottom:1px solid #bbb;padding:8px 0;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
section{border-bottom:1px solid #ccc;padding:20px 0}h2{font-size:17px;margin:0 0 8px}audio{width:100%;height:36px}
dt{font-size:13px;color:#555;margin-top:8px}dd{margin:0}mark{background:#ffe9a8;color:inherit;padding:0 2px}
.a{border-left:3px solid #888;padding:4px 12px;margin:14px 0}.a label{display:inline-block;margin:2px 14px 2px 0}
.a input[type=text]{width:100%;box-sizing:border-box;padding:6px;font:inherit}button{font:inherit;padding:6px 14px}
fieldset{border:0;padding:0;margin:6px 0}.klaar h2::after{content:" - klaar";color:#176d37}</style>
<h1>Turkse afwijkingen beoordelen</h1>
<p>Je ziet steeds wat er werkelijk gezegd is en wat er herkend is. De verschillen zijn geel. Kies bij elk verschil wat het voor de inhoud betekent.
Bij meer dan één soort fout: kies de ernstigste. Puur een andere spelling van een naam is "Alleen schrijfwijze".</p>
<p>Je keuzes blijven in deze browser bewaard. Klik aan het eind op "Opslaan als bestand" en stuur dat bestand terug.</p>
<header><button id="op">Opslaan als bestand</button><button id="vg">Naar volgende open</button><span id="st" role="status"></span></header>
@@BLOKKEN@@<script>
const K="nulmeting-tr-@@AANTAL@@";let d={};try{d=JSON.parse(localStorage.getItem(K)||"{}")}catch(e){}
const A=[...document.querySelectorAll(".a")];
function toon(){let n=0;for(const a of A){const s=a.dataset.s,v=d[s]||{};a.querySelectorAll("input[type=radio]").forEach(r=>r.checked=r.value===v.oordeel);
 const t=a.querySelector("input[type=text]");if(document.activeElement!==t)t.value=v.opmerking||"";if(v.oordeel)n++}
 document.querySelectorAll("section").forEach(x=>x.classList.toggle("klaar",[...x.querySelectorAll(".a")].every(a=>(d[a.dataset.s]||{}).oordeel)));
 document.getElementById("st").textContent=n+" van "+A.length+" beoordeeld"}
function zet(a,k,v){const s=a.dataset.s;d[s]={...(d[s]||{}),[k]:v};try{localStorage.setItem(K,JSON.stringify(d))}catch(e){}toon()}
A.forEach(a=>{a.addEventListener("change",e=>zet(a,e.target.type==="radio"?"oordeel":"opmerking",e.target.value))});
document.getElementById("vg").onclick=()=>{const a=A.find(a=>!(d[a.dataset.s]||{}).oordeel);if(a)a.closest("section").scrollIntoView()};
document.addEventListener("play",e=>document.querySelectorAll("audio").forEach(x=>x!==e.target&&x.pause()),true);
document.getElementById("op").onclick=()=>{const l=document.createElement("a");l.href=URL.createObjectURL(new Blob([JSON.stringify(d,null,1)],{type:"application/json"}));l.download="oordelen-turks.json";l.click()};
toon()</script></html>"""


def markeer(tekst, stukken):
    """Kleurt elk stuk één keer, van links naar rechts."""
    uit, pos = "", 0
    for s in stukken:
        i = tekst.find(s, pos) if s else -1
        if i < 0:
            continue
        uit += html.escape(tekst[pos:i]) + "<mark>" + html.escape(s) + "</mark>"
        pos = i + len(s)
    return uit + html.escape(tekst[pos:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("analyse", type=Path)
    ap.add_argument("--audio", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    data = json.loads(args.analyse.read_text(encoding="utf-8"))
    args.out.mkdir(parents=True, exist_ok=True)
    afw = {}
    for a in data["afwijkingen"]:
        afw.setdefault((a["set"], a["kanaal"], a["uiting"]), []).append(a)
    regels = {(r["set"], r["kanaal"], r["n"]): r for r in data["regels"]}
    items, gezien = [], set()
    for u in data["uitingen"]:
        aa = afw.get((u["set"], u["kanaal"], u["n"]))
        if u["taal"] != "tr" or not aa or not u["set"].startswith("scenario:"):
            continue
        gelijk = (u["ref"], tuple((a["was"], a["werd"]) for a in aa))
        if gelijk in gezien:  # zelfde zin met dezelfde fout in een andere testset: één keer beoordelen
            continue
        gezien.add(gelijk)
        items.append((u, aa))
    random.Random(20261220).shuffle(items)
    blokken, sleutel = [], []
    for nr, (u, aa) in enumerate(items, 1):
        wav = args.audio / "scenarios" / u["set"].split(":")[1] / f"{u['kanaal']}.wav"
        rr = [regels[u["set"], u["kanaal"], n] for n in u["regels"]]
        van = max(0, min([u["start_ms"], *[r["start_ms"] for r in rr if r["start_ms"] > u["start_ms"] - 3000]]) - 300) / 1000
        tot = (u["end_ms"] + 500) / 1000
        mp3 = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(van), "-t", str(tot - van), "-i", str(wav), "-ac", "1",
                              "-b:a", "32k", "-f", "mp3", "-"], capture_output=True, check=True).stdout
        fout = []
        for k, a in enumerate(aa, 1):
            s = a["sleutel"]
            keuze = "".join(f'<label><input type="radio" name="{nr}-{k}" value="{v}"> {t}</label>' for v, t in KEUZES)
            fout.append(f'<div class="a" data-s="{s}"><b>{html.escape(a["was"]) or "(niets)"}</b> werd <b>{html.escape(a["werd"]) or "(weggevallen)"}</b>'
                        f'<fieldset><legend hidden>Oordeel</legend>{keuze}</fieldset><input type="text" aria-label="Opmerking" placeholder="Opmerking (mag leeg)"></div>')
        blokken.append(f'<section><h2>{nr} van {len(items)}</h2><audio controls preload="none" src="data:audio/mpeg;base64,{base64.b64encode(mp3).decode()}"></audio>'
                       f'<dl><dt>Gezegd (bekende tekst)</dt><dd lang="tr">{markeer(u["ref"], [a["was"] for a in aa])}</dd>'
                       f'<dt>Herkend</dt><dd lang="tr">{markeer(u["herkend"], [a["werd"] for a in aa]) or "(niets herkend)"}</dd></dl>{"".join(fout)}</section>')
        sleutel.append({"nr": nr, "set": u["set"], "kanaal": u["kanaal"], "uiting": u["n"], "start_ms": u["start_ms"], "sleutels": [a["sleutel"] for a in aa]})
    (args.out / "turks-beoordelen.html").write_text(PAGINA.replace("@@AANTAL@@", str(len(items))).replace("@@BLOKKEN@@", "\n".join(blokken)), encoding="utf-8")
    (args.out / "sleutel.json").write_text(json.dumps(sleutel, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(items), "uitingen,", sum(len(a) for _, a in items), "afwijkingen")


if __name__ == "__main__":
    main()
