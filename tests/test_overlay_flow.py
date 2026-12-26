"""The hardware build flow: the wiring of the accelerator, the block design of the Ultra96-V2 overlay, the build script, the two
HLS projects, and the deadline timer.

The separation the paper's guarantees rest on is in the wiring of the RTL: these tests read the instances of
hw/rtl/accord_system.v and accord_path.v and say which part may drive which. Inside the shell the separation is checked on
its netlist (tests/test_formal.py).

The real scripts (hw/ultra96/overlay.tcl, hw/ultra96/build_overlay.sh, hls/scripts/run_hls.tcl) run under tclsh against
recording stand-ins for the Vivado and Vitis HLS commands (tests/accord_fakes); the tests then read the recorded projects,
cells, properties and connections. This checks what the scripts ask the tools for; it does not run Vivado or Vitis HLS. The timer
test runs the Verilog testbench under Icarus Verilog. Tests are skipped when their tool is missing.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from accord import shell, stream as st
from accord.config import ANCHOR, ENVELOPE
from accord.contract import Contract
from accord.demo import Digits, hls_stress_contract, hls_test_contract
from accord.rtl import GENERATED
from accord.ultra96 import DESIGN, HPM0

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "hw" / "rtl"
FAKES = ROOT / "tests" / "accord_fakes"
needs_tcl = pytest.mark.skipif(not all(shutil.which(t) for t in ("tclsh", "bash")), reason="needs tclsh and bash")


# ------------------------------------------------------------------------------ the wiring of the accelerator
def ports(module: str) -> dict:
    """Port name -> direction, from the source of a module."""
    src = (RTL / f"{module}.v").read_text()
    head = src[src.index(f"module {module}"):]
    return {m.group(2): m.group(1) for m in re.finditer(r"^\s*(input|output)\s+(?:wire|reg)?\s*(?:signed)?\s*(?:\[[^\]]*\])?\s*(\w+)", head[:head.index("\n);")], re.M)}


def instances(module: str) -> dict:
    """Instance name -> (module, {port: the expression at it}), from the source of a module."""
    src = re.sub(r"//[^\n]*", "", (RTL / f"{module}.v").read_text())
    out = {}
    for m in re.finditer(r"^\s+(accord_\w+)\s+(?:#\([^;]*?\)\s*)?(\w+)\s*\((.*?)\);", src, re.M | re.S):
        out[m.group(2)] = (m.group(1), {k: v.strip() for k, v in re.findall(r"\.(\w+)\(([^()]*)\)", m.group(3))})
    return out


def links(module: str) -> set:
    """(driver, load) for every wire between two instances of a module, as "instance.port"."""
    drives, loads = {}, {}
    for name, (kind, pins) in instances(module).items():
        way = ports(kind) if (RTL / f"{kind}.v").is_file() else ENGINE_PORTS
        assert set(pins) == set(way), f"{module}.{name}: {set(pins) ^ set(way)}"            # every port is connected, by name
        for port, wire in pins.items():
            (drives if way[port] == "output" else loads).setdefault(re.sub(r"\[[^\]]*\]", "", wire), []).append(f"{name}.{port}")
    return {(d, e) for wire in drives for d in drives[wire] for e in loads.get(wire, ())}


# accord_sbe is generated (accord/engine.py), with these ports
ENGINE_PORTS = {"clk": "input", "rst_n": "input", "s_img_tdata": "input", "s_img_tvalid": "input", "s_img_tready": "output",
                "m_frame_tdata": "output", "m_frame_tlast": "output", "m_frame_tvalid": "output",
                "m_base_tdata": "output", "m_base_tlast": "output", "m_base_tvalid": "output", "m_base_tready": "input"}


def stream(a: str, b: str) -> set:
    """The four wires of a stream from port group ``a`` to ``b``, both as "instance.prefix"."""
    return {(f"{a}_{k}", f"{b}_{k}") for k in ("tdata", "tlast", "tvalid")} | {(f"{b}_tready", f"{a}_tready")}


def test_the_layers_of_the_accelerator_meet_only_in_the_shell():
    parts = instances("accord_path")
    assert {n: m for n, (m, _) in parts.items()} == {"control": "accord_axil_decoder", "shell": "accord_pl_shell", "producer": "accord_producer_ip",
                                                     "checker_ip": "accord_checker_ip"}       # the paper's two IPs, and nothing else from HLS
    between = {(a, b) for a, b in links("accord_path") if "control" not in (a.split(".")[0], b.split(".")[0])}
    # the producer gets the frame from the tap, talks to the checker through two queues, and holds the write port of the payload buffer
    # and the count of retired frames, for its frame window
    speculative = stream("shell.m_frame", "producer.s_frame") | stream("producer.m_evidence", "shell.s_evidence") | stream("producer.m_witness", "shell.s_witness")
    speculative |= {("producer.payload_Addr_A", "shell.pa_addr"), ("producer.payload_EN_A", "shell.pa_en"), ("producer.payload_WEN_A", "shell.pa_we"),
                    ("producer.payload_Din_A", "shell.pa_din"), ("shell.pa_dout", "producer.payload_Dout_A"), ("shell.retired", "producer.retired")}
    # the checker gets the base logits from the Base FIFO, evidence and records from the queues, and reads the payload buffer
    trusted = stream("shell.m_base", "checker_ip.s_base") | stream("shell.m_evidence", "checker_ip.s_evidence") | stream("shell.m_witness", "checker_ip.s_witness")
    trusted |= stream("checker_ip.m_out", "shell.s_out")
    trusted |= {("checker_ip.payload_Addr_A", "shell.pb_addr"), ("checker_ip.payload_EN_A", "shell.pb_en"), ("shell.pb_dout", "checker_ip.payload_Dout_A"),
                ("shell.expired", "checker_ip.deadline_expired")}
    assert between == speculative | trusted
    # so no wire joins the two IPs, the checker has no pin to write a payload row with, and no port carries a grant
    assert not any({a.split(".")[0], b.split(".")[0]} == {"producer", "checker_ip"} for a, b in between)
    assert not {p for p in ports("accord_checker_ip") if "WEN" in p or "Din" in p}
    assert not any("grant" in p.lower() for m in ("accord_producer_ip", "accord_checker_ip", "accord_pl_shell") for p in ports(m))
    # what is common to both is the control port of the PS: address and data lines, and a handshake of each block's own
    for ip, k in (("producer", 1), ("checker_ip", 2)):
        for pin, wire in parts[ip][1].items():
            if pin.startswith("s_axi_control_") and pin.endswith(("valid", "awready", "wready", "arready")) and not pin.endswith("_awready"):
                assert re.search(rf"\[{k}\]$", wire) or pin.endswith("ready"), (pin, wire)


def test_nothing_reaches_back_into_the_base_engine_but_the_base_fifo():
    """The base engine gives its lattice to the tap and never waits for it: the ready line of that stream ends in the void
    (accord_frame_tap.v proves it constant), so the one hold on the engine is the Base FIFO, which the checker IP empties."""
    parts = instances("accord_system")
    assert {n: m for n, (m, _) in parts.items()} == {"base_engine": "accord_sbe", "relation_path": "accord_path"}
    into = {(a, b) for a, b in links("accord_system") if b.startswith("base_engine.")}
    assert into == {("relation_path.s_base_tready", "base_engine.m_base_tready")}
    out = {(a, b) for a, b in links("accord_system") if a.startswith("base_engine.")}
    assert {b for _, b in out} == {"relation_path.enter_tready", *(f"relation_path.s_{s}_{k}" for s in ("base", "frame") for k in ("tdata", "tlast", "tvalid"))}
    src = (RTL / "accord_system.v").read_text()
    assert ".FRAME_DROP(1)" in src and "frame_tready" not in ENGINE_PORTS and len(re.findall(r"\bframe_tready\b", src)) == 3    # declared, connected, unused


def test_the_ps_moves_images_and_results_and_reads_registers():
    parts = instances("accord_ultra96")
    assert {n: m for n, (m, _) in parts.items()} == {"bridge": "accord_reg_bridge", "dma": "accord_dma", "accelerator": "accord_system"}
    data = {(a, b) for a, b in links("accord_ultra96") if "bridge" not in (a.split(".")[0], b.split(".")[0])}
    assert data == stream("dma.m_img", "accelerator.s_img") | stream("accelerator.m_out", "dma.s_out")


# ------------------------------------------------------------------------------ the block design
def collected(tmp_path, *args) -> Path:
    out = tmp_path / "verilog"
    r = subprocess.run([sys.executable, str(ROOT / "hw" / "ultra96" / "collect.py"), str(out), *map(str, args)], capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    return out


def build(tmp_path, verilog, *extra, **env):
    out = tmp_path / "out"
    e = dict(os.environ, PATH=f"{FAKES}:{os.environ['PATH']}", ACCORD_FAKE_LOG=str(tmp_path / "rec.tsv"))
    e.update({k: str(v) for k, v in env.items()})
    r = subprocess.run(["vivado", "-mode", "batch", "-source", str(ROOT / "hw" / "ultra96" / "overlay.tcl"), "-tclargs", str(verilog), str(out), *map(str, extra)],
                       env=e, capture_output=True, text=True, timeout=120)
    rec = [ln.split("\t") for ln in (tmp_path / "rec.tsv").read_text().splitlines()] if (tmp_path / "rec.tsv").exists() else []
    return r, out, rec


# file names that stand as defaults in a module and are always replaced where it is used
DEFAULTS = {"weights.mem", "requant.mem", "head.mem", "array.mem", "array_a.mem", "array_b.mem"}


def test_the_design_is_collected_whole(tmp_path):
    net = Digits()
    out = collected(tmp_path)
    names = {f.name for f in out.iterdir()}
    assert names == {*DESIGN, *GENERATED, "accord_sbe.v", "parameters.tcl", *(f.name for f in net.rtl.glob("*.mem")), *(f"sbe_w{k}.mem" for k in range(7)),
                     *(f"sbe_q{k}.mem" for k in range(7)), "sbe_head.mem"}
    # every module that is used is there, and every memory image a module names
    text = "\n".join(re.sub(r"//[^\n]*", "", (out / n).read_text()) for n in names if n.endswith(".v"))
    defined = set(re.findall(r"^\s*module\s+(\w+)", text, re.M))
    assert set(re.findall(r"^\s+(accord_\w+|chk_\w+|prd_\w+)\s+(?:#\(|\w+\s*\()", text, re.M)) <= defined
    assert set(re.findall(r'"([\w.]+\.mem)"', text)) - DEFAULTS == {n for n in names if n.endswith(".mem")}
    # Verilog of another contract, or an engine with another number of classes, does not belong to it
    for args, why in ((["--gen", ROOT / "hw" / "gen"], "was generated for contract"),):
        r = subprocess.run([sys.executable, str(ROOT / "hw" / "ultra96" / "collect.py"), str(tmp_path / "x"), *map(str, args)], capture_output=True, text=True)
        assert r.returncode != 0 and why in r.stderr and not (tmp_path / "x").exists()


@needs_tcl
def test_the_block_design_is_the_ps_and_one_module(tmp_path):
    verilog = collected(tmp_path)
    r, out, rec = build(tmp_path, verilog)
    assert r.returncode == 0, r.stdout + r.stderr
    cells = {x[1]: x[2] for x in rec if x[0] == "cell"}
    assert {n: v.split(":")[-1] for n, v in cells.items()} == {"ps": "zynq_ultra_ps_e", "rst": "proc_sys_reset", "accord": "accord_ultra96"}
    assert next(x[2] for x in rec if x[0] == "project") == "xczu3eg-sbva484-1-e"                          # the Ultra96-V2
    # registers one way, memory the other, one clock, and nothing else
    assert {(x[1], x[2]) for x in rec if x[0] == "intf"} == {("ps/M_AXI_HPM0_FPD", "accord/s_ctl"), ("accord/m_mem", "ps/S_AXI_HP0_FPD")}
    nets = {(x[1], x[2]) for x in rec if x[0] == "net"}
    clock = {("ps/pl_clk0", p) for p in ("rst/slowest_sync_clk", "accord/clk", "ps/maxihpm0_fpd_aclk", "ps/saxihp0_fpd_aclk")}
    assert nets == clock | {("ps/pl_resetn0", "rst/ext_reset_in"), ("rst/peripheral_aresetn", "accord/rst_n")}
    # the interfaces and pins named here are those of the module, whole
    way = ports("accord_ultra96")
    axi = {f"{c}{x}" for c in ("ar", "aw") for x in ("addr", "len", "size", "burst", "valid", "ready")} | {
        f"{c}{x}" for c in ("r", "w") for x in ("data", "last", "valid", "ready")} | {"rresp", "wstrb", "bresp", "bvalid", "bready"}
    for bus, master in (("s_ctl", False), ("m_mem", True)):
        mine = {p.removeprefix(bus + "_") for p in way if p.startswith(bus)}
        assert axi <= mine and way[f"{bus}_arvalid"] == ("output" if master else "input") and way[f"{bus}_rdata"] == ("input" if master else "output")
    assert {p for p in way if not p.startswith(("s_ctl_", "m_mem_"))} == {"clk", "rst_n", "moving"}
    # the files, and the registers where the driver looks for them
    assert {Path(x[1]).name for x in rec if x[0] == "file" and "wrapper" not in x[1]} == {f.name for f in verilog.iterdir()} - {"parameters.tcl"}
    assert ["address", "accord/s_ctl/*", f"0x{HPM0:08X}"] in rec
    assert json.loads((out / "timing.json").read_text()) == {"clock_mhz": 200, "wns_ns": 0.42, "timing_met": True}
    for f in ("accord.bit", "accord.hwh", "utilization.rpt", "timing_summary.rpt"):
        assert (out / f).is_file(), f


@needs_tcl
def test_the_marks_for_an_instrument_stand_beside_the_design_when_they_are_asked_for(tmp_path):
    verilog = collected(tmp_path)
    r, _, plain = build(tmp_path, verilog)
    r, out, rec = build(tmp_path, verilog, ACCORD_MARKER=1)
    assert r.returncode == 0, r.stdout + r.stderr
    kinds = {x[1]: x[2] for x in rec if x[0] == "cell"}
    assert kinds["marker"] == "accord_marker" and any(x[0] == "file" and Path(x[1]).name == "accord_marker.v" and Path(x[1]).is_file() for x in rec)
    # it listens to the accelerator and drives two pins; nothing else of the design is another one than without it
    more = [x for x in rec if x not in plain]
    assert [x for x in plain if x not in rec] == [] and all("mark" in " ".join(x) for x in more), more
    assert {(x[1], x[2]) for x in rec if x[0] == "net" and "marker" in " ".join(x)} == {
        ("ps/pl_clk0", "marker/clk"), ("rst/peripheral_aresetn", "marker/rst_n"), ("accord/moving", "marker/moving"),
        ("marker/busy", "mark_busy"), ("marker/frame", "mark_frame")}
    assert ports("accord_marker") == {"clk": "input", "rst_n": "input", "moving": "input", "busy": "output", "frame": "output"}
    assert {(x[1], x[2]) for x in rec if x[0] == "port"} == {("mark_busy", "O"), ("mark_frame", "O")}
    P = shell.parameters(Digits().contract, engine=True)
    prop = {x[2]: int(x[3]) for x in rec if x[0] == "prop" and x[1] == "marker"}
    assert prop == {f"CONFIG.{k}": P[k] for k in ("IMAGE_WORDS", "OUT_WORDS")}
    # two free pins of the low-speed connector, in the bank of 1.8 V
    xdc = (out / "marker.xdc").read_text()
    assert re.findall(r"PACKAGE_PIN (\w+) IOSTANDARD (\w+)\} \[get_ports (\w+)\]", xdc) == [("A6", "LVCMOS18", "mark_busy"), ("C7", "LVCMOS18", "mark_frame")]
    assert json.loads((out / "timing.json").read_text())["marker"] is True


@needs_tcl
def test_the_overlay_has_the_papers_clock_deadline_and_queue_depths(tmp_path):
    r, out, rec = build(tmp_path, collected(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    prop = {(x[1], x[2]): x[3] for x in rec if x[0] == "prop"}
    assert int(prop[("ps", "CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ")]) == ENVELOPE.clock_mhz == 200
    assert (prop[("ps", "CONFIG.PSU__MAXIGP0__DATA_WIDTH")], prop[("ps", "CONFIG.PSU__SAXIGP2__DATA_WIDTH")]) == ("32", "64")
    got = {k.split(".")[1]: int(v) for (cell, k), v in prop.items() if cell == "accord"}
    c = Digits().contract
    check_parameters(got, c, engine=True)
    assert got["T_MAX"] == ANCHOR.T_MAX == 80_000
    # one synthesis run whose options reach the accelerator, and an implementation that aims at the clock
    assert prop[("accord_bd.bd", "synth_checkpoint_mode")] == "None" and prop[("synth_1", "STEPS.SYNTH_DESIGN.ARGS.RETIMING")] == "true"
    assert prop[("impl_1", "strategy")] == "Performance_ExplorePostRoutePhysOpt"
    # the defaults of the sources are the anchor's, so a simulation without parameters is a simulation of this design
    for module, engine in (("accord_ultra96", True), ("accord_system", True), ("accord_pl_shell", False)):
        src = (RTL / f"{module}.v").read_text()
        defaults = {k: int(v) for k, v in re.findall(r"^\s*parameter integer (\w+)\s*=\s*(\d+)", src, re.M)}
        want = shell.parameters(c, engine)
        assert defaults == (want if engine else {**want, "FRAME_DROP": 1}), module


def check_parameters(got: dict, c, engine: bool = False):
    """The parameters accord.shell.parameters derives for contract c: queues that hold the paper's depths in packets (Fig. 1), a
    tap of two frames, a memory of NONREUSE frame slots, the deadline with its guard band, and a timer counter for every
    frame that can be in the system."""
    size = st.sizes(c.a, c.ncls)
    assert got == shell.parameters(c, engine)
    need = {"BASE": ENVELOPE.q_base * size["base"], "WITNESS": ENVELOPE.q_witness * size["witness"], "OUT": ENVELOPE.q_out * size["out"],
            "EVIDENCE": c.a.NONREUSE * size["evidence"], "FRAME": 2 * size["frame"]}
    assert (ENVELOPE.q_base, ENVELOPE.q_witness, ENVELOPE.q_out) == (4, 32, 4)
    for q, words in need.items():
        depth = 1 << got[f"AW_{q}"]
        assert words <= depth < 2 * max(words, 16), (q, depth, words)
    assert size["payload"] == c.a.NONREUSE * c.a.N * (c.a.DC // 4 + 2) <= 1 << got["AW_PAYLOAD"] < 2 * max(size["payload"], 16)
    assert (got["FRAME_WORDS"], got["OUT_WORDS"]) == (size["frame"], size["out"])
    assert got["IMAGE_WORDS"] == 1 + 32 * 32 * 3 // 4 if engine else got["ENTER_WORDS"] == size["base"]
    depth = got["TIMER_DEPTH"]
    assert depth & (depth - 1) == 0 and depth >= ((1 << got["AW_BASE"]) + 1) // size["base"] + 3 + (shell.ENGINE_FRAMES if engine else 0)
    # the guard band covers the longest piece of work between two looks at the timer, the output packet, and the way out
    # of every frame that can wait behind the late one (what the generated RTL needs of it: tests/test_path.py)
    steps = shell.checker_steps(c)
    assert got["T_GUARD"] == shell.guard(c) >= 2 * max(steps.values()) + size["out"] + (shell.frames_in_system(c) - 1) * steps["late"]
    assert got["T_GUARD"] < got["T_MAX"] // 30
    assert (shell.PROBE_BINS << got["HIST_SHIFT"]) >= got["T_MAX"] * 3 // 2


@pytest.mark.parametrize("make", [hls_test_contract, hls_stress_contract])
@pytest.mark.parametrize("engine", [False, True])
def test_the_parameters_follow_the_contract(make, engine):
    check_parameters(shell.parameters(make(), engine), make(), engine)


@needs_tcl
def test_another_clock_can_be_asked_for_and_is_written_down(tmp_path):
    r, out, rec = build(tmp_path, collected(tmp_path), ACCORD_CLOCK_MHZ=150)
    assert r.returncode == 0 and ["prop", "ps", "CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ", "150"] in rec
    assert json.loads((out / "timing.json").read_text())["clock_mhz"] == 150 and "at 150 MHz" in r.stdout


@needs_tcl
def test_the_block_design_stops_on_missed_timing_and_on_a_missing_design(tmp_path):
    r, out, _ = build(tmp_path, collected(tmp_path), FAKE_WNS="-0.31")
    assert r.returncode == 1 and "timing not met" in r.stdout
    assert json.loads((out / "timing.json").read_text())["timing_met"] is False and not (out / "accord.bit").exists()
    r, out, _ = build(tmp_path, tmp_path / "nowhere")
    assert r.returncode == 1 and "holds no design" in r.stdout
    r = subprocess.run(["bash", str(FAKES / "vivado"), "-source", str(ROOT / "hw" / "ultra96" / "overlay.tcl")],
                       env=dict(os.environ, ACCORD_FAKE_LOG=os.devnull), capture_output=True, text=True)
    assert r.returncode == 2 and "usage" in r.stdout


# ------------------------------------------------------------------------------ the two HLS projects
def hls(tmp_path, *args, **env):
    log = tmp_path / "hls.tsv"
    log.unlink(missing_ok=True)
    e = dict(os.environ, PATH=f"{FAKES}:{os.environ['PATH']}", ACCORD_FAKE_HLS_LOG=str(log))
    e.update({k: str(v) for k, v in env.items()})
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    r = subprocess.run(["vitis_hls", "-f", str(ROOT / "hls" / "scripts" / "run_hls.tcl"), "-tclargs", *map(str, args)], cwd=work, env=e,
                       capture_output=True, text=True, timeout=120)
    rec = [ln.split("\t") for ln in log.read_text().splitlines()] if log.exists() else []
    return r, rec


@pytest.fixture
def contract_dir(tmp_path):
    inc = tmp_path / "include"
    r = subprocess.run([sys.executable, str(ROOT / "contract" / "gen_contract.py"), "--test-contract", "--out", str(inc / "accord_contract.h")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return inc


@needs_tcl
@pytest.mark.parametrize("argv", ["tclargs", "full"])
def test_hls_script_builds_one_project_per_ip_from_its_own_sources(tmp_path, contract_dir, argv):
    r, rec = hls(tmp_path, contract_dir, "csynth", "export", FAKE_HLS_ARGV=argv)
    assert r.returncode == 0, r.stdout + r.stderr
    tops = {x[1]: x[2] for x in rec if x[0] == "top"}
    assert tops == {"proj_producer": "accord_producer", "proj_checker": "accord_checker"}       # the paper's two IPs
    files = {p: {Path(x[2]).name for x in rec if x[0] == "file" and x[1] == p} for p in tops}
    assert files["proj_producer"] == {"accord_producer_top.cpp"}
    assert files["proj_checker"] == {"accord_checker_top.cpp", "accord_checker.cpp", "accord_gate.cpp"}
    assert not files["proj_producer"] & files["proj_checker"] and not [x for x in rec if x[0] == "tb"]
    assert {x[2] for x in rec if x[0] == "part"} == {"xczu3eg-sbva484-1-e"}
    assert {float(x[2]) for x in rec if x[0] == "clock"} == {1000 / ENVELOPE.clock_mhz}           # 5 ns: 200 MHz
    assert all(str(contract_dir) in x[3] for x in rec if x[0] == "file")
    assert [x[1] for x in rec if x[0] == "csynth"] == ["proj_producer", "proj_checker"]
    exports = [x for x in rec if x[0] == "export"]
    assert len(exports) == 2 and all({"accord", "hls", "1.0", "ip_catalog"} <= set(x) for x in exports)


@needs_tcl
def test_hls_script_csim_and_its_error_exits(tmp_path, contract_dir):
    golden = tmp_path / "golden.txt"
    golden.write_text("")
    r, rec = hls(tmp_path, contract_dir, golden, "csim")
    assert r.returncode == 0, r.stdout + r.stderr
    assert [x[1] for x in rec if x[0] == "project"] == ["proj_csim"] and [x for x in rec if x[0] == "csim"][0][2] == str(golden)
    assert {Path(x[2]).name for x in rec if x[0] == "tb"} == {"tb_accord.cpp"} and not [x for x in rec if x[0] == "csynth"]
    r, _ = hls(tmp_path, contract_dir, "csim")
    assert r.returncode == 1 and "golden" in r.stdout
    r, _ = hls(tmp_path, tmp_path / "nowhere")
    assert r.returncode == 1 and "accord_contract.h" in r.stdout
    r, _ = hls(tmp_path)
    assert r.returncode == 1 and "usage" in r.stdout
    r, rec = hls(tmp_path, contract_dir, "csynth", FAKE_HLS_FAIL="proj_producer")
    assert r.returncode == 1 and not [x for x in rec if x[0] == "export"]


# ------------------------------------------------------------------------------ the whole build
def build_all(tmp_path, *args, **env):
    e = dict(os.environ, PATH=f"{FAKES}:{os.environ['PATH']}", ACCORD_FAKE_LOG=str(tmp_path / "rec.tsv"), PYTHON=sys.executable)
    e.update({k: str(v) for k, v in env.items()})
    return subprocess.run(["bash", str(ROOT / "hw" / "ultra96" / "build_overlay.sh"), *map(str, args)], env=e, capture_output=True, text=True, timeout=600)


@needs_tcl
def test_the_build_script_goes_from_a_network_to_the_files_for_the_board(tmp_path):
    out, net = tmp_path / "out", Digits()
    r = build_all(tmp_path, "--digits", out)
    assert r.returncode == 0, r.stdout + r.stderr
    assert [ln.split("]")[0] for ln in r.stdout.splitlines() if ln.startswith("[")] == ["[1/3", "[2/3", "[3/3"]
    board = out / "board"
    assert {f.name for f in board.iterdir()} == {"accord.bit", "accord.hwh", "contract.json", "engine.npz", "overlay.json"}
    assert Contract.from_json((board / "contract.json").read_text()).digest() == net.contract.digest()
    assert (board / "engine.npz").read_bytes() == (net.where / "engine.npz").read_bytes()
    assert json.loads((board / "overlay.json").read_text())["clock_mhz"] == 200 and "bringup.py --board board" in r.stdout
    # a network of one's own, with the Verilog of its IPs at hand
    r = build_all(tmp_path, net.where / "contract.json", net.where / "engine.npz", tmp_path / "mine", net.rtl)
    assert r.returncode == 0, r.stdout + r.stderr
    assert {f.name: f.read_bytes() for f in (tmp_path / "mine" / "verilog").iterdir()} == {f.name: f.read_bytes() for f in (out / "verilog").iterdir()}


@needs_tcl
def test_the_build_script_stops_at_the_first_failing_step(tmp_path):
    net, out = Digits(), tmp_path / "out"
    r = build_all(tmp_path, "--digits", out, FAKE_WNS="-0.2")
    assert r.returncode != 0 and "timing not met" in r.stdout and not (out / "overlay" / "accord.bit").exists() and not (out / "board").exists()
    assert json.loads((out / "overlay" / "timing.json").read_text())["timing_met"] is False
    r = build_all(tmp_path, net.where / "contract.json", net.where / "engine.npz", tmp_path / "other", ROOT / "hw" / "gen")
    assert r.returncode != 0 and "was generated for contract" in r.stderr and not (tmp_path / "other" / "overlay").exists()
    r = build_all(tmp_path, tmp_path / "missing.json", net.where / "engine.npz", out)
    assert r.returncode == 1 and "not found" in r.stderr
    for args in ((), ("--digits",), ("a", "b")):
        r = build_all(tmp_path, *args)
        assert r.returncode == 2 and "--digits <out_dir>" in r.stderr, args
    r = subprocess.run(["bash", str(ROOT / "hw" / "ultra96" / "build_overlay.sh"), "--digits", str(out)], env=dict(os.environ, PATH="/usr/bin:/bin"), capture_output=True, text=True)
    assert r.returncode == 1 and "vivado not found" in r.stderr
    # for a contract without Verilog the open HLS tool has to make it, and the script says so when the tool is not there
    if shutil.which("bambu") is None:
        r = build_all(tmp_path, net.where / "contract.json", net.where / "engine.npz", tmp_path / "third", BAMBU="/nowhere/bambu")
        assert r.returncode != 0 and "bambu not found" in r.stderr and not (tmp_path / "third" / "overlay").exists()


needs_iverilog = pytest.mark.skipif(not all(shutil.which(t) for t in ("iverilog", "vvp", "make")), reason="needs Icarus Verilog")


@needs_iverilog
def test_deadline_timer_rtl_passes_its_testbench(tmp_path):
    r = subprocess.run(["make", "-C", str(RTL), "test", f"BUILD={tmp_path}"], capture_output=True, text=True)
    assert r.returncode == 0 and "PASS" in r.stdout and "FAIL" not in r.stdout, r.stdout + r.stderr
    assert int(re.search(r"PASS (\d+) checks", r.stdout).group(1)) >= 32


# (what the edit breaks, text in the RTL, replacement)
TIMER_MUTANTS = [
    ("expires one cycle early", "head_age > T_MAX", "head_age >= T_MAX"),
    ("starts again at the second word of a packet", "at_header <= in_word == IN_WORDS - 1;", "at_header <= in_word == 16'd0;"),
    ("a retired frame keeps its counter", "head <= head + 1'b1;", "head <= head;"),
    ("a frame without a counter goes unnoticed", "if (push & ~push_ok) overflow <= 1'b1;", ""),
    ("a stalled word counts", "wire in_beat   = in_tvalid & in_tready;", "wire in_beat   = in_tvalid;"),
    ("retires one word early", "out_word == OUT_WORDS - 2;", "out_word == OUT_WORDS - 3;"),
    ("a new frame inherits an old age", "age[tail]  <= {AGE_BITS{1'b0}};", "age[tail]  <= age[tail];"),
    ("a stray output packet frees a counter", "wire pop       = out_last & (count != 0);", "wire pop       = out_last;"),
    ("every output word counts as a retired frame", "wire out_last  = out_beat & at_last;", "wire out_last  = out_beat;"),
    ("a stalled output word counts as retired", "wire out_beat  = out_tvalid & out_tready;", "wire out_beat  = out_tvalid;"),
    ("the retired count survives a reset", "retired <= 32'd0;", ""),
    ("the retired count stops while no frame is tracked", "if (out_last) retired <= retired + 32'd1;", "if (pop) retired <= retired + 32'd1;"),
    ("a stray output packet gives a retirement strobe", "assign retire_strobe = pop;", "assign retire_strobe = out_last;"),
    ("no retirement strobe", "assign retire_strobe = pop;", "assign retire_strobe = 1'b0;"),
]


@needs_iverilog
@pytest.mark.parametrize("name,old,new", TIMER_MUTANTS, ids=[m[0] for m in TIMER_MUTANTS])
def test_the_timer_testbench_catches_a_broken_timer(tmp_path, name, old, new):
    src = (RTL / "accord_deadline_timer.v").read_text()
    assert src.count(old) == 1, f"mutation site not found: {old!r}"
    (tmp_path / "accord_deadline_timer.v").write_text(src.replace(old, new))
    r = subprocess.run(["iverilog", "-g2005", "-o", str(tmp_path / "tb"), str(tmp_path / "accord_deadline_timer.v"),
                        str(RTL / "tb_deadline_timer.v")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run(["vvp", str(tmp_path / "tb")], capture_output=True, text=True, timeout=60)
    assert "FAIL" in r.stdout and "PASS" not in r.stdout, f"the testbench passes with: {name}"
