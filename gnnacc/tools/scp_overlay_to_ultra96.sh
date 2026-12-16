#!/usr/bin/env bash
# Copy only the overlay files (.bit + .hwh of the same basename) to an Ultra96.
#
#   scp_overlay_to_ultra96.sh <overlay_out_dir> [basename] [user@host] [remote_dir]
#
#   gnnacc/tools/scp_overlay_to_ultra96.sh gnnacc/ultra96_overlay/overlay_out_q8 gnnacc_q8 \
#       xilinx@192.168.3.1 /home/xilinx/jupyter_notebooks
#
# basename (optional, as in the earlier version of this script) selects one .bit/.hwh pair;
# without it every pair in the folder is copied. Same as scp_overlay_and_driver_to_ultra96.sh
# with OVERLAY_ONLY=1 (DRY_RUN, SSH and SCP apply).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ $# -lt 1 ]]; then awk 'NR>1 && /^#/ {sub(/^# ?/, ""); print; next} NR>1 {exit}' "$0"; exit 2; fi
DIR="$1"; shift
if [[ $# -ge 1 && -f "$DIR/${1%.bit}.bit" ]]; then export BASENAME="${1%.bit}"; shift; fi
REMOTE_DEFAULT=/home/xilinx/jupyter_notebooks
OVERLAY_ONLY=1 exec bash "${SCRIPT_DIR}/scp_overlay_and_driver_to_ultra96.sh" "$DIR" "${1:-xilinx@192.168.3.1}" "${2:-$REMOTE_DEFAULT}"
