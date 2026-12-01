# Investigation of the CDK2 FEP results

I ran a series of experiments to find out why our CDK2 results deviate from
experiment. Our baseline over 22 edges is MUE 1.34, RMSE 1.65 kcal/mol,
r = 0.67. All free energies below are in kcal/mol.

## 1. Input structures

The ligand poses are those of the benchmark. The protein is not fully
identical. Three binding-site residues in our file (Lys89, Asp86, Leu134)
differ from the upstream OpenFE/Schrödinger structure, and the Lys89 side-chain
nitrogen is displaced by 2.8 Å. Restoring the upstream coordinates changes
1h1r→1h1q from −2.63 to −1.28 (better) and 22→17 from −1.96 to −3.25 (worse).
So the effect is about 1.3 kcal/mol but not consistently in the right
direction, and it is not the main cause.

## 2. Force field: the halogen σ-hole

Ligands such as 1h1r have a chlorine in contact with the Asp86 carboxylate,
where a halogen-bond σ-hole matters. For 1h1r→1h1q (experiment −0.51):

| Setup | ddG |
|---|---|
| Original | −2.63 ± 0.34 |
| With an extra point (EP) on Cl | −0.99 ± 0.19 |

The crystal structure 1H1R models the chlorophenyl ring in two orientations at
50% occupancy each, so the two poses should have nearly the same free energy.
Since 1h1q has no chlorine, both poses must also give the same ddG. They do
not:

| Pose of 1h1r | Without EP | With EP |
|---|---|---|
| Benchmark pose (Cl near Asp86) | −2.63 | −0.99 |
| Flipped pose | +1.27 | +1.11 |
| Difference | 3.9 | 2.1 |

The force field favours the flipped pose by about 4 kcal/mol. The EP halves
this error but does not remove it. This is a force-field problem for the
Cl···carboxylate contact.

## 3. Comparison with PMX

PMX (Hahn et al. 2024) used a closely related force field (OpenFF 2.0 with
AMBER99SB*-ILDN; we use OpenFF Sage 2.2.1 with AMBER14SB), so it separates
force-field errors from errors of our own protocol.

| | Edges | MUE | RMSE | r | Per-ligand RMSE |
|---|---|---|---|---|---|
| PMX, OpenFF 2.0 | 25 | 0.99 | 1.17 | 0.67 | 0.77 |
| Ours | 22 | 1.34 | 1.65 | 0.67 | 1.55 |

Some errors are shared (17→22: +2.0 for PMX, +2.3 for us; 1oiu is wrong in
every method). But our per-ligand errors correlate with PMX's only at
r = 0.18. Most of our excess error therefore does not come from the force
field.

## 4. Lambda schedule

I wrote an adaptive scheduler that sets the windows and their length from
overlap and stability. The results agree with the fixed schedule within error
(22→17: −1.51 vs −1.96; 21→22: +2.14 vs +1.94). The schedule is not the cause.

## 5. Simulation length

We simulate about 23 ns per edge. PMX uses about 120 ns, and FEP+ about
120–480 ns (this FEP+ figure is from memory and should be checked). I
lengthened every window five-fold for 1h1r→1h1q:

| | ddG | Protein-leg SD between replicates |
|---|---|---|
| Baseline | −2.63 ± 0.34 | about 1.0 |
| 5× longer | −2.14 ± 0.31 | 0.95 |

Neither the mean nor the spread changed. Sampling length on this scale is not
the cause.

## 6. Sphere radius

I increased the sphere from 25 Å to 30 Å for four edges:

| Edge | 25 Å | 30 Å | Experiment |
|---|---|---|---|
| 1h1r→1h1q | −2.63 | −0.10 ± 0.22 | −0.51 |
| 21→22 | +2.14 | +1.51 ± 0.38 | −0.03 |
| 22→17 | −1.51 | −1.41 ± 0.24 | +0.82 |
| 1h1q→1oiu | −3.86 | −3.35 ± 0.32 | −0.90 |

Only 1h1r→1h1q improved, and its protein-leg SD dropped from 1.0 to 0.39. The
trajectories show why. At 25 Å, an Asp86 oxygen moves into the position of the
chlorine as it disappears. At 30 Å it does not. So the sphere radius is not a
general fix. It changes the same Cl···Asp86 contact that the EP and the
upstream protein also affect, which shows how sensitive this contact is. We do
not yet know why the radius changes it. Note also that the crystal shows the
contact (2.8–3.2 Å), so the 30 Å result may avoid the force-field problem
instead of solving it.

## 7. Energy decomposition and soft-core

I split ddG into electrostatic and van der Waals parts for all 22 edges.

- The error correlates with the van der Waals part (r = 0.78).
- The electrostatic part alone agrees with experiment better than the full ddG
  (r = 0.80 vs 0.66).
- The deviation builds up near the endpoint, where a ligand is almost gone.
  For 22→17, the last 30% of the path contributes −1.54 of the total −1.78.

This points at the endpoint treatment. Our inputs have no effective soft-core:
the values QligFEP writes are dormant by design, and QGPU did not read them. I
implemented Q's existing soft-core in QGPU (verified against Fortran Q, about
3% slower) and tested it on 1h1r→1h1q:

| Soft-core cap | Result |
|---|---|
| 20 kcal/mol | Crashes. Electrostatics are not softened, so opposite charges collapse. |
| 200 kcal/mol | Stable. Endpoint overlap energy halved (419 → 206). ddG −2.70 ± 0.35, unchanged. |

So Q's existing soft-core is not usable and does not fix the error. Whether a
proper λ-dependent soft-core that also softens electrostatics (Gapsys, as in
qusers/Q PR 140) improves the result is still open. We need it in QGPU to
answer that.

## 8. Slow degrees of freedom

For 21→22, the protein-leg result depends on which side of the ring the SMe
methyl sits:

| Replicates | Methyl on side A | Protein-leg dG |
|---|---|---|
| 1, 2, 3, 9 | 75–100% | 7.63, 7.57, 7.92, 7.37 (mean 7.62) |
| 4, 5, 6, 7, 8, 10 | 0–30% | 8.94, 8.26, 8.82, 8.48, 8.87, 8.91 (mean 8.72) |

The correlation between dG and the side-A fraction is −0.92. Within each group
the SD is 0.23–0.28, against 0.62 overall. While ligand 22 is still weakly
coupled the methyl rotates freely. Once it is fully present the protein locks
it in place; one replicate never flipped. In water it flips 20–50 times per
replicate. If both sides exchanged freely, ddG would be about +0.8 instead of
+1.49 (experiment −0.03). This is an estimate from the group means.

This is the third trapped two-state structure we found, after the Cl···Asp86
contact and the Lys89–Asp86 salt bridge. It explains why longer windows did
not help: these states switch more slowly than a few nanoseconds. The standard
remedy is replica exchange between λ windows. One caveat: with our current
20–100 ps per window, replicas cannot travel across the λ range, so the
sampling budget must be redistributed (fewer replicates, longer windows) for
it to work.

## Conclusions

1. **Inputs.** The ligand poses are not the problem. The protein file differs
   slightly from upstream, with an effect of about 1.3 kcal/mol in mixed
   directions.
2. **Force field.** It is a real problem for the Cl···carboxylate contact, and
   the EP corrects about half of it. But PMX reaches a per-ligand RMSE of 0.77
   with a similar force field against our 1.55, so the force field is not the
   main reason for our excess error.
3. **Engine.** The schedule and the simulation length are ruled out. The error
   sits in the van der Waals part near the endpoints. Q's existing soft-core
   does not fix it. A λ-dependent soft-core is the next thing to implement and
   test.
4. **Sampling.** Local structures stay trapped in different states in
   different replicates. Replica exchange is the method that addresses this,
   together with a different sampling budget.

## Open points

- The error of ligand 22 (+3.4 kcal/mol) is only about one-third explained by
  the methyl orientation, and 22→17 shows no such pattern.
- 1oiu is wrong in every method, including PMX and FEP+.
- The EP result for the benchmark pose appears as both −0.99 and −0.92 in our
  notes for the same run; −0.99 ± 0.19 is used here and should be confirmed.
