"""
gat_pl.py — GAT neighbour aggregation on GNNACC ("aggregation-only" mode)
========================================================================

A GAT head computes, for every node i,

    h_i = sum_{j in N(i)} alpha_ij * Wh_j            (alpha: softmax-normalised attention)

The CIFAR-100 notebook computes Wh = X W and alpha on the PS and offloads this weighted
neighbour sum to the PL. GNNACC computes Y = sat32(Q(A) (Q(X) Q(W)^T)); with W = identity,
X = Q(Wh) and the adjacency values A_ij = Q(alpha_ij) it returns exactly the quantised sum:

    Wh_q    = clip(round(Wh / s), -QMAX, QMAX),   s = max|Wh| / QMAX       (per head)
    alpha_q = clip(round(alpha * QMAX), 0, QMAX)
    h       ~ Y * s / QMAX

QMAX is 127 / 7 / 1 for Q = 8 / 4 / 2. Q = 1 cannot be used in this mode: the bipolar quantiser
maps the identity's zeros to +1 (W would no longer be an identity) and every alpha to +1.

``GATAggregatorPL`` owns the PYNQ buffers, builds the CSR once per graph, loads the identity W
once (it stays in the IP's cache), reloads the adjacency values per head and checks every status
word: an error raises instead of returning the previous head's output. Only NumPy is needed.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, Optional, Tuple

import numpy as np

import gnnacc_ref as ref


def csr_from_edges(src: np.ndarray, dst: np.ndarray, n: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """CSR rows = src, columns = dst, edges kept in a stable order. Returns (indptr, indices,
    order) where ``order`` maps CSR position -> original edge index."""
    src = np.asarray(src, dtype=np.int64)
    dst = np.asarray(dst, dtype=np.int64)
    if src.size and (src.min() < 0 or src.max() >= n or dst.min() < 0 or dst.max() >= n):
        raise ValueError("edge index outside [0, n)")
    order = np.argsort(src, kind="mergesort")
    indptr = np.zeros(n + 1, dtype=np.int64)
    np.cumsum(np.bincount(src, minlength=n), out=indptr[1:])
    return indptr, dst[order], order


def quantize_features(Wh: np.ndarray, qbits: int) -> Tuple[np.ndarray, float]:
    """Symmetric per-tensor quantisation to the Q-bit domain. Returns (int8 values, scale)."""
    qm = ref.qmax(qbits)
    m = float(np.max(np.abs(Wh))) if Wh.size else 0.0
    s = m / qm if m > 1e-12 else 1.0
    return np.clip(np.rint(Wh / s), -qm, qm).astype(np.int8), s


def quantize_alpha(alpha: np.ndarray, qbits: int) -> np.ndarray:
    qm = ref.qmax(qbits)
    return np.clip(np.rint(np.asarray(alpha, dtype=np.float64) * qm), 0, qm).astype(np.int8)


def aggregate_reference(indptr, indices, alpha_csr, Wh, qbits: int) -> np.ndarray:
    """What the PL returns, dequantised, computed with the bit-exact model (for checks)."""
    Wq, s = quantize_features(Wh, qbits)
    aq = quantize_alpha(alpha_csr, qbits)
    f = Wh.shape[1]
    Y = ref.layer_dense(indptr, indices, aq, Wq, np.eye(f, dtype=np.int64), qbits)
    return Y.astype(np.float64) * (s / ref.qmax(qbits))


class GATAggregatorPL:
    """Weighted neighbour sums of several heads on one GNNACC instance."""

    def __init__(self, driver: Any, allocate: Callable[..., Any], *, max_nodes: int, max_edges: int,
                 features: int = 16, qbits: Optional[int] = None):
        q = qbits if qbits is not None else driver.qbits
        if q is None:
            raise ValueError("Q bits unknown: pass qbits= (older bitstreams do not report it)")
        if q == 1:
            raise ValueError("aggregation-only mode needs Q >= 2: at Q=1 the identity W becomes all +1")
        self.drv, self.q, self.f = driver, int(q), int(features)
        self.max_nodes, self.max_edges = int(max_nodes), int(max_edges)
        self.rp = allocate(shape=(self.max_nodes + 1,), dtype=np.int32)
        self.ci = allocate(shape=(max(1, self.max_edges),), dtype=np.int32)
        self.av = allocate(shape=(max(1, self.max_edges),), dtype=np.int8)
        self.x = allocate(shape=(self.max_nodes * self.f,), dtype=np.int8)
        self.W = allocate(shape=(self.f * self.f,), dtype=np.int8)
        self.out = allocate(shape=(self.max_nodes * self.f,), dtype=np.int32)
        self.W[:] = np.eye(self.f, dtype=np.int8).reshape(-1)
        self._w_loaded = False
        self.n = self.e = 0
        self.order = None
        self.stats: Dict[str, float] = {"calls": 0, "pl_s": 0.0, "errors": 0, "verified_calls": 0,
                                        "mismatch_words": 0}
        self.last_mismatch: Optional[int] = None

    def free(self) -> None:
        for b in (self.rp, self.ci, self.av, self.x, self.W, self.out):
            for m in ("freebuffer", "close"):
                if hasattr(b, m):
                    getattr(b, m)()
                    break

    def set_graph(self, src: np.ndarray, dst: np.ndarray, n: int) -> None:
        """Edges src -> dst of the current batch (node i aggregates over its out-edges, as in the
        notebook's CPU path). Writes row_ptr / col_idx once; values change per head."""
        if n > self.max_nodes or len(src) > self.max_edges:
            raise ValueError(f"graph with {n} nodes / {len(src)} edges exceeds the buffers "
                             f"({self.max_nodes} / {self.max_edges})")
        indptr, indices, order = csr_from_edges(src, dst, n)
        self.rp[: n + 1] = indptr
        self.ci[: indices.size] = indices
        self.n, self.e, self.order = int(n), int(indices.size), order

    def aggregate(self, Wh: np.ndarray, alpha: np.ndarray, *, verify: bool = False) -> np.ndarray:
        """Wh [n, f] float, alpha [E] float in the original edge order. Returns h [n, f] float32.

        verify=True also computes the call with the bit-exact model on the same quantised inputs
        and counts the output words that differ (``last_mismatch``, ``stats['mismatch_words']``).
        With status 0 the IP must match exactly; any difference is a hardware or transfer fault
        (e.g. a timing failure), which the status code cannot report."""
        if self.order is None:
            raise RuntimeError("set_graph() first")
        n, f = Wh.shape
        if n != self.n or f != self.f or len(alpha) != self.e:
            raise ValueError(f"shapes: Wh {Wh.shape}, alpha {len(alpha)} vs graph ({self.n}, {self.f}, {self.e})")
        Wq, s = quantize_features(np.asarray(Wh, dtype=np.float64), self.q)
        self.x[: n * f] = Wq.reshape(-1)
        self.av[: self.e] = quantize_alpha(np.asarray(alpha)[self.order], self.q)
        t0 = time.perf_counter()
        try:
            self.drv.run_dense(num_nodes=n, num_edges=self.e, f_in=f, f_out=f, x_stride=f, w_stride=f, out_stride=f,
                               row_ptr=self.rp, col_idx=self.ci, adj_val=self.av, x_dense=self.x,
                               W=self.W, out=self.out,
                               load_w=0 if self._w_loaded else 1, load_adj=1)
        except Exception:
            self.stats["errors"] += 1
            self._w_loaded = False          # reload W on the next call, in case the caches were cleared
            raise
        self._w_loaded = True
        self.stats["calls"] += 1
        self.stats["pl_s"] += time.perf_counter() - t0
        y = np.asarray(self.out[: n * f], dtype=np.int64).reshape(n, f)
        if verify:
            want = ref.layer_dense(np.asarray(self.rp[: n + 1]), np.asarray(self.ci[: self.e]),
                                   np.asarray(self.av[: self.e]), Wq, np.eye(f, dtype=np.int64), self.q)
            self.last_mismatch = int(np.count_nonzero(y != want))
            self.stats["verified_calls"] += 1
            self.stats["mismatch_words"] += self.last_mismatch
        return (y.astype(np.float64) * (s / ref.qmax(self.q))).astype(np.float32)

    def reset(self) -> None:
        """Forget the cached W (call after acc.clear_state())."""
        self._w_loaded = False
