"""Tests voor whisperlivekit/segment_status.py: verwerking, technische kwaliteit en menselijke
beoordeling gescheiden; één afleiding voor scherm, verslag, manifest, auditlog en AI.

Standalone (geen pytest): python tests/test_segment_status.py
"""

import importlib.util
import re
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_pkg = types.ModuleType("whisperlivekit")
_pkg.__path__ = [str(ROOT / "whisperlivekit")]
sys.modules.setdefault("whisperlivekit", _pkg)
spec = importlib.util.spec_from_file_location("whisperlivekit.segment_status", ROOT / "whisperlivekit" / "segment_status.py")
S = importlib.util.module_from_spec(spec)
sys.modules["whisperlivekit.segment_status"] = S
spec.loader.exec_module(S)


def seg(oordeel="geen_bijzonderheden", stap="ververs", herkomst="ververs", text="Ik kom uit Izmir.",
        raw=None, reden="onzekere_herkenning", correction=None, text_corrected=None):
    s = {"id": "refresh_1000", "channel_id": "foreign_tr", "start_ms": 1000, "end_ms": 2000,
         "text_final": text, "text_batch": raw if raw is not None else text,
         "verwerking": {"stap": stap, "herkomst_tekst": herkomst, "run_id": "r1"}}
    if oordeel is not None:
        s["kwaliteit"] = S.kwaliteit_uit_keuring(oordeel == "geen_bijzonderheden",
                                                 "accepted" if oordeel == "geen_bijzonderheden" else "logprob=-1.2", {})
        if oordeel != "geen_bijzonderheden":
            s["kwaliteit"]["reden"] = reden
    if correction:
        s["correction"] = correction
        s["text_corrected"] = text_corrected
    return s


def test_alle_combinaties():
    """kwaliteit x beoordeling x definitief -> aandachtspunt/vinkje/uitleg."""
    akk = {"status": "toegepast", "kind": "akkoord", "user": "hm1", "ts": "t"}
    corr = {"status": "toegepast", "kind": None, "user": "hm1", "ts": "t"}
    conf = {"status": "conflict"}
    for oordeel in ("geen_bijzonderheden", "aandacht", None):
        for c in (None, akk, corr, conf):
            for stap in ("ververs", "batch", "live_afgerond"):
                st = S.segment_status(seg(oordeel, stap=stap, correction=c, text_corrected="X" if c else None))
                verwacht_oordeel = oordeel or "onbekend"
                assert st["kwaliteit"] == verwacht_oordeel, st
                beo = {None: "niet_beoordeeld", id(akk): "akkoord", id(corr): "gecorrigeerd", id(conf): "conflict"}[
                    id(c) if c else None]
                assert st["beoordeling"] == beo, (oordeel, c, st)
                # vinkje: ALLEEN na een menselijke handeling, nooit door de automatische controle
                assert st["vinkje"] == (beo in ("akkoord", "gecorrigeerd")), st
                # aandachtspunt: conflict altijd; anders alleen definitief + niet beoordeeld + aandacht/onbekend
                verwacht = beo == "conflict" or (beo == "niet_beoordeeld" and stap == "ververs"
                                                 and verwacht_oordeel != "geen_bijzonderheden")
                assert st["aandachtspunt"] == verwacht, (oordeel, beo, stap, st)
                # de technische bevinding blijft na een menselijke handeling bestaan
                if oordeel == "aandacht" and beo != "conflict":
                    assert st["uitleg"] == S.UITLEG["onzekere_herkenning"], st
                if beo == "conflict":
                    assert st["uitleg"] == S.UITLEG["conflict"]


def test_ontbrekend_oordeel_is_onbekend_nooit_goed():
    s = seg(None)
    assert S.kwaliteitsoordeel(s) == "onbekend"
    s["kwaliteit"] = {"oordeel": "iets_onbekends"}
    assert S.kwaliteitsoordeel(s) == "onbekend"
    s["kwaliteit"] = "geen dict"
    assert S.kwaliteitsoordeel(s) == "onbekend"
    st = S.segment_status(seg(None))
    assert st["aandachtspunt"] and st["uitleg"] == S.UITLEG["onbekend"] and not st["vinkje"]


def test_alle_redenen_van_de_keuring_hebben_een_code():
    """Elke reden die gate_batch_sentence()/evaluate_batch_segment() kan geven, krijgt een vaste
    code (geen 'overig' voor bekende redenen). Leest de redenen uit de broncode."""
    bron = (ROOT / "whisperlivekit" / "simul_whisper" / "backend.py").read_text(encoding="utf-8")
    vast = re.findall(r'return False, "([a-z_]+)', bron)
    variabel = re.findall(r'reasons\.append\(f?"([a-z_]+)[=}"]', bron)
    assert {"hallucination_pattern", "coverage_redecode", "likely_noise", "empty_text"} <= set(vast), vast
    assert {"logprob", "compr", "no_speech_prob", "implausibly_short_for_duration", "hallucination_pattern"} <= set(variabel), variabel
    for r in vast + [v + "=1" if v != "hallucination_pattern" else v for v in variabel]:
        codes = S._codes(r)
        assert codes and "overig" not in codes, (r, codes)
    assert S._codes("logprob=-1.3,compr=2.6,no_speech_prob=0.7") == ["onzekere_herkenning", "herhaling", "geen_spraak_kans"]
    assert S._codes("iets nieuws") == ["overig"]
    for c in S.REDENEN:
        assert c in S.UITLEG
    # functionele uitleg: geen scores, geen interne stappen, nooit de tolk als oorzaak
    for t in S.UITLEG.values():
        assert not re.search(r"\d|%|logprob|batch|ververs|tolk|whisper", t, re.I), t


def test_kwaliteit_uit_keuring_en_samen():
    k = S.kwaliteit_uit_keuring(True, "accepted", {"avg_logprob": -0.31234, "compression_ratio": 1.4, "no_speech_prob": 0.01})
    assert k["oordeel"] == "geen_bijzonderheden" and k["reden"] is None and k["gevolg"] == "tekst_gebruikt"
    assert k["regels_versie"] == S.REGELS_VERSIE and k["signalen"]["logprob"] == -0.312
    k2 = S.kwaliteit_uit_keuring(False, "hallucination_pattern", {"unreliable": True})
    assert k2["oordeel"] == "aandacht" and k2["reden"] == "bekend_verzinsel" and k2["gevolg"] == "tekst_vervangen"
    assert S.kwaliteit_samen([], "tekst_gebruikt") is None
    s = S.kwaliteit_samen([k, k2], "tekst_gebruikt")
    assert s["oordeel"] == "aandacht" and s["redenen"] == ["bekend_verzinsel"]
    assert S.kwaliteit_samen([k, k], "tekst_gebruikt")["oordeel"] == "geen_bijzonderheden"


def test_ruwe_en_functionele_tekst_gescheiden():
    zin = {"text": "[geen betrouwbare tekst]", "hallucination_text": "Ondertiteling door de Amara.org gemeenschap",
           "unreliable": True}
    assert S.ruwe_tekst(zin) == "Ondertiteling door de Amara.org gemeenschap"
    s = seg("aandacht", herkomst="markering", text="[geen betrouwbare tekst]", raw=S.ruwe_tekst(zin), reden="bekend_verzinsel")
    st = S.segment_status(s)
    assert st["tekst"] == "[geen betrouwbare tekst]" and st["markering"]
    assert "Amara" not in str(st)
    assert S.machine_text(s) == "[geen betrouwbare tekst]"


def test_ai_invoer_vijf_kenmerken_en_nooit_ruwe_tekst():
    segs = [
        seg("geen_bijzonderheden", text="Een."),
        seg("aandacht", text="Twee."),
        seg(None, text="Drie."),
        seg("aandacht", text="Vier.", correction={"status": "toegepast", "kind": "akkoord"}, text_corrected="Vier."),
        seg("aandacht", text="Vijf.", correction={"status": "toegepast", "kind": None}, text_corrected="Vijf!"),
        seg("aandacht", herkomst="markering", text="[geen betrouwbare tekst]", raw="Amara.org verzinsel",
            reden="bekend_verzinsel"),
        seg("aandacht", text="Deur.", correction={"status": "toegepast", "kind": "geen_spraak"}, text_corrected=""),
        seg("aandacht", text="Zes.", correction={"status": "conflict"}),
        {"id": "gap_5000", "channel_id": "foreign_tr", "text_final": "[opname onderbroken]", "start_ms": 5000},
    ]
    uit = S.ai_invoer(segs)
    assert [u["text"] for u in uit] == ["Een.", "Twee.", "Drie.", "Vier.", "Vijf!", "[geen betrouwbare tekst]", "Zes."]
    assert [u["ai_kenmerk"] for u in uit] == [
        "technisch_ongemarkeerd", "technisch_onzeker", "kwaliteit_onbekend", "menselijk_bevestigd",
        "menselijk_gecorrigeerd", "technisch_onzeker", "technisch_onzeker"]
    # het oorspronkelijke technische oordeel blijft na een menselijke handeling
    assert uit[3]["kwaliteit"] == "aandacht" and uit[4]["kwaliteit"] == "aandacht"
    assert uit[5]["markering"] and uit[6]["beoordeling"] == "niet_beoordeeld"
    assert "Amara" not in str(uit) and all("text_batch" not in u for u in uit)
    assert not any(isinstance(v, float) for u in uit for v in u.values()), "geen scores naar AI"
    assert [S.is_onzeker_voor_ai(u["ai_kenmerk"]) for u in uit] == [False, True, True, False, False, True, True]


def test_tel():
    statussen = [S.segment_status(s) for s in (
        seg("geen_bijzonderheden"), seg("aandacht"), seg(None),
        seg("aandacht", correction={"status": "toegepast", "kind": "akkoord"}, text_corrected="x"),
        seg("geen_bijzonderheden", correction={"status": "toegepast", "kind": None}, text_corrected="y"))]
    assert S.tel(statussen) == {"aandachtspunten_open": 2, "akkoord": 1, "gecorrigeerd": 1,
                                "technisch_aandacht": 2, "kwaliteit_onbekend": 1, "context_open": 0,
                                "context_automatisch": 0}


# Wie text_batch mag lezen: deze module en de schrijvers. Overal elders (scherm, verslag,
# manifest, AI, vertaling) is text_final de enige machinetekst.
TOEGESTAAN = {"segment_status.py", "audio_processor.py", "TriviasServer.py", "timed_objects.py", "tokens_alignment.py"}


def test_text_batch_alleen_bij_schrijvers():
    pkg = ROOT / "whisperlivekit"
    fout = []
    for p in pkg.rglob("*"):
        if p.suffix not in (".py", ".js", ".html") or "whisper" + "/" in p.relative_to(pkg).as_posix()[:8]:
            continue
        for n, regel in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if "text_batch" not in regel or p.name in TOEGESTAAN:
                continue
            if p.suffix == ".js" and regel.strip().startswith("//"):
                continue  # uitleg in commentaar
            fout.append(f"{p.relative_to(ROOT)}:{n}: {regel.strip()}")
    assert not fout, "text_batch buiten de schrijvers:\n" + "\n".join(fout)
    # en de server stuurt text_batch niet naar het scherm
    srv = (pkg / "TriviasServer.py").read_text(encoding="utf-8")
    assert 'k != "text_batch"' in srv


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"OK  {t.__name__}")
    print(f"{len(tests)} tests geslaagd")
