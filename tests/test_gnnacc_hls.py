"""GNNACC HLS kernel: C simulation, Python model equivalence, mutation tests.

The GNNACC kernel (gnnacc/hls) is Vitis HLS C++ that uses ap_int. Here it is compiled with g++
against an ap_int.h taken from GNNACC_AP_INCLUDE, or $XILINX_HLS/include, or skipped when neither
is set. What runs:

  * the three testbenches for every Q in {1, 2, 4, 8}, compiled as C simulation does and as C
    synthesis does (validation passes compiled out);
  * a randomized differential test: long call sequences (loads, reuse, sparse and dense X,
    malformed CSR, shape mismatches, null pointers, aborts, profiling) run through the C++
    kernel (tb_case_runner) and through the Python model pynq/gnnacc_ref.py, which must agree
    on every output word and every status word;
  * the kernel mutants of gnnacc/hls/mutation_test.py (a sample; GNNACC_FULL_MUTATION=1 runs all).

The config-file check (gen_hls_configs.py --check) needs no ap_int and always runs.
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
GHLS = ROOT / "gnnacc" / "hls"
sys.path.insert(0, str(ROOT / "gnnacc" / "pynq"))
import gnnacc_ref as ref  # noqa: E402


def ap_include() -> Path | None:
    for cand in (os.environ.get("GNNACC_AP_INCLUDE"),
                 os.path.join(os.environ["XILINX_HLS"], "include") if os.environ.get("XILINX_HLS") else None):
        if cand and (Path(cand) / "ap_int.h").is_file():
            return Path(cand)
    return None


AP = ap_include()
needs_ap = pytest.mark.skipif(AP is None or shutil.which("g++") is None,
                              reason="g++ and ap_int.h (GNNACC_AP_INCLUDE or XILINX_HLS) needed")


def test_hls_configs_are_generated_and_follow_the_documented_layout():
    r = subprocess.run([sys.executable, str(GHLS / "gen_hls_configs.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    cfgs = sorted(GHLS.glob("hls_config*.cfg"))
    assert len(cfgs) == 21
    for c in cfgs:
        lines = [l for l in c.read_text().splitlines() if l and not l.startswith("#")]
        assert lines[0].startswith("part=") and lines[1] == "[hls]", c.name   # part is a general v++ option
        for key in ("syn.top=gnnacc", "syn.file=gnnacc_gcn_qbits_channels.cpp", "tb.file=tb_ref.hpp"):
            assert key in lines, (c.name, key)
        tbs = [l.split("=", 1)[1] for l in lines if l.startswith("tb.file=") and l.endswith(".cpp")]
        assert len(tbs) == 1 and (GHLS / tbs[0]).is_file(), c.name


def test_csim_work_dirs_never_collide_with_the_ip_work_dirs():
    # run_sweep_csim.sh deletes its work dirs before each run; the overlay build reads IP from
    # gnnacc_q<Q>/ (run_csynth_all_q.sh). The two sets of names must not overlap.
    text = (GHLS / "run_sweep_csim.sh").read_text()
    prefixes = [l.split('WORK_PREFIX="')[1].split('"')[0] for l in text.splitlines() if 'WORK_PREFIX="' in l]
    assert prefixes and all(p != "gnnacc_q" for p in prefixes), prefixes
    assert 'work_dir "gnnacc_q${q}"' in (GHLS / "run_csynth_all_q.sh").read_text()


# ------------------------------------------------------------------------- C simulation
@needs_ap
@pytest.mark.parametrize("mode", ["csim", "synth"])
def test_testbenches_pass_for_every_q(tmp_path, mode):
    r = subprocess.run(["make", "-C", str(GHLS), "csim", f"BUILD={tmp_path}", f"AP_INCLUDE={AP}", f"MODES={mode}",
                        "-j2"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    lines = [l for l in r.stdout.splitlines() if l.startswith("tb_")]
    assert len(lines) == 12 and all("PASS" in l for l in lines), "\n".join(lines)


# ------------------------------------------------------------------------- differential test
def _pack_calls(calls) -> bytes:
    out = [b"GNAC", struct.pack("<II", 1, len(calls))]
    scal = ("x_format", "load_w", "load_adj", "clear_state", "debug_level", "profile_enable", "abort_flag",
            "num_nodes", "num_edges", "x_nnz", "f_in", "f_out", "x_stride", "w_stride", "out_stride")
    arrs = (("row_ptr", "<i4"), ("col_idx", "<i4"), ("adj_val", "<i1"), ("x_dense", "<i1"),
            ("x_row_ptr", "<i4"), ("x_col_idx", "<i4"), ("x_val", "<i1"), ("W", "<i1"))
    for c in calls:
        out.append(struct.pack("<15i", *[int(c.get(k, 0)) for k in scal]))
        for name, dt in arrs:
            a = c.get(name)
            if a is None:
                out.append(struct.pack("<i", -1))
            else:
                a = np.asarray(a).astype(dt)
                out.append(struct.pack("<i", a.size) + a.tobytes())
        out.append(struct.pack("<iii", -1 if c.get("out_len") is None else c["out_len"], c.get("out_fill", 0),
                               1 if c.get("with_status", True) else 0))
    return b"".join(out)


def _random_csr(rng, n, max_deg, n_cols, lo=-128, hi=127):
    deg = rng.integers(0, max_deg + 1, size=n)
    rp = np.concatenate([[0], np.cumsum(deg)]).astype(np.int64)
    ci = rng.integers(0, max(1, n_cols), size=int(rp[-1]))
    va = rng.integers(lo, hi + 1, size=int(rp[-1]))
    return rp, ci, va


def _call_sequence(rng, qbits: int, n_calls: int = 36):
    """A random but mostly well-formed sequence that walks through the kernel's states."""
    calls = []
    st = {"n": 0, "e": 0, "fi": 0, "fo": 0, "ws": 0, "A": None, "W": None}

    def shapes():
        n = int(rng.integers(1, 48))
        fi = int(rng.integers(1, 64))
        fo = int(rng.integers(1, 64))
        return n, fi, fo, fi + int(rng.integers(0, 4)), fi + int(rng.integers(0, 4)), fo + int(rng.integers(0, 4))

    def base(n, fi, fo, xs, ws, os_):
        return dict(num_nodes=n, f_in=fi, f_out=fo, x_stride=xs, w_stride=ws, out_stride=os_,
                    out_len=n * os_, out_fill=int(rng.integers(-1000, 1000)),
                    profile_enable=int(rng.integers(0, 2)), debug_level=int(rng.integers(0, 3)))

    calls.append(dict(clear_state=1, out_len=1))
    for _ in range(n_calls):
        action = rng.choice(["load_both", "compute", "compute_sparse", "reload_w", "bad_a", "bad_x",
                             "shape_mismatch", "errors", "clear", "load_only"],
                            p=[.2, .15, .15, .1, .08, .07, .07, .1, .03, .05])
        if action in ("load_both", "clear") or st["A"] is None:
            if action == "clear":
                calls.append(dict(clear_state=1, out_len=1))
                st["A"] = None
                continue
            n, fi, fo, xs, ws, os_ = shapes()
            rp, ci, va = _random_csr(rng, n, 6, n)
            W = rng.integers(-128, 128, size=fo * ws)
            st.update(n=n, e=int(rp[-1]), fi=fi, fo=fo, xs=xs, ws=ws, os=os_, A=(rp, ci, va), W=W)
            c = base(n, fi, fo, xs, ws, os_)
            c.update(load_w=1, load_adj=1, num_edges=int(rp[-1]), row_ptr=rp, col_idx=ci, adj_val=va, W=W,
                     x_dense=rng.integers(-128, 128, size=n * xs))
            calls.append(c)
            continue
        n, fi, fo, xs, ws, os_ = st["n"], st["fi"], st["fo"], st["xs"], st["ws"], st["os"]
        c = base(n, fi, fo, xs, ws, os_)
        c["num_edges"] = st["e"]
        if action == "compute":
            c["x_dense"] = rng.integers(-128, 128, size=n * xs)
        elif action == "compute_sparse":
            xrp, xci, xva = _random_csr(rng, n, max(1, fi // 3), fi)
            xva = np.where(xva == 0, 1, xva)
            c.update(x_format=1, x_nnz=int(xrp[-1]), x_row_ptr=xrp, x_col_idx=xci, x_val=xva,
                     x_dense=None if rng.random() < .5 else rng.integers(-128, 128, size=n * xs))
        elif action == "reload_w":
            W = rng.integers(-128, 128, size=fo * ws)
            st["W"] = W
            c.update(load_w=1, W=W, x_dense=rng.integers(-128, 128, size=n * xs))
        elif action == "bad_a":
            rp, ci, va = (a.copy() for a in st["A"])
            kind = int(rng.integers(0, 4))
            if kind == 0: rp[0] = 1
            elif kind == 1: rp[-1] = max(0, rp[-1] - 1)
            elif kind == 2 and n >= 2: rp[1] = rp[-1] + 1
            elif ci.size: ci[0] = n
            c.update(load_adj=1, row_ptr=rp, col_idx=ci, adj_val=va, x_dense=rng.integers(-128, 128, size=n * xs))
            calls.append(c)
            if rng.random() < .5:   # compute against the (now invalid) adjacency cache
                c2 = base(n, fi, fo, xs, ws, os_)
                c2.update(num_edges=st["e"], x_dense=rng.integers(-128, 128, size=n * xs))
                calls.append(c2)
            st["A"] = None          # the cache is gone after a malformed load (or after a no-op change)
            continue
        elif action == "bad_x":
            xrp, xci, xva = _random_csr(rng, n, max(1, fi // 3), fi)
            if xci.size:
                xci[int(rng.integers(0, xci.size))] = fi
            else:
                xrp[0] = 1
            c.update(x_format=1, x_nnz=int(xrp[-1]), x_row_ptr=xrp, x_col_idx=xci, x_val=xva)
        elif action == "shape_mismatch":
            c.update(f_out=max(1, fo - 1), out_stride=os_, x_dense=rng.integers(-128, 128, size=n * xs))
        elif action == "errors":
            kind = int(rng.integers(0, 6))
            c["x_dense"] = rng.integers(-128, 128, size=n * xs)
            if kind == 0: c["abort_flag"] = 1
            elif kind == 1: c["out_len"] = None
            elif kind == 2: c["with_status"] = False
            elif kind == 3: c["x_format"] = 2
            elif kind == 4: c["x_stride"] = max(0, fi - 1)
            else: c["num_nodes"] = 5000
        elif action == "load_only":
            calls.append(dict(clear_state=1, out_len=1))
            c.update(load_w=1, W=st["W"], x_dense=rng.integers(-128, 128, size=n * xs))
            calls.append(c)
            rp, ci, va = st["A"]
            c2 = base(n, fi, fo, xs, ws, os_)
            c2.update(num_edges=st["e"], load_adj=1, row_ptr=rp, col_idx=ci, adj_val=va,
                      x_dense=rng.integers(-128, 128, size=n * xs))
            calls.append(c2)
            continue
        calls.append(c)
    return calls


def _model_results(calls, build):
    m = ref.GNNACCModel(build)
    res = []
    for c in calls:
        out = None if c.get("out_len") is None else np.full(c["out_len"], c.get("out_fill", 0), dtype=np.int32)
        kw = {k: v for k, v in c.items() if k not in ("out_len", "out_fill", "with_status")}
        words = m.call(**kw, out=out, status=c.get("with_status", True))
        res.append((out, np.full(8, -12345, dtype=np.int64) if words is None else words))
    return res


@pytest.fixture(scope="module")
def runners(tmp_path_factory):
    if AP is None or shutil.which("g++") is None:
        pytest.skip("g++ and ap_int.h needed")
    d = tmp_path_factory.mktemp("gnnacc_runner")
    exes = {}
    for q in (1, 2, 4, 8):
        for mode, extra in (("csim", []), ("synth", ["-DGNNACC_ENABLE_VALIDATION=0"])):
            exe = d / f"runner_q{q}_{mode}"
            r = subprocess.run(["g++", "-std=c++14", "-O2", "-w", "-isystem", str(AP), f"-I{GHLS}", f"-DGNNACC_Q_BITS={q}",
                                *extra, str(GHLS / "gnnacc_gcn_qbits_channels.cpp"), str(GHLS / "tb_case_runner.cpp"),
                                "-o", str(exe)], capture_output=True, text=True)
            assert r.returncode == 0, r.stderr[-2000:]
            exes[(q, mode)] = exe
    return d, exes


@needs_ap
@pytest.mark.parametrize("q", [1, 2, 4, 8])
@pytest.mark.parametrize("mode", ["csim", "synth"])
def test_python_model_matches_the_kernel_on_random_call_sequences(runners, q, mode):
    d, exes = runners
    rng = np.random.default_rng(1000 + q * 10 + (mode == "synth"))
    n_seq, n_calls_total = 6, 0
    for s in range(n_seq):
        calls = _call_sequence(rng, q)
        n_calls_total += len(calls)
        fin, fout = d / f"calls_{q}_{mode}_{s}.bin", d / f"res_{q}_{mode}_{s}.bin"
        fin.write_bytes(_pack_calls(calls))
        r = subprocess.run([str(exes[(q, mode)]), str(fin), str(fout)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        raw = np.frombuffer(fout.read_bytes(), dtype="<i4")
        expected = _model_results(calls, ref.Build(qbits=q, validation=(mode == "csim")))
        pos = 0
        for i, (c, (o_ref, st_ref)) in enumerate(zip(calls, expected)):
            n_out = 0 if c.get("out_len") is None else c["out_len"]
            got_out, got_st = raw[pos:pos + n_out], raw[pos + n_out:pos + n_out + 8]
            pos += n_out + 8
            assert np.array_equal(got_st, st_ref.astype(np.int64)), (s, i, c.get("x_format"), list(got_st), list(st_ref))
            if o_ref is not None:
                assert np.array_equal(got_out, o_ref), (s, i, ref.status_name(int(got_st[0])))
        assert pos == raw.size
    assert n_calls_total > 150


def test_model_sequence_generator_reaches_every_status_code():
    # The random sequences above are only useful if they visit the kernel's paths.
    rng = np.random.default_rng(7)
    seen = set()
    for _ in range(30):
        for _, words in _model_results(_call_sequence(rng, 8), ref.Build(qbits=8, validation=False)):
            if words[0] != -12345:
                seen.add(int(words[0]))
    for code in (ref.ST_SUCCESS, ref.ST_ERR_INVALID_ARGS, ref.ST_ERR_OUT_OF_BOUNDS, ref.ST_ERR_STRIDE,
                 ref.ST_ERR_CSR_A_INVALID, ref.ST_ERR_CSR_X_INVALID, ref.ST_ERR_NULLPTR, ref.ST_ERR_ABORTED,
                 ref.ST_ERR_W_SHAPE_MISMATCH, ref.ST_ERR_ADJ_NOT_LOADED):
        assert code in seen, ref.status_name(code)


# ------------------------------------------------------------------------- mutation
@needs_ap
def test_kernel_mutants_are_detected(tmp_path):
    full = os.environ.get("GNNACC_FULL_MUTATION") == "1"
    cmd = [sys.executable, str(GHLS / "mutation_test.py"), "--ap-include", str(AP), "--workdir", str(tmp_path), "--jobs", "2"]
    if not full:
        cmd += ["--sample", "6", "--seed", "3"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]
    assert "mutants detected" in r.stdout
