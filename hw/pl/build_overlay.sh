#!/usr/bin/env bash
# Build the relation-path overlay from a contract manifest:
#   contract header and block-design parameters -> the two IPs -> block design -> bitstream.
#
#   hw/pl/build_overlay.sh [--open-hls] <contract.json | --test-contract> <out_dir> [sbe_ip_repo]
#
# The two IPs come from Vitis HLS (vitis_hls and vivado on PATH, 2022.2 or later), or with --open-hls from the open
# HLS flow, which needs vivado only: the Verilog of hw/gen for the test contract, and hls/bambu/build.py for another
# one. Everything is written below <out_dir>:
#   include/accord_contract.h, overlay_params.tcl   generated from the manifest
#   hls/proj_producer, hls/proj_checker             the two HLS projects, one per IP (Vitis HLS)
#   ip_repo/producer, ip_repo/checker               the exported IPs (Vitis HLS)
#   verilog                                         the two IPs as Verilog (--open-hls)
#   overlay/accord.bit, accord.hwh, timing.json, utilization_by_layer.rpt
#   board                                           what the board needs: the bitstream with its .hwh, the contract, and
#                                                   the register maps of the two IPs for the PS driver
# The script stops at the first step that fails; a design that misses timing delivers no bitstream.
set -euo pipefail
OPEN=0
if [[ "${1:-}" == "--open-hls" ]]; then OPEN=1; shift; fi
if [[ $# -lt 2 ]]; then
  echo "usage: $0 [--open-hls] <contract.json | --test-contract> <out_dir> [sbe_ip_repo]" >&2
  exit 2
fi
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="${PYTHON:-python3}"
SRC="$1"; OUT="$(mkdir -p "$2" && cd "$2" && pwd)"; SBE="${3:-}"
TOOLS=(vivado); [[ "$OPEN" == 1 ]] || TOOLS=(vitis_hls vivado)
for tool in "${TOOLS[@]}"; do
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

if [[ "$OPEN" == 1 ]]; then
  echo "[2/4] open HLS: Verilog of the producer and checker IPs"
  rm -rf "$OUT/verilog"
  if [[ "$SRC" == "--test-contract" ]]; then
    cp -r "$ROOT/hw/gen" "$OUT/verilog"
  else
    "$PYTHON" "$ROOT/hls/bambu/build.py" --contract "$SRC" --out "$OUT/verilog"
  fi
  echo "[3/4] no IP repository: the block design takes the Verilog"
  IPS="$OUT/verilog"
else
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
  IPS="$OUT/ip_repo"
fi

echo "[4/4] block design and implementation"
ARGS=("$IPS" "$OUT/overlay")
[[ -n "$SBE" ]] && ARGS+=("$SBE")
ACCORD_OVERLAY_PARAMS="$OUT/overlay_params.tcl" vivado -mode batch -source "$ROOT/hw/pl/accord_overlay.tcl" -tclargs "${ARGS[@]}"

BOARD="$OUT/board"
rm -rf "$BOARD"; mkdir -p "$BOARD/regmaps"
cp "$OUT/overlay/accord.bit" "$OUT/overlay/accord.hwh" "$BOARD/"
"$PYTHON" "$ROOT/contract/gen_contract.py" "${GEN[@]}" --json "$BOARD/contract.json"
for name in producer checker; do
  if [[ "$OPEN" == 1 ]]; then MAP=(--open-hls "$name")
  else
    header="$(find "$OUT/ip_repo/$name" -name 'x*_hw.h' | head -n 1)"
    [[ -n "$header" ]] || { echo "ERROR: no driver header x*_hw.h in the exported $name IP" >&2; exit 1; }
    MAP=("$header")
  fi
  (cd "$ROOT" && "$PYTHON" -m accord.regmap "${MAP[@]}") > "$BOARD/regmaps/$name.json"
done
echo "done: $BOARD holds accord.bit, accord.hwh, contract.json and regmaps/; on the board:"
echo "  python hw/ps/bringup.py --bit $(basename "$BOARD")/accord.bit --contract board/contract.json --regmaps board/regmaps --synthetic 200"
