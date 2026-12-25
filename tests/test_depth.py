"""hw/synth/depth.py: the levels of logic between two registers of a mapped netlist, on netlists small enough to count by hand,
and the record of the design that uses it (ledger/rtl_synth.json)."""
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


depth = _load("accord_depth", ROOT / "hw" / "synth" / "depth.py")


def cell(kind: str, out: dict, parameters: dict | None = None, **into) -> dict:
    """A cell of a Yosys netlist: its outputs, and the bits at its inputs."""
    return {"type": kind, "parameters": parameters or {}, "connections": {**out, **into},
            "port_directions": {**{p: "output" for p in out}, **{p: "input" for p in into}}}


def ff(q: int, d) -> dict:
    return cell("FDRE", {"Q": [q]}, D=[d], C=[1], CE=["1"], R=["0"])


def test_levels_are_counted_as_a_timing_report_counts_them():
    cells = {"a": ff(10, 2), "b": ff(11, 3),
             "l1": cell("LUT2", {"O": [20]}, I0=[10], I1=[11]), "inv": cell("INV", {"O": [21]}, I=[20]), "l2": cell("LUT3", {"O": [22]}, I0=[21], I1=[10], I2=[11]),
             # a carry chain of two cells is one level, however long it is
             "c1": cell("CARRY4", {"CO": [30, 31, 32, 33], "O": [34, 35, 36, 37]}, CI=["0"], S=[22, 22, 22, 22], DI=[10, 10, 10, 10]),
             "c2": cell("CARRY4", {"CO": [40, 41, 42, 43], "O": [44, 45, 46, 47]}, CI=[33], S=[11, 11, 11, 11], DI=[10, 10, 10, 10]),
             "near": ff(50, 20), "far": ff(51, 47), "none": ff(52, 10),
             # the read of a LUT memory is a level; its write ends a path, and what it holds starts none
             "m": cell("RAM32M16", {"DOA": [60]}, ADDRA=[20], DIA=[22], WE=[10], WCLK=[1]), "after": ff(61, 60)}
    got = depth.levels({"cells": cells})
    # ends: a 0, b 0, near 1 (l1), far 3 (l1, l2, the chain), none 0, m: ADDRA 1, DIA 2, WE 0, after 2 (l1, m)
    assert got["levels"] == {0: 4, 1: 2, 2: 2, 3: 1} and got["multiplier"] == {} and got["ends"] == 9
    assert depth.summary(got) == {"ends": 9, "deepest": 3, "over_10": 0}


def test_paths_through_a_multiplier_are_listed_by_themselves():
    plain = {"AREG": "0", "BREG": "0", "MREG": "0", "PREG": "0"}
    cells = {"a": ff(10, 2), "d": cell("DSP48E2", {"P": [20]}, plain, A=[10], B=[10]), "l": cell("LUT1", {"O": [21]}, I0=[20]), "q": ff(30, 21),
             # with a register inside, the block ends one path and starts the next
             "e": cell("DSP48E2", {"P": [40]}, {**plain, "MREG": "1"}, A=[21], B=[10]), "k": cell("LUT1", {"O": [41]}, I0=[40]), "r": ff(42, 41)}
    got = depth.levels({"cells": cells})
    assert got["multiplier"] == {2: 2} and got["levels"] == {0: 2, 1: 1}                       # q and e.A; a, e.B; r


@pytest.mark.skipif(shutil.which("yosys") is None, reason="needs yosys")
def test_a_chain_of_known_length_is_found_in_a_real_netlist(tmp_path):
    n = 7
    regs = "".join(f"  (* keep *) wire w{k}; (* keep *) LUT2 #(.INIT(4'h6)) l{k} (.O(w{k}), .I0({'a' if k == 0 else f'w{k - 1}'}), .I1(b));\n" for k in range(n))
    (tmp_path / "t.v").write_text(f"module t(input clk, input x, input y, output reg q);\n  reg a, b;\n{regs}"
                                  f"  always @(posedge clk) begin a <= x; b <= y; q <= w{n - 1}; end\nendmodule\n")
    r = subprocess.run(["yosys", "-q", "-p", "read_verilog t.v; synth_xilinx -family xcup -noiopad -top t; write_json t.json"], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = depth.levels(json.loads((tmp_path / "t.json").read_text())["modules"]["t"])
    assert depth.summary(got)["deepest"] == n and got["levels"][n] == 1


def test_the_record_names_the_longest_paths_of_every_part():
    book = json.loads((ROOT / "ledger" / "rtl_synth.json").read_text())
    parts = [*(s["paths"] for s in book["shell"].values()), *(a["paths"] for a in book["around"].values()), *(o["paths"] for o in book["as_one"].values())]
    parts += [p for d in book["pl"].values() for p in (d["engine"]["paths"], *(i["paths"] for i in d["ips"].values()))]
    assert len(parts) == 2 + 3 + 2 + 6 and all(0 < p["deepest"] and 0 <= p["over_10"] <= p["ends"] for p in parts)
    # what the design is built to: few paths of more than ten levels, none anywhere near twenty
    for one in book["as_one"].values():
        assert one["paths"]["over_10"] < one["paths"]["ends"] / 200 and one["paths"]["deepest"] < 20
