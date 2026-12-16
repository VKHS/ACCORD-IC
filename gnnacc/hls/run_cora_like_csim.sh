#!/usr/bin/env bash
set -euo pipefail

# Cora-sized node count (2708) for the multi-layer testbench; the config sets MAX_NODES=4096.
cd "$(dirname "${BASH_SOURCE[0]}")"
export GNNACC_TB_STRESS=1
vitis-run --mode hls --csim --config hls_config_3layer_cora_q8.cfg --work_dir gnnacc_3layer_cora_q8
