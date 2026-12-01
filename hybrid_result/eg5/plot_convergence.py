#!/usr/bin/env python3
"""eg5: calculated against experimental ddG for the 41 hybrid edges, marked by the convergence verdict.

    python hybrid_result/eg5/plot_convergence.py

Reads experiment_vs_hybrid_dualtop_ddg.csv and edge_quality.csv (hrex_quality.py --csv on the
eg5_r30_hybrid results); writes eg5_edges_convergence.png.
"""
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.stats import kendalltau, pearsonr

HERE = Path(__file__).resolve().parent
TEXT, TEXT2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
STYLE = {  # status colours of the reference palette, each with its own marker shape
    "OK": ("#0aac23", "o", "OK"),
    "CHECK": ("#fbb315", "D", "CHECK"),
    "FAIL": ("#dc3c3d", "X", "FAIL"),
}

rows = {r["fep_id"]: r for r in csv.DictReader(open(HERE / "experiment_vs_hybrid_dualtop_ddg.csv"))}
verdict = {r["edge"]: r["verdict"] for r in csv.DictReader(open(HERE / "edge_quality.csv"))}
exp = np.array([float(rows[e]["exp_ddG"]) for e in rows])
calc = np.array([float(rows[e]["hybrid_ddG"]) for e in rows])
ver = np.array([verdict[e] for e in rows])
err = calc - exp

plt.rcParams.update({"font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": TEXT, "xtick.color": TEXT2,
                     "ytick.color": TEXT2, "axes.titlecolor": TEXT, "text.color": TEXT})
fig, (ax, bx) = plt.subplots(1, 2, figsize=(11.5, 5.2), gridspec_kw={"width_ratios": [1.25, 1]})

# (a) calculated against experiment
lim = (-6.5, 4.5)
xs = np.array(lim)
ax.fill_between(xs, xs - 1, xs + 1, color="#f2f2f2", zorder=0, lw=0)
ax.plot(xs, xs, color=AXIS, lw=1, zorder=1)
for v, (color, marker, label) in STYLE.items():
    m = ver == v
    ax.scatter(exp[m], calc[m], s=64 if marker != "X" else 80, marker=marker, color=color, edgecolor="white",
               linewidth=0.8, zorder=3, label=f"{label} ({m.sum()} edges)")
worst = int(np.argmax(np.abs(err)))
ax.annotate("1085666 → 1084431", (exp[worst], calc[worst]), xytext=(-0.6, -5.3), color=TEXT2, fontsize=9,
            va="center", ha="right", arrowprops=dict(arrowstyle="-", color=AXIS, lw=0.8))
tau, r = kendalltau(exp, calc)[0], pearsonr(exp, calc)[0]
ax.text(0.03, 0.97, f"41 edges, one replicate\nKendall τ {tau:.2f}   Pearson r {r:.2f}\n"
        f"RMSE {np.sqrt((err ** 2).mean()):.2f}   MUE {np.abs(err).mean():.2f} kcal/mol",
        transform=ax.transAxes, va="top", fontsize=9, color=TEXT2)
ax.set(xlim=lim, ylim=lim, xlabel="Experimental ΔΔG (kcal/mol)", ylabel="Calculated ΔΔG (kcal/mol)")
ax.set_aspect("equal")
ax.grid(color=GRID, lw=0.6, zorder=0)
ax.set_axisbelow(True)
ax.legend(loc="upper left", bbox_to_anchor=(0.0, 0.83), frameon=False, fontsize=9, title="Convergence verdict", title_fontsize=9, alignment="left")
ax.set_title("a   Calculated against experiment (grey band: ±1 kcal/mol)", loc="left", fontsize=10.5)

# (b) absolute error per verdict
rng = np.random.default_rng(3)
for i, (v, (color, marker, _)) in enumerate(STYLE.items()):
    e = np.abs(err[ver == v])
    x = i + rng.uniform(-0.16, 0.16, len(e))
    bx.scatter(x, e, s=52 if marker != "X" else 66, marker=marker, color=color, edgecolor="white",
               linewidth=0.8, zorder=3)
    bx.plot([i - 0.3, i + 0.3], [e.mean()] * 2, color=TEXT, lw=2, zorder=4, solid_capstyle="round")
    bx.text(i + 0.33, e.mean(), f"MUE {e.mean():.2f}", va="center", fontsize=9, color=TEXT)
bx.axhline(1.0, color=AXIS, lw=1, ls=(0, (4, 3)), zorder=1)
bx.set_xticks(range(3), [f"{v}\n{(np.abs(err[ver == v]) > 1).sum()} of {(ver == v).sum()} edges\nabove 1 kcal/mol" for v in STYLE])
bx.set(xlim=(-0.6, 2.75), ylim=(-0.15, 6.4), ylabel="|Calculated − experimental| (kcal/mol)")
bx.grid(axis="y", color=GRID, lw=0.6)
bx.set_axisbelow(True)
bx.tick_params(axis="x", length=0, pad=8)
bx.set_title("b   Error by convergence verdict", loc="left", fontsize=10.5)
for a in (ax, bx):
    a.spines[["top", "right"]].set_visible(False)

fig.tight_layout()
fig.savefig(HERE / "eg5_edges_convergence.png", dpi=200, facecolor="white")
print("wrote", HERE / "eg5_edges_convergence.png")
