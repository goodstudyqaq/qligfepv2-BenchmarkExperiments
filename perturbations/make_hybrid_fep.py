"""Turn QligFEP dual-topology inputs into a merged (hybrid) topology, like ParmEd's tiMerge.

    python make_hybrid_fep.py SRC_INPUTFILES DST_INPUTFILES [--cutoff 0.6] [--qprep PATH]

QligFEP puts two whole ligands in the topology (LIG and LID). make_core_fep.py keeps both copies
and makes the second one an invisible carrier held by distance restraints. This script removes
the second copy instead: the atoms that only ligand 2 has are added to the LIG residue and bonded
to the real core, so nothing has to be restrained.

    atom            state 1                 state 2
    core            LIG type and charge     type and charge of the matching ligand-2 atom
    LIG only        LIG type and charge     dummy (soft-core)
    ligand 2 only   dummy                   ligand-2 type and charge (soft-core)

Bonded terms of the unique atoms are ordinary topology terms: full strength in both states, as
in AMBER. Angles and torsions that qprep generates across the two unique groups (ligand-1-only -
core - ligand-2-only) get zero force constants, and every ligand-1-only x ligand-2-only
nonbonded pair is excluded in both states.

Written to DST: the merged .lib, .prm and .pdb, qprep.inp, FEP1.fep and the md/eq input files
without the ligand pair restraints. With --qprep the topology is built too (dualtop.top,
top_p.pdb); otherwise run qprep on DST/qprep.inp yourself.

With --aces (needs --qprep) the unique groups are made flexible in the state where they are
dummies, as in AMBER's ACES (gti_add_sc = 25): every torsion with a unique atom on its central
bond, if that bond is between two heavy atoms and not in a ring, is taken out of the topology
terms and written to the FEP file as present in the state where the group is real and absent
where it is a dummy. Ring torsions, impropers, bonds and angles stay on in both states.

Bonded terms between core atoms take ligand 1's parameters in state 1 and ligand 2's in state 2,
as in AMBER, where each TI region carries its own parameters: every bond, angle, torsion and
improper of the core whose parameters differ is written to the change sections of the FEP file
([change_bonds], [change_angles], [change_torsions], [change_impropers]) and the engine takes the
topology copy out. Two exceptions, both printed:
  - a bond that SHAKE constrains keeps ligand 1's length in both states: the engine cannot redefine
    a constrained bond. --shake says which bonds are constrained in the run: bonds to hydrogen
    (default) or all solute bonds (HMR at 4 fs);
  - an improper that changes is written as a periodic torsion of each state (Q's FEP impropers are
    harmonic, the ligand ones periodic), so in REST windows it is scaled like the torsions.
"""
import argparse
from collections import deque
import re
import shutil
import subprocess
from itertools import product
from pathlib import Path

from make_core_fep import distances, element, graph, map_core, read_lib_bonds, rows, sections

BONDED = ("bonds", "angles", "torsions", "impropers")
N_TYPES = {"bonds": 2, "angles": 3, "torsions": 4, "impropers": 4}


def read_lib(path):
    """{residue: {"atoms": [(name, type, charge)], "impropers": [(a, b, c, d)]}} of a Q .lib file."""
    out, res, sec = {}, None, None
    for line in Path(path).read_text().splitlines():
        text = line.split("!")[0].strip()
        m = re.match(r"\{(\w+)\}", line.strip())
        if m:
            res = m.group(1)
            out[res] = {"atoms": [], "impropers": []}
        elif text.startswith("["):
            sec = text.strip("[] ").lower()
        elif res and text:
            f = text.split()
            if sec == "atoms":
                out[res]["atoms"].append((f[1], f[2], f[3]))
            elif sec == "impropers":
                out[res]["impropers"].append(tuple(f[:4]))
    return out


def prm_sections(path):
    """Ordered [name, lines] of a Q parameter file."""
    out = [["", []]]
    for line in Path(path).read_text().splitlines():
        m = re.match(r"\s*\[(\w+)\]", line)
        if m:
            out.append([m.group(1).lower(), [line]])
        else:
            out[-1][1].append(line)
    return out


def canonical(types, kind):
    """One key for a bonded type tuple and its reverse (impropers: centre atom second, rest sorted)."""
    types = tuple(types)
    if kind == "impropers":
        return (types[1],) + tuple(sorted((types[0], types[2], types[3])))
    return min(types, types[::-1])


def paths(g, n):
    """All simple bonded chains of n atoms, each once."""
    found = set()

    def walk(chain):
        if len(chain) == n:
            found.add(min(tuple(chain), tuple(chain[::-1])))
            return
        for nxt in g[chain[-1]]:
            if nxt not in chain:
                walk(chain + [nxt])

    for start in g:
        walk([start])
    return found


def largest_piece(names, g):
    """The largest connected set of `names` in the bond graph g."""
    pieces, left = [], set(names)
    while left:
        piece, todo = set(), [left.pop()]
        while todo:
            n = todo.pop()
            piece.add(n)
            for x in g[n]:
                if x in left:
                    left.remove(x)
                    todo.append(x)
        pieces.append(piece)
    return max(pieces, key=len) if pieces else set()


def rings_through(g, atom, largest=8):
    """Atoms of the smallest ring through `atom` and each pair of its neighbours (rings up to `largest`)."""
    found = set()
    neighbours = sorted(g[atom])
    for i, a in enumerate(neighbours):
        for b in neighbours[i + 1:]:
            before, todo = {a: None}, deque([a])          # shortest way from a to b that avoids `atom`
            while todo and b not in before:
                n = todo.popleft()
                for x in g[n]:
                    if x != atom and x not in before:
                        before[x] = n
                        todo.append(x)
            if b in before:
                ring, n = [atom], b
                while n is not None:
                    ring.append(n)
                    n = before[n]
                if len(ring) <= largest:
                    found.update(ring)
    return found


def crossing(g, shared):
    """Torsions i-j-k-l of one ligand that cross its unique atoms: j or k unique, i and l shared.

    This is the test of ParmEd's tiMerge ("Cannot have dihedral cross through softcore region"):
    it happens when the unique atoms cut a ring, and then the 1-4 pairs of the two end states are
    not defined consistently."""
    return [c for c in paths(g, 4)
            if (c[1] not in shared or c[2] not in shared) and c[0] in shared and c[3] in shared]


def amber_core(core, g_lig, g_lid):
    """The shared core under the rules of AMBER's tiMerge. core: LIG name -> LID name.

    1. The core is one connected piece. An atom that sits on its partner but hangs on atoms that
       differ (a hydrogen whose parent changes, a group past a moved chain) becomes unique.
    2. No torsion crosses the unique atoms (see crossing). tiMerge stops there and asks for a
       soft-core region that holds the whole ring; here the ring is made unique automatically.
    """
    core = dict(core)
    while True:
        keep = largest_piece(core, g_lig)
        loose = sorted(n for n in core if n not in keep)
        if loose:
            print(f"shared by position but not connected to the core, made unique: {loose}")
        core = {k: v for k, v in core.items() if k in keep}
        back = {v: k for k, v in core.items()}
        ring = set()                                  # LIG names of core atoms that must become unique
        for g, shared, to_lig in ((g_lig, set(core), lambda n: n), (g_lid, set(back), back.get)):
            for chain in crossing(g, shared):
                for middle in chain[1:3]:
                    if middle in shared:
                        continue
                    atoms = rings_through(g, middle)
                    if not atoms:
                        raise SystemExit(f"torsion {chain} crosses the unique atoms outside a ring: "
                                         "this mapping cannot be merged (tiMerge would stop as well)")
                    ring.update(to_lig(n) for n in atoms if n in shared)
        if not ring:
            if crossing(g_lig, set(core)) or crossing(g_lid, set(back)):
                raise SystemExit("a torsion still crosses the unique atoms: this mapping cannot be merged")
            return core
        print(f"ring cut by the unique atoms, whole ring made unique (tiMerge rule): {sorted(ring)}")
        core = {k: v for k, v in core.items() if k not in ring}


def topology_torsions(path):
    """The torsions of a Q topology: ([(i, j, k, l, code)], {code: (k, n, phase, paths)})."""
    lines = Path(path).read_text().splitlines()
    start = next(i for i, l in enumerate(lines) if "No. of torsions" in l)
    count = int(lines[start].split()[0])
    numbers, at = [], start + 1
    while len(numbers) < 5 * count:
        numbers += [int(x) for x in lines[at].split()]
        at += 1
    terms = [tuple(numbers[i:i + 5]) for i in range(0, 5 * count, 5)]
    if "No. of torsion codes" not in lines[at]:
        raise SystemExit(f"{path}: the torsion list is not followed by the torsion codes")
    codes = {}
    for line in lines[at + 1:at + 1 + int(lines[at].split()[0])]:
        f = line.split()
        codes[int(f[0])] = tuple(float(x) for x in f[1:5])
    return terms, codes


def in_ring(g, a, b):
    """True if the bond a-b is part of a ring: b can be reached from a without that bond."""
    seen, todo = {a}, [a]
    while todo:
        n = todo.pop()
        for x in g[n]:
            if (n, x) != (a, b) and x not in seen:
                if x == b:
                    return True
                seen.add(x)
                todo.append(x)
    return False


def aces_rows(top, name_of, g, set_a, set_b, types):
    """The [change_torsions] rows that switch off the torsions of the unique groups where they are
    dummies, and a summary (see the module text for the rule). New torsion types go into `types`.

    name_of: topology atom number -> atom name of the hybrid residue; g: its bond graph;
    set_a, set_b: the names of the atoms that only ligand 1 / only ligand 2 has.
    """
    terms, codes = topology_torsions(top)
    rows_out, bonds_a, bonds_b = [], set(), set()
    for i, j, k, l, code in terms:
        if not all(n in name_of for n in (i, j, k, l)):
            continue
        quad = [name_of[n] for n in (i, j, k, l)]
        has_a, has_b = any(n in set_a for n in quad), any(n in set_b for n in quad)
        if has_a == has_b:                                       # no unique atom, or a zeroed cross term
            continue
        unique = set_a if has_a else set_b
        b1, b2 = quad[1], quad[2]
        if (b1 not in unique and b2 not in unique) or element(b1) == "H" or element(b2) == "H" or in_ring(g, b1, b2):
            continue
        force, n, phase, paths = codes[code]
        if force == 0.0:
            continue
        key = (round(force / paths, 6), n, phase)                # Q torsions have no path divisor
        t = types.setdefault(key, len(types) + 1)
        rows_out.append(f"{i:<7d}{j:<7d}{k:<7d}{l:<7d}{t if has_a else 0:>4d}{0 if has_a else t:>4d}")
        (bonds_a if has_a else bonds_b).add(tuple(sorted((b1, b2))))
    summary = (f"ACES: {len(rows_out)} torsion terms follow lambda, about the bonds "
               f"{sorted('-'.join(b) for b in bonds_a)} (off in state 2) and "
               f"{sorted('-'.join(b) for b in bonds_b)} (off in state 1)")
    return rows_out, summary


def _numbers(values):
    return tuple(round(float(x), 4) for x in values)


def torsion_terms(lines):
    """Q .prm torsion lines [k, n, phase, paths] -> sorted [(k / paths, |n|, phase)] without zero terms
    (the FEP file has no path divisor; a negative n only says that more terms follow)."""
    out = set()
    for f in lines or []:
        k, n, phase, npaths = (float(x) for x in f[:4])
        if k != 0.0:
            out.add((round(k / npaths, 4), round(abs(n), 3), round(phase, 3)))
    return sorted(out)


def core_changes(core, back, g, type_a, type_b, have, libs, lid_bonds_all, index, shake):
    """The bonded terms between core atoms whose parameters differ between the two ligands.

    State 1 takes ligand 1's parameters and state 2 ligand 2's, through the change sections of the
    FEP file. Returns ({"bonds": [...], "angles": [...], "torsions": [...], "impropers": [...]}, notes)
    with topology atom numbers. A bond that SHAKE constrains (--shake) cannot be redefined in the
    engine, so it keeps ligand 1's parameters, and is listed in the notes. An improper whose
    parameters change becomes a periodic torsion of each state (Q's FEP impropers are harmonic only,
    the ligand ones periodic: k (1 + cos(2 phi - phi0)) is the torsion k, n = 2, phase phi0) and the
    topology improper is removed.
    """
    names = set(core)
    lid_bonds = {frozenset(back[x] for x in b) for b in lid_bonds_all if all(x in back for x in b)}
    lig_bonds = {frozenset(c) for c in paths(g, 2) if set(c) <= names}
    if lid_bonds != lig_bonds:
        raise SystemExit("the core atoms are not bonded the same way in both ligands: "
                         f"{sorted(map(sorted, lig_bonds ^ lid_bonds))}")
    out, notes = {k: [] for k in BONDED}, []

    def params(kind, types):
        return have[kind].get(canonical(types, kind))

    for kind, n in (("bonds", 2), ("angles", 3), ("torsions", 4)):
        for chain in sorted(c for c in paths(g, n) if set(c) <= names):
            p1, p2 = params(kind, [type_a[x] for x in chain]), params(kind, [type_b[core[x]] for x in chain])
            if kind == "torsions":
                t1, t2 = torsion_terms(p1), torsion_terms(p2)
                if t1 != t2:
                    out[kind].append((tuple(index[x] for x in chain), t1, t2))
                continue
            if p1 is None or p2 is None:
                raise SystemExit(f"no {kind[:-1]} parameters for the core atoms {chain}")
            t1, t2 = _numbers(p1[0][:2]), _numbers(p2[0][:2])
            if t1 == t2:
                continue
            if kind == "bonds" and (shake == "all" or "H" in (element(chain[0]), element(chain[1]))):
                notes.append(f"bond {'-'.join(chain)} is constrained: ligand 1's length {t1[1]} A is kept "
                             f"(ligand 2: {t2[1]} A)")
                continue
            out[kind].append((tuple(index[x] for x in chain), t1, t2))

    def improper_set(imps, rename):
        found = {}
        for imp in imps:
            atoms = tuple(rename(x) for x in imp)
            if all(a in names for a in atoms):
                found[(atoms[1], frozenset(atoms))] = atoms
        return found

    imp_a = improper_set(libs["LIG"]["impropers"], lambda x: x)
    imp_b = improper_set(libs["LID"]["impropers"], lambda x: back.get(x, ""))
    for key in sorted(set(imp_a) | set(imp_b), key=str):
        p = []
        for imps, types in ((imp_a, type_a), (imp_b, {n: type_b[core[n]] for n in core})):
            atoms = imps.get(key)
            value = params("impropers", [types[x] for x in atoms]) if atoms else None
            p.append(_numbers(value[0][:2]) if value else None)
        if p[0] == p[1]:
            continue
        a, b = imp_a.get(key), imp_b.get(key)
        terms1 = [(p[0][0], 2.0, p[0][1])] if a and p[0][0] != 0.0 else []
        terms2 = [(p[1][0], 2.0, p[1][1])] if b and p[1][0] != 0.0 else []
        if a:
            out["impropers"].append((tuple(index[x] for x in a), None, None))   # take it out of the topology
        if a and b and a != b:
            # the same improper with its atoms in another order: one torsion per state, each in the
            # order of its own ligand (the angle depends on the order)
            out["torsions"].append((tuple(index[x] for x in a), terms1, []))
            out["torsions"].append((tuple(index[x] for x in b), [], terms2))
        else:
            out["torsions"].append((tuple(index[x] for x in (a or b)), terms1, terms2))
        notes.append(f"improper {'-'.join(a or b)} changes: {p[0]} -> {p[1]} (written as torsions)")
    return out, notes


def bonded_sections(changes, torsion_types, extra_torsion_rows=()):
    """FEP file sections of the state-dependent bonded terms (core changes, then the ACES rows)."""
    out = []
    for kind, label in (("bonds", "bond"), ("angles", "angle")):
        rows_kind = changes[kind]
        if not rows_kind:
            continue
        types = {}
        lines = []
        for atoms, p1, p2 in rows_kind:
            t1, t2 = (types.setdefault(p, len(types) + 1) for p in (p1, p2))
            lines.append("".join(f"{a:<7d}" for a in atoms) + f"{t1:>4d}{t2:>4d}")
        form = "{:>12.3f}{:>10.4f}" if kind == "bonds" else "{:>12.3f}{:>10.3f}"
        out += [f"[{label}_types]"] + [f"{t:<5d}" + form.format(*p) for p, t in types.items()] + [""]
        out += [f"[change_{kind}]"] + lines + [""]
    rows_t = []
    for atoms, terms1, terms2 in changes["torsions"]:
        for state, terms in ((0, terms1), (1, terms2)):
            for term in terms:
                t = torsion_types.setdefault(term, len(torsion_types) + 1)
                codes = (t, 0) if state == 0 else (0, t)
                rows_t.append("".join(f"{a:<7d}" for a in atoms) + f"{codes[0]:>4d}{codes[1]:>4d}")
    rows_t += list(extra_torsion_rows)
    if rows_t:
        out += ["[torsion_types]"] + [f"{t:<5d}{k:>10.4f}{n:>8.3f}{phase:>10.3f}"
                                      for (k, n, phase), t in torsion_types.items()] + [""]
        out += ["[change_torsions]"] + rows_t + [""]
    if changes["impropers"]:
        out += ["[change_impropers]"] + ["".join(f"{a:<7d}" for a in atoms) + f"{0:>4d}{0:>4d}"
                                         for atoms, _, _ in changes["impropers"]] + [""]
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("src", type=Path, help="inputfiles folder made by QligFEP")
    p.add_argument("dst", type=Path)
    p.add_argument("--cutoff", type=float, default=0.6, help="largest distance of a core pair (A)")
    p.add_argument("--qprep", help="qprep executable; if given, the topology is built")
    p.add_argument("--shake", choices=("hydrogens", "all"), default="hydrogens",
                   help="the solute bonds SHAKE will constrain in the run: those keep ligand 1's bond "
                        "parameters (the engine cannot redefine a constrained bond); 'all' for HMR at 4 fs")
    p.add_argument("--aces", action="store_true",
                   help="switch off the torsions of the unique groups where they are dummies (needs --qprep)")
    args = p.parse_args()
    if args.aces and not args.qprep:
        raise SystemExit("--aces reads the torsions from the topology: give --qprep too")
    if args.dst.exists():
        raise SystemExit(f"{args.dst} exists already")

    # --- the two ligands -------------------------------------------------------------------
    libs, bonds, lib_file = {}, {}, {}
    for f in sorted(args.src.glob("*.lib")):
        for res, data in read_lib(f).items():
            libs[res], lib_file[res] = data, f
        bonds.update(read_lib_bonds(f))
    if "LIG" not in libs or "LID" not in libs:
        raise SystemExit("expected the residues LIG and LID in the .lib files")
    pdb_path = next(f for f in sorted(args.src.glob("*.pdb"))
                    if f.name not in ("top_p.pdb", "complexnotexcluded.pdb", "water.pdb")
                    and " LID " in f.read_text())
    pdb_lines = pdb_path.read_text().splitlines()
    xyz = {"LIG": {}, "LID": {}}
    for line in pdb_lines:
        if line.startswith(("ATOM", "HETATM")) and line[17:20] in xyz:
            xyz[line[17:20]][line[12:16].strip()] = (float(line[30:38]), float(line[38:46]), float(line[46:54]))
    lig = {n: (element(n), xyz["LIG"][n]) for n, _, _ in libs["LIG"]["atoms"]}
    lid = {n: (element(n), xyz["LID"][n]) for n, _, _ in libs["LID"]["atoms"]}
    g_lig, g_lid = graph(lig, bonds["LIG"]), graph(lid, bonds["LID"])
    core = map_core(lig, lid, g_lig, g_lid, args.cutoff)          # LIG name -> LID name
    core = amber_core(core, g_lig, g_lid)
    back = {v: k for k, v in core.items()}
    type_a = {n: t for n, t, _ in libs["LIG"]["atoms"]}
    type_b = {n: t for n, t, _ in libs["LID"]["atoms"]}
    q_a = {n: q for n, _, q in libs["LIG"]["atoms"]}
    q_b = {n: q for n, _, q in libs["LID"]["atoms"]}
    for types in (type_a, type_b):
        if len(set(types.values())) != len(types):
            raise SystemExit("this script needs one atom type per ligand atom (QligFEP ligand types)")

    only_a = [n for n, _, _ in libs["LIG"]["atoms"] if n not in core]
    only_b = [n for n, _, _ in libs["LID"]["atoms"] if n not in back]
    # ligand-2-only atoms get new names in the LIG residue
    new_name, taken = {}, set(lig)
    for n in only_b:
        i = 1
        while f"{element(n)}Y{i}" in taken:
            i += 1
        new_name[n] = f"{element(n)}Y{i}"
        taken.add(new_name[n])
    to_merged = {**back, **new_name}                              # LID name -> name in the merged residue
    merged_type = {**type_a, **{new_name[n]: type_b[n] for n in only_b}}
    type_map = {type_b[n]: type_a[back[n]] for n in back}         # ligand-2 core type -> LIG type
    types_only_b = {type_b[n] for n in only_b}

    merged_bonds = set(bonds["LIG"])
    for a, b in bonds["LID"]:
        if a in new_name or b in new_name:
            merged_bonds.add((to_merged[a], to_merged[b]))
    merged_impropers = list(libs["LIG"]["impropers"])
    for imp in libs["LID"]["impropers"]:
        if any(n in new_name for n in imp):
            merged_impropers.append(tuple(to_merged[n] for n in imp))
    names = [n for n, _, _ in libs["LIG"]["atoms"]] + [new_name[n] for n in only_b]
    g = graph(names, merged_bonds)
    set_a, set_b = set(only_a), set(new_name.values())

    # --- parameters ------------------------------------------------------------------------
    prm_path = next(iter(sorted(args.src.glob("*.prm"))))
    prm = prm_sections(prm_path)
    added, have, differ = {k: [] for k in BONDED}, {k: {} for k in BONDED}, []
    for name, lines in prm:
        if name not in BONDED:
            continue
        n = N_TYPES[name]
        for line in lines:
            f = line.split("!")[0].split()
            if len(f) > n and not line.lstrip().startswith(("[", "*")):
                have[name].setdefault(canonical(f[:n], name), []).append(f[n:])
    for name, lines in prm:
        if name not in BONDED:
            continue
        n = N_TYPES[name]
        for line in lines:
            f = line.split("!")[0].split()
            if len(f) <= n or line.lstrip().startswith(("[", "*")):
                continue
            types = f[:n]
            if not all(t in type_map or t in types_only_b for t in types):
                continue
            mapped = [type_map.get(t, t) for t in types]
            if any(t in types_only_b for t in types):             # a term of a ligand-2-only atom
                added[name].append("".join(f"{t:<10s}" for t in mapped) + "  " + "  ".join(f[n:]))
            else:                                                 # core term: same in both ligands?
                key = canonical(mapped, name)
                if key in have[name] and f[n:] not in have[name][key]:
                    differ.append((name, mapped, have[name][key], f[n:]))
    zero = {"angles": "0.0  120.0", "torsions": "0.000  1.000  0.000  1"}
    for kind, n in (("angles", 3), ("torsions", 4)):
        seen = set()
        for chain in paths(g, n):
            if set_a & set(chain) and set_b & set(chain):
                key = canonical([merged_type[x] for x in chain], kind)
                if key not in seen:
                    seen.add(key)
                    added[kind].append("".join(f"{t:<10s}" for t in key) + "  " + zero[kind])
    cross_impropers = [i for i in merged_impropers if set_a & set(i) and set_b & set(i)]
    if cross_impropers:
        raise SystemExit(f"improper across both unique groups: {cross_impropers}")

    # --- write -----------------------------------------------------------------------------
    args.dst.mkdir(parents=True)
    out = []
    for name, lines in prm:
        out += lines
        if name in BONDED and added[name]:
            while out and not out[-1].strip():
                out.pop()
            out += ["", "! Hybrid topology: ligand-2-only atoms on the LIG core, and zero cross terms"]
            out += added[name] + [""]
    (args.dst / prm_path.name).write_text("\n".join(out) + "\n")

    lib = [f"{{LIG}}    ! hybrid of LIG and LID: {len(names)} atoms", "", "[info]", " SYBYLtype RESIDUE", "", "[atoms]"]
    for i, n in enumerate(names, 1):
        charge = q_a.get(n, "0.000")
        lib.append(f"{i:4d}   {n:<9s} {merged_type[n]:<10s} {charge:>10s}")
    lib += ["", "[bonds]"] + [f"{a:<9s} {b}" for a, b in sorted(merged_bonds)]
    lib += ["", "[impropers]"] + ["".join(f"{n:<10s}" for n in imp) for imp in merged_impropers] + [""]
    (args.dst / "hybrid.lib").write_text("\n".join(lib) + "\n")

    pdb_out, lid_line, serial = [], {}, 0
    for line in pdb_lines:
        if line.startswith(("ATOM", "HETATM")) and line[17:20] == "LID":
            lid_line[line[12:16].strip()] = line
    last_lig = max(i for i, l in enumerate(pdb_lines) if l.startswith(("ATOM", "HETATM")) and l[17:20] == "LIG")
    lig_res = pdb_lines[last_lig][20:26]
    for i, line in enumerate(pdb_lines):
        if line.startswith(("ATOM", "HETATM")):
            if line[17:20] == "LID":
                continue
            serial += 1
            pdb_out.append(f"{line[:6]}{serial:5d}{line[11:]}")
            if i == last_lig:
                for n in only_b:
                    src = lid_line[n]
                    serial += 1
                    name = new_name[n] if len(new_name[n]) == 4 else f" {new_name[n]:<3s}"
                    pdb_out.append(f"HETATM{serial:5d} {name} LIG{lig_res}{src[26:]}")
        else:
            pdb_out.append(line)
    (args.dst / pdb_path.name).write_text("\n".join(pdb_out) + "\n")

    qprep = []
    for line in (args.src / "qprep.inp").read_text().splitlines():
        f = line.split()
        if f[:1] == ["rl"] and Path(f[1]).name == lib_file["LID"].name:
            continue
        if f[:1] == ["rl"] and Path(f[1]).name == lib_file["LIG"].name:
            line = "rl hybrid.lib"
        qprep.append(line)
    (args.dst / "qprep.inp").write_text("\n".join(qprep) + "\n")
    for f in args.src.glob("*.pdb"):
        if f.name == "water.pdb":
            shutil.copy(f, args.dst)

    for f in sorted(args.src.glob("*.inp")):
        if f.name in ("qprep.inp", "qfep.inp"):
            shutil.copy(f, args.dst) if f.name == "qfep.inp" else None
            continue
        text, keep, inside, sequence = f.read_text().splitlines(), [], False, False
        for line in text:
            if line.strip().startswith("["):
                inside = line.strip().lower() == "[distance_restraints]"
                sequence = line.strip().lower() == "[sequence_restraints]"
            elif inside and line.strip():
                continue                                          # the LIG-LID pair restraints
            elif sequence and line.strip():
                # A restraint over LIG + LID (the centre of the ligands, water leg) now covers the
                # hybrid ligand, which has fewer atoms; left as it was it would take in solvent.
                r = line.split()
                if r[0].isdigit() and r[1].isdigit() and int(r[1]) - int(r[0]) + 1 == len(lig) + len(lid):
                    line = line.replace(r[1], str(int(r[0]) + len(names) - 1), 1)
            keep.append(line)
        (args.dst / f.name).write_text("\n".join(keep) + "\n")

    # --- FEP file --------------------------------------------------------------------------
    fep = sections(args.src / "FEP1.fep")
    sec = {name.lower(): lines for name, lines in fep}
    old_atoms = [int(r[1]) for r in rows(sec["atoms"])]
    first = min(old_atoms)                                        # topology number of the first LIG atom
    if sorted(old_atoms) != list(range(first, first + len(lig) + len(lid))):
        raise SystemExit("the Q atoms of the FEP file are not LIG followed by LID")
    dum = "DUM"
    out = []
    for name, lines in fep:
        if name == "":
            out += lines
        elif name.lower() == "fep":
            out += [f"[{name}]"] + lines
    out.append("[atoms]")
    out += [f"{i:<5d}{first + i - 1}" for i in range(1, len(names) + 1)] + [""]
    out.append("[change_charges]")
    charge, types, soft = {}, {}, {}
    for i, n in enumerate(names, 1):
        if n in core:
            charge[i], types[i], soft[i] = (q_a[n], q_b[core[n]]), (type_a[n], type_b[core[n]]), ("0", "0")
        elif n in set_a:
            charge[i], types[i], soft[i] = (q_a[n], "0.000"), (type_a[n], dum), ("1", "0")
        else:
            b = next(k for k, v in new_name.items() if v == n)
            charge[i], types[i], soft[i] = ("0.000", q_b[b]), (dum, type_b[b]), ("0", "1")
    out += [f"{i:<6d}{charge[i][0]:>10s}{charge[i][1]:>10s}" for i in charge] + [""]
    out += ["[atom_types]"] + [l for l in sec["atom_types"] if l.strip()] + [""]
    out += ["[softcore]"] + [f"{i:<6d}{soft[i][0]:>6s}{soft[i][1]:>6s}" for i in soft] + [""]
    out += ["[change_atoms]"] + [f"{i:<6d}{types[i][0]:>10s}{types[i][1]:>10s}" for i in types] + [""]
    index = {n: first + i for i, n in enumerate(names)}
    pairs = sorted((index[a], index[b]) for a, b in product(set_a, set_b))
    if pairs:
        out += ["[excluded_pairs]"] + [f"{a} {b} 1 1" for a, b in pairs] + [""]
    changes, notes = core_changes(core, back, g, type_a, type_b, have, libs, bonds["LID"], index, args.shake)

    sums = [sum(float(charge[i][s]) for i in charge) for s in (0, 1)]
    print(f"{args.dst}: core {len(core)} atoms; LIG only {only_a}; ligand 2 only "
          f"{[f'{n}->{new_name[n]}' for n in only_b]}; {len(pairs)} excluded pairs; "
          f"charge {sums[0]:+.3f} -> {sums[1]:+.3f}")
    print("parameters added: " + ", ".join(f"{len(added[k])} {k}" for k in BONDED))
    print("core terms that change from ligand 1's to ligand 2's parameters: "
          + ", ".join(f"{len(changes[k])} {k}" for k in BONDED) + f" ({len(differ)} differing type entries)")
    for note in notes:
        print("  " + note)

    aces, torsion_types = [], {}
    if args.qprep:
        with open(args.dst / "qprep.inp") as inp, open(args.dst / "qprep.out", "w") as log:
            subprocess.run([args.qprep], stdin=inp, stdout=log, stderr=subprocess.STDOUT, cwd=args.dst, check=False)
        text = (args.dst / "qprep.out").read_text()
        bad = [l for l in text.splitlines() if "ERROR" in l or "Missing" in l or "missing" in l]
        print("qprep: " + ("topology written" if (args.dst / "dualtop.top").exists() else "NO topology"))
        errors = [line.strip() for line in text.splitlines() if "ERROR" in line]
        if errors or not (args.dst / "dualtop.top").exists():
            raise SystemExit(f"qprep reported {len(errors)} errors (see {args.dst / 'qprep.out'}), first: "
                             + (errors[0] if errors else "no topology file"))
        for l in bad[:15]:
            print("  " + l.strip())
        if args.aces:
            gd = {n: set() for n in names}
            for x, y in merged_bonds:
                gd[x].add(y)
                gd[y].add(x)
            # the core rows take their torsion types first, so ACES continues the numbering
            bonded_sections(changes, torsion_types)
            aces, summary = aces_rows(args.dst / "dualtop.top", {v: k for k, v in index.items()}, gd,
                                      set(set_a), {new_name[n] for n in only_b}, torsion_types)
            print(summary)
    out += bonded_sections(changes, torsion_types, aces)
    (args.dst / "FEP1.fep").write_text("\n".join(out) + "\n")

if __name__ == "__main__":
    main()
