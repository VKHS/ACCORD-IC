#!/usr/bin/env bash
set -euo pipefail

# Multi-layer testbench (1..4 layers), Q=8. The name is kept for compatibility.
cd "$(dirname "${BASH_SOURCE[0]}")"
vitis-run --mode hls --csim --config hls_config_3layer_no_analyzer.cfg --work_dir gnnacc_3layer_csim
