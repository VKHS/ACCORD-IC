#!/usr/bin/env bash
# RUN_OVERLAY.sh [Q] - Ultra96 overlay for one Q (default 8); see ultra96_overlay/README.md.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$HERE/ultra96_overlay/build_overlay.sh" "${1:-8}"
