#!/bin/bash
# After training: integer tables, calibration split, calibrated contract, tables of the base engine, QONNX graphs for one seed.
#
#   ACCORD_DATA=... ACCORD_RUNS=... ACCORD_SEED=0 sbatch slurm/export.sbatch
#
# Writes $ACCORD_RUNS/seed<S>/export/{qparams.npz,calib.npz,contract.json,contract.report.json,engine.npz} and
# $ACCORD_RUNS/seed<S>/qonnx/. The report holds calibration-split statistics, not test results.
#SBATCH --job-name=accord-export
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --output=accord-export-%j.out
set -euo pipefail
: "${ACCORD_DATA:?set ACCORD_DATA}"
: "${ACCORD_RUNS:?set ACCORD_RUNS}"
[ -n "${ACCORD_VENV:-}" ] && source "${ACCORD_VENV}/bin/activate"
SEED="${ACCORD_SEED:-0}"
RUN="$ACCORD_RUNS/seed${SEED}"

cd "$(dirname "$0")/.."
python -m accord.train.cli export --data "$ACCORD_DATA" --split-file "$ACCORD_RUNS/split.json" \
    --ckpt "$RUN/last.pt" --out "$RUN/export"
python -m accord.export.cli --qparams "$RUN/export/qparams.npz" --calib "$RUN/export/calib.npz" \
    --out "$RUN/export/contract.json"
python -m accord.export.sbe_tables --ckpt "$RUN/last.pt" --out "$RUN/export/engine.npz"
python -m accord.export.to_qonnx --ckpt "$RUN/last.pt" --out "$RUN/qonnx"
