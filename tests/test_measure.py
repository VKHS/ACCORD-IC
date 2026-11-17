import numpy as np
import pytest

from accord.measure import (counter_validation, energy_per_frame, initiation_interval_kfps,
                            latency_percentiles, retirement_report)


def test_energy_idle_subtracted_and_interpolated():
    t = np.linspace(0, 0.01, 101)                        # 10 ms at 10 kHz
    p = np.full_like(t, 3.0)                             # 3 W boundary power, 1 W idle
    e = energy_per_frame(t, p, [(0.001, 0.0015), (0.0021, 0.0034)], p_idle_w=1.0)
    assert e == pytest.approx([2.0 * 0.5, 2.0 * 1.3])    # mJ: 2 W for 0.5 ms and 1.3 ms
    ramp = energy_per_frame(t, 1.0 + 1000 * t, [(0.002, 0.004)], 1.0)
    assert ramp[0] == pytest.approx(1000 * (0.004**2 - 0.002**2) / 2 * 1e3)
    with pytest.raises(ValueError):
        energy_per_frame(t, p, [(0.009, 0.02)], 1.0)


def test_latency_percentiles_and_throughput():
    lat = np.arange(1, 10_001) / 10_000
    q = latency_percentiles(lat)
    assert q[99.0] >= np.percentile(lat, 99) and q[99.9] >= q[99.0]
    assert initiation_interval_kfps(31_000) == pytest.approx(6.4516, abs=1e-3)
    assert initiation_interval_kfps(34_700) == pytest.approx(5.764, abs=1e-3)


def test_counter_validation_recovers_a_known_relation():
    rng = np.random.default_rng(0)
    c = rng.uniform(0.2, 1.0, 500)
    r = 0.998 * c + rng.normal(0, 1e-3, 500)
    v = counter_validation(r, c)
    assert v["slope"] == pytest.approx(0.998, abs=5e-3) and v["r2"] > 0.999 and v["mape_pct"] < 1
    exact = counter_validation(c, c)
    assert exact["slope"] == pytest.approx(1.0) and exact["mape_pct"] == pytest.approx(0.0, abs=1e-9)


def test_retirement_report():
    ok = retirement_report([0, 100, 200], [70_000, 80_100, 79_000], [1, 1, 1])
    assert ok["exactly_once"] and ok["within_t_max"] and ok["violations"] == 0
    bad = retirement_report([0, 100], [80_001, 500], [1, 2])
    assert not bad["within_t_max"] and not bad["exactly_once"] and bad["violations"] == 2
