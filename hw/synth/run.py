#!/usr/bin/env python3
"""Synthesis estimate of the relation path with Yosys (synth_xilinx for UltraScale+).

    python3 hw/synth/run.py              synthesise the shell, print the cells per block (seconds)
    python3 hw/synth/run.py --path       the two generated IPs as well (hw/gen): about ten minutes
    python3 hw/synth/run.py --check      ... and compare with ledger/rtl_synth.json
    python3 hw/synth/run.py --write      ... and rewrite ledger/rtl_synth.json

What this is: the cells Yosys maps the design to at the anchor parameters, block by block. It answers three
questions without a vendor tool: does the RTL synthesise, do its memories become block RAM, and which block costs
what. With ``--path`` it is hw/rtl/accord_path.v without its address decoder (46 LUTs; the interconnect does that work in
the block design), and says how much of the ZU3EG that is.

What this is not: a Vivado result. There is no placement, no routing and no timing, and Vivado maps the same RTL
differently. The two IPs are what the open HLS tool generates; Vitis HLS makes other RTL from the same sources. The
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RTL = ["accord_axis_fifo.v", "accord_tdp_ram.v", "accord_probe.v", "accord_deadline_timer.v", "accord_pl_shell.v"]
LEDGER = ROOT / "ledger" / "rtl_synth.json"
GEN = ROOT / "hw" / "gen"
IPS = {"producer": "speculative", "checker": "trusted"}
DEVICE = {"part": "xczu3eg (Ultra96-V2)", "lut": 70560, "ff": 141120, "bram36": 216, "dsp": 360}
LAYER = {"base_fifo": "base path", "out_fifo": "base path", "evidence_fifo": "speculative", "witness_fifo": "speculative",
         "payload_buffer": "speculative", "deadline_timer": "trusted", "probe": "observer"}
KINDS = {"lut": r"LUT[1-6]$", "ff": r"FD[RSCP]E$", "carry": r"CARRY[48]$", "bram36": r"RAMB36", "bram18": r"RAMB18",
         "lutram": r"RAM\d+[MX]\d*|RAM\d+X\d+[SD]"}
KINDS_IP = dict(KINDS, dsp=r"DSP48")


def yosys() -> str | None:
    return next((t for t in ("yosys", "yowasp-yosys") if shutil.which(t)), None)


def count(cells: dict, kinds: dict = KINDS) -> dict:
    out = {k: sum(n for t, n in cells.items() if re.match(pat, t)) for k, pat in kinds.items()}
    out["other"] = {t: n for t, n in sorted(cells.items()) if not t.startswith("$") and "accord_" not in t
                    and not any(re.match(p, t) for p in kinds.values()) and t not in ("BUFG", "INV")}
    return out


def synthesise_ip(which: str, build: Path, family: str) -> dict:
    """One generated IP with its wrapper and its register block, flattened. The run is in a directory of its own, where
    the initial contents of the memories lie."""
    if build.exists():
        shutil.rmtree(build)
    build.mkdir(parents=True)
    for f in [*GEN.glob("*.mem"), GEN / f"accord_{which}_hls.v", GEN / "accord_hls_lib.v",
              ROOT / "hw" / "rtl" / f"accord_{which}_ip.v", ROOT / "hw" / "rtl" / "accord_ip_regs.v"]:
        shutil.copy(f, build)
    (build / "synth.ys").write_text("\n".join([
        f"read_verilog -defer -sv accord_{which}_ip.v accord_ip_regs.v accord_{which}_hls.v accord_hls_lib.v",
        f"hierarchy -top accord_{which}_ip",
        f"synth_xilinx -family {family} -top accord_{which}_ip -flatten -noiopad",
        "tee -q -o stat.json stat -json",
    ]) + "\n")
    p = subprocess.run([yosys(), "-q", "-s", "synth.ys"], cwd=build, capture_output=True, text=True)
    (build / "synth.log").write_text(p.stdout + p.stderr)
    if p.returncode != 0:
        raise RuntimeError(f"yosys failed on the {which} IP; see {build / 'synth.log'}")
    return dict(layer=IPS[which], **count(json.loads((build / "stat.json").read_text())["design"]["num_cells_by_type"], KINDS_IP))


def synthesise_path(build: Path, family: str) -> dict:
    """Both IPs, and with the shell the whole path in shares of the device."""
    with ThreadPoolExecutor(len(IPS)) as pool:
        ips = dict(zip(IPS, pool.map(lambda w: synthesise_ip(w, build / f"ip_{w}", family), IPS)))
    return {"generated_for": json.loads((GEN / "manifest.json").read_text())["contract"], "blocks": ips, "device": DEVICE}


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


def whole(res: dict) -> dict:
    """The shell and the two IPs together."""
    parts = [res["total"], *res["path"]["blocks"].values()]
    return {k: sum(p.get(k, 0) for p in parts) for k in KINDS_IP}


def table(res: dict) -> str:
    rows = ["block            layer          LUT     FF  carry  BRAM36  BRAM18  LUT-RAM  DSP"]
    lines = list(res["blocks"].items()) + [("shell", dict(layer="", **res["total"]))]
    if "path" in res:
        lines += list(res["path"]["blocks"].items()) + [("complete path", dict(layer="", **whole(res)))]
    for name, b in lines:
        rows.append(f"{name:16} {b['layer']:12} {b['lut']:6} {b['ff']:6} {b['carry']:6} {b['bram36']:7} {b['bram18']:7} {b['lutram']:8} {b.get('dsp', 0):4}")
    if "path" in res:
        w, d = whole(res), res["path"]["device"]
        rows.append(f"share of the {d['part']}: {100 * w['lut'] / d['lut']:.0f} % of the LUTs, {100 * w['ff'] / d['ff']:.0f} % of the flip-flops, "
                    f"{100 * (w['bram36'] + w['bram18'] / 2) / d['bram36']:.0f} % of the block RAM, {100 * w['dsp'] / d['dsp']:.0f} % of the DSP blocks")
    return "\n".join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--family", default="xcup", help="Yosys device family (xcup: UltraScale+, the Ultra96-V2's ZU3EG)")
    ap.add_argument("--build", type=Path, default=ROOT / "build" / "synth")
    ap.add_argument("--path", action="store_true", help="also the two generated IPs (about ten minutes)")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    if yosys() is None:
        print("missing: yosys (pip install yowasp-yosys)", file=sys.stderr)
        return 2
    res = synthesise(args.build.resolve(), args.family)
    old = json.loads(LEDGER.read_text()) if LEDGER.is_file() else {}
    if args.path:
        res["path"] = synthesise_path(args.build.resolve(), args.family)
    elif "path" in old and (args.write or args.check):          # recorded with --path; not computed again here
        res["path"] = old["path"]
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
