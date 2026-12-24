"""Training, bit allocation and export for ACCORD-IC (torch).

Recipe of paper Sec. 7: AdamW, 360 epochs, cosine decay after an 18-epoch warm-up, batch 128, learning
rate 1e-3 -> 1e-5, weight decay 1e-4, penalties with weights (0.4, 0.2, 0.3, 0.1, 0.1, 0.2). Details the
paper leaves open (penalty definitions, the exact objective, selection of checkpoints) are listed in
docs/ASSUMPTIONS.md.

Objective: CE(z_B) + CE(z) + sum_k w_k penalty_k, where z is what the hardware will show: z_B for a frame whose margin passes the
exit test, z_B + dz_G for the others, with as many destinations served as at run time (``TrainSpec.served_shares``, the rates of the
paper's Fig. 3, drawn anew for every image). A graph head that is trained with every destination served and then gets a fifth of
them corrects a fifth as much as it should. The exit threshold and the request rule are fitted afterwards on the held-out split
(accord.export.calibrate).

The demonstration network of this repository (models/digits) comes from this loop; the paper's runs on CIFAR images do not.
"""
from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from ..model.network import AccordNet
from ..model.spec import PAPER_TRAINING, RelationSpec, SBESpec, TrainSpec
from . import penalties as P
from .bitalloc import allocate_bits
from .schedule import lr_at


@dataclass
class RunConfig:
    out_dir: str
    seed: int = 0
    epochs: int = PAPER_TRAINING.epochs
    warmup_epochs: int = PAPER_TRAINING.warmup_epochs
    batch_size: int = PAPER_TRAINING.batch_size
    lr_start: float = PAPER_TRAINING.lr_start
    lr_end: float = PAPER_TRAINING.lr_end
    weight_decay: float = PAPER_TRAINING.weight_decay
    grad_clip: float = 0.0              # [choice] off: the paper lists no clipping
    device: str = "cuda" if torch.cuda.is_available() else "cpu"
    sbe_spec: SBESpec = field(default_factory=SBESpec)
    rel_spec: RelationSpec = field(default_factory=RelationSpec)
    train_spec: TrainSpec = PAPER_TRAINING
    log_every: int = 50


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    torch.backends.cudnn.deterministic = True      # not a guarantee of bitwise equality across hardware


def draw_degrees(images: int, tokens: int, shares: tuple, device, generator=None):
    """Neighbours per destination (images, tokens): 1 with probability shares[0], 2 with probability shares[1], otherwise 0."""
    u = torch.rand(images, tokens, device=device, generator=generator)
    return (u < shares[0] + shares[1]).long() + (u < shares[1]).long()


def base_margin(out: dict):
    top2 = out["zB"].topk(2, dim=-1).values
    return top2[:, 0] - top2[:, 1]


def visible(net: AccordNet, out: dict):
    """The logits the hardware shows, at the exit threshold of the training."""
    live = (base_margin(out).detach() < net.rel.spec.theta_train).to(out["zB"].dtype)
    return out["zB"] + live[:, None] * out["dz"].to(out["zB"].dtype)


def penalty_terms(net: AccordNet, out: dict, y, served: tuple) -> dict:
    """The six penalties of Sec. 7 on one batch (definitions: accord/train/penalties.py)."""
    s = net.rel.spec
    a = s.anchor
    margin = base_margin(out)
    correct = (out["zB"].detach().argmax(-1) == y).float()
    # the gap that counts is the one the image makes: a graph that is the same for every image would close at once and be worth
    # little (the paper's control with a static context loses 5.3 points)
    own = out["scores"] - out["scores"].mean(0, keepdim=True)
    return dict(
        certifiability=P.certifiability(own, out["q"], out["k"], degrees=tuple(enumerate(served, 1)), anchor=a, sigma=s.sigma),
        mode=P.mode(margin, theta=s.theta_train, temperature=s.exit_temperature),
        envelope=P.envelope(out["q_pre"], out["k_pre"], out["m_pre"], out["dz_pre"], q_lim=float(a.XBAR),
                            m_lim=float(1 << (a.SHADOW_BITS - 1)), dz_lim=s.dz_lim),
        bank_replay=P.bank_replay(out["sel"], net.rel.bank_onehot.double()),
        representation=P.representation(net.rel.representation_errors()),
        calibration=P.calibration(margin, correct, theta=s.theta_train, temperature=s.exit_temperature),
    )


def objective(net: AccordNet, out: dict, y, weights: dict, with_parts: bool = False, served: tuple = PAPER_TRAINING.served_shares):
    """(loss, parts): the training loss and, if asked, its terms as floats (reading them synchronizes the device)."""
    unit = net.unit
    ce_base = F.cross_entropy(out["zB"] / unit, y)
    ce_visible = F.cross_entropy(visible(net, out) / unit, y)
    pen = penalty_terms(net, out, y, served)
    loss = ce_base + ce_visible + P.total(pen, weights)
    if not with_parts:
        return loss, {}
    return loss, dict(ce_base=float(ce_base.detach()), ce_visible=float(ce_visible.detach()),
                      **{k: float(v.detach()) if torch.is_tensor(v) else float(v) for k, v in pen.items()})


@torch.no_grad()
def evaluate(net: AccordNet, loader, device, served: tuple = PAPER_TRAINING.served_shares) -> dict:
    """Accuracy of the base logits and of the visible ones on a loader, and the share of the images that exit. The served
    destinations are drawn as in training, by a fixed seed: the deployed policy needs the calibrated contract."""
    net.eval()
    gen = torch.Generator(device=device).manual_seed(0)
    n = ok_base = ok_visible = left = 0
    for x, y in loader:
        x, y = x.to(device), y.to(device)
        out = net(x, draw_degrees(len(y), net.rel.spec.anchor.N, served, device, gen))
        n += len(y)
        ok_base += int((out["zB"].argmax(-1) == y).sum())
        ok_visible += int((visible(net, out).argmax(-1) == y).sum())
        left += int((base_margin(out) >= net.rel.spec.theta_train).sum())
    return dict(base_acc=ok_base / n, visible_acc=ok_visible / n, exits=left / n, n=n)


def save_checkpoint(path, net, opt, epoch: int, cfg: RunConfig) -> None:
    torch.save(dict(model=net.state_dict(), opt=opt.state_dict(), epoch=epoch,
                    sbe_spec=cfg.sbe_spec, rel_spec=cfg.rel_spec, seed=cfg.seed), path)


def build_net(ckpt: dict | None, sbe_spec: SBESpec, rel_spec: RelationSpec) -> AccordNet:
    if ckpt is not None:
        sbe_spec, rel_spec = ckpt["sbe_spec"], ckpt["rel_spec"]
    net = AccordNet(sbe_spec, rel_spec)
    if ckpt is not None:
        net.load_state_dict(ckpt["model"])
    return net


def train(cfg: RunConfig, train_loader, heldout_loader, resume: bool = False) -> dict:
    out_dir = Path(cfg.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    seed_everything(cfg.seed)
    dev = torch.device(cfg.device)
    net = AccordNet(cfg.sbe_spec, cfg.rel_spec).to(dev)
    opt = torch.optim.AdamW(net.parameters(), lr=cfg.lr_start, weight_decay=cfg.weight_decay)
    start = 0
    last = out_dir / "last.pt"
    if resume and last.exists():
        ck = torch.load(last, map_location=dev, weights_only=False)
        net.load_state_dict(ck["model"])
        opt.load_state_dict(ck["opt"])
        start = ck["epoch"] + 1
    weights, served = cfg.train_spec.weights(), cfg.train_spec.served_shares
    steps = len(train_loader)
    log = (out_dir / "log.jsonl").open("a")
    hist = {}
    for epoch in range(start, cfg.epochs):
        net.train()
        t0 = time.time()
        for it, (x, y) in enumerate(train_loader):
            lr = lr_at(epoch + it / steps, epochs=cfg.epochs, warmup=cfg.warmup_epochs,
                       lr_max=cfg.lr_start, lr_min=cfg.lr_end)
            for g in opt.param_groups:
                g["lr"] = lr
            x, y = x.to(dev, non_blocking=True), y.to(dev, non_blocking=True)
            logging = it % cfg.log_every == 0
            out = net(x, draw_degrees(len(y), net.rel.spec.anchor.N, served, dev))
            loss, parts = objective(net, out, y, weights, with_parts=logging, served=served)
            if logging:
                if not torch.isfinite(loss):
                    raise FloatingPointError(f"non-finite loss at epoch {epoch}, step {it}: {parts}")
                log.write(json.dumps(dict(kind="step", epoch=epoch, step=it, lr=lr, loss=float(loss.detach()),
                                          **parts)) + "\n")
            opt.zero_grad(set_to_none=True)
            loss.backward()
            if cfg.grad_clip > 0:
                torch.nn.utils.clip_grad_norm_(net.parameters(), cfg.grad_clip)
            opt.step()
        hist = evaluate(net, heldout_loader, dev, served)
        log.write(json.dumps(dict(kind="epoch", epoch=epoch, seconds=time.time() - t0, split="heldout",
                                  **hist)) + "\n")
        log.flush()
        save_checkpoint(last, net, opt, epoch, cfg)
    return hist


# --------------------------------------------------------------------------- bit allocation
@torch.no_grad()
def layer_sensitivity(net: AccordNet, loader, device, *, batches: int = 8, lo_bits: int = 3) -> list[float]:
    """Omega_l for the hidden convolutions of the SBE: the increase of the base cross-entropy when that
    layer's weights are rounded to ``lo_bits`` (symmetric, per-tensor), all other layers unchanged."""
    from brevitas.nn import QuantConv2d
    net.eval()
    convs = [m for m in net.sbe.features.body if isinstance(m, QuantConv2d)][1:-1]    # hidden layers

    def loss() -> float:
        tot, n = 0.0, 0
        for b, (x, y) in enumerate(loader):
            if b >= batches:
                break
            out = net(x.to(device))
            tot += float(F.cross_entropy(out["zB"] / net.unit, y.to(device), reduction="sum"))
            n += len(y)
        return tot / n

    base, omega = loss(), []
    for conv in convs:
        w0 = conv.weight.data.clone()
        qmax = 2 ** (lo_bits - 1) - 1
        step = w0.abs().max() / qmax
        conv.weight.data.copy_(torch.round(w0 / step).clamp(-qmax - 1, qmax) * step)
        omega.append(max(loss() - base, 1e-9))
        conv.weight.data.copy_(w0)
    return omega


def reallocate(spec: SBESpec, sensitivity, *, budget: float | None = None) -> SBESpec:
    """New layer layout: hidden stages get the widths of ``allocate_bits`` (3..6, parameter-weighted mean
    at most ``budget``, default the current mean of those stages); the stem and the lattice stage keep theirs."""
    from dataclasses import replace
    hidden = list(range(1, len(spec.stages) - 1))
    params = [spec.conv_params()[i] for i in hidden]
    cur = sum(spec.stages[i].w_bits * p for i, p in zip(hidden, params)) / sum(params)
    bits = allocate_bits(sensitivity, params, budget=cur if budget is None else budget)
    stages = list(spec.stages)
    for i, b in zip(hidden, bits):
        stages[i] = replace(stages[i], w_bits=b, a_bits=b)
    return replace(spec, stages=tuple(stages))


# ------------------------------------------------------------------------------------ export
@torch.no_grad()
def export_checkpoint(ckpt_path, out_dir, calib_loader, device) -> dict:
    """Write ``qparams.npz`` (integer relation tables) and ``calib.npz`` (lattice H, integer base logits
    zB, labels y of the calibration split) for ``python -m accord.export.cli``."""
    ck = torch.load(ckpt_path, map_location=device, weights_only=False)
    net = build_net(ck, SBESpec(), RelationSpec()).to(device).eval()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    H, zB, Y = [], [], []
    for x, y in calib_loader:
        H_, z_ = net.sbe(x.to(device))
        H.append(H_.cpu().numpy().astype(np.int16))
        zB.append(torch.round(z_ * net.unit).cpu().numpy().astype(np.int64))
        Y.append(y.numpy())
    np.savez(out_dir / "calib.npz", H=np.concatenate(H), zB=np.concatenate(zB), y=np.concatenate(Y))
    from ..export.qparams import save_qparams
    save_qparams(out_dir / "qparams.npz", net.rel.qparams())
    return dict(frames=int(sum(len(h) for h in H)), checkpoint_epoch=int(ck["epoch"]), seed=int(ck["seed"]))
