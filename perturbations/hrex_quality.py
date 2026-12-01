"""Quality flags for the edges of a replica-exchange FEP dataset (results of fep.run_hrex).

    python hrex_quality.py RESULTS [--variant rest_refine] [--mapping mapping.json] [--csv out.csv]

RESULTS is the dataset folder of the results, laid out as the submit scripts write it:

    RESULTS/<edge>/<variant>/<water|protein>/rep_<n>/result.txt
    RESULTS/<edge>/<variant>/<water|protein>/input_<n>/FEP1.fep

Every edge gets a verdict from the numbers the run already records; nothing is compared with
experiment. FAIL = a flag in capitals, CHECK = only flags in lower case, OK = none.

    flag             leg/edge  FAIL (capitals)                  CHECK (lower case)
    trips            leg       no round trip                    fewer than --trips (3)
    halves           leg       halves differ by > --halves (1)  by more than half of that
    acceptance       leg       a lambda pair below --acc (0.1)  below twice that
    rest             leg       -                                a REST pair below --acc
    replicates       leg       std over replicates > --spread   more than half of that
                               (1), or one replicate > 2 kcal/mol from the mean and the median
    single           edge      -                                only one replicate of a leg
    large            edge      -                                more than --heavy (10) changed heavy atoms
    charge           edge      -                                a changed group carries a net charge
    missing          edge      a leg has no finished replicate  -

The column "stored" counts the runs of each leg (water/protein) that kept the state of every
window (states.npz): those can be continued with  fep.run_hrex ... --extend CYCLES  instead of
being run again from the start.

The last two come from the FEP file: the changed atoms are the soft-core ones, heavy = mass above
3.1 in the state where the atom is real, and the net charge is that of the atoms of one state.

--to-extend MAX lists the runs to continue, one per line as "edge leg replicate cycles": runs
that are not converged by the workflow's own check (result.txt says "converged no"), have
their states stored and have done fewer than MAX swap cycles. The rule that goes with it: a
run is continued by its original length, up to three times that length in all; a run that is
still not converged then is reported as such, and the replicates decide how far to trust it.

With --mapping (the QligFEP mapping.json with the experimental ddG of every edge) the table also
shows the error, and the errors are summarised per verdict.
"""
import argparse
import csv
import json
import re
import statistics
from pathlib import Path

LEGS = ("water", "protein")


def read_result(path):
    """One result.txt: dG, its halves, round trips and the acceptance of lambda and REST pairs."""
    text = path.read_text()

    def number(label):
        return float(re.search(re.escape(label) + r"\s+(-?[\d.]+)", text).group(1))

    lam_acc, rest_acc, table = [], [], False
    for line in text.splitlines():
        f = line.split()
        if f[:2] == ["lambda", "scale"]:
            table = True
        elif table and len(f) == 5:
            # a pair is a lambda pair if the lambda changes; REST pairs keep the lambda of an end state
            (lam_acc if abs(float(f[2]) - float(f[0])) > 1e-4 else rest_acc).append(float(f[3]))
    converged = re.search(r"^converged\s+(\S+)", text, re.M)
    return {"cycles": int(number("swap cycles")), "converged": converged.group(1).rstrip(":") if converged else None,
            "stored": (path.parent / "states.npz").is_file(), "replicate": int(path.parent.name.split("_")[-1]),
            "dg": number("dG state 1 -> state 2"), "first": number("dG first half"),
            "second": number("dG second half"), "trips": int(number("round trips")),
            "lam_acc": min(lam_acc) if lam_acc else None, "rest_acc": min(rest_acc) if rest_acc else None}


def read_change(fep):
    """(changed heavy atoms, largest |net charge| of the changed atoms of one state) from a FEP file."""
    sections, name = {}, None
    for line in fep.read_text().splitlines():
        line = line.split("!")[0].strip()
        if line.startswith("["):
            name = line.strip("[]").lower()
            sections[name] = []
        elif line and name:
            sections[name].append(line.split())
    if not all(k in sections for k in ("softcore", "change_atoms", "change_charges", "atom_types")):
        return None, None
    mass = {f[0]: float(f[-1]) for f in sections["atom_types"]}
    types = {f[0]: f[1:3] for f in sections["change_atoms"]}
    charges = {f[0]: [float(x) for x in f[1:3]] for f in sections["change_charges"]}
    heavy, net = 0, [0.0, 0.0]
    for f in sections["softcore"]:
        for state in (0, 1):
            if f[1 + state] != "0":                              # real in this state, dummy in the other
                heavy += mass.get(types[f[0]][state], 0.0) > 3.1
                net[state] += charges[f[0]][state]
    return heavy, max(abs(x) for x in net)


def leg_flags(reps, args):
    flags = []
    if min(r["trips"] for r in reps) == 0:
        flags.append("TRIPS")
    elif min(r["trips"] for r in reps) < args.trips:
        flags.append("trips")
    worst = max(abs(r["second"] - r["first"]) for r in reps)
    if worst > args.halves:
        flags.append("HALVES")
    elif worst > args.halves / 2:
        flags.append("halves")
    lam = [r["lam_acc"] for r in reps if r["lam_acc"] is not None]
    if lam and min(lam) < args.acc:
        flags.append("ACCEPTANCE")
    elif lam and min(lam) < 2 * args.acc:
        flags.append("acceptance")
    rest = [r["rest_acc"] for r in reps if r["rest_acc"] is not None]
    if rest and min(rest) < args.acc:
        flags.append("rest")
    values = [r["dg"] for r in reps]
    if len(values) > 1:
        spread = statistics.stdev(values)
        mean, median = statistics.mean(values), statistics.median(values)
        outlier = len(values) > 2 and any(abs(v - mean) > 2 and abs(v - median) > 2 for v in values)
        if spread > args.spread or outlier:
            flags.append("REPLICATES")
        elif spread > args.spread / 2:
            flags.append("replicates")
    return flags


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("results", type=Path)
    p.add_argument("--variant", default="rest_refine")
    p.add_argument("--mapping", type=Path, help="mapping.json with the experimental ddG of the edges")
    p.add_argument("--csv", type=Path, help="also write the table here")
    p.add_argument("--to-extend", type=int, metavar="MAX",
                   help="only list the runs to continue: not converged, states stored, fewer than MAX cycles")
    p.add_argument("--trips", type=int, default=3, help="fewest round trips of a leg without a flag")
    p.add_argument("--halves", type=float, default=1.0, help="largest half difference before FAIL (kcal/mol)")
    p.add_argument("--acc", type=float, default=0.1, help="lowest acceptance of a pair before FAIL")
    p.add_argument("--spread", type=float, default=1.0, help="largest std over replicates before FAIL (kcal/mol)")
    p.add_argument("--heavy", type=int, default=10, help="most changed heavy atoms without a flag")
    args = p.parse_args()

    exp = {}
    if args.mapping:
        for edge in json.loads(args.mapping.read_text())["edges"]:
            exp[f"FEP_{edge['from']}_{edge['to']}"] = float(edge["ddg_value"])

    if args.to_extend is not None:
        for edge_dir in sorted(d for d in args.results.iterdir() if (d / args.variant).is_dir()):
            for leg in LEGS:
                for f in sorted((edge_dir / args.variant / leg).glob("rep_*/result.txt")):
                    r = read_result(f)
                    if r["converged"] == "no" and r["stored"] and r["cycles"] < args.to_extend:
                        print(edge_dir.name, leg, r["replicate"], r["cycles"])
        return

    rows = []
    for edge_dir in sorted(d for d in args.results.iterdir() if (d / args.variant).is_dir()):
        legs, flags, stored = {}, [], {}
        for leg in LEGS:
            files = sorted((edge_dir / args.variant / leg).glob("rep_*/result.txt"))
            legs[leg] = [read_result(f) for f in files]
            stored[leg] = sum((f.parent / "states.npz").is_file() for f in files)
        if not all(legs.values()):
            flags.append("MISSING")
        for leg in LEGS:
            if legs[leg]:
                flags += [f"{leg[0]}:{flag}" for flag in leg_flags(legs[leg], args)]
        if any(len(legs[leg]) == 1 for leg in LEGS):
            flags.append("single")
        fep = next(iter(sorted((edge_dir / args.variant).glob("*/input_*/FEP1.fep"))), None)
        heavy, net = read_change(fep) if fep else (None, None)
        if heavy is not None and heavy > args.heavy:
            flags.append("large")
        if net is not None and net >= 0.5:
            flags.append("charge")

        ddg = sem = None
        if all(legs.values()):
            mean = {leg: statistics.mean(r["dg"] for r in legs[leg]) for leg in LEGS}
            ddg = mean["protein"] - mean["water"]
            if all(len(legs[leg]) > 1 for leg in LEGS):
                sem = sum(statistics.variance([r["dg"] for r in legs[leg]]) / len(legs[leg]) for leg in LEGS) ** 0.5
        hard = [f for f in flags if f.split(":")[-1].isupper()]
        soft = [f for f in flags if f not in hard and f != "single"]
        rows.append({"edge": edge_dir.name, "verdict": "FAIL" if hard else "CHECK" if soft else "OK",
                     "ddG": ddg, "sem": sem, "replicates": "/".join(str(len(legs[leg])) for leg in LEGS),
                     "trips": "/".join(str(min(r["trips"] for r in legs[leg])) if legs[leg] else "-" for leg in LEGS),
                     "stored": "/".join(str(stored[leg]) for leg in LEGS),
                     "heavy": heavy, "exp": exp.get(edge_dir.name), "flags": " ".join(flags)})
    if not rows:
        raise SystemExit(f"no edge with the variant {args.variant} under {args.results}")

    def show(value, form="{:+.2f}"):
        return "" if value is None else form.format(value)

    order = {"FAIL": 0, "CHECK": 1, "OK": 2}
    rows.sort(key=lambda r: (order[r["verdict"]], r["edge"]))
    width = max(len(r["edge"]) for r in rows)
    print(f"{'edge':{width}s}  verdict  {'ddG':>6s} {'sem':>5s}  reps  trips  stored  heavy  {'exp':>6s} {'error':>6s}  flags (w: water leg, p: protein leg)")
    for r in rows:
        error = None if r["exp"] is None or r["ddG"] is None else r["ddG"] - r["exp"]
        r["error"] = error
        print(f"{r['edge']:{width}s}  {r['verdict']:7s}  {show(r['ddG']):>6s} {show(r['sem'], '{:.2f}'):>5s}  "
              f"{r['replicates']:>4s}  {r['trips']:>5s}  {r['stored']:>6s}  {show(r['heavy'], '{:d}'):>5s}  {show(r['exp']):>6s} {show(error):>6s}  {r['flags']}")
    print()
    for verdict in order:
        group = [r for r in rows if r["verdict"] == verdict]
        errors = [abs(r["error"]) for r in group if r["error"] is not None]
        line = f"{verdict:5s} {len(group):3d} edges"
        if errors:
            line += f", mean |error| {statistics.mean(errors):.2f} kcal/mol, above 1 kcal/mol: {sum(e > 1 for e in errors)} of {len(errors)}"
        print(line)

    if args.csv:
        with open(args.csv, "w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["edge", "verdict", "ddG", "sem", "replicates", "trips", "stored", "heavy", "exp", "error", "flags"])
            writer.writeheader()
            writer.writerows(rows)
        print("wrote", args.csv)


if __name__ == "__main__":
    main()
