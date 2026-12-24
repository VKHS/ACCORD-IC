#!/usr/bin/env python3
"""The overlay for the PYNQ-Z2, from Verilog to a bitstream with open tools: Yosys, nextpnr, Project X-Ray.

    python3 hw/pynq_z2/build.py                     synthesis, place and route, bitstream: build/pynq_z2
    python3 hw/pynq_z2/build.py --seeds 4           place with four seeds and keep the fastest result
    python3 hw/pynq_z2/build.py --contract my.json --gen build/bambu/my/verilog --out build/my_z2
    python3 hw/pynq_z2/build.py --write             and replace hw/pynq_z2/overlay and ledger/pynq_z2.json

The result is a folder with what the board needs (accord/zynq.py, PynqZ2):

    accord.bit       the bitstream
    contract.json    the contract the logic was made for
    overlay.json     clock, tools, seed, cells and digests

The clock is the fastest one the PS can make (1000 MHz divided by two integers) that the routed design meets with a margin.
The timing is that of nextpnr, whose delays were measured by the Project X-Ray community; it is not a report of the vendor's
tools.

Tools: yosys on the path, and OPENXC7 naming the folder that hw/pynq_z2/toolchain.sh has made. It holds nextpnr at the version
used here, fasm2frames, xc7frames2bit and the database of the chip.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from accord import rtl, shell                                                # noqa: E402
from accord.contract import Contract                                         # noqa: E402
from accord.zynq import DESIGN                                               # noqa: E402

PART, FAMILY, TOP = "xc7z020clg400-1", "zynq7", "accord_pynq_z2"
LEDGER = ROOT / "ledger" / "pynq_z2.json"
PNR = "nextpnr-himbaechel-xilinx"
KEEP = ("accord_producer_ip", "accord_checker_ip", "accord_pl_shell", "accord_axil_decoder", "accord_dma", "accord_gp_bridge")
CLOCKS = sorted({1000 / (a * b) for a in range(1, 64) for b in range(1, 64)})     # MHz: what FCLK0 can be
MARGIN = 1.10                                                                # the routed design is faster than its clock by this much


def tool(name: str) -> str | None:
    home = os.environ.get("OPENXC7")
    if home and (Path(home) / "bin" / name).is_file():
        return str(Path(home) / "bin" / name)
    return shutil.which(name)


def missing() -> list[str]:
    return [t for t in ("yosys", PNR, "fasm2frames", "xc7frames2bit") if tool(t) is None]


def database() -> Path:
    """The Project X-Ray database of the family, beside the tools."""
    db = Path(tool(PNR)).resolve().parents[1] / "prjxray-db" / FAMILY
    if not (db / PART / "part.yaml").is_file():
        raise SystemExit(f"no Project X-Ray database for {PART} in {db}")
    return db


def run(cmd: list, log: Path, cwd: Path, out: Path | None = None) -> None:
    with open(log, "w", encoding="utf-8") as f:
        r = subprocess.run([str(c) for c in cmd], cwd=cwd, stdout=open(out, "w") if out else f, stderr=f)
    if r.returncode != 0:
        raise RuntimeError(f"{Path(str(cmd[0])).name} failed, see {log}:\n" + "\n".join(log.read_text(errors="replace").splitlines()[-12:]))


# LUT mapping for the fewest LUTs. Yosys maps for speed by default; here the routing decides, and fewer LUTs need fewer wires.
AREA = "+&scorr;&sweep;&dc2;&dch,-f,-r;&ps;&if,{W},-a,-K,6;&mfs"


def synthesise(c: Contract, gen: Path, out: Path) -> None:
    """Yosys, every block of the design by itself, so that a cell keeps the name of the block it belongs to."""
    for m in gen.glob("*.mem"):
        shutil.copy(m, out)
    files = [HERE / f"{TOP}.v", *(rtl.RTL / f for f in DESIGN), *(gen / f for f in rtl.GENERATED)]
    p = " ".join(f"-set {k} {v}" for k, v in shell.parameters(c).items())
    (out / "synth.ys").write_text("\n".join([
        "read_verilog -defer -sv " + " ".join(str(f) for f in files),
        f"chparam {p} accord_zynq",
        f"hierarchy -top {TOP}",
        *(f"setattr -mod -set keep_hierarchy 1 *{m}*" for m in KEEP),
        f"scratchpad -set abc9.script {AREA}",
        f"synth_xilinx -family xc7 -abc9 -flatten -top {TOP}",
        "setattr -mod -unset keep_hierarchy *",
        "flatten",
        "opt_clean -purge",
        "tee -q -o cells.json stat -json",
        f"write_json {TOP}.json"]) + "\n")
    run([tool("yosys"), "-q", "-s", "synth.ys"], out / "synth.log", out)


def place_and_route(out: Path, seed: int, mhz: float, more: list[str] = ()) -> dict:
    """nextpnr, with carry chains in both slices of a tile, and every hold violation it finds repaired."""
    where = out / f"seed_{seed}"
    where.mkdir(exist_ok=True)
    t0 = time.time()
    run([tool(PNR), "--device", PART, "--json", out / f"{TOP}.json", "-o", f"xdc={HERE / 'pynq_z2.xdc'}",
         "-o", f"fasm={where / 'overlay.fasm'}", "-o", f"placement={where / 'placement.json'}", "--report", where / "report.json",
         "--placer", "static", "--router", "router2", "-o", "carry-both-slices=1", "-o", "hold-fix",
         "--seed", seed, "--freq", f"{mhz:g}", "--timing-allow-fail", "-l", where / "pnr.log", "-q", *more], where / "pnr.err", out)
    report = json.loads((where / "report.json").read_text())
    return {"seed": seed, "fmax_mhz": round(min(c["achieved"] for c in report["fmax"].values()), 2), "seconds": round(time.time() - t0),
            "use": {k: (v["used"], v["available"]) for k, v in report["utilization"].items() if v["used"]}}


def with_plain_header(bit: bytes, contract: str) -> bytes:
    """xc7frames2bit puts the path of its input and the time into the header, so no two files are alike. This header says what
    the file is, and the same sources and tools give the same file."""
    end = 2 + int.from_bytes(bit[:2], "big") + 2                             # what every file begins with
    data = end
    while bit[data] != ord("e"):                                             # design, part, date, time; e is the configuration
        data += 3 + int.from_bytes(bit[data + 1:data + 3], "big")
    head = bit[:end]
    for key, text in (("a", f"{TOP};contract={contract};Generator=openXC7"), ("b", PART), ("c", "1980/01/01"), ("d", "00:00:00")):
        head += key.encode() + (len(text) + 1).to_bytes(2, "big") + text.encode() + b"\0"
    return head + bit[data:]


def bitstream(out: Path, seed: int, contract: str) -> Path:
    where, db = out / f"seed_{seed}", database()
    run([tool("fasm2frames"), "--part", PART, "--db-root", db, where / "overlay.fasm"], where / "fasm.log", where, out=where / "overlay.frames")
    bit = where / "accord.bit"
    run([tool("xc7frames2bit"), "--part_file", db / PART / "part.yaml", "--part_name", PART, "--frm_file", where / "overlay.frames",
         "--output_file", bit], where / "bit.log", where)
    bit.write_bytes(with_plain_header(bit.read_bytes(), contract))
    return bit


def digest_of_the_sources(gen: Path) -> str:
    """Everything in this repository that decides what the bitstream does."""
    digest = hashlib.sha256()
    for f in [HERE / f"{TOP}.v", HERE / "pynq_z2.xdc", *(rtl.RTL / f for f in DESIGN), *sorted(gen.iterdir())]:
        digest.update(f.name.encode() + b"\0" + f.read_bytes())
    return digest.hexdigest()[:16]


def versions(out: Path) -> dict:
    """The tools: Yosys as the netlist names it, nextpnr as it names itself."""
    with open(out / f"{TOP}.json", encoding="utf-8") as f:
        yosys = re.search(r'"creator": "([^"]*)"', f.read(2000)).group(1)
    r = subprocess.run([tool(PNR), "--version"], capture_output=True, text=True)
    return {"yosys": yosys.split(",")[0].split(" (")[0], "nextpnr": re.search(r"Version ([\w.-]+)", r.stdout + r.stderr).group(1) + " with nextpnr-zynq.patch"}


def cells_by_block(out: Path) -> dict:
    """Mapped cells per block of the design, from the names flattening gave them."""
    kinds = {"lut": r"LUT[1-6]$|INV$", "lutram": r"RAM\d+[MX]|SRL", "ff": r"FD[RSCP]E$", "carry": r"CARRY4$", "bram36": r"RAMB36E1$",
             "bram18": r"RAMB18E1$", "dsp": r"DSP48E1$"}
    res: dict = {}
    design = json.loads((out / f"{TOP}.json").read_text())["modules"][TOP]["cells"]
    for name, cell in design.items():
        kind = next((k for k, pat in kinds.items() if re.match(pat, cell["type"])), None)
        if kind is None:
            continue
        b = res.setdefault(block_of(name), dict.fromkeys(kinds, 0))
        b[kind] += 1
    return res


def block_of(cell: str) -> str:
    """The block a cell belongs to, by the path in its name."""
    for path, block in (("logic_.path.producer", "producer IP"), ("logic_.path.checker_ip", "checker IP"), ("logic_.path.shell", "shell"),
                        ("logic_.dma", "DMA"), ("logic_.bridge", "bridge"), ("logic_.path.control", "bridge")):
        if path in cell:
            return block
    return "around the PS"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--contract", type=Path, default=None, help="contract manifest (default: the test contract, whose Verilog is in hw/gen)")
    ap.add_argument("--gen", type=Path, default=rtl.GEN, help="the Verilog of the two IPs for that contract")
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "pynq_z2")
    ap.add_argument("--mhz", type=float, default=50.0, help="the clock place and route aims at")
    ap.add_argument("--seeds", type=int, default=1, help="placements to try")
    ap.add_argument("--first-seed", type=int, default=1)
    ap.add_argument("--pnr", default="", help="more options for nextpnr, in one string")
    ap.add_argument("--only-synthesis", action="store_true", help="stop after Yosys")
    ap.add_argument("--keep-synthesis", action="store_true", help="take the netlist that is there")
    ap.add_argument("--write", action="store_true", help="replace hw/pynq_z2/overlay and ledger/pynq_z2.json")
    args = ap.parse_args(argv)
    ready = args.keep_synthesis and (args.out / f"{TOP}.json").is_file()
    lacks = [t for t in missing() if (not ready if t == "yosys" else not args.only_synthesis)]
    if lacks:
        print("missing: " + ", ".join(lacks) + " (yosys: https://github.com/YosysHQ/oss-cad-suite-build; the others: "
              "hw/pynq_z2/toolchain.sh, then OPENXC7=<its folder>)", file=sys.stderr)
        return 2
    if args.contract:
        c = Contract.from_json(args.contract.read_text(encoding="utf-8"))
    else:
        from accord.demo import hls_test_contract
        c = hls_test_contract()
    gen, out = args.gen.resolve(), args.out.resolve()
    if rtl.contract_of(gen) != c.digest():
        ap.error(f"the Verilog in {gen} was generated for another contract")
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    if not ready:
        print("synthesis ...", flush=True)
        synthesise(c, gen, out)
        print(f"  {time.time() - t0:.0f} s", flush=True)
    for block, n in sorted(cells_by_block(out).items()):
        print(f"  {block:14}" + "".join(f"{v:7} {k}" for k, v in n.items()), flush=True)
    if args.only_synthesis:
        return 0
    runs = []
    for seed in range(args.first_seed, args.first_seed + args.seeds):
        try:
            r = place_and_route(out, seed, args.mhz, args.pnr.split())
            r["bit"] = bitstream(out, seed, c.digest())
        except RuntimeError as e:                                            # a placement the router or the database cannot finish
            print(f"seed {seed}: {str(e).splitlines()[0]}", flush=True)
            continue
        runs.append(r)
        print(f"seed {seed}: {r['fmax_mhz']:.2f} MHz after routing, {r['seconds']} s, sha256 {hashlib.sha256(r['bit'].read_bytes()).hexdigest()}", flush=True)
    if not runs:
        print("no seed gave a bitstream", file=sys.stderr)
        return 1
    best = max(runs, key=lambda r: r["fmax_mhz"])
    clock = max(f for f in CLOCKS if f * MARGIN <= best["fmax_mhz"])
    data = best["bit"].read_bytes()
    about = {"what": "relation path with DMA on a PYNQ-Z2, built with open tools; not run on a board by this repository",
             "part": PART, "contract": c.digest(), "sources": digest_of_the_sources(gen), "bitstream": hashlib.sha256(data).hexdigest(),
             "tools": versions(out),
             "seed": best["seed"], "fmax_mhz": best["fmax_mhz"], "clock_mhz": round(clock, 3), "margin": round(best["fmax_mhz"] / clock, 3),
             "seeds": {str(r["seed"]): r["fmax_mhz"] for r in runs},
             "use": {k: list(v) for k, v in best["use"].items()}, "cells": cells_by_block(out)}
    folder = out / "overlay"
    folder.mkdir(exist_ok=True)
    shutil.copy(best["bit"], folder / "accord.bit")
    (folder / "contract.json").write_text(c.to_json(), encoding="utf-8")
    (folder / "overlay.json").write_text(json.dumps(about, indent=1) + "\n", encoding="utf-8")
    print(f"seed {best['seed']}: {best['fmax_mhz']:.2f} MHz; the overlay runs at {clock:.1f} MHz\ndone in {time.time() - t0:.0f} s: {folder}")
    if args.write:
        kept = HERE / "overlay"
        kept.mkdir(exist_ok=True)
        for f in folder.iterdir():
            shutil.copy(f, kept / f.name)
        LEDGER.write_text(json.dumps(about, indent=1) + "\n", encoding="utf-8")
        shutil.copy(out / f"seed_{best['seed']}" / "placement.json", out / "placement.json")
        print(f"wrote {kept.relative_to(ROOT)} and {LEDGER.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
