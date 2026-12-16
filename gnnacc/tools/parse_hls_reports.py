#!/usr/bin/env python3
"""Summarise Vitis HLS C-synthesis reports: target/estimated clock, latency, interval, resources.

  python3 parse_hls_reports.py --work_dir gnnacc_q8 [--csv gnnacc_q8_resources.csv]
  python3 parse_hls_reports.py --report path/to/csynth.xml

Reports are looked for under <work_dir>/hls/syn/report/ (and, failing that, anywhere below
<work_dir>). The XML report (csynth.xml / <top>_csynth.xml) is read first; the text report
(<top>_csynth.rpt, then csynth.rpt) is the fallback, parsed by its table headers rather than by
fixed positions.

Latency of the gnnacc top level depends on the data (loops with run-time bounds); C synthesis
then reports it as "?" or from the LOOP_TRIPCOUNT hints, which are bounds, not the latency of a
real call. Such values are returned as None (or the report's number) and must not be quoted as
the kernel's latency. The parsers follow the layout of the Vitis HLS reports; check the first
output against the report itself when moving to a new tool version.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import List, Optional

RESOURCES = ("BRAM_18K", "DSP", "FF", "LUT", "URAM")


@dataclass
class CsynthSummary:
    report_path: str
    top: Optional[str] = None
    part: Optional[str] = None
    clock_target_ns: Optional[float] = None
    clock_estimated_ns: Optional[float] = None
    estimated_fmax_mhz: Optional[float] = None
    latency_min: Optional[int] = None
    latency_max: Optional[int] = None
    interval_min: Optional[int] = None
    interval_max: Optional[int] = None
    bram_18k: Optional[int] = None
    dsp: Optional[int] = None
    ff: Optional[int] = None
    lut: Optional[int] = None
    uram: Optional[int] = None
    avail_bram_18k: Optional[int] = None
    avail_dsp: Optional[int] = None
    avail_ff: Optional[int] = None
    avail_lut: Optional[int] = None
    avail_uram: Optional[int] = None


def _int(s) -> Optional[int]:
    try:
        return int(str(s).strip())
    except (TypeError, ValueError):
        return None


def _float(s) -> Optional[float]:
    try:
        return float(re.sub(r"[^0-9.eE+-]", "", str(s)))
    except (TypeError, ValueError):
        return None


def _text(root, path) -> Optional[str]:
    el = root.find(path)
    return el.text.strip() if el is not None and el.text is not None else None


def parse_csynth_xml(path: Path) -> CsynthSummary:
    root = ET.parse(path).getroot()
    s = CsynthSummary(report_path=str(path))
    s.top = _text(root, ".//UserAssignments/TopModelName")
    s.part = _text(root, ".//UserAssignments/Part")
    s.clock_target_ns = _float(_text(root, ".//UserAssignments/TargetClockPeriod"))
    s.clock_estimated_ns = _float(_text(root, ".//PerformanceEstimates/SummaryOfTimingAnalysis/EstimatedClockPeriod"))
    lat = ".//PerformanceEstimates/SummaryOfOverallLatency/"
    s.latency_min = _int(_text(root, lat + "Best-caseLatency"))
    s.latency_max = _int(_text(root, lat + "Worst-caseLatency"))
    s.interval_min = _int(_text(root, lat + "Interval-min"))
    s.interval_max = _int(_text(root, lat + "Interval-max"))
    for r in RESOURCES:
        setattr(s, r.lower(), _int(_text(root, f".//AreaEstimates/Resources/{r}")))
        setattr(s, "avail_" + r.lower(), _int(_text(root, f".//AreaEstimates/AvailableResources/{r}")))
    _fmax(s)
    return s


def _cells(line: str) -> List[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_csynth_rpt(path: Path) -> CsynthSummary:
    txt = path.read_text(errors="ignore")
    lines = txt.splitlines()
    s = CsynthSummary(report_path=str(path))
    m = (re.search(r"Report for '([^']+)'", txt) or re.search(r"\*\s*(?:Top Function|Top)\s*:\s*(\S+)", txt))
    s.top = m.group(1) if m else None
    m = re.search(r"\*\s*Target device\s*:\s*(\S+)", txt)
    s.part = m.group(1) if m else None
    for i, line in enumerate(lines):
        cells = _cells(line) if line.lstrip().startswith("|") else []
        if cells and cells[0] == "Clock" and "Target" in cells and "Estimated" in cells:
            ti, ei = cells.index("Target"), cells.index("Estimated")
            for row in lines[i + 1:i + 6]:
                rc = _cells(row) if row.lstrip().startswith("|") else []
                if rc and rc[0] and not rc[0].startswith("-"):
                    s.clock_target_ns, s.clock_estimated_ns = _float(rc[ti]), _float(rc[ei])
                    break
        if cells and "Latency (cycles)" in cells[0]:
            # two header lines, then the numbers: min | max | abs min | abs max | II min | II max | type
            for row in lines[i + 2:i + 6]:
                rc = _cells(row) if row.lstrip().startswith("|") else []
                if len(rc) >= 6:
                    s.latency_min, s.latency_max = _int(rc[0]), _int(rc[1])
                    s.interval_min, s.interval_max = _int(rc[4]), _int(rc[5])
                    break
        if cells and cells[0] == "Name" and "BRAM_18K" in cells and s.lut is None:
            idx = {r: cells.index(r) for r in RESOURCES if r in cells}
            for row in lines[i + 1:]:
                rc = _cells(row) if row.lstrip().startswith("|") else []
                if not rc:
                    continue
                if rc[0] == "Total":
                    for r, k in idx.items():
                        setattr(s, r.lower(), _int(rc[k]))
                elif rc[0] == "Available":
                    for r, k in idx.items():
                        setattr(s, "avail_" + r.lower(), _int(rc[k]))
                    break
    _fmax(s)
    return s


def _fmax(s: CsynthSummary) -> None:
    if s.clock_estimated_ns:
        s.estimated_fmax_mhz = round(1000.0 / s.clock_estimated_ns, 2)


def find_reports(work_dir: Path) -> List[Path]:
    """Top-level synthesis report(s) of a Vitis work directory (XML preferred)."""
    cands = []
    for base in (work_dir / "hls" / "syn" / "report", work_dir):
        if base.is_dir():
            for pat in ("csynth.xml", "*_csynth.xml", "csynth.rpt", "*_csynth.rpt"):
                cands += sorted(base.rglob(pat) if base == work_dir else base.glob(pat))
        if cands:
            break
    xml = [p for p in cands if p.suffix == ".xml"]
    top_xml = [p for p in xml if p.name == "csynth.xml"] or [p for p in xml if p.name.startswith("gnnacc_csynth")]
    if top_xml:
        return top_xml[:1]
    rpt = [p for p in cands if p.suffix == ".rpt"]
    # <top>_csynth.rpt has the classic tables this parser reads; newer tools also write a
    # csynth.rpt "Synthesis Summary" with another layout, used only when nothing else exists.
    top_rpt = [p for p in rpt if p.name.startswith("gnnacc_csynth")] or [p for p in rpt if p.name == "csynth.rpt"]
    return top_rpt[:1] or (xml + rpt)[:1]


def parse_any(path: Path) -> CsynthSummary:
    return parse_csynth_xml(path) if path.suffix == ".xml" else parse_csynth_rpt(path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--work_dir", type=Path, default=None, help="Vitis HLS work_dir (default: gnnacc)")
    g.add_argument("--report", type=Path, default=None, help="a csynth.xml or csynth.rpt file")
    ap.add_argument("--csv", type=Path, default=None, help="optional CSV output path")
    args = ap.parse_args(argv)
    if args.report:
        reports = [args.report] if args.report.is_file() else []
    else:
        reports = find_reports(args.work_dir or Path("gnnacc"))
    if not reports:
        print(f"ERROR: no csynth report under {args.work_dir or args.report}", file=sys.stderr)
        return 2
    rows = [parse_any(p) for p in reports]
    for s in rows:
        print("=" * 72)
        print(Path(s.report_path).name, f"(top {s.top}, part {s.part})")
        if s.clock_target_ns:
            print(f"clock: target {s.clock_target_ns} ns, estimated {s.clock_estimated_ns} ns"
                  + (f" (~{s.estimated_fmax_mhz} MHz)" if s.estimated_fmax_mhz else ""))
        def rng(a, b):
            return f"{'?' if a is None else a} .. {'?' if b is None else b}"
        print("latency (cycles):", rng(s.latency_min, s.latency_max), "| interval:", rng(s.interval_min, s.interval_max),
              "(data-dependent loops: '?' or tripcount bounds, not a measured latency)")
        for r in RESOURCES:
            used, avail = getattr(s, r.lower()), getattr(s, "avail_" + r.lower())
            pct = f" ({100 * used / avail:.1f}%)" if used is not None and avail else ""
            print(f"  {r:9s} {used}{'' if avail is None else f' of {avail}'}{pct}")
    if args.csv:
        with args.csv.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=[fl.name for fl in fields(CsynthSummary)])
            w.writeheader()
            for s in rows:
                w.writerow(asdict(s))
        print(f"\nWrote CSV: {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
