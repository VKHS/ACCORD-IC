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

from .. import theory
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


def _sort_desc(x):
    m = _mod(x)
    return m.sort(x, dim=-1, descending=True).values if m is not np else -np.sort(-x, axis=-1)


def certifiability(scores, *, topr: int = 2, t_target: int = 2, anchor: Anchor = ANCHOR, sigma: int = 0):
    """Hinge on the Top-R boundary gap against the closure condition of Lemma 3 (ii), Delta > 2 Gamma_bar_t.

    ``scores`` (..., N, N): reference scores s_ij in score units with the diagonal pre-set to a large
    negative number. Zero once every destination's gap reaches 2 Gamma_bar_t at depth ``t_target``.
    """
    s = _sort_desc(scores)
    delta = s[..., topr - 1] - s[..., topr]
    need = 2 * theory.gamma_bar(t_target, anchor, sigma)
    return _relu(1.0 - delta / need).mean()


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
