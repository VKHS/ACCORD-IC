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
    """Requested degree vector R (N,) in {0, 1, 2}: R_i = L(a, b*, gamma_i, pi_i, tau_i) from the winner, the
    rival and the destination's candidate group, packet class and service class; all zeros for an exiting
    frame."""
    if exit_test(c, zB):
        return np.zeros(c.a.N, dtype=np.int64)
    a, b, _ = winner_rival(zB)
    return np.array([int(c.lut[(a, b, *c.classes(i))]) for i in range(c.a.N)], dtype=np.int64)


def fit_degree_lut(ncls: int, class_shape, winner, rival, classes, gain1, gain2,
                   *, min_gain1: float = 0.02, min_gain2: float = 0.02, prior: float = 1.0):
    """Fit the request rule from calibration samples.

    class_shape: (NGAMMA, NPI, NTAU). winner, rival: integer arrays, one entry per calibration destination;
    classes: three integer arrays (gamma, pi, tau) of the same length.
    gain1, gain2: change in correctness (+1 / 0 / -1) when the frame is served at degree 1 / 2
    instead of degree 0. A cell gets degree 2 if its smoothed mean gain at degree 2 exceeds
    ``min_gain2`` and is at least that of degree 1, degree 1 if its smoothed mean gain exceeds
    ``min_gain1``, and degree 0 otherwise. Laplace-style smoothing ``prior`` pulls empty cells
    to degree 0.
    """
    shape = (ncls, ncls, *(int(x) for x in class_shape))
    idx = (np.asarray(winner), np.asarray(rival), *(np.asarray(k) for k in classes))
    g1 = np.asarray(gain1, dtype=float); g2 = np.asarray(gain2, dtype=float)
    n = np.zeros(shape); s1 = np.zeros_like(n); s2 = np.zeros_like(n)
    np.add.at(n, idx, 1.0)
    np.add.at(s1, idx, g1)
    np.add.at(s2, idx, g2)
    m1 = s1 / (n + prior)
    m2 = s2 / (n + prior)
    lut = np.zeros(shape, dtype=np.int64)
    lut[m1 > min_gain1] = 1
    lut[(m2 > min_gain2) & (m2 >= m1)] = 2
    return lut


def fit_degree_lut_to_budget(ncls: int, class_shape, winner, rival, classes, gain1, gain2, counts, *, shares, prior: float = 1.0):
    """The request rule for a given amount of relation work: ``shares`` = (r1, r2) are the parts of the destinations of
    admitted frames that may be asked for at degree 1 and at degree 2 (the paper reports 0.17 and 0.05).

    The cells of the table are taken in the order of their smoothed mean gain, as long as it is positive, until the
    destinations that fall into them, of which ``counts`` (0 or 1 per sample) marks the ones of admitted frames, make up r1 + r2;
    of these the cells that gain most from a second neighbour get degree 2, up to r2."""
    shape = (ncls, ncls, *(int(x) for x in class_shape))
    idx = (np.asarray(winner), np.asarray(rival), *(np.asarray(k) for k in classes))
    n, s1, s2, live = (np.zeros(shape) for _ in range(4))
    np.add.at(n, idx, 1.0)
    np.add.at(s1, idx, np.asarray(gain1, dtype=float))
    np.add.at(s2, idx, np.asarray(gain2, dtype=float))
    np.add.at(live, idx, np.asarray(counts, dtype=float))
    m1, m2, total = s1 / (n + prior), s2 / (n + prior), max(live.sum(), 1.0)
    lut = np.zeros(shape, dtype=np.int64)
    best = np.maximum(m1, m2)
    taken = 0.0
    for cell in np.argsort(-best, axis=None, kind="stable"):
        if best.flat[cell] <= 0 or taken >= (shares[0] + shares[1]) * total:
            break
        lut.flat[cell] = 1
        taken += live.flat[cell]
    more = np.where(lut == 1, m2 - m1, -np.inf)
    taken = 0.0
    for cell in np.argsort(-more, axis=None, kind="stable"):
        if more.flat[cell] <= 0 or taken >= shares[1] * total:
            break
        lut.flat[cell] = 2
        taken += live.flat[cell]
    return lut
