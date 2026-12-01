# CDK2 edges 32→1h1s and 29→1h1s: diagnosis and shared-core FEP

Started 2026-11-27. All free energies in kcal/mol; ddG = protein leg − water leg.
1h1r→1h1q was dropped from this study (its error is most likely the force field, see
`cdk2_investigation.md` §2 and §6).

## 1. Starting point

| Edge | Exp | PMX | QGPU fixed (101 win, 10 reps) | Fortran Q | Snellius HREX `rest_refine` (3 reps) |
|---|---|---|---|---|---|
| 32→1h1s | −1.50 | −0.70 | −3.63 ± 0.60 | −3.79 ± 0.46 | +0.43 ± 0.82 |
| 29→1h1s | −1.36 | −1.69 | −0.43 ± 0.33 | −0.96 ± 0.46 | +0.69 ± 1.12 |
| 30→32 | +0.06 | −0.69 | +3.43 ± 0.55 | +2.71 ± 0.52 | +0.19 ± 0.11 |
| 1oiy→31 | +0.25 | +0.80 | +2.66 ± 0.46 | +3.22 ± 0.50 | +0.80 ± 0.65 |
| 1h1r→1h1q | −0.51 | −0.20 | −2.64 ± 0.29 | −2.43 ± 0.36 | −2.72 ± 0.29 |

Sources: fixed/Fortran from `result2/normal_fep/cdk2_extracted/ddg_analysis/experiment_vs_qgpu_fortran_ddgbar.csv`;
HREX from Snellius `/scratch-shared/sguo/fep_hrex/cdk2_gapsys_element_p/<edge>/rest_refine`
(Gapsys soft-core, element_p restraints, 16 λ windows + REST2 0.8/0.64 branches, 1 ns/window).
The "replica exchange" errors in the user's PMX table (0.79 / 1.66 / 1.67 / 3.04 / 1.26) come
from a different run than this one.

## 2. Why the two 1h1s edges are bad

**Both are one-substituent changes, but QligFEP swaps the whole ligand.**

| Edge | What changes | Shared atoms | Per-leg dG (HREX) |
|---|---|---|---|
| 32→1h1s | OCH3 → H on the aniline ring | 49 of 54 | about +40 |
| 29→1h1s | SO2N(CH3)2 → SO2NH2 | 48 of 56 | about −90 |

In the QligFEP dual topology every atom of ligand A becomes a dummy and every atom of ligand B
appears, including the ~28 heavy atoms both share. So each leg decouples and recouples a whole
drug-sized molecule to compute the effect of one methoxy group. Consequences seen in the data:

- **Protein-leg noise.** HREX protein replicates of 32→1h1s span 39.6–42.4 (water 40.3–40.7);
  29→1h1s span −91.3 to −87.6 (water −90.2 to −89.6). The fixed-schedule protein legs are
  just as noisy (32→1h1s: 35.8–42.0 over 10 replicates).
- **Drift.** Two of three 32→1h1s protein replicates drift 3–4 kcal/mol over the whole 1 ns
  production and never plateau; first/second halves differ by up to 4.4.
- **Where.** Nearly all the spread between replicates is in λ 0–0.3, where the ligand is mostly
  decoupled (7–9 kcal/mol per window step, swap acceptance 0.08–0.15). With the ligand half gone
  the pocket (waters, side chains) rearranges, and that is slow.
- **No exchange.** 0 round trips in every 1h1s replicate, so the replica exchange did not help.
- The λ 0.3–1 part agrees between replicates (2.2 / ~2.4 / 2.2); λ 0–0.3 does not
  (37.4 / ~38.3 / 40.2). Note: the REST2 rows of `result.txt` (e.g. −72.9, +89.3) are not part of
  dG; dG is the sum of the λ-path rows only.

The water leg has the same large dG but converges, because water relaxes fast. The protein
leg cannot, and the error lands in ddG.

## 3. Fix: shared-core (hybrid) FEP — `perturbations/make_core_fep.py`

A general rewrite of a QligFEP `FEP1.fep`; topology, coordinates and md files stay the same.
Atoms of the two copies that overlap (same element, < 0.6 Å, bonded the same way) form the core:

| Atom | State 1 | State 2 |
|---|---|---|
| LIG core | LIG type/charge | type/charge of the matching LID atom |
| LIG only | LIG | dummy (Gapsys soft-core) |
| LID core | dummy | dummy (carried by the restraints) |
| LID only | dummy | LID (Gapsys soft-core) |

LID-only atoms are bonded to LID core dummies, which the existing distance restraints hold on
the LIG core. Their pairs with the LIG core that are ≤ 3 bonds apart in ligand B go into
`[excluded_pairs]` (QGPU supports it per state); pairs further apart interact normally. Only the
differing atoms are decoupled now: 5 atoms for 32→1h1s, 8 for 29→1h1s, which is what PMX's
single topology does too.

    python perturbations/make_core_fep.py <dataset>/2.protein/FEP_X_Y/inputfiles <new>/2.protein/FEP_X_Y/inputfiles

Known approximation: 1-4 pairs between core and B-only atoms are excluded instead of scaled.
This is an intramolecular term that is nearly identical in both legs.

## 4. Tests (1 replicate, Hábrók)

Dataset `cdk2_gapsys_core` (= `cdk2_gapsys_element_p` + `make_core_fep.py`), same HREX settings
as `rest_refine`. Jobs 34969545–34969548, submitted 2026-11-27.

| Edge | Leg | dG | halves | acceptance mean / min | round trips | where |
|---|---|---|---|---|---|---|
| 32→1h1s | water | 13.02 | 13.16 / 12.89 | 0.57 / 0.16 | 8 | Hábrók 34969545 |
| 32→1h1s | protein | 8.21 | 8.34 / 8.02 | 0.53 / 0.18 | 2 | Snellius 29758946 |
| 29→1h1s | water | −54.96 | −54.78 / −55.15 | 0.23 / 0.02 | 0 | Snellius 29758947 |
| 29→1h1s | protein | −56.97 | −57.01 / −56.93 | 0.23 / 0.04 | 0 | Snellius 29758948 |

| Edge | ddG shared core (1 rep) | Exp | PMX | old HREX (3 reps) | fixed QGPU (10 reps) |
|---|---|---|---|---|---|
| 32→1h1s | −4.82 | −1.50 | −0.70 | +0.43 ± 0.82 | −3.63 ± 0.60 |
| 29→1h1s | −2.00 | −1.36 | −1.69 | +0.69 ± 1.12 | −0.43 ± 0.33 |

Observations:

- **Convergence is fixed.** Half-vs-half agrees within 0.4 in every leg (was up to 4.4); the
  32→1h1s acceptance went from 0.19 to 0.53–0.57 and round trips from 0 to 2–8.
- **29→1h1s** (error 0.64) is now near PMX (0.33).
- **32→1h1s is converged but biased** (−4.82, error 3.3). It agrees with the fixed-schedule
  dual topology (−3.63) and Fortran (−3.79), so this looks systematic, not a sampling problem.
  Checked and ruled out:
  - bonded parameters of the core: all 52 bonds, 92 angles, 136 torsions, 13 impropers of the
    core are identical in 32 and 1h1s, so keeping ligand A's bonded terms costs nothing here;
  - methoxy orientation: points away from the sulfonamide in ~100% of frames in both legs.
- 3.7 of the 4.8 kcal/mol protein–water difference arises at λ 0.33–1 (methoxy nearly gone,
  H44 switching on).
- In the input pose the methoxy O of 32 is 3.0 Å from Asp86 OD2 (Lys89 NZ H-bonds the
  sulfonamide O). An O···O(−) contact destabilises 32 in the protein, the direction of the error.
- The LID carrier copy sits 0.7–0.85 Å (mean over core heavy atoms) from the real LIG core
  because the 0.5 kcal/mol/Å² restraints are weak, so the appearing H44 of 1h1s is misplaced.

Next test (Snellius 29760466/7): `cdk2_gapsys_core_k10` = restraint force 10 instead of 0.5,
saving Asp86 CG/OD1/OD2, Lys89 NZ and Gln131 O, to separate these two effects.

### Stiffer carrier restraints (`cdk2_gapsys_core_k10`, force 10)

32→1h1s, 1 rep (Snellius 29760466/7): water 12.56 (12.77 / 12.33), protein 7.70 (6.89 / 8.48),
**ddG −4.86** — same as with force 0.5 (−4.82). The carrier offset dropped from ~0.75 to 0.23 Å.
So the carrier is not the cause. Saved binding-site distances (mean per window, protein leg):

| λ (0 = 32, 1 = 1h1s) | Lys89 NZ–Asp86 OD | Lys89 NZ–sulfonyl O | Asp86 OD–sulfonamide N | Asp86 OD–methoxy O site |
|---|---|---|---|---|
| 0.00 | 7.19 | 6.03 | 4.00 | 3.69 |
| 0.30 | 6.99 | 5.78 | 3.16 | 3.25 |
| 0.49 | 7.05 | 5.95 | 2.82 | 3.04 |
| 1.00 | 6.54 | 5.63 | 2.81 | 2.18 |

With our protein, Lys89 never touches Asp86 or the ligand. The free Asp86 carboxylate swings onto
the sulfonamide NH2 (4.0 → 2.8 Å H-bond) and into the space of the methoxy as 32 becomes 1h1s.
1h1s gains an Asp86 H-bond that the methoxy of 32 blocks: this over-stabilises 1h1s, the sign
of the error. In the upstream structure Asp86 is held by the Lys89 salt bridge.

### Input structure: upstream binding site (`cdk2_upprot`)

Our CDK2 file differs from the published OpenFE/Schrödinger/PMX input at Asp86, Lys89 and Leu134
(`perturbations/cdk2_upprot/README.md`). In our file the Lys89–Asp86 salt bridge is broken
(NZ–OD2 7.2 Å); upstream it is 4.3 Å. These residues touch the sulfonamide (Lys89 NZ H-bonds O26)
and the methoxy of 32 (O29–Asp86 OD2 3.0 Å ours, 2.4 Å upstream before minimisation).

Built on Snellius (2026-11-27): `cdk2_upprot_1h1s` = `setupFEP` with the `cdk2_upprot` protein
and the same options as `cdk2` (r 25, heavyatom_p, sigmoidal, start 0.5) for 32→1h1s and 29→1h1s,
then `gapsys_fep_for_qgpu.py --add-method`, then `make_core_fep.py` → `cdk2_upprot_1h1s_core`.
Tests: Snellius 29760532–35 (1 replicate, both legs, saving Asp86 CG/OD1/OD2, Lys89 NZ, Gln131 O).

Results (1 rep, force 0.5):

| Edge | Water | Protein (halves) | ddG | Exp |
|---|---|---|---|---|
| 32→1h1s | 12.70 | 8.32 (8.23 / 8.40) | −4.38 | −1.50 |
| 29→1h1s | −54.99 | −59.21 (−60.36 / −58.21) | −4.22 | −1.36 |

Not a fix. The Lys89–Asp86 salt bridge (4.3 Å at the start) opens during heating/equilibration
(NZ–OD ~7 Å in all windows), and Asp86 again H-bonds the sulfonamide N (2.8 Å) in the 32→1h1s
leg. So the starting side chains are not the problem; the simulation pulls Asp86 off Lys89. The
29→1h1s protein leg is not converged here either (acceptance 0.23, min 0.03; carrier offset
grows to 1.3 Å toward 1h1s).

### Sphere radius 30 Å (`cdk2_r30_1h1s_core`)

`cdk2_investigation.md` §6 saw the same Asp86 behaviour for 1h1r→1h1q at 25 Å (Asp86 O moves
into the Cl site) and not at 30 Å. At 30 Å residues stay charged out to 27 Å instead of 22 Å
(46 charged, net +6, instead of 30, net +4). Built with `setupFEP -r 30` using
`cdk2_r30/protein.pdb` and `water.pdb`, then Gapsys and `make_core_fep.py`.
Tests: Snellius 29762450–53 (1 rep, saving Asp86/Lys89).

| Edge | Water (halves) | Protein (halves) | **ddG 30 Å** | ddG 25 Å | Exp | PMX |
|---|---|---|---|---|---|---|
| 32→1h1s | 13.00 (13.13 / 12.86) | 9.87 (9.89 / 9.81) | **−3.13** | −4.82 | −1.50 | −0.70 |
| 29→1h1s | −54.52 (−54.25 / −54.80) | −55.78 (−55.46 / −56.09) | **−1.25** | −2.00 | −1.36 | −1.69 |

The water legs barely change with the radius (32: 13.02 → 13.00; 29: −54.96 → −54.52); the
protein legs move toward experiment. The Lys89–Asp86 salt bridge now forms in 5–15 % of frames
in some windows (0 % at 25 Å), but Asp86 still H-bonds the 1h1s sulfonamide N (2.85 Å) toward
λ = 1. Best setup so far: shared core + 30 Å. 29→1h1s still exchanges poorly (acceptance
0.23–0.24, 0 round trips).

## 5. Verification (3 replicates)

Shared core + 30 Å, replicates 2 and 3 (replicate 1 = the test above). Water legs on Hábrók
(34976322–25), protein legs on Snellius (29767141–45), submitted 2026-11-28.

| Edge | rep 1 | rep 2 | rep 3 | mean ± SEM | Exp | PMX |
|---|---|---|---|---|---|---|
| 32→1h1s | −3.13 | −2.91 | −3.25 | −3.10 ± 0.10 | −1.50 | −0.70 |
| 29→1h1s | −1.25 | −2.30 | −2.70 | −2.08 ± 0.43 | −1.36 | −1.69 |

Protein legs dG (kcal/mol), all done:

| Edge | rep 1 | rep 2 | rep 3 |
|---|---|---|---|
| 32→1h1s | 9.87 | 9.79 | 9.71 |
| 29→1h1s | −55.78 | −56.36 | −57.00 |

The 32→1h1s protein leg is reproducible to ±0.1. The 29→1h1s leg spreads by 1.2 (acceptance
from λ=1 into the REST branch only 0.04–0.05). Water rep 3 of 32→1h1s failed at start (GPU not
reachable on putter4) and was resubmitted as 34978024. Both 29→1h1s water jobs failed the same
way on putter4; resubmitted as 34978429–30 (excluding putter4). Water rep 2 of 32→1h1s: 12.70.

### Three-stage λ path (`cdk2_r30_1h1s_stage`, 29→1h1s, 1 replicate, Snellius)

`make_core_fep.py --stage 1|2|3` (on top of shared core + 30 Å). The three runs' dG add up:

| stage | what changes | LIG-only (C29, C30, H51–H56) | LID-only (H49, H50) | LIG core |
|---|---|---|---|---|
| 1 decharge | charges only | q → 0 | dummy | N28 takes the removed +0.68 (−0.814 → −0.134) |
| 2 vdW | LJ only (soft-core) | vanish | appear | types A → B |
| 3 recharge | charges only | dummy | 0 → q | charges → B |

Why: in the single run each of the 16 windows steps 10–13 kcal/mol, with neighbour acceptance
0.15–0.3 and no round trips, because charges and LJ change on the same λ. The removed methyl
charge goes onto the N it is bonded to, so the ligand stays neutral in every stage (otherwise
−0.68 in between, which the sphere boundary would treat differently in water and protein).
Single-run output (`--stage 0`) is unchanged (checked by diff).

Jobs (2026-11-28): water 29779996/97/99, protein 29780001/03/04 (s1/s2/s3). Same settings as
the single run (16 windows + REST end branches, --refine), so a stage set costs 3× one run.

Results (dG per leg, kcal/mol):

| stage | dG | acceptance mean / lowest | round trips | 1st / 2nd half |
|---|---|---|---|---|
| 1 decharge, protein | +63.22 | 0.76 / 0.29 | 27 | 63.17 / 63.27 |
| 1 decharge, water | +63.01 | 0.74 / 0.19 | 22 | 63.00 / 63.02 |
| 2 vdW, protein | −1.53 | 0.63 / 0.25 | 12 | −1.68 / −1.39 |
| 2 vdW, water | −1.30 | 0.65 / 0.20 | 13 | −1.33 / −1.28 |
| 3 recharge, protein | −119.73 | 0.29 / 0.06 | 0 | −118.10 / −121.37 |
| 3 recharge, water | −116.96 | 0.29 / 0.04 | 0 | −116.90 / −117.01 |

Sum: protein −58.05, water −55.25, ddG −2.79 (exp −1.36). Not better than the single run;
see the carrier drift below, which affects stage 3 and the single run alike.

Stages 1 and 2 are converged. Stage 3 is not, in water as well as protein.

### Carrier drift: the real problem of 29→1h1s

The appearing atoms of 29→1h1s are the two sulfonamide N–H hydrogens (+0.45 each, almost no
LJ radius). They are bonded to the LID copy's N28, a dummy that only the weak carrier restraints
(flat bottom 0.1 Å, force 0.5) keep on the real N28. As the H atoms charge up, the dummy
sulfonamide arm swings away (`scratchpad/carrier.py`, distance LID N28 – LIG N28):

| λ (stage 3, protein) | 0 | 0.25 | 0.49 | 0.75 | 1 |
|---|---|---|---|---|---|
| LID N28 – LIG N28 (Å) | 0.85 | 1.31 | 3.14 | 5.03 | 6.37 |
| LIG N28 – appearing H (Å; a real N–H bond is 1.01) | 1.29 | 1.88 | 3.64 | 5.59 | 6.89 |

Same in water and in the single-run shared core (6.1 Å at λ 0.97), so every 29→1h1s
shared-core number so far has the NH2 hydrogens floating ~6 Å off the ligand, solvated with
nothing shielding them. The excluded pairs are right (H × N28, S25, O26, O27, C11) and the engine
applies them (`Q/src/core/common/src/nonbonded_force.cpp:208`). 32→1h1s does not have this: its
appearing atom is an apolar ring H and the carrier stays at 0.7–1.0 Å.

Test (Snellius, 1 replicate): carrier force 10 (`cdk2_r30_1h1s_k10`), single run and stage 3,
jobs 29782375–78. Early (10% of production): force 10 moves the protein leg of the single
run from −56 to about +19 and stage 3 from −120 to about −41, so the floating hydrogens were
worth some 75–80 kcal/mol per leg; nearly all of it should cancel between legs, but not exactly.

Force 10 holds the carrier much better but not fully: LIG N28 – appearing H at λ = 0 / 0.61 /
0.78 / 0.93 / 1 is 1.05 / 1.2 / 1.6 / 2.1 / 2.4 Å (was up to 6.9 Å at force 0.5).

**Verification, 29→1h1s, shared core + 30 Å + carrier force 10 (Snellius, 3 replicates):**

| rep | protein | water | ddG |
|---|---|---|---|
| 1 | 19.94 | 22.05 | −2.11 |
| 2 | 19.88 | 22.10 | −2.22 |
| 3 | 18.83 | 22.18 | −3.35 |
| mean ± SEM | | | **−2.56 ± 0.40** |

Exp −1.36, PMX −1.69: error 1.20 (PMX 0.33). Water legs agree to 0.13; the protein leg spreads
by 1.1 and has 0 round trips (lowest acceptance 0.06), so the protein leg is still unconverged.

### Last tests (2026-11-28, Snellius, 1 replicate, carrier force 10, 30 Å)

29→1h1s three stages, all at force 10 (`cdk2_r30_1h1s_k10`):

| stage | protein | water |
|---|---|---|
| 1 decharge | 63.29 | 62.97 |
| 2 vdW | −1.94 | −1.55 |
| 3 recharge | −41.49 | −39.15 |
| sum | 19.86 | 22.28 |

ddG **−2.41** (exp −1.36, PMX −1.69): error 1.05, about the same as the single run (−2.56 ± 0.40).

30→32 and 1oiy→31 with the full recipe (`cdk2_r30_more_core`: setupFEP `-r 30`,
`gapsys_fep_for_qgpu.py`, `make_core_fep.py`, carrier force 10):

| Edge | protein | water | ddG | Exp | PMX | error (PMX) | old errors (fixed / walk / HREX) |
|---|---|---|---|---|---|---|---|
| 30→32 | 93.74 | 91.88 | **+1.87** | +0.06 | −0.69 | 1.81 (0.75) | 3.37 / 2.85 / 3.04 |
| 1oiy→31 | 69.90 | 66.50 | **+3.40** | +0.25 | +0.80 | 3.15 (0.55) | 2.41 / 3.17 / 1.26 |

## Summary (2026-11-28)

- `make_core_fep.py` makes the runs reproducible (32→1h1s −3.10 ± 0.10; protein-leg halves
  agree to 0.1–0.4), but accuracy did not reach PMX on any edge.
- The remaining errors look systematic (converged but biased). Likely sources: the spherical
  boundary / neutralised residues versus PMX's PME with full charges and salt (25 → 30 Å moved
  32→1h1s by 1.7), and appearing polar atoms carried by restraints instead of real bonds
  (29→1h1s hydrogens still 2.4 Å off N28 at force 10).
- The goal was cancelled by the user on 2026-11-28.

## Hybrid (merged) topology — `perturbations/make_hybrid_fep.py` (2026-11-28)

Modelled on AMBER's ParmEd `tiMerge`: the second ligand copy is removed and its unique atoms are
added to the LIG residue, bonded to the real core. No carrier and no pair restraints.

- Merged `hybrid.lib` (LIG atoms + ligand-2-only atoms, renamed e.g. H49 → HY1), merged prm
  (ligand-2 terms of the new atoms rewritten onto LIG core types; zero angles/torsions across
  the two unique groups), merged pdb, qprep rerun, new `FEP1.fep` with every
  LIG-only × ligand-2-only pair in `[excluded_pairs]`, md files without `[distance_restraints]`.
- Bonded terms of unique atoms stay at full strength in both states (as in AMBER).
- No engine change: excluded pairs override 1-4 pairs (`nonbonded_force.cpp:301`).
- Core bonded parameters stay ligand 1's; the script reports differences (none for 29→1h1s).

29→1h1s: 48 core atoms, 8 + 2 unique, 16 excluded pairs; added 2 bonds, 7 angles, 22 torsions,
1 improper; qprep builds the topology without errors (`cdk2_r30_1h1s_hybrid`, 30 Å).
Tests, 1 replicate, Snellius (30 Å: 29794154/55; 25 Å `cdk2_r25_1h1s_hybrid`: 29794295/96):

| Sphere | Water (halves) | Protein (halves) | Round trips w / p | Acceptance mean / lowest | ddG |
|---|---|---|---|---|---|
| 25 Å | −88.24 (−88.18 / −88.29) | −89.07 (−89.26 / −88.88) | 11 / 4 | 0.54 / 0.17, 0.52 / 0.19 | −0.84 |
| 30 Å | −88.13 (−88.12 / −88.14) | −89.59 (−89.84 / −89.34) | 9 / 3 | 0.53 / 0.18, 0.51 / 0.24 | **−1.46** |

Exp −1.36, PMX −1.69. The engine runs the merged topology unchanged; N28–H of the new hydrogens
is 1.02 Å in every window (carrier: 2.4–6.9 Å). First 29→1h1s runs with round trips in both legs.
Note: `fep.run_hrex` constrains only bonds to hydrogen (it overrides `shake_solute on` of the md
file), so heavy-atom bonds are flexible in all HREX runs.

Follow-up, Snellius, 30 Å, submitted 2026-11-28: 29→1h1s replicates 2–3 (29796330–33);
1-replicate hybrid tests of 32→1h1s (`cdk2_r30_1h1s_hybrid`, 29796334–35) and of 30→32 and
1oiy→31 (`cdk2_r30_more_hybrid`, 29796338–42). Core bonded parameters are identical in both
ligands for all four edges.

**29→1h1s, hybrid topology, 30 Å, 3 replicates:**

| rep | protein (halves) | water | ddG |
|---|---|---|---|
| 1 | −89.59 (−89.84 / −89.34) | −88.13 | −1.46 |
| 2 | −89.25 (−89.11 / −89.39) | −88.14 | −1.11 |
| 3 | −89.63 (−90.01 / −89.26) | −88.12 | −1.51 |
| mean ± SEM | | | **−1.36 ± 0.13** |

Exp −1.36, PMX −1.69 (error 0.33). Water legs agree to 0.02; round trips 9–11 (water), 1–4 (protein).

**Other edges, hybrid topology, 30 Å, 1 replicate:**

| Edge | protein (halves) | water (halves) | ddG | Exp | PMX | error (PMX) | carrier setup |
|---|---|---|---|---|---|---|---|
| 32→1h1s | 38.61 (38.91 / 38.30) | 40.21 (40.68 / 39.71) | −1.61 | −1.50 | −0.70 | 0.11 (0.80) | −3.10 ± 0.10 |
| 30→32 | −129.09 (−129.03 / −129.15) | −130.30 (−130.28 / −130.31) | +1.20 | +0.06 | −0.69 | 1.14 (0.75) | +1.87 |
| 1oiy→31 | 26.61 (26.65 / 26.57) | 24.19 (24.19 / 24.19) | +2.42 | +0.25 | +0.80 | 2.17 (0.55) | +3.40 |

30→32 and 1oiy→31 are converged (halves agree to 0.1, 1oiy→31 has 15–18 round trips) but biased.
32→1h1s is not converged yet: the water-leg halves differ by 1.0 and the protein-leg halves by 0.6.
32→1h1s, 30 Å, 3 replicates: −2.01 ± 0.26 (−1.61, −2.51, −1.91; water 40.21, 40.28, 40.10; protein 38.61, 37.77, 38.19). The spread comes from the protein leg (0–3 round trips).

## 6. Ideas not yet tried

- **Windows placed by overlap** (add windows until every neighbour pair reaches ~0.3 acceptance)
  instead of a fixed 16; drop the REST end branches for shared-core edges (their acceptance,
  0.02–0.08, is the lowest of the chain and blocks round trips; they are not part of dG).
- **Electrostatics:** neutralise the sphere with counter-ions, or keep charged residues near
  Lys89/Asp86 balanced; the 30 Å result shows the charge treatment matters here.
- **Pocket REST2 over the whole λ path** (Asp86, Lys89, Leu134 heated in every window).
- **MBAR** over all windows instead of neighbour BAR (needs all-state energies saved).


### Sphere radius with the hybrid topology: 25 Å vs 30 Å (2026-11-28, late)

Same hybrid inputs (`make_hybrid_fep.py`), same HREX settings; only the sphere radius differs
(`cdk2_r25_1h1s_hybrid` vs `cdk2_r30_1h1s_hybrid` / `cdk2_r30_more_hybrid` on Snellius).

| Edge | Exp | 25 Å ddG | 30 Å ddG | 25 Å legs (water / protein) |
|---|---|---|---|---|
| 29→1h1s | −1.36 | −0.78 ± 0.12 (3 reps: −0.84, −0.55, −0.96) | −1.36 ± 0.13 (3 reps) | −88.24, −88.20, −88.24 / −89.07, −88.75, −89.21 |
| 32→1h1s | −1.50 | −3.62 (1 rep) | −2.01 ± 0.26 (3 reps: −1.61, −2.51, −1.91) | 40.45 / 36.83 |
| 30→32 | +0.06 | +1.04 (1 rep) | +1.20 (1 rep) | −130.12 / −129.08 |
| 1oiy→31 | +0.25 | +3.18 (1 rep) | +2.42 (1 rep) | 24.27 / 27.45 |

- 29→1h1s: the shift is 0.58 ± 0.18, outside the noise. Water legs agree within 0.05 between replicates and
  between radii; the whole shift is in the protein leg.
- 32→1h1s: protein leg 36.83 at 25 Å vs 38.61, 37.77, 38.19 at 30 Å (mean 38.19), i.e. about 1.4 lower at 25 Å.
  Protein-leg sampling is weak at both radii (0–4 round trips; halves differ by 0.6), so the size of the shift is uncertain.
- 30→32: no visible radius effect, but the 25 Å protein leg had 0 round trips.
- 1oiy→31: 0.8 worse at 25 Å (1 replicate each).
