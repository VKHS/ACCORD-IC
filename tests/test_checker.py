"""The independent checker: honest witnesses are granted, everything else is not.

Covers Table 2 (what the checker recomputes), Lemma 1 on accepted witnesses for every completion
of the undisclosed bits, tampering with a recomputed digest, grant forgery against the GCT, and
agreement between the checker's plain-integer bounds and the certifier's vectorized bounds.
"""
import dataclasses

import numpy as np
import pytest
from helpers import (complete, honest_witness, make_ev, reference_members, request_everything)

from accord import certify
from accord.checker import Checker, Grant, interval_bounds
from accord.contract import Contract
from accord.gate import GCT
from accord.witness import make_witness

REGIMES = ["wide", "narrow", "neartie"]


def world(seed, regime="wide", sigma=0, margin=3, **kw):
    c = request_everything(Contract.random(seed, sigma=sigma, **kw))
    rng = np.random.default_rng(seed)
    ev = make_ev(c, rng, regime, frame=seed + 1, epoch=(seed % 7) + 1)
    zB = np.zeros(c.ncls, dtype=np.int64)
    zB[int(rng.integers(0, c.ncls))] = margin
    ck = Checker(c)
    ck.begin_frame(ev.frame, ev.epoch, zB)
    return c, ev, zB, ck, rng


def test_checker_bounds_equal_certifier_bounds():
    rng = np.random.default_rng(0)
    for sigma in (0, 3, 6):
        for _ in range(60):
            q = rng.integers(-512, 512, 16)
            K = rng.integers(-512, 512, (15, 16))
            bias = rng.integers(-5000, 5000, 15)
            qm = int(rng.integers(0, 16)); cm = rng.integers(0, 16, 15)
            L, U = certify.bounds_mask(q, K, bias, qm, cm, 4, sigma)
            Lc, Uc = interval_bounds(q, K, bias, qm, cm, 4, sigma)
            assert list(L) == Lc and list(U) == Uc


@pytest.mark.parametrize("regime", REGIMES)
@pytest.mark.parametrize("scheduler", ["gap", "level"])
def test_honest_witnesses_are_granted_with_reference_members(regime, scheduler):
    for seed, sigma in enumerate([0, 0, 3, 5, 0, 7]):
        c, ev, zB, ck, _ = world(seed, regime, sigma)
        for i in range(c.a.N):
            R = int(ck.R[i])
            _, w = honest_witness(c, ev, i, R, scheduler=scheduler)
            v = ck.check(ev, w)
            assert v.ok and v.reason == "ok" and v.grant.r_commit == R
            assert set(v.grant.members) == set(reference_members(c, ev, i, R))
            assert i not in v.grant.members and ck.verify_token(v.grant)


@pytest.mark.parametrize("regime", REGIMES)
def test_accepted_witness_is_blind_to_undisclosed_bits_and_sound_for_all_completions(regime):
    n_deep = 0
    for seed in range(5):
        c, ev, zB, ck, rng = world(seed, regime, sigma=[0, 0, 4, 0, 6][seed])
        db = c.a.DB
        for i in range(c.a.N):
            R = int(ck.R[i])
            slack = int(rng.integers(0, 80 if regime == "neartie" else 30))
            res, w = honest_witness(c, ev, i, R, slack=slack)
            v = ck.check(ev, w)
            assert v.ok
            if v.grant is None:
                assert res.r_claim == 0
                continue
            n_deep += res.tq > 0
            cand = c.cand(i)
            for _ in range(12):
                q2 = complete(ev.q[i], w.qmask, rng, db)
                K2 = complete(ev.k[cand], np.array(w.cmask)[:, None], rng, db)
                s2 = certify.scores(q2, K2, c.bias[i, cand], c.sigma)
                ref2 = certify.reference_topr(s2, c.tie_rank[cand], R)
                assert set(ref2) == set(w.members)          # Lemma 1 on every completion
                # the verdict itself cannot depend on undisclosed bits
                ev2 = ev.copy(); ev2.q[i] = q2; ev2.k[cand] = K2
                ck2 = Checker(c, secret=b"x" * 32)
                ck2.begin_frame(ev.frame, ev.epoch, zB)
                v2 = ck2.check(ev2, w)
                assert v2.ok and v2.grant.members == v.grant.members
    assert n_deep > 0


def deep_case(regime="wide"):
    """A world and a destination whose honest witness needed at least one plane and Top-2."""
    for seed in range(40):
        c, ev, zB, ck, _ = world(seed, regime)
        for i in range(c.a.N):
            if ck.R[i] == 2:
                res, w = honest_witness(c, ev, i, 2)
                if res.tq >= 1 and res.r_claim == 2:
                    return c, ev, zB, ck, i, res, w
    raise AssertionError("no deep case found")


def test_tampering_is_rejected():
    c, ev, zB, ck, i, res, w = deep_case()
    cand = c.cand(i)

    def fresh():
        k2 = Checker(c, secret=b"k" * 32)
        k2.begin_frame(ev.frame, ev.epoch, zB)
        return k2

    # (a) altered fields without a matching digest
    for bad in (dataclasses.replace(w, members=w.members[::-1]),
                dataclasses.replace(w, qmask=0),
                dataclasses.replace(w, tie_claim=not w.tie_claim)):
        assert fresh().check(ev, bad).reason == "digest"
    # (b) the digest is no secret: lies with a correct digest must still fail on the maths
    def redigest(**kw):
        f = dict(r_claim=w.r_claim, members=w.members, qmask=w.qmask, cmask=w.cmask,
                 tie_claim=w.tie_claim, rescue=w.rescue)
        f.update(kw)
        return make_witness(w.frame, w.epoch, w.dest, w.r_req, **f)

    assert fresh().check(ev, redigest(qmask=0, cmask=[0] * len(w.cmask))).reason == "closure"
    outsider = next(k for k in range(len(cand)) if k not in w.members)
    assert fresh().check(ev, redigest(members=(w.members[0], outsider))).reason == "closure"
    assert fresh().check(ev, redigest(members=(w.members[0],))).reason == "cardinality"
    assert fresh().check(ev, redigest(r_claim=1, members=(w.members[0],), rescue=False)).reason == "rescue_flag"
    assert fresh().check(ev, redigest(members=(w.members[0], w.members[0]))).reason == "cardinality"
    assert fresh().check(ev, redigest(members=(w.members[0], 99))).reason == "cardinality"
    assert fresh().check(ev, redigest(cmask=w.cmask[:-1])).reason == "masks"
    assert fresh().check(ev, redigest(cmask=[16] * len(w.cmask))).reason == "masks"
    assert fresh().check(ev, redigest(rescue=True)).reason == "rescue_flag"
    assert not w.tie_claim and fresh().check(ev, redigest(tie_claim=True)).reason == "tie_flag"
    # (c) ownership: wrong frame, wrong epoch, wrong request, wrong destination
    other = make_witness(w.frame + 1, w.epoch, w.dest, w.r_req, r_claim=w.r_claim, members=w.members,
                         qmask=w.qmask, cmask=w.cmask, tie_claim=w.tie_claim, rescue=w.rescue)
    assert fresh().check(ev, other).reason == "frame"
    other = make_witness(w.frame, w.epoch + 1, w.dest, w.r_req, r_claim=w.r_claim, members=w.members,
                         qmask=w.qmask, cmask=w.cmask, tie_claim=w.tie_claim, rescue=w.rescue)
    assert fresh().check(ev, other).reason == "epoch"
    assert fresh().check(ev, redigest()).reason == "ok"
    k2 = fresh()
    r_wrong = make_witness(w.frame, w.epoch, w.dest, 1, r_claim=1, members=w.members[:1],
                           qmask=w.qmask, cmask=w.cmask, tie_claim=False, rescue=False)
    assert k2.check(ev, r_wrong).reason == "request"
    bad_dest = make_witness(w.frame, w.epoch, 99, w.r_req, r_claim=w.r_claim, members=w.members,
                            qmask=w.qmask, cmask=w.cmask, tie_claim=w.tie_claim, rescue=w.rescue)
    assert fresh().check(ev, bad_dest).reason == "dest"
    # (d) one verdict per destination per frame
    k3 = fresh()
    assert k3.check(ev, w).ok
    assert k3.check(ev, w).reason == "dest"
    # (e) stale evidence: the checker's frame metadata is trusted, the evidence tag must match
    ev_old = ev.copy(); ev_old.epoch += 1
    assert fresh().check(ev_old, w).reason == "epoch"


def test_refusal_is_accepted_without_a_grant_and_must_be_empty():
    c, ev, zB, ck, i, res, w = deep_case()
    refusal = make_witness(w.frame, w.epoch, i, w.r_req, r_claim=0, members=(), qmask=0,
                           cmask=[0] * len(w.cmask), tie_claim=False, rescue=False)
    v = ck.check(ev, refusal)
    assert v.ok and v.reason == "refused" and v.grant is None
    k2 = Checker(c); k2.begin_frame(ev.frame, ev.epoch, zB)
    junk = make_witness(w.frame, w.epoch, i, w.r_req, r_claim=0, members=(0,), qmask=0,
                        cmask=[0] * len(w.cmask), tie_claim=False, rescue=False)
    assert not k2.check(ev, junk).ok


def test_exact_ties_resolve_by_the_fixed_order_and_must_be_claimed():
    c, ev, zB, ck, _ = world(3, "neartie")
    # force exact ties for destination 0: identical keys and a constant bias across its pool
    c.bias[0, :] = 0
    ev2 = ev.copy()
    ev2.k[:] = ev.k[0]
    ck.begin_frame(ev2.frame, ev2.epoch, zB)
    R = int(ck.R[0])
    res, w = honest_witness(c, ev2, 0, R)
    assert res.tie_claim and res.tq == c.a.DB and w.tie_claim
    v = ck.check(ev2, w)
    assert v.ok and v.reason == "ok"
    # every score is equal, so the fixed order (tie rank = token id) names the lowest ids
    assert set(v.grant.members) == set(reference_members(c, ev2, 0, R)) == set(range(1, R + 1))
    k2 = Checker(c); k2.begin_frame(ev2.frame, ev2.epoch, zB)
    lie = make_witness(w.frame, w.epoch, 0, w.r_req, r_claim=w.r_claim, members=w.members,
                       qmask=w.qmask, cmask=w.cmask, tie_claim=False, rescue=False)
    assert k2.check(ev2, lie).reason == "tie_flag"
    # a tie witness with the planes missing cannot be accepted: ties resolve at full disclosure only
    k3 = Checker(c); k3.begin_frame(ev2.frame, ev2.epoch, zB)
    short = make_witness(w.frame, w.epoch, 0, w.r_req, r_claim=w.r_claim, members=w.members,
                         qmask=w.qmask, cmask=[w.cmask[0] & 14] + list(w.cmask[1:]), tie_claim=True,
                         rescue=False)
    assert k3.check(ev2, short).reason == "closure"


# ------------------------------------------------------------------------- 2 -> 1 rescue
def rescue_case(c, ev, rng, tries=400):
    """A destination whose Top-2 stays open under a small slack but whose Top-1 closes: one
    dominant key, two strong near-identical keys, the rest random."""
    for n in range(tries):
        i = int(rng.integers(0, c.a.N))
        cand = c.cand(i)
        e = ev.copy()
        q = rng.integers(100, 512, c.a.DS) * rng.choice([-1, 1], c.a.DS)
        sg = np.sign(q)
        e.q[i] = q
        e.k[cand[0]] = sg * 500
        e.k[cand[1]] = sg * 300
        e.k[cand[2]] = np.clip(sg * 300 + rng.integers(-1, 2, c.a.DS), -512, 511)
        res, w = honest_witness(c, e, i, 2, slack=3 + n % 7, rescue_ok=True, proposal="mid")
        if res.rescue:
            return e, i, res, w
    raise AssertionError("no rescue case")


def test_rescue_needs_the_omission_predicate():
    c = request_everything(Contract.random(4, ncls=10), degrees=(2,))
    rng = np.random.default_rng(4)
    ev = make_ev(c, rng, "wide", frame=5, epoch=2)
    big = np.zeros(c.ncls, dtype=np.int64); big[3] = 10**9      # huge winner margin: predicate closes
    small = big.copy(); small[3] = 5                              # tiny margin: it cannot
    e, i, res, w = rescue_case(c, ev, rng)
    assert w.rescue and w.r_claim == 1 and w.r_req == 2
    for zB, expect in ((big, "ok"), (small, "rescue_predicate")):
        ck = Checker(c); ck.begin_frame(e.frame, e.epoch, zB)
        v = ck.check(e, w)
        assert v.reason == expect
        if expect == "ok":
            assert v.grant.rescue and len(v.grant.members) == 1
            assert v.grant.members == reference_members(c, e, i, 1)


# ------------------------------------------------------------------------- grants and GCT
def test_gct_accepts_only_checker_grants_for_this_frame():
    c, ev, zB, ck, _ = world(2)
    _, w = honest_witness(c, ev, 0, int(ck.R[0]))
    g = ck.check(ev, w).grant
    gct = GCT(ck.verify_token, ev.frame, ev.epoch)
    assert gct.allocate(g) and not gct.allocate(g)                  # once per destination
    forged = Grant(g.frame, g.epoch, 1, 1, (3,), False, b"\x00" * 12)
    assert not GCT(ck.verify_token, ev.frame, ev.epoch).allocate(forged)
    other = Checker(c)                                              # another checker's token
    other.begin_frame(ev.frame, ev.epoch, zB)
    og = other.check(ev, w).grant
    assert not GCT(ck.verify_token, ev.frame, ev.epoch).allocate(og)
    assert not GCT(ck.verify_token, ev.frame + 1, ev.epoch).allocate(g)       # stale frame
    assert not GCT(ck.verify_token, ev.frame, ev.epoch + 1).allocate(g)       # stale epoch
    tampered = dataclasses.replace(g, members=(g.members[0] ^ 1,) + g.members[1:])
    assert not GCT(ck.verify_token, ev.frame, ev.epoch).allocate(tampered)
    assert not GCT(ck.verify_token, ev.frame, ev.epoch).allocate("not a grant")
