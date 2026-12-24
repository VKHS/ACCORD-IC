#!/usr/bin/env python3
"""Read a bitstream back into a netlist and prove it equal to the netlist that went into place and route.

    python3 hw/pynq_z2/readback.py                        hw/pynq_z2/overlay/accord.bit against build/pynq_z2
    python3 hw/pynq_z2/readback.py --folder build/pynq_z2/seed_3 --netlist build/pynq_z2/accord_pynq_z2.json

The bitstream is turned into its features (bit2fasm), the features into a netlist of the chip whose nets carry the names of the
silicon (tileverilog), and that netlist is compared with the synthesis, register by register, output by output and memory port
by memory port (lvs_equiv: structural hashing, and a SAT solver for what that leaves). Nothing of what place and route believed it
did is used, except which site a register or a memory was put on, so that the two sides can be paired; a wrong pairing makes the
proof fail.

What is compared: the function of every LUT and carry chain between two registers; resets, enables and clock edges; the wiring and
the settings of every multiplier and memory, and the contents of the memories; every pin of the processor the design uses, which
the tools do not know and this script adds as ports with the same names on both sides; and the value every register has after
configuration. What is not: what happens inside a multiplier, a memory or the processor, and timing.

The tools come with nextpnr (3rdparty/fasm2netlist, https://github.com/jrrk2/fasm2netlist). hw/pynq_z2/toolchain.sh builds them with
readback.patch, which makes them quick enough for a design of this size and lets them read every form of a row of memory contents.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))

from build import LEDGER, PART, TOP, database, tool                                  # noqa: E402
from netlist import cut, top_of                                              # noqa: E402

TOOLS = ("bit2fasm", "tileverilog", "lvs_equiv", "yosys")
DEVICE = "xc7z020"
FIRST = {"FDRE": "0", "FDSE": "1", "FDCE": "0", "FDPE": "1"}                 # a register's value after configuration unless INIT says another


def run(cmd: list, out: Path, log: Path) -> str:
    with open(log, "w", encoding="utf-8") as f:
        r = subprocess.run([str(c) for c in cmd], stdout=open(out, "w") if out != log else f, stderr=f, text=True)
    if r.returncode not in (0, 1):
        raise RuntimeError(f"{Path(str(cmd[0])).name} failed, see {log}")
    return out.read_text(errors="replace")


def processor_as_ports_of_the_chip(text: str, found: list[tuple[str, str]]) -> str:
    """The same in the netlist read from the bitstream, where the pins are wires of the processor's tile."""
    tile = re.search(r"\b(PSS2_X\d+Y\d+)_PS7_", text).group(1)
    direction, declared = dict(found), set()

    def driven(m: re.Match) -> str:
        pin = m.group(1)
        declared.add(pin)
        return f"  wire {tile}_PS7_{pin} = ps7_{pin};\n" if direction.get(pin) == "output" else m.group(0)

    text = re.sub(rf"^  wire {tile}_PS7_(\w+)[^\n]*\n", driven, text, flags=re.M)
    ports, joined = [], []
    for pin, way in found:
        wire = f"{tile}_PS7_{pin}"
        if pin not in declared:                                              # no route at this pin: what the logic could drive rests at one
            joined.append(f"  wire {wire} = " + (f"ps7_{pin};" if way == "output" else "1'b1;"))
        if way == "input":
            joined.append(f"  assign ps7_{pin} = {wire};")
        ports.append(f"  {'input' if way == 'output' else 'output'} wire ps7_{pin},")
    text = text.replace("module fabric (\n", "module fabric (\n" + "\n".join(ports) + "\n", 1)
    head, tail = text.rsplit("endmodule", 1)
    return head + "\n".join(joined) + "\nendmodule" + tail


# the registers inside a multiplier that an enable or a reset belongs to, with the number of stages from which it matters
STAGES = {"CEA1": ("AREG", 2), "CEA2": ("AREG", 1), "RSTA": ("AREG", 1), "CEB1": ("BREG", 2), "CEB2": ("BREG", 1), "RSTB": ("BREG", 1), "CEC": ("CREG", 1),
          "RSTC": ("CREG", 1), "CED": ("DREG", 1), "CEAD": ("ADREG", 1), "RSTD": ("ADREG", 1), "CEM": ("MREG", 1), "RSTM": ("MREG", 1), "CEP": ("PREG", 1),
          "RSTP": ("PREG", 1), "CEALUMODE": ("ALUMODEREG", 1), "RSTALUMODE": ("ALUMODEREG", 1), "CECARRYIN": ("CARRYINREG", 1),
          "RSTALLCARRYIN": ("CARRYINREG", 1), "CECTRL": ("OPMODEREG", 1), "RSTCTRL": ("OPMODEREG", 1), "CEINMODE": ("INMODEREG", 1), "RSTINMODE": ("INMODEREG", 1)}


def open_pins(cells: dict) -> list[str]:
    """Pins of the multipliers that the synthesis leaves open, so that they are not compared, although a register behind them is in
    use. There must be none."""
    found = []
    for name, cell in cells.items():
        for pin, (register, stages) in STAGES.items() if cell["type"] == "DSP48E1" else ():
            used = int(str(cell["parameters"].get(register, "1")), 2)
            if used >= stages and cell["connections"].get(pin, ["x"]) in ([], ["x"]):
                found.append(f"{name}.{pin}")
    return found


def initial_values(netlist: dict, top: str, placement: dict, text: str) -> tuple[int, int]:
    """Registers whose value after configuration the synthesis fixes: how many there are, and how many hold another one in the
    bitstream. The equivalence proof has no beginning, and the generated IPs count on theirs, because no reset reaches them."""
    held = {}
    for one, other, tile, x, column in re.findall(r"\.FF_INIT\(1'b([01])\).*?\.FF5_INIT\(1'b([01])\).*\n\s+\\(\S+)_SLICE[LM]_X([01])_([A-D]) ", text):
        held[tile, int(x), column + "FF"], held[tile, int(x), column + "5FF"] = one, other
    compared = wrong = 0
    for name, cell in netlist["modules"][top]["cells"].items():
        value = cell["parameters"].get("INIT", FIRST[cell["type"]])[-1] if cell["type"] in FIRST else "x"
        if value == "x":                                                     # not a register, or one whose first value does not matter
            continue
        at = placement[name]
        compared += 1
        wrong += held.get((at["tile"], int(re.match(r"SLICE_X(\d+)Y", at["site"]).group(1)) % 2, at["bel"])) != value
    return compared, wrong


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--folder", type=Path, default=None, help="folder with accord.bit and placement.json")
    ap.add_argument("--netlist", type=Path, default=HERE.parents[1] / "build" / "pynq_z2" / f"{TOP}.json", help="the synthesis")
    ap.add_argument("--out", type=Path, default=HERE.parents[1] / "build" / "readback")
    ap.add_argument("--json", type=Path, default=None, help="write the result here")
    ap.add_argument("--write", action="store_true", help="put the result into ledger/pynq_z2.json")
    args = ap.parse_args(argv)
    lacks = [t for t in TOOLS if tool(t) is None]
    if lacks:
        print("missing: " + ", ".join(lacks) + " (hw/pynq_z2/toolchain.sh, then OPENXC7=<its folder>)", file=sys.stderr)
        return 2
    folder = args.folder or HERE / "overlay"
    out, db, t0 = args.out, database(), time.time()
    out.mkdir(parents=True, exist_ok=True)
    print("bitstream to features ...", flush=True)
    run([tool("bit2fasm"), "--db-root", db, "--part", PART, folder / "accord.bit"], out / "read.fasm", out / "bit2fasm.log")
    print("features to netlist ...", flush=True)
    placement = folder / "placement.json"
    run([tool("tileverilog"), "--fasm", out / "read.fasm", "--db", db, "--device", DEVICE, "--xdc", HERE / "pynq_z2.xdc", "--part", PART,
         "--placement", placement, "--out", out / "chip.v", "--model-out", out / "model.v"], out / "tileverilog.log", out / "tileverilog.log")
    netlist = json.loads(args.netlist.read_text())
    top = top_of(netlist)
    found = cut(netlist)
    if open_pins(netlist["modules"][top]["cells"]):
        print("the synthesis leaves pins open that matter: " + ", ".join(open_pins(netlist["modules"][top]["cells"])[:5]), file=sys.stderr)
        return 1
    (out / "synthesis.json").write_text(json.dumps(netlist))
    chip = (out / "chip.v").read_text()
    first, wrong = initial_values(netlist, top, json.loads(placement.read_text()), chip)
    (out / "chip.v").write_text(processor_as_ports_of_the_chip(chip, found))
    subprocess.run([tool("yosys"), "-q", "-p", f"read_json {out / 'synthesis.json'}; hierarchy -top {top}; splitnets; select {top}; "
                    f"write_verilog -noattr -norename -selected {out / 'synthesis.v'}"], check=True)
    print("proof ...", flush=True)
    said = run([tool("lvs_equiv"), "--gold", out / "synthesis.v", "--gold-top", top, "--gate", out / "chip.v", "--gate-top", "fabric",
                "--placement", placement, "--gold-json", out / "synthesis.json", "--db", db, "--device", DEVICE, "--quiet"],
               out / "proof.log", out / "proof.log")
    m = re.search(r"^(\d+) proved, (\d+) differ, (\d+) unknown", said, flags=re.M)
    if not m:
        print(f"no result, see {out / 'proof.log'}", file=sys.stderr)
        return 1
    proved, differ, unknown = map(int, m.groups())
    print(f"{proved:,} points proved equal, {differ} differ, {unknown} unknown, among them {len(found)} pins of the processor\n"
          f"{first:,} registers with a first value, {wrong} with another one in the bitstream  [{time.time() - t0:.0f} s]")
    result = {"proved": proved, "differ": differ, "unknown": unknown, "processor_pins": len(found), "first_values": first, "wrong_first_values": wrong}
    good = not (differ or unknown or wrong) and proved > 0
    if args.json:
        args.json.write_text(json.dumps(result, indent=1) + "\n")
    if args.write and good:
        ledger, bit = json.loads(LEDGER.read_text()), hashlib.sha256((folder / "accord.bit").read_bytes()).hexdigest()
        if ledger["bitstream"] != bit:
            print("not written: ledger/pynq_z2.json is about another bitstream", file=sys.stderr)
            return 1
        LEDGER.write_text(json.dumps({**ledger, "readback": result}, indent=1) + "\n", encoding="utf-8")
        print("wrote ledger/pynq_z2.json")
    return int(not good)


if __name__ == "__main__":
    raise SystemExit(main())
