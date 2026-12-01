#!/usr/bin/env bash
#SBATCH --job-name=fep_hrex
#SBATCH --partition=gpu_a100
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=18
#SBATCH --gpus-per-node=1
#SBATCH --mem=32G
#SBATCH --time=03:00:00
#
# Snellius: the replica exchange workflow (fep.run_hrex) for ONE leg and ONE replicate of one
# edge, on one A100 (a quarter node). Same as habrok_fep_hrex.sh, with the Snellius modules,
# paths and scratch. The job heats both end states, places the lambda windows with a sweep, and
# runs replica exchange with one engine process per window under MPS.
#
#   sbatch --export=ALL,EDGE=FEP_21_22,LEG=water,REPLICATE=1 snellius_fep_hrex.sh
#
# Use snellius_fep_hrex_submit.sh to submit a set of edges (dry run unless --submit).
#
# Settings (environment variables): EDGE, LEG, REPLICATE (required); DATASET (cdk2_gapsys_element_p),
# WINDOWS (16), SETTLE_CYCLES (100), CYCLES (1000), BLOCK (500 steps: 1000 cycles are 1 ns per
# window), VARIANT (subfolder name of this set of runs), EXTRA (more fep.run_hrex options, e.g.
# "--rest 0.8 0.64 --refine"), SAVE_ATOMS (1-based atoms whose coordinates are saved too).
#
# Results: /scratch-shared/$USER/fep_hrex/$DATASET/$EDGE/[$VARIANT/]$LEG/rep_$REPLICATE
#   run.log (status), windows.txt, production.npz, result.txt (free energy)
set -uo pipefail
EDGE="${EDGE:?set EDGE, e.g. FEP_21_22}"
LEG="${LEG:?set LEG=water or LEG=protein}"
REPLICATE="${REPLICATE:?set REPLICATE=1, 2 or 3}"
DATASET="${DATASET:-cdk2_gapsys_element_p}"
WINDOWS="${WINDOWS:-16}"
SETTLE_CYCLES="${SETTLE_CYCLES:-100}"
CYCLES="${CYCLES:-1000}"
BLOCK="${BLOCK:-500}"
TEMPERATURE="${TEMPERATURE:-298}"
VARIANT="${VARIANT:-}"
EXTRA="${EXTRA:-}"
SAVE_ATOMS="${SAVE_ATOMS:-}"
PERT="${PERT:-$HOME/code/qligfepv2-BenchmarkExperiments/perturbations}"
PY="${PY:-$HOME/venvs/qgpu_fep/bin/python}"

case "$LEG" in
    water) LEG_DIR=1.water ;;
    protein) LEG_DIR=2.protein ;;
    *) echo "LEG must be water or protein, not '$LEG'"; exit 1 ;;
esac
SOURCE="$PERT/$DATASET/$LEG_DIR/$EDGE/inputfiles"
OUT="/scratch-shared/$USER/fep_hrex/$DATASET/$EDGE/${VARIANT:+$VARIANT/}$LEG"
INPUT="$OUT/input_$REPLICATE"

module purge >/dev/null 2>&1
module load 2024 CUDA/12.6.0 Python/3.12.3-GCCcore-13.3.0 >/dev/null 2>&1
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader

# The input directory of this run: topology, FEP file and md template, placeholders filled in.
mkdir -p "$INPUT" || exit 1
cp "$SOURCE"/{dualtop.top,FEP1.fep,md_0500_0500.inp} "$INPUT/" || exit 1
sed -i "s/SEED_VAR/1/g; s/T_VAR/$TEMPERATURE/g; s/FEP_VAR/FEP1.fep/g" "$INPUT/md_0500_0500.inp"
grep -c "0\.0 0\.1" "$INPUT/md_0500_0500.inp" | sed 's/^/pair restraints: /'

# MPS lets the engine processes run on the GPU at the same time.
export CUDA_MPS_PIPE_DIRECTORY="$TMPDIR/nvidia-mps-pipe" CUDA_MPS_LOG_DIRECTORY="$TMPDIR/nvidia-mps-log"
mkdir -p "$CUDA_MPS_PIPE_DIRECTORY" "$CUDA_MPS_LOG_DIRECTORY"
nvidia-cuda-mps-control -d
trap 'echo quit | nvidia-cuda-mps-control >/dev/null 2>&1' EXIT
# If CUDA cannot reach the GPU through MPS, stop MPS and run without it (slower, but works).
gpu_ok() {
    "$PY" - <<'PY'
import ctypes, sys
for name in ("libcudart.so", "libcudart.so.12"):
    try:
        lib = ctypes.CDLL(name)
        break
    except OSError:
        lib = None
n = ctypes.c_int(0)
sys.exit(0 if lib is not None and lib.cudaGetDeviceCount(ctypes.byref(n)) == 0 and n.value > 0 else 1)
PY
}
sleep 5
if ! gpu_ok; then
    echo "the GPU is not reachable through MPS: running without MPS"
    echo quit | nvidia-cuda-mps-control >/dev/null 2>&1
    sleep 5
    unset CUDA_MPS_PIPE_DIRECTORY CUDA_MPS_LOG_DIRECTORY
    gpu_ok || { echo "the GPU is not reachable at all"; exit 1; }
fi

echo "$DATASET $EDGE $LEG replicate $REPLICATE -> $OUT/rep_$REPLICATE"
"$PY" -m fep.run_hrex "$INPUT" --windows "$WINDOWS" --replicate "$REPLICATE" --out "$OUT" \
    --settle-cycles "$SETTLE_CYCLES" --cycles "$CYCLES" --block "$BLOCK" \
    ${SAVE_ATOMS:+--save-atoms "$SAVE_ATOMS"} $EXTRA
status=$?
echo "fep.run_hrex ended with status $status"
[[ -f "$OUT/rep_$REPLICATE/result.txt" ]] && cat "$OUT/rep_$REPLICATE/result.txt"
exit $status
