"""gnnacc/notebooks: the CIFAR-100 GAT notebook's module and the notebook itself.

The notebook runs end to end here on synthetic data with the emulated IP (bit-exact model).
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import sys
import types
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")

ROOT = Path(__file__).resolve().parents[1]
NB_DIR = ROOT / "gnnacc" / "notebooks"
PYNQ_DIR = ROOT / "gnnacc" / "pynq"
sys.path.insert(0, str(NB_DIR))
sys.path.insert(0, str(PYNQ_DIR))

import gat_cifar as G  # noqa: E402
import gnnacc_ref as ref  # noqa: E402
from gat_pl import GATAggregatorPL  # noqa: E402
from gnnacc_emulated import EmulatedOverlay, allocate  # noqa: E402
from gnnacc_pynq_driver import GNNACCDriver  # noqa: E402


def pl_for(q, max_nodes=1024, max_edges=4096):
    acc = GNNACCDriver(EmulatedOverlay(qbits=q), allocator=allocate)
    acc.clear_state()
    return GATAggregatorPL(acc, allocate, max_nodes=max_nodes, max_edges=max_edges, qbits=q), acc


# ------------------------------------------------------------------ graph and pooling
def test_knn_graph_matches_the_pl18_builder_and_excludes_self():
    torch.manual_seed(1)
    x = torch.randn(64, 16, 16)
    ei, b = G.knn_graph(x, k=4)
    ei2, b2 = G.knn_graph_pl18(x, k=4)
    assert torch.equal(ei, ei2) and torch.equal(b, b2)
    assert ei.shape == (2, 64 * 16 * 4) and int((ei[0] == ei[1]).sum()) == 0
    assert torch.equal(ei[0] // 16, ei[1] // 16)                       # edges stay inside an image
    assert torch.equal(torch.bincount(ei[0]), torch.full((1024,), 4))


def test_knn_graph_excludes_self_even_when_patches_tie():
    x = torch.randn(2, 16, 16)
    x[0, 3] = x[0, 7]                                                 # duplicate patch: similarity 1 twice
    x[1, 5] = 0                                                       # zero patch: similarity 0 to all
    ei, _ = G.knn_graph(x, k=4)
    assert int((ei[0] == ei[1]).sum()) == 0
    with pytest.raises(ValueError):
        G.knn_graph(x, k=16)


def test_segment_mean_and_softmax():
    x = torch.randn(48, 5)
    batch = torch.tensor([0] * 16 + [1] * 16 + [2] * 16)
    assert torch.allclose(G.segment_mean(x, batch, 3), x.view(3, 16, 5).mean(1))
    src = torch.tensor([0, 0, 1, 1, 1, 2])
    e = torch.randn(6)
    a = G.segment_softmax(e, src, 3)
    assert torch.allclose(torch.zeros(3).index_add_(0, src, a), torch.ones(3))
    assert torch.allclose(a[:2], torch.softmax(e[:2], 0))


# ------------------------------------------------------------------ model on CPU and PL
@pytest.mark.parametrize("q", [2, 4, 8])
def test_pl_path_is_bit_exact_and_close_to_the_cpu_path(q):
    torch.manual_seed(q)
    x = torch.randn(16, 16, 16)
    m = G.CachedGAT16Wide(20, heads=8, calib_scale=G.calib_scale(x.numpy()))
    pl, _ = pl_for(q)
    p = G.probe(m, x, k=4, pl=pl)
    assert p["probe_mismatch_words"] == 0 and pl.stats["verified_calls"] == 8
    if q == 8:
        assert p["probe_logit_maxdiff"] < 0.2
    m.eval()
    with torch.no_grad():
        ei, bt = G.knn_graph(x, k=4)
        a = m(x, ei, bt)
        b = m(x, ei, bt)
    assert torch.equal(a, b)                                          # eval forward is deterministic


def test_quantisation_error_shrinks_with_q():
    torch.manual_seed(0)
    x = torch.randn(16, 16, 16)
    m = G.CachedGAT16Wide(20, heads=8, calib_scale=G.calib_scale(x.numpy()))
    d = {q: G.probe(m, x, k=4, pl=pl_for(q)[0])["probe_logit_maxdiff"] for q in (2, 4, 8)}
    assert d[8] < d[4] < d[2]


def test_probe_detects_a_pl_fault_that_leaves_the_status_at_zero():
    torch.manual_seed(0)
    x = torch.randn(8, 16, 16)
    m = G.CachedGAT16Wide(10, heads=4)
    pl, acc = pl_for(8)
    assert G.probe(m, x, k=4, pl=pl)["probe_mismatch_words"] == 0

    def flip(out, status):
        out[11] ^= 1 << 7
    acc.ip.fault = flip
    p = G.probe(m, x, k=4, pl=pl)
    assert p["probe_mismatch_words"] == 4                            # one word per head
    assert pl.stats["errors"] == 0                                    # the status could not tell


def test_ip_errors_reach_the_caller_of_evaluate():
    torch.manual_seed(0)
    xs = torch.randn(8, 16, 16)
    m = G.CachedGAT16Wide(10, heads=2)
    pl, acc = pl_for(8, max_nodes=64, max_edges=256)
    loader = torch.utils.data.DataLoader(torch.utils.data.TensorDataset(xs, torch.zeros(8, dtype=torch.long)),
                                         batch_size=4)
    assert G.evaluate(m, loader, k=4, pl=pl)[0] >= 0

    def reject(out, status):                                          # the IP reports ST_ERR_OUT_OF_BOUNDS
        status[0] = 2
    acc.ip.fault = reject
    with pytest.raises(Exception, match="OUT_OF_BOUNDS"):
        G.evaluate(m, loader, k=4, pl=pl)
    assert pl.stats["errors"] == 1


# ------------------------------------------------------------------ data
class _FakeImages(torch.utils.data.Dataset):
    def __init__(self, n, classes=5):
        g = torch.Generator().manual_seed(n)
        self.x = torch.randn(n, 3, 8, 8, generator=g)
        self.y = torch.arange(n) % classes

    def __len__(self):
        return len(self.x)

    def __getitem__(self, i):
        return self.x[i], int(self.y[i])


class _FakeBackbone(torch.nn.Module):
    """Stands in for MobileNetV2 features: [B,3,8,8] -> [B,24,4,4] (16 patches x 24 channels)."""

    def __init__(self):
        super().__init__()
        torch.manual_seed(0)
        self.conv = torch.nn.Conv2d(3, 24, 3, stride=2, padding=1)

    def forward(self, x):
        return self.conv(x)


def test_cache_export_and_reload(tmp_path, monkeypatch):
    monkeypatch.setitem(G.CACHE_FILES, "test", dict(train="tr.bin", test="te.bin", mean="m.npy", comp="c.npy"))
    tr, te, net = _FakeImages(40), _FakeImages(10), _FakeBackbone()
    assert not G.cache_complete(str(tmp_path), "test", 40, 10)
    mu, P = G.fit_pca16(tr, net, n_imgs=20, batch=8)
    assert mu.shape == (24,) and P.shape == (24, 16)
    mu2, P2 = G.fit_pca16(tr, net, n_imgs=20, batch=8)
    assert np.allclose(np.abs(P), np.abs(P2), atol=1e-5)              # seeded: reproducible up to sign
    G.export_features(tr, net, mu, P, str(tmp_path / "tr.bin"), str(tmp_path / G.LABEL_FILES["train"]), batch=8,
                      log=lambda s: None)
    G.export_features(te, net, mu, P, str(tmp_path / "te.bin"), str(tmp_path / G.LABEL_FILES["test"]), batch=8,
                      log=lambda s: None)
    assert G.cache_complete(str(tmp_path), "test", 40, 10)
    assert not list(tmp_path.glob("*.partial"))
    tx, ty, vx, vy = G.load_cache(str(tmp_path), "test", 40, 10)
    f = G.patch_features(tr.x[:2], net).numpy()
    want = ((f.reshape(-1, 24) - mu) @ P).reshape(2, 16, 16)
    assert np.allclose(tx[:2], want, atol=1e-5) and ty.tolist() == (np.arange(40) % 5).tolist()
    with open(tmp_path / "tr.bin", "r+b") as fh:                       # a truncated file is not a cache
        fh.truncate(100)
    assert not G.cache_complete(str(tmp_path), "test", 40, 10)


def test_stratified_holdout():
    y = np.repeat(np.arange(10), 30)
    tr, va = G.stratified_holdout(y, 5, seed=3)
    assert len(va) == 50 and np.all(np.bincount(y[va]) == 5) and not set(tr) & set(va)
    assert len(tr) + len(va) == y.size
    assert np.array_equal(va, G.stratified_holdout(y, 5, seed=3)[1])
    assert not np.array_equal(va, G.stratified_holdout(y, 5, seed=4)[1])
    with pytest.raises(ValueError):
        G.stratified_holdout(y, 30, seed=0)


def test_run_log_and_checkpoints(tmp_path):
    log = G.RunLog(str(tmp_path), resume=False)
    log.write(dict(epoch=0, a=1.0, b=None))
    log.write(dict(epoch=1, a=2.0, b=3.0, extra="only in jsonl"))
    log2 = G.RunLog(str(tmp_path), resume=True)
    log2.write(dict(epoch=2, a=4.0, b=5.0))
    rows = list(csv.DictReader((tmp_path / "log.csv").open()))
    assert [r["epoch"] for r in rows] == ["0", "1", "2"] and "extra" not in rows[0]
    assert G.read_log(str(tmp_path))[1]["extra"] == "only in jsonl"
    G.RunLog(str(tmp_path), resume=False)
    assert G.read_log(str(tmp_path)) == []

    m = G.CachedGAT16Wide(10, heads=2)
    opt = torch.optim.AdamW(m.parameters())
    sch = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=5)
    cfg = {k: 1 for k in G.CONFIG_KEYS}
    G.save_checkpoint(str(tmp_path / "c.pt"), model=m, opt=opt, sched=sch, epoch=3, best={"acc": 0.5, "epoch": 2},
                      config=cfg)
    assert G.load_checkpoint(str(tmp_path / "c.pt"), cfg)["epoch"] == 3
    with pytest.raises(ValueError, match="NUM_EPOCHS"):
        G.load_checkpoint(str(tmp_path / "c.pt"), dict(cfg, NUM_EPOCHS=2))


def test_curves_plot(tmp_path):
    rows = [dict(epoch=e, loss=2 - 0.1 * e, train_acc=0.1 * e, val_acc_cpu=0.2, val_acc_pl=0.2 if e < 3 else 0.01,
                 probe_mismatch_words=0 if e < 3 else 9, temp_max_c=60 + e, cpu_mhz_min=1200.0,
                 cpu_mhz_max_allowed=1200.0) for e in range(5)]
    fig = G.plot_curves(rows, str(tmp_path / "c.png"), n_val=5000)
    assert (tmp_path / "c.png").stat().st_size > 10_000
    assert len(fig.axes) == 4 and "first at epoch 3" in fig.axes[1].get_title(loc="left")
    fig = G.plot_curves([dict(epoch=0, loss=1.0, train_acc=0.1, val_acc_cpu=0.1)], str(tmp_path / "d.png"))
    assert len(fig.axes) == 2


# ------------------------------------------------------------------ the notebook, end to end
nbclient = pytest.importorskip("nbclient")
nbformat = pytest.importorskip("nbformat")


def run_notebook(workdir: Path, **settings):
    env_backup = dict(os.environ)
    os.environ.update({f"GNNACC_NB_{k}": str(v) for k, v in settings.items()})
    try:
        nb = nbformat.read(workdir / "notebooks" / "cifar100_gat_gnnacc_pl.ipynb", as_version=4)
        nbclient.NotebookClient(nb, timeout=600, kernel_name="python3",
                                resources={"metadata": {"path": str(workdir / "notebooks")}}).execute()
        return nb
    finally:
        os.environ.clear()
        os.environ.update(env_backup)


@pytest.fixture
def nb_tree(tmp_path):
    shutil.copytree(NB_DIR, tmp_path / "notebooks", ignore=shutil.ignore_patterns("runs", "__pycache__"))
    shutil.copytree(PYNQ_DIR, tmp_path / "pynq", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


SMALL = dict(DATA="synthetic", HEADS=4, BATCH_SIZE=16, SYNTH_TRAIN=320, SYNTH_TEST=96, VAL_PER_CLASS=8,
             SHOW_PROGRESS=0, NUM_EPOCHS=2)


def test_notebook_runs_on_the_emulated_ip_and_resumes(nb_tree):
    run_notebook(nb_tree, PL_BACKEND="emulated", EMULATED_Q=8, STOP_AFTER=0, **SMALL)
    rd = nb_tree / "notebooks" / "runs" / "cifar100_gat_gnnacc"
    assert [r["epoch"] for r in G.read_log(str(rd))] == [0]
    nb = run_notebook(nb_tree, PL_BACKEND="emulated", EMULATED_Q=8, **SMALL)    # resumes at epoch 1
    text = "".join(o.get("text", "") for c in nb.cells if c.cell_type == "code" for o in c.get("outputs", []))
    assert "resumed after epoch 0" in text and "Error" not in text
    rows = G.read_log(str(rd))
    assert [r["epoch"] for r in rows] == [0, 1]
    assert all(r["probe_mismatch_words"] == 0 and r["pl_error"] is None and r["val_acc_pl"] is not None for r in rows)
    s = json.loads((rd / "summary.json").read_text())
    assert s["test_probe_mismatch_words"] == 0 and 0 <= s["test_acc_pl"] <= 1 and s["config"]["PL_QBITS"] == 8
    assert s["pl_stats"]["errors"] == 0 and (rd / "curves.png").is_file() and (rd / "best.pt").is_file()


def test_notebook_runs_without_a_pl(nb_tree):
    run_notebook(nb_tree, PL_BACKEND="cpu", RUN_DIR="runs/cpu", **SMALL)
    s = json.loads((nb_tree / "notebooks" / "runs" / "cpu" / "summary.json").read_text())
    assert "test_acc_pl" not in s and 0 <= s["test_acc_cpu"] <= 1


def test_notebook_has_no_outputs_and_no_dead_code():
    nb = nbformat.read(NB_DIR / "cifar100_gat_gnnacc_pl.ipynb", as_version=4)
    src = "\n".join(c.source for c in nb.cells if c.cell_type == "code")
    assert all(not c.get("outputs") for c in nb.cells if c.cell_type == "code")
    for gone in ("mmult_top_0", "FPYNQ_GAT", "B_buffer", "torch_geometric", "max(60"):
        assert gone not in src, gone
