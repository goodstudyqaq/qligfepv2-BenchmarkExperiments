# CDK2 21→22: why the result was wrong, and the method that fixes it

All free energies in kcal/mol, mean ± standard error over replicates. Experiment for 21→22:
ΔΔG = −0.03. All runs: cdk2 inputs with Gapsys soft-core (`cdk2_gapsys`), Hábrók A100,
`fep.run_hrex` (Q2 branch `feature/qgpu_fep_workflow`), 16 λ windows, 1 ns per window.

## Result

| Protocol | Water leg | Protein leg | ΔΔG | Error |
|---|---|---|---|---|
| Old QligFEP protocol (10 replicates) | | | +1.9 to +2.1 | about 2.0 |
| New workflow, first version (3 replicates) | 6.73 ± 0.11 | 8.35 ± 0.15 | +1.61 ± 0.19 | 1.64 |
| **Method A**: release methyl, REST at ends, re-placement | 7.30 ± 0.13 (8) | 8.25 ± 0.06 (7) | **+0.95 ± 0.14** | **0.98** |
| **Method B**: as A, release everything past an sp3 joint | 7.71 ± 0.14 (3) | 8.44 ± 0.24 (3) | **+0.72 ± 0.28** | **0.75** |
| PMX, OpenFF 2.0 (Hahn 2024, from 17→22 − 17→21) | | | +0.37 | 0.40 |

Protein legs are the free energy without the Lys89–Asp86 salt bridge (cause 3). With all frames,
regardless of the bridge, ΔΔG is +1.08 ± 0.16 (A) and +0.77 ± 0.28 (B).

Numbers in brackets are replicates. The protein leg of method A combines 3 runs of A, one run of A
at 2 ns per window, and 3 runs of A with the pocket side chains added to the REST region (cause 3);
all seven agree within 0.5 kcal/mol without the bridge.

## Cause 1: a frozen ghost holds the real ligand in the wrong orientation

QligFEP ties every mapped heavy atom of one ligand copy to its partner in the other copy
(26 distance restraints, flat-bottom 0–0.1 Å, 0.5 kcal/mol/Å²). This includes the methyl carbons of
21's methoxy group and 22's thiomethyl group, which sit past a rotatable bond.

The ghost copy (the ligand that is switched off) keeps only its bonded terms. Its aryl–OMe torsion
never crosses on our time scale. Through the methyl restraint, this frozen ghost holds the real
ligand in the orientation of the starting pose:

| Plain MD, 400 ps, water, λ = 1 | Ghost 21 flips | Real 22 syn |
|---|---|---|
| Methyl restraint on | 0 | 21% |
| Methyl restraint off | 0 | 55% |

| Replica exchange, protein leg, λ = 1 | Real 22 syn |
|---|---|
| Original restraints | 27% |
| Released methyl + REST at the end states | 72% |

In the pocket, ligand 22 prefers the syn orientation; the restraint kept it anti. A ligand forced
into its less favourable orientation binds worse, so ΔΔG came out too positive. This affected every
method run on these inputs (fixed schedule, walk, replica exchange), which is why they agreed with
each other and not with PMX, which uses a single topology without such restraints.

## Cause 2: end windows that do not mix

In the water leg, the windows at λ ≥ 0.95 kept the anti orientation of the starting structure
(0–18% syn) while the rest of the chain was 50–90% syn. The pair between them had a swap
acceptance of 0.04, and the water ΔG of one replicate drifted by 3 kcal/mol between its halves.
REST windows at the end states remove this; releasing the restraint without REST is wrong (one
replicate gave ΔΔG +2.6), because the ghost then stays frozen in whatever orientation it reached.

## Cause 3: the Lys89–Asp86 salt bridge

After fixing causes 1 and 2, the protein-leg replicates still ranged from 7.9 to 8.8. Splitting the
BAR estimate by whether the configuration in each block has the Lys89 NZ – Asp86 OD salt bridge
(< 4 Å) separates it:

| Protein run (method A) | Bridge share at λ = 0 | All frames | No bridge | Bridge |
|---|---|---|---|---|
| replicate 1 | 3% | 8.15 | 8.15 | – |
| replicate 2 | 91% | 8.77 | 8.30 | 9.39 |
| replicate 3 | 46% | 8.47 | 8.22 | 9.50 |
| 2 ns per window | 30% | 8.43 | 8.30 | 9.25 |
| pocket REST, replicate 1 | 58% | 8.46 | 8.32 | 8.70 |
| pocket REST, replicate 2 | 11% | 8.44 | 8.46 | 8.24 |
| pocket REST, replicate 3 | 10% | 7.92 | 7.98 | 7.67 |

The bridge forms or breaks during heating and then stays fixed in each configuration for the whole
1–2 ns run. Adding the two side chains to the REST region (as Q atoms with unchanged parameters,
scaled down to 0.55; the physical energy changes by a constant 0.094) did not make it switch. The
share of bridged configurations is therefore set by chance in each run, and the all-frame value
follows it. Without the bridge, all seven runs agree (SD 0.15).

No CDK2 crystal structure in this series shows the bridge, and AMBER-type force fields with TIP3P
water are known to over-stabilise salt bridges. The bridge-free value corresponds to the
experimental structure, so it is the one reported.

## Cause 4: the shared cyclohexylmethoxy group in water

The remaining water-leg scatter (SD 0.35 over 8 replicates) tracks the conformation of the
cyclohexylmethoxy group that both ligands share (C15–O16–C3–C4 and O16–C3–C4–C5, correlation
with ΔG about 0.7–0.8). The pair restraints also tie the two copies' cyclohexyl rings together across
two rotatable bonds, which doubles the barrier for turning that group. Method B releases those
restraints too. It lowers the swap acceptance (expected 0.20 instead of 0.30 for 16 windows) and was
not more precise with 3 replicates, but it moved ΔΔG further towards experiment in both analyses.

Releasing everything outside the perturbed ring (8 of 26 restraints kept, purine included) was
too much: expected acceptance 0.16 and one pair at 0.00; those runs were stopped.

## The method

For each leg and replicate:

1. **Heat both end states** separately (λ = 0 and λ = 1), five stages as QligFEP eq1–eq5, with
   constraints on bonds to hydrogen only. The result is cached as `end0.re` / `end1.re`.
2. **Release the restraints between the ligand copies past a rotatable bond.**
   - Method A, `--release-rotors`: keep a restraint only when both atoms are in a ring or bonded to
     a ring atom (here: drops the methyl).
   - Method B, `--release-joints`: keep the region reachable from the ring that carries the
     changed element without passing an sp3 joint (ether O/S, 4-connected C) (here: also drops the
     CH2-cyclohexyl group; the purine stays tied through the planar N–H).
3. **Add a REST2 branch at both end states** (`--rest 0.8 0.64`): two windows next to each end,
   at the same λ, with the ligand's interactions and torsions scaled down, so its torsions,
   including the ghost's, cross their barriers. Always together with step 2.
4. **Place the λ windows from a sweep** (`--windows 16`): two passes over λ = 0…1 in steps of 0.01,
   0.5 ps each, record the work to neighbouring λ, place the windows so that all neighbour pairs
   expect the same swap acceptance. Cost 0.2 ns per leg.
5. **Re-place once after settling** (`--refine`): correct the acceptance table with the work
   measured during 100 ps of settling and place the windows again.
6. **Production**: replica exchange, swaps every 1 ps, 1 ns per window, one engine process per
   window.
7. **Check slow protein motions**: if a binary state such as a salt bridge does not switch within a
   configuration, split the BAR estimate by that state (`perturbations/fep_hrex_by_state.py`) and
   report the state that matches the experimental structure, or both.

Command (Hábrók, one leg and one replicate per A100 job; use `--release-joints` for method B):

```bash
sbatch --export=ALL,LEG=protein,REPLICATE=1,VARIANT=full,EXTRA="--rest 0.8 0.64 --refine --release-rotors" perturbations/habrok_fep_hrex.sh
```

Cost per leg and replicate: about 45 minutes on one A100 (20 windows × 1.1 ns, plus heating and
the sweep).

## What this does not fix

- The force field. PMX with OpenFF 2.0 gets +0.37; we use OpenFF Sage 2.2.1 with AMBER14SB.
- The salt bridge is handled by analysis, not by sampling. A converged treatment needs the bridge
  free energy at both end states.
- One edge only. Edges with other terminal rotors (OMe, SMe, ethyl) and other flexible shared
  groups should show the same restraint artifact; that has not been checked yet.
- Method B needs more windows than A for the same acceptance; 20 windows would be the next test.

## Code and data

- Q2 `src/core/python/src/fep/`: `run_hrex.py` (options `--rest`, `--release-rotors`,
  `--release-joints`, `--refine`, `--replicate`, `--out`), `restraints.py`, `windows.py`,
  `replicate_exchange.py`, `async_engine.py`, `equilibration.py`, `metrics.py`, `log.py`.
  Engine change: `Engine.load_restart` (`python/bindings.cpp`, `python/src/qgpu/engine.py`).
  Nothing is committed.
- This repo, `perturbations/`: `habrok_fep_hrex.sh` (job script), `fep_hrex_analyze.py`
  (per-window torsions and salt bridge), `fep_hrex_by_state.py` (BAR by salt-bridge state),
  `fep_add_q_atoms.py` (protein atoms as Q atoms for the REST region).
- Hábrók `/scratch/p323093/fep_hrex/cdk2_gapsys/FEP_21_22/`: `full/` (method A, water 1–8,
  protein 1–3), `full_long/`, `full_pocket/`, `joints/` (method B), and the diagnostic runs
  `coords`, `rest2end`, `free_methyl`, `core` (stopped). Each `rep_*` has `run.log`, `result.txt`,
  `windows.txt` and `production.npz` with the work, the swap history and the coordinates of the
  Q atoms and the pocket.
