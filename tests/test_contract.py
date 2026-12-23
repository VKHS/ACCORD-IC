import numpy as np
import pytest

from accord import certify, policy
from accord.contract import Contract
from accord.evidence import payload_crc, trunk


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
    assert [int(c.lut[a, b, int(c.gamma[i]), int(c.pi[i]), int(c.tau[i])]) for i in range(c.a.N)] == list(R)
    assert set(R.tolist()) <= {0, 1, 2}


def test_fit_degree_lut_prefers_cells_with_gain():
    ncls, shape = 3, (2, 2, 3)                                    # candidate groups, packet classes, service classes
    win = np.array([0] * 40 + [1] * 40); riv = np.array([1] * 40 + [2] * 40)
    gam = np.zeros(80, dtype=int); pi = np.array([0] * 20 + [1] * 20 + [0] * 40); tau = np.full(80, 2)
    g1 = np.array([0.3] * 20 + [0.5] * 20 + [0.0] * 40); g2 = np.array([0.6] * 20 + [0.1] * 20 + [0.0] * 40)
    lut = policy.fit_degree_lut(ncls, shape, win, riv, (gam, pi, tau), g1, g2)
    assert lut.shape == (3, 3, 2, 2, 3)
    assert lut[0, 1, 0, 0, 2] == 2 and lut[0, 1, 0, 1, 2] == 1 and lut[1, 2, 0, 0, 2] == 0
    assert (lut[:, :, 1] == 0).all() and (lut[..., 0] == 0).all()  # unseen cells stay at degree 0


def test_tie_order_is_score_then_source_then_coordinate():
    c = Contract.random(0)
    c.tie_source = np.array([2, 0, 1, 0] * 4)
    c.tie_coord = np.array([5, 9, 0, 3, 1, 8, 2, 7, 4, 6, 10, 11, 12, 13, 14, 15])
    order = sorted(range(c.a.N), key=lambda j: (int(c.tie_source[j]), int(c.tie_coord[j])))
    assert list(np.argsort(c.tie_rank)) == order and sorted(c.tie_rank) == list(range(c.a.N))
    # equal scores resolve by the smaller source key, then by the smaller coordinate key
    cand = c.cand(0)
    s = np.zeros(len(cand), dtype=np.int64)
    top2 = certify.reference_topr(s, c.tie_of(0), 2)
    assert [int(cand[k]) for k in top2] == [j for j in order if j != 0][:2]
    # the manifest carries the two keys and the order survives a round trip
    d = Contract.from_json(c.to_json())
    assert list(d.tie_rank) == list(c.tie_rank) and "tie_source" in c.to_dict() and "tie_rank" not in c.to_dict()
    c.tie_coord = np.zeros(c.a.N, dtype=np.int64)                 # two tokens with the same (source, coordinate)
    with pytest.raises(ValueError, match="coincide"):
        c.tie_rank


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
