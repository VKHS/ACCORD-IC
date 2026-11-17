"""Integer parameters exported by the trainer -> frozen contract.

The trainer saves one ``.npz`` of integer tensors (``QP_KEYS``): the values its integer-faithful forward
pass used. This module checks them against the formats of the anchor design and builds the
``Contract`` that the producer, checker and C++ kernels share.
"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping

import numpy as np

from ..config import ANCHOR, Anchor
from ..contract import Contract

ARRAYS = ("Wq", "Wk", "Wp", "bias", "gate", "kappa", "beta", "Bmat", "Wg", "tie_rank", "dest_group")
SCALARS = ("sq", "sk", "sp", "s_msg", "s_out", "sigma")
OPTIONAL = ("lut", "out_range", "theta_exit")
QP_KEYS = ARRAYS + SCALARS + OPTIONAL


def load_qparams(path) -> dict:
    with np.load(Path(path)) as f:
        return {k: f[k] for k in f.files}


def save_qparams(path, qp: Mapping) -> None:
    np.savez(Path(path), **{k: np.asarray(v) for k, v in qp.items()})


def _in_signed(x, bits: int) -> bool:
    return x.min() >= -(1 << (bits - 1)) and x.max() < (1 << (bits - 1))


def validate(qp: Mapping, a: Anchor = ANCHOR, *, trunk_bits: int = 4, wg_bits: int = 6) -> int:
    """Check shapes and value ranges; returns the number of classes."""
    missing = [k for k in ARRAYS + SCALARS if k not in qp]
    if missing:
        raise ValueError(f"missing parameters: {missing}")
    n, ncls = a.N, int(np.asarray(qp["Wg"]).shape[0])
    shapes = {"Wq": (a.D, a.DS), "Wk": (a.D, a.DS), "Wp": (a.D, a.DC), "bias": (n, n), "gate": (n, n),
              "kappa": (n, n), "beta": (n, n), "Bmat": (a.NBASIS, a.DM, a.DC), "Wg": (ncls, a.DM),
              "tie_rank": (n,), "dest_group": (n,)}
    for k, shp in shapes.items():
        got = np.asarray(qp[k]).shape
        if got != shp:
            raise ValueError(f"{k}: shape {got}, expected {shp}")
        if not np.issubdtype(np.asarray(qp[k]).dtype, np.integer):
            raise ValueError(f"{k}: integer tensor expected, got {np.asarray(qp[k]).dtype}")
    for k in ("Wq", "Wk", "Wp"):
        if not _in_signed(np.asarray(qp[k]), trunk_bits):
            raise ValueError(f"{k}: entries outside the signed {trunk_bits}-bit range")
    if not _in_signed(np.asarray(qp["Wg"]), wg_bits):
        raise ValueError(f"Wg: entries outside the signed {wg_bits}-bit range")
    if not _in_signed(np.asarray(qp["Bmat"]), a.BASIS_BITS):
        raise ValueError(f"Bmat: entries outside the signed {a.BASIS_BITS}-bit range")
    g, kp, be = np.asarray(qp["gate"]), np.asarray(qp["kappa"]), np.asarray(qp["beta"])
    if g.min() < 0 or g.max() >= (1 << (a.GATE_BITS - 1)):
        raise ValueError("gate: outside the q5 format")
    if kp.min() < 0 or kp.max() >= (1 << a.SHIFT_BITS):
        raise ValueError("kappa: outside the q4 format")
    if be.min() < 0 or be.max() >= a.NBASIS:
        raise ValueError("beta: basis index out of range")
    if len(set(int(x) for x in np.asarray(qp["tie_rank"]))) != n:
        raise ValueError("tie_rank: must be a strict total order on the tokens")
    for k in SCALARS:
        if not 0 <= int(qp[k]) <= 40:
            raise ValueError(f"{k}: shift outside [0, 40]")
    return ncls


def contract_from_qparams(qp: Mapping, a: Anchor = ANCHOR, **fmt) -> Contract:
    """The frozen contract of a trained model. Without ``lut`` every destination is requested at full
    degree and without ``theta_exit`` no frame exits: run ``accord.export.calibrate.build_contract`` to
    fit both."""
    ncls = validate(qp, a, **fmt)
    lut = np.asarray(qp["lut"], dtype=np.int64) if "lut" in qp else np.full((ncls, ncls, 3), a.RMAX, dtype=np.int64)
    c = Contract(
        a=a, ncls=ncls, sigma=int(qp["sigma"]), bias=np.asarray(qp["bias"], dtype=np.int64),
        tie_rank=np.asarray(qp["tie_rank"], dtype=np.int64), Wq=np.asarray(qp["Wq"], dtype=np.int64),
        Wk=np.asarray(qp["Wk"], dtype=np.int64), Wp=np.asarray(qp["Wp"], dtype=np.int64),
        sq=int(qp["sq"]), sk=int(qp["sk"]), sp=int(qp["sp"]), gate=np.asarray(qp["gate"], dtype=np.int64),
        kappa=np.asarray(qp["kappa"], dtype=np.int64), beta=np.asarray(qp["beta"], dtype=np.int64),
        Bmat=np.asarray(qp["Bmat"], dtype=np.int64), s_msg=int(qp["s_msg"]),
        Wg=np.asarray(qp["Wg"], dtype=np.int64), s_out=int(qp["s_out"]),
        out_range=int(qp["out_range"]) if "out_range" in qp else (1 << 31) - 1,
        theta_exit=int(qp["theta_exit"]) if "theta_exit" in qp else (1 << 62),
        lut=lut, dest_group=np.asarray(qp["dest_group"], dtype=np.int64))
    return c.derive_bounds()


def grid_dest_groups(side: int = 4) -> np.ndarray:
    """[choice] destination class code of a token on a side x side grid: 0 corner, 1 edge, 2 interior."""
    g = np.zeros(side * side, dtype=np.int64)
    for r in range(side):
        for c in range(side):
            edges = int(r in (0, side - 1)) + int(c in (0, side - 1))
            g[r * side + c] = 0 if edges == 2 else (1 if edges == 1 else 2)
    return g
