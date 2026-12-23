"""Integer trunk and canonical evidence (assumption A5).

The frozen trunk turns the lattice H into the q10 words q, k and the q8 payloads P that the
checker certifies rank identity over. Every payload row carries the frame epoch, the frame ID, its
source id and a CRC (paper Fig. 1, payload buffer: "current payload; epoch, IDs, CRC"), so that replay
can detect payload that is stale, belongs to another frame or source, or is corrupted.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .arith import crc16, int8_bytes, rne_shift, sat
from .contract import Contract


@dataclass
class Evidence:
    q: np.ndarray        # (N, DS) q10 words
    k: np.ndarray        # (N, DS) q10 words
    P: np.ndarray        # (N, DC) q8 payloads
    frame: int
    epoch: int
    row_epoch: np.ndarray   # (N,) epoch stored with each payload row
    row_id: np.ndarray      # (N,) source id stored with each payload row
    row_crc: np.ndarray     # (N,) CRC-16 of each payload row
    row_frame: np.ndarray | None = None   # (N,) frame ID stored with each payload row

    def __post_init__(self):
        if self.row_frame is None:
            self.row_frame = np.full(len(self.row_id), self.frame, dtype=np.int64)

    def copy(self) -> "Evidence":
        return Evidence(self.q.copy(), self.k.copy(), self.P.copy(), self.frame, self.epoch,
                        self.row_epoch.copy(), self.row_id.copy(), self.row_crc.copy(), self.row_frame.copy())


def payload_crc(row) -> int:
    return crc16(int8_bytes(row))


def make_evidence(c: Contract, q, k, P, frame: int = 0, epoch: int = 0) -> Evidence:
    """Wrap already-integer q, k, P as canonical evidence for the given frame."""
    q = np.asarray(q, dtype=np.int64)
    k = np.asarray(k, dtype=np.int64)
    P = np.asarray(P, dtype=np.int64)
    N = c.a.N
    return Evidence(q, k, P, frame, epoch, np.full(N, epoch, dtype=np.int64),
                    np.arange(N, dtype=np.int64),
                    np.array([payload_crc(P[j]) for j in range(N)], dtype=np.int64),
                    np.full(N, frame, dtype=np.int64))


def trunk(c: Contract, H, frame: int = 0, epoch: int = 0) -> Evidence:
    """q = Sat_q10(RNE(H Wq)), k likewise, P = Sat_q8(RNE(H Wp)) (all integer)."""
    H = np.asarray(H, dtype=np.int64)
    a = c.a
    q = sat(rne_shift(H @ c.Wq, c.sq), a.BR)
    k = sat(rne_shift(H @ c.Wk, c.sk), a.BR)
    P = sat(rne_shift(H @ c.Wp, c.sp), a.PAY_BITS)
    return make_evidence(c, q, k, P, frame, epoch)
