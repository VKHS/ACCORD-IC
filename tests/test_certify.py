"""Soundness of the bit-plane certificate: Eqs. (4)-(8), Lemmas 1-3, Algorithm 1.

The Monte-Carlo checks mirror the paper's argument: containment of the reference score, the width
contraction of Lemma 2, closure implies the reference identity (Lemma 1), separation implies
closure (Lemma 3) and the closed form Eq. (8). Every violation counter must be exactly zero.
"""
import math

import numpy as np
import pytest

from accord import certify, theory
from accord.config import ANCHOR

A = ANCHOR
DB, DS, XBAR = A.DB, A.DS, A.XBAR
LO, HI = -XBAR, XBAR - 1


def make(rng, regime, M, C=15):
    if regime == "wide":
        q = rng.integers(LO, HI + 1, (M, DS)); K = rng.integers(LO, HI + 1, (M, C, DS))
    elif regime == "narrow":
        q = np.clip(rng.normal(0, 64, (M, DS)).round(), LO, HI).astype(np.int64)
        K = np.clip(rng.normal(0, 64, (M, C, DS)).round(), LO, HI).astype(np.int64)
    else:  # "neartie": nearly identical keys with exact duplicates -> small and zero gaps
        q = rng.integers(LO, HI + 1, (M, DS))
        base = rng.integers(LO + 8, HI - 8, (M, 1, DS))
        K = np.clip(base + rng.integers(-3, 4, (M, C, DS)), LO, HI)
        dup = rng.random((M, C)) < 0.25
        K = np.where(dup[..., None], K[:, :1, :], K)
    return q.astype(np.int64), K.astype(np.int64)


def ref_sets(s, R, tie):
    """Reference Top-R mask per row with the contract order (score desc, tie rank asc)."""
    M, C = s.shape
    order = np.lexsort((np.broadcast_to(tie, s.shape), -s), axis=1)
    ssort = np.take_along_axis(s, order, 1)
    ref = np.zeros_like(s, bool)
    np.put_along_axis(ref, order[:, :R], True, 1)
    return ref, ssort[:, R - 1] - ssort[:, R]


@pytest.mark.parametrize("regime", ["wide", "narrow", "neartie"])
@pytest.mark.parametrize("R", [1, 2])
@pytest.mark.parametrize("sigma", [0, 5])
def test_uniform_disclosure_lemmas(regime, R, sigma):
    rng = np.random.default_rng(hash((regime, R, sigma)) % 2**32)
    M, C = 4000, 15
    q, K = make(rng, regime, M)
    bias = rng.integers(-3000, 3000, (M, C))
    tie = np.arange(C)
    s = certify.scores(q, K, bias, sigma)
    ref, gap = ref_sets(s, R, tie)
    bad = dict(contain=0, width=0, closure_id=0, prune=0, lemma3=0, t_cert=0)
    for t in range(DB + 1):
        L, U = certify.bounds(q, K, bias, np.full(M, t), np.full((M, C), t), DB, sigma)
        bad["contain"] += int(((L > s) | (U < s)).sum())
        bad["width"] += int(((U - L) > theory.gamma_bar(t, A, sigma)).sum())
        # proposal: the set that can close is the top-R by midpoint
        mid = L + U
        order = np.lexsort((np.broadcast_to(tie, mid.shape), -mid), axis=1)
        P = np.zeros_like(ref); np.put_along_axis(P, order[:, :R], True, 1)
        minL = np.where(P, L, np.iinfo(np.int64).max).min(1)
        maxU = np.where(~P, U, np.iinfo(np.int64).min).max(1)
        closed = minL > maxU                                          # Eq. (6)
        bad["closure_id"] += int((closed & (P != ref).any(1)).sum())  # Lemma 1
        pruned = (~P) & (U < minL[:, None])                           # Eq. (7)
        bad["prune"] += int((pruned & ref).sum())
        # Lemma 3: gap > 2 * Gamma_bar_t  =>  closed at depth t (for the reference proposal)
        sep = gap > 2 * theory.gamma_bar(t, A, sigma)
        bad["lemma3"] += int((sep & ~closed).sum())
    assert all(v == 0 for v in bad.values()), bad


def test_eq8_closed_form_matches_definition():
    rng = np.random.default_rng(1)
    gaps = np.concatenate([rng.integers(1, 600_000, 20000), [1, 2, 3, 4, 5]])
    for d in gaps:
        assert theory.t_cert(int(d), A, 0) == theory.t_cert_eq8(float(d), A, 0.0), d
    # exact boundary: Delta == 2 * Gamma_t needs one more plane than Delta == 2 * Gamma_t + 1
    for t in range(DB):
        d = 2 * theory.gamma(t, A)
        assert theory.t_cert(d, A, 0) == theory.t_cert_eq8(d, A, 0.0) == t + 1
        assert theory.t_cert(d + 1, A, 0) == t


def test_eq8_paper_example():
    assert theory.t_cert_eq8(49_400, A, 0.0) == 3          # Fig. 2: Delta = 49.4k -> T_cert = 3


@pytest.mark.parametrize("sigma", [0, 4])
def test_masks_and_depths_agree_and_any_mask_is_sound(sigma):
    rng = np.random.default_rng(7)
    M, C = 600, 15
    q, K = make(rng, "wide", M)
    bias = rng.integers(-1000, 1000, (M, C))
    s = certify.scores(q, K, bias, sigma)
    tq = rng.integers(0, DB + 1, M)
    tc = rng.integers(0, DB + 1, (M, C))
    L1, U1 = certify.bounds(q, K, bias, tq, tc, DB, sigma)
    L2, U2 = certify.bounds_mask(q, K, bias, certify.prefix_mask(tq, DB),
                                 certify.prefix_mask(tc, DB), DB, sigma)
    assert np.array_equal(L1, L2) and np.array_equal(U1, U2)
    assert np.all((L1 <= s) & (s <= U1))
    # arbitrary (non-prefix) plane subsets are sound too
    qm = rng.integers(0, 1 << DB, M)
    cm = rng.integers(0, 1 << DB, (M, C))
    L3, U3 = certify.bounds_mask(q, K, bias, qm, cm, DB, sigma)
    assert np.all((L3 <= s) & (s <= U3))


def test_only_masked_bits_matter():
    rng = np.random.default_rng(11)
    q, K = make(rng, "wide", 50)
    bias = rng.integers(-500, 500, (50, 15))
    qm = rng.integers(0, 16, 50); cm = rng.integers(0, 16, (50, 15))
    L, U = certify.bounds_mask(q, K, bias, qm, cm, DB, 0)
    junk_q = (q & ~15) | ((q & qm[:, None]) | (rng.integers(0, 16, q.shape) & ~qm[:, None] & 15))
    junk_K = (K & ~15) | ((K & cm[..., None]) | (rng.integers(0, 16, K.shape) & ~cm[..., None] & 15))
    L2, U2 = certify.bounds_mask(junk_q, junk_K, bias, qm, cm, DB, 0)
    assert np.array_equal(L, L2) and np.array_equal(U, U2)


def test_prefix_helpers():
    assert [certify.prefix_mask(t, 4) for t in range(5)] == [0, 8, 12, 14, 15]
    assert [certify.prefix_depth(m, 4) for m in (0, 8, 12, 14, 15, 5)] == [0, 1, 2, 3, 4, -1]


def test_lo_hi_matches_paper_split():
    x = np.arange(LO, HI + 1)
    for t in range(DB + 1):
        lo, hi = certify.lo_hi(x, t, DB)
        assert np.all(lo <= x) and np.all(x <= hi)
        assert np.all(hi - lo == theory.e_t(t, A))
    lo, hi = certify.lo_hi(x, DB, DB)
    assert np.array_equal(lo, x) and np.array_equal(hi, x)


def test_closure_and_tie_rule():
    tie = np.arange(4)
    L = np.array([10, 10, 3, 1]); U = np.array([10, 10, 5, 1])
    # exact equality 10 == 10 between member 0 and non-member 1: tie order ranks 0 first
    assert certify.closes(L, U, tie, (0,)) == (True, False)
    assert certify.closes(L, U, tie, (1,)) == (False, False)
    # equality with an interval that is not fully disclosed never closes
    L2 = np.array([10, 7, 3, 1]); U2 = np.array([10, 10, 5, 1])
    assert certify.closes(L2, U2, tie, (0,)) == (False, False)
    # strict separation
    assert certify.closes(np.array([9, 1]), np.array([9, 4]), np.arange(2), (0,)) == (True, True)
    # Eq. (7): equality never prunes
    assert certify.pruned_mask(np.array([5, 1]), np.array([5, 5]), (0,)).tolist() == [False, False]
    assert certify.pruned_mask(np.array([5, 1]), np.array([5, 4]), (0,)).tolist() == [False, True]


# ------------------------------------------------------------------------------ CA-ARCS
def problem(rng, regime="wide", sigma=0):
    q, K = make(rng, regime, 1)
    bias = rng.integers(-3000, 3000, 15)
    return certify.DestProblem(q[0], K[0], bias, np.arange(15)), sigma


@pytest.mark.parametrize("scheduler", ["gap", "level"])
@pytest.mark.parametrize("proposal", ["q6", "mid"])
@pytest.mark.parametrize("R", [1, 2])
@pytest.mark.parametrize("sigma", [0, 6])
def test_ca_arcs_unlimited_slack_returns_reference_set(scheduler, proposal, R, sigma):
    rng = np.random.default_rng(2024 + R + sigma)
    for regime in ("wide", "narrow", "neartie"):
        for _ in range(40):
            p, _ = problem(rng, regime)
            res = certify.ca_arcs(p, R, db=DB, sigma=sigma, scheduler=scheduler, proposal=proposal)
            s = certify.scores(p.q, p.K, p.bias, sigma)
            ref = certify.reference_topr(s, p.tie, R)
            assert res.r_claim == R and not res.rescue
            assert set(res.members) == set(ref)
            assert res.W <= 15 * DB and 0 <= res.tq <= DB
            assert res.tq == int(res.tc.max()) and res.WQ == res.tq
            # the witness's claim is closed under the bounds its own masks define
            L, U = certify.bounds(p.q, p.K, p.bias, res.tq, res.tc, DB, sigma)
            assert certify.closes(L, U, p.tie, res.members)[0]


def test_ca_arcs_schedulers_agree_on_identity_and_stop_depth_bound():
    rng = np.random.default_rng(5)
    for _ in range(150):
        p, _ = problem(rng, "wide")
        s = certify.scores(p.q, p.K, p.bias, 0)
        for R in (1, 2):
            gap = certify.boundary_gap(s, p.tie, R)
            tcert = theory.t_cert(gap, A, 0)
            lvl = certify.ca_arcs(p, R, db=DB, scheduler="level", proposal="mid")
            g = certify.ca_arcs(p, R, db=DB, scheduler="gap", proposal="mid")
            assert set(lvl.members) == set(g.members) == set(certify.reference_topr(s, p.tie, R))
            assert lvl.tq <= tcert                      # Lemma 3(ii): uniform disclosure stops by T_cert
            assert g.W <= lvl.W + 15                    # gap-gain order never needs wildly more work


def test_ca_arcs_slack_zero_refuses_unless_q6_closes():
    rng = np.random.default_rng(9)
    n_ref = n_ok = 0
    for _ in range(200):
        p, _ = problem(rng, "wide")
        res = certify.ca_arcs(p, 2, db=DB, slack=0)
        assert res.W == 0 and res.tq == 0
        if res.r_claim == 0:
            n_ref += 1
            assert res.members == ()
        else:
            n_ok += 1
            s = certify.scores(p.q, p.K, p.bias, 0)
            assert set(res.members) == set(certify.reference_topr(s, p.tie, 2))
    assert n_ref > 0 and n_ok >= 0


def test_ca_arcs_rescue_emits_certified_top1_only_when_allowed():
    rng = np.random.default_rng(13)
    seen = 0
    for _ in range(600):
        q = rng.integers(LO, HI + 1, DS)
        K = rng.integers(LO, HI + 1, (15, DS))
        # make candidates 1 and 2 nearly tied so Top-2 stays open while Top-1 is clear
        K[2] = K[1] + rng.integers(-1, 2, DS)
        K[0] = np.clip(K[0] + (np.sign(q) * 200), LO, HI)
        p = certify.DestProblem(q, K, np.zeros(15, dtype=np.int64), np.arange(15))
        s = certify.scores(q, K, p.bias, 0)
        off = certify.ca_arcs(p, 2, db=DB, slack=8, rescue_ok=False, proposal="mid")
        on = certify.ca_arcs(p, 2, db=DB, slack=8, rescue_ok=True, proposal="mid")
        if off.r_claim == 0 and on.r_claim == 1:
            seen += 1
            assert on.rescue and on.members == certify.reference_topr(s, p.tie, 1)
        if off.r_claim == 2:
            assert on.r_claim == 2 and not on.rescue
    assert seen > 0


def test_q6_scores_equal_depth_zero_lower_corner_for_nonnegative_words():
    rng = np.random.default_rng(3)
    q = rng.integers(0, HI + 1, (5, DS)); K = rng.integers(0, HI + 1, (5, 15, DS))
    L, U = certify.bounds(q, K, np.zeros((5, 15), dtype=np.int64), 0, np.zeros((5, 15), dtype=np.int64), DB)
    assert np.array_equal(certify.q6_scores(q, K, np.zeros((5, 15), dtype=np.int64), DB), L)
