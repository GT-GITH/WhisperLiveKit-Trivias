"""Scoren van één laag/variant tegen de referentie.

Uitlijning: uitingen van een opname worden in blokken gedeeld (een nieuw blok na ≥ 1 s zonder referentiespraak).
Elk herkend segment hoort bij het blok waarin zijn midden valt (± 1 s). Per blok een woorduitlijning
(Levenshtein); zo blijft het rekenwerk klein, ook bij uren audio. Een segment dat bij geen enkel blok hoort,
is een *kandidaat-verzinsel*: tekst waar volgens de referentie niemand sprak.

Wat de computer niet kan beslissen (betekenisfout, onterecht geaccepteerd) komt als afwijking in een
beoordelingsbestand, met een vaste sleutel zodat een oordeel bij een volgende meting hergebruikt wordt.
Het vinkje staat daar bewust niet in (beoordelen zonder te weten wat de app vond).
"""

from __future__ import annotations

import hashlib
import random
from typing import Dict, List, Sequence

from . import normaliseer as N

MARKER = "[geen betrouwbare tekst]"
BLOKGAT_S = 1.0
TOL_S = 1.0
ONTKENNING = {"nl": {"niet", "geen", "nooit", "niets", "niks", "niemand", "nergens"},
              "tr": {"değil", "degil", "yok", "hayir", "hiç", "hic", "asla"}}
PERSOON = {"nl": set("ik jij je u hij zij ze wij we jullie mij me hem haar ons hun mijn jouw zijn onze".split()),
           "tr": set("ben sen o biz siz onlar beni seni onu bizi sizi onlari bana sana ona bize size onlara "
                     "benim senin onun bizim sizin onlarin".split())}


def _uitlijn(ref: List[str], hyp: List[str]):
    """[(soort, ref_woord, hyp_woord)] met soort in goed/sub/del/ins."""
    n, m = len(ref), len(hyp)
    d = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        d[i][0] = i
    for j in range(m + 1):
        d[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]))
    uit, i, j = [], n, m
    while i or j:
        if i and j and d[i][j] == d[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            uit.append(("goed" if ref[i - 1] == hyp[j - 1] else "sub", ref[i - 1], hyp[j - 1]))
            i, j = i - 1, j - 1
        elif i and d[i][j] == d[i - 1][j] + 1:
            uit.append(("del", ref[i - 1], None))
            i -= 1
        else:
            uit.append(("ins", None, hyp[j - 1]))
            j -= 1
    return uit[::-1]


def _bewerkingen(a: str, b: str) -> int:
    vorig = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        nu = [i]
        for j, y in enumerate(b, 1):
            nu.append(min(vorig[j] + 1, nu[j - 1] + 1, vorig[j - 1] + (x != y)))
        vorig = nu
    return vorig[-1]


def _blokken(uitingen: Sequence) -> List[list]:
    blokken: List[list] = []
    for u in sorted(uitingen, key=lambda u: u.begin_s):
        if blokken and u.begin_s - max(x.eind_s for x in blokken[-1]) < BLOKGAT_S:
            blokken[-1].append(u)
        else:
            blokken.append([u])
    return blokken


def sleutel(ref_stuk: str, hyp_stuk: str) -> str:
    return hashlib.sha256(f"{ref_stuk}\x00{hyp_stuk}".encode("utf-8")).hexdigest()[:16]


def scoor_opname(uitingen: Sequence, refs: Dict[str, object], segmenten: List[dict], taal: str,
                 negeer: Sequence = ()) -> dict:
    """negeer: [[begin, eind]] waar niet gescoord wordt; een segment met zijn midden daarin telt niet mee."""
    segmenten = [s for s in segmenten
                 if not any(a <= (s["start"] + s["end"]) / 2 <= b for a, b in negeer)]
    blokken = _blokken(uitingen)
    toegewezen: List[list] = [[] for _ in blokken]
    buiten = []
    for s in segmenten:
        mid = (s["start"] + s["end"]) / 2
        if "uiting" in s:  # L1: hoort vast bij zijn uiting
            k = next(i for i, bl in enumerate(blokken) if any(u.id == s["uiting"] for u in bl))
        else:
            k = next((i for i, bl in enumerate(blokken)
                      if bl[0].begin_s - TOL_S <= mid <= max(u.eind_s for u in bl) + TOL_S), None)
        if k is None:
            buiten.append(s)
        else:
            toegewezen[k].append(s)
    per_uiting, afwijkingen, markers = {}, [], 0
    for bl, segs in zip(blokken, toegewezen):
        ref_w, eigenaar = [], []
        for u in bl:
            w = N.woorden(refs[u.id].tekst, taal)
            ref_w += w
            eigenaar += [u.id] * len(w)
        hyp_w = []
        for s in sorted(segs, key=lambda s: s["start"]):
            if s["text"] == MARKER:
                markers += 1
                continue
            hyp_w += N.woorden(s["text"], taal)
        ops = _uitlijn(ref_w, hyp_w)
        stats = {u.id: {"ref": 0, "sub": 0, "del": 0, "ins": 0, "ontkenning": 0, "persoon": 0} for u in bl}
        ri, laatste = 0, bl[0].id
        for soort, r, h in ops:
            if soort == "ins":
                stats[laatste]["ins"] += 1
                if h in ONTKENNING.get(taal, ()):
                    stats[laatste]["ontkenning"] += 1
                continue
            laatste = eigenaar[ri]
            ri += 1
            st = stats[laatste]
            st["ref"] += 1
            if soort != "goed":
                st[soort] += 1
                if r in ONTKENNING.get(taal, ()) or (h in ONTKENNING.get(taal, ())):
                    st["ontkenning"] += 1
                if soort == "sub" and r in PERSOON.get(taal, ()):
                    st["persoon"] += 1
        ref_t, hyp_t = " ".join(ref_w), " ".join(hyp_w)
        tekenfouten = _bewerkingen(ref_t, hyp_t)
        per_uiting.update(stats)
        for u in bl:
            st = stats[u.id]
            st["gemist"] = st["ref"] > 0 and st["del"] == st["ref"]
            hyp_u = " ".join(h for (soort, r, h), e in zip([o for o in ops if o[0] != "ins"],
                                                             eigenaar) if e == u.id and h)
            for m in refs[u.id].markeringen:
                mw = N.woorden(m["tekst"], taal)
                gevonden = bool(mw) and f" {' '.join(mw)} " in f" {hyp_u} "
                st.setdefault("markeringen", []).append({"soort": m["soort"], "goed": gevonden})
        if ref_t != hyp_t:
            afwijkingen.append({"sleutel": sleutel(ref_t, hyp_t), "uitingen": [u.id for u in bl],
                                "begin_s": bl[0].begin_s, "eind_s": max(u.eind_s for u in bl),
                                "referentie": ref_t, "herkend": hyp_t})
        for u in bl:
            per_uiting[u.id]["_tekens_ref"] = 0
        per_uiting[bl[0].id]["_tekens_ref"] = len(ref_t)
        per_uiting[bl[0].id]["_tekens_fout"] = tekenfouten
    verzonnen = [{"start": s["start"], "end": s["end"], "woorden": len(N.woorden(s["text"], taal)),
                  "geaccepteerd": s.get("geaccepteerd"), "sleutel": sleutel("", " ".join(N.woorden(s["text"], taal))),
                  "herkend": " ".join(N.woorden(s["text"], taal))}
                 for s in buiten if s["text"] != MARKER and N.woorden(s["text"], taal)]
    vinkje = [s.get("geaccepteerd") for s in segmenten if s.get("geaccepteerd") is not None]
    return {"per_uiting": per_uiting, "afwijkingen": afwijkingen, "verzonnen": verzonnen, "markers": markers,
            "segmenten": len(segmenten), "geaccepteerd": sum(1 for v in vinkje if v),
            "met_vinkje_beoordeeld": len(vinkje)}


def samenvatten(uitingen: Sequence, scores: Dict[str, dict], duur_s: float, rekentijd_s: float,
                bootstrap: int = 1000, zaad: int = 20261221) -> dict:
    """scores: {opname_id: scoor_opname(...)}; telt op per spreker, met 95 %-interval via bootstrap over sprekers."""
    pu = {}
    for sc in scores.values():
        pu.update(sc["per_uiting"])
    per_spreker: Dict[str, Dict[str, int]] = {}
    for u in uitingen:
        st = pu[u.id]
        p = per_spreker.setdefault(u.spreker, {"ref": 0, "fout": 0})
        p["ref"] += st["ref"]
        p["fout"] += st["sub"] + st["del"] + st["ins"]
    tot = {k: sum(pu[u.id][k] for u in uitingen) for k in ("ref", "sub", "del", "ins", "ontkenning", "persoon")}
    wer = (tot["sub"] + tot["del"] + tot["ins"]) / tot["ref"] if tot["ref"] else None
    tr = sum(st.get("_tekens_ref", 0) for st in pu.values())
    tf = sum(st.get("_tekens_fout", 0) for st in pu.values())
    sprekers = sorted(per_spreker)
    rnd = random.Random(zaad)
    waarden = []
    for _ in range(bootstrap if len(sprekers) > 1 else 0):
        trek = [per_spreker[rnd.choice(sprekers)] for _ in sprekers]
        r = sum(t["ref"] for t in trek)
        if r:
            waarden.append(sum(t["fout"] for t in trek) / r)
    waarden.sort()
    marks: Dict[str, List[int]] = {}
    for u in uitingen:
        for m in pu[u.id].get("markeringen", []):
            marks.setdefault(m["soort"], [0, 0])
            marks[m["soort"]][0] += m["goed"]
            marks[m["soort"]][1] += 1
    verz = [v for sc in scores.values() for v in sc["verzonnen"]]
    uur = duur_s / 3600 if duur_s else None
    return {
        "uitingen": len(uitingen), "sprekers": len(sprekers), "audio_s": round(duur_s, 1),
        "woorden_ref": tot["ref"], "wer": wer, "wer_95": [waarden[int(0.025 * len(waarden))],
                                                          waarden[int(0.975 * len(waarden)) - 1]] if waarden else None,
        "cer": tf / tr if tr else None, "vervangen": tot["sub"], "weggelaten": tot["del"], "ingevoegd": tot["ins"],
        "uitingen_volledig_gemist": sum(1 for u in uitingen if pu[u.id].get("gemist")),
        "verzonnen_segmenten": len(verz), "verzonnen_woorden": sum(v["woorden"] for v in verz),
        "verzonnen_met_vinkje": sum(1 for v in verz if v["geaccepteerd"]),
        "markeringen_geen_tekst": sum(sc["markers"] for sc in scores.values()),
        "kandidaat_ontkenningsfout": tot["ontkenning"], "kandidaat_persoonsverwisseling": tot["persoon"],
        "markeringen_goed_van": {k: v for k, v in marks.items()},
        "segmenten": sum(sc["segmenten"] for sc in scores.values()),
        "geaccepteerd": sum(sc["geaccepteerd"] for sc in scores.values()),
        "met_vinkje_beoordeeld": sum(sc["met_vinkje_beoordeeld"] for sc in scores.values()),
        "zonder_vinkje_per_uur": ((sum(sc["met_vinkje_beoordeeld"] - sc["geaccepteerd"] for sc in scores.values()) / uur)
                                  if uur else None),
        "afwijkingen_te_beoordelen": sum(len(sc["afwijkingen"]) for sc in scores.values()) + len(verz),
        "rekentijd_s": round(rekentijd_s, 2), "realtime_factor": (duur_s / rekentijd_s) if rekentijd_s else None,
    }
