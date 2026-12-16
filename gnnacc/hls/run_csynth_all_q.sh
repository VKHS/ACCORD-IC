#!/usr/bin/env bash
set -euo pipefail

# C synthesis + IP packaging for Q = 1, 2, 4, 8 into gnnacc_q<Q>/ (the work directories the
# Ultra96 overlay build reads its IP from). PART defaults to the Ultra96 ZU3EG.
cd "$(dirname "${BASH_SOURCE[0]}")"
PART=${PART:-xczu3eg-sbva484-1-i}
for q in ${QS:-1 2 4 8}; do
  echo "[HLS] csynth: Q=${q} cfg=hls_config_sweep_q${q}.cfg work_dir=gnnacc_q${q} part=${PART}"
  v++ -c --mode hls --config "hls_config_sweep_q${q}.cfg" --work_dir "gnnacc_q${q}" --part "${PART}"
done
