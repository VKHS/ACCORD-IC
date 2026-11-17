"""Bit-plane interval certification (paper Sec. 4-5, Eqs. 4-7, Algorithm 1, Lemma 1).

For one destination i with query word q and candidate words K (rows k_j), the q10 reference is

    s_j = RNE_sigma( q . k_j + b_j )                                   (Eq. 1, contract)

A word x = 2**db * x6 + r (r in [0, 2**db)) is disclosed MSB first; after t residual planes it
lies in [lo, lo + 2**(db - t) - 1]. Interval products over the d_s coordinates give
[L_j, U_j] containing s_j (Eq. 5; RNE is monotone, so mapping the endpoints is exact). A proposed
set P closes when min_P L > max_{not P} U (Eq. 6) or, at full disclosure, by the fixed tie order.

Disclosure is expressed with masks (bit db-1 is the MSB residual plane) so that any subset of
planes yields a sound interval; the scheduler reveals MSB-first prefixes. bounds() and scores()
broadcast over leading batch dimensions so the soundness tests can run many instances at once;
ca_arcs() works on one destination.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from .arith import rne_shift
from .witness import Witness, make_witness


# ----------------------------------------------------------------------------- intervals
def prefix_mask(t, db: int):
    """Mask of the top t residual planes: ((1 << t) - 1) << (db - t)."""
    t = np.asarray(t, dtype=np.int64)
    m = ((np.int64(1) << t) - 1) << (db - t)
    return int(m) if m.ndim == 0 else m


def prefix_depth(mask: int, db: int) -> int:
    """Depth t if ``mask`` is the MSB-first prefix of t planes, else -1."""
    for t in range(db + 1):
        if int(prefix_mask(t, db)) == int(mask):
            return t
    return -1


def lo_hi_mask(x, mask, db: int):
    """Interval of the word x when only the residual planes in ``mask`` are known.

    lo = 2**db * x6 + (r & mask); hi = lo + (planes not in mask). Only the masked bits of x
    influence the result.
    """
    x = np.asarray(x, dtype=np.int64)
    m = np.asarray(mask, dtype=np.int64)
    full = (1 << db) - 1
    r = x & full
    lo = (x - r) + (r & m)
    hi = lo + (full & ~m)
    return lo, hi


def lo_hi(x, t, db: int):
    """Interval of x after t MSB-first residual planes: [lo, lo + 2**(db - t) - 1]."""
    return lo_hi_mask(x, prefix_mask(t, db), db)


def scores(q, K, bias, sigma: int = 0):
    """Reference scores s_j = RNE_sigma(q . k_j + b_j) (integer)."""
    acc = (np.asarray(q, dtype=np.int64)[..., None, :] * np.asarray(K, dtype=np.int64)).sum(-1)
    return rne_shift(acc + np.asarray(bias, dtype=np.int64), sigma)


def bounds_mask(q, K, bias, qmask, cmask, db: int, sigma: int = 0):
    """[L_j, U_j] of Eq. (5) with query planes ``qmask`` and per-candidate planes ``cmask[j]``."""
    qlo, qhi = lo_hi_mask(q, np.asarray(qmask, dtype=np.int64)[..., None], db)
    klo, khi = lo_hi_mask(K, np.asarray(cmask, dtype=np.int64)[..., None], db)
    qlo, qhi = qlo[..., None, :], qhi[..., None, :]
    p1, p2, p3, p4 = qlo * klo, qlo * khi, qhi * klo, qhi * khi
    bias = np.asarray(bias, dtype=np.int64)
    L = np.minimum(np.minimum(p1, p2), np.minimum(p3, p4)).sum(-1) + bias
    U = np.maximum(np.maximum(p1, p2), np.maximum(p3, p4)).sum(-1) + bias
    return rne_shift(L, sigma), rne_shift(U, sigma)


def bounds(q, K, bias, tq, tc, db: int, sigma: int = 0):
    """Eq. (5) after tq query planes and tc[j] planes of candidate j (MSB-first prefixes)."""
    return bounds_mask(q, K, bias, prefix_mask(tq, db), prefix_mask(tc, db), db, sigma)


def q6_scores(q, K, bias, db: int, sigma: int = 0):
    """Proposal scores from the q6 codes only: RNE_sigma(2**(2 db) q6 . k6 + b)."""
    q6 = np.asarray(q, dtype=np.int64) >> db
    k6 = np.asarray(K, dtype=np.int64) >> db
    acc = (q6[..., None, :] * k6).sum(-1) << (2 * db)
    return rne_shift(acc + np.asarray(bias, dtype=np.int64), sigma)


# -------------------------------------------------------------------- reference identity
def reference_order(s, tie) -> list[int]:
    """Candidate slots sorted by the contract order: score descending, then tie rank ascending."""
    return sorted(range(len(s)), key=lambda c: (-int(s[c]), int(tie[c])))


def reference_topr(s, tie, R: int) -> tuple[int, ...]:
    return tuple(reference_order(s, tie)[:R])


def boundary_gap(s, tie, R: int) -> int:
    """Delta = s_(R) - s_(R+1) >= 0 (0 for ties across the boundary)."""
    order = reference_order(s, tie)
    return int(s[order[R - 1]] - s[order[R]])


# ------------------------------------------------------------------- selection and closure
def _rank(key, tie, R: int) -> tuple[int, ...]:
    order = sorted(range(len(key)), key=lambda c: (-int(key[c]), int(tie[c])))
    return tuple(order[:R])


def select(L, U, R: int, tie) -> tuple[int, ...]:
    """Proposal re-selected from the current bounds: top-R by interval midpoint (L + U), ties by
    tie rank. Any set that closes must be this one (L_j > U_k implies mid_j > mid_k)."""
    return _rank(np.asarray(L) + np.asarray(U), tie, R)


def closes(L, U, tie, P) -> tuple[bool, bool]:
    """(closed, strict) for the proposed set P.

    strict: Eq. (6), min_P L > max_{not P} U. closed additionally accepts, pair by pair, exact
    equality of two fully disclosed scores when the tie order ranks the member first (the 'ties'
    branch of Algorithm 1, which applies at full disclosure only).
    """
    L = np.asarray(L); U = np.asarray(U); tie = np.asarray(tie)
    P = list(P)
    out = np.ones(len(L), dtype=bool)
    out[P] = False
    if not P or not out.any():
        return True, True
    Lp, Up = L[P][:, None], U[P][:, None]
    Lo, Uo = L[out][None, :], U[out][None, :]
    strict_pair = Lp > Uo
    tie_pair = (Lp == Uo) & (Lp == Up) & (Lo == Uo) & (tie[P][:, None] < tie[out][None, :])
    return bool(np.all(strict_pair | tie_pair)), bool(np.all(strict_pair))


def pruned_mask(L, U, P) -> np.ndarray:
    """Eq. (7) for singleton groups: non-members whose upper bound is strictly below the lowest
    member lower bound (equality never prunes)."""
    L = np.asarray(L); U = np.asarray(U)
    inP = np.zeros(len(L), dtype=bool)
    inP[list(P)] = True
    return (~inP) & (U < L[inP].min())


def _gains(L, U, P, tc, db: int) -> np.ndarray:
    """Gap gain of revealing the next plane of each candidate (0 when nothing is gained).

    A member is ambiguous while L_j <= max_{not P} U, a non-member while U_k >= min_P L (it is
    pruned under Eq. 7 otherwise). The gain is the overlap with the opposite side, plus one.
    """
    inP = np.zeros(len(L), dtype=bool)
    inP[list(P)] = True
    min_lp = L[inP].min()
    max_uo = U[~inP].max()
    g = np.zeros(len(L), dtype=np.int64)
    m = inP & (L <= max_uo)
    g[m] = max_uo - L[m] + 1
    n = (~inP) & (U >= min_lp)
    g[n] = U[n] - min_lp + 1
    g[np.asarray(tc) >= db] = 0
    return g


def _pick_gap(g, cost) -> int:
    """Candidate of highest gap gain per cost (exact comparison, first slot on ties)."""
    best = -1
    for c in range(len(g)):
        if g[c] <= 0:
            continue
        if best < 0 or int(g[c]) * int(cost[best]) > int(g[best]) * int(cost[c]):
            best = c
    return best


def _next_requests(L, U, P, tc, db, scheduler, plane_cost) -> list[int]:
    g = _gains(L, U, P, tc, db)
    if g.max() <= 0:
        return []
    if scheduler == "gap":                      # Alg. 1: highest gap gain per cost
        cost = [max(1, int(plane_cost(c, int(tc[c]) + 1))) for c in range(len(g))]
        return [_pick_gap(g, cost)]
    if scheduler == "level":                    # Sec. 5: one plane for every ambiguous candidate
        amb = [c for c in range(len(g)) if g[c] > 0]
        tmin = min(int(tc[c]) for c in amb)
        return [c for c in amb if int(tc[c]) == tmin]
    raise ValueError(f"unknown scheduler {scheduler!r}")


# --------------------------------------------------------------------------------- CA-ARCS
@dataclass
class DestProblem:
    """Canonical evidence of one destination."""
    q: np.ndarray       # (DS,) query word
    K: np.ndarray       # (NC, DS) candidate words
    bias: np.ndarray    # (NC,) accumulator-domain bias
    tie: np.ndarray     # (NC,) tie ranks of the candidates


@dataclass
class ArcsResult:
    members: tuple[int, ...]   # candidate slots of the claimed set, in proposal order
    r_claim: int               # 0 (refused), R (full degree) or 1 after a 2 -> 1 rescue
    tq: int                    # query planes disclosed; this is the stopping depth T_stop
    tc: np.ndarray             # per-candidate planes disclosed (depths)
    tie_claim: bool            # closure needed the tie order
    rescue: bool
    W: int                     # (candidate, plane) transactions: the demand-ledger count W_i
    WQ: int                    # query-plane transactions (first reveal of each query plane)
    steps: int

    @property
    def t_stop(self) -> int:
        return self.tq

    @property
    def closed_at_q6(self) -> bool:
        return self.r_claim > 0 and not self.rescue and self.tq == 0


def ca_arcs(p: DestProblem, R: int, *, db: int, sigma: int = 0, slack: int = -1,
            scheduler: str = "gap", rescue_ok: bool = False, proposal: str = "q6",
            plane_cost: Callable[[int, int], int] | None = None) -> ArcsResult:
    """Algorithm 1 for one destination.

    Planes are revealed one transaction at a time (scheduler 'gap') or level by level ('level').
    Revealing plane t+1 of a candidate also reveals that plane of the query if it is not yet
    revealed, so the query depth is the deepest candidate depth. Soundness (Lemma 1) does not
    depend on the order. ``slack`` bounds candidate-plane transactions (-1: unlimited).
    ``rescue_ok`` says whether the frame-level omission predicate (Eq. 13) currently admits a
    2 -> 1 rescue. Closure is always tested on the top-R set by interval midpoint, the only set
    that can close (L_j > U_k implies mid_j > mid_k). ``proposal`` chooses what the first plane
    requests are measured against: 'q6' (the NRE's q6-ranked proposal, before anything is
    revealed) or 'mid' (the midpoint set at every depth).
    """
    plane_cost = plane_cost or (lambda c, t: 1)
    nc = len(p.tie)
    tc = np.zeros(nc, dtype=np.int64)
    tq = W = WQ = steps = 0
    while True:
        L, U = bounds(p.q, p.K, p.bias, tq, tc, db, sigma)
        Pm = select(L, U, R, p.tie)                  # the only set that can close
        ok, _ = closes(L, U, p.tie, Pm)
        if ok or (slack >= 0 and W >= slack):
            break
        # before anything is revealed, plane requests follow the NRE's q6 proposal
        P = _rank(q6_scores(p.q, p.K, p.bias, db, sigma), p.tie, R) \
            if (proposal == "q6" and W == 0) else Pm
        req = _next_requests(L, U, P, tc, db, scheduler, plane_cost)
        if not req:
            break
        for c in req:
            if slack >= 0 and W >= slack:
                break
            tc[c] += 1
            W += 1
            if tq < tc[c]:
                tq += 1
                WQ += 1
        steps += 1
    L, U = bounds(p.q, p.K, p.bias, tq, tc, db, sigma)
    P = select(L, U, R, p.tie)
    ok, strict = closes(L, U, p.tie, P)
    if ok:
        return ArcsResult(P, R, tq, tc, not strict, False, W, WQ, steps)
    if R == 2 and rescue_ok:
        P1 = select(L, U, 1, p.tie)
        ok1, strict1 = closes(L, U, p.tie, P1)
        if ok1:
            return ArcsResult(P1, 1, tq, tc, not strict1, True, W, WQ, steps)
    return ArcsResult((), 0, tq, tc, False, False, W, WQ, steps)


def to_witness(frame: int, epoch: int, dest: int, r_req: int, res: ArcsResult, db: int,
               rmax: int = 2) -> Witness:
    """Package a CA-ARCS outcome as the witness handed to the checker."""
    return make_witness(frame, epoch, dest, r_req, r_claim=res.r_claim, members=res.members,
                        qmask=prefix_mask(res.tq, db),
                        cmask=[int(prefix_mask(int(t), db)) for t in res.tc],
                        tie_claim=res.tie_claim, rescue=res.rescue, rmax=rmax)
