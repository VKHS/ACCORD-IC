#!/usr/bin/env python3
"""Combine the synthesis summaries of a Q sweep into one CSV.

Two kinds of input (both may be given):
  * CSV files written by parse_hls_reports.py (--inputs / --input / --glob), as before;
  * Vitis work directories (--work_dirs gnnacc_q1 gnnacc_q2 ...), whose reports are parsed here.

  python3 collect_sweep_resources.py --work_dirs gnnacc_q1 gnnacc_q2 gnnacc_q4 gnnacc_q8 --out sweep.csv
  python3 collect_sweep_resources.py --inputs gnnacc_q*_resources.csv --add_tag --out all.csv

--add_tag adds a "tag" column (q1, q2, ...) inferred from each input's path. --csv is accepted as
another name for --out.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parse_hls_reports as phr  # noqa: E402


def infer_tag(path: Path) -> str:
    m = re.search(r"(?:^|[/_])q(\d+)(?:[_/.]|$)", path.as_posix())
    return f"q{m.group(1)}" if m else ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    ap.add_argument("--input", help="one input CSV (kept for older usage)")
    ap.add_argument("--inputs", nargs="+", default=[], help="input CSV files")
    ap.add_argument("--glob", help="glob pattern for input CSV files")
    ap.add_argument("--work_dirs", nargs="+", default=[], help="Vitis HLS work directories to parse")
    ap.add_argument("--out", "--csv", dest="out", required=True, help="output CSV path")
    ap.add_argument("--add_tag", action="store_true", help="add a tag column inferred from each path")
    args = ap.parse_args(argv)

    rows: List[Dict[str, str]] = []
    fieldnames: List[str] = []
    csvs = ([Path(args.input)] if args.input else []) + [Path(p) for p in args.inputs]
    if args.glob:
        csvs += sorted(Path(".").glob(args.glob))
    seen = set()
    for p in csvs:
        if p.as_posix() in seen:
            continue
        seen.add(p.as_posix())
        if not p.is_file():
            print(f"[collect] WARNING: missing input {p}", file=sys.stderr)
            continue
        with p.open(newline="", encoding="utf-8") as f:
            r = csv.DictReader(f)
            for row in r:
                row = dict(row)
                if args.add_tag:
                    row.setdefault("tag", infer_tag(p))
                rows.append(row)
            for k in r.fieldnames or []:
                if k not in fieldnames:
                    fieldnames.append(k)
    for wd in map(Path, args.work_dirs):
        reports = phr.find_reports(wd)
        if not reports:
            print(f"[collect] WARNING: no csynth report under {wd}", file=sys.stderr)
            continue
        row = {k: ("" if v is None else str(v)) for k, v in asdict(phr.parse_any(reports[0])).items()}
        row["tag"] = infer_tag(wd) or wd.name
        rows.append(row)
        for k in row:
            if k not in fieldnames:
                fieldnames.append(k)
    if not rows:
        print("[collect] ERROR: no input rows (use --inputs / --input / --glob / --work_dirs)", file=sys.stderr)
        return 2
    if "tag" in fieldnames:
        fieldnames.remove("tag")
        fieldnames.insert(0, "tag")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fieldnames})
    print(f"[collect] wrote {len(rows)} rows to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
