"""Word length of every signal of the relation path, derived from the contract.

The paper fixes the role formats (q10 score words, q8 payloads, q6 proposal codes, q5 gates, q4 shifts, a q24
shadow state). Everything between them is an accumulator whose width follows from those formats and the frozen
tables. ``signal_widths`` computes, for each one, the largest magnitude it can take and the smallest signed
width that holds it; contract/gen_contract.py writes the widths into the kernel header as ``W_*`` constants,
and the kernels narrow each signal to its width (``ACCORD_W`` in hls/include/accord_arith.h), so that the
generated hardware carries no wider datapath than the contract needs.

The bounds are worst cases over every admissible input (every lattice in its format, every evidence word in
q10, every payload in q8). tests/test_widths.py checks them against the reference on random and extreme
inputs, and the C simulation can run with range checks on every narrowed signal (``make -C hls csim-range``).
"""
from __future__ import annotations

import numpy as np

from .arith import ceil_div
from .contract import Contract


def signed_bits(bound: int) -> int:
    """Smallest signed width holding every integer of magnitude at most ``bound``."""
    return int(bound).bit_length() + 1


def signal_widths(c: Contract) -> dict:
    """name -> dict(bound, bits, what). Bounds are magnitudes; bits are signed widths."""
    a = c.a
    xbar = a.XBAR                                    # |q10 word| <= 2**(b_r - 1)
    pay = 1 << (a.PAY_BITS - 1)
    lat = 1 << (a.H_BITS - 1)
    cap = (1 << (a.SHADOW_BITS - 1)) - 1
    out = {}

    def put(name, bound, what):
        out[name] = dict(bound=int(bound), bits=signed_bits(int(bound)), what=what)

    trunk = max(int(np.abs(W).sum(axis=0).max()) for W in (c.Wq, c.Wk, c.Wp)) * lat
    put("TRUNK_ACC", trunk, "trunk accumulator H W before its shift")
    score_acc = a.DS * xbar * xbar + int(np.abs(c.bias).max())
    put("SCORE_ACC", score_acc, "score accumulator q.k + b and every interval corner of Eq. (5)")
    put("SCORE", ceil_div(score_acc, 1 << c.sigma) + 1 if c.sigma else score_acc, "score and bound after the contract's rounding")
    msg_acc = int(np.abs(c.Bmat).sum(axis=2).max()) * pay
    put("MSG_ACC", msg_acc, "B_beta p before the gate and the shift")
    mult = int((np.asarray(c.gate) * (1 << np.asarray(c.kappa))).max())
    put("MSG_SCALED", msg_acc * mult, "g 2^kappa B_beta p before Q_msg")
    omega = int(np.max(c.omega))
    put("MSG", omega, "one relation message after Q_msg (the contract's omega)")
    put("DEST_SUM", a.RMAX * omega, "sum of a destination's relation messages before the shadow saturation")
    shadow = min(a.RMAX * omega, cap)
    put("POOL_SUM", a.N * shadow, "sum of the shadow messages over the destinations")
    put("POOLED", shadow, "pooled message N^-1 sum m_i")
    head = int(np.abs(c.Wg).sum(axis=1).max()) * shadow
    put("HEAD_ACC", head, "W_G rho(pooled) before Q_out")
    put("DZ", min(ceil_div(head, 1 << c.s_out) + 1, (1 << 31) - 1), "graph correction dz_G")
    return out


def role_formats(c: Contract) -> dict:
    """The role word lengths the paper names, as the contract holds them."""
    a = c.a
    return {"score word (q, k)": a.BR, "proposal code": a.BP, "residual planes": a.DB, "payload": a.PAY_BITS,
            "gate": a.GATE_BITS, "shift exponent": a.SHIFT_BITS, "shadow state": a.SHADOW_BITS, "frame ID": a.ID_BITS}
