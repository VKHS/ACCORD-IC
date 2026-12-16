"""GNNACC PS side: driver, emulated overlay, sanity script (no board, no PYNQ needed).

The driver talks to the emulated overlay of gnnacc/pynq/gnnacc_emulated.py, whose IP is the
bit-exact model of gnnacc_ref.py (itself checked against the C++ kernel in test_gnnacc_hls.py).
What is checked here is the PS side: register resolution for every pointer naming the HLS flow
produces, the call protocol (pointers, cache maintenance, start/done, status decoding), errors
raised instead of stale outputs, buffer-size checks, timeouts, and the sanity script.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
PYNQ_DIR = ROOT / "gnnacc" / "pynq"
sys.path.insert(0, str(PYNQ_DIR))

import gnnacc_ref as ref  # noqa: E402
from gnnacc_emulated import EmulatedIP, EmulatedOverlay, allocate  # noqa: E402
from gnnacc_pynq_driver import GNNACCDriver, GNNACCError, check_buffer_sizes, qbits_from_bitfile  # noqa: E402


def problem(rng, n=40, fi=24, fo=20, deg=5):
    d = rng.integers(0, deg + 1, size=n)
    rp = np.concatenate([[0], np.cumsum(d)])
    E = int(rp[-1])
    ci = rng.integers(0, n, size=E)
    av = rng.integers(-128, 128, size=E)
    X = rng.integers(-128, 128, size=(n, fi))
    W = rng.integers(-128, 128, size=(fo, fi))
    return rp, ci, av, X, W


def buffers(rp, ci, av, X, W, out_len):
    b = dict(row_ptr=allocate(shape=rp.shape, dtype=np.uint32), col_idx=allocate(shape=(max(1, ci.size),), dtype=np.uint32),
             adj_val=allocate(shape=(max(1, av.size),), dtype=np.int8), x_dense=allocate(shape=(X.size,), dtype=np.int8),
             W=allocate(shape=(W.size,), dtype=np.int8), out=allocate(shape=(out_len,), dtype=np.int32))
    b["row_ptr"][:] = rp
    b["col_idx"][:ci.size] = ci
    b["adj_val"][:av.size] = av
    b["x_dense"][:] = X.reshape(-1)
    b["W"][:] = W.reshape(-1)
    return b


@pytest.mark.parametrize("naming", ["split12", "split01", "single64"])
@pytest.mark.parametrize("q", [1, 4, 8])
def test_dense_and_sparse_layers_match_the_reference_for_every_register_naming(naming, q):
    rng = np.random.default_rng(q)
    rp, ci, av, X, W = problem(rng)
    n, fi, fo, E = X.shape[0], X.shape[1], W.shape[0], int(rp[-1])
    ol = EmulatedOverlay(qbits=q, naming=naming)
    acc = GNNACCDriver(ol, "gnnacc_0", allocator=allocate)
    r = acc.clear_state()
    assert (r.qbits, r.revision, acc.qbits) == (q, 1, q) and "CLEARED" in r.flags
    b = buffers(rp, ci, av, X, W, n * fo)
    shape = dict(num_nodes=n, num_edges=E, f_in=fi, f_out=fo, x_stride=fi, w_stride=fi, out_stride=fo)
    r = acc.run_dense(**shape, **{k: b[k] for k in ("row_ptr", "col_idx", "adj_val", "x_dense", "W", "out")},
                      profile_enable=1)
    assert r.ok and r.name == "ST_SUCCESS" and "COMPUTED" in r.flags
    assert r.profile == {"tiles": 2, "proj_iters": 2 * n * fi, "agg_iters": 2 * E, "load_iters": fo * fi + n + 1 + E}
    assert np.array_equal(np.asarray(b["out"]).reshape(n, fo), ref.layer_dense(rp, ci, av, X, W, q))

    Xs = np.where(rng.random(X.shape) < 0.7, 0, X)
    xr = np.concatenate([[0], np.cumsum((Xs != 0).sum(1))])
    rows, cols = np.nonzero(Xs)
    sx = dict(x_row_ptr=allocate(shape=xr.shape, dtype=np.int32), x_col_idx=allocate(shape=(max(1, cols.size),), dtype=np.int32),
              x_val=allocate(shape=(max(1, cols.size),), dtype=np.int8))
    sx["x_row_ptr"][:] = xr
    sx["x_col_idx"][:cols.size] = cols
    sx["x_val"][:cols.size] = Xs[rows, cols]
    r = acc.run_sparse(num_nodes=n, num_edges=E, x_nnz=int(xr[-1]), f_in=fi, f_out=fo, w_stride=fi, out_stride=fo,
                       row_ptr=None, col_idx=None, adj_val=None, W=None, out=b["out"], load_w=0, load_adj=0, **sx)
    assert r.ok
    want = ref.layer_sparse(rp, ci, av, xr, cols, Xs[rows, cols], W, n, q)
    assert np.array_equal(np.asarray(b["out"]).reshape(n, fo), want)


def test_errors_raise_instead_of_returning_a_stale_output():
    rng = np.random.default_rng(3)
    rp, ci, av, X, W = problem(rng)
    n, fi, fo, E = X.shape[0], X.shape[1], W.shape[0], int(rp[-1])
    acc = GNNACCDriver(EmulatedOverlay(qbits=8), allocator=allocate)
    acc.clear_state()
    b = buffers(rp, ci, av, X, W, n * fo)
    shape = dict(num_nodes=n, num_edges=E, f_in=fi, f_out=fo, x_stride=fi, w_stride=fi, out_stride=fo)
    with pytest.raises(GNNACCError) as e:          # nothing loaded
        acc.run_dense(**shape, row_ptr=None, col_idx=None, adj_val=None, x_dense=b["x_dense"], W=None, out=b["out"],
                      load_w=0, load_adj=0)
    assert e.value.result.name == "ST_ERR_W_NOT_LOADED"
    r = acc.run_dense(**shape, row_ptr=None, col_idx=None, adj_val=None, x_dense=b["x_dense"], W=None, out=b["out"],
                      load_w=0, load_adj=0, check=False)
    assert not r.ok and "MISSING_W" in r.flags
    bad_rp = rp.copy()
    bad_rp[0] = 1
    b["row_ptr"][:] = bad_rp
    with pytest.raises(GNNACCError) as e:
        acc.run_dense(**shape, **{k: b[k] for k in ("row_ptr", "col_idx", "adj_val", "x_dense", "W", "out")})
    assert e.value.result.name == "ST_ERR_CSR_A_INVALID"


def test_load_only_calls_and_cache_reuse():
    rng = np.random.default_rng(4)
    rp, ci, av, X, W = problem(rng)
    n, fi, fo, E = X.shape[0], X.shape[1], W.shape[0], int(rp[-1])
    acc = GNNACCDriver(EmulatedOverlay(qbits=4), allocator=allocate)
    acc.clear_state()
    b = buffers(rp, ci, av, X, W, n * fo)
    r = acc.load(num_nodes=n, num_edges=E, f_in=fi, f_out=fo, W=b["W"], x_dense=b["x_dense"], out=b["out"])
    assert r.ok and "COMPUTE_SKIPPED" in r.flags and "MISSING_ADJ" in r.flags
    r = acc.load(num_nodes=n, num_edges=E, f_in=fi, f_out=fo, row_ptr=b["row_ptr"], col_idx=b["col_idx"],
                 adj_val=b["adj_val"], x_dense=b["x_dense"], out=b["out"])
    assert r.ok and "COMPUTED" in r.flags                  # both caches valid now: the IP computes
    assert np.array_equal(np.asarray(b["out"]).reshape(n, fo), ref.layer_dense(rp, ci, av, X, W, 4))


def test_buffer_sizes_and_widths_are_checked_before_the_ip_is_started():
    rng = np.random.default_rng(5)
    rp, ci, av, X, W = problem(rng)
    n, fi, fo, E = X.shape[0], X.shape[1], W.shape[0], int(rp[-1])
    ol = EmulatedOverlay(qbits=8)
    acc = GNNACCDriver(ol, allocator=allocate)
    acc.clear_state()
    calls_before = ol.gnnacc_0.calls
    b = buffers(rp, ci, av, X, W, n * fo - 1)                       # out one element short
    shape = dict(num_nodes=n, num_edges=E, f_in=fi, f_out=fo, x_stride=fi, w_stride=fi, out_stride=fo)
    with pytest.raises(ValueError, match="out"):
        acc.run_dense(**shape, **{k: b[k] for k in ("row_ptr", "col_idx", "adj_val", "x_dense", "W", "out")})
    b = buffers(rp, ci, av, X, W, n * fo)
    b["row_ptr"] = allocate(shape=rp.shape, dtype=np.int64)        # 8-byte indices
    with pytest.raises(ValueError, match="row_ptr"):
        acc.run_dense(**shape, **{k: b[k] for k in ("row_ptr", "col_idx", "adj_val", "x_dense", "W", "out")})
    assert ol.gnnacc_0.calls == calls_before                          # the IP never ran
    # strides: x_dense must hold (N-1)*x_stride + f_in elements
    with pytest.raises(ValueError, match="x_dense"):
        check_buffer_sizes(x_format=0, load_w=0, load_adj=0, num_nodes=n, num_edges=E, x_nnz=0, f_in=fi, f_out=fo,
                           x_stride=fi + 4, w_stride=fi, out_stride=fo, row_ptr=None, col_idx=None, adj_val=None,
                           x_dense=np.zeros(n * fi, np.int8), x_row_ptr=None, x_col_idx=None, x_val=None, W=None,
                           out=np.zeros(n * fo, np.int32), status_out=np.zeros(16, np.int32))


def test_flush_before_start_and_invalidate_after():
    events = []

    class Spy(np.ndarray):
        pass

    rng = np.random.default_rng(6)
    rp, ci, av, X, W = problem(rng, n=8, fi=4, fo=4)
    n, fi, fo, E = 8, 4, 4, int(rp[-1])
    ol = EmulatedOverlay(qbits=8)
    acc = GNNACCDriver(ol, allocator=allocate)
    acc.clear_state()
    b = buffers(rp, ci, av, X, W, n * fo)
    for k, buf in b.items():
        buf.flush = (lambda k=k: events.append(("flush", k)))
        buf.invalidate = (lambda k=k: events.append(("invalidate", k)))
    ip = ol.gnnacc_0
    real_write = ip.write
    ip.write = lambda off, v: (events.append(("start", "")) if off == 0 and v & 1 else None, real_write(off, v))[1]
    acc.run_dense(num_nodes=n, num_edges=E, f_in=fi, f_out=fo, x_stride=fi, w_stride=fi, out_stride=fo,
                  **{k: b[k] for k in ("row_ptr", "col_idx", "adj_val", "x_dense", "W", "out")})
    start = events.index(("start", ""))
    flushed = {k for (e, k) in events[:start] if e == "flush"}
    assert flushed == set(b)                                         # every buffer, the output too
    assert ("invalidate", "out") in events[start:]


def test_wait_times_out_when_the_ip_never_finishes():
    ol = EmulatedOverlay(qbits=8)
    acc = GNNACCDriver(ol, allocator=allocate, timeout_s=0.05)
    ol.gnnacc_0._run = lambda: setattr(ol.gnnacc_0, "_ctrl", 0)     # stuck: never done, never idle
    with pytest.raises(TimeoutError):
        acc.clear_state()


def test_original_register_naming_and_result_fields_still_work():
    # The notebook used acc.ip.register_map, RunResult.status0 and RunResult.status_words.
    acc = GNNACCDriver(EmulatedOverlay(qbits=8, naming="split12"), allocator=allocate)
    assert hasattr(acc.ip.register_map, "out_r_1") and acc._regs["out"] == ("out_r_1", "out_r_2")
    r = acc.clear_state()
    assert r.status0 == 0 and r.status_words.shape == (8,)


def test_q1_identity_weights_are_not_an_identity():
    # At Q=1 every stored 0 becomes +1, so the 'identity W' trick of aggregation-only mode breaks.
    X = np.array([[3, -2, 0, 1]])
    I = np.eye(4, dtype=np.int64)
    rp, ci, av = np.array([0, 1]), np.array([0]), np.array([1])
    assert np.array_equal(ref.layer_dense(rp, ci, av, X, I, 8), X)
    assert not np.array_equal(ref.layer_dense(rp, ci, av, X, I, 1), np.sign(X + 0.5))


def test_qbits_from_bitfile():
    assert qbits_from_bitfile("gnnacc_q4.bit") == 4
    assert qbits_from_bitfile("/x/gnnacc_q8_v16.bit") == 8
    assert qbits_from_bitfile("gat_all.bit") is None


@pytest.mark.parametrize("q", [1, 8])
def test_sanity_script_passes_against_the_emulated_overlay(tmp_path, q):
    r = subprocess.run([sys.executable, str(PYNQ_DIR / "gnnacc_ultra96_sanity.py"), "--emulate", "--qbits", str(q),
                        "--trials", "2", "--nodes", "33", "--fin", "17", "--fout", "18", "--json", str(tmp_path / "s.json")],
                       capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS" in r.stdout and "emulated IP" in r.stdout
    import json
    s = json.loads((tmp_path / "s.json").read_text())
    assert s["failures"] == [] and s["qbits"] == q and s["emulated"] is True


def test_sanity_script_accepts_the_documented_overlay_options(tmp_path):
    r = subprocess.run([sys.executable, str(PYNQ_DIR / "gnnacc_ultra96_sanity.py"), "--emulate", "--overlay_dir", ".",
                        "--overlay", "gnnacc_q2.bit", "--trials", "1"], capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Q=2" in r.stdout


# ------------------------------------------------------------------ older bitstreams (revision 0)
def test_driver_works_with_a_bitstream_built_from_the_original_sources():
    # legacy=True reproduces the original kernel (checked call for call against it); its IP
    # rejects NULL A/W pointers even when unused, reports no Q bits and has no load-time CSR check.
    rng = np.random.default_rng(8)
    rp, ci, av, X, W = problem(rng)
    n, fi, fo, E = X.shape[0], X.shape[1], W.shape[0], int(rp[-1])
    ol = EmulatedOverlay(qbits=8, legacy=True)
    acc = GNNACCDriver(ol, allocator=allocate)
    r = acc.clear_state()
    assert r.revision == 0 and r.qbits == 0 and acc.revision == 0 and acc.qbits is None
    b = buffers(rp, ci, av, X, W, n * fo)
    shape = dict(num_nodes=n, num_edges=E, f_in=fi, f_out=fo, x_stride=fi, w_stride=fi, out_stride=fo)
    acc.run_dense(**shape, **{k: b[k] for k in ("row_ptr", "col_idx", "adj_val", "x_dense", "W", "out")})
    X2 = rng.integers(-128, 128, size=X.shape)
    b["x_dense"][:] = X2.reshape(-1)
    r = acc.run_dense(**shape, row_ptr=None, col_idx=None, adj_val=None, x_dense=b["x_dense"], W=None,
                      out=b["out"], load_w=0, load_adj=0)   # NULLs replaced by a dummy for this IP
    assert r.ok and r.profile is None
    assert np.array_equal(np.asarray(b["out"]).reshape(n, fo), ref.layer_dense(rp, ci, av, X2, W, 8))
    with pytest.raises(GNNACCError):                         # a NULL that the call reads stays NULL
        acc.run_dense(**shape, row_ptr=None, col_idx=None, adj_val=None, x_dense=b["x_dense"], W=None,
                      out=b["out"], load_w=1, load_adj=0)


# ------------------------------------------------------------------ GAT aggregation module
import gat_pl  # noqa: E402


def gat_inputs(rng, B=6, k=4, f=16):
    n = 16 * B
    src = np.repeat(np.arange(n), k)
    dst = np.concatenate([rng.choice(np.setdiff1d(np.arange(16), [i % 16]), k, replace=False) + 16 * (i // 16)
                          for i in range(n)])
    Wh = rng.normal(0, 1.3, size=(n, f))
    e = rng.normal(0, 1, size=src.size)
    alpha = np.exp(e)
    den = np.zeros(n)
    np.add.at(den, src, alpha)
    alpha = alpha / den[src]
    return n, src, dst, Wh, alpha


@pytest.mark.parametrize("q", [2, 4, 8])
def test_gat_aggregation_on_the_pl_is_the_quantised_weighted_sum(q):
    rng = np.random.default_rng(q)
    n, src, dst, Wh, alpha = gat_inputs(rng)
    acc = GNNACCDriver(EmulatedOverlay(qbits=q), allocator=allocate)
    acc.clear_state()
    agg = gat_pl.GATAggregatorPL(acc, allocate, max_nodes=1024, max_edges=16384)
    agg.set_graph(src, dst, n)
    for head in range(3):                       # W loaded once, adjacency values per head
        Wh_h = Wh * (head + 1)
        h = agg.aggregate(Wh_h, alpha)
        indptr, indices, order = gat_pl.csr_from_edges(src, dst, n)
        assert np.allclose(h, gat_pl.aggregate_reference(indptr, indices, alpha[order], Wh_h, q), rtol=0, atol=1e-6)
        exact = np.zeros_like(Wh_h)
        np.add.at(exact, src, alpha[:, None] * Wh_h[dst])
        s = np.abs(Wh_h).max() / ref.qmax(q)
        # Worst case of the two roundings, with Wh/s = Wq + e_w, alpha*QMAX = aq + e_a, |e| <= 1/2 and
        # every row of alpha summing to 1 (so sum_j aq <= QMAX + deg/2):
        #   |h - exact| <= (s/QMAX) * sum_j (|aq e_w| + |e_a Wq| + |e_a e_w|)
        #               <= s * (1/2 + deg/2 + deg/(2 QMAX))
        deg = 4
        bound = s * (0.5 + 0.5 * deg + 0.5 * deg / ref.qmax(q))
        assert np.max(np.abs(h - exact)) <= bound + 1e-9
    assert agg.stats["calls"] == 3 and agg.stats["errors"] == 0
    assert acc.ip.model.cached_f_in == 16      # W stayed in the IP's cache


def test_gat_aggregation_refuses_q1_and_unknown_q():
    acc = GNNACCDriver(EmulatedOverlay(qbits=1), allocator=allocate)
    acc.clear_state()
    with pytest.raises(ValueError, match="Q >= 2"):
        gat_pl.GATAggregatorPL(acc, allocate, max_nodes=64, max_edges=256)
    old = GNNACCDriver(EmulatedOverlay(qbits=8, legacy=True), allocator=allocate)
    old.clear_state()
    with pytest.raises(ValueError, match="Q bits unknown"):
        gat_pl.GATAggregatorPL(old, allocate, max_nodes=64, max_edges=256)
    agg = gat_pl.GATAggregatorPL(old, allocate, max_nodes=64, max_edges=256, qbits=8)   # stated explicitly
    rng = np.random.default_rng(1)
    n, src, dst, Wh, alpha = gat_inputs(rng, B=2)
    agg.set_graph(src, dst, n)
    assert agg.aggregate(Wh, alpha).shape == (n, 16)
    with pytest.raises(ValueError, match="exceeds the buffers"):
        agg.set_graph(np.zeros(300, int), np.zeros(300, int), 10)


def test_gat_aggregation_surfaces_ip_errors():
    rng = np.random.default_rng(2)
    n, src, dst, Wh, alpha = gat_inputs(rng, B=2)
    acc = GNNACCDriver(EmulatedOverlay(qbits=8), allocator=allocate)
    acc.clear_state()
    agg = gat_pl.GATAggregatorPL(acc, allocate, max_nodes=64, max_edges=256)
    agg.set_graph(src, dst, n)
    agg.aggregate(Wh, alpha)
    agg.rp[0] = 5                                # corrupt the CSR behind the aggregator's back
    with pytest.raises(GNNACCError):
        agg.aggregate(Wh, alpha)
    assert agg.stats["errors"] == 1


# ------------------------------------------------------------------ board health
def test_board_health_reads_a_sysfs_tree(tmp_path):
    import gnnacc_health as gh
    (tmp_path / "sys/class/thermal/thermal_zone0").mkdir(parents=True)
    (tmp_path / "sys/class/thermal/thermal_zone0/temp").write_text("71250\n")
    (tmp_path / "sys/class/thermal/thermal_zone0/type").write_text("cpu-thermal\n")
    d = tmp_path / "sys/bus/iio/devices/iio:device0"
    d.mkdir(parents=True)
    (d / "name").write_text("xilinx-ams\n")
    (d / "in_temp7_raw").write_text("40000\n")
    (d / "in_temp7_scale").write_text("2\n")
    (d / "in_temp7_offset").write_text("-500\n")
    for i, cur in enumerate((399999, 1199999)):
        c = tmp_path / f"sys/devices/system/cpu/cpu{i}/cpufreq"
        c.mkdir(parents=True)
        (c / "scaling_cur_freq").write_text(f"{cur}\n")
        (c / "cpuinfo_max_freq").write_text("1199999\n")
    (tmp_path / "proc").mkdir()
    (tmp_path / "proc/meminfo").write_text("MemTotal: 2048000 kB\nMemAvailable: 512000 kB\nSwapFree: 0 kB\n")
    (tmp_path / "proc/loadavg").write_text("1.50 1.20 1.00 2/100 1234\n")
    h = gh.board_health(str(tmp_path))
    assert h["temps_c"]["thermal:cpu-thermal"] == pytest.approx(71.25)
    assert h["temps_c"]["iio:xilinx-ams:in_temp7"] == pytest.approx(79.0)
    assert h["cpu_throttled"] is True
    row = gh.flat(h)
    assert row["temp_max_c"] == pytest.approx(79.0) and row["cpu_mhz_min"] == pytest.approx(400.0, abs=0.01)
    assert row["mem_MemAvailable_mb"] == pytest.approx(500.0) and row["load1"] == 1.5
    assert gh.board_health(str(tmp_path / "missing")) == {"temps_c": {}, "cpu_mhz": {}, "cpu_throttled": False,
                                                           "mem_mb": {}, "loadavg": None}


def test_gat_aggregation_verification_catches_a_silent_pl_fault():
    """A wrong output word with status 0 (what a timing failure looks like) is invisible to the
    status check and is caught only by comparing with the bit-exact model (verify=True)."""
    rng = np.random.default_rng(7)
    n, src, dst, Wh, alpha = gat_inputs(rng)
    acc = GNNACCDriver(EmulatedOverlay(qbits=8), allocator=allocate)
    acc.clear_state()
    agg = gat_pl.GATAggregatorPL(acc, allocate, max_nodes=1024, max_edges=16384)
    agg.set_graph(src, dst, n)
    agg.aggregate(Wh, alpha, verify=True)
    assert agg.last_mismatch == 0

    def corrupt(out, status):
        out[17] += 1 << 12
    acc.ip.fault = corrupt
    agg.aggregate(Wh, alpha)                     # unverified: the wrong value passes silently
    assert agg.stats["errors"] == 0
    agg.aggregate(Wh, alpha, verify=True)
    assert agg.last_mismatch == 1 and agg.stats["mismatch_words"] == 1
