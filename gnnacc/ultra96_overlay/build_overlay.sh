#!/usr/bin/env bash
# build_overlay.sh - Ultra96(-V2) PYNQ overlay (.bit + .hwh + .xsa) of the GNNACC IP for one Q.
#
#   build_overlay.sh <qbits>                   HLS work dir gnnacc/hls/gnnacc_q<Q> (built if missing)
#   build_overlay.sh <hls_work_dir> <qbits>
#
# 1. HLS IP: when <work_dir>/hls/impl/ip is missing (or REBUILD_HLS=1), runs in gnnacc/hls
#      v++ -c --mode hls --config hls_config_sweep_q<Q>.cfg --work_dir <work_dir> --part $PART
# 2. Ultra96-V2 board files (ensure_board_files.sh).
# 3. Vivado batch run of create_overlay.tcl: block design, implementation, timing gate
#    (negative setup/hold slack stops the build unless GNNACC_ALLOW_TIMING_FAIL=1), outputs.
# 4. Checks: the .bit is not empty; the .hwh is the top-level handoff with a processing system
#    and an address-mapped gnnacc instance (tools/inspect_hwh.py), else it is extracted from the
#    .xsa and checked again.
#
# Outputs: ultra96_overlay/overlay_out_q<Q>/{gnnacc_q<Q>.bit,.hwh,.xsa, timing_summary.rpt,
#          utilization.rpt, timing.json, vivado.log}
# Environment: PART, GNNACC_PL_MHZ (default 100, must match the IP's HLS clock), GNNACC_JOBS
#              (default: nproc), GNNACC_ALLOW_TIMING_FAIL, REBUILD_HLS, VIVADO / VPP (commands).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GNNACC_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
HLS_DIR="$GNNACC_DIR/hls"
VIVADO="${VIVADO:-vivado}"
VPP="${VPP:-v++}"
PART="${PART:-xczu3eg-sbva484-1-i}"

usage() { awk 'NR>1 && /^#/ {sub(/^# ?/, ""); print; next} NR>1 {exit}' "$0" >&2; }

if [[ $# -eq 1 ]]; then
  QBITS="$1"; HLS_WORKDIR="$HLS_DIR/gnnacc_q${QBITS}"
elif [[ $# -eq 2 ]]; then
  HLS_WORKDIR="$1"; QBITS="$2"
else
  usage; exit 2
fi
case "$QBITS" in
  1|2|4|8) ;;
  *) echo "ERROR: qbits must be one of 1, 2, 4, 8 (got '$QBITS')" >&2; exit 2 ;;
esac

PROJ_NAME="gnnacc_q${QBITS}"
OUT_DIR="$SCRIPT_DIR/overlay_out_q${QBITS}"
OUT_BIT="$OUT_DIR/${PROJ_NAME}.bit"
OUT_HWH="$OUT_DIR/${PROJ_NAME}.hwh"
OUT_XSA="$OUT_DIR/${PROJ_NAME}.xsa"
mkdir -p "$OUT_DIR" "$HLS_WORKDIR"
HLS_WORKDIR="$(cd "$HLS_WORKDIR" && pwd)"
IP_REPO="$HLS_WORKDIR/hls/impl/ip"

# ----------------------------------------------------------------------------- 1. HLS IP
if [[ "${REBUILD_HLS:-0}" == "1" || ! -d "$IP_REPO" ]]; then
  CFG="hls_config_sweep_q${QBITS}.cfg"
  [[ -f "$HLS_DIR/$CFG" ]] || { echo "ERROR: missing $HLS_DIR/$CFG" >&2; exit 1; }
  command -v "$VPP" >/dev/null 2>&1 || { echo "ERROR: '$VPP' not found (source the Vitis settings64.sh)" >&2; exit 1; }
  echo "[overlay] HLS: $VPP -c --mode hls --config $CFG --work_dir $HLS_WORKDIR --part $PART"
  (cd "$HLS_DIR" && "$VPP" -c --mode hls --config "$CFG" --work_dir "$HLS_WORKDIR" --part "$PART") || {
    rc=$?; echo "ERROR: the HLS step failed (exit $rc); see the v++ output above and $HLS_WORKDIR" >&2; exit $rc; }
fi
if [[ ! -d "$IP_REPO" ]] || [[ -z "$(find "$IP_REPO" -name component.xml -print -quit 2>/dev/null)" ]]; then
  echo "ERROR: no packaged IP (component.xml) under $IP_REPO after the HLS step" >&2
  exit 1
fi

# ----------------------------------------------------------------------------- 2-3. Vivado
command -v "$VIVADO" >/dev/null 2>&1 || { echo "ERROR: '$VIVADO' not found (source the Vivado settings64.sh)" >&2; exit 1; }
export GNNACC_JOBS="${GNNACC_JOBS:-$(nproc 2>/dev/null || echo 4)}"
echo "[overlay] Q=$QBITS  HLS work dir=$HLS_WORKDIR  out=$OUT_DIR  PL clock=${GNNACC_PL_MHZ:-100} MHz"
bash "$SCRIPT_DIR/ensure_board_files.sh"

set +e
"$VIVADO" -mode batch -source "$SCRIPT_DIR/create_overlay.tcl" -log "$OUT_DIR/vivado.log" \
  -journal "$OUT_DIR/vivado.jou" -tclargs "$HLS_WORKDIR" "$QBITS" "$OUT_DIR"
RC=$?
set -e
if [[ $RC -ne 0 ]]; then
  echo "ERROR: Vivado exited with $RC" >&2
  grep -E "^(ERROR|CRITICAL WARNING)" "$OUT_DIR/vivado.log" 2>/dev/null | tail -n 20 >&2 || true
  [[ -f "$OUT_DIR/timing.json" ]] && { echo "timing: $(tr -d '\n' < "$OUT_DIR/timing.json")" >&2; }
  exit $RC
fi

# ----------------------------------------------------------------------------- 4. checks
if [[ ! -s "$OUT_BIT" && -f "$OUT_XSA" ]]; then
  BIT_IN_XSA="$(unzip -Z1 "$OUT_XSA" 2>/dev/null | grep -E '\.bit$' | head -n 1 || true)"
  [[ -n "$BIT_IN_XSA" ]] && { echo "[overlay] .bit taken from the XSA ($BIT_IN_XSA)"; unzip -p "$OUT_XSA" "$BIT_IN_XSA" > "$OUT_BIT"; }
fi
[[ -s "$OUT_BIT" ]] || { echo "ERROR: no .bit at $OUT_BIT" >&2; exit 1; }

check_hwh() {   # 0 when the .hwh has a PS and an address-mapped gnnacc instance
  if command -v python3 >/dev/null 2>&1; then
    python3 "$GNNACC_DIR/tools/inspect_hwh.py" "$1" --ip gnnacc
  else
    grep -qE "zynq_ultra_ps_e|processing_system7" "$1" && grep -qi "MEMRANGE.*gnnacc\|gnnacc.*MEMRANGE" "$1"
  fi
}
if [[ ! -s "$OUT_HWH" ]] || ! check_hwh "$OUT_HWH" >/dev/null; then
  [[ -f "$OUT_XSA" ]] || { echo "ERROR: no usable .hwh and no .xsa in $OUT_DIR" >&2; exit 1; }
  echo "[overlay] taking the top-level .hwh from the XSA"
  bash "$SCRIPT_DIR/extract_from_xsa.sh" "$OUT_XSA" "$OUT_HWH"
fi
if ! check_hwh "$OUT_HWH"; then
  echo "ERROR: $OUT_HWH is not usable by PYNQ (see the lines above)." >&2
  exit 1
fi

echo "[overlay] done:"
ls -l "$OUT_BIT" "$OUT_HWH" "$OUT_XSA" 2>/dev/null || true
[[ -f "$OUT_DIR/timing.json" ]] && echo "[overlay] timing: $(tr -d '\n' < "$OUT_DIR/timing.json")"
echo "[overlay] copy the .bit and the .hwh together (same basename): tools/scp_overlay_and_driver_to_ultra96.sh $OUT_DIR"
