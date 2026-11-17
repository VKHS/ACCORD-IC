"""Closed forms of paper Sec. 5 (Lemmas 2-3, Propositions 1, Corollary 1).

All functions take an Anchor (default: the paper's (b_p, b_r) = (6, 10), d_s = 16). Widths and
gaps are in score units after the contract's RNE shift ``sigma``; sigma = 0 reproduces the
paper's "before rounding" case (u = 0).
"""
from __future__ import annotations

import math

from .config import ANCHOR, Anchor


def e_t(t: int, a: Anchor = ANCHOR) -> int:
    """Residual interval width after t planes, 2**(db - t) - 1."""
    return (1 << (a.DB - t)) - 1


def gamma(t: int, a: Anchor = ANCHOR) -> int:
    """Gamma_t = 2 d_s xbar e_t, the width budget of Eq. (5) before rounding (Lemma 2 ii)."""
    return 2 * a.DS * a.XBAR * e_t(t, a)


def gamma_bar(t: int, a: Anchor = ANCHOR, sigma: int = 0) -> int:
    """Width bound of a rounded interval: floor(Gamma_t / 2**sigma) + 1 for sigma > 0
    (two roundings of at most 1/2, i.e. 2u = 1), Gamma_t itself for sigma = 0."""
    g = gamma(t, a)
    return g if sigma == 0 else (g >> sigma) + 1


def gamma_ratio(t: int, a: Anchor = ANCHOR) -> float:
    """Gamma_t / (2 d_s xbar^2) = e_t / xbar: 2.93, 1.37, 0.59, 0.20 % for t = 0..3."""
    return e_t(t, a) / a.XBAR


def term_budget(a: Anchor = ANCHOR) -> dict:
    """Lemma 2 (i): worst-case shares of the three terms of Eq. (4) (94.4 / 5.5 / 0.08 %)."""
    f = a.XBAR + (1 << a.DB) - 1
    q6max = a.XBAR >> a.DB
    return {"q6q6": (a.XBAR / f) ** 2,
            "cross": (1 << a.DB) * 2 * q6max * ((1 << a.DB) - 1) / f ** 2,
            "rr": ((1 << a.DB) - 1) ** 2 / f ** 2}


def t_cert(delta: int, a: Anchor = ANCHOR, sigma: int = 0) -> int:
    """Certifiable depth: least t with 2 * Gamma_bar_t < delta (Lemma 3 ii); db for delta <= 4u
    including ties. For sigma = 0 this equals Eq. (8)."""
    if delta <= 0:
        return a.DB
    for t in range(a.DB + 1):
        if 2 * gamma_bar(t, a, sigma) < delta:
            return t
    return a.DB


def t_cert_eq8(delta: float, a: Anchor = ANCHOR, u: float = 0.0) -> int:
    """Eq. (8) in closed form: (db + 1 - ceil(log2(1 + (delta - 4u) / (4 d_s xbar))))^+ for
    delta > 4u, and db otherwise."""
    if delta <= 4 * u:
        return a.DB
    x = math.log2(1 + (delta - 4 * u) / (4 * a.DS * a.XBAR))
    return max(0, a.DB + 1 - math.ceil(x))


def prop1_tail(t: int, eta: float, f: float, u: float, a: Anchor = ANCHOR) -> float:
    """Proposition 1, Eq. (9): bound on Pr(T_cert > t)."""
    A = 2 * f * gamma(0, a)
    return eta + 4 * f * u + A * (((1 << (a.DB - t)) - 1) / ((1 << a.DB) - 1))


def prop1_expected(eta: float, f: float, u: float, a: Anchor = ANCHOR) -> float:
    """Proposition 1: bound on E[T_cert] (4(eta + 4fu) + 1.73 A for db = 4)."""
    A = 2 * f * gamma(0, a)
    db = a.DB
    return db * (eta + 4 * f * u) + A * ((1 << (db + 1)) - db - 2) / ((1 << db) - 1)


def nu(t: int, a: Anchor = ANCHOR) -> int:
    """Bit-products in L-shaped band t of the b_r x b_r array: 2 b_p + 2t - 1 (Corollary 1)."""
    return 2 * a.BP + 2 * t - 1


def phi_from_tail(pr_ge: list[float], a: Anchor = ANCHOR) -> float:
    """Corollary 1 (i), first inequality: expected fraction of full-reference bit-products
    given pr_ge[t-1] = Pr(T_stop >= t) for t = 1..db."""
    num = a.BP ** 2 + sum(nu(t, a) * p for t, p in enumerate(pr_ge, start=1))
    return num / a.BR ** 2


def phi_p0_bound(p0: float, a: Anchor = ANCHOR) -> float:
    """Corollary 1 (i), second inequality: p0 + (1 - p0) b_p^2 / b_r^2."""
    return p0 + (1 - p0) * a.BP ** 2 / a.BR ** 2


def phi_cert_bound(eta: float, f: float, u: float, a: Anchor = ANCHOR) -> float:
    """Corollary 1 (ii), Eq. (11): 0.36 + 0.64 (eta + 4fu) + 0.247 A for (6, 10)."""
    th2 = (a.BP / a.BR) ** 2
    A = 2 * f * gamma(0, a)
    s = sum(nu(t, a) * ((1 << (a.DB - t + 1)) - 1) / ((1 << a.DB) - 1)
            for t in range(1, a.DB + 1))
    return th2 + (1 - th2) * (eta + 4 * f * u) + A * s / a.BR ** 2


def floor_drop_per_bit(a: Anchor = ANCHOR) -> float:
    """Each bit removed from the proposal lowers the arithmetic floor by (2 b_p - 1)/b_r^2."""
    return (2 * a.BP - 1) / a.BR ** 2


def stop_depth_moments(p_q6: float, p_q7: float, p_q89: float, p_q10: float):
    """Bounds on E[T_stop] and its standard deviation when the q8-q9 bin is merged: returns
    ((E_lo, E_hi), (sd_lo, sd_hi)) with the merged mass placed all at depth 2, resp. 3."""
    out = []
    for t2 in (2, 3):
        pt = {0: p_q6, 1: p_q7, t2: p_q89, 4: p_q10}
        m1 = sum(t * p for t, p in pt.items())
        m2 = sum(t * t * p for t, p in pt.items())
        out.append((m1, math.sqrt(m2 - m1 ** 2)))
    return (out[0][0], out[1][0]), (out[0][1], out[1][1])
