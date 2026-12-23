#!/usr/bin/env python3
"""Co-simulation of the relation path: the RTL of the shell under Icarus Verilog, with cycle-level models of the
two IPs and the PS around it (cocotb).

    python3 hw/sim/run.py                    all scenarios
    python3 hw/sim/run.py --only smoke guard some of them
    python3 hw/sim/run.py --check            ... and compare with ledger/rtl_cosim.json
    python3 hw/sim/run.py --write            ... and rewrite the ledger and the data of the figures
    python3 hw/sim/run.py --waves            keep waveforms (build/cosim/<build>/*.fst, for GTKWave)

The shell is built with the parameters accord.shell.parameters gives for the test contract (the anchor sizes)
and runs every scenario. ``guard`` also runs on a build without the guard band of the deadline (T_GUARD = 0),
and ``smoke`` and ``jitter`` on a build for the second design point (another contract, other sizes).

The scenarios and what they check are in hw/sim/test_shell.py; the bench and its timing assumptions in
hw/sim/bench.py. The run is deterministic: a rerun reproduces every recorded number.

Needs: iverilog, and ``pip install cocotb`` (2.0 or later).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from accord import shell  # noqa: E402
from accord.demo import hls_stress_contract, hls_test_contract  # noqa: E402

RTL = ["accord_axis_fifo.v", "accord_tdp_ram.v", "accord_probe.v", "accord_deadline_timer.v", "accord_pl_shell.v"]
SCENARIOS = ["smoke", "jitter", "backpressure", "deadline", "silent_producer", "payload_fault", "forged_witness", "guard", "driver",
             "overload", "overload_no_skip", "paced"]
CONTRACTS = {"test": hls_test_contract, "stress": hls_stress_contract}
# build: (contract, parameters that differ from the contract's, scenarios it runs, suffix of their records)
BUILDS = {"shell": ("test", {}, SCENARIOS, ""), "shell_no_guard": ("test", {"T_GUARD": 0}, ["guard"], "_no_guard"),
          "shell_second": ("stress", {}, ["smoke", "jitter"], "_second")}
RUNS = [case + suffix for _, _, cases, suffix in BUILDS.values() for case in cases]
FIGURES = ("smoke", "backpressure", "deadline", "guard", "guard_no_guard", "overload", "overload_no_skip", "paced")
LEDGER = ROOT / "ledger" / "rtl_cosim.json"
DATA = ROOT / "docs" / "figures" / "data"
BULK = ("trace", "events")                              # kept out of the ledger; written as CSV for the figures


def missing() -> list[str]:
    out = [t for t in ("iverilog", "vvp") if shutil.which(t) is None]
    try:
        import cocotb  # noqa: F401
        import cocotb_tools.runner  # noqa: F401
    except ImportError:
        out.append("cocotb")
    return out


def run_build(name: str, contract: str, override: dict, cases: list[str], build: Path, waves: bool, rtl: Path) -> dict:
    from cocotb_tools.runner import get_runner
    os.environ.pop("PYTEST_CURRENT_TEST", None)         # under pytest the cocotb runner would exit on a failed test
    params = dict(shell.parameters(CONTRACTS[contract]()), **override)
    runner = get_runner("icarus")
    bdir, out = build / name, build / name / "out"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    runner.build(sources=[rtl / f for f in RTL], hdl_toplevel="accord_pl_shell", build_dir=bdir, always=True,
                 parameters=params, timescale=("1ns", "1ps"), waves=waves, log_file=bdir / "build.log")
    env = {"ACCORD_COSIM_OUT": str(out), "ACCORD_COSIM_CONTRACT": contract, "PYTHONPATH": os.pathsep.join([str(HERE), str(ROOT), os.environ.get("PYTHONPATH", "")])}
    xml = bdir / "results.xml"
    try:
        runner.test(hdl_toplevel="accord_pl_shell", test_module="test_shell", testcase=cases, build_dir=bdir, test_dir=bdir,
                    extra_env=env, waves=waves, log_file=bdir / "sim.log", results_xml=str(xml))
    except SystemExit:                                  # failed tests are read from the results file below
        pass
    res = {}
    if not xml.exists():
        return res
    for tc in ET.parse(xml).getroot().iter("testcase"):
        bad = [c.tag for c in tc if c.tag in ("failure", "error")]
        res[tc.get("name")] = {"status": "skip" if any(c.tag == "skipped" for c in tc) else "fail" if bad else "pass",
                               "sim_ns": float(tc.get("sim_time_ns", 0)), "wall_s": float(tc.get("time", 0))}
    for case in cases:
        f = out / f"{case}.json"
        if case in res and f.exists():
            res[case]["result"] = json.loads(f.read_text())
    return res


def headline(name: str, r: dict) -> str:
    if name == "guard":
        return (f"T_GUARD {r['t_guard']}: last look at {r['last_look'][1]}, replay+Commit+output {r['tail_cycles']} cycles, "
                f"retired {r['retired_after_t_max'][1]:+d} cycles relative to T_max, {r['outcomes'][1]}")
    o = r.get("outcomes")
    mix = ", ".join(f"{v} {k}" for k, v in o.items() if v) if isinstance(o, dict) else ", ".join(o)
    return f"{r['frames']} frames in {r['cycles']} cycles: {mix}; max age {r['probe']['max_age']}"


def write_data(results: dict) -> None:
    """The series behind the figures: docs/figures/data/cosim_<scenario>_<trace|events>.csv."""
    DATA.mkdir(parents=True, exist_ok=True)
    for old in DATA.glob("cosim_*.csv"):
        old.unlink()
    for key in FIGURES:
        tr, ev = results[key].get("trace"), results[key].get("events")
        if tr:
            with open(DATA / f"cosim_{key}_trace.csv", "w", newline="") as f:
                w = csv.writer(f, lineterminator="\n")
                w.writerow(tr.keys())
                w.writerows(zip(*tr.values()))
        if ev:
            with open(DATA / f"cosim_{key}_events.csv", "w", newline="") as f:
                w = csv.writer(f, lineterminator="\n")
                w.writerow(["activity", "frame", "first_cycle", "last_cycle"])
                w.writerows(ev)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", default=None, choices=SCENARIOS)
    ap.add_argument("--build", type=Path, default=ROOT / "build" / "cosim")
    ap.add_argument("--waves", action="store_true")
    ap.add_argument("--rtl", type=Path, default=ROOT / "hw" / "rtl", help="directory with the RTL of the shell")
    ap.add_argument("--json", type=Path, default=None, help="write everything observed here (with traces)")
    ap.add_argument("--check", action="store_true", help="compare with ledger/rtl_cosim.json")
    ap.add_argument("--write", action="store_true", help="rewrite ledger/rtl_cosim.json and docs/figures/data/cosim_*.csv")
    args = ap.parse_args(argv)
    if missing():
        print("missing: " + ", ".join(missing()) + " (apt install iverilog; pip install cocotb)", file=sys.stderr)
        return 2
    cases = args.only or SCENARIOS
    t0, results, ok = time.time(), {}, True
    for name, (contract, override, runs, suffix) in BUILDS.items():
        todo = [c for c in runs if c in cases]
        if not todo:
            continue
        got = run_build(name, contract, override, todo, args.build.resolve(), args.waves, args.rtl.resolve())
        for case in todo:
            r = got.get(case, {"status": "missing"})
            key = case + suffix
            good = r["status"] == "pass" and "result" in r
            ok &= good
            if good:
                results[key] = r["result"]
            print(f"{'PASS' if good else 'FAIL':5} {key:16} " + (headline(case, r["result"]) if good else f"see {args.build / name / 'sim.log'}"))
    print(f"{len(results)} scenarios in {time.time() - t0:.0f} s")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(results))
    summary = {"what": "co-simulation of hw/rtl/accord_pl_shell.v (Icarus Verilog, cocotb) with timed models of the two IPs and the PS",
               "timing": "cycle counts follow the assumed timing of the IP models (hw/sim/bench.py, Timing); they are not measurements",
               "scenarios": {k: {x: v for x, v in r.items() if x not in BULK} for k, r in results.items()}}
    if args.write and ok and not args.only:
        LEDGER.write_text(json.dumps(summary, indent=1) + "\n")
        write_data(results)
        print(f"wrote {LEDGER.relative_to(ROOT)} and docs/figures/data/cosim_*.csv")
    if args.check:
        want = json.loads(LEDGER.read_text())["scenarios"]
        diff = [k for k in summary["scenarios"] if summary["scenarios"][k] != want.get(k)]
        if diff:
            print("differs from ledger/rtl_cosim.json: " + ", ".join(diff), file=sys.stderr)
            ok = False
        else:
            print(f"{len(summary['scenarios'])} scenarios equal ledger/rtl_cosim.json")
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
