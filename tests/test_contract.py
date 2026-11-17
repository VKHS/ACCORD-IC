import numpy as np
import pytest

from accord import policy
from accord.contract import Contract
from accord.evidence import make_evidence, payload_crc, trunk


def test_contract_is_deterministic_and_round_trips():
    a, b = Contract.random(3), Contract.random(3)
    assert a.digest() == b.digest() != Contract.random(4).digest()
    r = Contract.from_json(a.to_json())
    assert r.digest() == a.digest()
    assert np.array_equal(r.omega, a.omega) and np.array_equal(r.omega_bar, a.omega_bar)
    assert r.a == a.a and r.sigma == a.sigma and r.t_max == a.t_max


def test_candidate_pool_is_every_other_token():
    c = Contract.random(0)
    for i in range(c.a.N):
        cand = c.cand(i)
        assert len(cand) == c.a.NCAND == 15 and i not in cand and list(cand) == sorted(cand)
        assert list(c.tie_of(i)) == list(c.tie_rank[cand])


def test_omega_bar_is_capped_by_the_shadow_word():
    c = Contract.random(1)
    assert (c.omega_bar <= (1 << (c.a.SHADOW_BITS - 1)) - 1).all()
    assert (c.omega_bar >= c.omega).all() or (c.omega_bar == (1 << (c.a.SHADOW_BITS - 1)) - 1).any()


def test_winner_rival_and_exit_rule():
    assert policy.winner_rival([1, 9, 4, 2]) == (1, 2, 5)
    assert policy.winner_rival([5, 5, 1]) == (0, 1, 0)           # ties go to the smaller index
    c = Contract.random(0, theta_exit=40)
    assert policy.exit_test(c, np.array([0, 40, 0] + [0] * 7))
    assert not policy.exit_test(c, np.array([0, 39, 0] + [0] * 7))
    assert (policy.requests(c, np.array([0, 100] + [0] * 8)) == 0).all()      # exiting frame: no work


def test_requests_follow_the_lut():
    c = Contract.random(0, theta_exit=10**9)
    z = np.array([0, 9, 0, 3] + [0] * 6)                          # winner 1, rival 3
    a, b, _ = policy.winner_rival(z)
    R = policy.requests(c, z)
    assert [int(c.lut[a, b, int(c.dest_group[i])]) for i in range(c.a.N)] == list(R)
    assert set(R.tolist()) <= {0, 1, 2}


def test_fit_degree_lut_prefers_cells_with_gain():
    ncls, ng = 3, 2
    win = np.array([0] * 40 + [1] * 40); riv = np.array([1] * 40 + [2] * 40); grp = np.zeros(80, dtype=int)
    g1 = np.array([0.3] * 40 + [0.0] * 40); g2 = np.array([0.6] * 40 + [0.0] * 40)
    lut = policy.fit_degree_lut(ncls, ng, win, riv, grp, g1, g2)
    assert lut[0, 1, 0] == 2 and lut[1, 2, 0] == 0 and lut.shape == (3, 3, 2)
    assert (lut[:, :, 1] == 0).all()                              # unseen cells stay at degree 0


def test_evidence_integrity_fields():
    c = Contract.random(0)
    rng = np.random.default_rng(0)
    H = rng.integers(-128, 128, (c.a.N, c.a.D))
    ev = trunk(c, H, frame=7, epoch=3)
    assert ev.q.shape == ev.k.shape == (16, 16) and ev.P.shape == (16, 24)
    assert ev.q.min() >= -512 and ev.q.max() <= 511 and ev.P.min() >= -128 and ev.P.max() <= 127
    assert (ev.row_epoch == 3).all() and list(ev.row_id) == list(range(16))
    assert all(int(ev.row_crc[j]) == payload_crc(ev.P[j]) for j in range(16))
    ev2 = ev.copy(); ev2.P[0, 0] ^= 1
    assert payload_crc(ev2.P[0]) != int(ev2.row_crc[0]) and payload_crc(ev.P[0]) == int(ev.row_crc[0])
