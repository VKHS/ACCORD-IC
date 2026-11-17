#!/bin/bash
# One seed of ACCORD-IC training per array task (paper Sec. 7: five seeds, 360 epochs, batch 128).
#
#   ACCORD_DATA=/path/to/cifar ACCORD_RUNS=/path/to/runs sbatch --array=0-4 slurm/train.sbatch
#
# Environment:
#   ACCORD_DATA    directory holding the CIFAR files (required)
#   ACCORD_RUNS    directory receiving runs/seed<S>/ (required)
#   ACCORD_SEEDS   space-separated seeds, one per array index (default "0 1 2 3 4": a placeholder, the
#                  paper does not list its five predeclared seeds)
#   ACCORD_VENV    virtual environment to activate (optional)
#   ACCORD_EXTRA   extra arguments for `accord.train.cli train`, e.g. "--sbe-spec sbe_spec.json"
#
# The resource lines below are generic defaults; set the account, partition and time limit your cluster
# requires on the sbatch command line (e.g. --account, --partition, --time).
#SBATCH --job-name=accord-train
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --output=accord-train-%A_%a.out
set -euo pipefail
: "${ACCORD_DATA:?set ACCORD_DATA}"
: "${ACCORD_RUNS:?set ACCORD_RUNS}"
[ -n "${ACCORD_VENV:-}" ] && source "${ACCORD_VENV}/bin/activate"

read -r -a SEEDS <<< "${ACCORD_SEEDS:-0 1 2 3 4}"
IDX="${SLURM_ARRAY_TASK_ID:-0}"
SEED="${SEEDS[$IDX]:?no seed for array index $IDX}"

cd "$(dirname "$0")/.."
python -m accord.train.cli train \
    --data "$ACCORD_DATA" --out "$ACCORD_RUNS/seed${SEED}" --seed "$SEED" \
    --split-file "$ACCORD_RUNS/split.json" --resume ${ACCORD_EXTRA:-}
