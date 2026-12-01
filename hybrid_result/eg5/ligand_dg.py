#!/usr/bin/env python3
"""eg5: binding free energy of every ligand from the edge ddG values, against experiment.

The ligand dG values are the least-squares solution of dG[to] - dG[from] = ddG[edge] over the
whole perturbation graph (every edge the same weight). Only differences are defined, so each
set is shifted to the mean of the experimental values of its ligands.

    python hybrid_result/eg5/ligand_dg.py
"""
import csv
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "analyze"))
from correlate_fortran_gpu import kendall_tau_b, pearson, spearman  # noqa: E402

METHODS = [("hybrid", "Hybrid topology", "hybrid_ddG"),
           ("dualtop", "Dual topology (QGPU)", "dualtop_ddGbar"),
           ("fortran", "Fortran", "fortran_ddGbar")]

exp = {name: node["dg_value"] for name, node in json.load(open(ROOT / "perturbations/eg5/mapping.json"))["nodes"].items()}
edges = list(csv.DictReader(open(HERE / "experiment_vs_hybrid_dualtop_ddg.csv")))


def solve(column):
    """[(ligand dG, number of edges, edge misfit)] for every connected piece of the graph.

    The eg5 graph has two pieces that no edge joins (the charged and the neutral ligands), so the
    calculation says nothing about one piece relative to the other: each is shifted on its own."""
    used = [e for e in edges if e[column] not in ("", None)]
    left = sorted({e["from"] for e in used} | {e["to"] for e in used})
    pieces = []
    while left:
        piece = {left[0]}
        grew = True
        while grew:
            grew = False
            for e in used:
                if (e["from"] in piece) != (e["to"] in piece):
                    piece |= {e["from"], e["to"]}
                    grew = True
        left = [n for n in left if n not in piece]
        mine = [e for e in used if e["from"] in piece]
        names = sorted(piece)
        index = {n: i for i, n in enumerate(names)}
        a = np.zeros((len(mine), len(names)))
        b = np.zeros(len(mine))
        for row, e in enumerate(mine):
            a[row, index[e["to"]]], a[row, index[e["from"]]], b[row] = 1.0, -1.0, float(e[column])
        dg = np.linalg.lstsq(a, b, rcond=None)[0]
        dg += np.mean([exp[n] for n in names]) - dg.mean()
        misfit = float(np.sqrt(np.mean((a @ dg - b) ** 2)))   # what the edges disagree on around cycles
        pieces.append((dict(zip(names, (float(v) for v in dg))), len(mine), misfit))
    return sorted(pieces, key=lambda p: -len(p[0]))


def report(label, dg, n_edges=None, misfit=None):
    xs = [exp[n] for n in dg]
    ys = [dg[n] for n in dg]
    err = [y - x for x, y in zip(xs, ys)]
    extra = "" if n_edges is None else f"  edges {n_edges:2d}  edge misfit {misfit:.2f}"
    print(f"{label:34s} ligands {len(dg):2d}  Kendall tau {kendall_tau_b(xs, ys):5.2f}  Spearman {spearman(xs, ys):5.2f}  "
          f"Pearson {pearson(xs, ys):5.2f}  RMSE {math.sqrt(sum(e * e for e in err) / len(err)):.2f}  "
          f"MUE {sum(map(abs, err)) / len(err):.2f}{extra}")


results = {}
for key, label, column in METHODS:
    pieces = solve(column)
    results[key] = {n: v for dg, _, _ in pieces for n, v in dg.items()}
    for number, (dg, n_edges, misfit) in enumerate(pieces, 1):
        report(f"{label}, piece {number}", dg, n_edges, misfit)
    report(f"{label}, all (pieces shifted apart)", results[key])
    print()

with open(HERE / "ligand_dg.csv", "w", newline="") as handle:
    writer = csv.writer(handle)
    writer.writerow(["ligand", "exp_dG"] + [f"{key}_dG" for key, _, _ in METHODS])
    for name in sorted(exp, key=exp.get):
        writer.writerow([name, f"{exp[name]:.3f}"] + [f"{results[key][name]:.3f}" if name in results[key] else "" for key, _, _ in METHODS])
print("wrote", HERE / "ligand_dg.csv")

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import Normalize  # noqa: E402

values = list(exp.values()) + [v for dg in results.values() for v in dg.values()]
low, high = math.floor(min(values) - 1.0), math.ceil(max(values) + 1.0)
grid = [low, high]
norm = Normalize(0.0, max(1.0, math.ceil(max(abs(dg[n] - exp[n]) for dg in results.values() for n in dg))))
fig = plt.figure(figsize=(5.2 * len(METHODS) + 0.6, 5.0), dpi=180)
spec = fig.add_gridspec(1, len(METHODS) + 1, width_ratios=[1.0] * len(METHODS) + [0.06], wspace=0.16)
axes = [fig.add_subplot(spec[0, i]) for i in range(len(METHODS))]
for ax, (key, label, _) in zip(axes, METHODS):
    dg = results[key]
    xs = [exp[n] for n in dg]
    ys = [dg[n] for n in dg]
    err = [y - x for x, y in zip(xs, ys)]
    ax.fill_between(grid, [x - 2 for x in grid], [x + 2 for x in grid], color="0.93", label="Within 2 kcal/mol", zorder=0)
    ax.fill_between(grid, [x - 1 for x in grid], [x + 1 for x in grid], color="0.84", label="Within 1 kcal/mol", zorder=1)
    ax.plot(grid, grid, color="black", linewidth=1.2, label="Identity line", zorder=2)
    sc = ax.scatter(xs, ys, c=[abs(e) for e in err], cmap="coolwarm", norm=norm, s=42, edgecolors="black", linewidths=0.45, zorder=4)
    ax.text(0.04, 0.96,
            rf"$r$ = {pearson(xs, ys):.2f}" "\n" rf"$\rho$ = {spearman(xs, ys):.2f}" "\n" rf"$\tau$ = {kendall_tau_b(xs, ys):.2f}" "\n"
            rf"RMSE = {math.sqrt(sum(e * e for e in err) / len(err)):.2f} kcal/mol" "\n" rf"MUE = {sum(map(abs, err)) / len(err):.2f} kcal/mol",
            transform=ax.transAxes, ha="left", va="top", fontsize=9,
            bbox={"facecolor": "white", "edgecolor": "0.80", "alpha": 0.82, "pad": 4})
    ax.set_xlim(low, high)
    ax.set_ylim(low, high)
    ax.set_aspect("equal", adjustable="box")
    ax.grid(True, linestyle="--", linewidth=0.35, color="0.75", alpha=0.7)
    ax.set_title(f"{label} vs experiment (N = {len(dg)} ligands)")
    ax.set_xlabel(r"Experimental $\Delta G$ (kcal/mol)")
axes[0].set_ylabel(r"Calculated $\Delta G$ (kcal/mol)")
fig.colorbar(sc, cax=fig.add_subplot(spec[0, len(METHODS)])).set_label("Absolute error |kcal/mol|", rotation=270, labelpad=18)
handles, labels = axes[0].get_legend_handles_labels()
by = dict(zip(labels, handles))
order = ["Identity line", "Within 1 kcal/mol", "Within 2 kcal/mol"]
fig.legend([by[k] for k in order], order, loc="lower center", ncol=3, frameon=False, bbox_to_anchor=(0.5, -0.02))
fig.savefig(HERE / "eg5_ligand_dg.png", bbox_inches="tight")
print("wrote", HERE / "eg5_ligand_dg.png")
