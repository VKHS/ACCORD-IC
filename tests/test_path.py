"""The complete relation path as RTL (hw/path, accord/rtl.py): the shell and both generated IPs under Verilator.

* the PS driver, unmodified, serves frames on the RTL of the whole programmable logic; every visible word, flag and
  counter is the one of the integer reference, and the run reproduces ledger/rtl_path.json;
* the fault line, memory upsets, an overrun and a lying producer lead to base logits or to nothing at all;
* the ledger holds what the documents say about the path, and its numbers fit each other;
* the design without the correction of hls/bambu/build.py fails: the bench would notice.

The tests build two simulations (a minute together); they are skipped without Verilator and a C++ compiler.
ACCORD_FULL_COSIM=1 also runs the scenarios that take longer.
"""
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

from accord import rtl, shell, stream as st
from accord.demo import hls_stress_contract, hls_test_contract
from accord.virtual import VirtualBoard, synthetic_frames

ROOT = Path(__file__).resolve().parents[1]
LEDGER = json.loads((ROOT / "ledger" / "rtl_path.json").read_text(encoding="utf-8"))
RUN = LEDGER["contracts"]["test"]
FULL = os.environ.get("ACCORD_FULL_COSIM") == "1"
needs_sim = pytest.mark.skipif(bool(rtl.missing()), reason="needs verilator, g++ and make")


def _load(name: str, path: Path):
    """A script of hw/ as a module, under a name of its own."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


path = _load("accord_path_run", ROOT / "hw" / "path" / "run.py")


def ledger_form(r: dict) -> dict:
    return json.loads(json.dumps({k: v for k, v in r.items() if k not in path.BULK}))


@pytest.fixture(scope="module")
def setup():
    return path.Setup("test", rtl.GEN, None)


# ----------------------------------------------------------------------------------------- on the RTL
@needs_sim
@pytest.mark.parametrize("name", ["smoke", "traffic", "pipeline", "overload", "fault"])
def test_the_scenarios_on_the_whole_path_reproduce_the_ledger(setup, name):
    assert ledger_form(path.SCENARIOS[name](setup)) == RUN[name]


@needs_sim
def test_the_gate_answers_a_lying_producer_as_the_reference_does(setup):
    r = path.hostile(setup, frames=400 if FULL else 66)
    assert r["equals_reference"] and len(r["attacks"]) == 22 and r["outcomes"]["base logits"] > 0
    if FULL:
        assert ledger_form(r) == RUN["hostile"]


@needs_sim
def test_a_late_frame_leaves_within_the_guard_band_whenever_the_deadline_falls(setup):
    r = path.deadline(setup, step=11 if FULL else 211)
    assert r["late"] > 0 and r["longest_reaction"] < r["guard"]
    if FULL:
        assert ledger_form(r) == RUN["deadline"]


@needs_sim
def test_the_board_offers_the_calls_of_an_overlay():
    """Registers, single calls, the probe and the limits of the control port."""
    c = hls_test_contract()
    board = rtl.RtlBoard(c)
    drv = board.driver()
    assert board.read(rtl.PROBE) == shell.PROBE_ID and board.read(rtl.CHECKER + 0x00) == 0x4      # idle, never started
    with pytest.raises(RuntimeError, match="response 3"):
        board.read(0x300)                                               # nothing there: DECERR
    # one call without restart: the checker IP serves one frame, says done once, and waits
    drv.checker.write("burst", 1)
    drv.checker.start()
    zB, H = synthetic_frames(c, 3, seed=4)
    sure = np.zeros(c.ncls, dtype=np.int64)
    sure[3] = 2 * c.theta_exit                                          # wide margins: the frame exits
    out = np.zeros(st.sizes(c.a, c.ncls)["out"], dtype=np.uint32)
    board.receive(out)
    board.send(0, np.array(st.pack_base(c.a, 0, 0, sure), dtype=np.uint32))
    board.wait(2)
    board.run(100)
    assert st.unpack_out(c.a, out.tolist())["exit"]
    assert board.read(rtl.CHECKER) & 0xE == 0xE and board.read(rtl.CHECKER) & 0xE == 0x4          # done clears when it is read
    assert board.clashes() == 0 and drv.probe()["retired"] == 1
    with pytest.raises(TimeoutError):
        board.receive(out)
        board.wait(2, limit=1000)                                       # nobody sends anything
    # frames in several bursts give what the virtual board gives, words and counters
    a, b = rtl.RtlBoard(c).driver(burst_max=2, epoch=9), VirtualBoard(c).driver(epoch=9)
    for d in (a, b):
        d.start(scheduler="level", slack=8)
    x, y = a.infer(zB, H), b.infer(zB, H)
    assert [(r["frame"], r["epoch"], r["flags"], list(r["z"])) for r in x] == [(r["frame"], r["epoch"], r["flags"], list(r["z"])) for r in y]
    assert a.counters() == b.counters()


@needs_sim
def test_verilog_for_another_contract_is_refused():
    with pytest.raises(ValueError, match="generate it for yours"):
        rtl.RtlBoard(hls_stress_contract())
    with pytest.raises(FileNotFoundError, match="hls/bambu/build.py"):
        rtl.RtlBoard(gen=ROOT / "hls")


@needs_sim
def test_without_the_correction_of_the_stream_reads_the_path_fails(setup, tmp_path):
    """The Verilog as the HLS tool wrote it, with the pending read of an empty stream (hls/bambu/axis_read.cpp)."""
    gen = tmp_path / "gen"
    shutil.copytree(rtl.GEN, gen)
    f = gen / "accord_checker_hls.v"
    text = f.read_text()
    cancelled = "assign started_0 = active & ~done_port[0];"
    assert text.count(cancelled) == 3
    # the ports of the three modules carry their stream's name; put the generated condition back
    parts = text.split(cancelled)
    names = [p[p.rindex("_TVALID;\n", 0, len(p) - 1) - 40:].split("input ")[-1].split("_TVALID;")[0] for p in parts[:-1]]
    f.write_text("".join(p + f"assign started_0 = active & ~{n}_TVALID;" for p, n in zip(parts, names)) + parts[-1])
    c = hls_test_contract()
    board = rtl.RtlBoard(c, gen=gen, quiet=True)
    drv = board.driver()
    drv.start()
    zB, H = synthetic_frames(c, 3, seed=7, exits=False)
    got = drv.infer(zB[:1], H[:1])
    want = VirtualBoard(c).driver()
    want.start()
    assert want.infer(zB[:1], H[:1])[0]["commit"] and not got[0]["commit"]      # words are lost, and the gate fails closed
    assert list(got[0]["z"]) == list(zB[0])


# ----------------------------------------------------------------------------------------- the record
def test_the_ledger_holds_every_scenario():
    every = set(path.SCENARIOS)
    assert {name: set(runs) for name, runs in LEDGER["contracts"].items()} == {"test": every - {"load"}, "stress": every - {"load"}, "load": {"load"}}
    assert "no measurement" in LEDGER["cycles"]
    s = RUN["smoke"]
    assert s["frames"] == 24 and s["outcomes"] == {"commit": 23, "base logits": 0, "exit": 1} and s["equals_reference"]
    assert s["granted_destinations"] == s["requested_destinations"] and s["probe"]["expired_events"] == 0
    # a frame served alone is the sum of its stages, which follow one another without a gap
    st_ = s["stages"]
    a = hls_test_contract().a
    assert a.N * (2 * a.DS + a.DC) * a.D // 8 <= st_["trunk"]["median"] <= 1.05 * a.N * (2 * a.DS + a.DC) * a.D // 8
    total = sum(st_[k]["median"] for k in path.STAGES)
    assert abs(total - s["relation_frames"]["median"]) < 0.02 * s["relation_frames"]["median"]
    # the interval of back-to-back frames is shorter than the time a frame spends in the system
    assert RUN["pipeline"]["interval"]["median"] < s["relation_frames"]["max"]


@pytest.mark.parametrize("name,c", [("test", hls_test_contract()), ("stress", hls_stress_contract())])
def test_late_frames_and_faults_never_show_a_correction(name, c):
    o, d, f, h = (LEDGER["contracts"][name][k] for k in ("overload", "deadline", "fault", "hostile"))
    assert o["late_frames"] and o["largest_age"] <= o["t_max"] == c.t_max and o["next_frame_commits"]
    assert (o["skipped_by_producer"] > 0) == (name == "test")            # the second contract is served faster: nobody is overtaken
    assert d["longest_reaction"] < d["guard"] == shell.guard(c) and d["deadlines_tried"] == d["late"] + d["in_time"]
    # the two parts of the guard band: one frame on its own, and the frames that waited behind it
    behind = (shell.frames_in_system(c) - 1) * 2 * shell.checker_steps(c)["late"]
    assert d["longest_reaction"] <= shell.guard(c) - behind
    assert f == dict(f, **{"fault line raised": "base logits", "bit of a granted row": "base logits", "bit of a row not granted": "commit", "next frame": "commit"})
    assert h["equals_reference"] and sum(a["frames"] for a in h["attacks"].values()) == h["frames"] == 400
    assert h["attacks"]["honest"]["base logits"] == 0 and h["attacks"]["evidence cut short"]["commit"] > 0
    assert sum(h["verdicts"].values()) > 0 and h["dropped_packets"] > 0 and h["failed_replays"] > 0


def test_the_record_at_the_papers_load_is_the_papers_load():
    """Requested destinations per frame and closure shares are the paper's; the interval of the RTL is below the paper's."""
    r = LEDGER["contracts"]["load"]["load"]
    paper = json.loads((ROOT / "ledger" / "paper_reported.json").read_text())
    rates, want = paper["fig3_rates"], r["paper"]
    r1, r2 = (rates[f"requested_R{k}_pct_of_post_exit_dest"]["optimized"] for k in (1, 2))
    assert want["interval"] == paper["config"]["ii_cycles"]["optimized"]
    assert want["requested_per_frame"] == round(hls_test_contract().a.N * (r1 + r2) / 100, 2) and want["degree_2_share"] == round(100 * r2 / (r1 + r2), 1)
    assert list(want["closed_at"].values()) == rates["stop_depth_pct_of_requested"]["optimized"]
    assert r["equals_reference"] and r["commits"] == r["frames"] and r["at_the_papers_interval"]["late"] == 0
    assert r["requested_per_frame"] == want["requested_per_frame"] and r["degree_2_share"] == want["degree_2_share"]
    assert abs(r["closed_at"]["q6"] - want["closed_at"]["q6"]) < 1 and abs(sum(r["closed_at"].values()) - 100) < 0.2
    assert r["back_to_back"]["interval"]["max"] < want["interval"] and r["at_the_papers_interval"]["max_frames_in_system"] == 1


@pytest.mark.skipif(not FULL, reason="another simulation to build: ACCORD_FULL_COSIM=1")
@needs_sim
def test_the_paper_load_reproduces_its_record(tmp_path):
    """Needs the Verilog of the load contract, which ``hls/bambu/build.py --contract load`` leaves in build/bambu/load."""
    gen = ROOT / "build" / "bambu" / "load" / "verilog"
    if not gen.is_dir():
        pytest.skip("build it first: python3 hls/bambu/build.py --contract load")
    assert ledger_form(path.SCENARIOS["load"](path.Setup("load", gen, None))) == LEDGER["contracts"]["load"]["load"]
