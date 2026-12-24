"""Calibration of the policy tables from a held-out split (NumPy only).

The paper does not say how the exit threshold, the degree LUT and the output range are chosen; the
rules below are simple starting points (docs/ASSUMPTIONS.md). They run on frames of a calibration
split, given as lattices ``H`` (n, N, D), base logits ``zB`` (n, ncls) and labels ``y`` (n,). Every
number in the returned report is computed on that split; none of it is a test-set result.
"""
from __future__ import annotations

import numpy as np

from .. import certify, graph_int, policy
from ..contract import Contract
from ..evidence import Evidence, trunk
from .qparams import contract_from_qparams


def reference_members(c: Contract, ev: Evidence, i: int, r: int) -> tuple[int, ...]:
    """Token ids of destination i's reference Top-r set (the identity the certificate preserves)."""
    cand = c.cand(i)
    s = certify.scores(ev.q[i], ev.k[cand], c.bias[i, cand], c.sigma)
    order = certify.reference_order(s, c.tie_rank[cand])
    return tuple(int(cand[j]) for j in order[:r])


def final_logits(c: Contract, ev: Evidence, zB) -> tuple[np.ndarray, np.ndarray, bool]:
    """(z, dz, committed) of a frame whose requested reference sets are all granted: the visible result
    of the protocol when certification succeeds everywhere (unlimited disclosure, no fault)."""
    zB = np.asarray(zB, dtype=np.int64)
    R = policy.requests(c, zB)
    if not R.any():
        return zB.copy(), np.zeros(c.ncls, dtype=np.int64), False
    committed = {i: reference_members(c, ev, i, int(R[i])) for i in range(c.a.N) if R[i] > 0}
    dz = graph_int.correction(c, graph_int.messages(c, committed, ev.P))
    ok = graph_int.range_ok(c, dz)
    return (zB + dz if ok else zB.copy()), dz, ok


def true_margin(z, label: int) -> int:
    """How far the logit of the right class lies above the largest other one."""
    rest = np.delete(np.asarray(z), int(label))
    return int(z[int(label)]) - int(rest.max())


def lut_gains(c: Contract, H, zB, y, gain: str = "correct") -> dict:
    """Per (frame, destination): winner, rival, the three class codes and what it gains when only that destination is served
    at degree 1 or 2: the change in correctness (``correct``), or the change in the margin of the right class
    (``margin``), which says something for every frame and suits small calibration sets. An attribution heuristic that
    ignores interactions between destinations."""
    rows = []
    for h, z, label in zip(H, zB, y):
        ev = trunk(c, h)
        a_cls, b_cls, _ = policy.winner_rival(z)
        base_ok = int(int(np.argmax(z)) == int(label))
        for i in range(c.a.N):
            g = []
            for r in (1, 2):
                M = np.zeros((c.a.N, c.a.DM), dtype=np.int64)
                M[i] = graph_int.dest_message(c, i, reference_members(c, ev, i, r), ev.P)
                dz = graph_int.correction(c, M)
                g.append(int(int(np.argmax(np.asarray(z) + dz)) == int(label)) - base_ok if gain == "correct"
                         else true_margin(np.asarray(z) + dz, label) - true_margin(z, label))
            rows.append((a_cls, b_cls, *c.classes(i), g[0], g[1]))
    a = np.array(rows, dtype=np.int64)
    return dict(winner=a[:, 0], rival=a[:, 1], gamma=a[:, 2], pi=a[:, 3], tau=a[:, 4], gain1=a[:, 5], gain2=a[:, 6])


def fit_exit_threshold(margins, correct, target_precision: float = 0.99) -> int:
    """Smallest threshold theta such that the frames with margin >= theta that the base engine got right
    make up at least ``target_precision`` of them (and the exit set is as large as possible).
    Returns max(margin) + 1 when no exit set reaches the target."""
    m = np.asarray(margins, dtype=np.int64)
    ok = np.asarray(correct, dtype=float)
    order = np.argsort(-m, kind="stable")
    ms, hits = m[order], np.cumsum(ok[order])
    k = np.arange(1, len(ms) + 1)
    end_of_tie = np.r_[ms[1:] != ms[:-1], True]          # an exit set contains whole ties
    good = end_of_tie & (hits / k >= target_precision)
    if not good.any():
        return int(ms[0]) + 1
    return int(ms[np.nonzero(good)[0].max()])


def fit_out_range(dz_abs_max, quantile: float = 1.0) -> int:
    """RangeOK bound: the ``quantile`` of the per-frame max |dz_G| (at least 1)."""
    v = np.asarray(dz_abs_max, dtype=np.int64)
    return max(1, int(np.quantile(v, quantile, method="higher"))) if v.size else 1


def build_contract(qp, H, zB, y, *, a=None, target_precision: float = 0.99, out_quantile: float = 1.0,
                   min_gain: float = 0.02, prior: float = 1.0, shares: tuple | None = None, exit_share: float | None = None):
    """Fit the degree LUT, the exit threshold and the output range, and return (contract, report). With ``shares`` the request
    rule spends a given amount of relation work where it gains most margin (``policy.fit_degree_lut_to_budget``)
    instead of asking for every destination that gains correctness. With ``exit_share`` the threshold is the margin that
    this part of the calibration frames reaches, instead of the one that gives a precision."""
    kw = {} if a is None else {"a": a}
    c = contract_from_qparams(qp, **kw)
    H = np.asarray(H, dtype=np.int64)
    zB = np.asarray(zB, dtype=np.int64)
    y = np.asarray(y, dtype=np.int64)
    n = len(y)

    margins = np.array([policy.winner_rival(z)[2] for z in zB])
    base_ok = (zB.argmax(axis=1) == y).astype(np.int64)
    c.theta_exit = (fit_exit_threshold(margins, base_ok, target_precision) if exit_share is None
                    else max(1, int(np.sort(margins)[::-1][min(n, max(1, round(exit_share * n))) - 1])))

    # the LUT is fitted on frames that do not exit
    live = margins < c.theta_exit
    shape = tuple(int(np.asarray(t).max()) + 1 for t in (c.gamma, c.pi, c.tau))
    if shares is not None and live.any():                       # every frame tells what a relation gains, the admitted ones what it costs
        g = lut_gains(c, H, zB, y, "margin")
        c.lut = policy.fit_degree_lut_to_budget(c.ncls, shape, g["winner"], g["rival"], (g["gamma"], g["pi"], g["tau"]), g["gain1"],
                                                g["gain2"], np.repeat(live, c.a.N), shares=shares, prior=prior)
    else:
        g = lut_gains(c, H[live], zB[live], y[live]) if live.any() else None
        c.lut = (policy.fit_degree_lut(c.ncls, shape, g["winner"], g["rival"], (g["gamma"], g["pi"], g["tau"]), g["gain1"],
                                       g["gain2"], min_gain1=min_gain, min_gain2=min_gain, prior=prior)
                 if g is not None else np.zeros((c.ncls, c.ncls, *shape), dtype=np.int64))

    # output range from the corrections the fitted policy produces on the calibration frames
    c.out_range = (1 << 31) - 1
    dz_max = []
    for h, z in zip(H, zB):
        _, dz, _ = final_logits(c, trunk(c, h), z)
        dz_max.append(int(np.abs(dz).max()))
    c.out_range = fit_out_range([d for d, lv in zip(dz_max, live) if lv and d > 0] or [1], out_quantile)

    final = np.array([final_logits(c, trunk(c, h), z)[0] for h, z in zip(H, zB)])
    degrees = np.concatenate([policy.requests(c, z) for z in zB]) if n else np.zeros(0)
    report = dict(
        split="calibration",
        frames=int(n),
        theta_exit=int(c.theta_exit),
        out_range=int(c.out_range),
        exit_rate=float((~live).mean()) if n else 0.0,
        exit_precision=float(base_ok[~live].mean()) if (~live).any() else None,
        base_accuracy=float(base_ok.mean()) if n else 0.0,
        accuracy_with_graph=float((final.argmax(axis=1) == y).mean()) if n else 0.0,
        mean_requested_degree_of_live_frames=float(degrees.reshape(n, -1)[live].mean()) if live.any() else 0.0,
        lut_degree_counts={int(d): int((c.lut == d).sum()) for d in (0, 1, 2)},
        contract_digest=c.derive_bounds().digest(),
    )
    return c.derive_bounds(), report
