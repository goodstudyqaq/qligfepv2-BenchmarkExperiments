"""Flip the fluorophenyl ring of a ligand pose by 180 degrees about its N...C(para) axis (sdf and pdb).

    python flip_ring.py NAME        rewrites NAME.sdf and NAME.pdb in place; then rebuild the edge.
"""
import sys, numpy as np
from rdkit import Chem
name = sys.argv[1]
m = Chem.MolFromMolFile(name + ".sdf", removeHs=False); conf = m.GetConformer()
f = [a for a in m.GetAtoms() if a.GetSymbol() == "F"][0]
ring = next(r for r in m.GetRingInfo().AtomRings() if f.GetNeighbors()[0].GetIdx() in r)
ext = {i: [n.GetIdx() for n in m.GetAtomWithIdx(i).GetNeighbors() if n.GetIdx() not in ring] for i in ring}
ipso = next(i for i in ring if any(m.GetAtomWithIdx(j).GetSymbol() == "N" for j in ext[i]))
para = next(i for i in ring if m.GetBondBetweenAtoms(i, ipso) is None and i != ipso and
            all(m.GetBondBetweenAtoms(i, n.GetIdx()) is None for n in m.GetAtomWithIdx(ipso).GetNeighbors()))
move = [i for i in ring if i not in (ipso, para)]
move += [j for i in list(move) for j in ext[i]]
X = np.array(conf.GetPositions()); o = X[ipso]; u = X[para] - o; u /= np.linalg.norm(u)
for i in move:
    v = X[i] - o
    X[i] = o + 2 * u * (v @ u) - v                     # rotation by 180 degrees about the axis
    conf.SetAtomPosition(i, X[i].tolist())
print("moved", sorted(a + 1 for a in move), "about", ipso + 1, para + 1, "F now at", np.round(X[f.GetIdx()], 2))
Chem.MolToMolFile(m, name + ".sdf")
lines = open(name + ".pdb").read().splitlines(); k = 0; out = []
for l in lines:
    if l.startswith(("ATOM", "HETATM")):
        l = l[:30] + "%8.3f%8.3f%8.3f" % tuple(X[k]) + l[54:]; k += 1
    out.append(l)
assert k == len(X)
open(name + ".pdb", "w").write("\n".join(out) + "\n")
