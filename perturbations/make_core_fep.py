"""Turn a QligFEP dual-topology FEP file into a shared-core (hybrid) one.

    python make_core_fep.py SRC_INPUTFILES DST_INPUTFILES [--cutoff 0.6]

QligFEP swaps the whole ligand: every atom of the first copy (LIG) vanishes and every atom of
the second copy (LID) appears, even the atoms both ligands share. For an edge that only changes
one substituent this decouples and recouples some 25 shared heavy atoms, which costs 40-140
kcal/mol per leg and lets the pocket rearrange while the ligand is half gone.

This script keeps the shared atoms coupled. Atoms of LIG and LID that sit on top of each other
(same element, closer than --cutoff A, and bonded the same way in both ligands) are the core:

    atom            state 1                 state 2
    LIG core        LIG type and charge     type and charge of the matching LID atom
    LIG only        LIG type and charge     dummy (soft-core as before)
    LID core        dummy                   dummy (carried along by the restraints)
    LID only        dummy                   LID type and charge (soft-core as before)

The LID-only atoms are bonded to LID core dummies, which the distance restraints of the md files
keep on top of the LIG core. Their nonbonded pairs with the LIG core are what they would be
inside ligand 2: excluded up to three bonds apart in ligand 2, full beyond. (1-4 pairs are
excluded rather than scaled; this intramolecular term is nearly the same in water and protein.)

Topology, coordinates and md files are copied unchanged; only FEP1.fep is rewritten.

--stage 1/2/3 splits the change into three separate FEP runs whose dG add up (0 = one run):

    stage 1  decharge   charges of the LIG-only atoms go to zero; each one's charge moves onto
                        the nearest (by bonds) core atom, so the ligand keeps its net charge
    stage 2  vdW        LIG-only atoms vanish, LID-only atoms appear (soft-core), core types A->B;
                        unique atoms carry no charge
    stage 3  recharge   core charges -> B, LID-only charges come on

Stages 1 and 3 change only charges (linear in lambda, no soft-core); stage 2 changes only
Lennard-Jones terms. When charges and types change on one lambda path, as in stage 0, each window
has to cover both, which for edges with large charge changes gives poor replica exchange.
"""
import argparse
import math
import re
import shutil
from collections import deque
from pathlib import Path


def sections(path):
    """Ordered (name, lines) of a Q FEP file; the lines before the first section are under ''."""
    out = [("", [])]
    for line in Path(path).read_text().splitlines():
        m = re.match(r"\s*\[(\w+)\]", line)
        if m:
            out.append((m.group(1), []))
        else:
            out[-1][1].append(line)
    return out


def rows(lines):
    return [line.split("!")[0].split() for line in lines if line.split("!")[0].strip()]


def element(name):
    name = re.sub(r"[^A-Za-z]", "", name).upper()
    return name[:2] if name[:2] in ("CL", "BR") else name[:1]


def read_pdb(path, residues=("LIG", "LID")):
    atoms = {}
    for line in Path(path).read_text().splitlines():
        if line.startswith(("ATOM", "HETATM")) and line[17:20] in residues:
            xyz = (float(line[30:38]), float(line[38:46]), float(line[46:54]))
            atoms[int(line[6:11])] = (line[17:20], line[12:16].strip(), xyz)
    return atoms


def read_lib_bonds(path):
    """{residue name: set of (name, name)} from a Q .lib file."""
    bonds, res, inside = {}, None, False
    for line in Path(path).read_text().splitlines():
        line = line.split("!")[0].split("#")[0].rstrip()
        m = re.match(r"\s*\{(\w+)\}", line)
        if m:
            res = m.group(1)
            bonds[res] = set()
            continue
        if line.strip().startswith("["):
            inside = line.strip().lower() == "[bonds]"
        elif inside and res and line.strip():
            a, b = line.split()[:2]
            bonds[res].add((a, b))
    return bonds


def graph(names, bond_pairs):
    g = {n: set() for n in names}
    for a, b in bond_pairs:
        if a in g and b in g:
            g[a].add(b)
            g[b].add(a)
    return g


def distances(g, start):
    d, todo = {start: 0}, deque([start])
    while todo:
        u = todo.popleft()
        for v in g[u]:
            if v not in d:
                d[v] = d[u] + 1
                todo.append(v)
    return d


def map_core(lig, lid, g_lig, g_lid, cutoff):
    """{LIG name: LID name} for atoms on top of each other, then pruned to a consistently bonded core."""
    lid_left = dict(lid)
    pairs = {}
    for name, (el, xyz) in sorted(lig.items(), key=lambda kv: kv[1][0] == "H"):   # heavy atoms first
        best = min(((math.dist(xyz, x), n) for n, (e, x) in lid_left.items() if e == el), default=None)
        if best and best[0] < cutoff:
            pairs[name] = best[1]
            del lid_left[best[1]]
    changed = True
    while changed:                       # drop atoms whose bonds inside the core differ between the ligands
        changed = False
        back = {v: k for k, v in pairs.items()}
        for a, b in list(pairs.items()):
            nb_lig = {pairs[x] for x in g_lig[a] if x in pairs}
            nb_lid = {x for x in g_lid[b] if x in back}
            if nb_lig != nb_lid:
                del pairs[a]
                changed = True
                break
    return pairs


def stage(n, lig_q, lid_q, partner, lid_core, charge, typ, anchor):
    """Charges, types and soft-core flags of stage n (1 decharge, 2 vdW, 3 recharge).

    anchor maps each LIG-only atom to the LIG core atom that holds its charge in between."""
    c, t, f = {}, {}, {}
    zero = "0.000"
    held = {}
    for k, a in anchor.items():
        held[a] = held.get(a, 0.0) + float(charge[k][0])
    for q in lig_q + lid_q:
        (qa, qb), (ta, tb) = charge[q], typ[q]
        if q in held:
            qm = f"{float(qa) + held[q]:.3f}"
        else:
            qm = qa
        if q in lid_core:                                  # dummy carrier in every stage
            c[q], t[q], f[q] = (zero, zero), ("DUM", "DUM"), ("0", "0")
        elif q in partner:                                 # LIG core
            c[q] = {1: (qa, qm), 2: (qm, qm), 3: (qm, qb)}[n]
            t[q] = {1: (ta, ta), 2: (ta, tb), 3: (tb, tb)}[n]
            f[q] = ("0", "0")
        elif q in lig_q:                                   # LIG only: qA -> 0, then vanishes
            c[q] = {1: (qa, zero), 2: (zero, zero), 3: (zero, zero)}[n]
            t[q] = {1: (ta, ta), 2: (ta, tb), 3: (tb, tb)}[n]
            f[q] = ("1", "0") if n == 2 else ("0", "0")
        else:                                              # LID only: appears, then 0 -> qB
            c[q] = {1: (zero, zero), 2: (zero, zero), 3: (zero, qb)}[n]
            t[q] = {1: (ta, ta), 2: (ta, tb), 3: (tb, tb)}[n]
            f[q] = ("0", "1") if n == 2 else ("0", "0")
    return c, t, f


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("src", type=Path, help="inputfiles folder made by QligFEP")
    p.add_argument("dst", type=Path)
    p.add_argument("--cutoff", type=float, default=0.6, help="largest LIG-LID distance of a core pair (A)")
    p.add_argument("--fep", default="FEP1.fep")
    p.add_argument("--stage", type=int, default=0, choices=(0, 1, 2, 3),
                   help="0: one run (default); 1 decharge, 2 vdW, 3 recharge")
    args = p.parse_args()

    fep = sections(args.src / args.fep)
    sec = {name.lower(): lines for name, lines in fep}
    q_top = {int(r[0]): int(r[1]) for r in rows(sec["atoms"])}
    charges = {int(r[0]): (r[1], r[2]) for r in rows(sec["change_charges"])}
    types = {int(r[0]): (r[1], r[2]) for r in rows(sec["change_atoms"])}
    soft = {int(r[0]): (r[1], r[2]) for r in rows(sec.get("softcore", []))}

    pdb_name = "top_p.pdb" if (args.src / "top_p.pdb").exists() else None
    if pdb_name is None:
        raise SystemExit(f"{args.src} has no top_p.pdb")
    atoms = read_pdb(args.src / pdb_name)
    bonds = {}
    for lib in args.src.glob("*.lib"):
        bonds.update(read_lib_bonds(lib))

    lig_q = [q for q in q_top if types[q][1] == "DUM" and types[q][0] != "DUM"]
    lid_q = [q for q in q_top if types[q][0] == "DUM" and types[q][1] != "DUM"]
    if len(lig_q) + len(lid_q) != len(q_top):
        raise SystemExit("this FEP file is not a plain dual-topology swap (some Q atoms are neither)")
    name_of = {q: atoms[q_top[q]][1] for q in q_top}
    res_of = {q: atoms[q_top[q]][0] for q in q_top}
    rlig, rlid = res_of[lig_q[0]], res_of[lid_q[0]]
    lig = {name_of[q]: (element(name_of[q]), atoms[q_top[q]][2]) for q in lig_q}
    lid = {name_of[q]: (element(name_of[q]), atoms[q_top[q]][2]) for q in lid_q}
    g_lig, g_lid = graph(lig, bonds[rlig]), graph(lid, bonds[rlid])
    core = map_core(lig, lid, g_lig, g_lid, args.cutoff)

    q_of = {(res_of[q], name_of[q]): q for q in q_top}
    partner = {q_of[(rlig, a)]: q_of[(rlid, b)] for a, b in core.items()}
    lid_core = set(partner.values())

    new_charge, new_type, new_soft = {}, {}, {}
    for q in lig_q:
        if q in partner:
            j = partner[q]
            new_charge[q] = (charges[q][0], charges[j][1])
            new_type[q] = (types[q][0], types[j][1])
            new_soft[q] = ("0", "0")
        else:
            new_charge[q] = charges[q]
            new_type[q] = types[q]
            new_soft[q] = soft.get(q, ("1", "0"))
    for q in lid_q:
        if q in lid_core:
            new_charge[q] = ("0.000", "0.000")
            new_type[q] = ("DUM", "DUM")
            new_soft[q] = ("0", "0")
        else:
            new_charge[q] = charges[q]
            new_type[q] = types[q]
            new_soft[q] = soft.get(q, ("0", "1"))

    if args.stage:
        q_lig = {name_of[q]: q for q in lig_q}
        anchor = {}
        for q in lig_q:
            if q not in partner:
                d = distances(g_lig, name_of[q])
                near = min((d[n], n) for n in core if n in d)[1]
                anchor[q] = q_lig[near]
        new_charge, new_type, new_soft = stage(args.stage, lig_q, lid_q, partner, lid_core,
                                               new_charge, new_type, anchor)

    # LIG core x LID-only pairs that are bonded (up to 1-4) inside ligand 2: excluded in both states.
    back = {v: k for k, v in partner.items()}
    excluded = []
    for k in lid_q:
        if k in lid_core:
            continue
        d = distances(g_lid, name_of[k])
        for j in lid_core:
            if d.get(name_of[j], 99) <= 3:
                excluded.append((q_top[back[j]], q_top[k]))

    out = []
    for name, lines in fep:
        if name.lower() in ("change_charges", "change_atoms", "softcore", "excluded_pairs"):
            continue
        if name:
            out.append(f"[{name}]")
        out.extend(lines)
        if name.lower() == "atoms":
            out.append("[change_charges]")
            out += [f"{q:<6d}{new_charge[q][0]:>10s}{new_charge[q][1]:>10s}" for q in sorted(q_top)]
            out.append("")
    out.append("[softcore]")
    out += [f"{q:<6d}{new_soft[q][0]:>6s}{new_soft[q][1]:>6s}" for q in sorted(q_top)]
    out.append("")
    out.append("[change_atoms]")
    out += [f"{q:<6d}{new_type[q][0]:>10s}{new_type[q][1]:>10s}" for q in sorted(q_top)]
    out.append("")
    if excluded:
        out.append("[excluded_pairs]")
        out += [f"{a} {b} 1 1" for a, b in sorted(excluded)]
        out.append("")

    if args.dst.resolve() != args.src.resolve():
        if args.dst.exists():
            raise SystemExit(f"{args.dst} exists already")
        shutil.copytree(args.src, args.dst)
    (args.dst / args.fep).write_text("\n".join(out) + "\n")

    sums = [sum(float(new_charge[q][s]) for q in q_top) for s in (0, 1)]
    only_lig = sorted(set(lig) - set(core))
    only_lid = sorted(set(lid) - set(core.values()))
    print(f"{args.dst}: core {len(core)} atoms; {rlig} only {only_lig}; {rlid} only {only_lid}; "
          f"{len(excluded)} excluded pairs; charge {sums[0]:+.3f} -> {sums[1]:+.3f}")


if __name__ == "__main__":
    main()
