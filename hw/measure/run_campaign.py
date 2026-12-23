#!/usr/bin/env python3
"""Burst energy campaign on the board (PYNQ): burst windows and rail power in one clock.

Streams recorded frames through the PL in bursts (one DMA batch per burst) while a thread polls the selected
power rails, and writes ``frames.npz`` and ``rails.npz`` in the format ``python -m accord.measure.reduce``
reads. Burst windows and rail samples share ``time.perf_counter``; idle power is the mean over an idle
interval taken before the run.

The PL serves a burst on its own; the PS sees only the start and the end of the DMA batch. A frame's window is
therefore its burst's window divided evenly, which gives energy per frame and throughput. Per-frame latency
percentiles need a cycle count read out of the PL: the deadline timer (hw/rtl/accord_deadline_timer.v) has an
``elapsed`` output for the frame it is timing, which the block design of this repository does not bring out to
the PS. The polling rate of the rails is limited by their PMBus reads.

    python hw/measure/run_campaign.py --bit accord.bit --contract contract.json --regmaps regmaps/ \
        --frames calib.npz --rails 5V --bursts 20 --burst-frames 64 --stratum 0 --out run0/
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

import numpy as np

from accord.contract import Contract
from accord.driver import from_overlay


class RailLogger(threading.Thread):
    """Samples the summed power of the given rails as fast as the sensors answer."""

    def __init__(self, sensors):
        super().__init__(daemon=True)
        self.sensors, self.t, self.p, self._stop_flag = sensors, [], [], threading.Event()

    def run(self):
        while not self._stop_flag.is_set():
            self.p.append(sum(float(s.read()) for s in self.sensors))
            self.t.append(time.perf_counter())

    def stop(self):
        self._stop_flag.set()
        self.join()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bit", required=True)
    ap.add_argument("--contract", required=True)
    ap.add_argument("--regmaps", required=True)
    ap.add_argument("--frames", required=True, help="npz with H, zB, y (accord.train.cli export)")
    ap.add_argument("--rails", nargs="+", required=True, help="names of the PYNQ power rails to sum")
    ap.add_argument("--bursts", type=int, default=20)
    ap.add_argument("--burst-frames", type=int, default=50)
    ap.add_argument("--idle-s", type=float, default=10.0)
    ap.add_argument("--stratum", type=int, default=0, help="temperature-stratum id of this run")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    import pynq
    from pynq import Overlay
    rails = pynq.get_rails()
    sensors = [rails[r].power for r in a.rails]
    c = Contract.from_json(Path(a.contract).read_text())
    regmaps = {k: json.loads((Path(a.regmaps) / f"{k}.json").read_text()) for k in ("producer", "checker")}
    drv = from_overlay(c, Overlay(a.bit), regmaps)
    drv.start()
    with np.load(a.frames) as f:
        H, zB, y = f["H"], f["zB"], f["y"]

    idle = RailLogger(sensors)                          # idle power, before anything runs
    idle.start()
    time.sleep(a.idle_s)
    idle.stop()
    p_idle = float(np.mean(idle.p))

    log = RailLogger(sensors)
    log.start()
    time.sleep(0.5)                                     # samples before the first window (windows must lie inside)
    t0s, t1s, correct, burst = [], [], [], []
    k = 0
    for b in range(a.bursts):
        idx = [(k + n) % len(y) for n in range(a.burst_frames)]
        ts = time.perf_counter()
        res = drv.infer(zB[idx], H[idx])
        te = time.perf_counter()
        dt = (te - ts) / a.burst_frames
        for n, (i, r) in enumerate(zip(idx, res)):
            t0s.append(ts + n * dt)
            t1s.append(ts + (n + 1) * dt)
            correct.append(int(np.argmax(r["z"])) == int(y[i]))
            burst.append(b)
        k += a.burst_frames
        time.sleep(0.2)                                 # rails settle between bursts
    time.sleep(0.5)
    log.stop()

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t_origin = log.t[0]
    np.savez(out / "rails.npz", t_s=np.array(log.t) - t_origin, p_w=np.array(log.p), p_idle_w=p_idle)
    np.savez(out / "frames.npz", t_start_s=np.array(t0s) - t_origin, t_end_s=np.array(t1s) - t_origin,
             correct=np.array(correct, dtype=int), burst=np.array(burst), stratum=np.full(len(burst), a.stratum))
    (out / "counters.json").write_text(json.dumps(drv.counters(), indent=1))
    print(json.dumps(dict(frames=len(burst), rail_samples=len(log.t), p_idle_w=p_idle)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
