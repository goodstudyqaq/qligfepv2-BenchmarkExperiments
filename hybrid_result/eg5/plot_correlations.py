#!/usr/bin/env python3
"""eg5: hybrid topology, dual topology (QGPU) and Fortran ddG against experiment, one panel each.

Same look as analyze/correlate_experiment.py, for any number of methods.
    python hybrid_result/eg5/plot_correlations.py          # the 38 edges every method has
    python hybrid_result/eg5/plot_correlations.py --all    # every edge each method finished; the hybrid
                                                           # points are shaped by the convergence verdict
                                                           # in edge_quality.csv (hrex_quality.py --csv)
"""
import csv
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "analyze"))
import correlate_experiment as ce  # noqa: E402

ce.METHODS = [
    {"key": "hybrid", "label": "Hybrid topology", "value_column": "hybrid_ddG", "sem_column": "hybrid_sem"},
    {"key": "dualtop", "label": "Dual topology (QGPU)", "value_column": "dualtop_ddGbar", "sem_column": "dualtop_sem"},
    {"key": "fortran", "label": "Fortran", "value_column": "fortran_ddGbar", "sem_column": "fortran_sem"},
]

ALL = "--all" in sys.argv[1:]
rows = ce.load_rows(HERE / "experiment_vs_hybrid_dualtop_ddg.csv")
if not ALL:
    # Only the edges that every method has a value for (Fortran lacks three).
    rows = [r for r in rows if all(m["key"] in r for m in ce.METHODS)]
stats = {m["key"]: ce.stats_for_method([r for r in rows if m["key"] in r], m, "all_valid") for m in ce.METHODS}
verdict = {}
if ALL:
    verdict = {r["edge"]: r["verdict"] for r in csv.DictReader(open(HERE / "edge_quality.csv"))}
SHAPES = {"OK": ("o", "OK: converged"), "CHECK": ("D", "CHECK: warnings only"), "FAIL": ("X", "FAIL: a leg not converged")}

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import Normalize  # noqa: E402

values = [float(r["exp_ddG"]) for r in rows] + [float(r[m["key"]]) for m in ce.METHODS for r in rows if m["key"] in r]
low, high = math.floor(min(values) - 1.0), math.ceil(max(values) + 1.0)
grid = [low + (high - low) * i / 200 for i in range(201)]
errors = [abs(float(r[m["key"]]) - float(r["exp_ddG"])) for m in ce.METHODS for r in rows if m["key"] in r]
norm = Normalize(vmin=0.0, vmax=max(1.0, math.ceil(max(errors))))

n = len(ce.METHODS)
fig = plt.figure(figsize=(5.2 * n + 0.6, 5.0), dpi=180)
spec = fig.add_gridspec(1, n + 1, width_ratios=[1.0] * n + [0.06], wspace=0.16)
axes = [fig.add_subplot(spec[0, i]) for i in range(n)]
for ax, m in zip(axes, ce.METHODS):
    sel = [r for r in rows if m["key"] in r]
    xs = [float(r["exp_ddG"]) for r in sel]
    ys = [float(r[m["key"]]) for r in sel]
    sems = [r.get(m["key"] + "_sem") for r in sel]
    ax.fill_between(grid, [x - 2 for x in grid], [x + 2 for x in grid], color="0.93", label="Within 2 kcal/mol", zorder=0)
    ax.fill_between(grid, [x - 1 for x in grid], [x + 1 for x in grid], color="0.84", label="Within 1 kcal/mol", zorder=1)
    ax.plot(grid, grid, color="black", linewidth=1.2, label="Identity line", zorder=2)
    if any(s for s in sems):
        ax.errorbar(xs, ys, yerr=[s or 0.0 for s in sems], fmt="none", ecolor="0.45", elinewidth=1.0, capsize=2.0, alpha=0.85, zorder=3)
    if ALL and m["key"] == "hybrid":
        for v, (marker, label) in SHAPES.items():
            pick = [i for i, r in enumerate(sel) if verdict[r["fep_id"]] == v]
            sc = ax.scatter([xs[i] for i in pick], [ys[i] for i in pick], c=[abs(ys[i] - xs[i]) for i in pick],
                            cmap="coolwarm", norm=norm, s=58 if marker == "X" else 46, marker=marker,
                            edgecolors="black", linewidths=0.45, zorder=4, label=f"{label} ({len(pick)})")
    else:
        sc = ax.scatter(xs, ys, c=[abs(y - x) for x, y in zip(xs, ys)], cmap="coolwarm", norm=norm, s=42, edgecolors="black", linewidths=0.45, zorder=4)
    s = stats[m["key"]]
    ax.text(0.04, 0.96,
            rf"$r$ = {s['pearson_r']:.2f}" "\n" rf"$\rho$ = {s['spearman_rho']:.2f}" "\n" rf"$\tau$ = {s['kendall_tau_b']:.2f}" "\n"
            rf"RMSE = {s['rmse']:.2f} kcal/mol" "\n" rf"MUE = {s['mae_mue']:.2f} kcal/mol",
            transform=ax.transAxes, ha="left", va="top", fontsize=9,
            bbox={"facecolor": "white", "edgecolor": "0.80", "alpha": 0.82, "pad": 4})
    ax.set_xlim(low, high)
    ax.set_ylim(low, high)
    ax.set_aspect("equal", adjustable="box")
    ax.grid(True, linestyle="--", linewidth=0.35, color="0.75", alpha=0.7)
    ax.set_title(f"{m['label']} vs experiment (N = {len(sel)})")
    ax.set_xlabel(r"Experimental $\Delta\Delta G$ (kcal/mol)")
    print(f"{m['label']:22s} N {len(sel)}  r {s['pearson_r']:.2f}  rho {s['spearman_rho']:.2f}  tau {s['kendall_tau_b']:.2f}  RMSE {s['rmse']:.2f}  MUE {s['mae_mue']:.2f}")
axes[0].set_ylabel(r"Calculated $\Delta\Delta G_{calc}$ (kcal/mol)")
fig.colorbar(sc, cax=fig.add_subplot(spec[0, n])).set_label("Absolute error |kcal/mol|", rotation=270, labelpad=18)
handles, labels = axes[0].get_legend_handles_labels()
by = dict(zip(labels, handles))
order = ["Identity line", "Within 1 kcal/mol", "Within 2 kcal/mol"]
if ALL:
    order += [k for k in by if k.split(":")[0] in SHAPES]
    for k in order[3:]:
        by[k] = plt.Line2D([], [], linestyle="none", marker=SHAPES[k.split(":")[0]][0], markersize=7,
                           markerfacecolor="white", markeredgecolor="black")
fig.legend([by[k] for k in order], order, loc="lower center", ncol=3, frameon=False,
           bbox_to_anchor=(0.5, -0.07 if ALL else -0.02))
out = HERE / ("eg5_experiment_correlations_all_edges.png" if ALL else "eg5_experiment_correlations_hybrid.png")
fig.savefig(out, bbox_inches="tight")
print("wrote", out)
