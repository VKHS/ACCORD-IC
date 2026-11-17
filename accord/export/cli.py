"""Build the frozen contract of a trained model.

    python -m accord.export.cli --qparams qparams.npz --calib calib.npz --out contract.json

``calib.npz`` holds the held-out calibration split: ``H`` (n, N, D) lattices, ``zB`` (n, ncls) base
logits and ``y`` (n,) labels, all integer, written by ``accord.train.cli export``. The output is the
manifest that contract/gen_contract.py turns into hls/include/accord_contract.h, plus a JSON report of
statistics of the calibration split (not test-set results).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .calibrate import build_contract
from .qparams import load_qparams


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--qparams", type=Path, required=True)
    ap.add_argument("--calib", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True, help="contract manifest (JSON)")
    ap.add_argument("--report", type=Path, default=None, help="calibration report (JSON)")
    ap.add_argument("--target-precision", type=float, default=0.99,
                    help="required correctness of the frames that exit through the base engine")
    ap.add_argument("--out-quantile", type=float, default=1.0)
    args = ap.parse_args(argv)

    qp = load_qparams(args.qparams)
    with np.load(args.calib) as f:
        H, zB, y = f["H"], f["zB"], f["y"]
    c, report = build_contract(qp, H, zB, y, target_precision=args.target_precision,
                               out_quantile=args.out_quantile)
    args.out.write_text(c.to_json())
    rpt = args.report or args.out.with_suffix(".report.json")
    rpt.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    print(f"wrote {args.out} (digest {c.digest()}) and {rpt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
