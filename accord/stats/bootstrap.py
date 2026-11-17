"""Burst-stratified bootstrap for the physical intervals (paper Sec. 7, Table 6).

Frames are recorded in bursts on a board at a temperature stratum. A replicate resamples whole
bursts with replacement inside each stratum, keeping the frames of a burst together, then
evaluates the statistic on the pooled frames. The paper does not state the number of replicates
or the interval rule, so they are parameters here (percentile interval, 10_000 replicates by
default); that choice is recorded in docs/ASSUMPTIONS.md.
"""
from __future__ import annotations

from typing import Callable

import numpy as np


def burst_stratified_bootstrap(values: np.ndarray, burst: np.ndarray, stratum: np.ndarray,
                               stat: Callable[[np.ndarray], float], *, n_boot: int = 10_000,
                               level: float = 0.95, seed: int = 0) -> tuple[float, float, float]:
    """(point estimate, lower, upper) of ``stat`` over per-frame ``values``.

    ``values`` may be 1-D (one measurement per frame) or 2-D (one row per frame, e.g. energy and
    latency columns, in which case ``stat`` receives the 2-D array).
    """
    values = np.asarray(values)
    burst = np.asarray(burst); stratum = np.asarray(stratum)
    if not (len(values) == len(burst) == len(stratum)):
        raise ValueError("values, burst and stratum must have one entry per frame")
    rng = np.random.default_rng(seed)
    groups: list[list[np.ndarray]] = []
    for s in np.unique(stratum):
        idx = np.flatnonzero(stratum == s)
        bursts = np.unique(burst[idx])
        groups.append([values[idx[burst[idx] == b]] for b in bursts])
    point = float(stat(values))
    reps = np.empty(n_boot)
    for r in range(n_boot):
        parts = []
        for g in groups:
            pick = rng.integers(0, len(g), len(g))
            parts.extend(g[k] for k in pick)
        reps[r] = stat(np.concatenate(parts))
    lo, hi = np.quantile(reps, [(1 - level) / 2, (1 + level) / 2])
    return point, float(lo), float(hi)
