#!/usr/bin/env python3
"""Extract the per-epoch training log from a notebook's saved outputs.

Reads every stream output of a .ipynb, picks the lines the CIFAR-100 notebooks print

    Epoch 012 | loss 2.6950 | train acc 0.3370 | 10.3 min
               val acc 0.3181                      (and, in the revised notebook, more columns)

and writes one CSV row per epoch. The summary flags epochs whose validation accuracy is at the
chance level (1 / num_classes within --chance_tol) and jumps in epoch time.

  python3 notebook_log.py run.ipynb --csv run_log.csv [--classes 100]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Dict, List

EPOCH = re.compile(r"Epoch\s+(\d+)\s*\|\s*loss\s+([0-9.]+)\s*\|\s*train acc\s+([0-9.]+)\s*\|\s*([0-9.]+)\s*min")
VAL = re.compile(r"val acc\s+([0-9.]+)")


def extract(nb_path: Path) -> List[Dict[str, float]]:
    nb = json.loads(nb_path.read_text())
    lines: List[str] = []
    for cell in nb.get("cells", []):
        for out in cell.get("outputs", []):
            if out.get("output_type") == "stream":
                t = out.get("text", "")
                lines += ("".join(t) if isinstance(t, list) else t).splitlines()
    rows: List[Dict[str, float]] = []
    for line in lines:
        m = EPOCH.search(line)
        if m:
            rows.append({"epoch": int(m.group(1)), "loss": float(m.group(2)), "train_acc": float(m.group(3)),
                         "train_min": float(m.group(4))})
            continue
        m = VAL.search(line)
        if m and rows and "val_acc" not in rows[-1]:
            rows[-1]["val_acc"] = float(m.group(1))
    return rows


def summarize(rows: List[Dict[str, float]], classes: int = 100, chance_tol: float = 0.002) -> Dict[str, object]:
    val = [(r["epoch"], r["val_acc"]) for r in rows if "val_acc" in r]
    s: Dict[str, object] = {"epochs": len(rows), "epochs_with_val": len(val)}
    if val:
        best = max(val, key=lambda t: t[1])
        s.update(best_val_acc=best[1], best_epoch=best[0], last_val_acc=val[-1][1])
        chance = 1.0 / classes
        at = [e for e, v in val if abs(v - chance) <= chance_tol]
        s["chance_level"] = chance
        s["epochs_at_chance"] = at
        if at:
            s["first_epoch_at_chance"] = at[0]
    t = [r["train_min"] for r in rows]
    if len(t) > 1:
        med = sorted(t)[len(t) // 2]
        s["median_epoch_min"] = med
        s["epochs_slower_than_1p5x_median"] = [r["epoch"] for r in rows if r["train_min"] > 1.5 * med]
    return s


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    ap.add_argument("notebook", type=Path)
    ap.add_argument("--csv", type=Path, default=None)
    ap.add_argument("--classes", type=int, default=100)
    ap.add_argument("--chance_tol", type=float, default=0.002)
    args = ap.parse_args(argv)
    rows = extract(args.notebook)
    if not rows:
        print("no epoch lines found", file=sys.stderr)
        return 1
    if args.csv:
        keys = ["epoch", "loss", "train_acc", "train_min", "val_acc"]
        with args.csv.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            for r in rows:
                w.writerow({k: r.get(k, "") for k in keys})
    print(json.dumps(summarize(rows, args.classes, args.chance_tol), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
