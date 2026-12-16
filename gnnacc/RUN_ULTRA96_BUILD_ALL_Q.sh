#!/usr/bin/env bash
# RUN_ULTRA96_BUILD_ALL_Q.sh - HLS C synthesis and Ultra96 overlay for each Q (default 1 2 4 8).
#
#   QS="4 8" PART=xczu3eg-sbva484-1-i ./RUN_ULTRA96_BUILD_ALL_Q.sh
#
# 1. hls/run_csynth_all_q.sh   -> hls/gnnacc_q<Q>/ (C synthesis + packaged IP)
# 2. ultra96_overlay/build_overlay_all.sh -> ultra96_overlay/overlay_out_q<Q>/ (.bit .hwh .xsa,
#    timing gate; KEEP_GOING=1 continues after a failed Q)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export QS="${QS:-1 2 4 8}"
echo "GNNACC: HLS IP + Ultra96 overlays for Q = ${QS} (PART=${PART:-xczu3eg-sbva484-1-i})"
bash "$HERE/hls/run_csynth_all_q.sh"
bash "$HERE/ultra96_overlay/build_overlay_all.sh"
