#!/usr/bin/env bash
# Build the relation-path overlay from a contract manifest:
#   contract header and block-design parameters -> the two HLS IPs -> block design -> bitstream.
#
#   hw/pl/build_overlay.sh <contract.json | --test-contract> <out_dir> [sbe_ip_repo]
#
# Needs vitis_hls and vivado on PATH (2022.2 or later). Everything is written below <out_dir>:
#   include/accord_contract.h, overlay_params.tcl   generated from the manifest
#   hls/proj_producer, hls/proj_checker             the two HLS projects, one per IP
#   ip_repo/producer, ip_repo/checker               the exported IPs
#   overlay/accord.bit, accord.hwh, timing.json, utilization_by_layer.rpt
# The script stops at the first step that fails; a design that misses timing delivers no bitstream.
set -euo pipefail
if [[ $# -lt 2 ]]; then
  echo "usage: $0 <contract.json | --test-contract> <out_dir> [sbe_ip_repo]" >&2
  exit 2
fi
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="${PYTHON:-python3}"
SRC="$1"; OUT="$(mkdir -p "$2" && cd "$2" && pwd)"; SBE="${3:-}"
for tool in vitis_hls vivado; do
  command -v "$tool" >/dev/null || { echo "ERROR: $tool not found on PATH" >&2; exit 1; }
done
if [[ "$SRC" == "--test-contract" ]]; then
  GEN=(--test-contract)
else
  [[ -f "$SRC" ]] || { echo "ERROR: manifest $SRC not found" >&2; exit 1; }
  GEN=(--manifest "$SRC")
fi

echo "[1/4] contract header and block-design parameters"
"$PYTHON" "$ROOT/contract/gen_contract.py" "${GEN[@]}" --out "$OUT/include/accord_contract.h" \
          --overlay-params "$OUT/overlay_params.tcl"

echo "[2/4] HLS: producer and checker IPs"
mkdir -p "$OUT/hls"
(cd "$OUT/hls" && vitis_hls -f "$ROOT/hls/scripts/run_hls.tcl" -tclargs "$OUT/include" csynth export)

echo "[3/4] IP repository"
rm -rf "$OUT/ip_repo"
for name in producer checker; do
  ip="$OUT/hls/proj_$name/sol/impl/ip"
  [[ -d "$ip" ]] || { echo "ERROR: HLS export of the $name IP not found at $ip" >&2; exit 1; }
  mkdir -p "$OUT/ip_repo"
  cp -r "$ip" "$OUT/ip_repo/$name"
done

echo "[4/4] block design and implementation"
ARGS=("$OUT/ip_repo" "$OUT/overlay")
[[ -n "$SBE" ]] && ARGS+=("$SBE")
ACCORD_OVERLAY_PARAMS="$OUT/overlay_params.tcl" vivado -mode batch -source "$ROOT/hw/pl/accord_overlay.tcl" -tclargs "${ARGS[@]}"
echo "done: $OUT/overlay/accord.bit, accord.hwh"
