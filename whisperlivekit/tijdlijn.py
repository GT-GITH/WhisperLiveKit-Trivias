"""Tijdlijn van een sessie: kanaaltijd -> sessietijd, met herkomst en onzekerheid.

Invoer: het tijdlijnlogboek (tijdlijn_log) en de werkelijke lengte van elke WAV (samples).
Uitvoer (bereken()): per kanaal aaneengesloten stukken, de onderbrekingen ertussen en de
naden voor de ASR, plus versie en hash. Zuiver: zelfde invoer = zelfde uitkomst.

Drie tijden:
- kanaaltijd: ms vanaf het begin van de WAV van het kanaal (sleutel naar de audio, ms x 32)
- sessietijd: ms vanaf het begin van de sessie op de klok van de server (pauzes en gaten tellen mee)
- kloktijd:   begin_utc_ms + sessietijd

Ketting van klokken voor één sample:
  opnamenummer --(ankers: AudioContext-tijd -> performance.now)--> paginaklok
  paginaklok   --(klokmetingen: ping-pong met de server)-------> monotone serverklok
  serverklok   --(zelfde pagina over een herstart heen, anders systeemklok)--> hoofdklok
Elke schakel draagt een onzekerheid; die tellen op.

Aannames die nog fysiek gevalideerd moeten worden (fase F4) staan als constanten hieronder.
"""

from __future__ import annotations

import bisect
import math
import hashlib
import json
import statistics
from typing import Any, Dict, List, Optional, Tuple

VERSIE = 1
SR = 16000
MS_PER_SAMPLE = 1000.0 / SR

# --- aannames (te valideren in F4) -------------------------------------------------
# Invoervertraging van de microfoon is in de browser meestal niet op te vragen. Is ze
# onbekend, dan telt deze marge mee in de onzekerheid (constante fout per apparaat).
LATENTIE_MARGE_MS = 20.0
# Kleinste onzekerheid van één anker. Gemeten 2026-12-21 (Chromium 156, Windows, 20 s,
# 777 metingen): getOutputTimestamp() spreiding 0,6 ms, uitschieters tot 9,7 ms (audiobuffer
# van 10 ms). Een lijn door meerdere ankers vangt dat in het residu; één anker krijgt dit.
ANKER_JITTER_MS = 10.0
# Koppeling van twee serverprocessen via alleen de systeemklok (NTP kan verspringen).
SYSTEEMKLOK_MS = 2000.0
# Minimale spanne om een helling (klokdrift) te schatten i.p.v. de nominale aan te nemen.
DRIFT_MIN_SPAN_MS = 30000.0
# Een anker uit getOutputTimestamp mag niet na de ontvangst in de hoofdthread liggen
# (marge) en niet absurd lang ervoor; anders onbetrouwbaar (bv. browser zonder output-klok).
ANKER_MAX_TE_LAAT_MS = 5.0
ANKER_MAX_OUDERDOM_MS = 5000.0
# Een kanaal dat later begint/eerder eindigt dan dit na het begin/voor het einde van de
# sessie, krijgt een expliciete onderbreking 'nog_niet_gestart' / 'gestopt'.
RAND_MS = 1000.0


# ====================================================================== hulpjes
def _fit(xs: List[float], ys: List[float], helling: Optional[float]) -> Tuple[float, float, float]:
    """(a, b, max|residu|) voor y = a + b*x. Met vaste helling alleen a (mediaan)."""
    if helling is None and len(xs) >= 2 and (max(xs) - min(xs)) * MS_PER_SAMPLE >= DRIFT_MIN_SPAN_MS:
        mx, my = statistics.fmean(xs), statistics.fmean(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    else:
        b = MS_PER_SAMPLE if helling is None else helling
    a = statistics.median([y - b * x for x, y in zip(xs, ys)])
    res = max((abs(y - a - b * x) for x, y in zip(xs, ys)), default=0.0)
    return a, b, res


class _Lijn:
    """y = a + b*x met onzekerheid; x in eigen eenheid (samples of ms)."""

    def __init__(self, a: float, b: float, onz: float, bron: str):
        self.a, self.b, self.onz, self.bron = a, b, onz, bron

    def __call__(self, x: float) -> float:
        return self.a + self.b * x


# ====================================================================== klokken
def _serverklokken(regels: List[Dict[str, Any]], waarsch: List[str]) -> Tuple[Optional[str], Dict[str, float]]:
    """Hoofdserver (eerste in het logboek) en per server_id het verschil systeemklok - monotoon."""
    per: Dict[str, List[float]] = {}
    volgorde: List[str] = []
    for r in regels:
        sid = r.get("server_id")
        if sid is None or "s_mono_ms" not in r:
            continue
        if sid not in per:
            per[sid] = []
            volgorde.append(sid)
        per[sid].append(r["s_utc_ms"] - r["s_mono_ms"])
    verschil = {}
    for sid, ds in per.items():
        verschil[sid] = ds[0]
        if max(ds) - min(ds) > 1000.0:
            waarsch.append(f"systeemklok van serverproces {sid[:8]} versprong {max(ds) - min(ds):.0f} ms "
                           f"tijdens de sessie; kloktijd volgt de stand bij het begin")
    return (volgorde[0] if volgorde else None), verschil


def _pagina_naar_server(regels: List[Dict[str, Any]]) -> Dict[Tuple[str, str], _Lijn]:
    """Per (pagina_id, server_id): serverklok = lijn(paginaklok), uit de klokmetingen."""
    metingen: Dict[Tuple[str, str], List[Tuple[float, float, float]]] = {}
    for r in regels:
        if r["t"] != "klok":
            continue
        try:
            b0, b1, s = float(r["b_verzonden"]), float(r["b_ontvangen"]), float(r["s_mono_ms_pong"])
        except (KeyError, TypeError, ValueError):
            continue
        if b1 < b0:
            continue
        metingen.setdefault((r.get("pagina_id"), r.get("server_id_pong")), []).append(((b0 + b1) / 2, s, b1 - b0))
    uit = {}
    for sleutel, ms in metingen.items():
        rtt_min = min(m[2] for m in ms)
        goed = [m for m in ms if m[2] <= max(2 * rtt_min, rtt_min + 5.0)]
        xs, ys = [m[0] for m in goed], [m[1] for m in goed]
        if len(xs) >= 2 and max(xs) - min(xs) >= DRIFT_MIN_SPAN_MS:
            mx, my = statistics.fmean(xs), statistics.fmean(ys)
            b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
        else:
            b = 1.0
        a = statistics.median([y - b * x for x, y in zip(xs, ys)])
        res = max(abs(y - a - b * x) for x, y in zip(xs, ys))
        uit[sleutel] = _Lijn(a, b, rtt_min / 2 + res, "klokmeting")
    return uit


def _server_naar_hoofd(hoofd: str, verschil: Dict[str, float],
                       p2s: Dict[Tuple[str, str], _Lijn]) -> Dict[str, Tuple[float, float, str]]:
    """Per server_id: (optelling naar hoofdklok, onzekerheid, bron)."""
    uit = {hoofd: (0.0, 0.0, "hoofdklok")}
    for sid in verschil:
        if sid in uit:
            continue
        # Zelfde pagina gemeten tegen beide servers: die pagina is de brug.
        beste = None
        for (pag, s1), l1 in p2s.items():
            if s1 != sid:
                continue
            l0 = p2s.get((pag, hoofd))
            if l0 is None:
                continue
            # hoofd = l0(p), sid = l1(p) => hoofd = sid + (l0.a - l1.a) bij helling ~1
            kand = (l0.a - l1.a, l0.onz + l1.onz, "pagina-brug")
            if beste is None or kand[1] < beste[1]:
                beste = kand
        if beste is None:
            # Alleen de systeemklok verbindt beide processen.
            beste = (verschil[sid] - verschil[hoofd], SYSTEEMKLOK_MS, "systeemklok")
        uit[sid] = beste
    return uit


# ====================================================================== opname
def _ankertijd(a: Dict[str, Any]) -> Tuple[Optional[float], str, bool]:
    """(paginatijd van het sample `nr` in ms, bron, latentie_bekend). Uit getOutputTimestamp:
    t = performanceTime + (ctx_frame/ctx_rate - contextTime) - outputLatency - invoerlatentie.
    Zonder bruikbare output-klok: ontvangsttijd in de hoofdthread (bovengrens)."""
    lat_bekend = a.get("in_lat_ms") is not None
    in_lat = float(a.get("in_lat_ms") or 0.0)
    ontv = a.get("perf_ontvangst")
    try:
        if a.get("ots_perf") and a.get("ctx_rate"):
            t = (float(a["ots_perf"]) + (float(a["ctx_frame"]) / float(a["ctx_rate"]) - float(a["ots_ctx"])) * 1000.0
                 - float(a.get("out_lat_ms") or 0.0) - in_lat)
            if ontv is None or (t <= float(ontv) + ANKER_MAX_TE_LAAT_MS and t >= float(ontv) - ANKER_MAX_OUDERDOM_MS):
                return t, "outputklok", lat_bekend
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        pass
    if ontv is not None:
        return float(ontv) - float(a.get("blok_ms") or 0.0) - in_lat, "ontvangsttijd", lat_bekend
    return None, "geen", lat_bekend


def _reeks_lijnen(ankers: List[Dict[str, Any]]) -> List[Tuple[float, Optional[_Lijn], bool]]:
    """Per deel van een reeks (gescheiden door breuk-ankers, d.w.z. pauzes in de opname):
    (begin_nr, paginatijd = lijn(nr), latentie_bekend). Een deel met genoeg spanne krijgt een
    eigen helling (klokdrift van de geluidskaart); kortere delen de mediane helling van de reeks."""
    ankers = sorted(ankers, key=lambda a: float(a["nr"]))
    delen: List[List[Dict[str, Any]]] = []
    for a in ankers:
        if a.get("breuk") or not delen:
            delen.append([a])
        else:
            delen[-1].append(a)
    punten_per_deel = []
    for deel in delen:
        punten = [(float(a["nr"]),) + _ankertijd(a) for a in deel]
        punten = [p for p in punten if p[1] is not None]
        if punten:
            bron = "outputklok" if any(p[2] == "outputklok" for p in punten) else "ontvangsttijd"
            punten = [p for p in punten if p[2] == bron]
        punten_per_deel.append((float(deel[0]["nr"]), punten))

    def lang_genoeg(pt):
        return len(pt) >= 2 and (max(p[0] for p in pt) - min(p[0] for p in pt)) * MS_PER_SAMPLE >= DRIFT_MIN_SPAN_MS

    hellingen = [_fit([p[0] for p in pt], [p[1] for p in pt], None)[1]
                 for _n, pt in punten_per_deel if pt and pt[0][2] == "outputklok" and lang_genoeg(pt)]
    reeks_helling = statistics.median(hellingen) if hellingen else MS_PER_SAMPLE

    gefit: List[Tuple[float, Optional[_Lijn], bool]] = []
    for n0, punten in punten_per_deel:
        if not punten:
            gefit.append((n0, None, False))
            continue
        bron = punten[0][2]
        xs, ys = [p[0] for p in punten], [p[1] for p in punten]
        vast = None if (bron == "outputklok" and lang_genoeg(punten)) else reeks_helling
        a, b, res = _fit(xs, ys, vast)
        if bron == "ontvangsttijd":
            # Ontvangst ligt altijd ná de opname: onderste omhullende; spreiding = onzekerheid.
            rest = [y - b * x for x, y in zip(xs, ys)]
            a, res = min(rest), max(rest) - min(rest)
        lat = all(p[3] for p in punten)
        onz = max(res, ANKER_JITTER_MS) + (0.0 if lat else LATENTIE_MARGE_MS)
        gefit.append((n0, _Lijn(a, b, onz, bron), lat))
    return gefit


# ====================================================================== hoofdfunctie
def bereken(regels: List[Dict[str, Any]], wav_samples: Dict[str, int],
            waarschuwingen: Optional[List[str]] = None) -> Dict[str, Any]:
    waarsch: List[str] = list(waarschuwingen or [])
    hoofd, verschil = _serverklokken(regels, waarsch)
    p2s = _pagina_naar_server(regels)
    s2h = _server_naar_hoofd(hoofd, verschil, p2s) if hoofd else {}

    def pagina_naar_hoofd(pagina: Optional[str]) -> Optional[Tuple[_Lijn, str]]:
        kand = []
        for (pag, sid), l in p2s.items():
            if pag != pagina or sid not in s2h:
                continue
            off, onz, bron = s2h[sid]
            kand.append((l.onz + onz, _Lijn(l.a + off, l.b, l.onz + onz, l.bron), bron))
        if not kand:
            return None
        _o, lijn, bron = min(kand, key=lambda k: k[0])
        return lijn, bron

    # -- per kanaal verzamelen
    kanalen = sorted({r["ch"] for r in regels if "ch" in r} | set(wav_samples))
    reeks_info: Dict[Tuple[str, int], Dict[str, Any]] = {}
    stukken: Dict[str, List[Dict[str, int]]] = {ch: [] for ch in kanalen}
    ankers: Dict[Tuple[str, int], List[Dict[str, Any]]] = {}
    stops: Dict[str, List[Dict[str, Any]]] = {ch: [] for ch in kanalen}
    pauzes: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for i, r in enumerate(regels):
        t, ch = r["t"], r.get("ch")
        if t == "reeks":
            reeks_info[(ch, int(r["reeks_nr"]))] = r
        elif t == "stuk":
            stukken[ch].append({"reeks": int(r["reeks_nr"]), "nr": int(r["nr"]), "wav": int(r["wav"]), "i": i})
        elif t == "anker":
            ankers.setdefault((ch, int(r["reeks_nr"])), []).append(r)
        elif t == "kanaal_stop":
            stops[ch].append({**r, "i": i})
        elif t == "pauze":
            pauzes[(r.get("pagina_id"), r.get("fase"), round(float(r.get("perf_ms", 0)), 1))] = r

    # -- lijnen per reeks: opnamenummer -> hoofdklok
    reeks_lijn: Dict[Tuple[str, int], List[Tuple[float, Optional[_Lijn], str]]] = {}
    for (ch, rn), info in reeks_info.items():
        delen = _reeks_lijnen(ankers.get((ch, rn), []))
        brug = pagina_naar_hoofd(info.get("pagina_id"))
        uit = []
        for n0, l, _lat in delen:
            if l is None or brug is None:
                uit.append((n0, None, "onbekend"))
                continue
            pb, bron = brug
            # hoofd = pb.a + pb.b * (l.a + l.b * nr)
            uit.append((n0, _Lijn(pb.a + pb.b * l.a, pb.b * l.b, l.onz + pb.onz, l.bron),
                        "systeemklok" if bron == "systeemklok" else "gemeten"))
        reeks_lijn[(ch, rn)] = uit

    def lijn_voor(ch: str, rn: int, nr: float, rechts: bool = True):
        delen = reeks_lijn.get((ch, rn)) or []
        if not delen:
            return None, "onbekend"
        begins = [d[0] for d in delen]
        # Een deel begint bij het ankernummer n0, dat gebroken kan zijn (browser 48 -> 16 kHz:
        # 42,67 per blok). Begin van een stuk (rechts): het deel met n0 <= nr. Einde van een
        # stuk (exclusief): het deel van het laatste sample, nr - 1.
        k = (bisect.bisect_right(begins, nr) if rechts else bisect.bisect_right(begins, nr - 1)) - 1
        k = max(k, 0)
        return delen[k][1], delen[k][2]

    # -- stukken (WAV-intervallen) opdelen op breuken en omrekenen
    ruw: Dict[str, List[Dict[str, Any]]] = {}
    for ch in kanalen:
        lengte = int(wav_samples.get(ch, 0))
        st = sorted([s for s in stukken[ch] if s["wav"] < lengte], key=lambda s: s["wav"])
        if len(st) < len(stukken[ch]):
            waarsch.append(f"{ch}: {len(stukken[ch]) - len(st)} stuk(ken) in het logboek zonder audio in de WAV "
                           f"(afgebroken schrijfactie), genegeerd")
        delen = []
        for j, s in enumerate(st):
            eind_wav = st[j + 1]["wav"] if j + 1 < len(st) else lengte
            n_a, n_b = s["nr"], s["nr"] + (eind_wav - s["wav"])
            # Alleen echte breuken splitsen: het eerste deel van een reeks begint bij het eerste
            # anker, dat na het eerste blok kan liggen (de worklet geeft de positie van het eerste
            # blok niet door) -- daarvóór is geen onderbreking.
            breuken = sorted({float(d[0]) for d in (reeks_lijn.get((ch, s["reeks"])) or [])[1:]
                              if n_a < d[0] < n_b})
            # eerste hele sample van het nieuwe deel: naar boven afronden (anker kan gebroken zijn)
            grenzen = [n_a] + [int(math.ceil(b - 1e-9)) for b in breuken] + [n_b]
            for x, y in zip(grenzen[:-1], grenzen[1:]):
                if y <= x:
                    continue
                l_a, bron_a = lijn_voor(ch, s["reeks"], x)
                l_b, _ = lijn_voor(ch, s["reeks"], y, rechts=False)
                delen.append({
                    "reeks": s["reeks"], "nr_van": x, "nr_tot": y, "log_i": s["i"],
                    "kanaal_van_ms": (s["wav"] + x - n_a) * MS_PER_SAMPLE,
                    "kanaal_tot_ms": (s["wav"] + y - n_a) * MS_PER_SAMPLE,
                    "_h_van": l_a(x) if l_a else None, "_h_tot": l_b(y) if l_b else None,
                    "onzekerheid_ms": round(max(l_a.onz, l_b.onz), 1) if (l_a and l_b) else None,
                    "bron": bron_a if l_a else "onbekend",
                    "_breuk": x != n_a,
                })
        ruw[ch] = delen

    alle_h = [d["_h_van"] for ds in ruw.values() for d in ds if d["_h_van"] is not None]
    nul = min(alle_h) if alle_h else None
    begin_utc = (nul + verschil[hoofd]) if (nul is not None and hoofd) else None

    def sessie(h):
        return None if (h is None or nul is None) else round(h - nul, 1)

    pauze_lijst = []
    for p in sorted(pauzes.values(), key=lambda r: float(r.get("perf_ms", 0))):
        brug = pagina_naar_hoofd(p.get("pagina_id"))
        pauze_lijst.append({"fase": p.get("fase"),
                            "sessie_ms": sessie(brug[0](float(p["perf_ms"]))) if brug else None})
    # Elk kanaal meldt de pauze zelf (in de browser een fractie van een ms uit elkaar): samenvoegen
    # op sessietijd, zoals pauze_vensters() -- niet start/eind over kanalen heen koppelen (dan
    # bleef het eerste venster open en werd alles daarna "pauze").
    vensters = [[v["sessie_van_ms"], v["sessie_tot_ms"]] for v in pauze_vensters({"pauzes": pauze_lijst})]

    def in_pauze(a, b) -> bool:
        if a is None or b is None:
            return False
        for s, e in vensters:
            if s is not None and s <= b and (e is None or e >= a):
                return True
        return False

    sessie_eind = max((sessie(d["_h_tot"]) for ds in ruw.values() for d in ds if d["_h_tot"] is not None),
                      default=None)
    uit_kanalen = {}
    for ch in kanalen:
        delen = ruw[ch]
        stukken_uit, onderbr, naden = [], [], []
        for d in delen:
            stukken_uit.append({k: d[k] for k in ("kanaal_van_ms", "kanaal_tot_ms", "onzekerheid_ms", "bron", "reeks",
                                                  "nr_van", "nr_tot")}
                               | {"sessie_van_ms": sessie(d["_h_van"]), "sessie_tot_ms": sessie(d["_h_tot"])})
            if d["kanaal_van_ms"] > 0:
                naden.append(round(d["kanaal_van_ms"], 3))
        if stukken_uit and stukken_uit[0]["sessie_van_ms"] is not None and stukken_uit[0]["sessie_van_ms"] > RAND_MS:
            onderbr.append({"soort": "nog_niet_gestart", "sessie_van_ms": 0.0,
                            "sessie_tot_ms": stukken_uit[0]["sessie_van_ms"], "kanaal_ms": 0.0,
                            "nauwkeurigheid": "berekend", "duur_ms": stukken_uit[0]["sessie_van_ms"]})
        for p, q, dp, dq in zip(stukken_uit[:-1], stukken_uit[1:], delen[:-1], delen[1:]):
            o = {"kanaal_ms": q["kanaal_van_ms"], "sessie_van_ms": p["sessie_tot_ms"], "sessie_tot_ms": q["sessie_van_ms"]}
            berekend = None if (p["sessie_tot_ms"] is None or q["sessie_van_ms"] is None) \
                else round(q["sessie_van_ms"] - p["sessie_tot_ms"], 1)
            if dp["reeks"] == dq["reeks"] and dq["nr_van"] > dp["nr_tot"]:
                samples = dq["nr_van"] - dp["nr_tot"]
                o.update(soort="ontbreekt", nauwkeurigheid="exact", samples=samples,
                         duur_ms=round(samples * MS_PER_SAMPLE, 3))
            elif dp["reeks"] == dq["reeks"]:
                o.update(soort="pauze" if in_pauze(o["sessie_van_ms"], o["sessie_tot_ms"]) else "opname_onderbroken",
                         nauwkeurigheid="berekend" if berekend is not None else "onbekend", duur_ms=berekend)
            else:
                gestopt = any(dp["log_i"] < s["i"] < dq["log_i"] for s in stops[ch])
                if berekend is None:
                    nauw = "onbekend"
                elif "systeemklok" in (p["bron"], q["bron"]):
                    nauw = "systeemklok"
                else:
                    nauw = "berekend"
                o.update(soort="gestopt_en_hervat" if gestopt else
                         ("pauze" if in_pauze(o["sessie_van_ms"], o["sessie_tot_ms"]) else "ontbreekt"),
                         nauwkeurigheid=nauw, duur_ms=berekend, reeks_wissel=True)
            if berekend is not None and berekend < -max(p["onzekerheid_ms"] or 0, q["onzekerheid_ms"] or 0):
                waarsch.append(f"{ch}: stukken overlappen {-berekend:.0f} ms in sessietijd op kanaaltijd "
                               f"{q['kanaal_van_ms']:.0f} ms (klokfout?)")
            onderbr.append(o)
        if stukken_uit and sessie_eind is not None and stukken_uit[-1]["sessie_tot_ms"] is not None \
                and sessie_eind - stukken_uit[-1]["sessie_tot_ms"] > RAND_MS:
            reden = stops[ch][-1].get("reden") if stops[ch] else None
            onderbr.append({"soort": "gestopt", "sessie_van_ms": stukken_uit[-1]["sessie_tot_ms"],
                            "sessie_tot_ms": sessie_eind, "kanaal_ms": stukken_uit[-1]["kanaal_tot_ms"],
                            "nauwkeurigheid": "berekend", "reden": reden,
                            "duur_ms": round(sessie_eind - stukken_uit[-1]["sessie_tot_ms"], 1)})
        uit_kanalen[ch] = {"stukken": stukken_uit, "onderbrekingen": onderbr, "naden_ms": naden,
                           "wav_samples": int(wav_samples.get(ch, 0))}

    invoer = json.dumps({"regels": regels, "wav": wav_samples}, sort_keys=True, ensure_ascii=False)
    uitkomst = {"versie": VERSIE, "begin_utc_ms": round(begin_utc, 1) if begin_utc is not None else None,
                "sessie_eind_ms": sessie_eind, "kanalen": uit_kanalen, "pauzes": pauze_lijst,
                "waarschuwingen": waarsch}
    uitkomst["invoer_sha256"] = hashlib.sha256(invoer.encode("utf-8")).hexdigest()
    uitkomst["tijdlijn_sha256"] = hashlib.sha256(
        json.dumps(uitkomst, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return uitkomst


# ====================================================================== opvragen
# Grenzen. Een stuk WAV beslaat op kanaaltijd [kanaal_van_ms, kanaal_tot_ms]. Op een naad
# (onderbreking) is kanaaltijd T zowel het EIND van het stuk ervoor als het BEGIN van het stuk
# erna, maar op sessietijd liggen die twee ver uiteen. Daarom zegt elke omzetting welke grens
# bedoeld is:
#   grens="begin": T is het begin van iets (een sample, het begin van een segment)
#                  -> het stuk met van <= T < tot  (het laatste stuk ook bij T == tot)
#   grens="eind":  T is het einde van iets (het einde van een segment, exclusief)
#                  -> het stuk met van < T <= tot  (het eerste stuk ook bij T == van)
# Een segment [a, b) zet je om met a als "begin" en b als "eind"; dan valt een segment dat op
# de naad eindigt vóór de onderbreking, en een segment dat op de naad begint erna.
GRENZEN = ("begin", "eind")


def _in_stuk(van: float, tot: float, t: float, grens: str, eerste: bool, laatste: bool) -> bool:
    if grens == "begin":
        return van <= t < tot or (laatste and t == tot)
    return van < t <= tot or (eerste and t == van)


def _stuk_index(stukken: List[Dict[str, Any]], t: float, grens: str, van_k: str, tot_k: str) -> Optional[int]:
    if grens not in GRENZEN:
        raise ValueError(f"grens moet 'begin' of 'eind' zijn, niet {grens!r}")
    n = len(stukken)
    for i, s in enumerate(stukken):
        if s[van_k] is None or s[tot_k] is None:
            continue
        if _in_stuk(s[van_k], s[tot_k], t, grens, i == 0, i == n - 1):
            return i
    return None


def _lineair(s: Dict[str, Any], t: float, van_k: str, tot_k: str, naar_van: str, naar_tot: str) -> float:
    span = s[tot_k] - s[van_k]
    f = (t - s[van_k]) / span if span else 0.0
    return round(s[naar_van] + f * (s[naar_tot] - s[naar_van]), 1)


def kanaal_naar_sessie(tl: Dict[str, Any], ch: str, kanaal_ms: float,
                       grens: str = "begin") -> Tuple[Optional[float], Optional[float]]:
    """(sessietijd, onzekerheid) voor een moment in de WAV van het kanaal; (None, None) als
    het moment buiten de WAV valt of de sessietijd van dat stuk onbekend is."""
    stukken = tl["kanalen"].get(ch, {}).get("stukken", [])
    i = _stuk_index(stukken, kanaal_ms, grens, "kanaal_van_ms", "kanaal_tot_ms")
    if i is None:
        return None, None
    s = stukken[i]
    if s["sessie_van_ms"] is None or s["sessie_tot_ms"] is None:
        return None, None
    return _lineair(s, kanaal_ms, "kanaal_van_ms", "kanaal_tot_ms", "sessie_van_ms", "sessie_tot_ms"), \
        s["onzekerheid_ms"]


def kanaal_interval_naar_sessie(tl: Dict[str, Any], ch: str, van_ms: float, tot_ms: float) -> Dict[str, Any]:
    """Een interval [van, tot) op kanaaltijd -> sessietijd, met de grenzen zoals hierboven.

    {"sessie_van_ms", "sessie_tot_ms", "onzekerheid_ms", "bron", "over_onderbreking"}.
    bron: herkomst van het stuk (gemeten/systeemklok/onbekend). over_onderbreking: de
    onderbrekingen die BINNEN het interval vallen (een segment over een naad heen: hoort niet
    voor te komen sinds Ververs op naden knipt, maar wordt nooit stil gladgestreken)."""
    stukken = tl["kanalen"].get(ch, {}).get("stukken", [])
    tot_ms = max(tot_ms, van_ms)
    grens_tot = "eind" if tot_ms > van_ms else "begin"   # punt (markering): beide als begin
    i = _stuk_index(stukken, van_ms, "begin", "kanaal_van_ms", "kanaal_tot_ms")
    j = _stuk_index(stukken, tot_ms, grens_tot, "kanaal_van_ms", "kanaal_tot_ms")
    uit: Dict[str, Any] = {"sessie_van_ms": None, "sessie_tot_ms": None, "onzekerheid_ms": None,
                           "bron": "onbekend", "over_onderbreking": []}
    if i is None or j is None:
        uit["bron"] = "buiten_opname"
        return uit
    a, b = stukken[i], stukken[j]
    if j > i:
        onderbr = tl["kanalen"][ch].get("onderbrekingen", [])
        uit["over_onderbreking"] = [o["soort"] for o in onderbr
                                    if a["kanaal_tot_ms"] <= o.get("kanaal_ms", -1) <= b["kanaal_van_ms"]
                                    and o["soort"] not in ("nog_niet_gestart", "gestopt")]
    bronnen = {stukken[k]["bron"] for k in range(i, j + 1)}
    uit["bron"] = "onbekend" if "onbekend" in bronnen else ("systeemklok" if "systeemklok" in bronnen
                                                            else next(iter(bronnen)))
    if a["sessie_van_ms"] is None or b["sessie_tot_ms"] is None:
        uit["bron"] = "onbekend"
        return uit
    uit["sessie_van_ms"] = _lineair(a, van_ms, "kanaal_van_ms", "kanaal_tot_ms", "sessie_van_ms", "sessie_tot_ms")
    uit["sessie_tot_ms"] = _lineair(b, tot_ms, "kanaal_van_ms", "kanaal_tot_ms", "sessie_van_ms", "sessie_tot_ms")
    uit["onzekerheid_ms"] = max(stukken[k]["onzekerheid_ms"] or 0.0 for k in range(i, j + 1))
    return uit


def sessie_naar_kanaal(tl: Dict[str, Any], ch: str, sessie_ms: float, grens: str = "begin") -> Dict[str, Any]:
    """{"kanaal_ms": ..} of {"onderbreking": soort} ("buiten" vóór/na het kanaal of als de
    sessietijd van de stukken onbekend is)."""
    kan = tl["kanalen"].get(ch, {})
    stukken = kan.get("stukken", [])
    i = _stuk_index(stukken, sessie_ms, grens, "sessie_van_ms", "sessie_tot_ms")
    if i is not None:
        return {"kanaal_ms": _lineair(stukken[i], sessie_ms, "sessie_van_ms", "sessie_tot_ms",
                                      "kanaal_van_ms", "kanaal_tot_ms")}
    for o in kan.get("onderbrekingen", []):
        if o.get("sessie_van_ms") is not None and o.get("sessie_tot_ms") is not None \
                and o["sessie_van_ms"] <= sessie_ms <= o["sessie_tot_ms"]:
            return {"onderbreking": o["soort"]}
    return {"onderbreking": "buiten"}


def sessie_interval_naar_kanaal(tl: Dict[str, Any], ch: str, van_ms: float, tot_ms: float) -> List[Dict[str, Any]]:
    """Welke stukken WAV van dit kanaal in het sessie-interval [van, tot) vallen:
    [{"sessie_van_ms", "sessie_tot_ms", "kanaal_van_ms", "kanaal_tot_ms"}], op volgorde. Wat
    er niet in staat is een onderbreking (of tijd onbekend). Voor afspelen op sessietijd."""
    uit = []
    for s in tl["kanalen"].get(ch, {}).get("stukken", []):
        if s["sessie_van_ms"] is None or s["sessie_tot_ms"] is None:
            continue
        a, b = max(van_ms, s["sessie_van_ms"]), min(tot_ms, s["sessie_tot_ms"])
        if b <= a:
            continue
        uit.append({"sessie_van_ms": a, "sessie_tot_ms": b,
                    "kanaal_van_ms": _lineair(s, a, "sessie_van_ms", "sessie_tot_ms", "kanaal_van_ms", "kanaal_tot_ms"),
                    "kanaal_tot_ms": _lineair(s, b, "sessie_van_ms", "sessie_tot_ms", "kanaal_van_ms", "kanaal_tot_ms")})
    return uit


def kanaal_intervallen_naar_sessie(tl: Dict[str, Any], ch: str,
                                   intervallen: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Intervallen op kanaaltijd (bv. spraakstukken uit de audio) -> sessietijd, geknipt op de
    naden: een stuk dat over een naad loopt, wordt twee stukken (de onderbreking ertussen is
    geen spraak). Delen zonder bekende sessietijd vallen weg."""
    uit = []
    for s in tl["kanalen"].get(ch, {}).get("stukken", []):
        if s["sessie_van_ms"] is None or s["sessie_tot_ms"] is None:
            continue
        for a, b in intervallen:
            a2, b2 = max(a, s["kanaal_van_ms"]), min(b, s["kanaal_tot_ms"])
            if b2 <= a2:
                continue
            uit.append((_lineair(s, a2, "kanaal_van_ms", "kanaal_tot_ms", "sessie_van_ms", "sessie_tot_ms"),
                        _lineair(s, b2, "kanaal_van_ms", "kanaal_tot_ms", "sessie_van_ms", "sessie_tot_ms")))
    return sorted(uit)


def pauze_vensters(tl: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Bewuste pauzes van de sessie: [{"sessie_van_ms", "sessie_tot_ms"}] (tot None = nog
    gepauzeerd of einde onbekend). Een pauze geldt voor de hele sessie, niet per kanaal: elk
    kanaal meldt hem, de vroegste start en laatste eind per pauze tellen."""
    vensters: List[List[Optional[float]]] = []
    bekend = [p for p in tl.get("pauzes", []) if p.get("sessie_ms") is not None]
    for p in sorted(bekend, key=lambda p: (p["sessie_ms"], p["fase"] != "start")):
        if p["fase"] == "start":
            if vensters and (vensters[-1][1] is None or p["sessie_ms"] <= vensters[-1][1]):
                vensters[-1][0] = min(vensters[-1][0], p["sessie_ms"])
            else:
                vensters.append([p["sessie_ms"], None])
        elif p["fase"] == "eind" and vensters:
            vensters[-1][1] = max(vensters[-1][1] or p["sessie_ms"], p["sessie_ms"])
    return [{"sessie_van_ms": a, "sessie_tot_ms": b} for a, b in vensters]


def zonder_logboek(wav_samples: Dict[str, int]) -> Dict[str, Any]:
    """Tijdlijn voor een sessie zonder tijdlijnlogboek (opname van vóór de tijdlijn): elk
    kanaal één stuk, sessietijd = kanaaltijd (aangenomen: alle kanalen tegelijk gestart).
    bron "kanaaltijd" en onzekerheid None maken zichtbaar dat dit niet gemeten is."""
    kanalen = {}
    for ch, n in wav_samples.items():
        ms = round(n * MS_PER_SAMPLE, 3)
        kanalen[ch] = {"stukken": [{"kanaal_van_ms": 0.0, "kanaal_tot_ms": ms, "sessie_van_ms": 0.0,
                                    "sessie_tot_ms": ms, "onzekerheid_ms": None, "bron": "kanaaltijd",
                                    "reeks": None, "nr_van": 0, "nr_tot": n}],
                       "onderbrekingen": [], "naden_ms": [], "wav_samples": n}
    return {"versie": VERSIE, "begin_utc_ms": None,
            "sessie_eind_ms": max((k["stukken"][0]["sessie_tot_ms"] for k in kanalen.values()), default=0.0),
            "kanalen": kanalen, "pauzes": [], "waarschuwingen": ["geen tijdlijnlogboek: sessietijd = kanaaltijd"],
            "invoer_sha256": None, "tijdlijn_sha256": None, "zonder_logboek": True}


def tijdas(tl: Dict[str, Any], ch: str) -> Dict[str, Any]:
    """Wat er op elk moment van de sessie met dit kanaal is, zonder gaten in de as:
    {"vakken": [{"soort", "sessie_van_ms", "sessie_tot_ms", ...}], "tijd_onbekend": [...]}.

    soort "opgenomen" = er is audio (die kan stil zijn: opgenomen stilte; of er spraak in zit
    volgt uit de audio, niet uit de tijdlijn). Andere soorten = een onderbreking (ontbreekt,
    pauze, opname_onderbroken, gestopt_en_hervat, nog_niet_gestart, gestopt) met hun
    nauwkeurigheid. Stukken zonder bekende sessietijd staan apart in tijd_onbekend: die horen
    nergens op de as."""
    kan = tl["kanalen"].get(ch, {})
    vakken, onbekend = [], []
    for s in kan.get("stukken", []):
        if s["sessie_van_ms"] is None or s["sessie_tot_ms"] is None:
            onbekend.append({"kanaal_van_ms": s["kanaal_van_ms"], "kanaal_tot_ms": s["kanaal_tot_ms"],
                             "reeks": s.get("reeks")})
            continue
        vakken.append({"soort": "opgenomen", "sessie_van_ms": s["sessie_van_ms"], "sessie_tot_ms": s["sessie_tot_ms"],
                       "kanaal_van_ms": s["kanaal_van_ms"], "kanaal_tot_ms": s["kanaal_tot_ms"],
                       "onzekerheid_ms": s["onzekerheid_ms"], "bron": s["bron"]})
    for o in kan.get("onderbrekingen", []):
        if o.get("sessie_van_ms") is None or o.get("sessie_tot_ms") is None:
            continue
        vakken.append({"soort": o["soort"], "sessie_van_ms": o["sessie_van_ms"], "sessie_tot_ms": o["sessie_tot_ms"],
                       "nauwkeurigheid": o.get("nauwkeurigheid"), "duur_ms": o.get("duur_ms"),
                       "kanaal_ms": o.get("kanaal_ms")})
    vakken.sort(key=lambda v: (v["sessie_van_ms"], v["soort"] != "opgenomen"))
    return {"vakken": vakken, "tijd_onbekend": onbekend}


def volgorde(a: Tuple[Optional[float], Optional[float]], b: Tuple[Optional[float], Optional[float]]) -> str:
    """'voor' / 'na' / 'onzeker' voor twee (sessietijd, onzekerheid)-paren."""
    if a[0] is None or b[0] is None:
        return "onzeker"
    marge = (a[1] or 0.0) + (b[1] or 0.0)
    if a[0] + marge < b[0]:
        return "voor"
    if b[0] + marge < a[0]:
        return "na"
    return "onzeker"
