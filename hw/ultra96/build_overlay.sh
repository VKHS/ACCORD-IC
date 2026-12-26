#!/usr/bin/env bash
# The overlay of the Ultra96-V2, from a network to a bitstream.
#
#   hw/ultra96/build_overlay.sh --digits <out_dir>                              the network of models/digits
#   hw/ultra96/build_overlay.sh <contract.json> <engine.npz> <out_dir> [ips]    a network of your own; [ips] holds the
#                                                                               Verilog of its two IPs (else hls/bambu/build.py)
#
# Needs vivado on the path (2022.2 or later); for a network of your own also the open HLS tool (docs/OPEN_HLS.md).
# Below <out_dir>:
#   verilog      the design with its memory images and parameters (hw/ultra96/collect.py)
#   overlay      the Vivado project, accord.bit, accord.hwh, the timing and the utilisation reports
#   board        what the board needs: bitstream with its .hwh, contract, tables of the base engine, overlay.json
# The script stops at the first step that fails; a design that misses timing delivers no bitstream. ACCORD_CLOCK_MHZ=150 in front of
# the command builds for 150 MHz instead of the paper's 200 (docs/HARDWARE.md, section 8). ACCORD_MARKER=1 adds the marks for an instrument that measures
# the power from outside (hw/measure/README.md).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="${PYTHON:-python3}"
usage() { sed -n '4,6p' "${BASH_SOURCE[0]}" | sed 's/^# *//' >&2; exit 2; }
if [[ "${1:-}" == "--digits" ]]; then
  [[ $# -eq 2 ]] || usage
  CONTRACT="$ROOT/models/digits/contract.json"; ENGINE="$ROOT/models/digits/engine.npz"; OUT="$2"; ARGS=()
else
  [[ $# -eq 3 || $# -eq 4 ]] || usage
  CONTRACT="$1"; ENGINE="$2"; OUT="$3"; ARGS=(--contract "$CONTRACT" --engine "$ENGINE")
  [[ $# -eq 3 ]] || ARGS+=(--gen "$4")
fi
for f in "$CONTRACT" "$ENGINE"; do [[ -f "$f" ]] || { echo "ERROR: $f not found" >&2; exit 1; }; done
command -v vivado >/dev/null || { echo "ERROR: vivado not found on PATH" >&2; exit 1; }
mkdir -p "$OUT"; OUT="$(cd "$OUT" && pwd)"

echo "[1/3] the design"
"$PYTHON" "$ROOT/hw/ultra96/collect.py" "$OUT/verilog" "${ARGS[@]}"
echo "[2/3] block design and implementation"
vivado -mode batch -source "$ROOT/hw/ultra96/overlay.tcl" -tclargs "$OUT/verilog" "$OUT/overlay"
echo "[3/3] the files for the board"
BOARD="$OUT/board"
rm -rf "$BOARD"; mkdir -p "$BOARD"
cp "$OUT/overlay/accord.bit" "$OUT/overlay/accord.hwh" "$BOARD/"
cp "$CONTRACT" "$BOARD/contract.json"
cp "$ENGINE" "$BOARD/engine.npz"
cp "$OUT/overlay/timing.json" "$BOARD/overlay.json"
echo "done: copy $BOARD and this repository to the board, then"
echo "  sudo -E python3 hw/ultra96/bringup.py --board $(basename "$BOARD")"
