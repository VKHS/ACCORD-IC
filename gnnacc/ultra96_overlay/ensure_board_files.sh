#!/usr/bin/env bash
# ensure_board_files.sh - make the Ultra96-V2 Vivado board definition available.
#
# create_overlay.tcl sets the board_part and applies the board preset (DDR, MIO, PL clocks,
# PS-PL AXI ports); without the board files Vivado finds no Ultra96 board_part. This script
# clones Avnet's board definitions (https://github.com/Avnet/bdf) into
# ultra96_overlay/board_files/bdf, once. BDF_URL overrides the source; an existing folder is
# left as it is.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BOARD_ROOT="${SCRIPT_DIR}/board_files"
BDF_DIR="${BOARD_ROOT}/bdf"
BDF_URL="${BDF_URL:-https://github.com/Avnet/bdf.git}"

if [[ -d "${BDF_DIR}" ]]; then
  echo "INFO: Ultra96 board files present: ${BDF_DIR}"
  exit 0
fi
mkdir -p "${BOARD_ROOT}"
echo "INFO: fetching the Avnet board definitions into ${BDF_DIR}"

if command -v git >/dev/null 2>&1; then
  if ! git clone --depth 1 "${BDF_URL}" "${BDF_DIR}"; then
    rm -rf "${BDF_DIR}"
    echo "ERROR: git clone of ${BDF_URL} failed. Without network, copy the ultra96v2 board folder" >&2
    echo "       into ${BDF_DIR}/ (or into Vivado's board store) and run the build again." >&2
    exit 1
  fi
else
  ZIP_URL="https://github.com/Avnet/bdf/archive/refs/heads/master.zip"
  TMP_ZIP="${BOARD_ROOT}/bdf_master.zip"
  if command -v wget >/dev/null 2>&1; then wget -O "${TMP_ZIP}" "${ZIP_URL}"
  elif command -v curl >/dev/null 2>&1; then curl -L -o "${TMP_ZIP}" "${ZIP_URL}"
  else echo "ERROR: need git, wget or curl to fetch the board files" >&2; exit 1
  fi
  command -v unzip >/dev/null 2>&1 || { echo "ERROR: unzip not found" >&2; exit 1; }
  unzip -q "${TMP_ZIP}" -d "${BOARD_ROOT}"
  EXTRACTED="$(find "${BOARD_ROOT}" -maxdepth 1 -type d -name 'bdf-*' | head -n 1 || true)"
  [[ -n "${EXTRACTED}" ]] || { echo "ERROR: no bdf-* folder after unzip" >&2; exit 1; }
  mv "${EXTRACTED}" "${BDF_DIR}"
  rm -f "${TMP_ZIP}"
fi
echo "INFO: board files ready: ${BDF_DIR}"
