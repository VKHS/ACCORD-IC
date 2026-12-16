"""gnnacc/tools: resource model, dataset export, report parsing, handoff inspection, run logs.

Report and handoff inputs are constructed fixtures (tests/gnnacc_fixtures), laid out like the
AMD tool outputs; their numbers are placeholders, not results.
"""
from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "gnnacc" / "tools"
FIX = ROOT / "tests" / "gnnacc_fixtures"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT / "gnnacc" / "pynq"))

import collect_sweep_resources as csr_tool  # noqa: E402
import export_planetoid_cora as exp  # noqa: E402
import gnnacc_ref as ref  # noqa: E402
import gnnacc_resources as res  # noqa: E402
import inspect_hwh  # noqa: E402
import notebook_log  # noqa: E402
import parse_hls_reports as phr  # noqa: E402


# ------------------------------------------------------------------ resource model
def test_bram18_aspect_ratios():
    assert res.bram18(1024, 18) == 1 and res.bram18(1025, 18) == 2
    assert res.bram18(16384, 1) == 1 and res.bram18(512, 36) == 1
    assert res.bram18(1025, 32) == 3                 # 2048x9 x4 = 4, 1024x18 x2 x2 = 4, 512x36 x3 = 3
    assert res.bram18(4096, 8) == 2                  # 2048x9, two deep
    assert res.bram18(0, 8) == 0


def test_default_and_cora_builds():
    d = res.bram_estimate(res.BuildParams())
    assert d["bram18_total"] == 107 and d["fits_zu3eg"]
    assert {r["array"]: r["bram18"] for r in d["arrays"]} == {
        "W_cache": 32, "h_tile": 32, "adj_rowptr_cache": 3, "adj_colidx_cache": 32, "adj_val_cache_raw": 8}
    assert res.bram_estimate(res.BuildParams(qbits=4))["bram18_total"] == 91
    cora = res.bram_estimate(res.BuildParams(max_nodes=4096, max_edges=65536, max_f_in=1536))
    assert cora["bram18_total"] == 489 and not cora["fits_zu3eg"]
    assert res.bram_estimate(res.BuildParams(max_nodes=4096, max_edges=32768))["bram18_total"] == 249


def test_iteration_model_of_the_notebook_call():
    kw = dict(nodes=1024, edges=4096, f_in=16, f_out=16)
    assert res.iterations(original=True, **kw)["total"] == 65536 + 17409 + 16384 + 4096 == 103425
    assert res.iterations(load_w=False, **kw)["total"] == 5121 + 16384 + 4096 == 25601
    sp = res.iterations(sparse=True, x_nnz=3000, load_w=False, load_adj=False, **kw)
    assert sp["projection"] == 3000 and sp["total"] == 3000 + 4096
    assert res.iterations(nodes=10, edges=20, f_in=8, f_out=40)["tiles"] == 3


def test_iteration_model_matches_the_profile_counters_of_the_model():
    """Profile words 4..7 of a revision-1 call (tiles, projection, aggregation, load iterations)."""
    m = ref.GNNACCModel(ref.Build(qbits=8))
    rng = np.random.default_rng(0)
    n, fi, fo = 50, 24, 40
    rp = np.concatenate([[0], np.cumsum(rng.integers(0, 6, n))])
    ci = rng.integers(0, n, rp[-1])
    E = int(rp[-1])
    args = dict(x_format=0, load_w=1, load_adj=1, clear_state=0, debug_level=0, profile_enable=1, abort_flag=0,
                num_nodes=n, num_edges=E, x_nnz=0, f_in=fi, f_out=fo, x_stride=fi, w_stride=fi, out_stride=fo)
    arrays = dict(row_ptr=rp, col_idx=ci, adj_val=rng.integers(-5, 6, E), x_dense=rng.integers(-9, 9, n * fi),
                  x_row_ptr=None, x_col_idx=None, x_val=None, W=rng.integers(-9, 9, fo * fi))
    words = m.call(**args, **arrays, out=np.zeros(n * fo, np.int64), status=True)
    it = res.iterations(nodes=n, edges=E, f_in=fi, f_out=fo)
    assert words[0] == 0
    assert list(words[4:8]) == [it["tiles"], it["projection"], it["aggregation"], it["load_w"] + it["load_adj"]]


def test_resources_cli(capsys):
    assert res.main([]) == 0
    out = capsys.readouterr().out
    assert "total 107 of 432" in out and "DOES NOT FIT" in out
    assert res.main(["--iterations", "--json"]) == 0
    j = json.loads(capsys.readouterr().out)
    assert j["original kernel, W and A loaded"]["total"] == 103425


# ------------------------------------------------------------------ dataset export
def dense_norm_adj(ei, n):
    A = np.zeros((n, n))
    A[ei[0], ei[1]] = 1
    A[np.arange(n), np.arange(n)] = 1
    d = A.sum(1)
    return A / np.sqrt(np.outer(d, d))


def test_normalized_adjacency_matches_the_dense_formula():
    rng = np.random.default_rng(1)
    n = 30
    ei = rng.integers(0, n, size=(2, 120))
    ei = np.concatenate([ei, ei[:, :10]], axis=1)           # duplicates are merged
    indptr, cols, vals = exp.normalized_adjacency(ei, n)
    D = np.zeros((n, n))
    for i in range(n):
        D[i, cols[indptr[i]:indptr[i + 1]]] = vals[indptr[i]:indptr[i + 1]]
        assert np.all(np.diff(cols[indptr[i]:indptr[i + 1]]) > 0)
    assert np.allclose(D, dense_norm_adj(ei, n))
    with pytest.raises(ValueError):
        exp.normalized_adjacency(np.array([[0, 5]]).T, 3)


def test_quantisers():
    v = np.array([0.0, 0.001, 0.2, 0.5, 1.0])
    assert exp.quantize_nonneg_to_int8(v, 8, min_nonzero_to_one=False).tolist() == [0, 0, 25, 64, 127]
    assert exp.quantize_nonneg_to_int8(v, 8).tolist() == [0, 1, 25, 64, 127]
    assert exp.quantize_nonneg_to_int8(v, 2).tolist() == [0, 1, 1, 1, 1]
    assert exp.quantize_nonneg_to_int8(v, 1).tolist() == [0, 1, 1, 1, 1]
    x = np.array([-2.0, -1.0, 0.0, 0.5, 2.0])
    assert exp.quantize_signed_to_int8(x, 4).tolist() == [-7, -4, 0, 2, 7]
    assert exp.quantize_signed_to_int8(x, 1).tolist() == [-1, -1, 1, 1, 1]
    assert exp.quantize_signed_to_int8(np.zeros(3), 8).tolist() == [0, 0, 0]


@pytest.mark.parametrize("q", [1, 2, 4, 8])
def test_exported_arrays_are_accepted_by_the_kernel_model(q):
    rng = np.random.default_rng(q)
    n, f_raw, f = 60, 90, 32
    x = (rng.random((n, f_raw)) < 0.05).astype(np.float32)
    ei = rng.integers(0, n, size=(2, 200))
    a = exp.export_arrays(ei, x, qbits=q, f_in_target=f, seed=1, min_nonzero_adj_to_one=False)
    assert a["adj_row_ptr"].dtype == np.int32 and a["adj_val_i8"].dtype == np.int8 and a["x_dense_i8"].shape == (n, f)
    if q == 1:
        assert np.all(a["adj_val_i8"] == 1)                 # a stored 0 would become +1 in the kernel
    m = ref.GNNACCModel(ref.Build(qbits=q))
    E = int(a["adj_row_ptr"][-1])
    words = m.call(x_format=0, load_w=1, load_adj=1, clear_state=0, debug_level=0, profile_enable=0, abort_flag=0,
                   num_nodes=n, num_edges=E, x_nnz=0, f_in=f, f_out=16, x_stride=f, w_stride=f, out_stride=16,
                   row_ptr=a["adj_row_ptr"], col_idx=a["adj_col_idx"], adj_val=a["adj_val_i8"],
                   x_dense=a["x_dense_i8"].reshape(-1), x_row_ptr=None, x_col_idx=None, x_val=None,
                   W=rng.integers(-1, 2, 16 * f), out=np.zeros(n * 16, np.int64), status=True)
    assert words[0] == 0
    rs = exp.raw_sparse(x)
    assert rs["x_raw_row_ptr"][-1] == rs["x_raw_col_idx"].size == int((x != 0).sum())


def test_export_main_with_a_stand_in_dataset(tmp_path, monkeypatch):
    class T:                                               # minimal tensor stand-in
        def __init__(self, a):
            self.a = np.asarray(a)

        def cpu(self):
            return self

        def numpy(self):
            return self.a

    rng = np.random.default_rng(3)
    n = 40
    data = types.SimpleNamespace(x=T((rng.random((n, 70)) < 0.1).astype(np.float32)),
                                 edge_index=T(rng.integers(0, n, (2, 150))), num_nodes=n, y=T(rng.integers(0, 7, n)),
                                 train_mask=T(rng.random(n) < 0.3), val_mask=T(rng.random(n) < 0.3),
                                 test_mask=T(rng.random(n) < 0.3))
    fake = types.ModuleType("torch_geometric.datasets")
    fake.Planetoid = lambda root, name: [data]
    monkeypatch.setitem(sys.modules, "torch_geometric", types.ModuleType("torch_geometric"))
    monkeypatch.setitem(sys.modules, "torch_geometric.datasets", fake)
    out = tmp_path / "cora"
    assert exp.main(["--dataset", "Cora", "--out_dir", str(out), "--fin", "64", "--qbits", "4", "--raw_sparse"]) == 0
    meta = json.loads((out / "meta.json").read_text())
    assert meta["F_target"] == 64 and meta["qbits"] == 4 and meta["num_nodes"] == n
    assert np.load(out / "x_dense_i8.npy").shape == (n, 64)
    assert (out / "x_raw_col_idx.npy").is_file() and (out / "test_mask.npy").is_file()
    with pytest.raises(SystemExit):
        exp.main(["--out_dir", str(out), "--fin", "512"])          # above MAX_F_IN of the default build
    with pytest.raises(SystemExit):
        exp.main(["--out_dir", str(out), "--data", "Cora"])        # no silent abbreviation


# ------------------------------------------------------------------ HLS reports
def test_parse_xml_and_rpt_fixtures_agree():
    x = phr.parse_csynth_xml(FIX / "csynth.xml")
    t = phr.parse_csynth_rpt(FIX / "gnnacc_csynth.rpt")
    for s in (x, t):
        assert s.top == "gnnacc" and s.part == "xczu3eg-sbva484-1-i"
        assert (s.clock_target_ns, s.clock_estimated_ns, s.estimated_fmax_mhz) == (10.0, 8.0, 125.0)
        assert (s.latency_min, s.latency_max, s.interval_min, s.interval_max) == (11, None, 12, None)
        assert (s.bram_18k, s.dsp, s.ff, s.lut, s.uram) == (111, 22, 3333, 4444, 0)
        assert (s.avail_bram_18k, s.avail_dsp, s.avail_lut) == (432, 360, 70560)


def make_work_dir(base: Path, q: int, which=("csynth.xml",)) -> Path:
    wd = base / f"gnnacc_q{q}"
    (wd / "hls" / "syn" / "report").mkdir(parents=True)
    for f in which:
        shutil.copy(FIX / f, wd / "hls" / "syn" / "report" / f)
    return wd


def test_report_discovery_and_cli(tmp_path, capsys):
    wd = make_work_dir(tmp_path, 8, ("csynth.xml", "gnnacc_csynth.rpt"))
    assert [p.name for p in phr.find_reports(wd)] == ["csynth.xml"]
    wd2 = make_work_dir(tmp_path, 4, ("gnnacc_csynth.rpt",))
    assert [p.name for p in phr.find_reports(wd2)] == ["gnnacc_csynth.rpt"]
    out = tmp_path / "r.csv"
    assert phr.main(["--work_dir", str(wd), "--csv", str(out)]) == 0
    rows = list(csv.DictReader(out.open()))
    assert rows[0]["lut"] == "4444" and rows[0]["latency_max"] == ""
    assert "'?'" in capsys.readouterr().out
    assert phr.main(["--work_dir", str(tmp_path / "missing")]) == 2


def test_collect_sweep_from_work_dirs_and_csvs(tmp_path):
    w = [make_work_dir(tmp_path, q) for q in (1, 8)]
    out = tmp_path / "sweep.csv"
    assert csr_tool.main(["--work_dirs", *map(str, w), "--csv", str(out)]) == 0
    rows = list(csv.DictReader(out.open()))
    assert [r["tag"] for r in rows] == ["q1", "q8"] and rows[1]["bram_18k"] == "111"
    out2 = tmp_path / "all.csv"
    assert csr_tool.main(["--inputs", str(out), "--add_tag", "--out", str(out2)]) == 0
    assert len(list(csv.DictReader(out2.open()))) == 2
    assert csr_tool.main(["--inputs", str(tmp_path / "nope.csv"), "--out", str(out2)]) == 2


# ------------------------------------------------------------------ hwh
@pytest.mark.parametrize("name,code", [("hwh_top.hwh", 0), ("hwh_subdesign.hwh", 1), ("hwh_no_memrange.hwh", 1)])
def test_inspect_hwh_exit_codes(name, code, capsys):
    assert inspect_hwh.main([str(FIX / name)]) == code
    capsys.readouterr()
    assert inspect_hwh.main([str(FIX / name), "--json"]) == code
    assert json.loads(capsys.readouterr().out)["ok"] is (code == 0)


def test_inspect_hwh_json_and_errors(tmp_path, capsys):
    assert inspect_hwh.main([str(FIX / "hwh_top.hwh"), "--json"]) == 0
    j = json.loads(capsys.readouterr().out)
    assert j["ok"] and j["memranges"][0]["BASEVALUE"] == "0xA0000000" and j["processing_systems"] == ["ps"]
    bad = tmp_path / "bad.hwh"
    bad.write_text("<EDKSYSTEM><MODULES>")
    assert inspect_hwh.main([str(bad)]) == 2
    assert inspect_hwh.main([str(tmp_path / "missing.hwh")]) == 2


# ------------------------------------------------------------------ notebook logs
def make_nb(path: Path, lines):
    nb = {"cells": [{"cell_type": "code", "outputs": [{"output_type": "stream", "name": "stdout",
                                                         "text": [ln + "\n" for ln in lines]}]}],
          "metadata": {}, "nbformat": 4, "nbformat_minor": 5}
    path.write_text(json.dumps(nb))


def test_notebook_log_extraction_and_chance_detection(tmp_path):
    lines = []
    for e, (va, mins) in enumerate([(0.25, 10.0), (0.31, 10.1), (0.30, 10.0), (0.01, 27.5), (0.0102, 28.0)]):
        lines += [f"Epoch {e:03d} | loss 2.{e}000 | train acc 0.{e + 3}000 | {mins} min", f"           val acc {va}"]
    make_nb(tmp_path / "r.ipynb", lines)
    rows = notebook_log.extract(tmp_path / "r.ipynb")
    assert [r["epoch"] for r in rows] == [0, 1, 2, 3, 4] and rows[3]["val_acc"] == 0.01
    s = notebook_log.summarize(rows, classes=100)
    assert s["best_val_acc"] == 0.31 and s["best_epoch"] == 1
    assert s["epochs_at_chance"] == [3, 4] and s["first_epoch_at_chance"] == 3
    assert s["epochs_slower_than_1p5x_median"] == [3, 4]


def test_recorded_run_log_in_the_repository():
    """gnnacc/notebooks/runs/pl18_v3_recorded_log.csv: the epochs printed by the uploaded PL-18 run."""
    rows = list(csv.DictReader((ROOT / "gnnacc/notebooks/runs/pl18_v3_recorded_log.csv").open()))
    assert [int(r["epoch"]) for r in rows] == list(range(129))
    val = {int(r["epoch"]): float(r["val_acc"]) for r in rows if r["val_acc"]}
    assert max(val.values()) == 0.3254 and max(val, key=val.get) == 9
    assert [e for e, v in val.items() if v == 0.01] == list(range(111, 128))
    assert val[110] == 0.1469
    mins = [float(r["train_min"]) for r in rows]
    assert max(mins[:110]) < 11 and min(mins[111:]) > 27
