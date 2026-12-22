"""Deelt de uitkomst van rca_varianten.py in (zonder GPU).

    python rca_varianten_analyse.py <ruw.json> <uit.json>

Per set/kanaal/variant t.o.v. 'ref':
  teruggewonnen   nieuwe regel over echte spraak, >= 50% van haar woorden staat in de referentie daar
  mogelijk_spraak nieuwe regel over echte spraak, maar de woorden kloppen grotendeels niet (aandachtspunt)
  hallucinatie    nieuwe regel waar volgens de referentie niemand spreekt
  verslechtering  uitingen die in ref wel en nu niet herkend worden; woorden weg/fout erbij; geaccepteerde regels die veranderden
  markeringen     signalering: terecht (over echte spraak) / vals (geluid)
Sets zonder referentie (eigen opname, YouTube): nieuwe en verdwenen regels letterlijk, ter beoordeling.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Projects\WhisperLiveKit-Trivias\tests\e2e")))
from scoring import normalize, score_channel, technisch_geaccepteerd  # noqa: E402
from stress_test import score  # noqa: E402

TOL = 300
VARS = ("samen", "hp", "beide")


def key(r):
    return (r["start_ms"], r["end_ms"], r["text_final"])


def overlap(a0, a1, b0, b1):
    return max(0, min(a1, b1) - max(a0, b0))


def soort(item):
    return item.split(":")[0] + (":" + item.split(":")[1].split("/")[0] if item.startswith("stress") else "")


ruw = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
tot = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
detail = defaultdict(list)
for item, chans in ruw.items():
    groep = soort(item)
    for ch, per in chans.items():
        utts = per["uitingen"]
        V = per["varianten"]
        ref_rows = V["ref"]["regels"]
        refk = {key(r) for r in ref_rows}
        for v in ("ref",) + VARS:
            rows = V[v]["regels"]
            t = tot[groep][v]
            t["kanalen"] += 1
            t["regels"] += len(rows)
            t["reken_s"] += V[v]["reken_s"]
            mk = V[v]["markeringen"]
            t["markeringen"] += len(mk)
            if utts is not None:
                us = [(u["start_ms"], u["end_ms"]) for u in utts]
                ok = [m for m in mk if any(overlap(m[0] * 1000, m[1] * 1000, a, b) >= 200 for a, b in us)]
                t["markering_terecht"] += len(ok)
                t["markering_vals"] += len(mk) - len(ok)
                sc = score(utts, rows)
                for k in ("woorden", "weg", "fout", "extra", "verzonnen", "verzonnen_geaccepteerd"):
                    t[k] += sc[k]
                if not item.startswith("ami"):
                    t["gemist"] += sc["gemist"]
            if v == "ref":
                continue
            new = [r for r in rows if key(r) not in refk]
            gone = [r for r in ref_rows if key(r) not in {key(x) for x in rows}]
            # alleen tijd verschoven (zelfde tekst, overlappend): geen inhoudelijke wijziging
            shifted = [(g, r) for g in gone for r in new if normalize(g["text_final"]) == normalize(r["text_final"])
                       and overlap(g["start_ms"], g["end_ms"], r["start_ms"], r["end_ms"]) > 0]
            t["tijd_verschoven"] += len(shifted)
            t["tijd_verschoven_max_ms"] = max([t["tijd_verschoven_max_ms"]] + [
                max(abs(g["start_ms"] - r["start_ms"]), abs(g["end_ms"] - r["end_ms"])) for g, r in shifted])
            sg = {id(g) for g, _ in shifted}
            sn = {id(r) for _, r in shifted}
            new = [r for r in new if id(r) not in sn]
            gone = [g for g in gone if id(g) not in sg]
            t["nieuw"] += len(new)
            t["verdwenen"] += len(gone)
            t["verdwenen_geaccepteerd_tekst"] += sum(technisch_geaccepteerd(g) for g in gone)
            t["verdwenen_geaccepteerd"] += sum(technisch_geaccepteerd(r) for r in gone)
            t["nieuw_geaccepteerd"] += sum(technisch_geaccepteerd(r) for r in new)
            if utts is None:
                if new or gone:
                    detail[v].append({"set": item, "kanaal": ch,
                                      "nieuw": [(r["start_ms"], r["end_ms"], r["kwaliteit"]["oordeel"], r["text_final"]) for r in new],
                                      "verdwenen": [(r["start_ms"], r["end_ms"], r["kwaliteit"]["oordeel"], r["text_final"]) for r in gone]})
                continue
            # ingedeelde nieuwe regels (alleen die over een stuk zonder tekst in ref, of vervangend)
            for r in new:
                ov = [u for u in utts if overlap(r["start_ms"] - TOL, r["end_ms"] + TOL, u["start_ms"], u["end_ms"]) > 0]
                hw = normalize(r["text_final"]).split()
                if not ov:
                    cat = "hallucinatie"
                else:
                    rw = set(normalize(" ".join(u["text"] for u in ov)).split())
                    cat = "teruggewonnen" if hw and sum(w in rw for w in hw) / len(hw) >= 0.5 else "mogelijk_spraak"
                # alleen tellen als het niet een herschreven bestaande regel is
                vervangt = any(overlap(r["start_ms"], r["end_ms"], g["start_ms"], g["end_ms"]) > 0 for g in gone)
                cat2 = cat + ("_herschreven" if vervangt else "")
                t[cat2] += 1
                if cat2 in ("teruggewonnen", "mogelijk_spraak", "hallucinatie") or (cat == "hallucinatie"):
                    detail[v].append({"set": item, "kanaal": ch, "soort": cat2, "oordeel": r["kwaliteit"]["oordeel"],
                                      "tijd": (r["start_ms"], r["end_ms"]), "tekst": r["text_final"]})
            if not item.startswith("ami"):
                m0 = {u.get("text") for u in score_channel(utts, ref_rows).get("missed_utterances", [])} if False else None
            sr, sv = score_channel(utts, ref_rows), score_channel(utts, rows)
            if not item.startswith("ami"):
                mr = set(map(str, sr.get("missed_utterances", [])))
                mv = set(map(str, sv.get("missed_utterances", [])))
                t["uitingen_teruggewonnen"] += len(mr - mv)
                t["uitingen_nieuw_gemist"] += len(mv - mr)
                for x in mv - mr:
                    detail[v].append({"set": item, "kanaal": ch, "soort": "nieuw_gemist", "uiting": x})
                for x in mr - mv:
                    detail[v].append({"set": item, "kanaal": ch, "soort": "uiting_teruggewonnen", "uiting": x})

out = {"totaal": {g: {v: dict(x) for v, x in d.items()} for g, d in tot.items()}, "detail": detail}
Path(sys.argv[2]).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
for g, d in tot.items():
    print("##", g)
    for v, x in d.items():
        print(f"  {v:6}", {k: (round(val, 1) if isinstance(val, float) else val) for k, val in x.items()})
