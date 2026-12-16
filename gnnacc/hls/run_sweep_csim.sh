#!/usr/bin/env bash
set -euo pipefail

# run_sweep_csim.sh - Vitis C simulation of one testbench for Q = 1, 2, 4, 8.
#
# Usage:
#   ./run_sweep_csim.sh            # multi-layer testbench (1..4 layers), hls_config_3layer_q*.cfg
#   ./run_sweep_csim.sh single     # single-layer testbench, hls_config_q*.cfg
#   ./run_sweep_csim.sh sweep      # sweep testbench, hls_config_sweep_q*.cfg
#
# Each run uses its own Vitis work_dir so results don't clobber each other. Without Vitis,
# `make csim AP_INCLUDE=...` runs the same testbenches with g++ (see Makefile).

cd "$(dirname "${BASH_SOURCE[0]}")"
MODE="${1:-multi}"

case "${MODE}" in
  multi|multilayer) CFG_PREFIX="hls_config_3layer_q"; WORK_PREFIX="gnnacc_3layer_q" ;;
  single|1layer)    CFG_PREFIX="hls_config_q";        WORK_PREFIX="gnnacc_csim_q" ;;
  sweep)            CFG_PREFIX="hls_config_sweep_q";  WORK_PREFIX="gnnacc_sweep_csim_q" ;;
  *) echo "ERROR: unknown mode '${MODE}'. Use: multi, single or sweep." >&2; exit 1 ;;
esac

for Q in 1 2 4 8; do
  CFG="${CFG_PREFIX}${Q}.cfg"
  WORKDIR="${WORK_PREFIX}${Q}"
  echo "============================================================"
  echo "Running CSIM: Q=${Q}  mode=${MODE}  cfg=${CFG}  work_dir=${WORKDIR}"
  echo "============================================================"
  rm -rf "${WORKDIR}"
  vitis-run --mode hls --csim --config "${CFG}" --work_dir "${WORKDIR}"
  echo
done
