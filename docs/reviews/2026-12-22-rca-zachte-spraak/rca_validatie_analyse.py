"""Analyse validatiemeting variant 2 + beveiliging (zonder GPU).

    python rca_validatie_analyse.py <validatie/ruw.json> <oude varianten/ruw.json> <uit.json>

Per referentie-uiting (AMI: per woord) de status in 'ref' en 'samen2':
  correct_geaccepteerd  >= 50% van de woorden herkend in een automatisch geaccepteerde regel
  correct_aandacht      >= 50% herkend, maar in een aandachtsregel (mens luistert)
  aandachtspunt         er ligt een aandachtsregel (ook [mogelijk onverstaanbare spraak]) over, tekst klopt niet
  fout_geaccepteerd     alleen een geaccepteerde regel met grotendeels andere woorden
  verloren              geen enkele regel over de uiting
Plus: onterechte aandachtspunten (aandachtsregels zonder referentiespraak binnen 0,3 s) met luisterduur,
ongewijzigde geaccepteerde regels, determinisme t.o.v. de eerdere ref-run, en de beveiliging-tellers.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Projects\WhisperLiveKit-Trivias\tests\e2e")))
from scoring import normalize, technisch_geaccepteerd  # noqa: E402

TOL = 300
PH = "[mogelijk onverstaanbare spraak]"


def ov(a0, a1, b0, b1):
    return max(0, min(a1, b1) - max(a0, b0))


def acc(r):
    return r["kwaliteit"]["oordeel"] == "geen_bijzonderheden"


def groep(item):
    s = item.split(":")
    return s[0] + (":" + s[1].split("/")[0] if s[0] == "stress" else "")


def status(u, rows):
    over = [r for r in rows if ov(r["start_ms"] - TOL, r["end_ms"] + TOL, u["start_ms"], u["end_ms"]) > 0]
    if not over:
        return "verloren"
    uw = normalize(u["text"]).split()
    def hit(rs):
        w = set(normalize(" ".join(r["text_final"] for r in rs if r["text_final"] != PH)).split())
        return bool(uw) and sum(x in w for x in uw) / len(uw) >= 0.5
    a = [r for r in over if acc(r)]
    if a and hit(a):
        return "correct_geaccepteerd"
    if hit(over):
        return "correct_aandacht"
    if any(not acc(r) for r in over):
        return "aandachtspunt"
    return "fout_geaccepteerd"


ruw = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
oud = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
T = defaultdict(lambda: defaultdict(Counter))
overgang = defaultdict(Counter)
voorbeelden = defaultdict(list)
for item, chans in ruw.items():
    g = groep(item)
    for ch, per in chans.items():
        V = per["varianten"]
        R, S = V["ref"]["regels"], V["samen2"]["regels"]
        dur_h = per["duur_s"] / 3600
        for v, rows in (("ref", R), ("samen2", S)):
            t = T[g][v]
            t["audio_uur_x1000"] += round(dur_h * 1000)
            t["regels"] += len(rows)
            t["aandachtsregels"] += sum(not acc(r) for r in rows)
            t["aandacht_luister_s"] += round(sum((r["end_ms"] - r["start_ms"]) / 1000 + 0.5 for r in rows if not acc(r)))
            t["placeholder"] += sum(r["text_final"] == PH for r in rows)
            utts = per["uitingen"]
            if utts is not None:
                onterecht = [r for r in rows if not acc(r) and not any(
                    ov(r["start_ms"] - TOL, r["end_ms"] + TOL, u["start_ms"], u["end_ms"]) > 0 for u in utts)]
                t["onterecht_aandacht"] += len(onterecht)
                t["onterecht_luister_s"] += round(sum((r["end_ms"] - r["start_ms"]) / 1000 + 0.5 for r in onterecht))
                t["onterecht_placeholder"] += sum(r["text_final"] == PH for r in onterecht)
            if V[v].get("beveiliging") and v == "samen2":
                for k, x in V[v]["beveiliging"].items():
                    t["bev_" + k] += x
        # geaccepteerde regels identiek?
        ka = lambda rs: {(r["start_ms"], r["end_ms"], r["text_final"]) for r in rs if acc(r)}
        T[g]["samen2"]["geacc_weg"] += len(ka(R) - ka(S))
        T[g]["samen2"]["geacc_nieuw"] += len(ka(S) - ka(R))
        # determinisme ref t.o.v. eerdere run
        if item in oud and ch in oud[item]:
            R0 = oud[item][ch]["varianten"]["ref"]["regels"]
            k0 = {(r["start_ms"], r["end_ms"], r["text_final"], r["kwaliteit"]["oordeel"]) for r in R0}
            k1 = {(r["start_ms"], r["end_ms"], r["text_final"], r["kwaliteit"]["oordeel"]) for r in R}
            T[g]["ref"]["afwijkend_vs_eerdere_ref"] += len(k0 ^ k1)
            # oude 'samen' ter vergelijking: wat deed de beveiliging?
        if per["uitingen"] is None:
            continue
        for u in per["uitingen"]:
            a, b = status(u, R), status(u, S)
            T[g]["ref"]["u_" + a] += 1
            T[g]["samen2"]["u_" + b] += 1
            if a != b:
                overgang[g][f"{a} -> {b}"] += 1
                if not item.startswith("ami") or len(voorbeelden[g]) < 40:
                    voorbeelden[g].append({"set": item, "kanaal": ch, "uiting": u["text"],
                                           "tijd": (u["start_ms"], u["end_ms"]), "van": a, "naar": b,
                                           "samen2": [(r["start_ms"], r["end_ms"], r["kwaliteit"]["oordeel"], r["text_final"])
                                                      for r in S if ov(r["start_ms"] - TOL, r["end_ms"] + TOL, u["start_ms"], u["end_ms"]) > 0]})

out = {"totaal": {g: {v: dict(c) for v, c in d.items()} for g, d in T.items()},
       "overgangen": {g: dict(c) for g, c in overgang.items()}, "voorbeelden": voorbeelden}
Path(sys.argv[3]).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
for g, d in T.items():
    print("##", g)
    for v, c in d.items():
        print(f"  {v:7}", dict(c))
    if overgang[g]:
        print("  overgangen:", dict(overgang[g]))
