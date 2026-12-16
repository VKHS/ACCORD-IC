#!/usr/bin/env bash
# extract_from_xsa.sh - pick the top-level .hwh out of a Vivado .xsa.
#
#   extract_from_xsa.sh <in.xsa> <out.hwh>        prints the chosen member name
#
# An .xsa can hold several handoffs (SmartConnect sub-designs among them). PYNQ needs the
# top-level one, which describes the processing system. Candidates are scored: a processing
# system is required (+5000), design_1.hwh / design_1_wrapper.hwh preferred (+10000 / +9000),
# members under /ip/ penalised (-2000), a gnnacc mention preferred (+1000), size breaks ties.
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "Usage: $0 <in.xsa> <out.hwh>" >&2
  exit 2
fi
XSA="$1"
OUT_HWH="$2"
[[ -f "$XSA" ]] || { echo "ERROR: XSA not found: $XSA" >&2; exit 1; }
command -v unzip >/dev/null 2>&1 || { echo "ERROR: unzip not found" >&2; exit 1; }

WORK="$(mktemp -d)"          # not TMPDIR: that variable belongs to the environment
trap 'rm -rf "$WORK"' EXIT

mapfile -t HWH_LIST < <(unzip -Z1 "$XSA" 2>/dev/null | grep -E '\.hwh$' || true)
if (( ${#HWH_LIST[@]} == 0 )); then
  echo "ERROR: no .hwh inside $XSA" >&2
  exit 1
fi

best_path=""
best_score=-999999
for p in "${HWH_LIST[@]}"; do
  bn="$(basename "$p")"
  score=0
  if [[ "$bn" == "design_1.hwh" ]]; then score=$((score + 10000))
  elif [[ "$bn" == "design_1_wrapper.hwh" ]]; then score=$((score + 9000))
  elif [[ "$bn" == *design_1*.hwh ]]; then score=$((score + 1000))
  fi
  [[ "$p" == *"/ip/"* ]] && score=$((score - 2000))
  unzip -p "$XSA" "$p" > "$WORK/cand.hwh" 2>/dev/null || continue
  if grep -qiE "zynq_ultra_ps_e|processing_system7" "$WORK/cand.hwh"; then
    score=$((score + 5000))
  else
    score=$((score - 5000))
  fi
  grep -qi "gnnacc" "$WORK/cand.hwh" && score=$((score + 1000))
  sz=$(wc -c < "$WORK/cand.hwh" | tr -d ' ')
  score=$((score + sz / 100000))
  if (( score > best_score )); then
    best_score=$score
    best_path="$p"
    cp -f "$WORK/cand.hwh" "$WORK/best.hwh"
  fi
done

if [[ -z "$best_path" ]] || ! grep -qiE "zynq_ultra_ps_e|processing_system7" "$WORK/best.hwh"; then
  echo "ERROR: no .hwh in $XSA describes a processing system. Members:" >&2
  printf '  %s\n' "${HWH_LIST[@]}" >&2
  exit 1
fi
cp -f "$WORK/best.hwh" "$OUT_HWH"
echo "$best_path"
