"""Grafieken bij de AMI-ijking (statische PNG, licht). Palet: gevalideerde standaardvolgorde (blauw, oranje, aqua)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

KLEUR = {"echt": "#257de0", "simulatie": "#f47230", "headset": "#00b894"}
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


def overspraak_per_paar(res: dict, uit: Path) -> Path:
    """Per vergadering per microfoonpaar: mediaan (stip), Q1–Q3 (dik), P90/P95 (streepjes), uitschieters (x).
    Echte dasspeld, echte headset (bestaande overspraak in het brongeluid) en de gekozen simulatie."""
    ms = list(res["per_vergadering"])
    fig, axes = plt.subplots(len(ms), 1, figsize=(11, 3.2 * len(ms)), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, m in zip(axes, ms):
        v = res["per_vergadering"][m]
        bronnen = [("echt", v["overspraak_dasspeld"]), ("headset", v["overspraak_headset"])]
        if m in res.get("simulatie_gekozen", {}):
            bronnen.append(("simulatie", res["simulatie_gekozen"][m]["overspraak"]))
        paren = sorted(v["overspraak_dasspeld"]["paren"])
        for k, (naam, ov) in enumerate(bronnen):
            for i, p in enumerate(paren):
                s = ov["paren"].get(p, {})
                if not s.get("n"):
                    continue
                x = i + (k - 1) * 0.25
                c = KLEUR[naam]
                ax.plot([x, x], [s["q1"], s["q3"]], color=c, linewidth=4, solid_capstyle="round")
                ax.plot([x], [s["mediaan"]], "o", color=c, markersize=8, markeredgecolor="white", markeredgewidth=1.5)
                ax.plot([x - 0.07, x + 0.07], [s["p90"]] * 2, color=c, linewidth=1.5)
                ax.plot([x - 0.07, x + 0.07], [s["p95"]] * 2, color=c, linewidth=1.5, linestyle=(0, (2, 1)))
                if s.get("uitschieters_waarden"):
                    ax.plot([x] * len(s["uitschieters_waarden"]), s["uitschieters_waarden"], "x", color=c, markersize=5)
        ax.set_xticks(range(len(paren)))
        ax.set_xticklabels([p.replace("->", "→") for p in paren])
        ax.set_ylabel("overspraak (dB t.o.v. eigen mic)")
        ax.set_title(f"{m}: spreker → microfoon van een ander", loc="left", fontsize=11)
        _stijl(ax)
    from matplotlib.lines import Line2D
    leg = [Line2D([], [], marker="o", color=KLEUR[n], linewidth=4, label=l) for n, l in
           (("echt", "dasspeld, echt"), ("headset", "headset, echt (brongeluid)"), ("simulatie", "dasspeld, simulatie"))]
    leg += [Line2D([], [], color=TEKST2, label="P90"), Line2D([], [], color=TEKST2, linestyle=(0, (2, 1)), label="P95"),
            Line2D([], [], marker="x", linestyle="", color=TEKST2, label="uitschieter")]
    axes[0].legend(handles=leg, ncol=6, fontsize=8, frameon=False, loc="lower left", bbox_to_anchor=(0, 1.12))
    fig.text(0.01, 0.005, "Stip = mediaan, dikke lijn = Q1–Q3, per solo-stuk van de spreker (≥ 0,5 s). "
             "Waarden onder de ruisvloer zijn bovengrenzen.", fontsize=8, color=TEKST2)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    p = uit / "overspraak_per_paar.png"
    fig.savefig(p, dpi=130)
    plt.close(fig)
    return p


def rooster(res: dict, uit: Path) -> Path:
    fouten = res["rooster_afwijking_db"]
    afst = sorted({float(k.split("|")[0]) for k in fouten})
    rt = sorted({float(k.split("|")[1]) for k in fouten})
    z = np.array([[fouten[f"{a}|{r}"] for a in afst] for r in rt])
    fig, ax = plt.subplots(figsize=(6.5, 3))
    im = ax.imshow(z, cmap="Blues_r", aspect="auto")
    for i in range(len(rt)):
        for j in range(len(afst)):
            ax.text(j, i, f"{z[i, j]:.1f}", ha="center", va="center", fontsize=9,
                    color="white" if z[i, j] < z.mean() else TEKST)
    ax.set_xticks(range(len(afst)), [f"{a:g} m" for a in afst])
    ax.set_yticks(range(len(rt)), [f"{r:g} s" for r in rt])
    ax.set_xlabel("afstand tussen sprekers")
    ax.set_ylabel("nagalm (RT60)")
    ax.set_title("Afwijking simulatie t.o.v. echte dasspelden (dB, mediaan overspraak)", loc="left", fontsize=10)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.tick_params(colors=TEKST2, labelsize=9)
    fig.tight_layout()
    p = uit / "ijkrooster.png"
    fig.savefig(p, dpi=130)
    plt.close(fig)
    return p


def antilek(res: dict, uit: Path) -> Path:
    cats = [("eigen_alleen", "eigen spraak\nalleen"), ("eigen_door_elkaar", "eigen spraak\ndoor elkaar"),
            ("korte_reacties", "korte\nreacties"), ("zachte_reacties", "zachte\nreacties"),
            ("lek_1_ander", "lek\n1 ander"), ("lek_2plus_anderen", "lek\n≥ 2 anderen")]

    def waarde(d, k):
        x = d.get(k, {})
        return x.get("weg") if "weg" in x else x.get("gemiddeld_weg")

    def gem(per_spreker, k):
        v = [waarde(d, k) for d in per_spreker.values()]
        v = [x for x in v if x is not None]
        return 100 * float(np.mean(v)) if v else np.nan

    ms = list(res["per_vergadering"])
    fig, axes = plt.subplots(1, len(ms), figsize=(4.2 * len(ms), 3.6), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, m in zip(axes, ms):
        e = [gem(res["per_vergadering"][m]["antilek_echt_dasspeld"], k) for k, _ in cats]
        s = [gem(res["simulatie_gekozen"][m]["antilek_schatter"], k) for k, _ in cats] if m in res.get("simulatie_gekozen", {}) else None
        x = np.arange(len(cats))
        ax.bar(x - 0.2, e, 0.38, color=KLEUR["echt"], label="echt", edgecolor="white", linewidth=2)
        if s:
            ax.bar(x + 0.2, s, 0.38, color=KLEUR["simulatie"], label="simulatie", edgecolor="white", linewidth=2)
        for xi, yi in zip(x - 0.2, e):
            if not np.isnan(yi):
                ax.text(xi, yi + 1.5, f"{yi:.0f}", ha="center", fontsize=8, color=TEKST)
        ax.axvline(3.5, color=RASTER, linewidth=1)
        ax.set_xticks(x, [l for _, l in cats], fontsize=8)
        ax.set_ylim(0, 105)
        ax.set_title(m, loc="left", fontsize=11)
        ax.set_ylabel("% weggehaald door anti-lek")
        _stijl(ax)
    axes[0].legend(frameon=False, fontsize=8, loc="upper left")
    fig.text(0.01, 0.01, "Links van de lijn: eigen spraak die onterecht wegvalt (lager = beter). Rechts: lek dat "
             "wegvalt (hoger = beter). Gemiddelde over de 4 sprekers.", fontsize=8, color=TEKST2)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    p = uit / "antilek.png"
    fig.savefig(p, dpi=130)
    plt.close(fig)
    return p


def alles(res_pad: Path) -> list:
    res = json.loads(Path(res_pad).read_text(encoding="utf-8"))
    uit = Path(res_pad).parent
    return [overspraak_per_paar(res, uit), rooster(res, uit), antilek(res, uit)]


if __name__ == "__main__":
    print(alles(Path(sys.argv[1])))
