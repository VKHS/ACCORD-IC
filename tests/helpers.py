"""Shared builders for the checker, gate and pipeline tests."""
import numpy as np

from accord import certify
from accord.contract import Contract
from accord.evidence import make_evidence


def make_ev(c: Contract, rng, regime: str = "wide", frame: int = 0, epoch: int = 0):
    a = c.a
    lo, hi = -a.XBAR, a.XBAR - 1
    if regime == "wide":
        q = rng.integers(lo, hi + 1, (a.N, a.DS))
        k = rng.integers(lo, hi + 1, (a.N, a.DS))
    elif regime == "narrow":
        q = np.clip(rng.normal(0, 64, (a.N, a.DS)).round(), lo, hi).astype(np.int64)
        k = np.clip(rng.normal(0, 64, (a.N, a.DS)).round(), lo, hi).astype(np.int64)
    else:  # "neartie": near-identical keys, several exact duplicates (zero gaps)
        q = rng.integers(lo, hi + 1, (a.N, a.DS))
        base = rng.integers(lo + 8, hi - 8, (1, a.DS))
        k = np.clip(base + rng.integers(-3, 4, (a.N, a.DS)), lo, hi)
        dup = rng.random(a.N) < 0.3
        k = np.where(dup[:, None], k[:1], k)
    P = rng.integers(-128, 128, (a.N, a.DC))
    return make_evidence(c, q, k, P, frame, epoch)


def request_everything(c: Contract, degrees=(1, 2)):
    """Make every non-exiting frame request a nonzero degree at every destination."""
    rng = np.random.default_rng(99)
    c.lut[:] = rng.choice(list(degrees), size=c.lut.shape)
    c.theta_exit = 10**12
    return c


def reference_members(c: Contract, ev, i: int, r: int) -> tuple[int, ...]:
    """Reference Top-r source ids of destination i, straight from the q10 scores."""
    cand = c.cand(i)
    s = certify.scores(ev.q[i], ev.k[cand], c.bias[i, cand], c.sigma)
    ref = certify.reference_topr(s, c.tie_rank[cand], r)
    return tuple(int(cand[k]) for k in ref)


def honest_witness(c: Contract, ev, i: int, R: int, **kw):
    cand = c.cand(i)
    p = certify.DestProblem(ev.q[i], ev.k[cand], c.bias[i, cand], c.tie_rank[cand])
    res = certify.ca_arcs(p, R, db=c.a.DB, sigma=c.sigma, **kw)
    return res, certify.to_witness(ev.frame, ev.epoch, i, R, res, c.a.DB, c.a.RMAX)


def complete(x, mask, rng, db: int):
    """Randomize the residual bits of x that ``mask`` does not disclose."""
    x = np.asarray(x, dtype=np.int64)
    full = (1 << db) - 1
    r = x & full
    rnd = rng.integers(0, full + 1, x.shape)
    return (x - r) + (r & mask) + (rnd & ~mask & full)
