"""Visibility safety and bounded retirement of the modelled system (Theorems 1 and 2, Table 3).

The model is exercised as a hostile environment would: an adversarial proposer, forged grants,
payload faults after the grants, stalls and checker faults. Whatever happens, the visible result
must be z_B or a Commit-admitted z_B + dz_G in which every committed destination uses the
reference Top-R (or the certified Top-1 after a checked rescue).
"""
import dataclasses

import numpy as np
import pytest
from helpers import (honest_witness, make_ev, reference_members, request_everything)

from accord import graph_int
from accord.checker import Checker, Grant
from accord.contract import Contract
from accord.evidence import trunk
from accord.gate import Gate
from accord.pipeline import Faults, run_frame
from accord.virtual import VirtualBoard
from accord.witness import make_witness


def build(seed, regime="wide", sigma=0, ncls=10, **kw):
    c = request_everything(Contract.random(seed, sigma=sigma, ncls=ncls, **kw))
    rng = np.random.default_rng(1000 + seed)
    ev = make_ev(c, rng, regime, frame=seed + 1, epoch=(seed % 5) + 1)
    zB = rng.integers(-5, 6, ncls)
    return c, ev, zB, rng


def assert_theorem1(c, ev, r, *, allow_commit=True):
    """The visible result is z_B, or z_B + dz_G of exactly the committed reference sets."""
    zB = r.zB
    if not r.c_commit:
        assert np.array_equal(r.z, zB)
        assert r.Rhat.sum() == 0 and r.committed == {}
        return
    assert allow_commit
    exp = {}
    for i, members in r.committed.items():
        Rhat = int(r.Rhat[i])
        assert Rhat in (int(r.R[i]), 1) and Rhat >= 1
        assert set(members) == set(reference_members(c, ev, i, Rhat)), (i, members)
        if Rhat != r.R[i]:
            assert r.R[i] == 2 and Rhat == 1 and i in r.rescued
        exp[i] = tuple(members)
    dz = graph_int.correction(c, graph_int.messages(c, exp, ev.P))
    assert np.array_equal(r.z, zB + dz)
    assert graph_int.range_ok(c, dz)


def test_a_frame_without_relations_retires_its_base_logits():
    """Paper Sec. 3: a post-exit frame with Rhat = 0 legitimately retires its base logits. Nothing was asked for, or every claim was
    refused; it is the same Commit, over an empty graph, and in the PL no payload row is read for it."""
    refused = 0
    for seed in range(12):
        c, ev, zB, rng = build(seed, "neartie")
        r = run_frame(c, zB, ev, slack=0)
        refused += not r.Rhat.any()
        if not r.Rhat.any():
            assert r.R.any() and set(r.verdicts.values()) == {"refused"} and r.c_commit == 1 and np.array_equal(r.z, zB)
        c.lut = np.zeros_like(c.lut)
        r = run_frame(c, zB, ev)
        assert not r.exit and not r.R.any() and r.c_commit == 1 and not r.outcome.dz.any() and np.array_equal(r.z, zB)
        drv = VirtualBoard(c).driver()
        drv.start()
        out = drv.infer(zB[None], rng.integers(-60, 61, (1, c.a.N, c.a.D)))[0]
        assert np.array_equal(out["z"], zB) and not out["exit"] and drv.counters()["checker"]["rows"] == 0
    assert refused >= 3


@pytest.mark.parametrize("regime", ["wide", "narrow", "neartie"])
@pytest.mark.parametrize("slack", [-1, 0, 6, 25])
def test_honest_sidecar(regime, slack):
    n_commit = 0
    for seed in range(8):
        c, ev, zB, _ = build(seed, regime, sigma=[0, 3][seed % 2])
        r = run_frame(c, zB, ev, slack=slack)
        assert not r.exit and r.cycles > 0 and r.outcome.deadline_ok
        assert_theorem1(c, ev, r)
        n_commit += r.c_commit
        if slack == -1 and regime != "neartie":
            assert (r.Rhat == r.R).all() and r.c_commit == 1      # nothing refused when slack is unlimited
        assert set(r.verdicts.values()) <= {"ok", "refused"}
    assert n_commit > 0


def hostile_proposer(rng, mode):
    """Witness generators that lie in different ways (all with a correct digest)."""
    def propose(c, ev, i, R, state):
        _, slack = state
        if mode == "random":
            r_claim = int(rng.choice([0, 1, R, 2]))
            members = tuple(int(x) for x in rng.choice(c.a.N - 1, r_claim, replace=False))
            qmask = int(rng.integers(0, 16)); cmask = [int(x) for x in rng.integers(0, 16, c.a.N - 1)]
            return make_witness(ev.frame, ev.epoch, i, R, r_claim=r_claim, members=members, qmask=qmask,
                                cmask=cmask, tie_claim=bool(rng.integers(0, 2)),
                                rescue=bool(rng.integers(0, 2)))
        res, w = honest_witness(c, ev, i, R, slack=int(rng.integers(0, 12)), rescue_ok=True)
        if mode == "shallow":                        # claim closure with fewer planes than it needed
            return make_witness(w.frame, w.epoch, i, R, r_claim=R, members=w.members,
                                qmask=w.qmask & 8, cmask=[m & 8 for m in w.cmask],
                                tie_claim=False, rescue=False)
        if mode == "swap":                           # name a wrong neighbour
            m = list(w.members) or [0]
            m[-1] = (m[-1] + 1) % (c.a.N - 1)
            return make_witness(w.frame, w.epoch, i, R, r_claim=len(m), members=tuple(m),
                                qmask=w.qmask, cmask=w.cmask, tie_claim=w.tie_claim, rescue=w.rescue)
        if mode == "inflate":                        # claim full degree after a rescue / refusal
            return make_witness(w.frame, w.epoch, i, R, r_claim=R,
                                members=tuple(range(R)), qmask=w.qmask, cmask=w.cmask,
                                tie_claim=False, rescue=False)
        raise ValueError(mode)
    return propose


@pytest.mark.parametrize("mode", ["random", "shallow", "swap", "inflate"])
@pytest.mark.parametrize("regime", ["wide", "neartie"])
def test_theorem1_against_a_hostile_sidecar(mode, regime):
    rng = np.random.default_rng(hash((mode, regime)) % 2**32)
    n_rej = n_commit = 0
    for seed in range(25):
        c, ev, zB, _ = build(seed, regime, sigma=[0, 4][seed % 2])
        r = run_frame(c, zB, ev, faults=Faults(proposer=hostile_proposer(rng, mode)))
        assert_theorem1(c, ev, r)
        n_rej += sum(v not in ("ok", "refused") for v in r.verdicts.values())
        n_commit += r.c_commit
    assert n_rej > 0                                   # the hostile witnesses were actually refused


def test_forged_and_replayed_grants_never_reach_the_gct():
    c, ev, zB, _ = build(3)
    stale = Checker(c)
    stale.begin_frame(ev.frame, ev.epoch, zB)

    def forge(c_, ev_):
        res, w = honest_witness(c_, ev_, 0, int(stale.R[0]))
        g = stale.check(ev_, w).grant                  # a real grant, but from another checker
        return [g, Grant(ev_.frame, ev_.epoch, 5, 1, (7,), False, b"\x01" * 12),
                Grant(ev_.frame - 1, ev_.epoch, 6, 1, (1,), False, b"\x02" * 12)]

    r = run_frame(c, zB, ev, faults=Faults(forged_grants=forge))
    assert r.forged_rejected == 3
    assert_theorem1(c, ev, r)


@pytest.mark.parametrize("corrupt,why", [
    (lambda e: _flip_payload(e), "crc"),
    (lambda e: _stale_epoch(e), "epoch"),
    (lambda e: _wrong_owner(e), "owner"),
    (lambda e: _other_frame(e), "frame"),
])
def test_payload_faults_retire_the_base_logits(corrupt, why):
    c, ev, zB, _ = build(2)
    clean = run_frame(c, zB, ev)
    assert clean.c_commit == 1 and clean.committed
    r = run_frame(c, zB, ev, faults=Faults(evidence_after_check=corrupt))
    assert r.c_commit == 0 and np.array_equal(r.z, zB)
    assert any(why in x for x in r.outcome.reasons if x.startswith("replay"))
    assert not r.outcome.replay_ok


def _flip_payload(e):
    e.P[:] = e.P ^ 1                                    # every row differs from its stored CRC
    return e


def _stale_epoch(e):
    e.row_epoch[:] = e.row_epoch - 1
    return e


def _wrong_owner(e):
    e.row_id[:] = np.roll(e.row_id, 1)
    return e


def _other_frame(e):
    e.row_frame[:] = e.row_frame + 1                    # valid rows, same epoch, but of the next frame
    return e


def test_a_valid_payload_row_of_another_frame_is_not_replayed():
    """Paper Fig. 1, replay: "current payload; epoch, IDs, CRC". A row with a valid CRC, the right
    owner and the same epoch still fails replay when its frame ID is not the frame being committed."""
    c, ev, zB, _ = build(2)
    assert (ev.row_frame == ev.frame).all()
    other = trunk(c, np.random.default_rng(9).integers(-60, 61, (c.a.N, c.a.D)), ev.frame + 1, ev.epoch)

    def swap(e):                                        # every row replaced by the same row of another frame
        e.P[:], e.row_crc[:], e.row_frame[:] = other.P, other.row_crc, other.row_frame
        return e
    r = run_frame(c, zB, ev, faults=Faults(evidence_after_check=swap))
    assert r.c_commit == 0 and not r.outcome.replay_ok and np.array_equal(r.z, zB)
    assert all(x.endswith(":frame") for x in r.outcome.reasons if x.startswith("replay"))


def test_deadline_checker_fault_and_exit():
    c, ev, zB, _ = build(1)
    ok = run_frame(c, zB, ev)
    assert ok.c_commit == 1 and ok.cycles <= c.t_max
    late = run_frame(c, zB, ev, faults=Faults(extra_cycles=c.t_max))
    assert late.c_commit == 0 and not late.outcome.deadline_ok and np.array_equal(late.z, zB)
    edge = run_frame(c, zB, ev, faults=Faults(extra_cycles=c.t_max - ok.cycles))
    assert edge.c_commit == 1                                   # exactly T_max still retires with c = 1
    flt = run_frame(c, zB, ev, faults=Faults(checker_fault=True))
    assert flt.c_commit == 0 and "checker_fault" in flt.outcome.reasons and np.array_equal(flt.z, zB)
    # a frame that exits through the base engine does no relation work
    zx = np.zeros(c.ncls, dtype=np.int64); zx[2] = c.theta_exit + 10**12
    ex = run_frame(c, zx, ev)
    assert ex.exit and ex.c_commit == 0 and np.array_equal(ex.z, zx) and ex.cycles == 0


def test_each_frame_retires_exactly_once():
    c, ev, zB, _ = build(1)
    ck = Checker(c)
    ck.begin_frame(ev.frame, ev.epoch, zB)
    from accord.gate import GCT
    gct = GCT(ck.verify_token, ev.frame, ev.epoch)
    gate = Gate(c)
    out = gate.commit(zB, ck.R, gct, ev, cycles=1, checker_fault=False)
    assert out.c_commit == 1 and np.array_equal(out.z, zB)     # empty GCT: z_B retires unchanged
    with pytest.raises(RuntimeError):
        gate.commit(zB, ck.R, gct, ev, cycles=1, checker_fault=False)


def _mint(ck, g, **kw):
    """A grant as a faulty checker would mint it (valid token, inadmissible content)."""
    g = dataclasses.replace(g, **kw)
    return dataclasses.replace(g, token=ck._mac(g.frame, g.epoch, g.dest, g.r_commit, g.members, g.rescue))


def test_adm_c_refuses_inadmissible_committed_vectors():
    """Commit's own check of Eq. (2): a grant of the wrong degree, or a rescue whose omission
    predicate does not close, never becomes visible even if the checker misbehaved."""
    from accord.gate import GCT
    c, ev, zB, _ = build(2)
    ck = Checker(c)
    ck.begin_frame(ev.frame, ev.epoch, zB)
    i = next(i for i in range(c.a.N) if ck.R[i] >= 1)
    R = int(ck.R[i])
    g = ck.check(ev, honest_witness(c, ev, i, R)[1]).grant
    wrong = 1 if R == 2 else 2                       # a degree that is neither R_i nor a rescue
    members = g.members[:1] if wrong == 1 else g.members + g.members[:1]
    gct = GCT(ck.verify_token, ev.frame, ev.epoch)
    assert gct.allocate(_mint(ck, g, r_commit=wrong, members=members, rescue=False))
    out = Gate(c).commit(zB, ck.R, gct, ev, cycles=1, checker_fault=False)
    assert out.c_commit == 0 and not out.adm_ok and np.array_equal(out.z, zB)

    # a rescue-flagged grant whose omission predicate does not close (tiny winner margin)
    c2 = request_everything(Contract.random(6, ncls=10), degrees=(2,))
    ev2 = make_ev(c2, np.random.default_rng(6), "wide", frame=3, epoch=1)
    zs = np.zeros(c2.ncls, dtype=np.int64); zs[4] = 7
    ck2 = Checker(c2); ck2.begin_frame(ev2.frame, ev2.epoch, zs)
    g2 = ck2.check(ev2, honest_witness(c2, ev2, 0, 2)[1]).grant
    gct2 = GCT(ck2.verify_token, ev2.frame, ev2.epoch)
    assert gct2.allocate(_mint(ck2, g2, r_commit=1, members=g2.members[:1], rescue=True))
    out2 = Gate(c2).commit(zs, ck2.R, gct2, ev2, cycles=1, checker_fault=False)
    assert out2.c_commit == 0 and not out2.adm_ok and np.array_equal(out2.z, zs)


def test_unlimited_slack_is_equivalent_to_the_full_q10_reference():
    """With no slack limit every request is committed at its full degree with the q10 Top-R, so
    the system equals a reference that scores everything at q10 (the 'matched full-q10' arm)."""
    for seed in range(10):
        c, ev, zB, _ = build(seed, sigma=[0, 5][seed % 2])
        r = run_frame(c, zB, ev, slack=-1)
        exp = {i: reference_members(c, ev, i, int(r.R[i])) for i in range(c.a.N) if r.R[i] > 0}
        dz = graph_int.correction(c, graph_int.messages(c, exp, ev.P))
        assert np.array_equal(r.z, zB + dz)
