#!/usr/bin/env bash
# FIX_PERMS.sh - restore the executable bit on the scripts of gnnacc/ (some unzip tools and
# file systems drop it; "Permission denied" on ./script.sh is the symptom).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
find "$HERE" -type f -name "*.sh" -exec chmod +x {} +
find "$HERE" -type f -name "*.py" -exec grep -lq '^#!/usr/bin/env python3' {} \; -exec chmod +x {} + 2>/dev/null || true
echo "[FIX_PERMS] done:"
ls -l "$HERE"/*.sh "$HERE"/ultra96_overlay/*.sh "$HERE"/hls/*.sh "$HERE"/tools/*.sh
