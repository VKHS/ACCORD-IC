#!/usr/bin/env bash
# diagnose_overlay_issue.sh [gnnacc_dir] - what is missing or wrong in an overlay build.
#
# Checks, in order: tools on PATH (vivado, v++, vitis-run, python3, unzip); executable bits
# of the scripts; the HLS IP of each Q (hls/gnnacc_q<Q>/hls/impl/ip/component.xml); the board
# files; for each overlay_out_q<Q>: .bit/.hwh pairs with the same basename, the .hwh checked by
# inspect_hwh.py, and the timing result in timing.json. Exit status 0 when no problem was
# found, 1 otherwise. Changes nothing.
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${1:-$(cd "$SCRIPT_DIR/.." && pwd)}"
problems=0
ok()   { echo "  ok    $*"; }
warn() { echo "  WARN  $*"; }
bad()  { echo "  FAIL  $*"; problems=$((problems + 1)); }

echo "== GNNACC overlay diagnostics: $ROOT"
[[ -d "$ROOT/ultra96_overlay" && -d "$ROOT/hls" ]] || { echo "  FAIL  $ROOT has no ultra96_overlay/ and hls/"; exit 1; }

echo "[1] tools"
for t in vivado v++ vitis-run; do
  if command -v "$t" >/dev/null 2>&1; then ok "$t: $(command -v "$t")"; else warn "$t not on PATH (needed to build; source settings64.sh)"; fi
done
for t in python3 unzip; do
  if command -v "$t" >/dev/null 2>&1; then ok "$t"; else bad "$t not on PATH"; fi
done

echo "[2] executable bits"
nonexec=()
while IFS= read -r f; do [[ -x "$f" ]] || nonexec+=("$f"); done < <(find "$ROOT" -name "*.sh" -type f | sort)
if [[ ${#nonexec[@]} -eq 0 ]]; then ok "all .sh scripts are executable"; else
  bad "${#nonexec[@]} scripts are not executable (run: bash $ROOT/FIX_PERMS.sh), e.g. ${nonexec[0]}"
fi

echo "[3] HLS IP per Q"
for q in 1 2 4 8; do
  ipdir="$ROOT/hls/gnnacc_q$q/hls/impl/ip"
  if [[ -n "$(find "$ipdir" -name component.xml -print -quit 2>/dev/null)" ]]; then ok "Q=$q packaged IP in $ipdir"
  else warn "Q=$q no packaged IP (build_overlay.sh $q runs the HLS step first)"; fi
done

echo "[4] board files"
if [[ -d "$ROOT/ultra96_overlay/board_files/bdf" ]]; then ok "ultra96_overlay/board_files/bdf"
else warn "no local board files (build_overlay.sh fetches them; needs network or a copy)"; fi

echo "[5] overlay outputs"
found=0
for d in "$ROOT"/ultra96_overlay/overlay_out_q*; do
  [[ -d "$d" ]] || continue
  found=1
  shopt -s nullglob
  bits=("$d"/*.bit)
  shopt -u nullglob
  if [[ ${#bits[@]} -eq 0 ]]; then bad "$(basename "$d"): no .bit (see $d/vivado.log)"; fi
  for b in "${bits[@]}"; do
    h="${b%.bit}.hwh"
    if [[ ! -s "$b" ]]; then bad "$(basename "$b") is empty"; fi
    if [[ ! -f "$h" ]]; then bad "$(basename "$b") has no $(basename "$h") (PYNQ cannot load it)"; continue; fi
    if out="$(python3 "$SCRIPT_DIR/inspect_hwh.py" "$h" 2>&1)"; then ok "$(basename "$h"): $(echo "$out" | grep -m1 'address range' | sed 's/^ *//')"
    else bad "$(basename "$h") not usable by PYNQ: $(echo "$out" | tail -n 2 | tr '\n' ' ')"; fi
  done
  t="$d/timing.json"
  if [[ -f "$t" ]]; then
    if grep -q '"timing_met": true' "$t"; then ok "$(basename "$d") timing met: $(grep -oE '"(wns_ns|whs_ns)": [^,}]*' "$t" | tr '\n' ' ')"
    else bad "$(basename "$d") timing NOT met: $(grep -oE '"(wns_ns|whs_ns)": [^,}]*' "$t" | tr '\n' ' ')"; fi
  elif [[ ${#bits[@]} -gt 0 ]]; then
    warn "$(basename "$d"): no timing.json (built by the earlier flow, which did not check timing)"
  fi
done
[[ $found -eq 1 ]] || warn "no ultra96_overlay/overlay_out_q* folder yet"

echo
if [[ $problems -eq 0 ]]; then echo "no problems found"; exit 0; fi
echo "$problems problem(s) found"; exit 1
