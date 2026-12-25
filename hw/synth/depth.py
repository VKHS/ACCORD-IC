"""How much logic stands between two registers of a mapped design.

    python3 hw/synth/depth.py build/synth/ip_checker/flat.json accord_checker_ip         after hw/synth/run.py --all

A clock period has to cover the longest path from one register to the next. Without place and route nobody knows how long
the wires are, but the netlist says how many cells lie on every path. ``levels`` counts them as Vivado's timing report does
("Logic Levels"): a LUT, a wide multiplexer, the read of a LUT memory and a carry chain are one level each. For every register
input, every write into a memory and every enable it takes the path with the most of them.

Paths through a multiplier are listed by themselves. The pipeline registers of a wide product stand behind its last adder in the
generated Verilog; Vivado moves them into the DSP blocks, and Yosys does not.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

REGISTER = re.compile(r"FD[RSCP]E|SRL")
CLOCKS = ("C", "CLK", "WCLK", "CLKARDCLK", "CLKBWRCLK")
ONE = re.compile(r"LUT\d|MUXF\d")                                    # cells that are a level by themselves (INV is taken into a LUT)


def registered(cell: dict, *names: str) -> bool:
    """Whether a DSP block has one of these registers in use."""
    return any(int(str(cell["parameters"].get(n, 0)), 2) if set(str(cell["parameters"].get(n, 0))) <= {"0", "1"} else 0 for n in names)


def levels(module: dict) -> dict:
    """{'ends': paths' ends, 'levels': {levels: ends whose deepest path has that many}, 'multiplier': the same for paths through one}."""
    cells = module["cells"]
    driver = {}
    for name, c in cells.items():
        for port, bits in c["connections"].items():
            if c["port_directions"][port] == "output":
                driver.update((b, name) for b in bits if isinstance(b, int))
    known: dict = {}                                                   # bit: (levels, through a multiplier)

    def source(c: dict) -> bool:
        """Cells whose outputs start a path."""
        t = c["type"]
        return bool(REGISTER.match(t)) or t.startswith("RAMB") or (t.startswith("DSP") and registered(c, "PREG", "MREG", "AREG", "BREG"))

    def inputs(c: dict):
        lutram = c["type"].startswith("RAM") and not c["type"].startswith("RAMB")
        for port, bits in c["connections"].items():
            if c["port_directions"][port] == "output" or port in CLOCKS or (lutram and not re.match(r"ADDR|A\d|DPRA|RADR", port)):
                continue
            for b in bits:
                if isinstance(b, int):
                    yield port, b

    def cost(c: dict, port: str) -> int:
        t = c["type"]
        return 0 if t == "INV" or t.startswith("BUF") or (t.startswith("CARRY") and port in ("CI", "CI_TOP")) else 1

    def reach(bit: int) -> tuple[int, bool]:
        """The deepest path that ends at the cell driving a bit, without recursion."""
        todo = [bit]
        while todo:
            b = todo[-1]
            if b in known:
                todo.pop()
                continue
            name = driver.get(b)
            if name is None or source(cells[name]):
                known[b] = (0, False)
                continue
            c = cells[name]
            open_ = [x for _, x in inputs(c) if x not in known]
            if open_ and len(todo) < 4000:                             # a loop through a latch-like memory would never end
                todo += open_
                continue
            best = max(((known.get(x, (0, False))[0] + cost(c, p), known.get(x, (0, False))[1]) for p, x in inputs(c)), default=(0, False))
            best = (best[0], best[1] or c["type"].startswith("DSP"))
            for port, bits in c["connections"].items():
                if c["port_directions"][port] == "output":
                    known.update((x, best) for x in bits if isinstance(x, int))
        return known[bit]

    plain, product = Counter(), Counter()
    for c in cells.values():
        t = c["type"]
        if not (REGISTER.match(t) or t.startswith("RAM") or (t.startswith("DSP") and registered(c, "AREG", "BREG", "MREG", "PREG"))):
            continue
        for port, bits in c["connections"].items():
            if c["port_directions"][port] == "output" or port in CLOCKS:
                continue
            for b in bits:
                if isinstance(b, int):
                    n, through = reach(b)
                    (product if through else plain)[n] += 1
    return {"ends": sum(plain.values()) + sum(product.values()), "levels": dict(sorted(plain.items())), "multiplier": dict(sorted(product.items()))}


def summary(res: dict) -> dict:
    """The deepest path, and how many ends have a path of more than ten levels."""
    return {"ends": res["ends"], "deepest": max(res["levels"], default=0), "over_10": sum(n for k, n in res["levels"].items() if k > 10)}


if __name__ == "__main__":
    mods = json.loads(Path(sys.argv[1]).read_text())["modules"]
    r = levels(mods[sys.argv[2]])
    print(summary(r))
    print("levels: ends    ", ", ".join(f"{k}: {n}" for k, n in r["levels"].items()))
    print("with a multiplier", ", ".join(f"{k}: {n}" for k, n in r["multiplier"].items()))
