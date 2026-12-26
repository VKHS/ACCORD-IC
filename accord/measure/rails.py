"""Rail-energy and latency analysis of recorded board runs.

    E_frame = integral (P_boundary - P_idle) dt        over the frame's window, idle subtracted,
    EDP99   = mean(E_frame) * T99.

Power is measured externally: it is the sum over the matched, marked supply rails that an instrument outside the
chip has recorded for the run (accord/measure/external.py; the caller selects the rails). The paper does not state the
percentile interpolation for T99 / T999; ``method`` defaults to 'higher' (never optimistic) and is a parameter.
"""
from __future__ import annotations

import numpy as np


def energy_per_frame(t_s, p_w, windows, p_idle_w: float) -> np.ndarray:
    """Energy of each frame window in millijoules.

    t_s, p_w: sampled time (s) and boundary power (W) of the run. windows: (n, 2) array of
    (start, end) times. The integral is trapezoidal with the window edges interpolated, so
    windows between samples and windows that straddle samples both integrate correctly.
    """
    t = np.asarray(t_s, dtype=float); p = np.asarray(p_w, dtype=float) - p_idle_w
    out = np.empty(len(windows))
    for k, (a, b) in enumerate(np.asarray(windows, dtype=float)):
        if not (t[0] <= a < b <= t[-1]):
            raise ValueError(f"window {k} [{a}, {b}] outside the recorded trace")
        inside = slice(np.searchsorted(t, a, "right"), np.searchsorted(t, b, "left"))
        tt = np.concatenate([[a], t[inside], [b]])
        pp = np.concatenate([[np.interp(a, t, p)], p[inside], [np.interp(b, t, p)]])
        out[k] = np.trapezoid(pp, tt) * 1e3
    return out


def latency_percentiles(latency_ms, qs=(99.0, 99.9), method: str = "higher") -> dict:
    lat = np.asarray(latency_ms, dtype=float)
    return {q: float(np.percentile(lat, q, method=method)) for q in qs}


def percentiles_of_histogram(counts, bin_cycles: int, longest: int, qs=(99.0, 99.9), method: str = "higher") -> dict:
    """Percentiles in cycles from the histogram the probe of the PL keeps of the time every frame spent in the system.
    Inside a bin nothing is known, so the answer is the upper edge of the bin the percentile falls into, or the slowest
    frame if that is less: never optimistic."""
    counts = np.asarray(counts, dtype=np.int64)
    if counts.sum() == 0:
        raise ValueError("the histogram is empty")
    bins = np.repeat(np.arange(len(counts)), counts)                                    # the bin of every frame
    return {q: float(min((np.ceil(np.percentile(bins, q, method=method)) + 1) * bin_cycles, longest)) for q in qs}


def initiation_interval_kfps(ii_cycles: float, f_hz: float = 200e6) -> float:
    """Throughput in kframe/s for an initiation interval given in cycles."""
    return f_hz / ii_cycles / 1e3


def counter_validation(rail_mj, counter_mj) -> dict:
    """Least-squares slope, MAPE (%) and R^2 of counter-derived against rail-integrated energy."""
    x = np.asarray(counter_mj, dtype=float); y = np.asarray(rail_mj, dtype=float)
    slope, intercept = np.polyfit(x, y, 1)
    pred = slope * x + intercept
    ss_res = float(((y - pred) ** 2).sum()); ss_tot = float(((y - y.mean()) ** 2).sum())
    return {"slope": float(slope), "intercept": float(intercept),
            "mape_pct": float(100 * np.mean(np.abs((x - y) / y))),
            "r2": 1.0 - ss_res / ss_tot}


def retirement_report(t_issue_cycles, t_retire_cycles, retired_count, t_max_cycles: int = 80_000) -> dict:
    """Bounded-retirement check on recorded frames (Theorem 2 on the board): every frame retired
    exactly once and no later than T_max after issue."""
    issue = np.asarray(t_issue_cycles); ret = np.asarray(t_retire_cycles)
    cnt = np.asarray(retired_count)
    lat = ret - issue
    return {"frames": int(len(issue)), "exactly_once": bool(np.all(cnt == 1)),
            "max_latency_cycles": int(lat.max()), "within_t_max": bool(np.all(lat <= t_max_cycles)),
            "violations": int(((lat > t_max_cycles) | (cnt != 1)).sum())}
