"""Reduce the records of a board run to the paper's measurement quantities (Sec. 7, "Measurement").

The power comes from outside the chip: an instrument samples the supply rails and, in the same time base, the marks of the accelerator, and
accord/measure/external.py makes these two ``.npz`` files of its trace (hw/measure/README.md). hw/measure/run_campaign.py can write them as well,
from the sensors of the board, for a rough look:

    frames.npz   t_start_s, t_end_s         per-frame window on the rail clock (s)           required
                 correct                    1 if the visible prediction was right             optional
                 t_issue_cycles, t_retire_cycles, retired_count   PL-side retirement record    optional
                 counter_mj                 per-frame energy estimated from PL counters (mJ)  optional
                 burst, stratum             burst id and temperature-stratum id of each frame  optional
    rails.npz    t_s, p_w                   boundary power of the matched marked rails (W)     required
                 p_idle_w                   idle power of the same rails (W, scalar)           required
                 source, rails, samples_per_frame, idle_s   where the power comes from        optional
    probe.json   histogram, bin_cycles, max_age   the time every frame spent in the PL        optional

Everything reported is a function of those records; nothing here estimates a missing value. Optional
sections appear in the report only when their inputs are present; with ``burst`` and ``stratum`` the
report adds burst-stratified bootstrap intervals (accord.stats.bootstrap; the replicate count and the
percentile interval are parameters, the paper does not state them). EDP99 is in mJ*ms (mean frame energy times
the 99th-percentile latency; the percentile uses the 'higher' rule unless ``--method`` says otherwise).

In a burst a frame's window is the distance between two results, and not its latency, because the next image enters long before. Then the latencies come
from the probe of the PL (``--probe``), and EDP99 is formed with them. ``--against`` compares with the report of another design that was measured on the
same rails. ``--run`` takes the folder of a run with these three files, and several of them, such as the temperature strata of a campaign, make one report.

    python -m accord.measure.reduce --frames frames.npz --rails rails.npz --probe probe.json --out report.json
    python -m accord.measure.reduce --run run0 --run run1 --run run2 --run run3 --out report.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from ..stats.bootstrap import burst_stratified_bootstrap
from .rails import (counter_validation, energy_per_frame, initiation_interval_kfps, latency_percentiles,
                    percentiles_of_histogram, retirement_report)


def reduce_run(frames: dict, rails: dict, *, method: str = "higher", t_max_cycles: int = 80_000,
               ii_cycles: float | None = None, f_hz: float = 200e6, n_boot: int = 10_000,
               level: float = 0.95, seed: int = 0, probe: dict | None = None) -> dict:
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
    if "source" in rails:                                              # where the power comes from
        each = np.asarray(rails.get("p_idle_each_w", rails["p_idle_w"]), dtype=float)
        rep["power"] = dict(source=str(rails["source"]), rails=[str(r) for r in np.atleast_1d(rails["rails"])], p_idle_w=each.tolist())
        rep["power"].update({k: float(rails[k]) for k in ("samples_per_frame", "idle_s") if k in rails})
    if probe is not None:                                              # frames overlap in a burst: their latencies are those the PL has counted
        cyc = percentiles_of_histogram(probe["histogram"], probe["bin_cycles"], probe["max_age"], method=method)
        ms = {k: v / f_hz * 1e3 for k, v in cyc.items()}
        rep["frame_interval_ms"] = rep["latency_ms"]
        rep["latency_ms"] = dict(p99=ms[99.0], p999=ms[99.9], longest=probe["max_age"] / f_hz * 1e3,
                                 percentile_method=f"upper edge of the bin of {probe['bin_cycles']} cycles in the probe's histogram")
        rep["edp99_mj_ms"] = float(e_mj.mean() * ms[99.0])
    if "burst" in frames and "stratum" in frames:
        per_frame = np.stack([e_mj, lat_ms], axis=1)
        p99 = lambda v: float(np.percentile(v, 99.0, method=method))   # noqa: E731
        kw = dict(n_boot=n_boot, level=level, seed=seed)
        b, st = frames["burst"], frames["stratum"]
        ci = lambda stat, vals: [float(x) for x in burst_stratified_bootstrap(vals, b, st, stat, **kw)]  # noqa: E731
        rep["intervals"] = dict(
            level=level, n_boot=n_boot, bursts=int(len(np.unique(b))), strata=int(len(np.unique(st))),
            energy_mj_mean=ci(lambda v: float(v.mean()), e_mj))
        if probe is None:                                              # the probe keeps no latency per burst, so there is nothing to resample
            rep["intervals"].update(latency_ms_p99=ci(p99, lat_ms), edp99_mj_ms=ci(lambda v: float(v[:, 0].mean() * p99(v[:, 1])), per_frame))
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


def combine(runs: list[tuple[dict, dict, dict | None]]) -> tuple[dict, dict, dict | None]:
    """(frames, rails, probe) of several runs as those of one: the traces lie one after another, each with its own idle power taken off, the bursts are
    numbered through, and the histograms of the probe are added up. The runs have to be measured on the same rails."""
    if not runs:
        raise ValueError("no run")
    if len(runs) == 1:
        return runs[0]
    names = [sorted(str(r) for r in np.atleast_1d(rails.get("rails", []))) for _, rails, _ in runs]
    if any(n != names[0] for n in names) or len({str(rails.get("source", "")) for _, rails, _ in runs}) > 1:
        raise ValueError(f"the runs are not measured on the same rails: {names}")
    keys = set.intersection(*(set(f) for f, _, _ in runs)) - {"t_start_s", "t_end_s", "burst"}
    frames: dict = {k: np.concatenate([np.asarray(f[k]) for f, _, _ in runs]) for k in sorted(keys)}
    start, end, burst, t, p, at, first = [], [], [], [], [], 0.0, 0
    for f, rails, _ in runs:
        shift = at - float(rails["t_s"][0])
        t.append(np.asarray(rails["t_s"], dtype=float) + shift)
        p.append(np.asarray(rails["p_w"], dtype=float) - float(rails["p_idle_w"]))
        start.append(np.asarray(f["t_start_s"], dtype=float) + shift)
        end.append(np.asarray(f["t_end_s"], dtype=float) + shift)
        at = float(t[-1][-1]) + 1.0                                    # a second apart, so that no window reaches from one run into the next
        if "burst" in f:
            which, number = np.unique(f["burst"], return_inverse=True)
            burst.append(first + number)
            first += len(which)
    frames.update(t_start_s=np.concatenate(start), t_end_s=np.concatenate(end))
    if len(burst) == len(runs):
        frames["burst"] = np.concatenate(burst)
    joined = dict(t_s=np.concatenate(t), p_w=np.concatenate(p), p_idle_w=0.0, p_idle_each_w=[float(r["p_idle_w"]) for _, r, _ in runs])
    if names[0]:
        joined.update(source=runs[0][1]["source"], rails=np.array(names[0]))
        n = np.array([len(f["t_start_s"]) for f, _, _ in runs])
        if all("samples_per_frame" in r for _, r, _ in runs):
            joined["samples_per_frame"] = float(np.average([float(r["samples_per_frame"]) for _, r, _ in runs], weights=n))
        if all("idle_s" in r for _, r, _ in runs):
            joined["idle_s"] = float(sum(float(r["idle_s"]) for _, r, _ in runs))
    probes = [q for _, _, q in runs]
    if any(q is None for q in probes):
        if any(q is not None for q in probes):
            raise ValueError("some of the runs have a probe.json and some have none")
        return frames, joined, None
    if len({(q["bin_cycles"], len(q["histogram"])) for q in probes}) > 1:
        raise ValueError("the probes of the runs count in different bins")
    return frames, joined, dict(histogram=np.sum([q["histogram"] for q in probes], axis=0).tolist(), bin_cycles=probes[0]["bin_cycles"],
                                max_age=max(q["max_age"] for q in probes))


def matched(a: dict, b: dict) -> list[str]:
    """The rails two reports share. Energies are compared only when both were measured on the same ones."""
    ra, rb = (sorted(r.get("power", {}).get("rails", [])) for r in (a, b))
    if not ra or ra != rb:
        raise ValueError(f"not measured on the same rails: {ra or 'unknown'} and {rb or 'unknown'}")
    return ra


def against(rep: dict, other: dict) -> dict:
    """This design beside another one: percent less energy, p99 latency and EDP99, as in the paper's Table 5. Both have to be measured on the same rails."""
    less = lambda a, b: float(100 * (1 - a / b))                       # noqa: E731
    return dict(rails=matched(rep, other), energy_reduction_pct=less(rep["energy_mj_mean"], other["energy_mj_mean"]),
                p99_reduction_pct=less(rep["latency_ms"]["p99"], other["latency_ms"]["p99"]), edp99_reduction_pct=less(rep["edp99_mj_ms"], other["edp99_mj_ms"]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", action="append", type=Path, default=[], help="folder of a run with frames.npz, rails.npz and probe.json; repeat it to pool several")
    ap.add_argument("--frames", default=None)
    ap.add_argument("--rails", default=None)
    ap.add_argument("--out", default=None, help="write the report here (default: stdout)")
    ap.add_argument("--method", default="higher", help="numpy percentile method")
    ap.add_argument("--t-max-cycles", type=int, default=80_000)
    ap.add_argument("--ii-cycles", type=float, default=None, help="measured initiation interval (cycles)")
    ap.add_argument("--probe", default=None, help="probe.json of the run: latencies as the PL has counted them")
    ap.add_argument("--mhz", type=float, default=200.0, help="clock of the PL")
    ap.add_argument("--against", default=None, help="report.json of a design measured on the same rails")
    a = ap.parse_args(argv)
    if a.run and (a.frames or a.rails or a.probe) or not a.run and not (a.frames and a.rails):
        ap.error("give --run, once or more often, or --frames and --rails")
    files = [(r / "frames.npz", r / "rails.npz", r / "probe.json" if (r / "probe.json").is_file() else None) for r in a.run] or [(a.frames, a.rails, a.probe)]
    runs = []
    for f, r, q in files:
        with np.load(f) as fr, np.load(r) as ra:
            runs.append(({k: fr[k] for k in fr.files}, {k: ra[k] for k in ra.files}, json.loads(Path(q).read_text(encoding="utf-8")) if q else None))
    try:
        frames, rails, probe = combine(runs)
        rep = reduce_run(frames, rails, method=a.method, t_max_cycles=a.t_max_cycles, ii_cycles=a.ii_cycles, f_hz=a.mhz * 1e6, probe=probe)
        if a.against:
            rep["against"] = against(rep, json.loads(Path(a.against).read_text(encoding="utf-8")))
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    text = json.dumps(rep, indent=1, sort_keys=True)
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
