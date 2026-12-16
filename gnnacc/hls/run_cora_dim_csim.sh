#!/usr/bin/env bash
set -euo pipefail

# Optional Cora/Planetoid-sized case of the single-layer testbench (N=2708, f_in=1433). The
# config raises MAX_NODES / MAX_EDGES / MAX_F_IN for C simulation only (see its header).
cd "$(dirname "${BASH_SOURCE[0]}")"
export GNNACC_TB_CORA=1
vitis-run --mode hls --csim --config hls_config_cora_q8.cfg --work_dir gnnacc_cora_q8
