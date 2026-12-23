"""The hardware build flow: the two HLS projects, the block design around the two IPs and the shell, and the deadline timer.
The IPs may come from Vitis HLS or from the open HLS flow; the block design is the same.

The real scripts (hls/scripts/run_hls.tcl, hw/pl/accord_overlay.tcl, hw/pl/build_overlay.sh) run under tclsh
against recording stand-ins for the Vitis HLS and Vivado commands (tests/accord_fakes); the tests then read the
recorded projects, cells, properties and connections. This checks what the scripts ask the tools for, above
all the separation the paper's guarantees rest on; it does not run Vitis HLS or Vivado. Inside the shell the
separation is checked on its netlist (tests/test_formal.py). The timer test runs the Verilog testbench under
Icarus Verilog. Tests are skipped when their tool is missing.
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
from accord.demo import hls_stress_contract, hls_test_contract
from accord.virtual import REGMAP

ROOT = Path(__file__).resolve().parents[1]
FAKES = ROOT / "tests" / "accord_fakes"
needs_tcl = pytest.mark.skipif(not all(shutil.which(t) for t in ("tclsh", "bash")), reason="needs tclsh and bash")


def build(tmp_path, *extra, **env):
    out = tmp_path / "out"
    e = dict(os.environ, PATH=f"{FAKES}:{os.environ['PATH']}", ACCORD_FAKE_LOG=str(tmp_path / "rec.tsv"), ACCORD_OVERLAY_PARAMS="")
    e.update({k: str(v) for k, v in env.items()})
    r = subprocess.run(["vivado", "-mode", "batch", "-source", str(ROOT / "hw" / "pl" / "accord_overlay.tcl"), "-tclargs",
                        str(tmp_path / "ip_repo"), str(out), *map(str, extra)], env=e, capture_output=True, text=True, timeout=120)
    rec = [ln.split("\t") for ln in (tmp_path / "rec.tsv").read_text().splitlines()] if (tmp_path / "rec.tsv").exists() else []
    return r, out, rec


SHELL_FILES = ["accord_axis_fifo.v", "accord_tdp_ram.v", "accord_deadline_timer.v", "accord_probe.v", "accord_pl_shell.v"]


@needs_tcl
def test_overlay_holds_two_hls_ips_and_the_shell_and_keeps_the_layers_apart(tmp_path):
    r, out, rec = build(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    cells = {x[1]: x[2] for x in rec if x[0] == "cell"}
    hls = {n: v for n, v in cells.items() if v.startswith("accord:hls:")}
    assert set(hls) == {"accord_producer", "accord_checker"}                 # the paper's two HLS IPs, nothing else from HLS
    # everything between the PS and the two IPs is the RTL shell, the same files hw/sim simulates and hw/formal checks
    assert cells["shell"] == "accord_pl_shell"
    assert set(cells) == {"ps", "rst", "accord_producer", "accord_checker", "shell", "fault_none", "dma_base", "dma_producer"}
    assert sorted(Path(x[1]).name for x in rec if x[0] == "file" and "wrapper" not in x[1]) == sorted(SHELL_FILES)
    assert not any("blk_mem" in v or "fifo" in v for v in cells.values())    # no queue and no memory beside the shell's
    intf = {(x[1], x[2]) for x in rec if x[0] == "intf"}
    nets = {(x[1], x[2]) for x in rec if x[0] == "net"}
    # the base logits reach the checker through the Base FIFO of the shell alone
    assert ("dma_base/M_AXIS_MM2S", "shell/s_base") in intf and ("shell/m_base", "accord_checker/s_base") in intf
    # the producer is fed by its own DMA channel and by nothing of the base path, so it cannot stall that path
    assert {a for a, b in intf if b.startswith("accord_producer/")} == {"dma_producer/M_AXIS_MM2S"}
    assert {b for a, b in intf if a.startswith("dma_producer/")} == {"accord_producer/s_frame"}
    # the producer talks to the checker through the evidence and witness queues of the shell and no other stream
    assert {b for a, b in intf if a.startswith("accord_producer/")} == {"shell/s_evidence", "shell/s_witness"}
    assert {a for a, b in intf if b.startswith("accord_checker/")} == {"shell/m_base", "shell/m_evidence", "shell/m_witness"}
    assert {b for a, b in intf if a.startswith("accord_checker/")} == {"shell/s_out"}
    assert not any({a.split("/")[0], b.split("/")[0]} == {"accord_producer", "accord_checker"} for a, b in intf | nets)
    # the only writer of the output stream is the checker; it goes to the PS through the output queue
    assert [a for a, b in intf if b == "shell/s_out"] == ["accord_checker/m_out"] and ("shell/m_out", "dma_base/S_AXIS_S2MM") in intf
    # the payload buffer: the producer drives the write port, the checker the read port, which has no pin to write with
    port_a = {b: a for a, b in nets if b.startswith("shell/pa_")}
    assert port_a == {"shell/pa_addr": "accord_producer/payload_Addr_A", "shell/pa_en": "accord_producer/payload_EN_A",
                      "shell/pa_we": "accord_producer/payload_WEN_A", "shell/pa_din": "accord_producer/payload_Din_A"}
    port_b = {b: a for a, b in nets if b.startswith("shell/pb_")}
    assert port_b == {"shell/pb_addr": "accord_checker/payload_Addr_A", "shell/pb_en": "accord_checker/payload_EN_A"}
    assert ("shell/pa_dout", "accord_producer/payload_Dout_A") in nets and ("shell/pb_dout", "accord_checker/payload_Dout_A") in nets
    assert not any(a in ("accord_checker/payload_WEN_A", "accord_checker/payload_Din_A") for a, b in nets)
    # nothing of the speculative layer drives a pin of the checker; the one signal into the speculative layer
    # is the timer's count of retired frames, for the producer's frame window
    spec = ("accord_producer/", "dma_producer/")
    for a, b in nets:                                       # (driver, load)
        if a.startswith(spec):
            assert b.startswith("shell/pa_"), (a, b)
        if b.startswith(spec):
            assert a in ("ps/pl_clk0", "rst/peripheral_aresetn", "shell/pa_dout") or (a, b) == ("shell/retired", "accord_producer/retired"), (a, b)
    assert ("shell/retired", "accord_producer/retired") in nets
    into_checker = {b: a for a, b in nets if b.startswith("accord_checker/")}
    assert into_checker == {"accord_checker/deadline_expired": "shell/expired", "accord_checker/fault_in": "fault_none/dout",
                            "accord_checker/payload_Dout_A": "shell/pb_dout", "accord_checker/ap_clk": "ps/pl_clk0",
                            "accord_checker/ap_rst_n": "rst/peripheral_aresetn"}
    # no port or net carries a grant
    assert not any("grant" in " ".join(x).lower() for x in rec if x[0] in ("intf", "net", "cell"))
    # the PS reaches the PL through the two DMAs, the control registers of the IPs and the probe of the shell
    auto = {(x[1], x[2]) for x in rec if x[0] == "auto"}
    assert {a for a, m in auto if m == "/ps/M_AXI_HPM0_FPD"} == {"dma_base/S_AXI_LITE", "dma_producer/S_AXI_LITE", "shell/s_axi",
                                                                   "accord_producer/s_axi_control", "accord_checker/s_axi_control"}
    assert json.loads((out / "timing.json").read_text()) == {"clock_mhz": 200, "wns_ns": 0.42, "timing_met": True}
    assert (out / "accord.bit").is_file() and (out / "accord.hwh").is_file() and (out / "utilization_by_layer.rpt").is_file()


GEN = ROOT / "hw" / "gen"


@needs_tcl
def test_the_block_design_takes_the_ips_of_the_open_flow_in_the_same_places(tmp_path):
    """Given the generated Verilog instead of an IP repository, the script uses the wrappers of hw/rtl as cells. Every
    connection is the one of the Vitis HLS design, and every pin it names exists on the wrappers."""
    r, _, vendor = build(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    (tmp_path / "ip_repo").symlink_to(GEN)
    (tmp_path / "rec.tsv").unlink()
    r, out, rec = build(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    cells = {x[1]: x[2] for x in rec if x[0] == "cell"}
    assert cells["accord_producer"] == "accord_producer_ip" and cells["accord_checker"] == "accord_checker_ip"
    assert set(cells) == {x[1] for x in vendor if x[0] == "cell"} and not any(v.startswith("accord:hls:") for v in cells.values())
    for kind in ("intf", "net", "auto"):
        assert [x for x in rec if x[0] == kind] == [x for x in vendor if x[0] == kind], kind
    files = {Path(x[1]).name for x in rec if x[0] == "file" and "wrapper" not in x[1]}
    assert files == {*SHELL_FILES, "accord_producer_ip.v", "accord_checker_ip.v", "accord_ip_regs.v", *(f.name for f in GEN.iterdir() if f.suffix in (".v", ".mem"))}
    prop = {(x[1], x[2]): x[3] for x in rec if x[0] == "prop"}
    aw = str(shell.parameters(hls_test_contract())["AW_PAYLOAD"])
    assert prop[("accord_producer", "CONFIG.AW_PAYLOAD")] == prop[("accord_checker", "CONFIG.AW_PAYLOAD")] == aw
    # the pins, against the sources of the two wrappers
    for cell in ("accord_producer", "accord_checker"):
        ports = module_ports(f"{cell}_ip")
        for kind, a, b in [(x[0], x[1], x[2]) for x in rec if x[0] == "net"]:
            for end, way in ((a, "output"), (b, "input")):
                if end.startswith(cell + "/"):
                    assert ports.get(end.split("/")[1]) == way, end
        for kind, a, b in [(x[0], x[1], x[2]) for x in rec if x[0] == "intf"]:
            for end, way in ((a, "output"), (b, "input")):
                if end.startswith(cell + "/"):
                    assert ports[f"{end.split('/')[1]}_tvalid"] == way and ports[f"{end.split('/')[1]}_tlast"] == way, end
        assert ports["s_axi_control_awaddr"] == "input" and ports["s_axi_control_rdata"] == "output"
        # and every pin beside the streams and the control port is connected
        used = {x.split("/")[1] for n in rec if n[0] == "net" for x in n[1:3] if x.startswith(cell + "/")}
        assert used == {p for p in ports if not re.match(r"(s_axi_control|s_\w+|m_\w+)_(t|aw|ar|w|r|b)\w+$", p)}, cell


def shell_ports() -> dict:
    """Port name -> direction, from the source of the shell."""
    return module_ports("accord_pl_shell")


def module_ports(module: str) -> dict:
    src = (ROOT / "hw" / "rtl" / f"{module}.v").read_text()
    head = src[src.index(f"module {module}"):src.index(");", src.index(") ("))]
    return {m.group(2): m.group(1) for m in re.finditer(r"^\s*(input|output)\s+wire\s*(?:\[[^\]]*\])?\s*(\w+)", head, re.M)}


@needs_tcl
def test_every_pin_the_block_design_names_exists_on_the_shell_with_that_direction(tmp_path):
    r, out, rec = build(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    ports = shell_ports()
    for kind, a, b in [(x[0], x[1], x[2]) for x in rec if x[0] == "net"]:
        if a.startswith("shell/"):
            assert ports.get(a.split("/")[1]) == "output", a                # a driver is an output of the shell
        if b.startswith("shell/"):
            assert ports.get(b.split("/")[1]) == "input", b
    for kind, a, b in [(x[0], x[1], x[2]) for x in rec if x[0] == "intf"]:
        for end, master in ((a, True), (b, False)):                         # (master, slave) of a stream
            if end.startswith("shell/"):
                name = end.split("/")[1]
                assert name.startswith("m_" if master else "s_") and ports[f"{name}_tvalid"] == ("output" if master else "input"), end
    assert ports["s_axi_awaddr"] == "input" and ports["s_axi_rdata"] == "output"
    used = {x.split("/")[1] for x in sum(([x[1], x[2]] for x in rec if x[0] == "net"), []) if x.startswith("shell/")}
    plain = {p for p in ports if not re.match(r"[sm]_(base|out|evidence|witness|axi)_", p)}
    assert used == plain                                                     # and every plain pin of the shell is connected


@needs_tcl
def test_overlay_uses_the_papers_clock_deadline_and_queue_depths(tmp_path):
    r, out, rec = build(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    prop = {(x[1], x[2]): x[3] for x in rec if x[0] == "prop"}
    assert int(prop[("ps", "CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ")]) == ENVELOPE.clock_mhz == 200
    assert int(prop[("shell", "CONFIG.T_MAX")]) == ANCHOR.T_MAX == 80_000
    c = hls_test_contract()
    check_shell(prop, c)
    # the shell's own defaults are the anchor's, so a simulation without parameters is a simulation of this design
    src = (ROOT / "hw" / "rtl" / "accord_pl_shell.v").read_text()
    defaults = {k: int(v) for k, v in re.findall(r"parameter integer (\w+)\s*=\s*(\d+)", src)}
    assert defaults == shell.parameters(c)


def check_shell(prop, c):
    """The block design gives the shell the parameters accord.shell.parameters derives for contract c: queues
    that hold the paper's depths in packets (Fig. 1), a memory of NONREUSE frame slots, the deadline with its
    guard band, and a timer counter for every frame that can be in the system."""
    size = st.sizes(c.a, c.ncls)
    got = {k.split(".")[1]: int(v) for (cell, k), v in prop.items() if cell == "shell"}
    assert got == shell.parameters(c)
    need = {"BASE": ENVELOPE.q_base * size["base"], "WITNESS": ENVELOPE.q_witness * size["witness"], "OUT": ENVELOPE.q_out * size["out"],
            "EVIDENCE": c.a.NONREUSE * size["evidence"]}
    assert (ENVELOPE.q_base, ENVELOPE.q_witness, ENVELOPE.q_out) == (4, 32, 4)
    for q, words in need.items():
        depth = 1 << got[f"AW_{q}"]
        assert words <= depth < 2 * max(words, 16), (q, depth, words)
    assert size["payload"] == c.a.NONREUSE * c.a.N * (c.a.DC // 4 + 2) <= 1 << got["AW_PAYLOAD"] < 2 * max(size["payload"], 16)
    assert (got["BASE_WORDS"], got["OUT_WORDS"]) == (size["base"], size["out"])
    depth = got["TIMER_DEPTH"]
    assert depth & (depth - 1) == 0 and depth >= ((1 << got["AW_BASE"]) + 1) // size["base"] + 3
    # the guard band covers the longest piece of work between two looks at the timer, the output packet, and the way out
    # of every frame that can wait behind the late one (what the generated RTL needs of it: tests/test_path.py)
    steps = shell.checker_steps(c)
    assert got["T_GUARD"] == shell.guard(c) >= 2 * max(steps.values()) + size["out"] + (shell.frames_in_system(c) - 1) * steps["late"]
    assert got["T_GUARD"] < got["T_MAX"] // 30
    assert (shell.PROBE_BINS << got["HIST_SHIFT"]) >= got["T_MAX"] * 3 // 2


def gen_params(tmp_path, kind):
    p = tmp_path / f"params_{kind}.tcl"
    r = subprocess.run([sys.executable, str(ROOT / "contract" / "gen_contract.py"), f"--{kind}-contract", "--overlay-params", str(p)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    m = re.search(r"array set P \{([^}]*)\}", p.read_text())
    words = m.group(1).split()
    return p, dict(zip(words[::2], map(int, words[1::2])))


@needs_tcl
def test_block_design_parameters_come_from_the_manifest(tmp_path):
    # the values written into the script are those generated for the anchor contract: they cannot drift apart
    _, anchor = gen_params(tmp_path, "test")
    m = re.search(r"array set P \{([^}]*)\}", (ROOT / "hw" / "pl" / "accord_overlay.tcl").read_text())
    words = m.group(1).split()
    assert dict(zip(words[::2], map(int, words[1::2]))) == anchor
    assert (anchor["t_max"], anchor["clock_mhz"], anchor["depth_base"], anchor["depth_witness"], anchor["depth_out"]) == (80_000, 200, 4, 32, 4)
    # another contract: other packet sizes, and the design follows
    p, stress = gen_params(tmp_path, "stress")
    assert stress["words_evidence"] != anchor["words_evidence"] and stress["words_frame"] != anchor["words_frame"]
    r, out, rec = build(tmp_path, ACCORD_OVERLAY_PARAMS=p)
    assert r.returncode == 0, r.stdout + r.stderr
    prop = {(x[1], x[2]): x[3] for x in rec if x[0] == "prop"}
    check_shell(prop, hls_stress_contract())
    assert stress["words_payload"] != anchor["words_payload"] == 512
    with pytest.raises(AssertionError):
        check_shell(prop, hls_test_contract())
    assert int(prop[("shell", "CONFIG.BASE_WORDS")]) == stress["words_base"] != anchor["words_base"]
    assert int(prop[("shell", "CONFIG.T_GUARD")]) == stress["t_guard"] != anchor["t_guard"] == 2032
    r, _, _ = build(tmp_path, ACCORD_OVERLAY_PARAMS=tmp_path / "missing.tcl")
    assert r.returncode == 1 and "not found" in r.stdout
    # a timer too shallow for the frames the Base FIFO can hold is refused
    shallow = tmp_path / "shallow.tcl"
    shallow.write_text(p.read_text() + "set P(timer_depth) 4\n")
    r, _, _ = build(tmp_path, ACCORD_OVERLAY_PARAMS=shallow)
    assert r.returncode == 1 and "timer_depth" in r.stdout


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
    # the block design asks the catalog for exactly what the export writes
    tcl = (ROOT / "hw" / "pl" / "accord_overlay.tcl").read_text()
    for top in tops.values():
        assert f"accord:hls:{top}:1.0" in tcl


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
    e = dict(os.environ, PATH=f"{FAKES}:{os.environ['PATH']}", ACCORD_FAKE_LOG=str(tmp_path / "rec.tsv"),
             ACCORD_FAKE_HLS_LOG=str(tmp_path / "hls.tsv"), ACCORD_OVERLAY_PARAMS="")
    e.update({k: str(v) for k, v in env.items()})
    return subprocess.run(["bash", str(ROOT / "hw" / "pl" / "build_overlay.sh"), *map(str, args)], env=e, capture_output=True,
                          text=True, timeout=300)


def check_board_folder(board, c, counters):
    """What the build leaves for the board loads there: contract, bitstream with its .hwh, register maps of both IPs."""
    assert {f.name for f in board.iterdir()} == {"accord.bit", "accord.hwh", "contract.json", "regmaps"}
    assert Contract.from_json((board / "contract.json").read_text()).digest() == c.digest()
    for ip in ("producer", "checker"):
        m = json.loads((board / "regmaps" / f"{ip}.json").read_text())
        assert m["control"]["ap_ctrl"] == 0 and m["arrays"]["COUNTERS"]["base"] == 0x80 and m["arrays"]["COUNTERS"]["depth"] <= counters


@needs_tcl
def test_build_script_goes_from_a_manifest_to_a_checked_bitstream(tmp_path):
    manifest = tmp_path / "contract.json"
    manifest.write_text(hls_stress_contract().to_json())
    out = tmp_path / "out"
    r = build_all(tmp_path, manifest, out)
    assert r.returncode == 0, r.stdout + r.stderr
    assert [ln.split("]")[0] for ln in r.stdout.splitlines() if ln.startswith("[")] == ["[1/4", "[2/4", "[3/4", "[4/4"]
    assert hls_stress_contract().digest() in (out / "include" / "accord_contract.h").read_text()
    for f in ("overlay_params.tcl", "ip_repo/producer/component.xml", "ip_repo/checker/component.xml", "overlay/accord.bit",
              "overlay/accord.hwh", "overlay/timing.json"):
        assert (out / f).is_file(), f
    rec = [ln.split("\t") for ln in (tmp_path / "rec.tsv").read_text().splitlines()]
    check_shell({(x[1], x[2]): x[3] for x in rec if x[0] == "prop"}, hls_stress_contract())    # the design got this contract's sizes
    repos = next(x[3] for x in rec if x[0] == "prop" and x[2] == "ip_repo_paths")
    assert str(out / "ip_repo") in repos
    check_board_folder(out / "board", hls_stress_contract(), counters=32)


@needs_tcl
def test_build_script_needs_no_vendor_hls_tool_for_the_open_flow(tmp_path):
    out = tmp_path / "out"
    r = build_all(tmp_path, "--open-hls", "--test-contract", out)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not (tmp_path / "hls.tsv").exists() and not (out / "ip_repo").exists() and (out / "overlay" / "accord.bit").is_file()
    assert {f.name for f in (out / "verilog").iterdir()} == {f.name for f in GEN.iterdir()}
    check_board_folder(out / "board", hls_test_contract(), counters=32)
    assert json.loads((out / "board" / "regmaps" / "producer.json").read_text()) == json.loads(json.dumps(REGMAP["producer"]))
    rec = [ln.split("\t") for ln in (tmp_path / "rec.tsv").read_text().splitlines()]
    assert {x[2] for x in rec if x[0] == "cell"} >= {"accord_producer_ip", "accord_checker_ip"}
    # for another contract the Verilog has to be generated, and the script says so when the tool is not there
    manifest = tmp_path / "contract.json"
    manifest.write_text(hls_stress_contract().to_json())
    r = build_all(tmp_path, "--open-hls", manifest, tmp_path / "other", BAMBU="/nowhere/bambu")
    if shutil.which("bambu") is None:
        assert r.returncode != 0 and "bambu not found" in r.stderr and not (tmp_path / "other" / "overlay").exists()


@needs_tcl
def test_build_script_stops_at_the_first_failing_step(tmp_path):
    out = tmp_path / "out"
    r = build_all(tmp_path, "--test-contract", out, FAKE_HLS_FAIL="proj_checker")
    assert r.returncode != 0 and not (out / "ip_repo").exists() and not (out / "overlay").exists()
    r = build_all(tmp_path, "--test-contract", out, FAKE_WNS="-0.2")
    assert r.returncode != 0 and "timing not met" in r.stdout and not (out / "overlay" / "accord.bit").exists()
    assert json.loads((out / "overlay" / "timing.json").read_text())["timing_met"] is False
    r = build_all(tmp_path, tmp_path / "missing.json", out)
    assert r.returncode == 1 and "not found" in r.stderr
    r = build_all(tmp_path)
    assert r.returncode == 2 and "usage" in r.stderr
    e = dict(os.environ, PATH="/usr/bin:/bin")
    r = subprocess.run(["bash", str(ROOT / "hw" / "pl" / "build_overlay.sh"), "--test-contract", str(out)], env=e, capture_output=True, text=True)
    assert r.returncode == 1 and "vitis_hls not found" in r.stderr


@needs_tcl
def test_overlay_build_stops_on_missed_timing_and_on_missing_ips(tmp_path):
    r, out, _ = build(tmp_path, FAKE_WNS="-0.31")
    assert r.returncode == 1 and "timing not met" in r.stdout
    assert json.loads((out / "timing.json").read_text())["timing_met"] is False and not (out / "accord.bit").exists()
    r, out, _ = build(tmp_path / "b" if (tmp_path / "b").mkdir() is None else tmp_path, FAKE_NO_IP="1")
    assert r.returncode == 1 and "not found" in r.stdout
    r = subprocess.run(["bash", str(FAKES / "vivado"), "-source", str(ROOT / "hw" / "pl" / "accord_overlay.tcl")],
                       env=dict(os.environ, ACCORD_FAKE_LOG=os.devnull), capture_output=True, text=True)
    assert r.returncode == 2 and "usage" in r.stdout


@needs_tcl
def test_a_base_engine_repository_is_added_when_given(tmp_path):
    r, out, rec = build(tmp_path, tmp_path / "finn_ip")
    assert r.returncode == 0, r.stdout + r.stderr
    repos = next(x[3] for x in rec if x[0] == "prop" and x[2] == "ip_repo_paths")
    assert str(tmp_path / "finn_ip") in repos and str(tmp_path / "ip_repo") in repos


needs_iverilog = pytest.mark.skipif(not all(shutil.which(t) for t in ("iverilog", "vvp", "make")), reason="needs Icarus Verilog")
RTL = ROOT / "hw" / "rtl"


@needs_iverilog
def test_deadline_timer_rtl_passes_its_testbench(tmp_path):
    r = subprocess.run(["make", "-C", str(RTL), "test", f"BUILD={tmp_path}"], capture_output=True, text=True)
    assert r.returncode == 0 and "PASS" in r.stdout and "FAIL" not in r.stdout, r.stdout + r.stderr
    assert int(re.search(r"PASS (\d+) checks", r.stdout).group(1)) >= 32


# (what the edit breaks, text in the RTL, replacement)
TIMER_MUTANTS = [
    ("expires one cycle early", "head_age > T_MAX", "head_age >= T_MAX"),
    ("starts at the second word of a packet", "(in_word == 16'd0)", "(in_word == 16'd1)"),
    ("a retired frame keeps its counter", "head <= head + 1'b1;", "head <= head;"),
    ("a frame without a counter goes unnoticed", "if (push & ~push_ok) overflow <= 1'b1;", ""),
    ("a stalled word counts", "wire in_beat   = in_tvalid & in_tready;", "wire in_beat   = in_tvalid;"),
    ("retires one word early", "(out_word == OUT_WORDS - 1) & (count != 0)", "(out_word == OUT_WORDS - 2) & (count != 0)"),
    ("a new frame inherits an old age", "age[tail]  <= {AGE_BITS{1'b0}};", "age[tail]  <= age[tail];"),
    ("a stray output packet frees a counter", "(out_word == OUT_WORDS - 1) & (count != 0)", "(out_word == OUT_WORDS - 1)"),
    ("every output word counts as a retired frame", "wire out_last  = out_beat & (out_word == OUT_WORDS - 1);", "wire out_last  = out_beat;"),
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
