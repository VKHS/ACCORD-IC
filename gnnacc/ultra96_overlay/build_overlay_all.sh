#!/usr/bin/env bash
# build_overlay_all.sh - overlays for several Q (default 1 2 4 8), one after the other.
#
#   QS="4 8" build_overlay_all.sh        KEEP_GOING=1: continue after a failed Q
#
# HLS work dirs: gnnacc/hls/gnnacc_q<Q> (built by build_overlay.sh when missing). Ends with a
# table of the outputs and the timing of each Q (from overlay_out_q<Q>/timing.json).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GNNACC_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

declare -A RESULT
for q in ${QS:-1 2 4 8}; do
  echo
  echo "==================== overlay Q=${q} ===================="
  if bash "$SCRIPT_DIR/build_overlay.sh" "$GNNACC_DIR/hls/gnnacc_q${q}" "$q"; then
    RESULT[$q]=ok
  else
    RESULT[$q]="FAILED"
    [[ "${KEEP_GOING:-0}" == "1" ]] || { echo "[all] Q=$q failed (KEEP_GOING=1 continues)" >&2; exit 1; }
  fi
done

echo
echo "Q  result  timing (overlay_out_q<Q>/timing.json)"
rc=0
for q in ${QS:-1 2 4 8}; do
  t="$SCRIPT_DIR/overlay_out_q${q}/timing.json"
  printf '%-2s %-7s %s\n' "$q" "${RESULT[$q]}" "$( [[ -f "$t" ]] && grep -oE '"(wns_ns|whs_ns|timing_met)": [^,}]*' "$t" | tr '\n' ' ' )"
  [[ "${RESULT[$q]}" == ok ]] || rc=1
done
exit $rc
