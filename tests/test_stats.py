import math

import numpy as np
import pytest
from scipy import stats as sps

from accord import stats
from accord.stats import composites as comp


def test_paired_counts_and_difference():
    a = np.array([1, 1, 0, 0, 1, 0], bool); b = np.array([1, 0, 1, 0, 0, 0], bool)
    assert stats.paired_counts(a, b) == (2, 1, 6)
    d, s = stats.paired_difference(2, 1, 6)
    assert d == pytest.approx(1 / 6) and s == pytest.approx(math.sqrt((3 / 6 - (1 / 6) ** 2) / 6))
    with pytest.raises(ValueError):
        stats.paired_counts([1, 0], [1])


def test_proposition2_worked_examples():
    m = stats.tost(38, 38, 10_000)
    assert 100 * m.s == pytest.approx(0.087, abs=5e-4)
    assert 100 * m.threshold == pytest.approx(0.107, abs=5e-4)
    assert m.z_tost == pytest.approx(2.87, abs=5e-3) and m.p_tost_at_zero == pytest.approx(0.0021, abs=5e-5)
    assert m.power_at_zero == pytest.approx(0.78, abs=5e-3) and m.equivalent
    assert 100 * m.s_max == pytest.approx(0.152, abs=5e-4)
    assert 100 * m.ci90[1] == pytest.approx(0.143, abs=5e-4)
    u = stats.tost(120, 130, 10_000)
    assert 100 * u.s == pytest.approx(0.158, abs=5e-4) and u.s > u.s_max
    assert not u.equivalent and u.power_at_zero == 0.0
    assert [round(100 * x, 2) for x in u.ci95] == [-0.41, 0.21]
    assert [round(100 * x, 2) for x in u.ci90] == [-0.36, 0.16]


def test_equivalence_is_impossible_above_s_max():
    # any discordance count whose s exceeds margin / z can never be declared equivalent
    for n01, n10 in [(300, 300), (150, 150), (125, 125), (500, 505)]:
        r = stats.tost(n01, n10, 10_000)
        if r.s > r.s_max:
            assert not r.equivalent and r.threshold < 0


def test_tost_power_formula_by_simulation():
    rng = np.random.default_rng(0)
    n, p = 10_000, 0.0076                       # 76 expected discordances, true difference zero
    draws = rng.multinomial(n, [p / 2, p / 2, 1 - p], size=20_000)
    hit = np.mean([stats.tost(int(a), int(b), n).equivalent for a, b, _ in draws])
    assert hit == pytest.approx(stats.tost(38, 38, n).power_at_zero, abs=0.02)


@pytest.mark.parametrize("n01,n10", [(5, 1), (20, 11), (38, 38), (3, 0), (100, 130), (1, 1)])
def test_mcnemar_matches_scipy_exact_test(n01, n10):
    p = sps.binomtest(min(n01, n10), n01 + n10, 0.5).pvalue
    assert 10 ** stats.mcnemar_exact_log10p(n01, n10) == pytest.approx(min(1.0, p), rel=1e-9)


def test_mcnemar_survives_tiny_p_values():
    assert stats.mcnemar_exact_log10p(1085, 195) < -80          # Table 5: p < 1e-80 without underflow
    assert stats.mcnemar_exact_log10p(0, 0) == 0.0


def test_zero_event_bound():
    for n in (1e4, 6.4e6, 8e7):
        u = stats.clopper_pearson_zero_event_ucb(n)
        assert (1 - u) ** n == pytest.approx(0.0125, rel=1e-3)       # P(zero events | rate = UCB) = alpha
        assert u == pytest.approx(stats.ucb_rule_of_n(n), rel=1e-3)
    assert stats.ucb_rule_of_n(1.0) == pytest.approx(4.382, abs=1e-3)
    with pytest.raises(ValueError):
        stats.clopper_pearson_zero_event_ucb(0)


def test_bootstrap_is_deterministic_stratified_and_covers():
    rng = np.random.default_rng(3)
    nb, per = 40, 25
    burst = np.repeat(np.arange(nb), per); stratum = np.repeat(np.arange(nb) % 4, per)
    offs = rng.normal(0, 0.5, nb)
    x = 10 + offs[burst] + rng.normal(0, 1, nb * per)
    a = stats.burst_stratified_bootstrap(x, burst, stratum, np.mean, n_boot=400, seed=1)
    b = stats.burst_stratified_bootstrap(x, burst, stratum, np.mean, n_boot=400, seed=1)
    assert a == b and a[1] < a[0] < a[2] and a[0] == pytest.approx(x.mean())
    # burst resampling is wider than frame resampling when bursts are correlated
    frames = stats.burst_stratified_bootstrap(x, np.arange(len(x)), stratum, np.mean, n_boot=400, seed=1)
    assert (a[2] - a[1]) > (frames[2] - frames[1])
    p99 = stats.burst_stratified_bootstrap(x, burst, stratum, lambda v: np.percentile(v, 99), n_boot=200, seed=2)
    assert p99[1] <= p99[0] <= p99[2]
    with pytest.raises(ValueError):
        stats.burst_stratified_bootstrap(x, burst[:-1], stratum, np.mean)


def test_composites():
    assert comp.edp99(0.35, 0.158) == pytest.approx(0.0553)
    assert comp.reduction_pct(0.35, 0.57) == pytest.approx(-38.596, abs=1e-3)
    assert comp.log_share(0.614, 0.490) == pytest.approx(0.684, abs=1e-3)
    u = comp.utilization_sigma(31.1e3, 47.6e3, 75, 46)
    assert u == pytest.approx((31.1e3 / 70560 + 47.6e3 / 141120 + 75 / 360 + 46 / 216) / 4)
    assert comp.ar(93.0, u) * comp.aedp(0.055, u) == pytest.approx(93.0 * 0.055)      # AR * AEDP = Top1 * EDP99
