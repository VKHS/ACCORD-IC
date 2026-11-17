"""Integer relation messages and the graph correction (paper Eq. 3).

    m_i   = Sat_wa( sum_{j in P_i} Q_msg( g_ij * 2**kappa_ij * B_{beta_ij} p_j ) )
    dz_G  = Q_out( W_G rho( N^-1 sum_i m_i ) )

Q_msg and Q_out are RNE shifts; N^-1 is an RNE division; rho is the ReLU of the contract
(L_rho = 1); w_a is the shadow-state width. Everything is exact int64 arithmetic that the C++
kernel in hls/include/accord_gate.h reproduces bit for bit.
"""
from __future__ import annotations

import numpy as np

from .arith import rne_div, rne_shift, sat
from .contract import Contract

OUT_BITS = 32   # width of the logit-correction word (RangeOK refuses anything near it)


def relation_message(c: Contract, i: int, j: int, p_row) -> np.ndarray:
    """Q_msg(g_ij alpha_ij B_beta p_j) for one granted relation (i <- j)."""
    v = c.Bmat[int(c.beta[i, j])] @ np.asarray(p_row, dtype=np.int64)
    v = v * (int(c.gate[i, j]) << int(c.kappa[i, j]))
    return rne_shift(v, c.s_msg)


def dest_message(c: Contract, i: int, members, P) -> np.ndarray:
    """m_i for the committed neighbours ``members`` (token ids) of destination i."""
    s = np.zeros(c.a.DM, dtype=np.int64)
    for j in members:
        s += relation_message(c, i, int(j), P[int(j)])
    return sat(s, c.a.SHADOW_BITS)


def correction(c: Contract, M) -> np.ndarray:
    """dz_G from the per-destination messages M (N, DM)."""
    pooled = rne_div(np.asarray(M, dtype=np.int64).sum(axis=0), c.a.N)
    act = np.maximum(pooled, 0)                                  # rho = ReLU
    return sat(rne_shift(c.Wg @ act, c.s_out), OUT_BITS)


def messages(c: Contract, committed: dict, P) -> np.ndarray:
    """Shadow messages (N, DM) for ``committed`` = {destination: members}; others are zero."""
    M = np.zeros((c.a.N, c.a.DM), dtype=np.int64)
    for i, members in committed.items():
        M[int(i)] = dest_message(c, int(i), members, P)
    return M


def range_ok(c: Contract, dz) -> bool:
    return bool(np.all(np.abs(np.asarray(dz, dtype=np.int64)) <= c.out_range))
