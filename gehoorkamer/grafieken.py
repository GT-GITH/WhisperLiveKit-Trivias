"""Grafieken bij de AMI-ijking ronde 3 en de ASR-meting (statische PNG, licht). Palet: gevalideerde standaardvolgorde
(blauw, oranje, aqua, geel)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

KLEUR = {"echt": "#257de0", "simulatie": "#f47230", "headset": "#00b894", "v2": "#00b894", "geel": "#f2a600"}
CATS = [("eigen_alleen", "eigen\nalleen"), ("eigen_door_elkaar", "eigen\noverlap"), ("korte_reacties", "kort"),
        ("zachte_reacties", "zacht"), ("lek_1_ander", "lek\n1"), ("lek_2plus_anderen", "lek\n≥ 2")]
TEKST, TEKST2, RASTER = "#191919", "#666666", "#e6e6e6"


def _stijl(ax):
    for k in ("top", "right"):
        ax.spines[k].set_visible(False)
    for k in ("left", "bottom"):
        ax.spines[k].set_color(RASTER)
    ax.tick_params(colors=TEKST2, labelsize=9)
    ax.yaxis.grid(True, color=RASTER, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.title.set_color(TEKST)
    ax.yaxis.label.set_color(TEKST2)
    ax.xaxis.label.set_color(TEKST2)


def _bewaar(fig, uit: Path, naam: str) -> Path:
    p = uit / naam
    fig.savefig(p, dpi=130)
    plt.close(fig)
    return p


def overspraak_per_paar(res: dict, uit: Path) -> Path:
    """Per vergadering per microfoonpaar: echte dasspeld en headset (mediaan, Q1–Q3, P90/P95, uitschieters) en de
    mediaan van de gekozen simulatie (ronde 3) en van ronde 2."""
    ms = list(res["echt"])
    g = res["keuze"]["gekozen"]
    fig, axes = plt.subplots(len(ms), 1, figsize=(11, 3.0 * len(ms)), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, m in zip(axes, ms):
        v = res["echt"][m]
        paren = sorted(v["overspraak_dasspeld"]["paren"])
        for k, (naam, ov) in enumerate((("echt", v["overspraak_dasspeld"]), ("headset", v["overspraak_headset"]))):
            for i, p in enumerate(paren):
                s = ov["paren"].get(p, {})
                if not s.get("n"):
                    continue
                x, c = i + (k - 1.5) * 0.2, KLEUR[naam]
                ax.plot([x, x], [s["q1"], s["q3"]], color=c, linewidth=4, solid_capstyle="round")
                ax.plot([x], [s["mediaan"]], "o", color=c, markersize=7, markeredgecolor="white", markeredgewidth=1.5)
                ax.plot([x - 0.06, x + 0.06], [s["p90"]] * 2, color=c, linewidth=1.5)
                ax.plot([x - 0.06, x + 0.06], [s["p95"]] * 2, color=c, linewidth=1.5, linestyle=(0, (2, 1)))
                if s.get("uitschieters_waarden"):
                    ax.plot([x] * len(s["uitschieters_waarden"]), s["uitschieters_waarden"], "x", color=c, markersize=4)
        for k, (sl, c, mk) in enumerate(((g, KLEUR["simulatie"], "o"), ("v2", TEKST2, "D"))):
            for i, p in enumerate(paren):
                y = res["rooster"][sl][m]["paren"].get(p)
                if y is not None:
                    ax.plot([i + (k + 0.5) * 0.2], [y], mk, color=c, markersize=7 if mk == "o" else 5,
                            markeredgecolor="white", markeredgewidth=1.2)
        ax.set_xticks(range(len(paren)))
        ax.set_xticklabels([p.replace("->", "→") for p in paren])
        ax.set_ylabel("overspraak (dB)")
        ax.set_title(f"{m}: spreker → microfoon van een ander", loc="left", fontsize=11)
        _stijl(ax)
    from matplotlib.lines import Line2D
    leg = [Line2D([], [], marker="o", color=KLEUR["echt"], linewidth=4, label="dasspeld, echt"),
           Line2D([], [], marker="o", color=KLEUR["headset"], linewidth=4, label="headset, echt (brongeluid)"),
           Line2D([], [], marker="o", linestyle="", color=KLEUR["simulatie"], label="simulatie ronde 3 (mediaan)"),
           Line2D([], [], marker="D", linestyle="", color=TEKST2, label="simulatie ronde 2 (mediaan)"),
           Line2D([], [], color=TEKST2, label="P90"), Line2D([], [], color=TEKST2, linestyle=(0, (2, 1)), label="P95")]
    axes[0].legend(handles=leg, ncol=6, fontsize=8, frameon=False, loc="lower left", bbox_to_anchor=(0, 1.12))
    fig.text(0.01, 0.005, "Stip = mediaan, dikke lijn = Q1–Q3, per solo-stuk van de spreker (≥ 0,5 s). x = uitschieter.",
             fontsize=8, color=TEKST2)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    return _bewaar(fig, uit, "overspraak_per_paar.png")


def rooster(res: dict, uit: Path) -> Path:
    """Elk roosterpunt: gemiddelde afwijking in anti-lekgedrag (A9) tegen de grootste afwijking in overspraak (A7)."""
    tab, kz = res["keuze"]["tabel"], res["keuze"]
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    for k, t in tab.items():
        if k == "v2":
            c, mk = TEKST2, "D"
        else:
            c = KLEUR["simulatie"] if k.split("|")[3] == "1" else KLEUR["echt"]
            mk = "o" if t["a8_max_ms"] <= 2 else "x"
        rand = TEKST if k == kz["gekozen"] else (c if mk == "x" else "white")
        ax.plot([t["a9_gem_pp"]], [t["a7_max_db"]], mk, color=c, markersize=9 if k == kz["gekozen"] else 7,
                markeredgecolor=rand, markeredgewidth=1.5 if k == kz["gekozen"] or mk == "x" else 1)
        if k in (kz["gekozen"], "v2"):
            ax.annotate("gekozen" if k != "v2" else "ronde 2", (t["a9_gem_pp"], t["a7_max_db"]), xytext=(6, 6),
                        textcoords="offset points", fontsize=8, color=TEKST)
    ax.axhline(3.0, color=TEKST2, linewidth=1, linestyle=(0, (3, 2)))
    ax.axvline(5.0, color=TEKST2, linewidth=1, linestyle=(0, (1, 2)))
    ax.axvline(10.0, color=TEKST2, linewidth=1, linestyle=(0, (3, 2)))
    ax.text(5.1, ax.get_ylim()[1] * 0.97, "±5 pp", fontsize=8, color=TEKST2, va="top")
    ax.text(10.1, ax.get_ylim()[1] * 0.97, "±10 pp", fontsize=8, color=TEKST2, va="top")
    ax.set_xlabel("A9: gemiddelde afwijking anti-lekgedrag (procentpunt)")
    ax.set_ylabel("A7: grootste afwijking overspraak (dB)")
    ax.set_title("Roosterpunten ronde 3 (blauw = stil, oranje = met beweging; x = vertraging buiten A8)", loc="left", fontsize=10)
    _stijl(ax)
    fig.tight_layout()
    return _bewaar(fig, uit, "ijkrooster.png")


def antilek(res: dict, uit: Path) -> Path:
    """Anti-lekgedrag per categorie: echt, simulatie ronde 2, simulatie ronde 3 (zelfde schatter)."""
    ms = list(res["echt"])
    g = res["keuze"]["gekozen"]
    fig, axes = plt.subplots(1, len(ms), figsize=(3.7 * len(ms), 3.6), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, m in zip(axes, ms):
        reeksen = [("echt", res["echt"][m]["antilek_echt_samenvatting"]["trivias"], KLEUR["echt"]),
                   ("ronde 2", res["rooster"]["v2"][m]["antilek"], KLEUR["v2"]),
                   ("ronde 3", res["rooster"][g][m]["antilek"], KLEUR["simulatie"])]
        x = np.arange(len(CATS))
        for k, (naam, d, c) in enumerate(reeksen):
            y = [d.get(cat) if d.get(cat) is not None else np.nan for cat, _ in CATS]
            ax.bar(x + (k - 1) * 0.27, y, 0.26, color=c, label=naam, edgecolor="white", linewidth=1.5)
            if naam == "echt":
                for xi, yi in zip(x + (k - 1) * 0.27, y):
                    if not np.isnan(yi):
                        ax.text(xi, yi + 1.5, f"{yi:.0f}", ha="center", fontsize=7, color=TEKST)
        ax.axvline(3.5, color=RASTER, linewidth=1)
        ax.set_xticks(x, [l for _, l in CATS], fontsize=8)
        ax.set_ylim(0, 105)
        ax.set_title(m, loc="left", fontsize=11)
        _stijl(ax)
    axes[0].set_ylabel("% weggehaald door anti-lek")
    axes[0].legend(frameon=False, fontsize=8, loc="upper left")
    fig.text(0.01, 0.01, "Links van de lijn: eigen spraak die wegvalt (lager = beter). Rechts: lek dat wegvalt (hoger = "
             "beter). Gemiddelde over de 4 sprekers; zelfde schatter (annotatie) voor echt en simulatie.", fontsize=8, color=TEKST2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    return _bewaar(fig, uit, "antilek.png")


def oorzaken(res: dict, uit: Path) -> Path:
    """Links: lekwinst per paar zoals het lekmodel die zelf schat; boven −7 dB grijpt het niet in. Rechts: overspraak
    per toonhoogteband (klankkleur van het lek t.o.v. eigen spraak)."""
    g = res["keuze"]["gekozen"]
    bronnen = [("echt", lambda m: res["echt"][m]["oorzaken"], KLEUR["echt"]),
               ("ronde 2", lambda m: res["rooster"]["v2"][m]["oorzaken"], KLEUR["v2"])]
    if "oorzaken" in res["rooster"][g][next(iter(res["echt"]))]:
        bronnen.append(("ronde 3", lambda m: res["rooster"][g][m]["oorzaken"], KLEUR["simulatie"]))
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 3.8), gridspec_kw={"width_ratios": [1, 1.3]})
    rng = np.random.default_rng(0)
    for k, (naam, f, c) in enumerate(bronnen):
        w = [x for m in res["echt"] for x in f(m)["modelwinsten"]["winsten_db"]]
        a1.plot(k + rng.uniform(-0.18, 0.18, len(w)), w, "o", color=c, markersize=4, alpha=0.7)
        beh = np.mean([x <= -7 for x in w]) if w else np.nan
        a1.text(k, max(w + [-7]) + 1.2, f"{100 * beh:.0f}% behandeld", ha="center", fontsize=8, color=TEKST)
        banden = np.array([f(m)["bandprofiel"]["gemiddeld_per_band"] for m in res["echt"]
                           if f(m)["bandprofiel"]["gemiddeld_per_band"]])
        if len(banden):
            hz = res["echt"][next(iter(res["echt"]))]["oorzaken"]["bandprofiel"]["banden_hz"]
            mid = [np.sqrt(a * b) for a, b in zip(hz[:-1], hz[1:])]
            a2.plot(mid, banden.mean(axis=0), "-o", color=c, linewidth=2, markersize=5, label=naam)
    a1.axhline(-7, color=TEKST2, linewidth=1, linestyle=(0, (3, 2)))
    a1.text(len(bronnen) - 0.5, -6.6, "grens lekmodel −7 dB", fontsize=8, color=TEKST2, ha="right")
    a1.set_xticks(range(len(bronnen)), [b[0] for b in bronnen])
    a1.set_ylabel("geschatte lekwinst per paar (dB)")
    a1.set_title("Wat het lekmodel zelf schat", loc="left", fontsize=10)
    a2.set_xscale("log")
    a2.set_xlabel("toonhoogteband (Hz)")
    a2.set_ylabel("overspraak per band (dB)")
    a2.set_title("Klankkleur van het lek", loc="left", fontsize=10)
    a2.legend(frameon=False, fontsize=8)
    for ax in (a1, a2):
        _stijl(ax)
    fig.tight_layout()
    return _bewaar(fig, uit, "oorzaken.png")


def exact(res: dict, uit: Path) -> Path:
    """Simulatie ronde 3, exact uit de losse onderdelen, per meetvariant van het lekmodel (gemiddeld over 4 vergaderingen)."""
    ms = list(res["simulatie_gekozen"])
    rijen = [("eigen_verwijderd_alleen", "O1", "eigen weg,\nalleen (O1)"),
             ("eigen_verwijderd_door_elkaar", "O1", "eigen weg,\noverlap (O1)"),
             ("eigen_verwijderd_alleen", "L1", "eigen weg,\nalleen (L1)"),
             ("eigen_verwijderd_door_elkaar", "L1", "eigen weg,\noverlap (L1)"),
             ("kort", "L1", "korte reacties\n>30% gedempt (L1)"),
             ("lek_onderdrukt_eigen_stil", "L1", "lek weg, eigenaar\nzwijgt (L1)")]
    varianten = [("trivias", KLEUR["echt"]), ("streng", KLEUR["simulatie"]), ("mild", KLEUR["headset"])]
    fig, ax = plt.subplots(figsize=(11, 3.6))
    x = np.arange(len(rijen))
    for i, (var, c) in enumerate(varianten):
        vals = []
        for k, cond, _ in rijen:
            per = [res["simulatie_gekozen"][m]["exact"][f"{cond}_{var}"] for m in ms]
            if k == "kort":
                n = sum(v["korte_antwoorden"] for mm in per for v in mm.values())
                vals.append(100 * sum(v["korte_antwoorden_aangetast"] for mm in per for v in mm.values()) / n if n else np.nan)
            else:
                v = [v.get(k) for mm in per for v in mm.values() if v.get(k) is not None]
                vals.append(100 * float(np.mean(v)) if v else np.nan)
        xs = x + (i - 1) * 0.27
        ax.bar(xs, vals, 0.26, color=c, label=var, edgecolor="white", linewidth=1.5)
        for xi, yi in zip(xs, vals):
            if not np.isnan(yi):
                ax.text(xi, yi + 1.5, f"{yi:.1f}" if yi < 10 else f"{yi:.0f}", ha="center", fontsize=7, color=TEKST)
    ax.axvline(4.5, color=RASTER, linewidth=1)
    ax.set_xticks(x, [l for _, _, l in rijen], fontsize=8)
    ax.set_ylim(0, 105)
    ax.set_ylabel("%")
    ax.set_title("Virtuele gesprekken ronde 3, exact gemeten per meetvariant van het lekmodel", loc="left", fontsize=11)
    ax.legend(frameon=False, fontsize=8, ncol=3, loc="upper left")
    _stijl(ax)
    fig.text(0.01, 0.01, "Links: schade aan eigen spraak (lager = beter). Rechts: lek dat wegvalt (hoger = beter). "
             "'streng' en 'mild' zijn meetvarianten, geen voorstel.", fontsize=8, color=TEKST2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    return _bewaar(fig, uit, "exact_simulatie.png")


def asr(an: dict, uit: Path, modus: str = "bevestigd") -> list:
    """Grafieken bij de ASR-meting: samenstelling woordfouten, uitkomst korte reacties, woorden bij de verkeerde
    spreker, en of de simulatie de richting van verschillen tussen varianten voorspelt."""
    sv = an[modus]["samenvatting"]
    hoofd = [("echt/H-L2", "headset\nkaal"), ("echt/H-L3-geen", "headset\nVervers"), ("echt/H-L3", "headset\n+ anti-lek"),
             ("echt/D-L2", "dasspeld\nkaal"), ("echt/D-L3-geen", "dasspeld\nVervers"), ("echt/D-L3", "dasspeld\n+ anti-lek")]
    hoofd = [(k, l) for k, l in hoofd if k in sv]
    paden = []
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(12, 4.0))
    x = np.arange(len(hoofd))
    onder = np.zeros(len(hoofd))
    for naam, sleutel, c in (("weggevallen", "weggevallen_pct", KLEUR["echt"]), ("vervangen", "vervangen_pct", KLEUR["headset"]),
                             ("ingevoegd", "ingevoegd_pct", KLEUR["simulatie"])):
        y = np.array([sv[k][sleutel] for k, _ in hoofd])
        a1.bar(x, y, 0.6, bottom=onder, color=c, label=naam, edgecolor="white", linewidth=1.5)
        onder += y
    for xi, yi in zip(x, onder):
        a1.text(xi, yi + 2, f"{yi:.0f}%", ha="center", fontsize=8, color=TEKST)
    a1.set_xticks(x, [l for _, l in hoofd], fontsize=7)
    a1.set_ylabel("% van de eigen woorden")
    a1.set_title("Woordfouten t.o.v. de eigen spreker", loc="left", fontsize=10)
    a1.legend(frameon=False, fontsize=8)
    onder = np.zeros(len(hoofd))
    for naam, c in (("herkend", KLEUR["headset"]), ("deels", KLEUR["geel"]), ("anders", KLEUR["simulatie"]), ("weg", KLEUR["echt"])):
        y = np.array([100 * sv[k][f"kort_{naam}"] / max(sv[k]["kort_totaal"], 1) for k, _ in hoofd])
        a2.bar(x, y, 0.6, bottom=onder, color=c, label=naam, edgecolor="white", linewidth=1.5)
        onder += y
    a2.set_xticks(x, [l for _, l in hoofd], fontsize=7)
    a2.set_ylabel("% van de korte reacties (≤ 2 woorden)")
    a2.set_title("Korte reacties: wat blijft er over", loc="left", fontsize=10)
    a2.legend(frameon=False, fontsize=8, ncol=4, loc="lower left", bbox_to_anchor=(0, 1.06))
    for ax in (a1, a2):
        _stijl(ax)
    fig.text(0.01, 0.01, f"Echte AMI-spraak, 4 vergaderingen, 16 sprekers. Tekst: {'alleen automatisch geaccepteerd' if modus == 'bevestigd' else 'alles'}. "
             "Ingevoegd = vooral tekst van andere sprekers (overspraak) en verzinsels.", fontsize=8, color=TEKST2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    paden.append(_bewaar(fig, uit, f"asr_echt_{modus}.png"))
    # richting: verschil t.o.v. 'geen anti-lek', echt tegen simulatie
    maten = [("wer", "WER (punt)"), ("weggevallen_pct", "eigen woorden weg (punt)"), ("woorden_ander", "woorden andere spreker"),
             ("kort_herkend", "korte reacties herkend"), ("verzinsels", "verzinsels")]
    var = [("huidig", "D-L3", "L1"), ("meer paren", "D-L3-streng", "L1-streng"), ("strenger/moment", "D-L3-mild", "L1-mild")]
    if all(f"sim/{s_}" in sv for _, _, s_ in var) and "sim/L0" in sv:
        fig, axes = plt.subplots(1, len(maten), figsize=(13, 3.2))
        for ax, (m_, label) in zip(axes, maten):
            for k, (vn, e_, s_) in enumerate(var):
                de = sv[f"echt/{e_}"][m_] - sv["echt/D-L3-geen"][m_]
                ds = sv[f"sim/{s_}"][m_] - sv["sim/L0"][m_]
                ax.bar([k - 0.18], [de], 0.34, color=KLEUR["echt"], edgecolor="white")
                ax.bar([k + 0.18], [ds], 0.34, color=KLEUR["simulatie"], edgecolor="white")
            ax.axhline(0, color=TEKST2, linewidth=0.8)
            ax.set_xticks(range(len(var)), [v[0] for v in var], fontsize=7)
            ax.set_title(label, loc="left", fontsize=9)
            _stijl(ax)
        from matplotlib.patches import Patch
        fig.legend(handles=[Patch(color=KLEUR["echt"], label="echt (dasspeld)"), Patch(color=KLEUR["simulatie"], label="simulatie")],
                   frameon=False, fontsize=8, ncol=2, loc="upper right")
        fig.text(0.01, 0.01, "Verschil met dezelfde opname zonder anti-lek. Huidig = Trivias-instelling; meer paren = paren tot −4 dB "
                 "met tolerantie 2 dB (milder per moment); strenger/moment = tolerantie 7 dB. Zelfde kant van 0 = richting goed voorspeld.", fontsize=7.5, color=TEKST2)
        fig.tight_layout(rect=(0, 0.06, 1, 0.92))
        paden.append(_bewaar(fig, uit, f"asr_richting_{modus}.png"))
    return paden


def alles(res_pad: Path) -> list:
    res = json.loads(Path(res_pad).read_text(encoding="utf-8"))
    uit = Path(res_pad).parent
    uit_lijst = [overspraak_per_paar(res, uit), rooster(res, uit), antilek(res, uit), oorzaken(res, uit)]
    if "simulatie_gekozen" in res:
        uit_lijst.append(exact(res, uit))
    return uit_lijst


if __name__ == "__main__":
    pad = Path(sys.argv[1])
    if pad.name == "analyse.json":
        an = json.loads(pad.read_text(encoding="utf-8"))
        print(asr(an, pad.parent, "bevestigd") + asr(an, pad.parent, "alle"))
    else:
        print(alles(pad))
