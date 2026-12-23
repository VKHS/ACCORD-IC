"""Co-simulation of the relation path on the RTL of the shell (hw/sim): Icarus Verilog and cocotb.

hw/sim/run.py runs the scenarios of hw/sim/test_shell.py; these tests run it and compare with the recorded
result (ledger/rtl_cosim.json). The run is deterministic, so every recorded number must come back. A shell with
a defect must fail. By default four short scenarios run, one of them also on the second design point;
ACCORD_FULL_COSIM=1 runs all of them (about three minutes). The tests are skipped without iverilog and cocotb.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    """A script of hw/ as a module, under a name of its own (hw/sim and hw/formal both have a run.py)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


cosim = _load("accord_cosim_run", ROOT / "hw" / "sim" / "run.py")
from accord import shell  # noqa: E402
from accord.demo import hls_test_contract  # noqa: E402

pytestmark = pytest.mark.skipif(bool(cosim.missing()), reason="needs iverilog and cocotb (pip install cocotb)")
FULL = os.environ.get("ACCORD_FULL_COSIM") == "1"
SHORT = ["smoke", "payload_fault", "forged_witness", "driver"]


def run(*args: str, timeout: int = 1800) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "hw" / "sim" / "run.py"), *args], capture_output=True, text=True, timeout=timeout)


def test_the_scenarios_pass_and_reproduce_the_ledger(tmp_path):
    only = [] if FULL else ["--only", *SHORT]
    r = run("--check", "--build", str(tmp_path / "cosim"), "--json", str(tmp_path / "all.json"), *only)
    assert r.returncode == 0, r.stdout + r.stderr
    got = json.loads((tmp_path / "all.json").read_text())
    assert set(got) == (set(cosim.RUNS) if FULL else {*SHORT, "smoke_second"})
    for name, res in got.items():
        assert res["payload_collisions"] == 0 and not res["probe"]["overflow"], name
        assert res["widest_window"] <= 4


def test_the_ledger_holds_every_scenario_and_what_each_one_showed():
    led = json.loads((ROOT / "ledger" / "rtl_cosim.json").read_text())
    s = led["scenarios"]
    assert set(s) == set(cosim.RUNS) and len(cosim.RUNS) == len(set(cosim.RUNS)) == 15
    assert "not measurements" in led["timing"]
    # where time plays no part, the RTL run equals the untimed reference
    for name in ("smoke", "smoke_second", "jitter", "jitter_second", "backpressure", "deadline", "silent_producer", "payload_fault",
                 "forged_witness", "paced"):
        assert s[name]["equals_reference"] is True
    # random timing changes nothing, on two contracts with shells of different sizes
    assert s["jitter"]["frames"] == s["jitter_second"]["frames"] == 48 and s["jitter"]["probe"]["expired_events"] == 0
    assert s["smoke"]["parameters"] != s["smoke_second"]["parameters"] and s["jitter"]["capacity"] != s["jitter_second"]["capacity"]
    assert s["driver"]["equals_virtual_board"] is True
    assert s["smoke"]["outcomes"] == {"commit": 23, "base logits": 0, "exit": 1} and s["smoke"]["frames"] == 24
    # the frame window closed at NONREUSE frames, and the queues stayed within what they hold
    bp = s["backpressure"]
    assert bp["widest_window"] == 4 and bp["probe"]["max_occ_out"] == bp["capacity"]["out"]
    assert all(bp["probe"][f"max_occ_{q}"] <= bp["capacity"][q] for q in ("base", "evidence", "witness", "out"))
    # the deadline: retired with base logits just after the timer expired, whatever the producer does
    limit = s["deadline"]["deadline_cycles"]
    assert limit == 80000 - shell.guard(hls_test_contract()) and s["deadline"]["outcomes"] == ["commit", "base logits", "commit", "commit"]
    assert limit < s["deadline"]["ages"][1] <= limit + 16
    assert s["silent_producer"]["outcomes"] == ["base logits"] * 3 and all(limit < a <= limit + 48 for a in s["silent_producer"]["ages"])
    assert s["silent_producer"]["stalled_cycles"]["base"] == 0
    assert s["payload_fault"]["outcomes"] == ["commit", "base logits", "commit", "commit"] and s["payload_fault"]["fail_replay"] == 1
    assert s["forged_witness"]["verdict_change"] == {"closure": 1}
    # the guard band: the same frame, the last look that still passes
    g, n = s["guard"], s["guard_no_guard"]
    assert g["tail_cycles"] == n["tail_cycles"] <= g["guard_bound"] == g["t_guard"] and n["t_guard"] == 0
    assert g["outcomes"][1] == n["outcomes"][1] == "commit"
    assert g["retired_after_t_max"][1] <= 0 < n["retired_after_t_max"][1] == n["tail_cycles"]
    # overload: late frames retire base logits; the producer skips those that have left, and the second burst is
    # served; without the rule it is lost; with bursts sized by the driver no frame is late
    o, n, p = s["overload"], s["overload_no_skip"], s["paced"]
    assert o["retired_at_deadline"] == list(range(2, 8)) and n["retired_at_deadline"] == list(range(2, 10))
    assert (o["skipped_by_producer"], n["skipped_by_producer"], p["skipped_by_producer"]) == (4, 0, 0)
    assert not o["trunk_runs_for_retired_frames"] and n["trunk_runs_for_retired_frames"] == [3, 4, 5, 6]
    assert 30000 < o["frame_interval"] < 32000 and p["burst_max"] == 2 and p["outcomes"] == ["commit"] * 11
    assert max(p["ages"]) < p["deadline_cycles"] and p["probe"]["expired_events"] == 0
    for name, res in s.items():
        assert max(res["ages"]) <= 80000 + (res["tail_cycles"] + 1 if name == "guard_no_guard" else 0), name


# (what the edit breaks, file, text, replacement, the scenario that must fail)
COSIM_MUTANTS = [
    ("the read port answers with the write port's address", "accord_tdp_ram.v", "if (b_en) b_dout <= mem[b_word];", "if (b_en) b_dout <= mem[a_word];", "payload_fault"),
    ("the probe counts writes as reads", "accord_probe.v", "if (payload_read)  payload_rd <= payload_rd + 32'd1;",
     "if (payload_write) payload_rd <= payload_rd + 32'd1;", "payload_fault"),
    ("a frame's age starts at one", "accord_deadline_timer.v", "age[tail]  <= {AGE_BITS{1'b0}};", "age[tail]  <= {{(AGE_BITS-1){1'b0}}, 1'b1};", "payload_fault"),
    ("the checker reads through the producer's address", "accord_pl_shell.v", ".b_addr(pb_addr)", ".b_addr(pa_addr)", "payload_fault"),
    ("the queues report one word too few", "accord_axis_fifo.v", "assign occupancy     = {1'b0, level} + {{(AW+1){1'b0}}, out_valid};",
     "assign occupancy     = {1'b0, level};", "payload_fault"),
    ("the timer ignores the guard band", "accord_pl_shell.v", ".T_MAX(T_MAX - T_GUARD)", ".T_MAX(T_MAX)", "guard"),
]
COSIM_SAMPLE = {"the read port answers with the write port's address", "the probe counts writes as reads"}


@pytest.mark.parametrize("name,file,old,new,scenario", [m for m in COSIM_MUTANTS if FULL or m[0] in COSIM_SAMPLE], ids=lambda v: v if " " in str(v) else None)
def test_a_shell_with_a_defect_fails_the_cosimulation(tmp_path, name, file, old, new, scenario):
    rtl = tmp_path / "rtl"
    shutil.copytree(ROOT / "hw" / "rtl", rtl)
    src = (rtl / file).read_text()
    assert src.count(old) == 1, f"mutation site not found in {file}: {old!r}"
    (rtl / file).write_text(src.replace(old, new))
    r = run("--only", scenario, "--rtl", str(rtl), "--build", str(tmp_path / "cosim"))
    assert r.returncode == 1 and "FAIL" in r.stdout, f"{scenario} passes with: {name}\n{r.stdout}{r.stderr}"
