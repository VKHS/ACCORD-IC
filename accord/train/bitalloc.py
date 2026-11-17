"""Sensitivity-aware bit allocation (paper Sec. 7 cites [6]; the procedure is not given).

[choice] Each layer l has a measured sensitivity Omega_l (the loss increase when its weights are
quantized to the lowest candidate precision) and n_l parameters. Quantization noise power of a b-bit
uniform quantizer falls by 4x per extra bit, so the surrogate cost is sum_l Omega_l 4^(-b_l). Starting
from the lowest precision everywhere, the allocator spends the bit budget greedily, always on the layer
whose next bit lowers the cost most per stored bit, until the average precision reaches the budget.
"""
from __future__ import annotations


def allocate_bits(sensitivity, params, *, budget: float, lo: int = 3, hi: int = 6) -> list[int]:
    """Per-layer bit widths in [lo, hi] with parameter-weighted mean at most ``budget``."""
    n = len(params)
    if len(sensitivity) != n:
        raise ValueError("sensitivity and params must have the same length")
    if not lo <= budget <= hi:
        raise ValueError("budget must lie in [lo, hi]")
    bits = [lo] * n
    spent = sum(p * lo for p in params)
    cap = budget * sum(params)
    while True:
        best, best_gain = -1, 0.0
        for l in range(n):
            if bits[l] >= hi or spent + params[l] > cap + 1e-9:
                continue
            gain = sensitivity[l] * (4.0 ** -bits[l] - 4.0 ** -(bits[l] + 1)) / params[l]
            if gain > best_gain:
                best, best_gain = l, gain
        if best < 0:
            return bits
        bits[best] += 1
        spent += params[best]
