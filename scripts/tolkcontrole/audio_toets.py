"""T1: kan de audio een herkenningsfout onderscheiden van een echte tolkfout? (plan 2026-12-12)

Idee: bij een verschil tussen spreker en tolk laat Whisper uitrekenen hoe goed een alternatief bij de audio van die beurt
past, vergeleken met wat Whisper zelf hoorde (gedwongen decodering, som van de log-kansen van tekst + einde).
- Verkeerd verstaan: wat er echt gezegd is past ongeveer even goed -> verschil klein -> geen melding.
- Echte tolkfout: de getrouwe vertaling zit niet in de audio -> verschil groot negatief -> melding.

Dit is de bovengrens, zonder taalmodel: de alternatieven komen uit het script.
- 'vals':  overige meldingen uit een meting op Whisper-tekst; alternatief = scripttekst van de kant die anders herkend is.
- 'fout':  de geplante tolkfouten; alternatief = de getrouwe vertaling (schone variant) op de plek van de tolkbeurt.
- 'afwijking': elke beurt waar Whisper anders schreef dan het script (breder dan de meldingen).

Gebruik:
  lokaal: python audio_toets.py gevallen <map met meting>/ --uit gevallen.json   (map: */run*/gehoor_*.jsonl)
  pod:    python audio_toets.py score gevallen.json scores.json                 (scenario's in tests/e2e/scenarios)
  lokaal: python audio_toets.py uitslag scores.json [--drempel -6]
B1 (namenbank): lokaal 'namen <meting> --uit namen.json', dan 'score' en 'uitslag' zoals hierboven.
B2 (de keten): pod: python audio_toets.py zeef <map met live-meting> --uit <map>   (daarna samenvatting.py op <map>)
"""
import argparse
import glob
import json
import sys
from pathlib import Path

HIER = Path(__file__).resolve().parent
E2E = HIER.parents[1] / "tests" / "e2e"
sys.path.insert(0, str(E2E))
from scoring import normalize  # noqa: E402

TAAL = {"tr": "turkish", "nl": "dutch"}


def _w(t):
    return normalize(t.replace("İ", "I"))


def minimaal(asr, ref):
    """De herkende tekst met alleen de inhoudelijke afwijkingen van ref erin gezet; schrijfwijze van Whisper blijft
    (leestekens, hoofdletters, cijfers i.p.v. woorden). Zo meet het verschil de inhoud, niet de stijl van het script."""
    import difflib
    a, r = asr.split(), ref.split()
    uit = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [_w(x) for x in a], [_w(x) for x in r],
                                                       autojunk=False).get_opcodes():
        sa, sr = " ".join(a[i1:i2]), " ".join(r[j1:j2])
        cijfer_a, cijfer_r = any(c.isdigit() for c in sa), any(c.isdigit() for c in sr)
        uit.append(sa if op == "equal" or (op == "replace" and cijfer_a != cijfer_r) else sr)  # 15 <-> vijftien
    return " ".join(x for x in uit if x)
MARGE, SR = 0.2, 16000


def gevallen(a):
    from meting_gehoor import laad, variant
    asr = json.loads((HIER / "asr_beurten.json").read_text(encoding="utf-8"))
    uit, gezien = [], set()

    def voeg(soort, rec, v, nr, beurt, tekst_asr, alt, extra=""):
        k = (soort, rec, v, nr, alt)
        if k not in gezien:
            gezien.add(k)
            uit.append({"soort": soort, "recept": rec, "variant": v, "beurt": nr, "taal": beurt["lang"],
                        "asr": tekst_asr, "alt": alt, "extra": extra})

    recepten = set()
    for p in sorted(glob.glob(str(Path(a.meting) / "*" / "run*" / "*.jsonl"))):
        regels = [json.loads(x) for x in open(p, encoding="utf-8")]
        rec = regels[0]["herkomst"]["recept"]
        recepten.add(rec)
        b = laad(E2E / "recipes" / f"{rec}.json")
        F = {x["n"] for x in b if x["err"]}
        for r in regels[1:]:
            v = r["variant"]
            echt = {x["n"]: x for x in variant(b, rec, v, None)}
            ts = {x["n"]: x for x in variant(b, rec, v, asr[rec])}
            for m in r["meldingen"]:
                nr = m["tolk_beurt"]
                if v == "fout" and nr in F:
                    continue
                kanten = [x for x in (nr, echt[nr]["src"]) if normalize(ts[x]["text"]) != normalize(echt[x]["text"])]
                if not kanten:
                    voeg("vals_zonder_herkenningsfout", rec, v, nr, echt[nr], ts[nr]["text"], ts[nr]["text"])
                for x in kanten:
                    voeg("vals", rec, v, x, echt[x], ts[x]["text"], echt[x]["text"], extra=f"melding {nr}")
    for rec in sorted(recepten):
        b = laad(E2E / "recipes" / f"{rec}.json")
        schoon = {x["n"]: x for x in variant(b, rec, "schoon", None)}
        for v in ("fout", "schoon"):
            echt = {x["n"]: x for x in variant(b, rec, v, None)}
            ts = {x["n"]: x for x in variant(b, rec, v, asr[rec])}
            for nr, x in echt.items():
                if v == "fout" and x.get("err"):
                    voeg("fout", rec, v, nr, x, ts[nr]["text"], schoon[nr]["text"], extra=x["err"]["id"])
                if normalize(ts[nr]["text"]) != normalize(x["text"]):
                    voeg("afwijking", rec, v, nr, x, ts[nr]["text"], x["text"])
    Path(a.uit).write_text(json.dumps(uit, ensure_ascii=False, indent=1), encoding="utf-8")
    from collections import Counter
    print(Counter(g["soort"] for g in uit))


# Namen uit de sessie (in het product: de ingelogde hoormedewerker en de organisatie); hier nagebootst per testgehoor.
SESSIE = {"gehoor_tr_alevitisch": ["De Groot", "IND"], "gehoor_tr_ontslagen_leraar": ["Bakker", "IND"],
          "gehoor_tr_dienstweigeraar": ["Van Dijk", "IND"]}


def namen(a):
    """B1: per overige melding en per geplante fout, aan beide kanten het alternatief uit de namenbank (op Whisper-tekst,
    zonder scriptkennis). Een melding verdwijnt als een alternatief binnen de drempel bij de audio past."""
    from meting_gehoor import laad, variant
    from namenbank import kandidaat_tekst, plaatsnamen
    asr = json.loads((HIER / "asr_beurten.json").read_text(encoding="utf-8"))
    pn, uit, gezien = plaatsnamen(), [], set()

    def voeg(soort, rec, v, melding, ts, echt):
        for kant, ander in ((melding, echt[melding]["src"]), (echt[melding]["src"], melding)):
            alt = kandidaat_tekst(ts[kant]["text"], ts[ander]["text"], pn + SESSIE[rec])
            k = (soort, rec, v, melding, kant)
            if alt and k not in gezien:
                gezien.add(k)
                uit.append({"soort": soort, "recept": rec, "variant": v, "beurt": kant, "taal": echt[kant]["lang"],
                            "asr": ts[kant]["text"], "alt": alt, "extra": f"melding {melding}"})

    meldingen = []
    for p in sorted(glob.glob(str(Path(a.meting) / "*" / "run*" / "*.jsonl"))):
        regels = [json.loads(x) for x in open(p, encoding="utf-8")]
        rec = regels[0]["herkomst"]["recept"]
        b = laad(E2E / "recipes" / f"{rec}.json")
        F = {x["n"]: x["err"]["id"] for x in b if x["err"]}
        for r in regels[1:]:
            v = r["variant"]
            echt = {x["n"]: x for x in variant(b, rec, v, None)}
            ts = {x["n"]: x for x in variant(b, rec, v, asr[rec])}
            for nr in sorted({m["tolk_beurt"] for m in r["meldingen"]} - (set(F) if v == "fout" else set())):
                meldingen.append({"recept": rec, "variant": v, "melding": nr})
                voeg("naam_vals", rec, v, nr, ts, echt)
            if v == "fout":
                for nr, fid in F.items():
                    meldingen.append({"recept": rec, "variant": v, "melding": nr, "fout": fid})
                    voeg("naam_fout", rec, v, nr, ts, echt)
    Path(a.uit).write_text(json.dumps({"meldingen": meldingen, "gevallen": uit}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    print(len(meldingen), "meldingen/fouten,", len(uit), "alternatieven uit de namenbank")


class Audio:
    """Whisper (HF large-v3) op de GPU: knipt beurten uit de testscenario's en geeft de log-kans van een tekst."""

    def __init__(self):
        import torch
        from transformers import WhisperForConditionalGeneration, WhisperProcessor
        naam = "openai/whisper-large-v3"
        self.torch, self.proc = torch, WhisperProcessor.from_pretrained(naam)
        self.model = WhisperForConditionalGeneration.from_pretrained(naam, torch_dtype=torch.float16).cuda().eval()
        self.knip = {}

    def fragment(self, rec, v, nr):
        import soundfile as sf
        scen = rec if v == "fout" else rec + "_schoon"
        if scen not in self.knip:
            ref = json.loads((E2E / "scenarios" / scen / "reference.json").read_text(encoding="utf-8"))
            self.knip[scen] = {}
            for ch, info in ref["channels"].items():
                audio, sr = sf.read(E2E / "scenarios" / scen / f"{ch}.wav", dtype="float32")
                assert sr == SR
                for u in info["utterances"]:
                    m = u.get("meta") or {}
                    if m.get("turn"):
                        self.knip[scen][int(m["turn"])] = audio[max(0, int((u["start_ms"] / 1000 - MARGE) * SR)):
                                                                int((u["end_ms"] / 1000 + MARGE) * SR)]
        return self.knip[scen][nr]

    def logkans(self, audio, taal, tekst):
        torch, tok = self.torch, self.proc.tokenizer
        with torch.no_grad():
            f = self.proc(audio, sampling_rate=SR, return_tensors="pt").input_features.half().cuda()
            tok.set_prefix_tokens(language=taal, task="transcribe", predict_timestamps=False)
            ids = torch.tensor([tok(" " + tekst.strip()).input_ids]).cuda()
            lp = torch.log_softmax(self.model(input_features=f, decoder_input_ids=ids[:, :-1]).logits.float(), -1)
            per = lp.gather(-1, ids[:, 1:].unsqueeze(-1)).squeeze()
        return float(per[3:].sum())  # na sot, taal, taak, notimestamps: tekst + einde


DREMPEL = -6.0  # vastgelegd na T1 (2026-12-12): alle 23 geplante fouten bleven staan; niet bijstellen op B2/B3


def zeef(a):
    """B2: de audiozeef over een meting (live, --alternatieven). Per melding de alternatieven (taalmodel: 'zo werd het
    waarschijnlijk werkelijk gezegd'; namenbank) aan beide kanten tegen de audio; past er een binnen DREMPEL, dan was het
    waarschijnlijk verkeerd verstaan en vervalt de melding. Schrijft dezelfde mappen/bestanden naar --uit (voor
    samenvatting.py), met per melding de toetsing en de rekentijd."""
    import time
    from meting_gehoor import laad, variant
    from namenbank import kandidaat_tekst, plaatsnamen
    asr = json.loads((HIER / "asr_beurten.json").read_text(encoding="utf-8"))
    pn, au = plaatsnamen(), Audio()
    for p in sorted(glob.glob(str(Path(a.meting) / "*" / "run*" / "*.jsonl"))):
        regels = [json.loads(x) for x in open(p, encoding="utf-8")]
        rec = regels[0]["herkomst"]["recept"]
        b = laad(E2E / "recipes" / f"{rec}.json")
        for r in regels[1:]:
            v = r["variant"]
            ts = {x["n"]: x for x in variant(b, rec, v, asr[rec])}
            basis, houd = {}, []
            for m in r["meldingen"]:
                t0, t = time.time(), ts[m["tolk_beurt"]]
                s = ts[t["src"]]
                alt = m.get("alternatief") or {}
                toets = []
                for kant, ander, oud, nieuw in ((s, t, alt.get("spreker_oud"), alt.get("spreker_nieuw")),
                                                (t, s, alt.get("tolk_oud"), alt.get("tolk_nieuw"))):
                    kandidaten = []
                    if oud and nieuw and oud != nieuw and oud in kant["text"]:
                        kandidaten.append(("taalmodel", kant["text"].replace(oud, nieuw, 1)))
                    naam = kandidaat_tekst(kant["text"], ander["text"], pn + SESSIE.get(rec, []))
                    if naam:
                        kandidaten.append(("namenbank", naam))
                    if not kandidaten:
                        continue
                    frag, taal = au.fragment(rec, v, kant["n"]), TAAL[kant["lang"]]
                    if kant["n"] not in basis:
                        basis[kant["n"]] = au.logkans(frag, taal, kant["text"])
                    for bron, tekst in kandidaten:
                        toets.append({"beurt": kant["n"], "bron": bron, "alt": tekst,
                                      "delta": round(au.logkans(frag, taal, tekst) - basis[kant["n"]], 1)})
                m["audio"], m["audio_sec"] = toets, round(time.time() - t0, 2)
                m["verkeerd_verstaan"] = any(x["delta"] >= DREMPEL for x in toets)
                if not m["verkeerd_verstaan"]:
                    houd.append(m)
            r["voor_zeef"], r["meldingen"] = r["meldingen"], houd
            if "vertraging" in r:  # live(): één getal per tolkbeurt, in volgorde; de zeef komt erbij
                tolk = [x["n"] for x in ts.values() if x["role"] == "tolk" and x.get("src") in ts]
                r["vertraging_taalmodel"] = r["vertraging"]
                r["vertraging"] = [round(d + sum(m["audio_sec"] for m in r["voor_zeef"] if m["tolk_beurt"] == n), 1)
                                   for d, n in zip(r["vertraging"], tolk)]
        doel = Path(a.uit) / Path(p).relative_to(Path(a.meting))
        doel.parent.mkdir(parents=True, exist_ok=True)
        doel.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in regels), encoding="utf-8")
        print(doel, flush=True)
    print("ZEEFKLAAR")


def score(a):
    au = Audio()
    gev = json.loads(Path(a.gevallen).read_text(encoding="utf-8"))
    bundel = gev if isinstance(gev, dict) else None
    gev = bundel["gevallen"] if bundel else gev
    fragment, logkans = au.fragment, au.logkans

    for g in gev:
        au, taal = fragment(g["recept"], g["variant"], g["beurt"]), TAAL[g["taal"]]
        if a.minimaal:
            g["alt"] = minimaal(g["asr"], g["alt"])
            if _w(g["alt"]) == _w(g["asr"]):
                g["soort"] += "_alleen_schrijfwijze"  # geen inhoudelijke afwijking: niets te toetsen
        g["ruw"] = logkans(au, taal, g["alt"]) - logkans(au, taal, g["asr"])
        g["norm"] = logkans(au, taal, normalize(g["alt"])) - logkans(au, taal, normalize(g["asr"]))
        g["sec"] = round(len(au) / SR, 1)
    if bundel:
        bundel["gevallen"] = gev
    Path(a.scores).write_text(json.dumps(bundel or gev, ensure_ascii=False, indent=1), encoding="utf-8")
    print("KLAAR", len(gev))


def uitslag(a):
    gev = json.loads(Path(a.scores).read_text(encoding="utf-8"))
    if isinstance(gev, dict):  # B1: per melding
        d = a.drempel
        for m in gev["meldingen"]:
            alts = [g for g in gev["gevallen"] if (g["recept"], g["variant"], g["extra"]) ==
                    (m["recept"], m["variant"], f'melding {m["melding"]}')]
            weg = any(g["ruw"] >= d for g in alts)
            if alts:
                print(f'{m.get("fout", "overig"):6} {"WEG" if weg else "blijft":6} {m["recept"][10:15]} {m["variant"][:2]} '
                      f'{m["melding"]:>3}  ' + " || ".join(f'{g["ruw"]:.1f} {g["asr"][:45]} -> {g["alt"][:45]}' for g in alts))
        fouten = [m for m in gev["meldingen"] if "fout" in m]
        verloren = [m for m in fouten if any(g["ruw"] >= d for g in gev["gevallen"] if (g["recept"], g["variant"], g["extra"])
                                             == (m["recept"], m["variant"], f'melding {m["melding"]}'))]
        print(f"\ndrempel {d}: geplante fouten verloren {len(verloren)} van {len(fouten)}")
        return
    for maat in ("ruw", "norm"):
        vals = sorted(g[maat] for g in gev if g["soort"] == "vals")
        fout = sorted(g[maat] for g in gev if g["soort"] == "fout")
        afw = sorted(g[maat] for g in gev if g["soort"] == "afwijking")
        print(f"\n== {maat}: vals n={len(vals)}, fout n={len(fout)}, afwijking n={len(afw)}")
        for d in (-2, -4, -6, -8, -10, -15, -20, -30):
            print(f"drempel {d:>4}: vals weg (>= drempel) {sum(x >= d for x in vals) / len(vals):5.0%}   "
                  f"afwijking weg {sum(x >= d for x in afw) / len(afw):5.0%}   "
                  f"fout blijft (< drempel) {sum(x < d for x in fout) / len(fout):5.0%}")
        print("fout:", [round(x, 1) for x in fout])
        print("vals (laagste 10):", [round(x, 1) for x in vals[:10]])
    print("\nvals zonder herkenningsfout (niet te zeven):", sum(g["soort"] == "vals_zonder_herkenningsfout" for g in gev))
    for g in sorted(gev, key=lambda g: g["norm"]):
        if g["soort"] in ("fout", "vals"):
            print(f'{g["soort"]:5} {g["norm"]:7.1f} {g["ruw"]:7.1f} {g["recept"][10:15]} {g["variant"][:2]} {g["beurt"]:>3} '
                  f'{g["extra"]:<11} ASR: {g["asr"][:60]} | ALT: {g["alt"][:60]}')


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("gevallen"); p.add_argument("meting"); p.add_argument("--uit", required=True)
    p = sub.add_parser("score"); p.add_argument("gevallen"); p.add_argument("scores")
    p.add_argument("--minimaal", action="store_true", help="alternatief = herkende tekst + alleen inhoudelijke afwijkingen")
    p = sub.add_parser("uitslag"); p.add_argument("scores"); p.add_argument("--drempel", type=float, default=-6)
    p = sub.add_parser("namen"); p.add_argument("meting"); p.add_argument("--uit", required=True)
    p = sub.add_parser("zeef"); p.add_argument("meting"); p.add_argument("--uit", required=True)
    a = ap.parse_args()
    {"gevallen": gevallen, "score": score, "uitslag": uitslag, "namen": namen, "zeef": zeef}[a.cmd](a)
