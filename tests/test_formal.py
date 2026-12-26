"""Formal checks of the hand-written RTL: SymbiYosys proofs of its blocks and the cone check of the shell's layers.

hw/formal/run.py runs the checks; these tests run it, compare with the recorded result (ledger/rtl_formal.json),
and show that the checks have teeth: a block with a defect fails its proof, and a shell in which one layer
reaches into another fails the cone check. The tools are Yosys, SymbiYosys and Z3 (``pip install yowasp-yosys
z3-solver``); the tests are skipped without them. The complete set of defects runs with ACCORD_FULL_MUTATION=1.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    """A script of hw/ as a module, under a name of its own (hw/path and hw/formal both have a run.py)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


formal = _load("accord_formal_run", ROOT / "hw" / "formal" / "run.py")

from test_overlay_flow import TIMER_MUTANTS  # noqa: E402

from accord import shell  # noqa: E402
from accord.demo import hls_test_contract  # noqa: E402

pytestmark = pytest.mark.skipif(bool(formal.missing()), reason="needs yosys, sby and z3 (pip install yowasp-yosys z3-solver)")
FULL = os.environ.get("ACCORD_FULL_MUTATION") == "1"


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(root / "hw" / "formal" / "run.py"), *args], capture_output=True, text=True, timeout=1200)


def test_every_proof_and_every_cone_check_passes_and_equals_the_ledger(tmp_path):
    r = run(ROOT, "--check", "--build", str(ROOT / "build" / "formal"), "--json", str(tmp_path / "summary.json"))
    assert r.returncode == 0, r.stdout + r.stderr
    got = json.loads((tmp_path / "summary.json").read_text())
    proofs = {(p["block"], p["task"]): p for p in got["proofs"]}
    assert set(proofs) == {(b, t) for b, tasks, _ in formal.PROOFS for t in tasks}
    for (block, task), p in proofs.items():
        assert p["status"] == "pass", (block, task)
        if p["kind"] == "prove":                            # a proof for all time, not a bounded check
            assert p["method"] == "k-induction" and p["assertions"] >= 3
        else:                                               # every cover is reached: the assertions are not vacuous
            assert p["covers_reached"] == p["covers"] >= 1
    # every instance of the shell is proved, and every block with a cover has it reached
    instances = [i for p in proofs.values() if p["kind"] == "prove" for i in p["instances"]]
    parts = {f: re.findall(r"^\s+accord_\w+ (?:#\([^;]*?\)\s*)?(\w+) \(", (ROOT / "hw" / "rtl" / f"accord_{f}.v").read_text(), re.M)
             for f in ("pl_shell", "frame_tap", "path", "system", "ultra96", "dma", "dma_mm2s", "dma_s2mm")}
    assert parts["path"] == ["control", "shell", "producer", "checker_ip"] and parts["system"] == ["base_engine", "relation_path"]
    assert parts["ultra96"] == ["bridge", "dma", "accelerator"] and parts["dma"] == ["img", "out"] and parts["dma_mm2s"] == parts["dma_s2mm"] == ["queue"]
    assert len(parts["pl_shell"]) == 8 and parts["frame_tap"] == ["words", "numbers"]
    want = ["shell", *parts["pl_shell"], *(f"frame_tap.{k}" for k in parts["frame_tap"]),  # the shell, its blocks and the queues of its tap
            "control", "producer.regs", "checker_ip.regs",                                 # the control logic around the IPs
            "bridge", *(f"dma.{k}" for k in parts["dma"]), *(f"dma.{k}.queue" for k in parts["dma"]),          # around the accelerator
            "marker"]                                                                                          # and beside it, for an instrument
    assert sorted(instances) == sorted(want)
    for ip in ("producer", "checker"):
        text = (ROOT / "hw" / "rtl" / f"accord_{ip}_ip.v").read_text()
        assert set(re.findall(r"^\s+accord_\w+ (\w+) \($", text, re.M)) == {"hls", "regs"}
    cones = got["cones"]
    assert set(cones) == set(formal.CONES) and all(c["status"] == "pass" for c in cones.values())
    producer_side = set(formal.EVID_IN + formal.WIT_IN + formal.PA_IN) - {"m_evidence_tready", "m_witness_tready"}
    assert cones["stream of the base engine"]["inputs"] == []          # nothing at all holds the base engine's stream back
    for group in ("base path", "output path", "deadline timer"):
        seen = set(cones[group]["inputs"])
        assert not seen & producer_side                      # nothing the producer drives reaches the base path or the timer
        assert not seen & set(formal.PB_IN + formal.AXI_IN + ["m_evidence_tready", "m_witness_tready", "m_frame_tready"])
    assert not set(cones["payload write port"]["inputs"]) & set(formal.PB_IN)   # the read port cannot change the memory
    # the probe sees handshakes and enables, never a data word
    assert not any(x.endswith(("tdata", "_din", "_addr")) and not x.startswith("s_axi") for x in cones["probe"]["inputs"])
    # every input of the shell is in at least one cone, except the write data of the probe's bus, which it ignores
    everywhere = set().union(*(c["inputs"] for c in cones.values()))
    assert set(formal.all_inputs()) - everywhere == {"s_axi_wdata", "s_axi_wstrb"}


def test_the_proofs_are_for_the_parameters_the_shell_has_at_the_anchor():
    """The .sby files name literal parameters; they are those of the design (accord.shell.parameters)."""
    P = shell.parameters(hls_test_contract(), engine=True)
    age_bits = P["T_MAX"].bit_length() + 1                                       # AGE_BITS of the shell: $clog2(T_MAX + 1) + 1
    assert "localparam integer AGE_BITS = $clog2(T_MAX + 1) + 1;" in (ROOT / "hw" / "rtl" / "accord_pl_shell.v").read_text()
    want = {("axis_fifo", "base"): {"AW": P["AW_BASE"], "DW": 32}, ("axis_fifo", "witness"): {"AW": P["AW_WITNESS"], "DW": 32},
            ("axis_fifo", "evidence"): {"AW": P["AW_EVIDENCE"], "DW": 32}, ("axis_fifo", "numbers"): {"AW": 3, "DW": 32},
            ("axis_fifo", "read"): {"AW": 5, "DW": 64}, ("axis_fifo", "write"): {"AW": 5, "DW": 66}, ("dma_mm2s", "prove"): {"AW": 5},
            ("dma_s2mm", "prove"): {"AW": 5}, ("tdp_ram", "prove"): {"AW": P["AW_PAYLOAD"]},
            ("frame_tap", "prove"): {"AW": P["AW_FRAME"], "WORDS": P["FRAME_WORDS"], "DROP": 1},
            ("deadline_timer", "prove"): {"T_MAX": P["T_MAX"] - P["T_GUARD"] - 2, "IN_WORDS": P["IMAGE_WORDS"], "OUT_WORDS": P["OUT_WORDS"],
                                          "DEPTH": P["TIMER_DEPTH"], "AGE_BITS": age_bits},
            ("marker", "prove"): {"IMAGE_WORDS": P["IMAGE_WORDS"], "OUT_WORDS": P["OUT_WORDS"], "COUNT_BITS": 5},
            ("probe", "prove"): {"OW": 13, "HIST_SHIFT": P["HIST_SHIFT"]}}
    assert P["TIMER_DEPTH"] < 2 ** 5 and "parameter integer COUNT_BITS  = 5 " in (ROOT / "hw" / "rtl" / "accord_marker.v").read_text()
    assert P["AW_OUT"] == P["AW_BASE"] and P["AW_FRAME"] == P["AW_EVIDENCE"]      # one proof covers two queues of a size
    assert "accord_axis_fifo #(.AW(3), .DW(32)) numbers" in (ROOT / "hw" / "rtl" / "accord_frame_tap.v").read_text()
    dma = {f: (ROOT / "hw" / "rtl" / f"accord_{f}.v").read_text() for f in ("dma", "dma_mm2s", "dma_s2mm")}
    assert "parameter integer AW = 5 " in dma["dma"] and "accord_axis_fifo #(.AW(AW), .DW(64))" in dma["dma_mm2s"]
    assert "accord_axis_fifo #(.AW(AW), .DW(66))" in dma["dma_s2mm"]
    assert "localparam integer OW      = (AW_MOST > 11 ? AW_MOST : 11) + 2;" in (ROOT / "hw" / "rtl" / "accord_pl_shell.v").read_text()
    assert max(v for k, v in P.items() if k.startswith("AW_")) == 11                # so OW is 13 here
    for (block, task), params in want.items():
        assert formal.parameters_of(block, task) == params, (block, task)


def mutated(tmp_path: Path, file: str, old: str, new: str) -> Path:
    root = tmp_path / "tree"
    shutil.copytree(ROOT / "hw" / "formal", root / "hw" / "formal")
    shutil.copytree(ROOT / "hw" / "rtl", root / "hw" / "rtl")
    f = root / "hw" / "rtl" / file
    src = f.read_text()
    assert src.count(old) == 1, f"mutation site not found in {file}: {old!r}"
    f.write_text(src.replace(old, new))
    return root


# (block, what the edit breaks, text in the RTL, replacement)
PROOF_MUTANTS = [
    ("axis_fifo", "a full queue takes a word", "assign s_axis_tready = ~full;", "assign s_axis_tready = 1'b1;"),
    ("axis_fifo", "the read pointer skips a word", "if (do_read)  rptr <= rptr + 1'b1;", "if (do_read)  rptr <= rptr + 2'd2;"),
    ("axis_fifo", "the master side drops a word nobody took", "else if (out_take) out_valid <= 1'b0;", "else out_valid <= 1'b0;"),
    ("axis_fifo", "TLAST is lost", "mem[wptr[AW-1:0]] <= {s_axis_tlast, s_axis_tdata};", "mem[wptr[AW-1:0]] <= {1'b0, s_axis_tdata};"),
    ("axis_fifo", "the occupancy forgets the output register", "assign occupancy     = {1'b0, level} + {{(AW+1){1'b0}}, out_valid};",
     "assign occupancy     = {1'b0, level};"),
    ("tdp_ram", "a byte lane writes another byte", "if (a_we[1]) mem[a_word][15:8]  <= a_din[15:8];", "if (a_we[1]) mem[a_word][15:8]  <= a_din[7:0];"),
    ("tdp_ram", "the read port reads at the write port's address", "if (b_en) b_dout <= mem[b_word];", "if (b_en) b_dout <= mem[a_word];"),
    ("tdp_ram", "a write without its enable", "        if (a_en) begin", "        if (1'b1) begin"),
    ("probe", "a retirement counts twice", "hist[bin] <= hist_bin + 32'd1;", "hist[bin] <= hist_bin + 32'd2;"),
    ("probe", "a cleared bin keeps its old count", "wire [31:0] hist_bin     = used[bin] ? hist[bin] : 32'd0;", "wire [31:0] hist_bin     = hist[bin];"),
    ("deadline_timer", "an age counter wraps at its top", "if (live[k] && age[k] != {AGE_BITS{1'b1}}) age[k] <= age[k] + 1'b1;",
     "if (live[k]) age[k] <= age[k] + 1'b1;"),
    ("probe", "the read response is withdrawn before it is taken", "end else if (s_axi_rready) s_axi_rvalid <= 1'b0;", "end else s_axi_rvalid <= 1'b0;"),
    ("probe", "the slowest frame is forgotten", "if (age > max_age) max_age <= age;", ""),
    ("probe", "a frame that retires as the statistics are cleared is counted", "left <= rst_n & ~clear & retire_strobe;", "left <= rst_n & retire_strobe;"),
    ("probe", "a queue's highest occupancy is not kept", "if (now_evidence > max_evidence) max_evidence <= now_evidence;", ""),
    ("ip_regs", "a start is given in the cycle of done, before the IP is back in its first state", "wire give    = owed & idle;", "wire give    = owed & (idle | done);"),
    ("ip_regs", "an IP that restarts itself runs once", "(wr_ctrl & s_axi_wdata[0]) | (done & restart)", "(wr_ctrl & s_axi_wdata[0])"),
    ("ip_regs", "a start that is shown is still owed", "if (give)                                                       owed <= 1'b0;", "if (give & done)                                                owed <= 1'b0;"),
    ("ip_regs", "done is forgotten before anybody reads it", "else if (rd_ctrl)              done_q  <= 1'b0;", "else                           done_q  <= 1'b0;"),
    ("ip_regs", "a counter is written to the element next to it", "counters[count_addr] <= count_data;", "counters[count_addr ^ 5'd1] <= count_data;"),
    ("ip_regs", "a byte strobe is ignored", "if (s_axi_wstrb[b]) word", "word"),
    ("axil_decoder", "a request passes while another block still answers", "wire read_open  = ~(|m_rvalid | none_r) & s_arvalid;", "wire read_open  = s_arvalid;"),
    ("axil_decoder", "the empty quarter never answers", "none_r <= (read_open & rsel[3]) | (none_r & ~s_rready);", "none_r <= 1'b0;"),
    ("axil_decoder", "the checker's block answers for the producer's", "({32{m_rvalid[1]}} & m_rdata[63:32])", "({32{m_rvalid[1]}} & m_rdata[95:64])"),
    ("dma_mm2s", "a read burst runs over its 128 bytes", "wire [4:0]  edge_  = 5'd16 - {1'b0, beat[3:0]};", "wire [4:0]  edge_  = 5'd16;"),
    ("dma_mm2s", "a burst is asked for without room in the queue", "if (sized & ~ask_valid & room[AW:4] != 0)", "if (sized & ~ask_valid)"),
    ("dma_mm2s", "the beat of an odd first word is not counted", "{1'b0, length} + {22'd0, address[0]} + 23'd1;", "{1'b0, length} + 23'd1;"),
    ("dma_mm2s", "a failed transfer ends while beats are on their way", "(~ask_valid & room == QUEUE)", "~ask_valid"),
    ("dma_s2mm", "a write burst is announced before its beats are there", "wire        whole = have >= {{(AW-3){1'b0}}, edge_};",
     "wire        whole = some;"),
    ("dma_s2mm", "every write burst goes to the same place", "else if (state == ANSWER & answer_valid) beat <= beat + {24'd0, size};", ""),
    ("dma_s2mm", "a transfer ends with beats in the queue", "wire        over  = state == WAIT & active & closing & ~some;",
     "wire        over  = state == WAIT & active & closing;"),
    ("reg_bridge", "the last beat of a read is marked too early", "assign s_rlast   = rleft == 8'd0;", "assign s_rlast   = rleft <= 8'd1;"),
    ("reg_bridge", "an address beside the blocks reaches the DMA", "block = {a[27:9] == 19'h8, a[27:10] == 18'h0};", "block = {a[12], a[27:10] == 18'h0};"),
    ("reg_bridge", "an error in the middle of a write burst is forgotten", "if (resp > worst) worst <= resp;", "worst <= resp;"),
    ("reg_bridge", "an address is taken in reset and never answered", "assign s_awready = wstate == IDLE & rst_n;", "assign s_awready = wstate == IDLE;"),
    ("reg_bridge", "a word goes to the block of the word before it", "            wto   <= block(wnext);\n", ""),
    ("reg_bridge", "a read is answered with the word of the other block", "rto[1] ? m_rdata[63:32] : rto[0] ? m_rdata[31:0]", "rto[1] ? m_rdata[31:0] : rto[0] ? m_rdata[63:32]"),
    ("frame_tap", "a frame is taken without room for all of it", "wire          fits    = occupancy <= ROOM & n_ready;", "wire          fits    = n_ready;"),
    ("frame_tap", "a full queue holds the base engine back", "assign s_tready = DROP != 0 ? 1'b1 :", "assign s_tready = DROP != 0 ? q_ready :"),
    ("frame_tap", "the rest of a frame that was passed over is taken", "wire          chosen  = heading ? (DROP == 0 | fits) : keep;",
     "wire          chosen  = heading ? (DROP == 0 | fits) : 1'b1;"),
    ("frame_tap", "the number of a frame goes out again and again", "told <= second;", "told <= 1'b0;"),
    ("marker", "the mark falls with a result although the next frame is inside", "busy   <= then != {COUNT_BITS{1'b0}};", "busy   <= then != {COUNT_BITS{1'b0}} & ~leaves;"),
    ("marker", "a frame is marked from the last word of its image on", "wire enters = moving[0] & image_word == {IW{1'b0}};",
     "wire enters = moving[0] & {{(32-IW){1'b0}}, image_word} == IMAGE_WORDS - 1;"),
    ("marker", "an edge comes with the first word of a result", "if (leaves) frame <= ~frame;", "if (moving[1] & out_word == {OW{1'b0}}) frame <= ~frame;"),
    ("verdict", "the cycles of the registers are not taken off the limit", "localparam integer LATE = 2;", "localparam integer LATE = 0;"),
    ("verdict", "the timer sees a frame leave before it has seen it enter", ".out_tvalid(sent),", ".out_tvalid(s_out_tvalid & s_out_tready),"),
    ("verdict", "the verdict passes no register", "assign expired = verdict;", "assign expired = late;"),
] + [("deadline_timer", name, old, new) for name, old, new in TIMER_MUTANTS]
PROOF_SAMPLE = {"a full queue takes a word", "the read port reads at the write port's address", "a retirement counts twice",
                "starts again at the second word of a packet", "a stalled output word counts as retired",
                "a start is given in the cycle of done, before the IP is back in its first state", "the empty quarter never answers",
                "a read burst runs over its 128 bytes", "a transfer ends with beats in the queue", "an address beside the blocks reaches the DMA",
                "a full queue holds the base engine back", "the cycles of the registers are not taken off the limit",
                "the mark falls with a result although the next frame is inside"}
FILE_OF = {"verdict": "accord_pl_shell.v"}                  # a proof whose block has another name


@pytest.mark.parametrize("block,name,old,new", [m for m in PROOF_MUTANTS if FULL or m[1] in PROOF_SAMPLE], ids=lambda v: v if " " in str(v) else None)
def test_a_block_with_a_defect_fails_its_proof(tmp_path, block, name, old, new):
    root = mutated(tmp_path, FILE_OF.get(block, f"accord_{block}.v"), old, new)
    r = run(root, "--only", "proofs", "--block", block, "--timeout", "300")
    assert r.returncode == 1 and "FAIL" in r.stdout, f"the proofs of {block} pass with: {name}\n{r.stdout}{r.stderr}"


# (what the edit lets happen, the group whose cone must show it, text in the shell, replacement)
CONE_MUTANTS = [
    ("the producer can stall the base path", "base path", ".m_axis_tready(m_base_tready)", ".m_axis_tready(m_base_tready & ~s_evidence_tvalid)"),
    ("the read port can write the payload buffer", "payload write port", ".a_we(pa_we)", ".a_we(pa_we | {4{pb_en}})"),
    ("the probe's bus reaches the output path", "output path", ".s_axis_tvalid(s_out_tvalid)", ".s_axis_tvalid(s_out_tvalid & ~s_axi_arvalid)"),
    ("the timer listens to the producer", "deadline timer", "entered <= rst_n & enter_tvalid", "entered <= rst_n & (enter_tvalid | s_witness_tvalid)"),
    ("the tap holds the base engine back", "stream of the base engine", ".DROP(FRAME_DROP)", ".DROP(0)"),
    ("witness records can change the evidence queue", "evidence queue", ".s_axis_tdata(s_evidence_tdata)", ".s_axis_tdata(s_evidence_tdata ^ s_witness_tdata)"),
]


@pytest.mark.parametrize("name,group,old,new", CONE_MUTANTS, ids=[m[0] for m in CONE_MUTANTS])
def test_a_shell_whose_layers_touch_fails_the_cone_check(tmp_path, name, group, old, new):
    root = mutated(tmp_path, "accord_pl_shell.v", old, new)
    r = run(root, "--only", "cones", "--json", str(tmp_path / "cones.json"))
    assert r.returncode == 1, f"the cone check passes with: {name}\n{r.stdout}{r.stderr}"
    cones = json.loads((tmp_path / "cones.json").read_text())["cones"]
    assert cones[group]["status"] == "fail" and cones[group]["not_allowed"]
