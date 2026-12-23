#!/usr/bin/env python3
"""Synthesis estimate of the relation-path shell with Yosys (synth_xilinx for UltraScale+).

    python3 hw/synth/run.py              synthesise, print the cells per block
    python3 hw/synth/run.py --check      ... and compare with ledger/rtl_synth.json
    python3 hw/synth/run.py --write      ... and rewrite ledger/rtl_synth.json

What this is: the cells Yosys maps the shell to at the anchor parameters, block by block. It answers three questions without a vendor tool: does the RTL
synthesise, do its memories become block RAM, and which block costs what.

What this is not: a Vivado result. There is no placement, no routing and no timing; Vivado maps the same RTL
differently, and the two HLS IPs, which hold most of the logic of the design, are not part of the shell. The
utilisation of the overlay is what hw/pl/accord_overlay.tcl reports after implementation.

Tools: ``yosys`` if it is on the path, else the YoWASP build (``pip install yowasp-yosys``).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RTL = ["accord_axis_fifo.v", "accord_tdp_ram.v", "accord_probe.v", "accord_deadline_timer.v", "accord_pl_shell.v"]
LEDGER = ROOT / "ledger" / "rtl_synth.json"
LAYER = {"base_fifo": "base path", "out_fifo": "base path", "evidence_fifo": "speculative", "witness_fifo": "speculative",
         "payload_buffer": "speculative", "deadline_timer": "trusted", "probe": "observer"}
KINDS = {"lut": r"LUT[1-6]$", "ff": r"FD[RSCP]E$", "carry": r"CARRY[48]$", "bram36": r"RAMB36", "bram18": r"RAMB18",
         "lutram": r"RAM\d+[MX]\d*|RAM\d+X\d+[SD]"}


def yosys() -> str | None:
    return next((t for t in ("yosys", "yowasp-yosys") if shutil.which(t)), None)


def count(cells: dict) -> dict:
    out = {k: sum(n for t, n in cells.items() if re.match(pat, t)) for k, pat in KINDS.items()}
    out["other"] = {t: n for t, n in sorted(cells.items()) if not t.startswith("$") and "accord_" not in t
                    and not any(re.match(p, t) for p in KINDS.values()) and t not in ("BUFG", "INV")}
    return out


def synthesise(build: Path, family: str) -> dict:
    build.mkdir(parents=True, exist_ok=True)
    rel = build.relative_to(ROOT)
    script = build / "synth.ys"
    script.write_text("\n".join([
        "read_verilog -sv " + " ".join(f"hw/rtl/{f}" for f in RTL),
        f"synth_xilinx -family {family} -top accord_pl_shell -noiopad",
        f"tee -q -o {rel}/stat.json stat -json",
        f"write_json {rel}/netlist.json",
    ]) + "\n")
    p = subprocess.run([yosys(), "-q", "-s", str(script.relative_to(ROOT))], cwd=ROOT, capture_output=True, text=True)
    (build / "synth.log").write_text(p.stdout + p.stderr)
    if p.returncode != 0:
        raise RuntimeError(f"yosys failed; see {build / 'synth.log'}")
    stat = json.loads((build / "stat.json").read_text())
    net = json.loads((build / "netlist.json").read_text())["modules"]
    top = net["accord_pl_shell"]["cells"]
    mods = {k.lstrip("\\"): v for k, v in stat["modules"].items()}
    blocks = {}
    for inst in LAYER:
        cells = mods[top[inst]["type"]]["num_cells_by_type"]
        blocks[inst] = dict(layer=LAYER[inst], **count(cells))
    glue = count({t: n for t, n in mods["accord_pl_shell"]["num_cells_by_type"].items() if "accord_" not in t})
    total = count(stat["design"]["num_cells_by_type"])
    ver = subprocess.run([yosys(), "-V"], capture_output=True, text=True).stdout.split("(")[0].strip()
    return {"tool": ver, "flow": f"synth_xilinx -family {family}; no placement, routing or timing; not a Vivado result",
            "blocks": blocks, "top_level_glue": glue, "total": total}


def table(res: dict) -> str:
    rows = ["block            layer         LUT    FF  carry  BRAM36  BRAM18  LUT-RAM"]
    for name, b in list(res["blocks"].items()) + [("total", dict(layer="", **res["total"]))]:
        rows.append(f"{name:16} {b['layer']:12} {b['lut']:5} {b['ff']:5} {b['carry']:6} {b['bram36']:7} {b['bram18']:7} {b['lutram']:8}")
    return "\n".join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--family", default="xcup", help="Yosys device family (xcup: UltraScale+, the Ultra96-V2's ZU3EG)")
    ap.add_argument("--build", type=Path, default=ROOT / "build" / "synth")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    if yosys() is None:
        print("missing: yosys (pip install yowasp-yosys)", file=sys.stderr)
        return 2
    res = synthesise(args.build.resolve(), args.family)
    print(table(res))
    print(f"({res['tool']}; {res['flow']})")
    ok = True
    if args.write:
        LEDGER.write_text(json.dumps(res, indent=1) + "\n")
        print(f"wrote {LEDGER.relative_to(ROOT)}")
    if args.check:
        want = json.loads(LEDGER.read_text())
        if want["tool"] != res["tool"]:
            print(f"the ledger was written with {want['tool']}, this is {res['tool']}: cell counts are not compared")
            ok = all(res["blocks"][b][k] == want["blocks"][b][k] for b in res["blocks"] for k in ("bram36", "bram18"))
        else:
            ok = res == want
        print("equals ledger/rtl_synth.json" if ok else "differs from ledger/rtl_synth.json")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
