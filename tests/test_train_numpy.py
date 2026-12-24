"""Training-side pieces that need no deep-learning framework: specification, schedule, bit allocation
and the six penalties (their formulas, on NumPy arrays)."""
import numpy as np
import pytest

from accord.model.spec import PAPER_TRAINING, SBESpec
from accord import certify
from accord.train import penalties as P
from accord.train.bitalloc import allocate_bits
from accord.train.schedule import lr_at


def test_sbe_spec_matches_the_paper_size_and_lattice():
    s = SBESpec()
    assert 0.82e6 <= s.param_count() <= 0.86e6              # paper: 0.84M dense-equivalent parameters
    assert s.tokens() == (16, 128)                           # H in Z^{16 x 128}
    assert all(3 <= st.w_bits <= 6 for st in s.stages) and 1.43 <= s.bits_per_param() <= 1.45     # paper: 1.44
    assert s.stages[-1].a_bits == s.anchor.H_BITS and not s.stages[-1].relu


def test_training_constants_are_the_papers():
    t = PAPER_TRAINING
    assert (t.epochs, t.warmup_epochs, t.batch_size, t.n_seeds) == (360, 18, 128, 5)
    assert (t.lr_start, t.lr_end, t.weight_decay) == (1e-3, 1e-5, 1e-4)
    assert t.served_shares == (0.17, 0.05)                    # the paper's rates of requested destinations (Fig. 3)
    assert t.weights() == dict(certifiability=0.4, mode=0.2, envelope=0.3, bank_replay=0.1,
                               representation=0.1, calibration=0.2)


def test_lr_schedule():
    assert lr_at(0) == pytest.approx(1e-5) and lr_at(18) == pytest.approx(1e-3) and lr_at(360) == pytest.approx(1e-5)
    warm = [lr_at(e) for e in range(0, 19)]
    assert warm == sorted(warm)
    decay = [lr_at(e) for e in range(18, 361, 6)]
    assert decay == sorted(decay, reverse=True)
    assert lr_at(189) == pytest.approx((1e-3 + 1e-5) / 2)    # cosine midpoint
    with pytest.raises(ValueError):
        lr_at(361)


def test_bit_allocation():
    assert allocate_bits([1, 1, 1], [10, 10, 10], budget=3) == [3, 3, 3]
    assert allocate_bits([1, 1, 1], [10, 10, 10], budget=6) == [6, 6, 6]
    bits = allocate_bits([10.0, 1.0, 0.1], [100, 100, 100], budget=4.0)
    assert sum(b * 100 for b in bits) <= 4.0 * 300 and bits[0] >= bits[1] >= bits[2]
    with pytest.raises(ValueError):
        allocate_bits([1], [1, 2], budget=4)


def scores_with_gap(gap, B=2, N=16):
    s = -np.arange(N, dtype=float)[None, None, :] * gap * np.ones((B, N, 1))
    s[:, np.arange(N), np.arange(N)] = -1e9                  # the diagonal is not a candidate
    return s


def test_certifiability():
    q = k = np.full((2, 16, 16), 100)
    w = [float(P.score_widths(q, k, t)[0, 0, 0]) for t in range(4)]
    assert w == [e * (1600 + 1600) + 32 * e * e for e in (15, 7, 3, 1)]
    need = 2 * w[0]                                          # both scores at the boundary: beyond it the q6 prefixes close
    pen = lambda gap, **kw: P.certifiability(scores_with_gap(gap), q, k, **kw)              # noqa: E731
    assert pen(need) == 0.0 and pen(10 * need) == 0.0
    assert 1.0 >= pen(100) > pen(need / 2) > 0.0
    # one hinge per depth: the gap that closes after t planes leaves only the hinges of the smaller depths
    for t in (1, 2, 3):
        assert pen(2 * w[t], depths=(t,)) == 0.0 < pen(2 * w[t], depths=(t - 1,))
    parts = [pen(need / 4, depths=(t,)) for t in range(4)]
    assert parts == sorted(parts, reverse=True) and pen(need / 4) == pytest.approx(sum(parts) / 4)
    # the boundary is the one of the requested degree: between the second and the third score, or between the first and the second
    s = scores_with_gap(need)
    s[..., 0] = s[..., 1] + 1                                 # the first two almost tie
    two, one = P.certifiability(s, q, k, degrees=((2, 1.0),)), P.certifiability(s, q, k, degrees=((1, 1.0),))
    assert two == 0.0 < one and P.certifiability(s, q, k, degrees=((1, 0.17), (2, 0.05))) == pytest.approx(one * 0.17 / 0.22)
    # sigma shrinks scores and widths alike
    assert P.certifiability(scores_with_gap(need / 2) / 16, q, k, sigma=4) == pytest.approx(pen(need / 2), rel=0.01)


@pytest.mark.parametrize("sigma", [0, 4])
def test_a_gap_beyond_the_widths_of_the_penalty_closes(sigma):
    """What the penalty rewards is what the certifier tests: with a gap above the two widths at depth t, Eq. (6) holds after t
    uniformly disclosed planes, and the widths cover those of the intervals."""
    rng, a, seen = np.random.default_rng(3), P.ANCHOR, 0
    for _ in range(60):
        size = rng.choice((30, 120, 300))
        q = np.clip(np.rint(rng.normal(0, size, (a.N, a.DS))), -a.XBAR, a.XBAR - 1).astype(np.int64)
        k = np.clip(np.rint(rng.normal(0, size, (a.N, a.DS))), -a.XBAR, a.XBAR - 1).astype(np.int64)
        bias = np.zeros(a.N, dtype=np.int64)
        for t in range(a.DB):
            w = P.score_widths(q, k, t, sigma=sigma)
            for i in range(3):
                cand = np.array([j for j in range(a.N) if j != i])
                L, U = certify.bounds(q[i], k[cand], bias[cand], t, np.full(a.NCAND, t), a.DB, sigma)
                assert (U - L <= w[i, cand]).all()
                s = certify.scores(q[i], k[cand], bias[cand], sigma)
                order = np.argsort(-s, kind="stable")
                for r in (1, 2):
                    if s[order[r - 1]] - s[order[r]] > w[i, cand[order[r - 1]]] + w[i, cand[order]].max():
                        assert certify.closes(L, U, np.arange(a.NCAND), order[:r])[0]
                        seen += 1
    assert seen > 100


def test_mode():
    m = np.full(1000, 1e6)                                   # every frame confidently exits
    assert P.mode(m, theta=100.0, temperature=10.0, target_rate=1.0) == pytest.approx(0.0, abs=1e-9)
    assert P.mode(m, theta=100.0, temperature=10.0, target_rate=0.74) == pytest.approx(0.26 ** 2)
    assert P.mode(np.full(10, 100.0), theta=100.0, temperature=10.0, target_rate=0.5) == pytest.approx(0.0)


def test_envelope():
    x = np.array([1.0, -2.0, 3.0])
    assert P.envelope(x, x, x, x, q_lim=3.0, m_lim=3.0, dz_lim=3.0) == 0.0
    inside = P.envelope(x, x, x, x, q_lim=2.0, m_lim=3.0, dz_lim=3.0)
    assert inside > 0.0
    assert P.envelope(2 * x, 2 * x, 2 * x, 2 * x, q_lim=2.0, m_lim=3.0, dz_lim=3.0) > inside


def test_bank_replay():
    banks = np.eye(4)[np.arange(16) % 4]                     # source j sits in bank j mod 4
    w = np.zeros((1, 16, 16))
    w[0, 0, [1, 2]] = 1                                      # different banks: no conflict
    assert P.bank_replay(w, banks) == 0.0
    w[0, 0, [1, 5]] = 1                                      # same bank 1: one conflict in one of 16 destinations
    w[0, 0, 2] = 0
    assert P.bank_replay(w, banks) == pytest.approx(1 / 16)


def test_representation():
    assert P.representation([np.zeros(5), np.zeros((2, 2))]) == 0.0
    assert P.representation([np.full(4, 0.5)]) == pytest.approx(0.25)


def test_calibration():
    margin = np.array([1000.0, 1000.0, -1000.0, -1000.0])
    right = np.array([1.0, 1.0, 0.0, 0.0])
    aligned = P.calibration(margin, right, theta=0.0, temperature=10.0)
    flipped = P.calibration(margin, 1 - right, theta=0.0, temperature=10.0)
    assert aligned < 1e-3 and flipped > 5.0


def test_total_requires_matching_names():
    pen = dict(a=1.0, b=2.0)
    assert P.total(pen, dict(a=0.5, b=0.25)) == 1.0
    with pytest.raises(ValueError):
        P.total(pen, dict(a=1.0))


def test_sbe_spec_json_round_trip():
    from accord.model.spec import sbe_spec_from_json, sbe_spec_to_json
    spec = SBESpec()
    assert sbe_spec_from_json(sbe_spec_to_json(spec)) == spec
