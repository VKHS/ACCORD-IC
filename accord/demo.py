"""Constructed examples used by the figures and the documentation.

The paper's Fig. 2(b, c) shows a "constructed" destination: seed-drawn q10 operands, exact
bounds of Eqs. (4)-(6), bias 0, unrounded, that is open after q6 and closed after one uniformly
disclosed plane, while Eq. (8) needs three. The paper does not publish that seed, so this module
searches for the lowest seed of its own generator with the same properties. The numbers it
returns are this repository's example, not the paper's.
"""
from __future__ import annotations

import numpy as np

from . import certify, theory
from .config import ANCHOR, Anchor


def constructed_example(R: int = 2, a: Anchor = ANCHOR, t_cert_target: int = 3, sigma_op: float = 160.0,
                        max_seed: int = 200_000) -> dict:
    """Lowest seed whose synthetic destination is open after q6, closed (Eq. 6) after one uniformly
    disclosed plane with Lemma 3(i) holding there, and whose Eq. (8) depth equals ``t_cert_target``.

    Returns seed, R, s (reference scores), order (candidates by reference score), delta, wsum
    (w_+ + w_- per uniform depth), LU (per-depth (L, U)), open_by0 (max U of the rest minus min L of
    the members after q6) and margin1 (min L of the members minus max U of the rest after +1).
    """
    tie = np.arange(a.NCAND)
    bias = np.zeros(a.NCAND, dtype=np.int64)
    for seed in range(max_seed):
        rng = np.random.default_rng(seed)
        q = np.clip(np.rint(rng.normal(0, sigma_op, a.DS)), -a.XBAR, a.XBAR - 1).astype(np.int64)
        K = np.clip(np.rint(rng.normal(0, sigma_op, (a.NCAND, a.DS))), -a.XBAR, a.XBAR - 1).astype(np.int64)
        s = certify.scores(q, K, bias)
        order = list(certify.reference_order(s, tie))
        P, rest = order[:R], order[R:]
        delta = int(s[order[R - 1]] - s[order[R]])
        if theory.t_cert_eq8(delta, a) != t_cert_target:
            continue
        LU, wsum, closed = [], [], []
        for t in range(a.DB + 1):
            L, U = certify.bounds(q, K, bias, t, np.full(a.NCAND, t), a.DB)
            LU.append((L, U))
            w = U - L
            wsum.append(int(w[P].max() + w[rest].max()))
            closed.append(certify.closes(L, U, tie, P)[0])
        if closed[0] or not closed[1] or not wsum[1] < delta:
            continue
        return dict(seed=seed, R=R, s=s, order=order, delta=delta, wsum=wsum, LU=LU,
                    open_by0=int(LU[0][1][rest].max() - LU[0][0][P].min()),
                    margin1=int(LU[1][0][P].min() - LU[1][1][rest].max()))
    raise RuntimeError("no constructed example found")


def reach(shares) -> dict:
    """Pr(T_stop >= t), t = 1..4, from the shares (percent) of the q6 / q7 / q8-q9 / q10 stop bins.

    Only the q8-q9 bin is merged, so t = 3 is known as the interval [q10 share, q8-q9 + q10]."""
    _, q7, q89, q10 = (x / 100 for x in shares)
    return dict(ge1=round(q7 + q89 + q10, 4), ge2=round(q89 + q10, 4),
                ge3=(round(q10, 4), round(q89 + q10, 4)), ge4=round(q10, 4))
