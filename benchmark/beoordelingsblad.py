"""Beoordelingsblad voor afwijkingen: om met de hand te oordelen of de betekenis anders is.

    python -m benchmark.beoordelingsblad <run_map> --variant L3 --set benchmark/sets/x.json --uit <map> [--audio]

Schrijft in <map> (buiten git):
- beoordelen.html: per afwijking de referentie, de herkende tekst (met de woorden die verschillen gemarkeerd),
  een audiospeler (met --audio) en of hetzelfde verschil al bij het kale model (L1) optreedt;
- beoordelen.csv (Excel, puntkomma): dezelfde regels met lege kolommen voor het oordeel. De kolom 'sleutel'
  blijft gelijk zolang referentie en herkende tekst gelijk zijn: een oordeel wordt bij een volgende meting
  hergebruikt;
- audio/<uiting>.opus (met --audio): alleen de afwijkende stukken, 16 kbit/s.
Geen vinkje in het blad: wie beoordeelt, ziet niet wat het systeem zelf vond.
"""

from __future__ import annotations

import argparse
import csv
import difflib
import html
import json
import subprocess
from pathlib import Path

from .manifest import Selectie, controleer_audio, laad_referenties


def _lees_jsonl(p: Path):
    return [json.loads(r) for r in p.read_text(encoding="utf-8").splitlines() if r.strip()]


def _markeer(ref: str, hyp: str):
    a, b = ref.split(), hyp.split()
    ra, hb = [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        x, y = " ".join(map(html.escape, a[i1:i2])), " ".join(map(html.escape, b[j1:j2]))
        if op == "equal":
            ra.append(x)
            hb.append(y)
        else:
            if x:
                ra.append(f"<del>{x}</del>")
            if y:
                hb.append(f"<ins>{y}</ins>")
    return " ".join(ra), " ".join(hb)


def maak(run_map: Path, variant: str, sel_pad: Path, uit: Path, data: str = None, audio: bool = False) -> int:
    sel = Selectie.laden(sel_pad)
    refs = laad_referenties(sel, data)
    paden = controleer_audio(sel, data) if audio else {}
    uit.mkdir(parents=True, exist_ok=True)
    afw = [a for a in _lees_jsonl(run_map / variant / "beoordelen.jsonl") if a.get("soort") != "verzonnen"]
    verz = [a for a in _lees_jsonl(run_map / variant / "beoordelen.jsonl") if a.get("soort") == "verzonnen"]
    l1 = {a["sleutel"] for a in _lees_jsonl(run_map / "L1" / "beoordelen.jsonl")} if (run_map / "L1").exists() else set()
    hyps = {}
    for s in _lees_jsonl(run_map / variant / "hyp.jsonl"):
        hyps.setdefault(s["opname"], []).append(s)
    uiting = {u.id: u for u in sel.uitingen}
    rijen = []
    for nr, a in enumerate(afw, 1):
        us = [uiting[i] for i in a["uitingen"]]
        opn = us[0].opname
        ruw_ref = " ".join(refs[u.id].tekst for u in us)
        ruw_hyp = " ".join(s["text"].strip() for s in hyps.get(opn, [])
                           if s["end"] > a["begin_s"] - 1 and s["start"] < a["eind_s"] + 1)
        clip = ""
        if audio:
            clip = f"audio/{a['uitingen'][0]}.opus"
            (uit / "audio").mkdir(exist_ok=True)
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(max(0.0, a["begin_s"] - 0.3)),
                            "-to", str(a["eind_s"] + 0.3), "-i", str(paden[opn]), "-ac", "1", "-c:a", "libopus",
                            "-b:a", "16k", str(uit / clip)], check=True)
        rijen.append({"nr": nr, "sleutel": a["sleutel"], "opname": opn, "uitingen": ",".join(a["uitingen"]),
                      "begin_s": a["begin_s"], "eind_s": a["eind_s"], "ook_bij_kaal_model": "ja" if a["sleutel"] in l1 else "nee",
                      "referentie_genormaliseerd": a["referentie"], "herkend_genormaliseerd": a["herkend"],
                      "referentie": ruw_ref, "herkend": ruw_hyp, "clip": clip})
    velden = list(rijen[0].keys()) if rijen else ["nr"]
    oordeel = ["betekenis_anders (ja/nee/twijfel)", "fout_in_referentie (ja/nee)", "naam_plaats_getal_datum_fout (ja/nee)",
               "ontkenning_of_persoon_fout (ja/nee)", "opmerking"]
    with open(uit / "beoordelen.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow([v for v in velden if v != "clip"] + oordeel)
        for r in rijen:
            w.writerow([r[v] for v in velden if v != "clip"] + [""] * len(oordeel))
    regels = []
    for r in rijen:
        mr, mh = _markeer(r["referentie_genormaliseerd"], r["herkend_genormaliseerd"])
        speler = f'<audio controls preload="none" src="{html.escape(r["clip"])}"></audio>' if r["clip"] else ""
        regels.append(f"<tr><td>{r['nr']}</td><td><code>{r['sleutel']}</code><br>{html.escape(r['opname'])}<br>"
                      f"{r['begin_s']:.2f}–{r['eind_s']:.2f} s<br>{speler}</td>"
                      f"<td>{html.escape(r['referentie'])}<div class=n>{mr}</div></td>"
                      f"<td>{html.escape(r['herkend'])}<div class=n>{mh}</div></td><td>{r['ook_bij_kaal_model']}</td></tr>")
    (uit / "beoordelen.html").write_text(f"""<!DOCTYPE html><html lang="nl"><head><meta charset="utf-8">
<title>Afwijkingen {html.escape(sel.naam)} {html.escape(variant)}</title><style>
body{{font-family:system-ui,sans-serif;margin:1.5rem;color:#1a1a1a}} table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #ccc;padding:.4rem;vertical-align:top;font-size:.92rem}} th{{background:#f2f2f2;text-align:left}}
del{{background:#fde2e2;text-decoration:line-through}} ins{{background:#dff3e3;text-decoration:none}}
.n{{color:#555;font-size:.85rem;margin-top:.3rem}} code{{font-size:.8rem}} audio{{width:14rem;margin-top:.3rem}}
</style></head><body><h1>Afwijkingen {html.escape(sel.naam)} — {html.escape(variant)}</h1>
<p>{len(rijen)} afwijkingen tussen referentie en herkende tekst, plus {len(verz)} stukken herkende tekst buiten de
referentie. Bovenste regel per cel: de tekst zoals hij is; daaronder genormaliseerd (kleine letters, zonder
leestekens), met <del>weggevallen/anders</del> en <ins>toegevoegd/anders</ins>. Kolom "ook bij kaal model": hetzelfde
verschil trad al op als het model alleen het referentiestuk kreeg (L1). Oordeel invullen in
<code>beoordelen.csv</code> (sleutel = vaste koppeling). Het blad toont bewust niet of het systeem de regel zelf
vertrouwde.</p>
<table><tr><th>#</th><th>plek</th><th>referentie</th><th>herkend</th><th>ook bij kaal model</th></tr>
{''.join(regels)}</table></body></html>""", encoding="utf-8")
    return len(rijen)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_map", type=Path)
    p.add_argument("--variant", default="L3")
    p.add_argument("--set", required=True, type=Path)
    p.add_argument("--uit", required=True, type=Path)
    p.add_argument("--data")
    p.add_argument("--audio", action="store_true")
    a = p.parse_args()
    print(maak(a.run_map, a.variant, a.set, a.uit, a.data, a.audio), "afwijkingen")


if __name__ == "__main__":
    main()
