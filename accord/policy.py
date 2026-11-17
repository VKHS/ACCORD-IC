"""Exit test and degree LUT (paper Sec. 3, "Requests and committed degrees").

A frame exits through the base engine when the winner-rival margin of its logits z_B closes
under the contract's exit test. Otherwise a frozen LUT issues R_i in {0, 1, 2} per destination
from the winner a, the rival b*, and the destination's class code. The paper does not give the
thresholds or the table contents, so both are contract inputs; ``fit_degree_lut`` is a simple
calibration rule offered as a starting point, not the paper's procedure.
"""
from __future__ import annotations

import numpy as np

from .contract import Contract


def winner_rival(zB) -> tuple[int, int, int]:
    """Winner a = argmax z_B, rival b* = argmax_{b != a} z_B, and the margin z_a - z_b*.
    Ties go to the smaller class index."""
    z = np.asarray(zB, dtype=np.int64)
    a = int(np.argmax(z))
    z2 = z.copy()
    z2[a] = np.iinfo(np.int64).min
    b = int(np.argmax(z2))
    return a, b, int(z[a] - z[b])


def exit_test(c: Contract, zB) -> bool:
    """True when the frame retires its base logits without any relation work."""
    return winner_rival(zB)[2] >= c.theta_exit


def requests(c: Contract, zB) -> np.ndarray:
    """Requested degree vector R (N,) in {0, 1, 2}; all zeros for an exiting frame."""
    if exit_test(c, zB):
        return np.zeros(c.a.N, dtype=np.int64)
    a, b, _ = winner_rival(zB)
    return np.array([int(c.lut[a, b, int(c.dest_group[i])]) for i in range(c.a.N)],
                    dtype=np.int64)


def fit_degree_lut(ncls: int, ngroups: int, winner, rival, group, gain1, gain2,
                   *, min_gain1: float = 0.02, min_gain2: float = 0.02, prior: float = 1.0):
    """Fit a degree LUT from calibration samples.

    winner, rival, group: integer arrays (one entry per calibration destination).
    gain1, gain2: change in correctness (+1 / 0 / -1) when the frame is served at degree 1 / 2
    instead of degree 0. A cell gets degree 2 if its smoothed mean gain at degree 2 exceeds
    ``min_gain2`` and is at least that of degree 1, degree 1 if its smoothed mean gain exceeds
    ``min_gain1``, and degree 0 otherwise. Laplace-style smoothing ``prior`` pulls empty cells
    to degree 0.
    """
    winner = np.asarray(winner); rival = np.asarray(rival); group = np.asarray(group)
    g1 = np.asarray(gain1, dtype=float); g2 = np.asarray(gain2, dtype=float)
    n = np.zeros((ncls, ncls, ngroups)); s1 = np.zeros_like(n); s2 = np.zeros_like(n)
    np.add.at(n, (winner, rival, group), 1.0)
    np.add.at(s1, (winner, rival, group), g1)
    np.add.at(s2, (winner, rival, group), g2)
    m1 = s1 / (n + prior)
    m2 = s2 / (n + prior)
    lut = np.zeros((ncls, ncls, ngroups), dtype=np.int64)
    lut[m1 > min_gain1] = 1
    lut[(m2 > min_gain2) & (m2 >= m1)] = 2
    return lut
