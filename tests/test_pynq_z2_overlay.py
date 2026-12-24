"""The overlay in hw/pynq_z2/overlay: the bitstream, what it was built from, the documents that describe it, and the scripts
that check a build (hw/pynq_z2/netlist.py, readback.py)."""
import hashlib
import importlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from accord import rtl
from accord.contract import Contract

ROOT = Path(__file__).resolve().parents[1]


def scripts(*names: str) -> list:
    """Modules of hw/pynq_z2, whatever has been imported under the same names before: hls/bambu has a build.py as well."""
    others = {n: sys.modules.pop(n, None) for n in names}
    sys.path.insert(0, str(ROOT / "hw" / "pynq_z2"))
    try:
        return [importlib.import_module(n) for n in names]
    finally:
        sys.path.pop(0)
        for n, m in others.items():
            sys.modules.pop(n, None)
            if m is not None:
                sys.modules[n] = m


build, netlist, readback = scripts("build", "netlist", "readback")
FOLDER = ROOT / "hw" / "pynq_z2" / "overlay"
BIT = (FOLDER / "accord.bit").read_bytes()
ABOUT = json.loads((FOLDER / "overlay.json").read_text(encoding="utf-8"))
MADE = json.loads((ROOT / "ledger" / "pynq_z2.json").read_text(encoding="utf-8"))
PLAN = json.loads((ROOT / "ledger" / "pynq_z2_floorplan.json").read_text(encoding="utf-8"))
REMEDY = "build it again (hw/pynq_z2/build.py --write), or take the overlay from the artifacts of the workflow pynq-z2"


def test_the_overlay_was_built_from_these_sources():
    assert ABOUT["sources"] == build.digest_of_the_sources(rtl.GEN), f"the Verilog has changed since the bitstream was built: {REMEDY}"
    c = Contract.from_json((FOLDER / "contract.json").read_text(encoding="utf-8"))
    assert c.digest() == ABOUT["contract"] == rtl.contract_of(rtl.GEN)


def test_the_file_is_the_one_that_is_described():
    assert hashlib.sha256(BIT).hexdigest() == ABOUT["bitstream"] == PLAN["bitstream"]
    assert {k: v for k, v in MADE.items() if k not in ("readback", "netlist")} == ABOUT


def test_the_checks_of_this_build_are_on_record():
    back, net = MADE["readback"], MADE["netlist"]
    assert back["proved"] > 20000 and back["differ"] == back["unknown"] == 0 and back["processor_pins"] > 300
    assert net == {"frames": 24, "equals_reference": True, "cycles_as_the_rtl": True}


def test_the_header_says_what_the_file_is_and_nothing_about_the_machine():
    at, fields = 2 + int.from_bytes(BIT[:2], "big") + 2, {}
    while BIT[at] != ord("e"):
        n = int.from_bytes(BIT[at + 1:at + 3], "big")
        fields[chr(BIT[at])], at = BIT[at + 3:at + 2 + n].decode("ascii"), at + 3 + n
    assert fields == {"a": f"accord_pynq_z2;contract={ABOUT['contract']};Generator=openXC7", "b": "xc7z020clg400-1", "c": "1980/01/01", "d": "00:00:00"}
    assert int.from_bytes(BIT[at + 1:at + 5], "big") == len(BIT) - at - 5      # what the loader of PYNQ asks for
    words = BIT[at + 5:]
    code = words.index(bytes.fromhex("30018001"))                             # a write to the register IDCODE
    assert int.from_bytes(words[code + 4:code + 8], "big") & 0x0FFFFFFF == 0x03727093  # the XC7Z020
    assert build.with_plain_header(BIT, ABOUT["contract"]) == BIT


def test_the_clock_is_one_the_ps_can_make_and_leaves_its_margin():
    assert any(abs(ABOUT["clock_mhz"] - f) < 1e-3 for f in build.CLOCKS)
    assert ABOUT["fmax_mhz"] >= build.MARGIN * ABOUT["clock_mhz"] - 1e-2


def test_the_tools_are_those_the_script_installs():
    script = (ROOT / "hw" / "pynq_z2" / "toolchain.sh").read_text(encoding="utf-8")
    commit = re.search(r"^NEXTPNR=(\w+)", script, flags=re.M).group(1)
    assert commit.startswith(re.search(r"-g(\w+) with nextpnr-zynq.patch", ABOUT["tools"]["nextpnr"]).group(1))
    assert os.access(ROOT / "hw" / "pynq_z2" / "toolchain.sh", os.X_OK)


def test_the_floorplan_shows_a_zynq_and_every_block():
    assert (PLAN["columns"], PLAN["rows"]) == (72, 150) and all(len(r) == 72 for r in PLAN["tiles"] + PLAN["blocks"])
    assert all(r[:19] == "." * 19 for r in PLAN["tiles"][:100]), "there are no tiles where the processor is"
    seen = "".join(PLAN["blocks"])
    assert set(seen.upper()) == set(".PCSMG")
    for tile, block in zip("".join(PLAN["tiles"]), seen):
        assert block == "." or tile != "."


def test_the_document_has_the_numbers_of_the_ledger():
    text = " ".join((ROOT / "docs" / "PYNQ_Z2.md").read_text(encoding="utf-8").split())
    use, back = MADE["use"], MADE["readback"]
    for said in (f"{use['SLICE_LUTX'][0]:,} of {use['SLICE_LUTX'][1]:,}", f"{use['SLICE_FFX'][0]:,} of", f"| {MADE['fmax_mhz']:.2f} MHz", f"| {MADE['clock_mhz']:.1f} MHz",
                 f"{back['proved']:,} points proved equal, 0 differ, 0 unknown", f"the {back['processor_pins']} pins of the processor", f"{MADE['netlist']['frames']} frames equal in every word"):
        assert said in text, f"docs/PYNQ_Z2.md does not say: {said}"
    for block in ("producer IP", "checker IP", "shell", "DMA"):
        n = MADE["cells"][block]
        assert f"| {block} | {n['lut']:,} | {n['lutram']} | {n['ff']:,} |" in text


# ------------------------------------------------------------------------------------- the scripts
SMALL = {"modules": {
    "small": {"ports": {"led": {"direction": "output", "bits": [9]}}, "netnames": {}, "cells": {
        "ps": {"type": "PS7", "port_directions": {"FCLKCLK": "output", "MAXIGP0ARREADY": "input", "MAXIGP0ARVALID": "output", "SAXIHP3ARADDR": "input"},
               "connections": {"FCLKCLK": [2, "x", "x", "x"], "MAXIGP0ARREADY": [3], "MAXIGP0ARVALID": [4], "SAXIHP3ARADDR": [5, "0", 6]}}}},
    "LUT2": {"ports": {}, "cells": {}, "netnames": {}}}}


def test_the_processor_becomes_ports_of_the_netlist():
    design = json.loads(json.dumps(SMALL))
    assert netlist.top_of(design) == "small"
    found = dict(netlist.cut(design))
    ports = design["modules"]["small"]["ports"]
    assert not design["modules"]["small"]["cells"]
    assert found == {"FCLKCLK0": "output", "MAXIGP0ARREADY": "input", "MAXIGP0ARVALID": "output", "SAXIHP3ARADDR0": "input", "SAXIHP3ARADDR1": "input", "SAXIHP3ARADDR2": "input"}
    assert ports["ps7_FCLKCLK0"] == {"direction": "input", "bits": [2]} and ports["ps7_SAXIHP3ARADDR1"] == {"direction": "output", "bits": ["0"]}


def test_the_frame_around_the_netlist_has_every_port_of_the_design():
    pins = {b + s: "" for b, s in (("MAXIGP0", "ARVALID"), ("MAXIGP0", "ARREADY"))}
    text = netlist.frame_of("chip", pins)
    ports = netlist.ports_of(netlist.RTL.read_text(encoding="utf-8"))
    assert {"clk", "rst_n", "moving", "m_hp_wdata", "s_gp_araddr"} < {n for _, n, _ in ports} and all(re.search(rf"^    {d} wire (\[{w - 1}:0\] )?{n},?$", text, flags=re.M) for d, n, w in ports)
    assert ".ps7_MAXIGP0ARVALID(s_gp_arvalid)" in text and ".ps7_SAXIHP3WDATA63(m_hp_wdata[63])" in text and ".ps7_FCLKRESETN0(rst_n)" in text


def yosys() -> str | None:
    return next((t for t in ("yosys", "yowasp-yosys") if shutil.which(t)), None)


@pytest.mark.skipif(yosys() is None, reason="needs Yosys")
@pytest.mark.parametrize("cell", list(netlist.MODELS))
def test_the_short_cell_models_say_what_those_of_yosys_say(tmp_path, cell):
    """For every value of the inputs, by SAT."""
    if cell == "CARRY4":
        check = """module check(input [3:0] di, s, input ci, cyinit, output differ); wire [3:0] co, o, co2, o2;
            CARRY4 a(.CO(co), .O(o), .CI(ci), .CYINIT(cyinit), .DI(di), .S(s));
            short b(.CO0(co2[0]), .CO1(co2[1]), .CO2(co2[2]), .CO3(co2[3]), .O0(o2[0]), .O1(o2[1]), .O2(o2[2]), .O3(o2[3]), .CI(ci), .CYINIT(cyinit),
                    .DI0(di[0]), .DI1(di[1]), .DI2(di[2]), .DI3(di[3]), .S0(s[0]), .S1(s[1]), .S2(s[2]), .S3(s[3]));
            assign differ = {co, o} != {co2, o2}; endmodule"""
    else:
        n, rng = int(cell[3:]), random.Random(cell)
        pins = ", ".join(f".I{k}(i[{k}])" for k in range(n))
        pairs = "".join(f"LUT{n} #(.INIT({2 ** n}'h{v:x})) x{k}(.O(a[{k}]), {pins}); short #(.INIT({2 ** n}'h{v:x})) y{k}(.O(b[{k}]), {pins});\n"
                        for k, v in enumerate(rng.getrandbits(2 ** n) for _ in range(4)))
        check = f"module check(input [{n - 1}:0] i, output differ); wire [3:0] a, b;\n{pairs}assign differ = a != b; endmodule"
    (tmp_path / "check.v").write_text(netlist.MODELS[cell].replace(f"module {cell}", "module short") + check + "\n")
    script = "read_verilog +/xilinx/cells_sim.v; read_verilog check.v; hierarchy -top check; proc; flatten; opt_clean; sat -verify -prove differ 0 check"
    r = subprocess.run([yosys(), "-q", "-p", script], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]


CHIP = shutil.which("yosys") and os.environ.get("OPENXC7")
# a counter, a memory, a multiplier with an accumulator, and a register the processor reads
SMALL_DESIGN = """module small_zynq (output wire [3:0] led);
    wire [3:0] fclk, resetn;
    wire clk, arvalid, rready;
    wire [31:0] araddr;
    BUFG buffer (.I(fclk[0]), .O(clk));
    reg [25:0] count = 0;
    reg [4:0]  at = 0;
    reg [7:0]  memory [0:31];
    reg [7:0]  read = 0, sum = 0;
    reg [17:0] x = 3, y = 5;
    reg [35:0] product = 0;
    reg        rvalid = 0;
    reg [31:0] rdata = 0;
    always @(posedge clk) begin
        count <= count + 1;
        at    <= at + 1;
        read  <= memory[count[4:0]];
        if (count[3]) memory[at] <= count[15:8];
        x       <= {x[16:0], count[3]};
        y       <= y + {10'd0, read};
        product <= x * y;
        sum     <= sum ^ product[30:23];
        if (arvalid && !rvalid) begin rvalid <= 1; rdata <= {sum, product[23:0]} ^ araddr; end
        else if (rready) rvalid <= 0;
    end
    PS7 ps (.FCLKCLK(fclk), .FCLKRESETN(resetn), .MAXIGP0ACLK(clk), .MAXIGP0ARADDR(araddr), .MAXIGP0ARVALID(arvalid), .MAXIGP0ARREADY(!rvalid),
            .MAXIGP0RDATA(rdata), .MAXIGP0RVALID(rvalid), .MAXIGP0RREADY(rready));
    assign led = {^sum, resetn[0], count[25:24]};
endmodule
"""


@pytest.mark.skipif(not CHIP, reason="needs Yosys and the tools of hw/pynq_z2/toolchain.sh (OPENXC7)")
def test_a_bitstream_that_is_not_the_netlist_is_found_out(tmp_path):
    """Is the proof of readback.py one that can fail? A design of a few hundred cells goes to a bitstream and back."""
    (tmp_path / "small_zynq.v").write_text(SMALL_DESIGN)
    subprocess.run(["yosys", "-q", "-p", "read_verilog small_zynq.v; synth_xilinx -family xc7 -flatten -top small_zynq; write_json small.json"], cwd=tmp_path, check=True)
    where = tmp_path / "seed_1"
    where.mkdir()
    build.run([build.tool(build.PNR), "--device", build.PART, "--json", tmp_path / "small.json", "-o", f"xdc={ROOT / 'hw' / 'pynq_z2' / 'pynq_z2.xdc'}",
               "-o", f"fasm={where / 'overlay.fasm'}", "-o", f"placement={where / 'placement.json'}", "--freq", "50", "-q"], where / "pnr.log", tmp_path)
    build.bitstream(tmp_path, 1, "0" * 16)
    prove = lambda name: readback.main(["--folder", str(where), "--netlist", str(tmp_path / name), "--out", str(tmp_path / "back"), "--json", str(tmp_path / "said.json")])  # noqa: E731
    said = lambda: json.loads((tmp_path / "said.json").read_text())                # noqa: E731
    assert prove("small.json") == 0 and said()["proved"] > 100 and said()["differ"] == said()["unknown"] == 0
    # the same bitstream against a netlist that is another one: a bit of a table, an input of a register, a pin of the processor
    design = json.loads((tmp_path / "small.json").read_text())
    cells = lambda d: d["modules"]["small_zynq"]["cells"].values()                 # noqa: E731

    def table(d):
        c = max((c for c in cells(d) if c["type"].startswith("LUT")), key=lambda c: c["type"])
        c["parameters"]["INIT"] = c["parameters"]["INIT"][:-1] + ("0" if c["parameters"]["INIT"][-1] == "1" else "1")

    def register(d):
        two = [c for c in cells(d) if c["type"] == "FDRE" and c["connections"]["D"] != c["connections"]["Q"]][:2]
        two[0]["connections"]["D"], two[1]["connections"]["D"] = two[1]["connections"]["D"], two[0]["connections"]["D"]

    def processor(d):
        data = next(c for c in cells(d) if c["type"] == "PS7")["connections"]["MAXIGP0RDATA"]
        data[3], data[4] = data[4], data[3]
    for change in (table, register, processor):
        other = json.loads(json.dumps(design))
        change(other)
        (tmp_path / "other.json").write_text(json.dumps(other))
        assert prove("other.json") == 1 and said()["differ"] > 0, change.__name__
