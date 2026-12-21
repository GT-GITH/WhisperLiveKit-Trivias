"""Bron-adapters: van een gedownloade dataset naar een selectie (git) + lokale gegevens (buiten git).

Alleen lezen uit de bronmap; schrijven naar de datamap. Audio wordt 16 kHz mono s16le WAV (zoals de app opneemt),
met ffmpeg als het bronformaat anders is (mp3, 8 kHz telefoon, stereo).

Formaten volgen de documentatie van de bron. FLEURS en Common Voice: bekend formaat. CGN: Praat-TextGrid per
opname (.ort / .ort.gz, één laag per spreker), codes volgens het CGN-protocol -- **bij levering eerst nakijken**
tegen de meegeleverde documentatie; de test gebruikt een nagemaakt voorbeeld.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import re
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from .manifest import (Opname, Referentie, Selectie, Uiting, lokale_map, pseudoniem, schrijf_lokaal,
                       sha256_bestand, sha256_tekst)
from . import normaliseer

SR = 16000


# ---------------------------------------------------------------- audio
def is_wav16k(pad: Path) -> bool:
    try:
        with wave.open(str(pad)) as w:
            return w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2
    except (wave.Error, EOFError):
        return False


def naar_wav16k(bron: Path, doel: Path, kanaal: Optional[int] = None) -> float:
    """Kopie (of omzetting met ffmpeg) naar 16 kHz mono s16le. Geeft de duur in seconden."""
    doel.parent.mkdir(parents=True, exist_ok=True)
    if kanaal is None and is_wav16k(bron):
        shutil.copyfile(bron, doel)
    else:
        ff = shutil.which("ffmpeg")
        if not ff:
            raise RuntimeError(f"ffmpeg nodig om {bron} om te zetten")
        filt = ["-af", f"pan=mono|c0=c{kanaal}"] if kanaal is not None else ["-ac", "1"]
        subprocess.run([ff, "-v", "error", "-y", "-i", str(bron), *filt, "-ar", str(SR), "-sample_fmt", "s16",
                        str(doel)], check=True)
    with wave.open(str(doel)) as w:
        return w.getnframes() / SR


# ---------------------------------------------------------------- splitsen dev / blind
def splits(opname_sprekers: Dict[str, Iterable[str]], blind_fractie: float, zaad: str) -> Dict[str, str]:
    """{opname: 'dev'|'blind'}. Opnames die een spreker delen, horen bij elkaar (samenhangende groepen);
    een hele groep gaat naar één kant, zodat geen stem in beide sets voorkomt. Deterministisch (hash)."""
    ouder: Dict[str, str] = {}

    def wortel(x):
        while ouder.setdefault(x, x) != x:
            ouder[x] = ouder[ouder[x]]
            x = ouder[x]
        return x
    for o, sp in opname_sprekers.items():
        for s in sp:
            ouder[wortel("o:" + o)] = wortel("s:" + s)
        wortel("o:" + o)
    uit = {}
    for o in opname_sprekers:
        h = int(hashlib.sha256(f"{zaad}\x00{wortel('o:' + o)}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        uit[o] = "blind" if h < blind_fractie else "dev"
    return uit


def _bouw(naam_basis, bron_info, soort_split, opnames, uitingen, refs, data, sets_map) -> List[Path]:
    """Schrijf een selectie per split (dev, blind) + lokale referenties. Bevat de bron meer soorten spraak
    (voorgelezen, spontaan, ...), dan komt elke soort in een eigen selectie: ze worden nooit samen gerapporteerd."""
    soort_van = {}
    for u in uitingen:
        soort_van.setdefault(u.opname, u.soort)
    soorten = sorted(set(soort_van.values()))
    paden = []
    for soort, split in [(st, sp) for st in soorten for sp in ("dev", "blind")]:
        ops = [o for o in opnames if soort_split[o.id] == split and soort_van.get(o.id) == soort]
        if not ops:
            continue
        ids = {o.id for o in ops}
        naam = f"{naam_basis}_{soort}_{split}" if len(soorten) > 1 else f"{naam_basis}_{split}"
        sel = Selectie(naam=naam, versie="1", split=split, bron=bron_info,
                       normalisatie=normaliseer.VERSIE, opnames=ops,
                       uitingen=[u for u in uitingen if u.opname in ids])
        # audio staat al in de datamap van de basisnaam; verplaats naar de map van deze selectie
        bron_map, doel_map = lokale_map(Selectie(naam_basis, "", "dev", {}, ""), data), lokale_map(sel, data)
        doel_map.mkdir(parents=True, exist_ok=True)
        for o in ops:
            (doel_map / o.bestand).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(bron_map / o.bestand), str(doel_map / o.bestand))
        schrijf_lokaal(sel, refs, data)
        pad = Path(sets_map) / f"{sel.naam}.json"
        sel.opslaan(pad)
        paden.append(pad)
    return paden


# ---------------------------------------------------------------- FLEURS
def fleurs(tsv: Path, audiomap: Path, taal: str, naam: str, data: Optional[str], sets_map: Path,
           blind_fractie: float = 0.3, max_n: Optional[int] = None) -> List[Path]:
    """FLEURS-tsv zonder kop: id, bestand, ruwe tekst, genormaliseerde tekst, tekens, samples, geslacht.
    Eén uiting per bestand. FLEURS kent geen sprekerkenmerk: de zin-id is de groep (meerdere lezers van
    dezelfde zin gaan samen naar één kant)."""
    opnames, uitingen, refs, sprekers = [], [], {}, {}
    m = lokale_map(Selectie(naam, "", "dev", {}, ""), data)
    with open(tsv, encoding="utf-8") as f:
        for i, rij in enumerate(csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE)):
            if max_n and i >= max_n:
                break
            zin, bestand, ruw = rij[0], rij[1], rij[2]
            oid = Path(bestand).stem
            duur = naar_wav16k(audiomap / bestand, m / "audio" / f"{oid}.wav")
            opnames.append(Opname(oid, f"audio/{oid}.wav", sha256_bestand(m / "audio" / f"{oid}.wav"), round(duur, 3)))
            sp = pseudoniem("fleurs", f"zin{zin}")
            uitingen.append(Uiting(oid, oid, 0.0, round(duur, 3), sp, taal, "voorgelezen", sha256_tekst(ruw)))
            refs[oid] = Referentie(ruw)
            sprekers[oid] = [sp]
    info = {"naam": "FLEURS", "versie": "google/fleurs", "licentie": "CC BY 4.0", "url": "https://huggingface.co/datasets/google/fleurs"}
    return _bouw(naam, info, splits(sprekers, blind_fractie, naam), opnames, uitingen, refs, data, sets_map)


# ---------------------------------------------------------------- Common Voice
CV_TAG = re.compile(r"\[[a-z_ ]+\]")   # spontaan: [disfluency], [noise], ... = annotatie, geen woord


def commonvoice(tsv: Path, clipsmap: Path, taal: str, naam: str, data: Optional[str], sets_map: Path,
                versie: str, blind_fractie: float = 0.3, max_n: Optional[int] = None) -> List[Path]:
    """Common Voice, voorgelezen (Scripted Speech) of spontaan (Spontaneous Speech).
    Voorgelezen: validated.tsv/test.tsv met client_id, path, sentence.
    Spontaan: ss-corpus-<taal>.tsv met client_id, audio_file, transcription, split; alleen rijen met een split
    (train/dev/test) hebben een gevalideerde transcriptie, 'unassigned' wordt overgeslagen. Annotaties tussen
    rechte haken ([disfluency], [noise]) zijn geen woorden en gaan uit de referentie; het aantal staat in de selectie."""
    opnames, uitingen, refs, sprekers = [], [], {}, {}
    m = lokale_map(Selectie(naam, "", "dev", {}, ""), data)
    spontaan = "spontan" in versie.lower()
    soort = "spontaan" if spontaan else "voorgelezen"
    tags = overgeslagen = 0
    with open(tsv, encoding="utf-8") as f:
        for i, rij in enumerate(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)):
            if max_n and len(opnames) >= max_n:
                break
            if spontaan and (rij.get("split") or "").strip() not in ("train", "dev", "test"):
                overgeslagen += 1
                continue
            tekst = rij.get("sentence") or rij.get("transcription") or ""
            tags += len(CV_TAG.findall(tekst))
            tekst = re.sub(r"\s+", " ", CV_TAG.sub(" ", tekst)).strip()
            if not tekst:
                overgeslagen += 1
                continue
            pad = rij.get("path") or rij.get("audio_file")
            oid = Path(pad).stem
            duur = naar_wav16k(clipsmap / pad, m / "audio" / f"{oid}.wav")
            opnames.append(Opname(oid, f"audio/{oid}.wav", sha256_bestand(m / "audio" / f"{oid}.wav"), round(duur, 3)))
            sp = pseudoniem("commonvoice", rij["client_id"])
            uitingen.append(Uiting(oid, oid, 0.0, round(duur, 3), sp, taal, soort, sha256_tekst(tekst)))
            refs[oid] = Referentie(tekst)
            sprekers[oid] = [sp]
    info = {"naam": "Common Voice", "versie": versie, "licentie": "CC0 (voorwaarden MDC: niet opnieuw publiceren, "
            "sprekers niet identificeren)", "url": "https://mozilladatacollective.com",
            "annotaties_verwijderd": str(tags), "rijen_overgeslagen": str(overgeslagen)}
    return _bouw(naam, info, splits(sprekers, blind_fractie, naam), opnames, uitingen, refs, data, sets_map)


# ---------------------------------------------------------------- CGN
CGN_SOORT = {c: "voorgelezen" for c in "jklo"}           # nieuws, commentaar, voorgelezen tekst
CGN_SOORT.update({c: "spontaan" for c in "abcdefghimn"})  # te bevestigen tegen de CGN-documentatie
CGN_CODE = re.compile(r"\*[a-z]$")                       # woordcodes als *v (vreemd), *a (afgebroken)
CGN_WEG = {"ggg", "xxx", "Xxx", "XXX"}


def lees_textgrid(pad: Path) -> Dict[str, List[Tuple[float, float, str]]]:
    """{laag: [(begin, eind, tekst)]} uit een (eventueel gzipte) Praat-TextGrid, lange of korte vorm."""
    ruw = gzip.open(pad).read() if str(pad).endswith(".gz") else Path(pad).read_bytes()
    for codering in ("utf-8", "latin-1"):
        try:
            tekst = ruw.decode(codering)
            break
        except UnicodeDecodeError:
            continue
    lagen: Dict[str, list] = {}
    for blok in re.split(r'class = "IntervalTier"', tekst)[1:]:
        naam = re.search(r'name = "([^"]*)"', blok).group(1)
        lagen[naam] = [(float(a), float(b), t.replace('""', '"'))
                       for a, b, t in re.findall(r'xmin = ([\d.]+)\s+xmax = ([\d.]+)\s+text = "((?:[^"]|"")*)"', blok)]
    return lagen


def cgn_tekst(t: str) -> Tuple[str, bool]:
    """(schone tekst, onverstaanbaar?)."""
    woorden, onverst = [], False
    for w in t.split():
        if w in CGN_WEG:
            onverst = onverst or w.lower() == "xxx"
            continue
        woorden.append(CGN_CODE.sub("", w))
    return " ".join(woorden), onverst


def cgn(ort_bestanden: List[Path], wavmap: Path, naam: str, data: Optional[str], sets_map: Path,
        blind_fractie: float = 0.3, componenten: str = "abcdefghijklmno") -> List[Path]:
    """CGN: per opname een .ort(.gz) en een .wav met dezelfde stam. Component = letter in het pad (comp-a ...).
    Uitingen met onverstaanbare stukken en stukken waar sprekers door elkaar praten, worden niet gescoord
    (negeer-zones): één gemengd kanaal geeft daar geen eenduidige woordvolgorde."""
    opnames, uitingen, refs, sprekers = [], [], {}, {}
    m = lokale_map(Selectie(naam, "", "dev", {}, ""), data)
    for ort in ort_bestanden:
        comp = re.search(r"comp-([a-o])", str(ort))
        comp = comp.group(1) if comp else "?"
        if comp not in componenten:
            continue
        stam = Path(str(ort.name).replace(".gz", "")).stem
        wav = next(iter(wavmap.rglob(f"{stam}.wav")), None)
        if wav is None:
            continue
        duur = naar_wav16k(wav, m / "audio" / f"{stam}.wav")
        lagen = lees_textgrid(ort)
        ivs = [(a, b, sp, t) for sp, rij in lagen.items() if not sp.upper().startswith(("COMMENT", "BACKGROUND"))
               for a, b, t in rij if t.strip()]
        negeer, eigen = [], []
        for a, b, sp, t in ivs:
            schoon, onv = cgn_tekst(t)
            overlap = any(x < b and a < y for x, y, s2, _ in ivs if s2 != sp)
            if onv or overlap or not schoon:
                negeer.append([a, b])
            else:
                eigen.append((a, b, sp, schoon))
        opnames.append(Opname(stam, f"audio/{stam}.wav", sha256_bestand(m / "audio" / f"{stam}.wav"), round(duur, 3),
                              negeer=negeer))
        sp_set = set()
        for k, (a, b, sp, schoon) in enumerate(sorted(eigen)):
            ps = pseudoniem("cgn", sp)
            sp_set.add(ps)
            uid = f"{stam}_{k:05d}"
            uitingen.append(Uiting(uid, stam, round(a, 3), round(b, 3), ps, "nl", CGN_SOORT.get(comp, "spontaan"),
                                   sha256_tekst(schoon), dialect="vl" if "/vl/" in str(ort).replace("\\", "/") else "nl"))
            refs[uid] = Referentie(schoon)
        sprekers[stam] = sp_set
    info = {"naam": "CGN", "versie": "2.0.3 (commercieel)", "licentie": "INT-licentie commercieel (getekend)",
            "url": "https://taalmaterialen.ivdnt.org/download/tstc-corpus-gesproken-nederlands-c/"}
    return _bouw(naam, info, splits(sprekers, blind_fractie, naam), opnames, uitingen, refs, data, sets_map)


# ---------------------------------------------------------------- eigen opnames
def _markeringen(veld: str) -> List[Dict[str, str]]:
    """'naam:Ahmet|plaats:Kayseri|getal:1983' -> [{'soort': 'naam', 'tekst': 'Ahmet'}, ...]"""
    uit = []
    for deel in (veld or "").split("|"):
        if ":" in deel:
            soort, tekst = deel.split(":", 1)
            uit.append({"soort": soort.strip(), "tekst": tekst.strip()})
    return uit


def eigen(map_: Path, naam: str, data: Optional[str], sets_map: Path, bron_info: Optional[Dict[str, str]] = None,
          blind_fractie: float = 0.3) -> List[Path]:
    """Eigen opnames (bijv. fictieve gehoren met echte sprekers). In map_ staat opnames.tsv (met kop):
        bestand  referentie  taal  soort  groep  kanaal
    - bestand: audio (WAV/mp3/...; wordt 16 kHz mono);
    - referentie: .tsv (kop: begin_s eind_s spreker tekst [markeringen]) of Praat .TextGrid (laag = spreker);
    - soort: spontaan | voorgelezen | synthetisch; groep/kanaal: optioneel, opnames van hetzelfde gesprek
      (één microfoon per kanaal) -> het lekmodel kan meedoen.
    Lege tekst of 'xxx' in een interval -> niet scoren (negeer-zone). Overlap tussen sprekers op hetzelfde kanaal
    -> niet scoren; op verschillende kanalen wel (daar hoort elk kanaal zijn eigen spreker)."""
    opnames, uitingen, refs, sprekers = [], [], {}, {}
    m = lokale_map(Selectie(naam, "", "dev", {}, ""), data)
    with open(map_ / "opnames.tsv", encoding="utf-8") as f:
        lijst = list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))
    for rij in lijst:
        stam = Path(rij["bestand"]).stem
        duur = naar_wav16k(map_ / rij["bestand"], m / "audio" / f"{stam}.wav")
        ref = map_ / rij["referentie"]
        if ref.suffix.lower() in (".textgrid", ".ort", ".gz"):
            ivs = [(a, b, sp, t, []) for sp, r in lees_textgrid(ref).items() for a, b, t in r]
        else:
            with open(ref, encoding="utf-8") as f:
                ivs = [(float(r["begin_s"]), float(r["eind_s"]), r["spreker"], r["tekst"] or "",
                        _markeringen(r.get("markeringen") or "")) for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE)]
        negeer, sp_set = [], set()
        goed = []
        for a, b, sp, t, mk in ivs:
            t = t.strip()
            if not t:
                continue
            overlap = any(x < b and a < y for x, y, s2, t2, _ in ivs if s2 != sp and t2.strip())
            if overlap or "xxx" in t.lower().split():
                negeer.append([a, b])
            else:
                goed.append((a, b, sp, t, mk))
        opnames.append(Opname(stam, f"audio/{stam}.wav", sha256_bestand(m / "audio" / f"{stam}.wav"), round(duur, 3),
                              groep=rij.get("groep") or None, kanaal=rij.get("kanaal") or None, negeer=negeer))
        for k, (a, b, sp, t, mk) in enumerate(sorted(goed)):
            ps = pseudoniem(naam, sp)
            sp_set.add(ps)
            uid = f"{stam}_{k:05d}"
            uitingen.append(Uiting(uid, stam, round(a, 3), round(b, 3), ps, rij["taal"], rij["soort"], sha256_tekst(t)))
            refs[uid] = Referentie(t, mk)
        sprekers[stam] = sp_set | ({f"groep:{rij['groep']}"} if rij.get("groep") else set())
    info = bron_info or {"naam": "eigen opnames", "versie": "1", "licentie": "eigen, met toestemming deelnemers", "url": ""}
    return _bouw(naam, info, splits(sprekers, blind_fractie, naam), opnames, uitingen, refs, data, sets_map)
