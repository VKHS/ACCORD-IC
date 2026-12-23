"""The hardware build flow: the two HLS projects, the block design around the two IPs, and the deadline timer.

The real scripts (hls/scripts/run_hls.tcl, hw/pl/accord_overlay.tcl, hw/pl/build_overlay.sh) run under tclsh
against recording stand-ins for the Vitis HLS and Vivado commands (tests/accord_fakes); the tests then read the
recorded projects, cells, properties and connections. This checks what the scripts ask the tools for, above
all the separation the paper's guarantees rest on; it does not run Vitis HLS or Vivado. The timer test runs the
Verilog testbench under Icarus Verilog. Tests are skipped when their tool is missing.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from accord import stream as st
from accord.config import ANCHOR, ENVELOPE
from accord.demo import hls_stress_contract, hls_test_contract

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


@needs_tcl
def test_overlay_holds_two_hls_ips_and_keeps_the_layers_apart(tmp_path):
    r, out, rec = build(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    cells = {x[1]: x[2] for x in rec if x[0] == "cell"}
    hls = {n: v for n, v in cells.items() if v.startswith("accord:hls:")}
    assert set(hls) == {"accord_producer", "accord_checker"}                 # the paper's two HLS IPs, nothing else from HLS
    assert cells["deadline_timer"] == "accord_deadline_timer"
    assert set(cells) == {"ps", "rst", "accord_producer", "accord_checker", "deadline_timer", "fault_none", "dma_base",
                          "dma_producer", "base_fifo", "evidence_fifo", "witness_fifo", "out_fifo", "payload_buffer"}
    intf = {(x[1], x[2]) for x in rec if x[0] == "intf"}
    nets = {(x[1], x[2]) for x in rec if x[0] == "net"}
    # the payload buffer is the one memory of the design: the producer holds its write port, the checker its read
    # port, and nothing else reaches it (not the PS either)
    assert [n for n, v in cells.items() if "blk_mem" in v or "bram" in v.lower()] == ["payload_buffer"]
    assert {(a, b) for a, b in intf if "payload_buffer/" in a + b} == {("accord_producer/payload_PORTA", "payload_buffer/BRAM_PORTA"),
                                                                    ("accord_checker/payload_PORTA", "payload_buffer/BRAM_PORTB")}
    assert not any("payload_buffer" in a + b for a, b in nets)
    # the base logits reach the checker through the Base FIFO alone
    assert ("dma_base/M_AXIS_MM2S", "base_fifo/S_AXIS") in intf and ("base_fifo/M_AXIS", "accord_checker/s_base") in intf
    # the producer is fed by its own DMA channel and by nothing of the base path, so it cannot stall that path
    into_producer = {a for a, b in intf if b.startswith("accord_producer/")}
    assert into_producer == {"dma_producer/M_AXIS_MM2S"}
    base_path = {"dma_base", "base_fifo", "out_fifo"}
    for a, b in intf:
        ends = {a.split("/")[0], b.split("/")[0]}
        assert not (ends & base_path and ends & {"accord_producer", "dma_producer", "evidence_fifo", "witness_fifo"}), (a, b)
    # the producer talks to the checker through the evidence and witness queues; payload goes into the payload
    # buffer and nowhere else
    from_producer = {b for a, b in intf if a.startswith("accord_producer/")}
    assert from_producer == {"evidence_fifo/S_AXIS", "witness_fifo/S_AXIS", "payload_buffer/BRAM_PORTA"}
    assert {a for a, b in intf if b.startswith("accord_checker/")} == {"base_fifo/M_AXIS", "evidence_fifo/M_AXIS", "witness_fifo/M_AXIS"}
    assert {b for a, b in intf if a.startswith("accord_checker/")} == {"out_fifo/S_AXIS", "payload_buffer/BRAM_PORTB"}
    # nothing of the speculative layer drives a pin of the checker, the timer or the output path; the one signal
    # into the speculative layer is the timer's count of retired frames, for the producer's frame window
    spec = ("accord_producer/", "dma_producer/", "evidence_fifo/", "witness_fifo/", "payload_buffer/")
    for a, b in nets:                                       # (driver, load)
        assert not a.startswith(spec), (a, b)
        if b.startswith(spec):
            assert a in ("ps/pl_clk0", "rst/peripheral_aresetn") or (a, b) == ("deadline_timer/retired", "accord_producer/retired"), (a, b)
    assert ("deadline_timer/retired", "accord_producer/retired") in nets
    # the only writer of the output stream is the checker; it goes to the PS through the output FIFO
    assert ("accord_checker/m_out", "out_fifo/S_AXIS") in intf and ("out_fifo/M_AXIS", "dma_base/S_AXIS_S2MM") in intf
    assert [a for a, b in intf if b == "out_fifo/S_AXIS"] == ["accord_checker/m_out"]
    # no port or net carries a grant
    assert not any("grant" in " ".join(x).lower() for x in rec if x[0] in ("intf", "net", "cell"))
    # the deadline timer watches the base packets entering the Base FIFO and the checker's output packets
    timer_in = {b: a for a, b in nets if b.startswith("deadline_timer/")}
    assert timer_in["deadline_timer/in_tvalid"] == "dma_base/m_axis_mm2s_tvalid" and timer_in["deadline_timer/in_tready"] == "base_fifo/s_axis_tready"
    assert timer_in["deadline_timer/out_tvalid"] == "accord_checker/m_out_TVALID" and timer_in["deadline_timer/out_tready"] == "out_fifo/s_axis_tready"
    assert set(timer_in) - {"deadline_timer/clk", "deadline_timer/rst_n"} == {f"deadline_timer/{p}" for p in ("in_tvalid", "in_tready", "out_tvalid", "out_tready")}
    assert ("deadline_timer/expired", "accord_checker/deadline_expired") in nets
    assert ("fault_none/dout", "accord_checker/fault_in") in nets
    # the PS reaches the PL through the two DMAs and the control registers of the IPs
    auto = {(x[1], x[2]) for x in rec if x[0] == "auto"}
    assert {a for a, m in auto if m == "/ps/M_AXI_HPM0_FPD"} == {"dma_base/S_AXI_LITE", "dma_producer/S_AXI_LITE",
                                                                   "accord_producer/s_axi_control", "accord_checker/s_axi_control"}
    assert json.loads((out / "timing.json").read_text()) == {"clock_mhz": 200, "wns_ns": 0.42, "timing_met": True}
    assert (out / "accord.bit").is_file() and (out / "accord.hwh").is_file() and (out / "utilization_by_layer.rpt").is_file()


@needs_tcl
def test_overlay_uses_the_papers_clock_deadline_and_queue_depths(tmp_path):
    r, out, rec = build(tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    prop = {(x[1], x[2]): x[3] for x in rec if x[0] == "prop"}
    assert int(prop[("ps", "CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ")]) == ENVELOPE.clock_mhz == 200
    assert int(prop[("deadline_timer", "CONFIG.T_MAX")]) == ANCHOR.T_MAX == 80_000
    c = hls_test_contract()
    size = st.sizes(c.a, c.ncls)
    assert int(prop[("deadline_timer", "CONFIG.BASE_WORDS")]) == size["base"] and int(prop[("deadline_timer", "CONFIG.OUT_WORDS")]) == size["out"]
    check_queues(prop, c)
    check_payload_buffer(prop, c)
    # every frame that can be in the system has a counter in the timer
    depth = int(prop[("deadline_timer", "CONFIG.DEPTH")])
    assert depth & (depth - 1) == 0 and depth >= int(prop[("base_fifo", "CONFIG.FIFO_DEPTH")]) // size["base"] + 2


def check_queues(prop, c):
    """FIFO depths in words hold the paper's depths in packets (Fig. 1) for the packet sizes of contract c."""
    size = st.sizes(c.a, c.ncls)
    need = {"base": ENVELOPE.q_base * size["base"], "witness": ENVELOPE.q_witness * size["witness"], "out": ENVELOPE.q_out * size["out"],
            "evidence": c.a.NONREUSE * size["evidence"]}
    assert (ENVELOPE.q_base, ENVELOPE.q_witness, ENVELOPE.q_out) == (4, 32, 4)
    for q, words in need.items():
        depth = int(prop[(f"{q}_fifo", "CONFIG.FIFO_DEPTH")])
        assert words <= depth < 2 * max(words, 16) and depth & (depth - 1) == 0, (q, depth, words)
        assert (f"{q}_fifo", "CONFIG.FIFO_MODE") not in prop                    # plain FIFOs: the IPs take words as they come


def check_payload_buffer(prop, c):
    """The block memory holds NONREUSE frame slots of tagged rows and is addressed as the HLS bram interfaces do."""
    size = st.sizes(c.a, c.ncls)
    depth = int(prop[("payload_buffer", "CONFIG.Write_Depth_A")])
    assert size["payload"] == c.a.NONREUSE * c.a.N * (c.a.DC // 4 + 2) <= depth < 2 * max(size["payload"], 16)
    assert prop[("payload_buffer", "CONFIG.Memory_Type")] == "True_Dual_Port_RAM"
    assert prop[("payload_buffer", "CONFIG.Enable_32bit_Address")] == "true" and prop[("payload_buffer", "CONFIG.use_bram_block")] == "Stand_Alone"
    assert {int(prop[("payload_buffer", f"CONFIG.{k}")]) for k in ("Write_Width_A", "Read_Width_A", "Write_Width_B", "Read_Width_B")} == {32}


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
    check_queues(prop, hls_stress_contract())
    check_payload_buffer(prop, hls_stress_contract())
    assert stress["words_payload"] != anchor["words_payload"] == 512
    with pytest.raises(AssertionError):
        check_queues(prop, hls_test_contract())
    assert int(prop[("deadline_timer", "CONFIG.BASE_WORDS")]) == stress["words_base"] != anchor["words_base"]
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
    check_queues({(x[1], x[2]): x[3] for x in rec if x[0] == "prop"}, hls_stress_contract())   # the design got this contract's sizes
    repos = next(x[3] for x in rec if x[0] == "prop" and x[2] == "ip_repo_paths")
    assert str(out / "ip_repo") in repos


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
    assert int(re.search(r"PASS (\d+) checks", r.stdout).group(1)) >= 27


# (what the edit breaks, text in the RTL, replacement)
TIMER_MUTANTS = [
    ("expires one cycle early", "age[head] > T_MAX", "age[head] >= T_MAX"),
    ("starts at the second word of a packet", "(in_word == 16'd0)", "(in_word == 16'd1)"),
    ("a retired frame keeps its counter", "head <= head + 1'b1;", "head <= head;"),
    ("a frame without a counter goes unnoticed", "if (push & ~push_ok) overflow <= 1'b1;", ""),
    ("a stalled word counts", "wire in_beat   = in_tvalid & in_tready;", "wire in_beat   = in_tvalid;"),
    ("retires one word early", "(out_word == OUT_WORDS - 1) & (count != 0)", "(out_word == OUT_WORDS - 2) & (count != 0)"),
    ("a new frame inherits an old age", "age[tail]  <= 32'd0;", "age[tail]  <= age[tail];"),
    ("a stray output packet frees a counter", "(out_word == OUT_WORDS - 1) & (count != 0)", "(out_word == OUT_WORDS - 1)"),
    ("every output word counts as a retired frame", "wire out_last  = out_beat & (out_word == OUT_WORDS - 1);", "wire out_last  = out_beat;"),
    ("a stalled output word counts as retired", "wire out_beat  = out_tvalid & out_tready;", "wire out_beat  = out_tvalid;"),
    ("the retired count survives a reset", "retired <= 32'd0;", ""),
    ("the retired count stops while no frame is tracked", "if (out_last) retired <= retired + 32'd1;", "if (pop) retired <= retired + 32'd1;"),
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
