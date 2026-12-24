"""The six training penalties.

The paper (Sec. 7, Training) names certifiability, mode, envelope, bank/replay, representation and
calibration penalties and gives their weights (0.4, 0.2, 0.3, 0.1, 0.1, 0.2); it does not define them.
The definitions below are implementation choices, each the simplest differentiable quantity that
pushes the model toward the property its name states (docs/ASSUMPTIONS.md).

Every function works on NumPy arrays and on torch tensors alike (only operators and methods both
provide are used), so the formulas are tested here with NumPy and used unchanged in training.
"""
from __future__ import annotations

import numpy as np

from ..config import ANCHOR, Anchor


def _mod(x):
    name = type(x).__module__.split(".")[0]
    if name == "torch":
        import torch
        return torch
    return np


def _relu(x):
    return (x + abs(x)) / 2


def _sigmoid(x):
    return 1.0 / (1.0 + _mod(x).exp(-x))


def _boundary(scores, r: int):
    """The candidates on both sides of the Top-r boundary of every destination: (values, indices) of the r-th and the (r+1)-th score."""
    m = _mod(scores)
    if m is np:
        at = np.argsort(-scores, axis=-1, kind="stable")[..., r - 1:r + 1]
        return np.take_along_axis(scores, at, axis=-1), at
    top = scores.topk(r + 1, dim=-1)
    return top.values[..., r - 1:], top.indices[..., r - 1:]


def score_widths(q, k, t: int, anchor: Anchor = ANCHOR, sigma: int = 0):
    """How wide the interval of every score s_ij can still be after t uniformly disclosed planes, from the words themselves: with
    residual intervals of width e the products of one coordinate differ by at most e (|q| + e) + e (|k| + e) (proof of Lemma 2)."""
    e = (1 << (anchor.DB - t)) - 1
    w = e * (abs(q).sum(-1)[..., :, None] + abs(k).sum(-1)[..., None, :]) + 2 * anchor.DS * e * e
    return w / float(1 << sigma) + (1 if sigma else 0)                          # two roundings of at most 1/2


def certifiability(scores, q, k, *, degrees: tuple = ((2, 1.0),), depths: tuple | None = None, anchor: Anchor = ANCHOR, sigma: int = 0):
    """How many residual planes the destinations still need, as a fraction of all, made differentiable: the mean over the
    disclosure depths t = 0 .. B - 1 of a hinge on the Top-R boundary gap Delta = s_(R) - s_(R+1) against the closure condition
    of Lemma 3 (i), Delta > w_+ + w_-, with the widths of the two scores at the boundary.

    ``scores`` (..., N, N): reference scores s_ij in score units with the diagonal pre-set to a large negative number; ``q``, ``k``
    (..., N, d_s): the q10 words. ``degrees``: the requested degrees R with their weights, for instance the shares in which the
    request rule asks for them; the penalty is the weighted mean over them. A destination whose gap exceeds the widths at t = 0
    costs nothing: it closes with its q6 prefixes, as 87 % of the requested ones do in the paper (Fig. 3). The condition of a large
    depth is met first and pulls a small gap up to the condition of the next one. The widths are taken as constants: the
    gradient widens gaps and does not shrink words."""
    depths = tuple(range(anchor.DB)) if depths is None else depths
    m = _mod(scores)
    const = (lambda x: x) if m is np else (lambda x: x.detach())
    pick = (lambda x, at: np.take_along_axis(x, at, axis=-1)) if m is np else (lambda x, at: x.gather(-1, at))
    widths = {t: const(score_widths(q, k, t, anchor, sigma)) for t in depths}
    loss = 0.0
    for r, weight in degrees:
        top, at = _boundary(scores, r)
        delta = top[..., 0] - top[..., 1]
        for t in depths:
            w = pick(m.broadcast_to(widths[t], scores.shape), at).sum(-1)
            loss = loss + weight * _relu(1.0 - delta / w).mean()
    return loss / (len(depths) * sum(w for _, w in degrees))


def mode(margin, *, theta: float, temperature: float, target_rate: float = 0.74):
    """Squared deviation of the soft exit rate from a target. ``margin`` is the winner-rival margin of
    the base logits. [choice] the default target is the 74% base-exit share the paper reports for the
    optimized design (Fig. 3)."""
    p = _sigmoid((margin - theta) / temperature)
    return (p.mean() - target_rate) ** 2


def envelope(q_pre, k_pre, m_pre, dz_pre, *, q_lim: float, m_lim: float, dz_lim: float):
    """Mean relative excess of the pre-saturation q10 words, shadow messages and graph correction over
    their contract limits (x-bar, the shadow range, out_range). Zero inside the envelope."""
    def excess(x, lim):
        return _relu(abs(x) - lim).mean() / lim
    return (excess(q_pre, q_lim) + excess(k_pre, q_lim) + excess(m_pre, m_lim) + excess(dz_pre, dz_lim)) / 4


def bank_replay(select_w, bank_onehot):
    """Expected payload-bank conflicts. ``select_w`` (..., N_dest, N_src): Top-R selection weights in
    [0, 1]; ``bank_onehot`` (N_src, banks): the bank of every source row. A bank that serves more than
    one selected source of a destination conflicts; the penalty is the mean excess over one."""
    per_bank = select_w @ bank_onehot
    return _relu(per_bank - 1.0).sum(-1).mean()


def representation(errors):
    """Mean squared quantization error in step units, (w - Q(w)) / step, over a list of tensors."""
    return sum((e ** 2).mean() for e in errors) / len(errors)


def calibration(margin, correct, *, theta: float, temperature: float, eps: float = 1e-6):
    """Binary cross-entropy between the soft exit decision and base correctness: the exit test should
    fire where the base engine is right. ``correct`` is 1 for correct base predictions, else 0."""
    p = _sigmoid((margin - theta) / temperature)
    m = _mod(p)
    return -(correct * m.log(p + eps) + (1.0 - correct) * m.log(1.0 - p + eps)).mean()


def total(penalties: dict, weights: dict):
    """Weighted sum over the named penalties."""
    if set(penalties) != set(weights):
        raise ValueError(f"penalties {sorted(penalties)} do not match weights {sorted(weights)}")
    return sum(weights[k] * penalties[k] for k in weights)
