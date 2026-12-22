"""Spraakdetectie voor de batch-paden, met frisse VAD-toestand per kort stuk.

Waarom (bewezen 2026-11-15, live YouTube-test + offline reproductie):
faster-whisper's vad_filter draait Silero-VAD één keer over de hele invoer, en
Silero heeft een recurrente toestand. Na een lange periode muziek of zacht geluid
raakt die "verdoofd" en mist hij de spraak die volgt. Zelfde audio (305-316 s):
spraakkans 0.0 met 200 s voorafgaande context, 0.3-0.75 met 10 s context. Een
lagere drempel hielp niet (0.25 vond nog niets). Het refresh-pad (VAD over het
hele bestand) miste daardoor meer dan het incrementele pad (VAD per venster).

Daarom: de spraakkans per frame (32 ms) wordt berekend in korte, overlappende stukken
(elk stuk begint met een frisse toestand) en per frame telt de hoogste kans. Pas daarna
bepaalt één doorlopende start/stop-logica waar spraak begint en eindigt. De
uitkomst gaat als clip_timestamps naar faster-whisper i.p.v. vad_filter. Bijkomend:
faster-whisper plakt de spraakstukken dan niet meer aan elkaar -- dat aaneenplakken
was de oorzaak van tijdstempels die over stiltes heen liepen (zie segment_split.py).


Waarom samenvoegen per frame en niet per spraakstuk (2026-12-07, sessie 1f31af74, door de
gebruiker naluisterend bevestigd): eerst liep de start/stop-logica per stuk van 10 s.
Silero sluit spraak pas na 2 s stilte af, dus aan het eind van elk stuk bleef valse
"spraak" openstaan, en daarom telden de laatste 2,5 s van elk stuk niet mee. Echte spraak
die alleen dáár gezien werd, viel weg ("Listen closely. Take a", 93,2-94,9 s: kans
0,4-0,8 in stuk [85,95], < 0,35 in het koude stuk [90,100]). Kansen per frame hebben geen
openstaand einde, dus er hoeft niets weggegooid te worden.

De kansfunctie is injecteerbaar zodat de logica zonder model te testen is.
"""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence, Tuple

SR = 16000
FRAME = 512          # samples per Silero-kans (32 ms)
CHUNK_FRAMES = 312   # ~10 s per stuk
# ~1,25 s opschuiven: elk frame wordt in ~8 stukken beoordeeld. Silero is gevoelig voor waar
# een stuk begint: een zacht kort woord ("Bencil.", yt4 216 s) haalde bij 2,5 en 5 s
# opschuiven 0,33 en bij 1,25 s 0,41. Kost ~12 ms CPU per seconde audio.
HOP_FRAMES = 39
# Zelfde samenvoeggedrag als faster-whisper's eigen VadOptions-default
# (min_silence_duration_ms=2000): spraak met < 2 s ertussen is één clip.
MERGE_GAP_S = 2.0
# Silero heeft aan het begin van de invoer (frisse toestand) een fractie van een
# seconde nodig om spraak te herkennen. Begint de spraak direct bij de venstergrens,
# dan start de eerste clip midden in een woord en slaat Whisper het hele eerste stuk
# over (bewezen 2026-11-15: venster 238.05-253.78 s, VAD-start 0.53 s terwijl de spraak
# op 0 s begon -> 1 van 11 zinnen; zelfde venster vanaf 0 s -> alle 11). Midden in het
# venster speelt dit niet: daar heeft het overlappende vorige stuk de toestand al warm.
EDGE_SNAP_S = 1.0  # begint de eerste clip binnen deze tijd na het begin: vanaf 0
# Drempels en marge als faster-whisper's VadOptions.
VAD_THRESHOLD = 0.5
NEG_THRESHOLD_OFFSET = 0.15  # spraak stopt pas onder (drempel - dit)
# Kort (VadOptions: 2 s), zodat een pauze niet als spraak telt: anders lieten het hervatten
# en de dekkingscontrole Whisper stilte decoderen, en dat geeft verzonnen tekst.
# clips_from_speech() voegt pauzes < MERGE_GAP_S weer samen voor het decoderen.
MIN_SILENCE_S = 0.3
SPEECH_PAD_S = 0.4

ProbsFn = Callable[["object"], Sequence[float]]  # audio-stuk -> spraakkans per frame


def _silero_probs(chunk):
    import numpy as np
    from faster_whisper.vad import get_vad_model

    pad = -len(chunk) % FRAME
    return get_vad_model()(np.pad(chunk, (0, pad))).ravel().tolist()


def merge_intervals(intervals: List[Tuple[float, float]], max_gap: float = MERGE_GAP_S) -> List[Tuple[float, float]]:
    """Vereniging van (start, eind)-intervallen; gaten < max_gap worden gedicht."""
    out: List[Tuple[float, float]] = []
    for s, e in sorted(intervals):
        if e <= s:
            continue
        if out and s - out[-1][1] < max_gap:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def frame_probs(audio, probs_fn: Optional[ProbsFn] = None) -> List[float]:
    """Spraakkans per frame: de hoogste uit alle overlappende stukken."""
    fn = probs_fn or _silero_probs
    total = -(-len(audio) // FRAME)
    probs = [0.0] * total
    off = 0
    while off < total:
        chunk = audio[off * FRAME:(off + CHUNK_FRAMES) * FRAME]
        for i, p in enumerate(fn(chunk), start=off):
            if p > probs[i]:
                probs[i] = p
        if off + CHUNK_FRAMES >= total:
            break
        off += HOP_FRAMES
    return probs


def intervals_from_probs(probs: Sequence[float], duration_s: float,
                         threshold: float = VAD_THRESHOLD,
                         pad_s: float = SPEECH_PAD_S) -> List[Tuple[float, float]]:
    """Start/stop-logica van Silero (zoals faster-whisper's get_speech_timestamps, zonder
    maximumduur en met een korte MIN_SILENCE_S): start bij kans >= threshold, stop na MIN_SILENCE_S onder de lage
    drempel, daarna pad_s marge aan beide kanten."""
    frame_s = FRAME / SR
    neg = max(threshold - NEG_THRESHOLD_OFFSET, 0.01)
    raw: List[Tuple[float, float]] = []
    start = silence = None
    for i, p in enumerate(probs):
        t = i * frame_s
        if p >= threshold:
            silence = None
            if start is None:
                start = t
        elif p < neg and start is not None:
            if silence is None:
                silence = t
            if t - silence >= MIN_SILENCE_S:
                raw.append((start, silence))
                start = silence = None
    if start is not None:
        raw.append((start, duration_s))
    return merge_intervals([(max(0.0, s - pad_s), min(duration_s, e + pad_s))
                            for s, e in raw], max_gap=0.0)


def speech_intervals(audio, threshold: Optional[float] = None,
                     probs_fn: Optional[ProbsFn] = None) -> List[Tuple[float, float]]:
    """De gedetecteerde spraak in seconden (absoluut in `audio`), gesorteerd en disjunct.
    clips_from_speech() voegt dit samen tot decodeer-clips; uncovered_tails() heeft
    juist dit nodig om echte spraak van stilte binnen een clip te onderscheiden."""
    return intervals_from_probs(frame_probs(audio, probs_fn), len(audio) / SR,
                                VAD_THRESHOLD if threshold is None else threshold)


def clips_from_speech(speech: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    clips = merge_intervals(speech)
    # Spraak die bij de venstergrens begint: clip vanaf 0 (zie EDGE_SNAP_S).
    if clips and 0.0 < clips[0][0] < EDGE_SNAP_S:
        clips[0] = (0.0, clips[0][1])
    return clips


# Upstream-workaround (faster-whisper 1.2.1 / openai-whisper, _split_segments_by_timestamps):
# eindigt Whispers uitvoer op één losse tijdstempel, dan neemt de decoder aan "na de
# laatste tijdstempel geen spraak meer" en springt naar het EINDE van de clip -- de rest
# wordt nooit gedecodeerd. Bewezen 2026-11-15 (venster 270.9-291.7 s): 1 zin, daarna
# seek 0 -> 20.73 s; opnieuw decoderen vanaf 2.76 s gaf de 'gemiste' zinnen gewoon terug.
# Daarom beslist de AUDIO (onze VAD) of er na de laatste tekst nog spraak is, niet de gok
# van het model: zo'n onbedekte staart wordt opnieuw gedecodeerd.
# Criterium = gedetecteerde SPRAAK na de laatste tekst, niet "er is nog clip over": een
# clip bevat ook stilte (VAD-marge, samengevoegde pauzes < 2 s) en die decoderen leverde
# hallucinaties op ("Altyazı M.K.", "İzlediğiniz için teşekkür...", "Oldu." -- dat laatste
# kwam in de definitieve tekst, suite 2026-11-15 19:xx).
# Drempel boven Silero's speech_pad_ms (400 ms): elk spraakstuk loopt zoveel door na het
# laatste woord, zonder dat er iets gemist is.
RESUME_MIN_SPEECH_S = 1.0  # minder gedetecteerde spraak na de laatste tekst: niet hervatten


def speech_after(speech: List[Tuple[float, float]], t0: float, t1: float) -> float:
    """Seconden gedetecteerde spraak binnen (t0, t1)."""
    return sum(max(0.0, min(e, t1) - max(s, t0)) for s, e in speech)


def uncovered_tails(clips: List[Tuple[float, float]], spans: List[Tuple[float, float]],
                    speech: List[Tuple[float, float]],
                    min_speech_s: float = RESUME_MIN_SPEECH_S) -> List[Tuple[float, float]]:
    """Per decodeer-clip: (laatste tekst-eind, clip-eind) als daarin >= min_speech_s
    gedetecteerde spraak zit (spans = (start, eind) van segmenten; speech = de ruwe
    VAD-spraak uit speech_intervals(); alles absolute tijden). Een clip zonder enige
    tekst levert niets op: opnieuw decoderen van precies dezelfde clip geeft
    (temperatuur 0) dezelfde uitkomst, dat is geen overgeslagen staart."""
    tails: List[Tuple[float, float]] = []
    for s, e in clips:
        ends = [se for ss, se in spans if ss < e and se > s]
        if not ends:
            continue
        covered = max(ends)
        if speech_after(speech, covered, e) >= min_speech_s:
            tails.append((covered, e))
    return tails


# --- Dekkingscontrole (ontwerpplan "geen stille audioverliezen", 2026-11-15) ---
# Silero op de standaarddrempel (0.5) bepaalt wat Whisper hoort, en mist korte uitingen
# tegen een achtergrond (bewezen: "İstanbulluyum"/"Bencil" over geroezemoes, spraak over
# intromuziek -- door de gebruiker naluisterend bevestigd). Daarom een tweede, ruimere
# VAD-pass als spraak-AANWIJZING: elk stuk aanwijzing zonder tekst wordt apart
# gedecodeerd. Drempel 0.35 gekozen op offline evaluatie (yt4 + muziek + FLEURS): haalde
# alle bevestigde missers terug; 0.25 voegde niets toe behalve hallucinatie-kandidaten.
# Nog NIET gevalideerd op echte gehoor-audio (laag 3) -- daarom instelbaar.
COVERAGE_VAD_THRESHOLD = 0.35
COVERAGE_MIN_S = 0.6        # kortere onbedekte aanwijzing: niet opnieuw decoderen
COVERAGE_TEXT_TOL_S = 0.3   # tekst "dekt" ook zoveel ervoor/erna (woordgrenzen zijn onscherp)
# Een stuk dat aan bestaande tekst grenst, telt alleen met zoveel ECHTE spraak (zonder de
# VAD-marge) erin. Anders wordt de uitklank van een al uitgeschreven woord apart gedecodeerd
# (door de gebruiker beluisterd, 2026-12-07: "Bitcoin" -> "coin.", "Stop" -> "Hope.").
COVERAGE_MIN_VOICED_S = 0.3
COVERAGE_PAD_S = 0.2        # marge rond een onbedekt stuk bij het opnieuw decoderen


def coverage_clips(regions: List[Tuple[float, float]], spans: List[Tuple[float, float]],
                   duration_s: float) -> List[Tuple[float, float]]:
    """Wat er per onbedekt stuk opnieuw gedecodeerd wordt. Grenst het aan tekst, dan tot
    aan die tekst: de tolerantie bepaalt of een stuk telt, niet waar het begint. Anders
    wordt het eerste woord aangesneden ("Nereye götürürdüm?", yt4)."""
    def pad(edge, text_edges):
        near = any(abs(abs(edge - t) - COVERAGE_TEXT_TOL_S) < 0.01 for t in text_edges)
        return COVERAGE_TEXT_TOL_S if near else COVERAGE_PAD_S
    return merge_intervals(
        [(max(0.0, a - pad(a, [e for _, e in spans if e <= a])),
          min(duration_s, b + pad(b, [s for s, _ in spans if s >= b]))) for a, b in regions], max_gap=0.0)


def uncovered_regions(evidence: List[Tuple[float, float]], spans: List[Tuple[float, float]],
                      min_s: float = COVERAGE_MIN_S,
                      tol_s: float = COVERAGE_TEXT_TOL_S,
                      voiced: Optional[List[Tuple[float, float]]] = None) -> List[Tuple[float, float]]:
    """Stukken spraak-aanwijzing (evidence) waar geen tekst (spans, verruimd met tol_s)
    overheen ligt, van minstens min_s. Begin, midden en staart tellen allemaal.
    voiced: dezelfde spraak zonder VAD-marge, zie COVERAGE_MIN_VOICED_S."""
    covered = merge_intervals([(s - tol_s, e + tol_s) for s, e in spans], max_gap=0.0)
    out: List[Tuple[float, float]] = []
    for s, e in evidence:
        pieces = [(s, e)]
        for cs, ce in covered:
            nxt = []
            for ps, pe in pieces:
                if ce <= ps or cs >= pe:
                    nxt.append((ps, pe))
                    continue
                if cs > ps:
                    nxt.append((ps, cs))
                if ce < pe:
                    nxt.append((ce, pe))
            pieces = nxt
        for ps, pe in pieces:
            if pe - ps < min_s:
                continue
            touches_text = (ps, pe) != (s, e)
            if touches_text and voiced is not None and speech_after(voiced, ps, pe) < COVERAGE_MIN_VOICED_S:
                continue
            out.append((ps, pe))
    return out


# --- Dekkingsstukken samenvoegen + beveiliging (alleen Ververs, 2026-12-22) ---
# Oorzaakanalyse docs/reviews/2026-12-22-rca-zachte-spraak.md: zachte, afgewende spraak
# ("…heel stroperig, kijk je mee in de logs?") viel in losse dekkingsstukken van ~1 s uiteen;
# het eind werd afgekapt en ertussen bleef een onzichtbaar gat. Gevalideerd in
# docs/reviews/2026-12-22-rca-validatie-variant2.md (0 geaccepteerde regels gewijzigd, geen
# uiting stil verloren). Alleen de dekkingspass; de hoofdpass en wat Whisper daar hoort blijven
# gelijk, en de uitvoer blijft altijd aandacht.
COVERAGE_MERGE_VERSION = "dekking-samen-1"
BAND_HZ = (300, 3400)           # spraakbereik voor de energie-aanwijzing
BAND_SMOOTH_FRAMES = 8          # 256 ms
BAND_FLOOR_WIN_S = 30.0         # ruisvloer = 20e percentiel binnen +-30 s
BAND_FLOOR_PCT = 20
BAND_FLOOR_MIN_DB = -85.0
BAND_ACTIVE_DB = 6.0            # actief = >= vloer + 6 dB
BAND_GAP_S = 0.3                # kortere gaten in de activiteit dichten
BAND_MIN_S = 0.5                # kortere activiteit telt niet
COVERAGE_EXTEND_MAX_S = 3.0     # een dekkingsstuk hooguit zoveel per kant verlengen
COVERAGE_TEXT_MARGIN_S = 0.05   # verlengen stopt zoveel vóór bestaande tekst
# Beveiliging: een oorspronkelijk dekkingsstuk is na het samengevoegde decoderen niet afgedekt
# als er nog zoveel echte spraak (zonder VAD-marge) zonder tekst in ligt, of de helft van het stuk.
COVERAGE_LEFT_VOICED_S = 0.1
COVERAGE_LEFT_FRACTION = 0.5
COVERAGE_DUP_WINDOW_S = 1.0     # apart gedecodeerde tekst die hier al staat = dubbel
COVERAGE_PLACEHOLDER_GAP_S = 0.5  # aandachtspunten dichterbij dan dit worden er één


def coverage_merge_settings() -> dict:
    """Herkomst: de instellingen waarmee Ververs dekkingsstukken samenvoegt en beveiligt."""
    return {"versie": COVERAGE_MERGE_VERSION, "vad_drempel": COVERAGE_VAD_THRESHOLD,
            "samenvoeg_gat_s": MERGE_GAP_S, "verleng_max_s": COVERAGE_EXTEND_MAX_S,
            "spraakbereik_hz": list(BAND_HZ), "vloer_percentiel": BAND_FLOOR_PCT,
            "vloer_venster_s": BAND_FLOOR_WIN_S, "vloer_min_db": BAND_FLOOR_MIN_DB,
            "actief_boven_vloer_db": BAND_ACTIVE_DB, "beveiliging": True,
            "beveiliging_spraak_s": COVERAGE_LEFT_VOICED_S, "beveiliging_fractie": COVERAGE_LEFT_FRACTION,
            "dubbel_venster_s": COVERAGE_DUP_WINDOW_S}


def speech_band_activity(audio) -> List[Tuple[float, float]]:
    """Stukken met energie in het spraakbereik boven de lokale ruisvloer (s). Alleen een
    aanwijzing waar een dekkingsstuk mag doorlopen; nooit zelf een reden om te decoderen."""
    import numpy as np

    n = len(audio) // FRAME
    if n < 2:
        return []
    x = np.asarray(audio[:n * FRAME], dtype=np.float32).reshape(n, FRAME)
    spec = np.abs(np.fft.rfft(x * np.hanning(FRAME), axis=1)) ** 2
    f = np.fft.rfftfreq(FRAME, 1 / SR)
    p = spec[:, (f >= BAND_HZ[0]) & (f < BAND_HZ[1])].sum(1) / FRAME ** 2
    p = np.convolve(p, np.ones(BAND_SMOOTH_FRAMES) / BAND_SMOOTH_FRAMES, mode="same")
    db = 10 * np.log10(p + 1e-14)
    fs = FRAME / SR
    blk, half = int(1.0 / fs), int(BAND_FLOOR_WIN_S / fs)
    floor = np.empty(n)
    for i in range(0, n, blk):
        floor[i:i + blk] = max(np.percentile(db[max(0, i - half):i + half], BAND_FLOOR_PCT), BAND_FLOOR_MIN_DB)
    on = db >= floor + BAND_ACTIVE_DB
    out: List[Tuple[float, float]] = []
    start = None
    for i, v in enumerate(on):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start * fs, i * fs))
            start = None
    if start is not None:
        out.append((start * fs, n * fs))
    return [(s, e) for s, e in merge_intervals(out, max_gap=BAND_GAP_S) if e - s >= BAND_MIN_S]


def merged_coverage_clips(regions: List[Tuple[float, float]], spans: List[Tuple[float, float]],
                          duration_s: float, activity: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Variant van coverage_clips(): elk stuk loopt door zolang er energie in het spraakbereik
    is (hooguit COVERAGE_EXTEND_MAX_S per kant, nooit over bestaande tekst heen), en stukken die
    minder dan MERGE_GAP_S uit elkaar liggen zonder tekst ertussen worden één clip. Zo hoort
    Whisper een afgewende zin als één uiting in plaats van losse snippers met afgekapt eind."""
    text = sorted(spans)
    clips: List[Tuple[float, float]] = []
    for a, b in regions:
        lo = max([e for _, e in text if e <= a + 1e-6], default=0.0) + COVERAGE_TEXT_MARGIN_S
        hi = min([s for s, _ in text if s >= b - 1e-6], default=duration_s) - COVERAGE_TEXT_MARGIN_S
        nb = b
        for s, e in activity:
            if s <= nb + BAND_GAP_S and e > nb:
                nb = e
        na = a
        for s, e in reversed(activity):
            if e >= na - BAND_GAP_S and s < na:
                na = s
        ea = min(a, max(na, a - COVERAGE_EXTEND_MAX_S, lo))
        eb = max(b, min(nb, b + COVERAGE_EXTEND_MAX_S, hi))
        for s, e in coverage_clips([(ea, eb)], spans, duration_s):
            # verlengde kant nooit in bestaande tekst (anders dubbele woorden)
            clips.append((max(s, lo) if ea < a else s, min(e, hi) if eb > b else e))
    clips.sort()
    merged: List[Tuple[float, float]] = []
    for s, e in clips:
        if merged and s - merged[-1][1] < MERGE_GAP_S and \
                not any(ts < s and te > merged[-1][1] for ts, te in text):
            merged[-1] = (merged[-1][0], max(e, merged[-1][1]))
        else:
            merged.append((s, e))
    return merged


def unresolved_coverage(regions: List[Tuple[float, float]], spans: List[Tuple[float, float]],
                        voiced: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Beveiliging: de delen van de oorspronkelijke dekkingsstukken waar na decoderen nog
    spraak zonder tekst ligt, ongeacht de duur. Leeg = alles afgedekt."""
    out: List[Tuple[float, float]] = []
    for r in regions:
        for ps, pe in uncovered_regions([r], spans, min_s=0.0):
            if speech_after(voiced, ps, pe) >= COVERAGE_LEFT_VOICED_S or \
                    (pe - ps) >= COVERAGE_LEFT_FRACTION * (r[1] - r[0]):
                out.append((ps, pe))
    return out


def to_clip_timestamps(clips: List[Tuple[float, float]]) -> List[float]:
    """[(s, e), ...] -> [s, e, s, e, ...] zoals faster-whisper's clip_timestamps verwacht."""
    flat: List[float] = []
    for s, e in clips:
        flat.extend([round(s, 3), round(e, 3)])
    return flat
