"""Learning-rate schedule of the paper: linear warm-up, then cosine decay to the final rate."""
from __future__ import annotations

import math


def lr_at(epoch: float, *, epochs: int = 360, warmup: int = 18, lr_max: float = 1e-3,
          lr_min: float = 1e-5) -> float:
    """Learning rate at a (fractional) epoch.

    [paper] 18-epoch warm-up, cosine decay, 1e-3 -> 1e-5 over 360 epochs. [choice] the warm-up
    ramps linearly from ``lr_min`` to ``lr_max``; the cosine then starts at ``lr_max`` and ends at
    ``lr_min`` at the last epoch.
    """
    if epoch < 0 or epoch > epochs:
        raise ValueError("epoch outside [0, epochs]")
    if epoch < warmup:
        return lr_min + (lr_max - lr_min) * epoch / warmup
    t = (epoch - warmup) / max(1, epochs - warmup)
    return lr_min + 0.5 * (lr_max - lr_min) * (1.0 + math.cos(math.pi * t))
