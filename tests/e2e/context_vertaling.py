"""Eenmalige proef (user-akkoord 2026-12-25): helpt het de contextcontrole als het model de vertaling van dezelfde
uitspraak ernaast krijgt? Verandert niets aan de app; gebruikt haar eigen beurten, vraag, validatie en koppeling.

  python tests/e2e/context_vertaling.py asr   MAP            transcript per gehoor (volledige herbouw, zoals Ververs)
  python tests/e2e/context_vertaling.py vraag MAP zonder 1   alle beurten; arm zonder|met, ronde 1..n (hervat vanzelf)
  python tests/e2e/context_vertaling.py score MAP            cijfers + unieke voorstellen zonder arm (blind nalopen)

Vertaling erbij = de aangrenzende beurt van de andere spreker (tolkbeurt -> de beurt ervoor, andere spreker -> de
tolkbeurt erna): dezelfde regel als de app kan toepassen, niet de koppeling uit het script."""

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from whisperlivekit import contextcontrole as C  # noqa: E402
from whisperlivekit import taalmodel as T  # noqa: E402

GEHOREN = ("gehoor_tr_alevitisch", "gehoor_tr_dienstweigeraar", "gehoor_tr_ontslagen_leraar")
TALEN = {"employee": "nl", "interpreter": "nl", "foreign_tr": "tr"}
ENDPOINT = "http://127.0.0.1:18011/v1"
PARALLEL = 13

ANKER = "- Vertaal niets."
REGEL = ("- Onder VERTALING staat dezelfde uitspraak in de andere taal, ook automatisch herkend. Gebruik die alleen om te "
         "begrijpen welk woord bedoeld was. De vertaling kan zelf fout of onvolledig zijn: meld geen verschil in "
         "betekenis of volledigheid, alleen een stuk dat verkeerd verstaan is en qua klank op je voorstel lijkt.\n")
assert C.SYSTEEM.count(ANKER) == 1
SYSTEEM_MET = C.SYSTEEM.replace(ANKER, REGEL + ANKER)


def vertaling(beurten, i):
    b = beurten[i]
    stap = -1 if b["rol"] == "interpreter" else 1
    j = i + stap
    while 0 <= j < len(beurten) and beurten[j]["channel_id"] == b["channel_id"]:  # opgeknipte lange beurt
        j += stap
    if not 0 <= j < len(beurten) or (b["rol"] != "interpreter" and beurten[j]["rol"] != "interpreter"):
        return None
    k, delen = j, []
    while 0 <= k < len(beurten) and beurten[k]["channel_id"] == beurten[j]["channel_id"]:
        delen.append(beurten[k]["tekst"])
        k += stap
    return " ".join(delen if stap > 0 else reversed(delen))


def opdracht(beurten, i, arm):
    vraag = C.vraag_van(beurten[i])
    v = vertaling(beurten, i) if arm == "met" else None
    if not v:
        return C.SYSTEEM, vraag
    kop = "TE BEOORDELEN TEKST:\n"
    assert vraag.count(kop) == 1
    return SYSTEEM_MET, vraag.replace(kop, "VERTALING:\n" + v + "\n\n" + kop)


def laad(map_, g):
    return C.bouw_beurten(json.loads((map_ / f"{g}.json").read_text(encoding="utf-8")), TALEN)


def asr(map_):
    import wave
    import numpy as np
    from whisperlivekit.simul_whisper.backend import BatchFasterWhisperASR
    model = BatchFasterWhisperASR("large-v3", language="nl", beam_size=7)
    for g in GEHOREN:
        if (map_ / f"{g}.json").exists():
            continue
        segs = []
        for ch, taal in TALEN.items():
            with wave.open(str(ROOT / "tests/e2e/scenarios" / g / f"{ch}.wav")) as w:
                x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype("float32") / 32768
            tolk = ch == "interpreter"
            for s in model.transcribe_full(x, language_override="auto" if tolk else taal, multilingual=tolk,
                                           language_pair=("nl", "tr") if tolk else None, merge_coverage=True):
                a, b = round(s["start"] * 1000), round(s["end"] * 1000)
                segs.append({"id": f"refresh_{a}", "channel_id": ch, "start_ms": a, "end_ms": b,
                             "text": s["text"], "text_batch": s["text"], "text_final": s["text"]})
        segs.sort(key=lambda s: s["start_ms"])
        (map_ / f"{g}.json").write_text(json.dumps(segs, ensure_ascii=False), encoding="utf-8")
        print(g, len(segs), "segmenten,", len(laad(map_, g)), "beurten", flush=True)


def vraag(map_, arm, ronde):
    tm = T.bouw({"provider": "lokaal", "endpoint": ENDPOINT, "profiel": "gemma-4-31b-nadenken"})
    uit = map_ / f"antwoorden-{arm}-{ronde}.jsonl"
    klaar = {(r["gehoor"], r["i"]) for r in map(json.loads, uit.read_text(encoding="utf-8").splitlines())} \
        if uit.exists() else set()
    werk = [(g, i, *opdracht(b, i, arm)) for g in GEHOREN for b in [laad(map_, g)] for i in range(len(b))
            if (g, i) not in klaar]

    def een(w):
        g, i, systeem, bericht = w
        t = time.time()
        try:
            r = {"antwoord": tm.vraag(T.Opdracht(systeem=systeem, bericht=bericht)).tekst}
        except T.TaalmodelFout as e:
            r = {"fout": str(e)}
        return {"gehoor": g, "i": i, "duur_s": round(time.time() - t, 1), **r}
    t0 = time.time()
    with ThreadPoolExecutor(PARALLEL) as ex, uit.open("a", encoding="utf-8") as f:
        for r in (f_.result() for f_ in as_completed([ex.submit(een, w) for w in werk])):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
    print("KLAAR", arm, ronde, len(werk), "vragen", round(time.time() - t0), "s", flush=True)


def tok(t):
    return re.findall(r"\w+", t.replace("İ", "i").replace("I", "i").replace("ı", "i").lower())


def afstand(a, b):
    v = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        n = [i]
        for j, y in enumerate(b, 1):
            n.append(min(v[j] + 1, n[-1] + 1, v[j - 1] + (x != y)))
        v = n
    return v[-1]


def score(map_):
    uniek, tel = {}, {}
    for g in GEHOREN:
        beurten = laad(map_, g)
        kanalen = json.loads((ROOT / "tests/e2e/scenarios" / g / "reference.json").read_text(encoding="utf-8"))["channels"]
        recept = json.loads((ROOT / "tests/e2e/recipes" / f"{g}.json").read_text(encoding="utf-8"))["timeline"]
        fouten = {t["meta"]["turn"]: t["meta"]["interp_error"] for t in recept if t["meta"].get("interp_error")}
        bron = {t["meta"]["translates_turn"]: t["meta"]["turn"] for t in recept if t["meta"]["turn"] in fouten}
        for i, b in enumerate(beurten):
            van, tot = b["delen"][0]["start_ms"], b["delen"][-1]["end_ms"]
            u = [x for x in kanalen[b["channel_id"]]["utterances"] if x["start_ms"] < tot - 300 and x["end_ms"] > van + 300]
            b["ref"], b["turns"] = " ".join(x["text"] for x in u), [x["meta"]["turn"] for x in u]
        for p in sorted(map_.glob("antwoorden-*.jsonl")):
            _, arm, ronde = p.stem.split("-")
            t = tel.setdefault(f"{arm}-{ronde}", {"beurten": 0, "mislukt": 0, "voorstellen": 0, "beter": 0,
                                                  "gelijk": 0, "slechter": 0, "alleen_melding": 0, "winst_woorden": 0})
            for r in map(json.loads, p.read_text(encoding="utf-8").splitlines()):
                if r["gehoor"] != g:
                    continue
                b = beurten[r["i"]]
                t["beurten"] += 1
                try:
                    v, _ = C.koppel(b, C.lees_antwoord(r.get("antwoord") or ""))
                except C.OngeldigAntwoord:
                    t["mislukt"] += 1
                    continue
                for x in v:
                    if not x["getoond"]:
                        continue
                    d = next(d for d in b["delen"] if d["id"] == x["segment_id"])
                    a, z = d["van"] + x["stuk"]["van"], d["van"] + x["stuk"]["tot"]
                    if x["voorstel"] is None:
                        t["alleen_melding"] += 1
                        winst = None
                    else:
                        na = b["tekst"][:a] + x["voorstel"] + b["tekst"][z:]
                        winst = afstand(tok(b["tekst"]), tok(b["ref"])) - afstand(tok(na), tok(b["ref"]))
                        t["voorstellen"] += 1
                        t["winst_woorden"] += winst
                        t["beter" if winst > 0 else "slechter" if winst < 0 else "gelijk"] += 1
                    raakt = [fouten[n]["id"] for n in b["turns"] if n in fouten] + \
                            [fouten[bron[n]]["id"] + "(bron)" for n in b["turns"] if n in bron]
                    uniek.setdefault((g, r["i"], x["stuk"]["tekst"], x["voorstel"]), {
                        "gehoor": g, "i": r["i"], "kanaal": b["channel_id"], "stuk": x["stuk"]["tekst"],
                        "voorstel": x["voorstel"], "winst": winst, "categorie": x["categorie"], "tolkfout": raakt,
                        "tekst": b["tekst"], "script": b["ref"], "in": []})["in"].append(f"{arm}-{ronde}")
    (map_ / "voorstellen.json").write_text(json.dumps(list(uniek.values()), ensure_ascii=False, indent=1), encoding="utf-8")
    for k, v in tel.items():
        print(k, v)


if __name__ == "__main__":
    wat, map_ = sys.argv[1], Path(sys.argv[2])
    map_.mkdir(parents=True, exist_ok=True)
    {"asr": asr, "vraag": vraag, "score": score}[wat](map_, *sys.argv[3:])
