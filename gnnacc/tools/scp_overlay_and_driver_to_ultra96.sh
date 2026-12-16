#!/usr/bin/env bash
# Copy a GNNACC overlay (.bit + .hwh) and the host-side Python files to an Ultra96 running PYNQ.
#
#   scp_overlay_and_driver_to_ultra96.sh <overlay_out_dir> [user@host] [remote_dir]
#
#   gnnacc/tools/scp_overlay_and_driver_to_ultra96.sh gnnacc/ultra96_overlay/overlay_out_q8 \
#       xilinx@192.168.3.1 /home/xilinx/jupyter_notebooks/gnnacc_q8
#
# Copied: every <name>.bit of the folder together with its <name>.hwh (a .bit without the
# .hwh of the same basename is an error: PYNQ cannot load it), the overlay's timing summary when
# present, and the files of gnnacc/pynq that the board needs (driver, model, loader, GAT helper,
# board health, emulated overlay, sanity script and notebook, README).
# WITH_NOTEBOOK=1 also copies the CIFAR-100 notebook and its module (gnnacc/notebooks).
# OVERLAY_ONLY=1 copies only the overlay files; BASENAME=gnnacc_q8 copies only that .bit/.hwh pair.
# DRY_RUN=1 prints the commands instead of running them; SSH / SCP override the commands.
set -euo pipefail

usage() { awk 'NR>1 && /^#/ {sub(/^# ?/, ""); print; next} NR>1 {exit}' "$0"; }
if [[ $# -lt 1 || "$1" == "-h" || "$1" == "--help" ]]; then
  usage
  [[ $# -lt 1 ]] && exit 2 || exit 0
fi

OVERLAY_DIR="$1"
USER_HOST="${2:-xilinx@192.168.3.1}"
REMOTE_DIR="${3:-/home/xilinx/jupyter_notebooks/gnnacc_overlay}"
SSH="${SSH:-ssh}"
SCP="${SCP:-scp}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GNNACC_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PYNQ_DIR="${GNNACC_DIR}/pynq"

run() {
  if [[ "${DRY_RUN:-0}" == "1" ]]; then printf '[dry-run]'; printf ' %q' "$@"; printf '\n'; else "$@"; fi
}

[[ -d "$OVERLAY_DIR" ]] || { echo "[E] overlay folder not found: $OVERLAY_DIR" >&2; exit 1; }

shopt -s nullglob
if [[ -n "${BASENAME:-}" ]]; then bits=("$OVERLAY_DIR/${BASENAME%.bit}.bit"); else bits=("$OVERLAY_DIR"/*.bit); fi
shopt -u nullglob
[[ ${#bits[@]} -eq 0 || -f "${bits[0]}" ]] || { echo "[E] ${bits[0]} not found" >&2; exit 1; }
[[ ${#bits[@]} -gt 0 ]] || { echo "[E] no .bit in $OVERLAY_DIR (did the overlay build finish?)" >&2; exit 1; }

files=()
for b in "${bits[@]}"; do
  h="${b%.bit}.hwh"
  if [[ ! -f "$h" ]]; then
    echo "[E] $b has no $(basename "$h") next to it; PYNQ needs the .hwh of the same basename" >&2
    exit 1
  fi
  files+=("$b" "$h")
done
for extra in "$OVERLAY_DIR"/timing_summary.rpt "$OVERLAY_DIR"/timing.json; do
  [[ -f "$extra" ]] && files+=("$extra")
done

if [[ "${OVERLAY_ONLY:-0}" != "1" ]]; then
  for f in gnnacc_pynq_driver.py gnnacc_ref.py block7_gnnacc.py gat_pl.py gnnacc_health.py gnnacc_emulated.py \
           gnnacc_ultra96_sanity.py gnnacc_ultra96_sanity.ipynb README.md; do
    [[ -f "$PYNQ_DIR/$f" ]] || { echo "[E] missing $PYNQ_DIR/$f" >&2; exit 1; }
    files+=("$PYNQ_DIR/$f")
  done
  if [[ "${WITH_NOTEBOOK:-0}" == "1" ]]; then
    for nb in cifar100_gat_gnnacc_pl.ipynb gat_cifar.py; do
      [[ -f "${GNNACC_DIR}/notebooks/$nb" ]] || { echo "[E] missing ${GNNACC_DIR}/notebooks/$nb" >&2; exit 1; }
      files+=("${GNNACC_DIR}/notebooks/$nb")
    done
  fi
fi

echo "[I] ${#files[@]} files -> ${USER_HOST}:${REMOTE_DIR}/"
run "$SSH" "$USER_HOST" "mkdir -p '$REMOTE_DIR'"
run "$SCP" "${files[@]}" "${USER_HOST}:${REMOTE_DIR}/"
echo "[OK] copied. On the Ultra96, in ${REMOTE_DIR}:"
echo "     python3 gnnacc_ultra96_sanity.py --overlay_dir . --bit $(basename "${bits[0]}")"
echo "     (or open gnnacc_ultra96_sanity.ipynb). If ip_dict shows only 'ps': rm -rf ~/.cache/pynq"
