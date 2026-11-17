"""Training-side pieces that need no deep-learning framework: specification, schedule, bit allocation
and the six penalties (their formulas, on NumPy arrays)."""
import numpy as np
import pytest

from accord.model.spec import PAPER_TRAINING, SBESpec
from accord.train import penalties as P
from accord.train.bitalloc import allocate_bits
from accord.train.schedule import lr_at


def test_sbe_spec_matches_the_paper_size_and_lattice():
    s = SBESpec()
    assert 0.82e6 <= s.param_count() <= 0.86e6              # paper: 0.84M dense-equivalent parameters
    assert s.tokens() == (16, 128)                           # H in Z^{16 x 128}
    assert all(3 <= st.w_bits <= 6 for st in s.stages) and 3 <= s.mean_weight_bits() <= 6
    assert s.stages[-1].a_bits == s.anchor.H_BITS and not s.stages[-1].relu


def test_training_constants_are_the_papers():
    t = PAPER_TRAINING
    assert (t.epochs, t.warmup_epochs, t.batch_size, t.n_seeds) == (360, 18, 128, 5)
    assert (t.lr_start, t.lr_end, t.weight_decay) == (1e-3, 1e-5, 1e-4)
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
    need = 2 * (2 * 16 * 512 * 3)                            # 2 Gamma_2 at sigma = 0
    assert P.certifiability(scores_with_gap(need)) == 0.0
    assert P.certifiability(scores_with_gap(10 * need)) == 0.0
    tight, loose = P.certifiability(scores_with_gap(100)), P.certifiability(scores_with_gap(need // 2))
    assert tight > loose > 0.0 and tight <= 1.0
    assert P.certifiability(scores_with_gap(need // 2), t_target=0) > loose    # closing by q6 asks for a wider gap
    # sigma shrinks the bar
    assert P.certifiability(scores_with_gap(need // 2), sigma=4) < loose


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
