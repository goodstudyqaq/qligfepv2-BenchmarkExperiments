"""    python check_poses.py LIGAND_DIR LEG_DIR     (LIGAND_DIR has <name>.sdf, LEG_DIR has FEP_*/inputfiles)

Edges where the hybrid has more changed heavy atoms than the best 2D match of the two ligands needs:
the two input poses then disagree somewhere (e.g. a substituent on opposite sides of a ring)."""
import sys
from pathlib import Path
from rdkit import Chem, RDLogger
from rdkit.Chem import rdFMCS
RDLogger.DisableLog("rdApp.*")
src, tmd = Path(sys.argv[1]), Path(sys.argv[2])
def sections(path):
    out, name = {}, None
    for line in path.read_text().splitlines():
        line = line.split("!")[0].strip()
        if line.startswith("["): name = line.strip("[]").lower(); out[name] = []
        elif line and name: out[name].append(line.split())
    return out
rows = []
for fep in sorted(tmd.glob("FEP_*/inputfiles/FEP1.fep")):
    cfg = __import__("json").load(open(fep.parent / "fep_config.json")); a, b = cfg["lig1"], cfg["lig2"]
    s = sections(fep)
    mass = {f[0]: float(f[-1]) for f in s["atom_types"]}
    types = {f[0]: f[1:3] for f in s["change_atoms"]}
    hyb = sum(1 for f in s["softcore"] for k in (0, 1) if types[f[0]][1 - k].upper() == "DUM" and mass[types[f[0]][k]] > 3.1)
    ma, mb = (Chem.RemoveHs(Chem.MolFromMolFile(str(src / f"{x}.sdf"))) for x in (a, b))
    r = rdFMCS.FindMCS([ma, mb], ringMatchesRingOnly=True, completeRingsOnly=True, timeout=20,
                       bondCompare=rdFMCS.BondCompare.CompareAny)
    need = ma.GetNumAtoms() + mb.GetNumAtoms() - 2 * r.numAtoms
    rows.append((hyb - need, fep.parts[-3], hyb, need))
for extra, name, hyb, need in sorted(rows, reverse=True):
    if extra > 0: print(f"{name:24s} changed heavy atoms in the hybrid {hyb:2d}, needed {need:2d}, extra {extra}")
print(sum(r[0] > 0 for r in rows), "of", len(rows), "edges")
