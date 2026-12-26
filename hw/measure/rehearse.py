#!/usr/bin/env python3
"""A rehearsal of the energy measurement without a board and without an instrument.

    python3 hw/measure/rehearse.py [--out DIR] [--bursts 3] [--burst-frames 6]

Everything that will run on the day runs here: hw/measure/run_campaign.py streams digits in bursts, accord.measure.external cuts the trace of the instrument with the
marks, accord.measure.reduce makes the report. The board is the RTL of the overlay under Verilator with accord_marker.v beside it, so the marks and the latencies are those
of the design. **The power is invented:** a 12 V rail that draws a constant power while the accelerator is idle and 1.5 W more while a frame is in it, behind a filter
and with noise, sampled a million times a second. The energy that comes out has to be the one that was put in. It says nothing about the energy of the design.

``--record`` keeps the marks of the first burst in docs/figures/data/marks.json, from which docs/figures/hardware_diagrams.py draws them.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from accord.measure import external, reduce  # noqa: E402
from accord.ultra96 import SimulatedUltra96  # noqa: E402

MHZ, RATE = 200.0, 1e6                          # clock of the PL, samples per second of the instrument
IDLE_W, WORK_W, VOLT = 4.0, 1.5, 12.0           # invented
FILTER_S, NOISE_W = 2e-6, 0.03                  # ... and so are the filter of the supply and the noise of the instrument
RECORD = ROOT / "docs" / "figures" / "data" / "marks.json"


def script(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def do(step, *args) -> None:
    """One command of the measurement, as it is typed."""
    if step([str(a) for a in args]) != 0:
        raise SystemExit(f"{step.__module__} has stopped with an error")


def campaign(out: Path, bursts: int, frames: int) -> np.ndarray:
    """The real campaign script on the simulated overlay. Returns the edges of the marks: cycle, busy, frame."""
    board = SimulatedUltra96(extra=(ROOT / "hw" / "rtl" / "accord_marker.v", HERE / "marks.v"))
    board.about = {"clock_mhz": MHZ, "marker": True}
    run = script("run_campaign")
    run.Ultra96 = lambda folder: board
    do(run.main, "--board", "simulated", "--bursts", bursts, "--burst-frames", frames, "--idle-s", 0, "--gap-s", 0, "--out", out)
    board.run(1000)
    edges = np.loadtxt(board.built / "marks.txt", dtype=np.int64, ndmin=2)
    wrong = board.check()
    board.close()
    if wrong:
        raise SystemExit(f"the overlay has broken the rules of its memory port: {wrong}")
    return edges


def trace(edges: np.ndarray, seed: int = 0, gap_s: float = 4e-3) -> dict:
    """What an instrument would record: time, voltage and current of the rail, and both marks at their 1.8 V. The bursts are moved apart, since the simulated PS
    leaves less idle time between them than a real one."""
    at = edges[:, 0] / (MHZ * 1e6)
    up = np.flatnonzero((edges[:, 1] == 1) & (np.concatenate([[0], edges[:-1, 1]]) == 0))
    shift = np.zeros(len(at))
    for k, i in enumerate(up):                                                    # the k-th burst begins gap_s after the one before has ended
        before = at[i - 1] + shift[i - 1] if i else 0.0
        shift[i:] = before + gap_s - at[i]
    at = at + shift
    t = np.arange(0, at[-1] + gap_s, 1 / RATE)
    k = np.searchsorted(at, t, "right") - 1
    level = lambda c: np.where(k >= 0, edges[np.maximum(k, 0), c], 0)              # noqa: E731
    busy, frame = level(1), level(2)
    # the power that is put in: constant while a frame is in the accelerator. The filter smears its edges and keeps its energy
    share, y, a = np.empty(len(t)), 0.0, 1 - np.exp(-1 / (RATE * FILTER_S))
    for i, b in enumerate(busy):
        y += a * (b - y)
        share[i] = y
    rng = np.random.default_rng(seed)
    p = IDLE_W + WORK_W * share + rng.normal(0, NOISE_W, len(t))
    v = VOLT + rng.normal(0, 0.002, len(t))
    return {"t": t, "v": v, "i": p / v, "busy": 1.8 * busy + rng.normal(0, 0.02, len(t)), "frame": 1.8 * frame + rng.normal(0, 0.02, len(t)),
            "busy_s": float(sum(z - a for a, z in zip(at[up], np.concatenate([at[up[1:] - 1], at[-1:]]))))}


def first_burst(edges: np.ndarray, frames: int) -> dict:
    """The marks of the first burst, counted from the first word of its first image."""
    end = int(np.flatnonzero(edges[:, 1] == 0)[0])
    if len(edges[:end + 1]) != frames + 1:
        raise ValueError("a burst has an edge for its beginning and one for every result")
    return {"kind": "simulated RTL", "note": "the lines of hw/rtl/accord_marker.v beside the simulated overlay, one burst: [cycle, busy, frame] at every change",
            "clock_mhz": MHZ, "frames": frames, "edges": [[int(n - edges[0, 0]), int(b), int(f)] for n, b, f in edges[:end + 1]]}


def rehearse(out: Path, bursts: int = 3, frames: int = 6) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    edges = campaign(out, bursts, frames)
    tr = trace(edges)
    put_in = WORK_W * tr["busy_s"] / (bursts * frames) * 1e3                       # mJ per frame
    np.savetxt(out / "trace.csv", np.stack([tr[k] for k in ("t", "v", "i", "busy", "frame")], axis=1), fmt="%.7g", delimiter=",", header="t,v,i,d0,d1", comments="")
    do(external.main, "--trace", out / "trace.csv", "--time", "t", "--rail", "12V=v,i", "--busy", "d0", "--frame", "d1", "--run", out)
    do(reduce.main, "--run", out, "--mhz", MHZ, "--out", out / "report.json")
    rep = json.loads((out / "report.json").read_text())
    return {"put_in_mj": put_in, "found_mj": rep["energy_mj_mean"], "report": rep, "marks": first_burst(edges, frames)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "rehearsal")
    ap.add_argument("--bursts", type=int, default=3)
    ap.add_argument("--burst-frames", type=int, default=6)
    ap.add_argument("--record", action="store_true", help="keep the marks of the first burst for the figure")
    a = ap.parse_args(argv)
    r = rehearse(a.out, a.bursts, a.burst_frames)
    if a.record:
        RECORD.write_text(json.dumps(r["marks"]) + "\n", encoding="utf-8")
    off = 100 * (r["found_mj"] / r["put_in_mj"] - 1)
    print(f"invented energy per frame {r['put_in_mj']:.4f} mJ, found again {r['found_mj']:.4f} mJ ({off:+.2f} %); files in {a.out}")
    return 0 if abs(off) < 1 else 1


if __name__ == "__main__":
    raise SystemExit(main())
