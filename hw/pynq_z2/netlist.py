"""The synthesised netlist of the overlay with the pins of the processor as its ports: for the simulation in place of the RTL
(run.py --netlist) and for the comparison with a bitstream (readback.py)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
RTL = HERE.parents[1] / "hw" / "rtl" / "accord_zynq.v"


def _lut(n: int) -> str:
    pins = [f"I{k}" for k in range(n)]
    return (f"module LUT{n} #(parameter [{2 ** n - 1}:0] INIT = 0) (output O, input {', '.join(pins)});\n"
            f"    assign O = INIT[{{{', '.join(reversed(pins))}}}];\nendmodule\n")


# Two thirds of the cells are LUTs and carry chains. Yosys' models of them make a simulation of hundreds of megabytes. These say
# the same in a line each, and a carry cell with a port per bit shows no loops where the chip has none.
MODELS = {**{f"LUT{n}": _lut(n) for n in range(1, 7)}, "CARRY4": """\
module CARRY4 (output CO0, CO1, CO2, CO3, O0, O1, O2, O3, input CI, CYINIT, DI0, DI1, DI2, DI3, S0, S1, S2, S3);
    wire c = CI | CYINIT;
    assign CO0 = S0 ? c : DI0, CO1 = S1 ? CO0 : DI1, CO2 = S2 ? CO1 : DI2, CO3 = S3 ? CO2 : DI3;
    assign O0 = S0 ^ c, O1 = S1 ^ CO0, O2 = S2 ^ CO1, O3 = S3 ^ CO2;
endmodule
"""}


def top_of(netlist: dict) -> str:
    """The module with the processor in it."""
    return next(n for n, m in netlist["modules"].items() if any(c["type"] == "PS7" for c in m["cells"].values()))


def cut(netlist: dict) -> list[tuple[str, str]]:
    """Take the PS7 out: what it drove becomes an input of the design, what it read an output, called ps7_ and the name of the
    pin in the silicon. Returns the pins with the direction they have at the processor."""
    m = netlist["modules"][top_of(netlist)]
    cell = m["cells"].pop(next(n for n, c in m["cells"].items() if c["type"] == "PS7"))
    found = []
    for port, bits in cell["connections"].items():
        for k, b in enumerate(bits):
            if b == "x":
                continue
            pin, direction = port + (str(k) if len(bits) > 1 else ""), cell["port_directions"][port]
            m["ports"]["ps7_" + pin] = {"direction": "input" if direction == "output" else "output", "bits": [b]}
            found.append((pin, direction))
    return found


def ports_of(rtl: str) -> list[tuple[str, str, int]]:
    """Direction, name and width of the ports of accord_zynq."""
    head = rtl[rtl.index("module accord_zynq"):rtl.index(");\n", rtl.index(") (\n"))]
    return [(d, n, int(w or 0) + 1) for d, w, n in re.findall(r"^\s*(input|output)\s+wire\s+(?:\[(\d+):0\])?\s*(\w+)", head, flags=re.M)]


def frame_of(top: str, pins: dict[str, str]) -> str:
    """A module with the name and the ports of accord_zynq around the netlist, joined to the pins of the processor it had."""
    ports = ports_of(RTL.read_text(encoding="utf-8"))
    joined = [".ps7_FCLKCLK0(clk)", ".ps7_FCLKRESETN0(rst_n)"]
    for _, name, width in ports:
        bus = {"s_gp_": "MAXIGP0", "m_hp_": "SAXIHP3"}.get(name[:5])
        for k in range(width) if bus else ():
            pin = bus + name[5:].upper()
            joined.append(f".ps7_{pin}({name})" if pin in pins else f".ps7_{pin}{k}({name}[{k}])")
    return "\n".join(["// the overlay as synthesised, with the ports of its RTL", "`timescale 1ns / 1ps", "module accord_zynq (",
                      ",\n".join(f"    {d} wire {f'[{w - 1}:0] ' if w > 1 else ''}{n}" for d, n, w in ports), ");",
                      "    assign moving = 3'd0;", f"    {top} chip (", ",\n".join("        " + j for j in joined), "    );", "endmodule", ""])


def cells_of(yosys: str) -> str:
    """Yosys' models of the cells of the chip without those that are above, and without the block memories, of which it has only
    the timing (hw/pynq_z2/ramb.v has what they do)."""
    homes = [Path(shutil.which(yosys) or yosys).resolve().parents[1] / "share" / "yosys", Path("/usr/share/yosys"), Path("/usr/local/share/yosys")]
    models = next((h / "xilinx" / "cells_sim.v" for h in homes if (h / "xilinx" / "cells_sim.v").is_file()), None)
    if models is None:
        raise FileNotFoundError("xilinx/cells_sim.v of Yosys, in none of " + ", ".join(map(str, homes)))
    text = models.read_text(encoding="utf-8")
    for name in ("RAMB36E1", "RAMB18E1", *MODELS):
        a = re.search(rf"^module {name}\b", text, flags=re.M).start()
        text = text[:a] + MODELS.get(name, "") + text[text.index("endmodule", a) + len("endmodule\n"):]
    # nor are the carries between the quarters of a DSP's adder a loop, if every bit is a signal of its own
    split = "/*verilator split_var*/"
    for old, new in (("wire [3:0] int_carry_in, int_carry_out, ext_carry_out;", f"wire [3:0] int_carry_in {split}, int_carry_out {split}, ext_carry_out;"),
                     ("assign int_carry_in[3:1] = int_carry_out[2:0];", "assign int_carry_in[1] = int_carry_out[0], int_carry_in[2] = int_carry_out[1], int_carry_in[3] = int_carry_out[2];")):
        text = text.replace(old, new)
    return text


def simulated(path: Path, out: Path, yosys: str) -> list[Path]:
    """Verilog that takes the place of hw/rtl/accord_zynq.v in the simulation."""
    out.mkdir(parents=True, exist_ok=True)
    netlist = json.loads(Path(path).read_text())
    top, pins = top_of(netlist), dict(cut(netlist))
    for cell in netlist["modules"][top]["cells"].values():
        if cell["type"] == "CARRY4":                                         # a port per bit
            flat = {(p + str(k) if len(bits) > 1 else p): (b, cell["port_directions"][p]) for p, bits in cell["connections"].items() for k, b in enumerate(bits)}
            cell["connections"], cell["port_directions"] = {p: [b] for p, (b, _) in flat.items()}, {p: d for p, (_, d) in flat.items()}
    del netlist["modules"]["CARRY4"]
    (out / "cut.json").write_text(json.dumps(netlist))
    subprocess.run([yosys, "-q", "-p", f"read_json {out / 'cut.json'}; select {top}; splitnets; write_verilog -noattr -selected {out / 'netlist.v'}"], check=True)
    (out / "accord_zynq.v").write_text(frame_of(top, pins))
    (out / "cells.v").write_text(cells_of(yosys))
    return [out / "accord_zynq.v", out / "netlist.v", out / "cells.v", HERE / "ramb.v"]
