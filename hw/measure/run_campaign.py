#!/usr/bin/env python3
"""Burst energy campaign on the board (PYNQ): the frames for an instrument that measures the power from outside.

The power is measured externally, as in the paper (Sec. 7): an instrument samples voltage and current of the supply rails and, in the same time base, the two marks
of the accelerator (hw/rtl/accord_marker.v; build the overlay with ``ACCORD_MARKER=1 make overlay``). This script gives it something to record. It streams
recorded frames through the PL in bursts (one DMA batch per burst), with idle time before, between and after them, and writes down which frame went
through in which burst. ``accord.measure.external`` puts that and the trace together.

    sudo -E python3 hw/measure/run_campaign.py --board board --bursts 20 --burst-frames 64 --stratum 0 --out run0/          # while the instrument records
    python3 -m accord.measure.external --trace trace.csv --time t --rail 12V=v,i --busy d0 --frame d1 --run run0/
    python3 -m accord.measure.reduce --run run0/ --out report.json

It writes ``bursts.npz`` (the burst, the stratum and the correctness of every frame, and the times of every burst on the clock of the PS), ``counters.json`` and
``probe.json``. Per-frame latencies are counted in the PL: the probe of the shell keeps the slowest frame and a histogram of all of them. hw/measure/README.md
describes the set-up of the instrument.

For a rough look without an instrument, ``--rails 5V`` reads the sensors on the board through PMBus instead and writes ``frames.npz`` and ``rails.npz`` itself. That is
no substitute: these sensors answer far too slowly to see a frame, the processor that reads them is part of the load, and there are no marks. A frame's window is then its
burst's window on the clock of the PS, divided evenly.

``board`` is the directory hw/ultra96/build_overlay.sh has filled. The images are the test digits of models/digits, or those
of an .npz with ``images`` (n, 32, 32, 3), uint8, and ``labels``.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

import numpy as np

from accord.demo import Digits
from accord.ultra96 import Ultra96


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
    ap.add_argument("--board", required=True, help="directory with accord.bit, accord.hwh, contract.json and overlay.json")
    ap.add_argument("--images", default=None, help="npz with images and labels; the test digits if not given")
    ap.add_argument("--rails", nargs="+", default=None, help="a rough look without an instrument: names of the PYNQ power rails to sum")
    ap.add_argument("--bursts", type=int, default=20)
    ap.add_argument("--burst-frames", type=int, default=50)
    ap.add_argument("--idle-s", type=float, default=None, help="idle time before and after the bursts (1 s; 10 s with --rails)")
    ap.add_argument("--gap-s", type=float, default=0.2, help="idle time between two bursts, in which the rails settle")
    ap.add_argument("--stratum", type=int, default=0, help="temperature-stratum id of this run")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    idle_s = a.idle_s if a.idle_s is not None else 10.0 if a.rails else 1.0

    sensors = []
    if a.rails:
        import pynq
        rails = pynq.get_rails()
        sensors = [rails[r].power for r in a.rails]
    board = Ultra96(a.board)
    if not a.rails and not board.about.get("marker"):
        print("ERROR: this overlay gives an instrument no marks. Build it with ACCORD_MARKER=1 make overlay (hw/measure/README.md)", file=sys.stderr)
        return 1
    drv = board.driver()
    drv.start()
    if a.images is None:
        net = Digits()
        images, y = net.images, net.labels
    else:
        with np.load(a.images) as f:
            images, y = f["images"], f["labels"]
    drv.clear_probe()                                   # its histogram is to hold the frames of this run and no others

    p_idle, log = None, None
    if a.rails:
        idle = RailLogger(sensors)                      # idle power, before anything runs
        idle.start()
        time.sleep(idle_s)
        idle.stop()
        p_idle = float(np.mean(idle.p))
        log = RailLogger(sensors)
        log.start()
        time.sleep(0.5)                                 # samples before the first window (windows must lie inside)
    else:
        print(f"the instrument has to record now: {idle_s:g} s idle, {a.bursts} bursts of {a.burst_frames} frames, {idle_s:g} s idle", flush=True)
        time.sleep(idle_s)
    t0s, t1s, correct, burst, begins, ends = [], [], [], [], [], []
    k = 0
    for b in range(a.bursts):
        idx = [(k + n) % len(y) for n in range(a.burst_frames)]
        ts = time.perf_counter()
        res = drv.classify(images[idx])
        te = time.perf_counter()
        begins.append(ts)
        ends.append(te)
        dt = (te - ts) / a.burst_frames
        for n, (i, r) in enumerate(zip(idx, res)):
            t0s.append(ts + n * dt)
            t1s.append(ts + (n + 1) * dt)
            correct.append(int(np.argmax(r["z"])) == int(y[i]))
            burst.append(b)
        k += a.burst_frames
        time.sleep(a.gap_s)                             # rails settle between bursts
    time.sleep(0.5 if a.rails else idle_s)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    said = dict(frames=len(burst), bursts=a.bursts)
    per_frame = dict(correct=np.array(correct, dtype=int), burst=np.array(burst), stratum=np.full(len(burst), a.stratum))
    np.savez(out / "bursts.npz", t_start_s=np.array(begins) - begins[0], t_end_s=np.array(ends) - begins[0], **per_frame)
    if log is not None:
        log.stop()
        t_origin = log.t[0]
        np.savez(out / "rails.npz", t_s=np.array(log.t) - t_origin, p_w=np.array(log.p), p_idle_w=p_idle, source="sensors on the board", rails=np.array(a.rails))
        np.savez(out / "frames.npz", t_start_s=np.array(t0s) - t_origin, t_end_s=np.array(t1s) - t_origin, **per_frame)
        said.update(rail_samples=len(log.t), p_idle_w=p_idle)
    (out / "counters.json").write_text(json.dumps(drv.counters(), indent=1))
    (out / "probe.json").write_text(json.dumps(drv.probe(), indent=1))
    print(json.dumps(said))
    return 0


if __name__ == "__main__":
    sys.exit(main())
