"""
gat_cifar.py — model, data and evaluation code of cifar100_gat_gnnacc_pl.ipynb
=============================================================================

Pipeline (docs/NOTEBOOK.md, figure "notebook dataflow"):

    CIFAR-100 image 128x128 -> frozen ImageNet MobileNetV2 features -> 4x4 patches x 1280
      -> PCA to 16 per patch -> cached [N, 16 patches, 16]                       (once, on disk)
    per batch of B images: LSQ 8-bit fake quantisation of the 16-d node features
      -> cosine kNN graph inside each image (k neighbours, no self loops)
      -> 32 GAT heads: Wh = xq W, attention alpha on the PS; aggregation sum_j alpha_ij Wh_j on
         the PS (training, CPU evaluation) or on the GNNACC PL (PL evaluation)
      -> ELU, concatenation (512) -> mean over the image's 16 nodes, + mean of xq (16)
      -> MLP 528 -> 512 -> 256 -> cosine classifier (100 classes)

The PL path differs from the CPU path only in the aggregation, which GNNACC computes on
quantised Wh and alpha (gat_pl.GATAggregatorPL); everything else is shared code.
"""
from __future__ import annotations

import csv
import json
import math
import os
import time
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

PATCHES, FEAT = 16, 16


# ============================================================================ quantisation
def _grad_scale(x, scale):
    return (x - x.detach()) * scale + x.detach()


def _round_pass(x):
    return (torch.round(x) - x).detach() + x


class LSQPerChannel(nn.Module):
    """Learned step size per channel (last dim), straight-through rounding (LSQ)."""

    def __init__(self, channels: int, qbits: int = 8, signed: bool = True, init: float = 1.0):
        super().__init__()
        self.qbits, self.signed = qbits, signed
        self.Qn = -(2 ** (qbits - 1)) if signed else 0
        self.Qp = (2 ** (qbits - 1) - 1) if signed else 2 ** qbits - 1
        self.register_parameter("s", nn.Parameter(torch.ones(channels) * init))

    def forward(self, x):
        g = 1.0 / math.sqrt(x.numel() / x.size(-1) * self.Qp)
        s = _grad_scale(self.s, g).view(1, -1)
        return _round_pass(torch.clamp(x / s, self.Qn, self.Qp)) * s


# ============================================================================ graph ops
def knn_graph(feats16: torch.Tensor, k: int = 4, self_loops: bool = False) -> Tuple[torch.Tensor, torch.Tensor]:
    """Cosine kNN graph inside each image. feats16 [B, P, D] -> edge_index [2, B*P*k] (src = node,
    dst = its k most similar nodes of the same image, most similar first) and batch [B*P].
    The node itself is excluded by masking the diagonal, not by assuming it ranks first."""
    B, P, _ = feats16.shape
    if not 1 <= k <= P - (0 if self_loops else 1):
        raise ValueError(f"k={k} must lie in [1, {P - (0 if self_loops else 1)}]")
    xn = F.normalize(feats16.detach(), p=2, dim=2)
    sim = xn @ xn.transpose(1, 2)                                     # [B, P, P]
    if not self_loops:
        sim = sim.masked_fill(torch.eye(P, dtype=torch.bool, device=sim.device), float("-inf"))
    idx = sim.topk(k, dim=2).indices                                  # [B, P, k]
    off = (torch.arange(B, device=sim.device) * P).view(B, 1, 1)
    src = (torch.arange(P, device=sim.device).view(1, P, 1).expand(B, P, k) + off).reshape(-1)
    dst = (idx + off).reshape(-1)
    batch = torch.arange(B, device=sim.device).repeat_interleave(P)
    return torch.stack([src, dst]), batch


def knn_graph_pl18(feats16: torch.Tensor, k: int = 4):
    """The PL-18 notebook's builder (loop over images, top-(k+1) then drop the first column),
    kept to show that knn_graph() builds the same graph whenever no two similarities tie."""
    B = feats16.size(0)
    src_all, dst_all = [], []
    for b in range(B):
        xn = F.normalize(feats16[b], p=2, dim=1)
        idx = torch.topk(xn @ xn.t(), k=k + 1, dim=1).indices[:, 1:]
        src_all.append(torch.arange(16).unsqueeze(1).repeat(1, k).reshape(-1) + b * 16)
        dst_all.append(idx.reshape(-1) + b * 16)
    return torch.stack([torch.cat(src_all), torch.cat(dst_all)]), torch.arange(B).repeat_interleave(16)


def segment_softmax(e: torch.Tensor, src: torch.Tensor, n: int) -> torch.Tensor:
    """Softmax of edge scores over the edges of each source node."""
    mx = torch.full((n,), -1e30, device=e.device, dtype=e.dtype)
    if hasattr(mx, "scatter_reduce_"):
        mx.scatter_reduce_(0, src, e, reduce="amax", include_self=True)
    else:  # pragma: no cover - older torch
        mx.index_reduce_(0, src, e, reduce="amax")
    ex = torch.exp(e - mx[src])
    den = torch.zeros(n, device=e.device, dtype=e.dtype).index_add_(0, src, ex)
    return ex / den[src].clamp_min(1e-8)


def segment_mean(x: torch.Tensor, batch: torch.Tensor, num_graphs: int) -> torch.Tensor:
    """Mean of the rows of x per graph id (torch_geometric's global_mean_pool)."""
    out = torch.zeros(num_graphs, x.size(1), device=x.device, dtype=x.dtype).index_add_(0, batch, x)
    cnt = torch.bincount(batch, minlength=num_graphs).clamp_min(1).to(x.dtype)
    return out / cnt.unsqueeze(1)


# ============================================================================ model
class GATHead(nn.Module):
    """One 16 -> 16 GAT head. Parameter names and shapes as in the PL-18 notebook
    (weight [16,16], attn_coef [32,1], bias [16]), so its state_dict keys are unchanged."""

    def __init__(self, f: int = FEAT, alpha: float = 0.2):
        super().__init__()
        self.weight = nn.Parameter(torch.empty(f, f))
        self.attn_coef = nn.Parameter(torch.empty(2 * f, 1))
        nn.init.xavier_uniform_(self.weight, gain=1.414)
        nn.init.xavier_uniform_(self.attn_coef, gain=1.414)
        self.leakyrelu = nn.LeakyReLU(alpha)
        self.bias = nn.Parameter(torch.zeros(f))

    def inputs(self, xq: torch.Tensor, src: torch.Tensor, dst: torch.Tensor):
        """Wh = xq W [N, f] and the attention alpha [E] (softmax over each node's out-edges)."""
        Wh = xq @ self.weight
        f = Wh.size(1)
        e = self.leakyrelu((Wh[src] * self.attn_coef[:f, 0]).sum(1) + (Wh[dst] * self.attn_coef[f:, 0]).sum(1))
        return Wh, segment_softmax(e, src, xq.size(0))


class CosineClassifier(nn.Module):
    def __init__(self, feat_dim: int, num_classes: int, init_scale: float = 20.0):
        super().__init__()
        self.W = nn.Parameter(torch.randn(num_classes, feat_dim))
        self.scale = nn.Parameter(torch.tensor(float(init_scale)))
        nn.init.kaiming_normal_(self.W, nonlinearity="linear")

    def forward(self, x):
        return self.scale * (F.normalize(x, dim=1) @ F.normalize(self.W, dim=1).t())


class CachedGAT16Wide(nn.Module):
    """32 GAT heads on cached 16x16 patch features + residual MLP + cosine classifier.

    forward(..., pl=None): aggregation on the PS (training and CPU evaluation).
    forward(..., pl=GATAggregatorPL): aggregation of every head on GNNACC; verify=True also
    checks every PL output word against the bit-exact model (gat_pl)."""

    def __init__(self, num_classes: int = 100, heads: int = 32, mlp_hidden: int = 512, embed_dim: int = 256,
                 calib_scale: Optional[torch.Tensor] = None):
        super().__init__()
        self.heads = heads
        self.quant_in = LSQPerChannel(channels=FEAT, qbits=8, signed=True)
        if calib_scale is not None:
            self.quant_in.s.data.copy_(torch.as_tensor(calib_scale, dtype=torch.float32))
        self.gats = nn.ModuleList([GATHead() for _ in range(heads)])
        self.mlp = nn.Sequential(nn.Linear(FEAT * heads + FEAT, mlp_hidden), nn.ReLU(inplace=True), nn.Dropout(0.3),
                                 nn.Linear(mlp_hidden, embed_dim), nn.ReLU(inplace=True))
        self.cls = CosineClassifier(embed_dim, num_classes, init_scale=20.0)

    def forward(self, feats16, edge_index, batch, pl=None, verify: bool = False):
        B = feats16.size(0)
        xq = self.quant_in(feats16.reshape(-1, FEAT))
        src, dst = edge_index[0], edge_index[1]
        if pl is not None:
            pl.set_graph(src.cpu().numpy(), dst.cpu().numpy(), xq.size(0))
        hs = []
        for gat in self.gats:
            Wh, alpha = gat.inputs(xq, src, dst)
            if pl is None:
                h = torch.zeros_like(Wh).index_add_(0, src, alpha.unsqueeze(1) * Wh[dst])
            else:
                h = torch.from_numpy(pl.aggregate(Wh.detach().cpu().double().numpy(),
                                                  alpha.detach().cpu().double().numpy(), verify=verify)).to(Wh)
            hs.append(F.elu(h + gat.bias))
        g = segment_mean(torch.cat(hs, dim=1), batch, B)
        skip = segment_mean(xq, batch, B)
        return self.cls(self.mlp(torch.cat([g, skip], dim=1)))


def smoothed_ce(logits: torch.Tensor, y: torch.Tensor, eps: float) -> torch.Tensor:
    t = F.one_hot(y, num_classes=logits.size(1)).float()
    if eps > 0:
        t = (1.0 - eps) * t + eps / logits.size(1)
    return -(t * F.log_softmax(logits, dim=1)).sum(1).mean()


# ============================================================================ data
CACHE_FILES = {
    # PL-18 names: training features exported through the augmenting transform (one frozen random
    # augmentation per image), PCA fitted on augmented images.
    "pl18": dict(train="cifar100_train_feats16_pca.bin", test="cifar100_test_feats16_pca.bin",
                 mean="pca16_mean.npy", comp="pca16_components.npy"),
    # Training features from the un-augmented images (the test transform), PCA fitted on them.
    "clean": dict(train="cifar100_train_feats16_pca_clean.bin", test="cifar100_test_feats16_pca_clean.bin",
                  mean="pca16_clean_mean.npy", comp="pca16_clean_components.npy"),
}
LABEL_FILES = dict(train="cifar100_train_lbls.npy", test="cifar100_test_lbls.npy")


def patch_features(imgs: torch.Tensor, backbone: nn.Module) -> torch.Tensor:
    """[B, 3, H, W] -> [B, patches, channels] (MobileNetV2 features at 128x128: [B, 16, 1280])."""
    with torch.no_grad():
        return backbone(imgs).flatten(2).permute(0, 2, 1).cpu()


def fit_pca16(dataset, backbone, n_imgs: int = 400, batch: int = 256, seed: int = 0) -> Tuple[np.ndarray, np.ndarray]:
    """PCA(16) of the patch features of n_imgs evenly spaced images: (mean [C], components [C, 16]).
    torch.pca_lowrank is randomised; it runs under a fixed seed (the global RNG is restored)."""
    idx = np.linspace(0, len(dataset) - 1, num=min(n_imgs, len(dataset)), dtype=int)
    loader = torch.utils.data.DataLoader(torch.utils.data.Subset(dataset, idx), batch_size=batch, shuffle=False)
    rows = []
    for im, _ in loader:
        f = patch_features(im, backbone)
        rows.append(f.reshape(-1, f.shape[-1]))
    X = torch.cat(rows)
    mu = X.mean(0)
    state = torch.get_rng_state()
    try:
        torch.manual_seed(seed)
        _, _, V = torch.pca_lowrank(X - mu, q=16)            # as in the PL-18 notebook
    finally:
        torch.set_rng_state(state)
    return mu.numpy().astype(np.float32), V[:, :16].numpy().astype(np.float32)


def export_features(dataset, backbone, mu: np.ndarray, P: np.ndarray, fea_path: str, lbl_path: str,
                    batch: int = 256, log: Callable[[str], None] = print) -> None:
    """Write [N, 16, 16] float32 PCA features (raw .bin, dataset order) and int64 labels (.npy)."""
    n, done, t0 = len(dataset), 0, time.time()
    lbls = []
    tmp = fea_path + ".partial"
    with open(tmp, "wb") as fh:
        for im, y in torch.utils.data.DataLoader(dataset, batch_size=batch, shuffle=False):
            f = patch_features(im, backbone).numpy()
            Y = ((f.reshape(-1, f.shape[-1]) - mu[None, :]) @ P).reshape(f.shape[0], f.shape[1], 16)
            Y.astype(np.float32).tofile(fh)
            lbls.append(np.asarray(y, dtype=np.int64))
            done += im.shape[0]
            if done % (batch * 8) < batch or done == n:
                log(f"  {done}/{n} images ({(time.time() - t0) / 60:.1f} min)")
    os.replace(tmp, fea_path)                    # a partial export never looks like a finished one
    np.save(lbl_path, np.concatenate(lbls))


def cache_complete(folder: str, variant: str, n_train: int, n_test: int) -> bool:
    c = CACHE_FILES[variant]
    want = {c["train"]: n_train * PATCHES * FEAT * 4, c["test"]: n_test * PATCHES * FEAT * 4}
    ok = all(os.path.isfile(os.path.join(folder, f)) and os.path.getsize(os.path.join(folder, f)) == sz
             for f, sz in want.items())
    return ok and all(os.path.isfile(os.path.join(folder, f)) for f in LABEL_FILES.values())


def load_cache(folder: str, variant: str, n_train: int, n_test: int):
    """(train_x [N,16,16] float32, train_y int64, test_x, test_y) loaded into memory."""
    c = CACHE_FILES[variant]
    tx = np.fromfile(os.path.join(folder, c["train"]), dtype=np.float32).reshape(n_train, PATCHES, FEAT)
    vx = np.fromfile(os.path.join(folder, c["test"]), dtype=np.float32).reshape(n_test, PATCHES, FEAT)
    ty = np.load(os.path.join(folder, LABEL_FILES["train"])).astype(np.int64)
    vy = np.load(os.path.join(folder, LABEL_FILES["test"])).astype(np.int64)
    if ty.shape != (n_train,) or vy.shape != (n_test,):
        raise ValueError(f"label files have {ty.shape} / {vy.shape} entries, expected {n_train} / {n_test}")
    return tx, ty, vx, vy


def synthetic_data(n_train: int, n_test: int, classes: int, seed: int = 0, noise: float = 2.0):
    """Class prototypes plus noise in the cached-feature format, for smoke tests without data."""
    rng = np.random.default_rng(seed)
    protos = rng.normal(0, 1, size=(classes, PATCHES, FEAT)).astype(np.float32)

    def draw(n):
        y = rng.integers(0, classes, n)
        return (protos[y] + noise * rng.normal(0, 1, size=(n, PATCHES, FEAT))).astype(np.float32), y.astype(np.int64)

    tx, ty = draw(n_train)
    vx, vy = draw(n_test)
    return tx, ty, vx, vy


def stratified_holdout(labels: np.ndarray, per_class: int, seed: int) -> Tuple[np.ndarray, np.ndarray]:
    """(train_idx, val_idx): per_class examples of every class held out, chosen with seed."""
    rng = np.random.default_rng(seed)
    val = []
    for c in np.unique(labels):
        ids = np.flatnonzero(labels == c)
        if len(ids) <= per_class:
            raise ValueError(f"class {c} has {len(ids)} examples, cannot hold out {per_class}")
        val.append(rng.choice(ids, per_class, replace=False))
    val_idx = np.sort(np.concatenate(val))
    return np.setdiff1d(np.arange(labels.size), val_idx), val_idx


def calib_scale(train_x: np.ndarray) -> torch.Tensor:
    """Initial LSQ step per channel: (q99.8 - q0.2) / 255 of the training features."""
    flat = np.asarray(train_x, dtype=np.float32).reshape(-1, FEAT)
    lo, hi = np.quantile(flat, [0.002, 0.998], axis=0)
    return torch.from_numpy(((hi - lo) / 255.0).astype(np.float32))


# ============================================================================ evaluation
def evaluate(model, loader, *, k: int, device="cpu", pl=None, verify: bool = False,
             max_batches: Optional[int] = None) -> Tuple[float, float]:
    """(accuracy, seconds). An IP error (GNNACCError) propagates: no accuracy from a failed call."""
    model.eval()
    correct = total = 0
    t0 = time.time()
    with torch.no_grad():
        for i, (x, y) in enumerate(loader):
            if max_batches is not None and i >= max_batches:
                break
            ei, bt = knn_graph(x, k=k)
            out = model(x.to(device), ei.to(device), bt.to(device), pl=pl, verify=verify)
            correct += int((out.argmax(1).cpu() == y).sum())
            total += int(y.numel())
    return correct / max(1, total), time.time() - t0


def probe(model, x: torch.Tensor, *, k: int, pl, device="cpu") -> Dict[str, float]:
    """One fixed batch through the CPU path and through the PL path with verification.
    probe_mismatch_words must be 0: it counts PL output words that differ from the bit-exact model
    on the same inputs. The logit difference to the CPU path is the quantisation effect."""
    model.eval()
    with torch.no_grad():
        ei, bt = knn_graph(x, k=k)
        cpu = model(x.to(device), ei.to(device), bt.to(device))
        before = pl.stats["mismatch_words"]
        out = model(x.to(device), ei.to(device), bt.to(device), pl=pl, verify=True)
    return dict(probe_mismatch_words=int(pl.stats["mismatch_words"] - before),
                probe_logit_maxdiff=float((cpu - out).abs().max()),
                probe_argmax_agree=float((cpu.argmax(1) == out.argmax(1)).float().mean()))


# ============================================================================ run bookkeeping
class RunLog:
    """One row per epoch in log.csv (columns of the first row; later extra keys only in the
    JSON lines file) and in log.jsonl (every key). Appends when resuming."""

    def __init__(self, folder: str, resume: bool):
        self.csv_path = os.path.join(folder, "log.csv")
        self.jsonl_path = os.path.join(folder, "log.jsonl")
        if not resume:
            for p in (self.csv_path, self.jsonl_path):
                if os.path.exists(p):
                    os.remove(p)
        self.fields: Optional[List[str]] = None
        if os.path.isfile(self.csv_path):
            with open(self.csv_path, newline="") as f:
                self.fields = next(csv.reader(f), None)

    def write(self, row: Dict[str, object]) -> None:
        with open(self.jsonl_path, "a") as f:
            f.write(json.dumps(row, default=float) + "\n")
        new = self.fields is None
        if new:
            self.fields = list(row)
        with open(self.csv_path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=self.fields, extrasaction="ignore", restval="")
            if new:
                w.writeheader()
            w.writerow(row)

    def rows(self) -> List[Dict[str, object]]:
        if not os.path.isfile(self.jsonl_path):
            return []
        with open(self.jsonl_path) as f:
            return [json.loads(line) for line in f if line.strip()]


# Settings a resumed run must share with its checkpoint (NUM_EPOCHS too: the cosine schedule depends on it).
CONFIG_KEYS = ("DATA", "CACHE_VARIANT", "VAL_PER_CLASS", "HEADS", "K_KNN", "NUM_CLASSES", "SEED", "BATCH_SIZE",
               "NUM_EPOCHS", "LR_MAIN", "LR_LSQ", "WEIGHT_DECAY", "ETA_MIN")


def save_checkpoint(path: str, *, model, opt, sched, epoch: int, best: Dict[str, float], config: Dict[str, object]):
    tmp = path + ".tmp"
    torch.save(dict(model=model.state_dict(), opt=opt.state_dict(), sched=sched.state_dict(), epoch=epoch,
                    best=best, config=config, torch_rng=torch.get_rng_state()), tmp)
    os.replace(tmp, path)


def load_checkpoint(path: str, config: Dict[str, object]):
    st = torch.load(path, map_location="cpu", weights_only=False)
    diff = {k: (st["config"].get(k), config.get(k)) for k in CONFIG_KEYS if st["config"].get(k) != config.get(k)}
    if diff:
        raise ValueError(f"checkpoint {path} was made with other settings {diff}; use another RUN_DIR or RESUME=False")
    return st


def read_log(folder: str) -> List[Dict[str, object]]:
    """The rows of <folder>/log.jsonl (empty list when there is none)."""
    p = os.path.join(folder, "log.jsonl")
    if not os.path.isfile(p):
        return []
    with open(p) as f:
        return [json.loads(line) for line in f if line.strip()]


# ============================================================================ curves
def _series(rows, key):
    x = np.array([r["epoch"] for r in rows], dtype=float)
    y = np.array([np.nan if r.get(key) is None else float(r[key]) for r in rows], dtype=float)
    return x, y


def plot_curves(rows: Sequence[Dict[str, object]], path: str, *, n_val: Optional[int] = None):
    """Training curves of a run: loss; train / validation accuracy on the CPU and the PL with PL
    faults marked; hottest temperature sensor; slowest CPU core clock. Panels without data are
    left out. Plain matplotlib (page width 7.2 in, text 9 / 8 / 7 pt). Returns the figure."""
    import matplotlib
    import matplotlib.pyplot as plt

    rows = [r for r in rows if r.get("epoch") is not None]
    if not rows:
        raise ValueError("no epochs logged yet")
    plt.rcParams.update({"font.size": 9, "axes.titlesize": 9, "axes.labelsize": 9, "legend.fontsize": 8,
                         "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.spines.top": False,
                         "axes.spines.right": False, "legend.frameon": False, "axes.titlelocation": "left",
                         "xtick.direction": "out", "ytick.direction": "out", "savefig.dpi": 200,
                         "savefig.bbox": "tight"})
    ep, loss = _series(rows, "loss")
    panels = ["loss", "acc"]
    if np.isfinite(_series(rows, "temp_max_c")[1]).any():
        panels.append("temp")
    if np.isfinite(_series(rows, "cpu_mhz_min")[1]).any():
        panels.append("cpu")
    heights = {"loss": 1.6, "acc": 2.2, "temp": 1.1, "cpu": 1.1}
    fig, axes = plt.subplots(len(panels), 1, sharex=True, figsize=(7.2, 1.25 * sum(heights[p] for p in panels)),
                             gridspec_kw=dict(height_ratios=[heights[p] for p in panels], hspace=0.55))
    axes = np.atleast_1d(axes)
    GREY, BLUE, BLACK, ALARM = "#7A7A7A", "#0072B2", "#000000", "#C0143C"
    for i, (name, ax) in enumerate(zip(panels, axes)):
        ax.text(-0.075, 1.04, "abcd"[i], transform=ax.transAxes, fontweight="bold", fontsize=10, va="bottom")
        if name == "loss":
            ok = np.isfinite(loss)
            ax.plot(ep[ok], loss[ok], color=BLACK, lw=1.2)
            ax.set_ylabel("Training loss")
            ax.set_title(f"Training loss {loss[ok][0]:.2f} at epoch {ep[ok][0]:.0f}, "
                         f"{loss[ok][-1]:.2f} at epoch {ep[ok][-1]:.0f}")
        elif name == "acc":
            _, tr = _series(rows, "train_acc")
            _, vc = _series(rows, "val_acc_cpu")
            _, vp = _series(rows, "val_acc_pl")
            nv = f" (n = {n_val / 1000:.0f}k)" if n_val and n_val >= 1000 else (f" (n = {n_val})" if n_val else "")
            ax.plot(ep, tr, color=GREY, lw=1.0, label="train")
            ax.plot(ep, vc, color=BLACK, lw=1.2, marker="o", ms=2.5, label=f"validation, CPU path{nv}")
            if np.isfinite(vp).any():
                okp = np.isfinite(vp)
                ax.plot(ep[okp], vp[okp], color=BLUE, lw=1.2, ls="--", marker="s", ms=2.5,
                        label=f"validation, GNNACC PL{nv}")
            _, mism = _series(rows, "probe_mismatch_words")
            err = np.array([bool(r.get("pl_error")) for r in rows])
            fault = (np.nan_to_num(mism) > 0) | err
            if fault.any():
                yv = np.where(np.isfinite(vp), vp, vc)
                ax.plot(ep[fault], yv[fault], ls="none", marker="x", ms=6, mew=1.5, color=ALARM,
                        label="PL fault (probe mismatch or IP error)")
            both = np.isfinite(vp) & np.isfinite(vc)
            if fault.any():
                t = f"PL faults in {int(fault.sum())} of {int((np.isfinite(vp) | err).sum())} PL-checked epochs " \
                    f"(first at epoch {ep[fault][0]:.0f})"
            elif both.any():
                t = f"PL validation accuracy within {100 * np.max(np.abs(vp[both] - vc[both])):.1f} points " \
                    f"of the CPU path"
            else:
                t = f"Validation accuracy peaks at {np.nanmax(vc):.3f} (epoch {ep[np.nanargmax(vc)]:.0f})"
            ax.set_title(t)
            ax.set_ylabel("Accuracy")
            lo = np.nanmin(np.concatenate([tr, vc, vp]))
            hi = np.nanmax(np.concatenate([tr, vc, vp]))
            ax.set_ylim(lo - 0.08 * (hi - lo + 1e-9), hi + 0.55 * (hi - lo + 1e-9))   # a band for the key
            ax.legend(loc="upper left", ncol=2, handlelength=2.2, columnspacing=1.5, borderaxespad=0.2)
        elif name == "temp":
            _, t = _series(rows, "temp_max_c")
            ok = np.isfinite(t)
            ax.plot(ep[ok], t[ok], color=BLACK, lw=1.0, marker="o", ms=2)
            ax.set_ylabel("°C")
            ax.set_title(f"Hottest temperature sensor {np.min(t[ok]):.0f} to {np.max(t[ok]):.0f} °C")
        elif name == "cpu":
            _, c = _series(rows, "cpu_mhz_min")
            _, cmax = _series(rows, "cpu_mhz_max_allowed")
            ok = np.isfinite(c)
            ax.plot(ep[ok], c[ok], color=BLACK, lw=1.0, marker="o", ms=2)
            ax.set_ylabel("MHz")
            thr = int(np.sum(c[ok] < np.nan_to_num(cmax[ok], nan=np.inf)))
            mx = np.nanmax(cmax) if np.isfinite(cmax).any() else float("nan")
            ax.set_title(f"Slowest CPU core {np.min(c[ok]):.0f} to {np.max(c[ok]):.0f} MHz "
                         f"(maximum {mx:.0f} MHz; below it in {thr} epochs)")
        ax.margins(x=0.02)
        if name != "acc":
            ax.margins(y=0.12)
    axes[-1].set_xlabel("Epoch")
    axes[-1].xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
    fig.savefig(path)
    return fig
