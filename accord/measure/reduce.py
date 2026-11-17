"""Reduce the records of a board run to the paper's measurement quantities (Sec. 7, "Measurement").

Inputs are two ``.npz`` files that the campaign script (hw/measure/run_campaign.py) writes:

    frames.npz   t_start_s, t_end_s         per-frame window on the rail clock (s)           required
                 correct                    1 if the visible prediction was right             optional
                 t_issue_cycles, t_retire_cycles, retired_count   PL-side retirement record    optional
                 counter_mj                 per-frame energy estimated from PL counters (mJ)  optional
                 burst, stratum             burst id and temperature-stratum id of each frame  optional
    rails.npz    t_s, p_w                   boundary power of the matched marked rails (W)     required
                 p_idle_w                   idle power of the same rails (W, scalar)           required

Everything reported is a function of those records; nothing here estimates a missing value. Optional
sections appear in the report only when their inputs are present; with ``burst`` and ``stratum`` the
report adds burst-stratified bootstrap intervals (accord.stats.bootstrap; the replicate count and the
percentile interval are parameters, the paper does not state them). EDP99 is in mJ*ms (mean frame energy times
the 99th-percentile latency; the percentile uses the 'higher' rule unless ``--method`` says otherwise).

    python -m accord.measure.reduce --frames frames.npz --rails rails.npz --out report.json
"""
from __future__ import annotations

import argparse
import json
import sys

import numpy as np

from ..stats.bootstrap import burst_stratified_bootstrap
from .rails import (counter_validation, energy_per_frame, initiation_interval_kfps, latency_percentiles,
                    retirement_report)


def reduce_run(frames: dict, rails: dict, *, method: str = "higher", t_max_cycles: int = 80_000,
               ii_cycles: float | None = None, f_hz: float = 200e6, n_boot: int = 10_000,
               level: float = 0.95, seed: int = 0) -> dict:
    t0, t1 = np.asarray(frames["t_start_s"], dtype=float), np.asarray(frames["t_end_s"], dtype=float)
    if len(t0) == 0 or len(t0) != len(t1) or np.any(t1 <= t0):
        raise ValueError("frame windows must be non-empty and end after they start")
    windows = np.stack([t0, t1], axis=1)
    e_mj = energy_per_frame(rails["t_s"], rails["p_w"], windows, float(rails["p_idle_w"]))
    lat_ms = (t1 - t0) * 1e3
    q = latency_percentiles(lat_ms, (99.0, 99.9), method)
    rep = dict(frames=int(len(t0)), energy_mj_mean=float(e_mj.mean()), latency_ms=dict(
        mean=float(lat_ms.mean()), p99=q[99.0], p999=q[99.9], percentile_method=method),
        edp99_mj_ms=float(e_mj.mean() * q[99.0]))
    if "burst" in frames and "stratum" in frames:
        per_frame = np.stack([e_mj, lat_ms], axis=1)
        p99 = lambda v: float(np.percentile(v, 99.0, method=method))   # noqa: E731
        kw = dict(n_boot=n_boot, level=level, seed=seed)
        b, st = frames["burst"], frames["stratum"]
        ci = lambda stat, vals: [float(x) for x in burst_stratified_bootstrap(vals, b, st, stat, **kw)]  # noqa: E731
        rep["intervals"] = dict(
            level=level, n_boot=n_boot, bursts=int(len(np.unique(b))), strata=int(len(np.unique(st))),
            energy_mj_mean=ci(lambda v: float(v.mean()), e_mj),
            latency_ms_p99=ci(p99, lat_ms),
            edp99_mj_ms=ci(lambda v: float(v[:, 0].mean() * p99(v[:, 1])), per_frame))
    if "correct" in frames:
        rep["top1"] = float(np.asarray(frames["correct"], dtype=float).mean())
    if all(k in frames for k in ("t_issue_cycles", "t_retire_cycles", "retired_count")):
        rep["retirement"] = retirement_report(frames["t_issue_cycles"], frames["t_retire_cycles"],
                                              frames["retired_count"], t_max_cycles)
    if "counter_mj" in frames:
        rep["counter_validation"] = counter_validation(e_mj, frames["counter_mj"])
    if ii_cycles is not None:
        rep["throughput_kfps"] = initiation_interval_kfps(ii_cycles, f_hz)
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--frames", required=True)
    ap.add_argument("--rails", required=True)
    ap.add_argument("--out", default=None, help="write the report here (default: stdout)")
    ap.add_argument("--method", default="higher", help="numpy percentile method")
    ap.add_argument("--t-max-cycles", type=int, default=80_000)
    ap.add_argument("--ii-cycles", type=float, default=None, help="measured initiation interval (cycles)")
    a = ap.parse_args(argv)
    with np.load(a.frames) as f, np.load(a.rails) as r:
        rep = reduce_run({k: f[k] for k in f.files}, {k: r[k] for k in r.files}, method=a.method,
                         t_max_cycles=a.t_max_cycles, ii_cycles=a.ii_cycles)
    text = json.dumps(rep, indent=1, sort_keys=True)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(text + "\n")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
