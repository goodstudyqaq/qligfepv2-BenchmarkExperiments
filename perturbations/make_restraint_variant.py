"""Copy FEP inputs and keep only the ligand-pair restraints of another QligFEP restraint method.

    python make_restraint_variant.py SRC DST --ligands DIR --edges FEP_21_22 FEP_22_17 \
        [--method element_p] [--original heavyatom_p]

SRC is a dataset folder with 1.water/FEP_*/inputfiles and 2.protein/FEP_*/inputfiles (e.g.
cdk2_gapsys). For every edge and leg the inputfiles are copied to DST, and in every .inp file the
[distance_restraints] lines between the two ligand copies are cut down to the pairs that
`--method` gives. Nothing else changes: topology, coordinates and FEP file stay the same.

The pairs come from QligFEP's own RestraintSetter on the ligand sdf files in --ligands, numbered
as QligFEP does it (atom serials of residues LIG and LID in top_p.pdb or <lig1>_<lig2>.pdb). As a
check, the restraints of `--original` (the method the inputs were made with) must be exactly the
pairs already in md_0500_0500.inp, and the new pairs must be a subset of them.
"""
import argparse
import re
import shutil
from pathlib import Path

from loguru import logger

from QligFEP.restraints.restraint_setter import RestraintSetter

logger.remove()
LEGS = {"1.water": "water", "2.protein": "protein"}


def setter_args(method):
    """RestraintSetter.set_restraints keyword arguments for a QligFEP method name like element_p."""
    compare, level = method.split("_")
    if level == "p":
        return dict(atom_compare_method=compare, strict_surround=False)
    if level == "ls":
        return dict(atom_compare_method=compare, strict_surround=True, ignore_surround_atom_type=True)
    if level == "strict":
        return dict(atom_compare_method=compare, strict_surround=True, ignore_surround_atom_type=False)
    raise ValueError(f"unknown restraint method {method}")


def ligand_serials(pdb):
    """Atom serials of residues LIG and LID, in file order."""
    serials = {"LIG": [], "LID": []}
    for line in Path(pdb).read_text().splitlines():
        if line.startswith(("ATOM", "HETATM")) and line[17:20] in serials:
            serials[line[17:20]].append(int(line[6:11]))
    return serials["LIG"], serials["LID"]


def restraint_pairs(inp):
    """(ai, aj) of the [distance_restraints] section of a Q input file."""
    pairs, inside = set(), False
    for line in Path(inp).read_text().splitlines():
        if line.startswith("["):
            inside = line.strip() == "[distance_restraints]"
        elif inside and line.strip():
            ai, aj = line.split()[:2]
            pairs.add((int(ai), int(aj)))
    return pairs


def keep_pairs(inp, keep):
    """Rewrite `inp` with only the distance restraints in `keep`; returns how many were removed."""
    out, inside, removed = [], False, 0
    for line in Path(inp).read_text().splitlines(keepends=True):
        if line.startswith("["):
            inside = line.strip() == "[distance_restraints]"
        elif inside and line.strip():
            ai, aj = line.split()[:2]
            if (int(ai), int(aj)) not in keep:
                removed += 1
                continue
        out.append(line)
    Path(inp).write_text("".join(out))
    return removed


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("src", type=Path)
    parser.add_argument("dst", type=Path)
    parser.add_argument("--ligands", type=Path, required=True, help="folder with <ligand>.sdf")
    parser.add_argument("--edges", nargs="+", required=True, help="e.g. FEP_21_22")
    parser.add_argument("--method", default="element_p")
    parser.add_argument("--original", default="heavyatom_p")
    args = parser.parse_args()

    for edge in args.edges:
        lig1, lig2 = re.fullmatch(r"FEP_(.+?)_(.+)", edge).groups()
        setter = RestraintSetter(args.ligands / f"{lig1}.sdf", args.ligands / f"{lig2}.sdf")
        original = setter.set_restraints(**setter_args(args.original))
        new = setter.set_restraints(**setter_args(args.method))
        if not set(new.items()) <= set(original.items()):
            raise SystemExit(f"{edge}: {args.method} pairs are not a subset of {args.original}")
        for leg, system in LEGS.items():
            source = args.src / leg / edge / "inputfiles"
            target = args.dst / leg / edge / "inputfiles"
            pdb = source / ("top_p.pdb" if system == "protein" else f"{lig1}_{lig2}.pdb")
            lig, lid = ligand_serials(pdb)
            expected = {(lig[k], lid[v]) for k, v in original.items()}
            found = restraint_pairs(source / "md_0500_0500.inp")
            if found != expected:
                raise SystemExit(f"{edge} {leg}: md_0500_0500.inp restraints differ from {args.original} "
                                 f"({len(found)} in the file, {len(expected)} computed)")
            keep = {(lig[k], lid[v]) for k, v in new.items()}
            if target.exists():
                raise SystemExit(f"{target} exists already")
            shutil.copytree(source, target)
            removed = {inp.name: keep_pairs(inp, keep) for inp in sorted(target.glob("*.inp"))
                       if restraint_pairs(inp)}
            dropped = sorted(found - keep)
            print(f"{edge:16s} {system:8s} {len(found)} -> {len(keep)} restraints, dropped {dropped}; "
                  f"{len(removed)} .inp files edited")
    readme = args.dst / "README.md"
    readme.write_text(
        f"# {args.dst.name}\n\nCopy of `{args.src.name}` for edges {', '.join(args.edges)}, with the "
        f"ligand-pair distance restraints cut down from `{args.original}` to `{args.method}` "
        f"(make_restraint_variant.py). Everything else is unchanged.\n")


if __name__ == "__main__":
    main()
