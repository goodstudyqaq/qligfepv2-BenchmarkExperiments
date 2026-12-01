#!/usr/bin/env bash
# Submit snellius_fep_hrex.sh for a set of edges: every edge x leg x replicate is one job.
# Without --submit it only prints the sbatch commands.
#
#   bash snellius_fep_hrex_submit.sh            # dry run
#   bash snellius_fep_hrex_submit.sh --submit
#
# Default: the 5 cdk2 edges with the largest error in the earlier runs, element_p restraints,
# REST2 at both end states and re-placed windows, 3 replicates (30 jobs).
set -euo pipefail
cd "$(dirname "$0")"

EDGES="${EDGES:-FEP_1oiy_31 FEP_30_32 FEP_1h1q_1oiu FEP_22_17 FEP_32_1h1s}"
LEGS="${LEGS:-water protein}"
REPLICATES="${REPLICATES:-1 2 3}"
export DATASET="${DATASET:-cdk2_gapsys_element_p}"
export VARIANT="${VARIANT:-rest_refine}"
export EXTRA="${EXTRA:---rest 0.8 0.64 --refine}"

mkdir -p logs/fep_hrex
for edge in $EDGES; do
    [[ -d "$DATASET/1.water/$edge" && -d "$DATASET/2.protein/$edge" ]] || { echo "no inputs for $edge in $DATASET"; exit 1; }
    for leg in $LEGS; do
        for rep in $REPLICATES; do
            cmd=(sbatch --job-name="fep_${edge#FEP_}_${leg:0:1}$rep"
                 --output="logs/fep_hrex/${DATASET}_${edge}_${VARIANT}_${leg}_$rep.%j.out"
                 --export="ALL,EDGE=$edge,LEG=$leg,REPLICATE=$rep"
                 snellius_fep_hrex.sh)
            if [[ "${1:-}" == "--submit" ]]; then
                "${cmd[@]}"
            else
                echo "DATASET=$DATASET VARIANT=$VARIANT EXTRA='$EXTRA' ${cmd[*]}"
            fi
        done
    done
done
