#!/usr/bin/env python3
"""Synthesis estimate of the programmable logic with Yosys (synth_xilinx for UltraScale+).

    python3 hw/synth/run.py              the hand-written blocks around the engine and the IPs, block by block (seconds)
    python3 hw/synth/run.py --all        ... the base engine and the two generated IPs as well: all of accord_ultra96.v
    python3 hw/synth/run.py --all --design load --rtl build/bambu/load/verilog      ... at the sizes of the paper's CIFAR-100 design
    python3 hw/synth/run.py --flat       ... and the same as one flat design, for the paths that cross from block to block (ten minutes)
    python3 hw/synth/run.py --check      ... and compare with ledger/rtl_synth.json
    python3 hw/synth/run.py --write      ... and rewrite ledger/rtl_synth.json
    python3 hw/synth/run.py --all --rtl DIR --engine tables.npz      for another network (hls/bambu/build.py wrote DIR)

What this is: the cells Yosys maps the design to, block by block, and the levels of logic on the longest path between two registers
(depth.py). It answers four questions without a vendor tool: does the RTL synthesise, do its memories become block RAM, which
block costs what, and where the clock would be hard to meet. With ``--all`` it covers everything that hw/rtl/accord_ultra96.v puts into
the PL of the ZU3EG, for the network in ``models/digits`` (10 classes), or, with ``--design load``,
at the sizes of the paper's design point (100 classes) with random tables. The second is the one to hold against its Table 4.

What this is not: a Vivado result. There is no placement, no routing and no timing, and Vivado maps the same RTL
differently. The two IPs are what the open HLS tool generates; Vitis HLS makes other RTL from the same sources. The
utilisation of an overlay is what hw/ultra96/overlay.tcl reports after implementation, and the utilisation of the paper's
design is in its Table 4.

Tools: ``yosys`` if it is on the path, else the YoWASP build (``pip install yowasp-yosys``).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import depth                                                                                         # noqa: E402

SRC = ROOT / "hw" / "rtl"
LEDGER = ROOT / "ledger" / "rtl_synth.json"
DIGITS = ROOT / "models" / "digits"
DEVICE = {"part": "xczu3eg (Ultra96-V2)", "lut": 70560, "ff": 141120, "bram36": 216, "dsp": 360}
SHELL = ["accord_axis_fifo.v", "accord_tdp_ram.v", "accord_probe.v", "accord_deadline_timer.v", "accord_frame_tap.v", "accord_pl_shell.v"]
# the instances of the shell and what they belong to
LAYER = {"base_fifo": "base path", "out_fifo": "base path", "frame_tap": "speculative", "evidence_fifo": "speculative",
         "witness_fifo": "speculative", "payload_buffer": "speculative", "deadline_timer": "trusted", "probe": "observer"}
# the blocks between the accelerator and the PS
AROUND = {"decoder": ("accord_axil_decoder", ["accord_axil_decoder.v"], "control"),
          "bridge": ("accord_reg_bridge", ["accord_reg_bridge.v"], "control"),
          "dma": ("accord_dma", ["accord_axis_fifo.v", "accord_dma_mm2s.v", "accord_dma_s2mm.v", "accord_dma.v"], "data")}
IPS = {"producer": "speculative", "checker": "trusted"}
DESIGNS = ("digits", "load")               # the network of models/digits; the sizes of the paper's design, 100 classes
ENGINE = ["accord_axis_fifo.v", "accord_sbe_input.v", "accord_sbe_stage.v", "accord_sbe_sum.v", "accord_sbe_requant.v", "accord_sbe_head.v"]
KINDS = {"lut": r"LUT[1-6]$", "ff": r"FD[RSCP]E$", "carry": r"CARRY[48]$", "bram36": r"RAMB36", "bram18": r"RAMB18",
         "lutram": r"RAM\d+[MX]\d*|RAM\d+X\d+[SD]", "dsp": r"DSP48"}


def yosys() -> str | None:
    return next((t for t in ("yosys", "yowasp-yosys") if shutil.which(t)), None)


def count(cells: dict) -> dict:
    return {k: sum(n for t, n in cells.items() if re.match(pat, t)) for k, pat in KINDS.items()}


def add(parts) -> dict:
    parts = list(parts)
    return {k: sum(p[k] for p in parts) for k in KINDS}


def leaves(mods: dict, module: str) -> dict:
    """Cells of a module with everything below it, by type."""
    out: dict = {}
    for cell in mods[module]["cells"].values():
        kind = cell["type"]
        for t, n in (leaves(mods, kind) if kind in mods and mods[kind]["cells"] and not int(mods[kind].get("attributes", {}).get("blackbox", "0"), 2) else {kind: 1}).items():
            out[t] = out.get(t, 0) + n
    return out


def run_yosys(build: Path, files: list[Path], top: str, family: str, flatten: bool, soft: bool = False, data: Path | None = None,
              params: dict | None = None) -> dict:
    """Synthesise ``top`` with these parameters in a folder of its own, beside the memory files its modules read; returns the
    modules of the netlist. A loop that clears a memory of more than 4,000 words has to be allowed."""
    deep = max([2 ** v for k, v in (params or {}).items() if k.startswith("AW_")], default=0) > 4000
    if build.exists():
        shutil.rmtree(build)
    build.mkdir(parents=True)
    for f in [*files, *(data.glob("*.mem") if data else ())]:
        shutil.copy(f, build)
    synth = f"synth_xilinx -family {family} -top {top} -noiopad" + (" -flatten" if flatten else "")
    lines = [f"read_verilog -defer -sv {'-unroll-limit 65536 ' if deep else ''}" + " ".join(f.name for f in files),
             f"hierarchy -top {top}" + "".join(f" -chparam {k} {v}" for k, v in (params or {}).items())]
    if soft:                                    # products the source wants in LUTs: taken away before the mapping to DSP blocks
        lines += [f"{synth} -run begin:map_dsp", "select -set soft w:*in_luts* %ci1 t:$mul %i", "chtype -set $__soft_mul @soft", f"{synth} -run map_dsp:"]
    else:
        lines += [synth]
    lines += ["write_json netlist.json", "flatten", "opt_clean", "write_json flat.json"]
    (build / "synth.ys").write_text("\n".join(lines) + "\n")
    p = subprocess.run([yosys(), "-q", "-s", "synth.ys"], cwd=build, capture_output=True, text=True)
    (build / "synth.log").write_text(p.stdout + p.stderr)
    if p.returncode:
        raise RuntimeError(f"yosys failed on {top}; see {build / 'synth.log'}\n{(p.stdout + p.stderr)[-1500:]}")
    return json.loads((build / "netlist.json").read_text())["modules"]


def paths(build: Path, top: str) -> dict:
    """Levels of logic between two registers of what run_yosys left in this folder (depth.py)."""
    return depth.summary(depth.levels(json.loads((build / "flat.json").read_text())["modules"][top]))


def contract_of(design: str):
    sys.path.insert(0, str(ROOT))
    from accord.demo import Digits, hls_load_contract
    return Digits().contract if design == "digits" else hls_load_contract()


def shell(build: Path, family: str, contract) -> dict:
    """The shell as hw/rtl/accord_system.v instantiates it for a contract: the depths of the queues follow the packets, and these the
    number of classes and tokens."""
    from accord import shell as sh
    p = sh.parameters(contract, True)
    p = {"ENTER_WORDS": p.pop("IMAGE_WORDS"), "FRAME_DROP": 1, **p}
    mods = run_yosys(build, [SRC / f for f in SHELL], "accord_pl_shell", family, False, params=p)
    top = mods["accord_pl_shell"]["cells"]
    blocks = {i: dict(layer=layer, **count(leaves(mods, top[i]["type"]))) for i, layer in LAYER.items()}
    total = count(leaves(mods, "accord_pl_shell"))
    return {"blocks": blocks, "glue": {k: total[k] - sum(b[k] for b in blocks.values()) for k in KINDS}, "total": total,
            "paths": paths(build, "accord_pl_shell")}


def around(build: Path, family: str) -> dict:
    out = {}
    for name, (top, files, layer) in AROUND.items():
        mods = run_yosys(build / name, [SRC / f for f in files], top, family, True)
        out[name] = dict(layer=layer, **count(leaves(mods, top)), paths=paths(build / name, top))
    return out


def generated_ip(which: str, build: Path, family: str, rtl: Path) -> dict:
    files = [rtl / f"accord_{which}_hls.v", rtl / "accord_hls_lib.v", SRC / f"accord_{which}_ip.v", SRC / "accord_ip_regs.v"]
    mods = run_yosys(build / f"ip_{which}", files, f"accord_{which}_ip", family, True, data=rtl)
    return dict(layer=IPS[which], **count(leaves(mods, f"accord_{which}_ip")), paths=paths(build / f"ip_{which}", f"accord_{which}_ip"))


def base_engine(build: Path, family: str, tables: Path | None) -> dict:
    sys.path.insert(0, str(ROOT))
    from accord.engine import write
    from accord.sbe import SBETables
    from accord.sbe_random import random_tables
    rtl = build / "engine_verilog"
    write(SBETables.from_npz(tables) if tables else random_tables(0, 100), rtl, tables.name if tables else "random tables, 100 classes")
    mods = run_yosys(build / "engine", [*(SRC / f for f in ENGINE), rtl / "accord_sbe.v"], "accord_sbe", family, False, soft=True, data=rtl)
    top = mods["accord_sbe"]["cells"]
    parts = {i: count(leaves(mods, c["type"])) for i, c in top.items() if c["type"] in mods}
    order = ["names", "front", *sorted(k for k in parts if k.startswith("stage")), "back"]
    return {"stages": {k: parts[k] for k in order}, "total": count(leaves(mods, "accord_sbe")), "paths": paths(build / "engine", "accord_sbe")}


def as_one(build: Path, family: str, design: str, rtl: Path, tables: Path | None) -> dict:
    """All of accord_ultra96.v mapped as one flat design. The blocks one by one end at their ports; here the paths go on."""
    sys.path.insert(0, str(ROOT))
    from accord.sbe import SBETables
    from accord.sbe_random import random_tables
    spec = importlib.util.spec_from_file_location("accord_collect", ROOT / "hw" / "ultra96" / "collect.py")
    collect = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(collect)
    verilog = build / "one_verilog"
    p = collect.collect(verilog, contract_of(design), SBETables.from_npz(tables) if tables else random_tables(0, 100), rtl)
    mods = run_yosys(build / "one", sorted(verilog.glob("*.v")), "accord_ultra96", family, True, soft=True, data=verilog, params=p)
    return dict(count(leaves(mods, "accord_ultra96")), paths=paths(build / "one", "accord_ultra96"))


def synthesise(build: Path, family: str) -> dict:
    with ThreadPoolExecutor(2) as pool:
        shells, ar = {d: pool.submit(shell, build / f"shell_{d}", family, contract_of(d)) for d in DESIGNS}, pool.submit(around, build, family)
        shells, ar = {d: f.result() for d, f in shells.items()}, ar.result()
    ver = subprocess.run([yosys(), "-V"], capture_output=True, text=True).stdout.split("(")[0].strip()
    return {"tool": ver, "flow": f"synth_xilinx -family {family}; no placement or routing; not a Vivado result",
            "shell": shells, "around": ar}


def synthesise_all(build: Path, family: str, rtl: Path, tables: Path | None) -> dict:
    """The base engine and both IPs: with the blocks above, everything in accord_ultra96.v."""
    with ThreadPoolExecutor(2) as pool:
        ips = {w: pool.submit(generated_ip, w, build, family, rtl) for w in IPS}
        engine = pool.submit(base_engine, build, family, tables)
        ips = {w: f.result() for w, f in ips.items()}
        engine = engine.result()
    return {"generated_for": json.loads((rtl / "manifest.json").read_text())["contract"], "ips": ips, "engine": engine, "device": DEVICE}


def whole(res: dict, design: str = "digits") -> dict:
    """All of accord_ultra96.v."""
    pl = res["pl"][design]
    return add([res["shell"][design]["total"], *res["around"].values(), *pl["ips"].values(), pl["engine"]["total"]])


def by_layer(res: dict, design: str = "digits") -> dict:
    """All of accord_ultra96.v by what it belongs to: the base path, the speculative layer, the trusted gate, and what stands
    between the accelerator and the PS (probe, control registers, DMA), which the paper's Table 4 does not list."""
    pl, blocks = res["pl"][design], res["shell"][design]["blocks"]
    of = lambda *layers: [b for b in (*blocks.values(), *res["around"].values(), *pl["ips"].values()) if b["layer"] in layers]    # noqa: E731
    return {"base": add([pl["engine"]["total"], *of("base path")]), "speculative": add(of("speculative")), "gate": add(of("trusted")),
            "around": add([*of("observer", "control", "data"), res["shell"][design]["glue"]])}


def share(cells: dict, device: dict = DEVICE) -> dict:
    return {"lut": cells["lut"] / device["lut"], "ff": cells["ff"] / device["ff"],
            "bram": (cells["bram36"] + cells["bram18"] / 2) / device["bram36"], "dsp": cells["dsp"] / device["dsp"]}


def table(res: dict, design: str = "digits") -> str:
    rows = ["block             layer          LUT     FF  carry  BRAM36  BRAM18  LUT-RAM  DSP  levels of logic"]
    sh = res["shell"][design]
    lines = [*sh["blocks"].items(), ("shell", dict(layer="", **sh["total"], paths=sh["paths"])), *res["around"].items()]
    if design in res.get("pl", {}):
        e = res["pl"][design]["engine"]
        lines += [(k, dict(layer="base engine", **v)) for k, v in e["stages"].items()] + [("base engine", dict(layer="", **e["total"], paths=e["paths"]))]
        lines += [*res["pl"][design]["ips"].items(), ("accord_ultra96", dict(layer="", **whole(res, design)))]
    for name, b in lines:
        rows.append(f"{name:17} {b['layer']:12} {b['lut']:6} {b['ff']:6} {b['carry']:6} {b['bram36']:7} {b['bram18']:7} {b['lutram']:8} {b['dsp']:4}"
                    + (f"  {b['paths']['deepest']:2}, more than ten at {b['paths']['over_10']} of {b['paths']['ends']:,}" if "paths" in b else ""))
    if design in res.get("as_one", {}):
        one = res["as_one"][design]
        rows.append(f"{'as one design':30} {one['lut']:6} {one['ff']:6} {one['carry']:6} {one['bram36']:7} {one['bram18']:7} {one['lutram']:8} {one['dsp']:4}"
                    f"  {one['paths']['deepest']:2}, more than ten at {one['paths']['over_10']} of {one['paths']['ends']:,}")
    if design in res.get("pl", {}):
        s = share(whole(res, design))
        rows.append(f"share of the {DEVICE['part']}: {100 * s['lut']:.0f} % of the LUTs, {100 * s['ff']:.0f} % of the flip-flops, "
                    f"{100 * s['bram']:.0f} % of the block RAM, {100 * s['dsp']:.0f} % of the DSP blocks")
    return "\n".join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--family", default="xcup", help="Yosys device family (xcup: UltraScale+, the Ultra96-V2's ZU3EG)")
    ap.add_argument("--build", type=Path, default=ROOT / "build" / "synth")
    ap.add_argument("--all", action="store_true", help="also the base engine and the two generated IPs (about ten minutes)")
    ap.add_argument("--flat", action="store_true", help="also all of accord_ultra96.v as one flat design (another ten minutes)")
    ap.add_argument("--design", default="digits", choices=DESIGNS, help="digits: the network of models/digits; load: the sizes of the paper's "
                    "design, 100 classes, random tables")
    ap.add_argument("--rtl", type=Path, default=DIGITS / "rtl", help="folder with the Verilog of the two IPs (default: models/digits/rtl)")
    ap.add_argument("--engine", type=Path, default=None, help="tables of the base engine (default: models/digits/engine.npz)")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    if yosys() is None:
        print("missing: yosys (pip install yowasp-yosys)", file=sys.stderr)
        return 2
    build = args.build.resolve()
    res = synthesise(build, args.family)
    old = json.loads(LEDGER.read_text()) if LEDGER.is_file() else {}
    if args.design == "load" and args.rtl.resolve() == (DIGITS / "rtl").resolve():
        ap.error("--design load needs the Verilog of its contract: hls/bambu/build.py --contract load, then --rtl build/bambu/load/verilog")
    if args.write or args.check:                                # what is recorded and not computed again here
        res.update({k: dict(old[k]) for k in ("pl", "as_one") if k in old})
    tables = args.engine.resolve() if args.engine else DIGITS / "engine.npz" if args.design == "digits" else None
    if args.all:
        res.setdefault("pl", {})[args.design] = synthesise_all(build, args.family, args.rtl.resolve(), tables)
    if args.flat:
        res.setdefault("as_one", {})[args.design] = as_one(build, args.family, args.design, args.rtl.resolve(), tables)
    print(table(res, args.design))
    print(f"({res['tool']}; {res['flow']})")
    ok = True
    if args.write:
        LEDGER.write_text(json.dumps(res, indent=1) + "\n")
        print(f"wrote {LEDGER.relative_to(ROOT)}")
    if args.check:
        want = old
        if want.get("tool") != res["tool"]:
            print(f"the ledger was written with {want.get('tool')}, this is {res['tool']}: only the block RAMs are compared")
            ok = all(b[k] == want["shell"][d]["blocks"][i][k] for d in DESIGNS for i, b in res["shell"][d]["blocks"].items() for k in ("bram36", "bram18"))
        else:
            ok = res == want
        print("equals ledger/rtl_synth.json" if ok else "differs from ledger/rtl_synth.json")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
