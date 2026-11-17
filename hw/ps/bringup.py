#!/usr/bin/env python3
"""Hardware-in-the-loop equivalence check on the board (PYNQ).

Loads the bitstream, drives recorded frames through the three IPs with ``accord.pynq_engine.PynqEngine``,
drives the same frames through the reference model (``accord.driver.SoftEngine``) and compares, frame by
frame, the visible logits, the requested and committed degrees, the committed sets and the checker's
verdict reasons. Any difference is reported; the exit status is 1 if there is one.

The frames file is the ``calib.npz`` format of ``python -m accord.train.cli export`` (H, zB, y), written
for the split to be checked. The evidence is computed here by the software trunk (accord.evidence.trunk), a
stand-in for the PL trunk block. The register maps are those parsed from the headers Vitis HLS generated
for the three IPs (``python -m accord.regmap xaccord_<ip>_hw.h``).

    python hw/ps/bringup.py --bit accord.bit --contract contract.json --regmaps regmaps/ \
        --frames calib.npz --n 1000 --out bringup.json

Not run in the environment this file was written in (no board, no PYNQ).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from accord.contract import Contract
from accord.driver import SoftEngine, run_frame
from accord.evidence import trunk
from accord.pynq_engine import PynqEngine


def compare(a, b) -> list[str]:
    diffs = []
    if not np.array_equal(a.z, b.z):
        diffs.append("z")
    if not np.array_equal(a.R, b.R):
        diffs.append("R")
    if a.exit != b.exit or a.c_commit != b.c_commit:
        diffs.append("exit/c_commit")
    if not a.exit:
        if not np.array_equal(a.Rhat, b.Rhat):
            diffs.append("Rhat")
        if a.committed != b.committed:
            diffs.append("committed")
        if a.verdicts != b.verdicts:
            diffs.append("verdicts")
    return diffs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bit", required=True)
    ap.add_argument("--contract", required=True)
    ap.add_argument("--regmaps", required=True, help="directory with sidecar.json, checker.json, gate.json")
    ap.add_argument("--frames", required=True)
    ap.add_argument("--n", type=int, default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)

    from pynq import Overlay
    c = Contract.from_json(Path(a.contract).read_text())
    regmaps = {k: json.loads((Path(a.regmaps) / f"{k}.json").read_text()) for k in ("sidecar", "checker", "gate")}
    board = PynqEngine(Overlay(a.bit), c, regmaps)
    with np.load(a.frames) as f:
        H, zB, y = f["H"], f["zB"], f["y"]
    n = len(y) if a.n is None else min(a.n, len(y))

    report = dict(frames=n, mismatches=[], commits=0, exits=0, refusals=0, correct=0)
    for i in range(n):
        ev = trunk(c, H[i], frame=i + 1, epoch=(i % 7) + 1)
        got = run_frame(board, c, zB[i], ev)
        ref = run_frame(SoftEngine(c), c, zB[i], ev)
        d = compare(got, ref)
        if d:
            report["mismatches"].append(dict(frame=i, differs=d))
        report["commits"] += int(got.c_commit)
        report["exits"] += int(got.exit)
        report["refusals"] += sum(v == "refused" for v in got.verdicts.values())
        report["correct"] += int(int(np.argmax(got.z)) == int(y[i]))
    text = json.dumps(report, indent=1)
    if a.out:
        Path(a.out).write_text(text + "\n")
    print(text)
    return 1 if report["mismatches"] else 0


if __name__ == "__main__":
    sys.exit(main())
