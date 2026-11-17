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


def test_reduce_run_recovers_a_constructed_trace(tmp_path):
    import json

    from accord.measure.reduce import main, reduce_run
    rng = np.random.default_rng(0)
    t = np.linspace(0, 1.0, 100_001)                              # 1 s at 100 kHz
    p = np.full_like(t, 2.5)                                      # 2.5 W boundary, 0.5 W idle -> 2 W of work
    starts = np.arange(100) * 0.009 + 0.01
    dur = 0.0002 + rng.uniform(0, 0.00019, 100)                   # 0.20-0.39 ms per frame: inside T_max = 0.40 ms
    frames = dict(t_start_s=starts, t_end_s=starts + dur, correct=(rng.random(100) < 0.93).astype(int),
                  t_issue_cycles=np.zeros(100), t_retire_cycles=dur * 200e6, retired_count=np.ones(100),
                  counter_mj=2.0 * dur * 1e3 * 1.01)
    rails = dict(t_s=t, p_w=p, p_idle_w=0.5)
    rep = reduce_run(frames, rails, ii_cycles=31_000)
    assert rep["energy_mj_mean"] == pytest.approx(2.0 * dur.mean() * 1e3, rel=1e-6)    # 2 W x mean duration (mJ)
    assert rep["latency_ms"]["p99"] >= np.percentile(dur * 1e3, 99)
    assert rep["edp99_mj_ms"] == pytest.approx(rep["energy_mj_mean"] * rep["latency_ms"]["p99"])
    assert rep["retirement"]["within_t_max"] and rep["retirement"]["exactly_once"]
    assert rep["counter_validation"]["slope"] == pytest.approx(1 / 1.01, rel=1e-6)
    assert rep["throughput_kfps"] == pytest.approx(6.4516, abs=1e-3) and 0.8 < rep["top1"] <= 1.0
    late = dict(frames, t_retire_cycles=np.where(np.arange(100) == 7, 80_001, frames["t_retire_cycles"]))
    assert reduce_run(late, rails)["retirement"]["violations"] == 1          # one frame past T_max is counted
    # optional sections are absent when their inputs are
    bare = reduce_run({k: frames[k] for k in ("t_start_s", "t_end_s")}, rails)
    assert set(bare) == {"frames", "energy_mj_mean", "latency_ms", "edp99_mj_ms"}
    # the command line reads the same records
    np.savez(tmp_path / "f.npz", **frames)
    np.savez(tmp_path / "r.npz", **rails)
    assert main(["--frames", str(tmp_path / "f.npz"), "--rails", str(tmp_path / "r.npz"),
                 "--out", str(tmp_path / "rep.json")]) == 0
    assert json.loads((tmp_path / "rep.json").read_text())["frames"] == 100
    with pytest.raises(ValueError):
        reduce_run(dict(t_start_s=[1.0], t_end_s=[1.0]), rails)


def test_reduce_run_adds_burst_stratified_intervals():
    from accord.measure.reduce import reduce_run
    rng = np.random.default_rng(1)
    t = np.linspace(0, 2.0, 200_001)
    rails = dict(t_s=t, p_w=np.full_like(t, 2.5), p_idle_w=0.5)
    n = 120
    starts = np.arange(n) * 0.0125 + 0.01
    dur = 0.0002 + rng.uniform(0, 0.00019, n)
    frames = dict(t_start_s=starts, t_end_s=starts + dur, burst=np.arange(n) // 10, stratum=(np.arange(n) // 60))
    rep = reduce_run(frames, rails, n_boot=300)
    iv = rep["intervals"]
    assert iv["bursts"] == 12 and iv["strata"] == 2
    for key, point in (("energy_mj_mean", rep["energy_mj_mean"]), ("latency_ms_p99", rep["latency_ms"]["p99"]),
                       ("edp99_mj_ms", rep["edp99_mj_ms"])):
        est, lo, hi = iv[key]
        assert est == pytest.approx(point) and lo <= est <= hi
    assert "intervals" not in reduce_run({k: v for k, v in frames.items() if k != "stratum"}, rails)
