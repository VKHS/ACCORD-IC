"""Omission-bounded rescue (Eqs. 12-13): the integer bounds really bound the integer pipeline."""
import numpy as np

from accord import graph_int
from accord.contract import Contract
from accord.rescue import RescueBudget, omega_bound, rescue_predicate


def test_message_bound_omega_holds_for_every_relation():
    rng = np.random.default_rng(0)
    for seed in range(4):
        c = Contract.random(seed)
        for _ in range(300):
            i = int(rng.integers(0, c.a.N)); j = int(rng.integers(0, c.a.N))
            if i == j:
                continue
            p = rng.choice([-128, 127], c.a.DC)          # extreme payloads
            m = graph_int.relation_message(c, i, j, p)
            assert np.abs(m).max() <= c.omega[i]
        # the committed-message cap bounds a whole destination message (R_max relations)
        for i in range(c.a.N):
            cand = c.cand(i)
            members = rng.choice(cand, 2, replace=False)
            P = rng.choice([-128, 127], (c.a.N, c.a.DC))
            assert np.abs(graph_int.dest_message(c, i, members, P)).max() <= c.omega_bar[i]


def test_predicate_is_monotone_in_the_omission_budget():
    c = Contract.random(2)
    zB = np.zeros(c.ncls, dtype=np.int64); zB[1] = 3_000_000
    totals = [0, 10_000, 100_000, 400_000, 2_000_000, 10**8]
    verdicts = [rescue_predicate(c, zB, t) for t in totals]
    assert verdicts == sorted(verdicts, reverse=True)            # once it fails it stays failed
    assert verdicts[0] and not verdicts[-1]


def margin_between(c, lo_total, hi_total):
    """Base logits whose winner margin makes the predicate close at lo_total but not at hi_total."""
    m = 1
    while m < 10**13:
        zB = np.zeros(c.ncls, dtype=np.int64)
        zB[1] = m
        if rescue_predicate(c, zB, lo_total):
            return zB if not rescue_predicate(c, zB, hi_total) else None
        m = int(m * 1.01) + 1
    return None


def test_budget_admits_until_the_predicate_fails():
    c = Contract.random(2)
    tot = int(c.omega.sum())
    zB = margin_between(c, tot // 4, tot)
    assert zB is not None
    b = RescueBudget(c, zB)
    admitted = [b.admit(i) for i in range(c.a.N)]
    assert admitted[0] and not all(admitted)
    first_no = admitted.index(False)
    assert rescue_predicate(c, zB, b.total)                       # the admitted total always closes
    assert not b.would_admit(first_no)


def test_closed_predicate_keeps_the_winner_against_real_omissions():
    """G3 on the integer pipeline: whenever Eq. (13) holds for the rescued set, the winner of the
    frame with the full degree-2 relations equals the winner of the rescued frame, and the two
    quantities Eq. (12) composes are genuine bounds."""
    rng = np.random.default_rng(1)
    held = 0
    for trial in range(400):
        c = Contract.random(trial % 5, s_out=int(rng.integers(4, 9)), s_msg=int(rng.integers(6, 11)))
        N = c.a.N
        zB = rng.integers(-2000, 2000, c.ncls)
        a = int(np.argmax(zB))
        zB[a] += int(rng.integers(0, 4_000_000))                   # margins around the bound's scale
        P = rng.integers(-128, 128, (N, c.a.DC))
        full, rescued = {}, {}
        S = set(int(x) for x in rng.choice(N, int(rng.integers(0, N + 1)), replace=False))
        for i in range(N):
            two = tuple(int(x) for x in rng.choice(c.cand(i), 2, replace=False))
            full[i] = two
            rescued[i] = two[:1] if i in S else two
        z_full = zB + graph_int.correction(c, graph_int.messages(c, full, P))
        z_resc = zB + graph_int.correction(c, graph_int.messages(c, rescued, P))
        sum_omega = int(sum(c.omega[i] for i in S))
        # (i) the omission moves every winner-rival gap by at most Omega_{a,b}(sum omega_i)
        om = omega_bound(c, a, sum_omega)
        for b in range(c.ncls):
            if b != a:
                assert abs((z_full[a] - z_full[b]) - (z_resc[a] - z_resc[b])) <= om[b]
        # (ii) the whole correction moves the gap by at most Omega^all
        om_all = omega_bound(c, a, int(c.omega_bar.sum()))
        dz = z_resc - zB
        for b in range(c.ncls):
            if b != a:
                assert abs(dz[a] - dz[b]) <= om_all[b]
        if rescue_predicate(c, zB, sum_omega):
            held += 1
            assert int(np.argmax(z_resc)) == a == int(np.argmax(z_full))
    assert held > 20
