"""
gnnacc_ref.py — bit-exact NumPy model of the GNNACC kernel
==========================================================

This module reproduces, in NumPy, what one call of the HLS kernel ``gnnacc`` computes and
returns: the int32 output words, the eight status words (code, flags with the build's Q bits
and revision, echoes, profile counters) and the effect of the call on the kernel's on-chip
state (W cache, adjacency cache, cached shapes). It follows the control flow of
``hls/gnnacc_gcn_qbits_channels.cpp`` (revision 1) check for check, so status codes match as
well as numbers.

It is used
  * on the board by ``gnnacc_ultra96_sanity.py``, which compares the hardware against it;
  * on the host by the tests, which compare it with the C++ kernel (tests/test_gnnacc_hls.py)
    and use it as the "hardware" behind a fake PYNQ overlay (tests/gnnacc_fake_pynq.py).

Arithmetic (identical to the kernel):
  * every int8 container value of X, W and the adjacency is saturated to the Q-bit domain:
    Q > 1: [-(2^(Q-1)-1), 2^(Q-1)-1]; Q = 1: bipolar, x < 0 -> -1, else +1 (0 included);
  * projection H = Q(X) Q(W)^T accumulates in 32 bits (wraps), aggregation Y = Q(A) H in 64 bits,
    and Y is saturated to 32 bits;
  * SAFE_MODE: CSR row ranges are clamped to [0, nnz), out-of-range column indices skipped.

Only NumPy is required (Python >= 3.8).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np

# ---------------------------------------------------------------- status codes and flags
ST_SUCCESS = 0
ST_ERR_INVALID_ARGS = 1
ST_ERR_OUT_OF_BOUNDS = 2
ST_ERR_STRIDE = 3
ST_ERR_STRIDE_TOO_LARGE = 4
ST_ERR_CSR_A_INVALID = 5
ST_ERR_CSR_X_INVALID = 6
ST_ERR_UNSUPPORTED = 7
ST_ERR_NULLPTR = 8
ST_ERR_W_NOT_LOADED = 9
ST_ERR_W_SHAPE_MISMATCH = 10
ST_ERR_ABORTED = 11
ST_ERR_ADJ_NOT_LOADED = 12
ST_ERR_ADJ_SHAPE_MISMATCH = 13

STATUS_NAMES: Dict[int, str] = {
    ST_SUCCESS: "ST_SUCCESS",
    ST_ERR_INVALID_ARGS: "ST_ERR_INVALID_ARGS",
    ST_ERR_OUT_OF_BOUNDS: "ST_ERR_OUT_OF_BOUNDS",
    ST_ERR_STRIDE: "ST_ERR_STRIDE",
    ST_ERR_STRIDE_TOO_LARGE: "ST_ERR_STRIDE_TOO_LARGE",
    ST_ERR_CSR_A_INVALID: "ST_ERR_CSR_A_INVALID",
    ST_ERR_CSR_X_INVALID: "ST_ERR_CSR_X_INVALID",
    ST_ERR_UNSUPPORTED: "ST_ERR_UNSUPPORTED",
    ST_ERR_NULLPTR: "ST_ERR_NULLPTR",
    ST_ERR_W_NOT_LOADED: "ST_ERR_W_NOT_LOADED",
    ST_ERR_W_SHAPE_MISMATCH: "ST_ERR_W_SHAPE_MISMATCH",
    ST_ERR_ABORTED: "ST_ERR_ABORTED",
    ST_ERR_ADJ_NOT_LOADED: "ST_ERR_ADJ_NOT_LOADED",
    ST_ERR_ADJ_SHAPE_MISMATCH: "ST_ERR_ADJ_SHAPE_MISMATCH",
}

SF_CLEARED = 1 << 0
SF_LOADED_W = 1 << 1
SF_LOADED_ADJ = 1 << 2
SF_MISSING_W = 1 << 3
SF_MISSING_ADJ = 1 << 4
SF_COMPUTE_SKIPPED = 1 << 5
SF_COMPUTED = 1 << 6
SF_ABORTED = 1 << 7
SF_PROFILE = 1 << 8

FLAG_NAMES: Dict[int, str] = {
    SF_CLEARED: "CLEARED", SF_LOADED_W: "LOADED_W", SF_LOADED_ADJ: "LOADED_ADJ",
    SF_MISSING_W: "MISSING_W", SF_MISSING_ADJ: "MISSING_ADJ", SF_COMPUTE_SKIPPED: "COMPUTE_SKIPPED",
    SF_COMPUTED: "COMPUTED", SF_ABORTED: "ABORTED", SF_PROFILE: "PROFILE",
}

SF_QBITS_SHIFT, SF_QBITS_MASK = 16, 0xF
SF_REV_SHIFT, SF_REV_MASK = 24, 0xFF
IP_REVISION = 1

# Status word indices
SW_CODE, SW_FLAGS, SW_NUM_NODES, SW_NUM_EDGES = 0, 1, 2, 3
SW_TILES, SW_PROJ_ITERS, SW_AGG_ITERS, SW_LOAD_ITERS = 4, 5, 6, 7

INT32_MIN, INT32_MAX = -(1 << 31), (1 << 31) - 1


# ---------------------------------------------------------------- quantisation helpers
def qmax(qbits: int) -> int:
    """Largest value of the Q-bit domain (1 for Q=1 and Q=2, 7 for Q=4, 127 for Q=8)."""
    if qbits not in (1, 2, 4, 8):
        raise ValueError("qbits must be 1, 2, 4 or 8")
    return 1 if qbits == 1 else (1 << (qbits - 1)) - 1


def clamp_q(x, qbits: int) -> np.ndarray:
    """Saturate int8 container values to the Q-bit domain, exactly like clamp_to_q()."""
    v = np.asarray(x).astype(np.int64)
    if qbits == 1:
        return np.where(v < 0, -1, 1).astype(np.int64)
    m = qmax(qbits)
    return np.clip(v, -m, m)


def wrap32(x: np.ndarray) -> np.ndarray:
    """Two's-complement wrap to int32 (what an ap_int<32> accumulator does), as int64."""
    return np.asarray(x, dtype=np.int64).astype(np.int32).astype(np.int64)


def sat32(x: np.ndarray) -> np.ndarray:
    return np.clip(np.asarray(x, dtype=np.int64), INT32_MIN, INT32_MAX)


def decode_flags(flags: int) -> Dict[str, object]:
    """Split status word 1 into named flags, the build's Q bits and the status-layout revision."""
    f = int(flags) & 0xFFFFFFFF
    return {
        "flags": [name for bit, name in FLAG_NAMES.items() if f & bit],
        "qbits": (f >> SF_QBITS_SHIFT) & SF_QBITS_MASK,
        "revision": (f >> SF_REV_SHIFT) & SF_REV_MASK,
    }


def status_name(code: int) -> str:
    return STATUS_NAMES.get(int(code), f"ST_ERR_(unknown {int(code)})")


class ModelBufferError(IndexError):
    """The host passed a buffer that is shorter than what the call reads or writes."""


@dataclass(frozen=True)
class Build:
    """Compile-time configuration of the kernel being modelled (defaults = gnnacc.hpp)."""
    qbits: int = 8
    max_nodes: int = 1024
    max_edges: int = 16384
    max_f_in: int = 256
    max_f_out: int = 256
    max_x_nnz: Optional[int] = None       # default max_nodes * max_f_in
    tile_fout: int = 16
    status_words: int = 8
    sparse_x: bool = True
    safe_mode: bool = True
    validation: bool = False              # GNNACC_ENABLE_VALIDATION (C synthesis default: off)
    check_csr_on_load: bool = True
    enforce_channel_set: bool = False
    revision: int = IP_REVISION
    # legacy=True models the kernel before this revision (status-layout revision 0): every A/X/W
    # pointer must be non-null, no adjacency check in hardware, no sparse-X check, no profile
    # words and no Q / revision bits in the flags. Use it to test host code against bitstreams
    # built from the original sources.
    legacy: bool = False

    @property
    def x_nnz_max(self) -> int:
        return self.max_nodes * self.max_f_in if self.max_x_nnz is None else self.max_x_nnz


def _read(arr: Optional[np.ndarray], idx, what: str) -> np.ndarray:
    a = np.asarray(arr).reshape(-1)
    idx = np.asarray(idx, dtype=np.int64)
    if idx.size and (idx.min() < 0 or idx.max() >= a.size):
        raise ModelBufferError(f"{what}: index {int(idx.max())} outside a buffer of {a.size} elements")
    return a[idx].astype(np.int64)


def _segment_sums(contrib: np.ndarray, starts: np.ndarray, ends: np.ndarray) -> np.ndarray:
    """Row sums of contrib[s:e] for each (s, e), via an int64 prefix sum."""
    n_cols = contrib.shape[1] if contrib.ndim == 2 else 1
    pref = np.zeros((contrib.shape[0] + 1, n_cols), dtype=np.int64)
    if contrib.shape[0]:
        np.cumsum(contrib.reshape(contrib.shape[0], n_cols), axis=0, out=pref[1:])
    return pref[ends] - pref[starts]


class GNNACCModel:
    """Stateful model of one GNNACC instance (its caches persist between calls)."""

    def __init__(self, build: Build = Build()):
        self.b = build
        self.W_cache = np.zeros((build.max_f_out, build.max_f_in), dtype=np.int64)
        self.adj_rowptr = np.zeros(build.max_nodes + 1, dtype=np.int64)
        self.adj_colidx = np.zeros(build.max_edges, dtype=np.int64)
        self.adj_val_raw = np.zeros(build.max_edges, dtype=np.int64)
        self.W_valid = False
        self.ADJ_valid = False
        self.cached_w_stride = self.cached_f_in = self.cached_f_out = -1
        self.cached_num_nodes = self.cached_num_edges = -1

    # ------------------------------------------------------------ one kernel call
    def call(self, *, x_format: int = 0, load_w: int = 0, load_adj: int = 0, clear_state: int = 0,
             debug_level: int = 0, profile_enable: int = 0, abort_flag: int = 0,
             num_nodes: int = 0, num_edges: int = 0, x_nnz: int = 0, f_in: int = 0, f_out: int = 0,
             x_stride: int = 0, w_stride: int = 0, out_stride: int = 0,
             row_ptr=None, col_idx=None, adj_val=None, x_dense=None,
             x_row_ptr=None, x_col_idx=None, x_val=None, W=None,
             out: Optional[np.ndarray] = None, status: bool = True) -> Optional[np.ndarray]:
        """Run one call. Array arguments are flat views of the DDR buffers (None = NULL pointer).
        ``out`` is written in place (int32). Returns the status words, or None when ``status``
        is False (NULL status pointer)."""
        b = self.b
        st = ST_SUCCESS
        flags = 0
        tiles = proj_iters = agg_iters = load_iters = 0
        x_bad = False

        def finish() -> Optional[np.ndarray]:
            f = flags
            if not b.legacy:
                f |= ((b.qbits & SF_QBITS_MASK) << SF_QBITS_SHIFT) | ((b.revision & SF_REV_MASK) << SF_REV_SHIFT)
                if profile_enable:
                    f |= SF_PROFILE
            if not status:
                return None
            words = np.zeros(b.status_words, dtype=np.int64)
            vals = [st, f, num_nodes, num_edges]
            if profile_enable and not b.legacy:
                vals += [tiles, proj_iters, agg_iters, load_iters]
            for i, v in enumerate(vals[: b.status_words]):
                words[i] = v
            return _as_i32(words)

        if clear_state:
            flags |= SF_CLEARED
            self.W_valid = self.ADJ_valid = False
            self.cached_w_stride = self.cached_f_in = self.cached_f_out = -1
            self.cached_num_nodes = self.cached_num_edges = -1
            return finish()
        if abort_flag:
            flags |= SF_ABORTED
            st = ST_ERR_ABORTED
            return finish()
        if num_nodes < 0 or num_edges < 0 or f_in < 0 or f_out < 0 or x_nnz < 0:
            st = ST_ERR_INVALID_ARGS
            return finish()
        if num_nodes > b.max_nodes or num_edges > b.max_edges or f_in > b.max_f_in or f_out > b.max_f_out:
            st = ST_ERR_OUT_OF_BOUNDS
            return finish()
        if b.enforce_channel_set and (f_in not in (16, 32, 64, 128, 256) or f_out not in (16, 32, 64, 128, 256)):
            st = ST_ERR_UNSUPPORTED
            return finish()
        if x_stride < f_in or w_stride < f_in or out_stride < f_out:
            st = ST_ERR_STRIDE
            return finish()
        if x_stride > b.max_f_in or w_stride > b.max_f_in or out_stride > b.max_f_out:
            st = ST_ERR_STRIDE_TOO_LARGE
            return finish()
        if x_format not in (0, 1):
            st = ST_ERR_INVALID_ARGS
            return finish()
        if b.legacy:
            null = (out is None or not status or x_dense is None or row_ptr is None or col_idx is None
                    or adj_val is None or W is None)
        else:
            null = (out is None or not status or (x_format == 0 and x_dense is None)
                    or (load_adj and (row_ptr is None or col_idx is None or adj_val is None))
                    or (load_w and W is None))
        if null:
            if b.legacy and not status:
                raise ModelBufferError("status_out is NULL: the original kernel stores through it anyway")
            st = ST_ERR_NULLPTR
            return finish()
        if b.sparse_x:
            if x_format == 1:
                if x_row_ptr is None or x_col_idx is None or x_val is None:
                    st = ST_ERR_NULLPTR
                    return finish()
                if x_nnz > b.x_nnz_max:
                    st = ST_ERR_OUT_OF_BOUNDS
                    return finish()
        elif x_format == 1:
            st = ST_ERR_UNSUPPORTED
            return finish()

        if b.validation and debug_level > 0:
            if load_adj or b.legacy:
                st = self._validate_rowptr(row_ptr, num_nodes, num_edges, ST_ERR_CSR_A_INVALID)
                if st == ST_SUCCESS and debug_level > 1:
                    st = self._validate_cols(col_idx, num_edges, num_nodes, ST_ERR_CSR_A_INVALID)
                if st != ST_SUCCESS:
                    return finish()
            if b.sparse_x and x_format == 1:
                st = self._validate_rowptr(x_row_ptr, num_nodes, x_nnz, ST_ERR_CSR_X_INVALID)
                if st == ST_SUCCESS and debug_level > 1:
                    st = self._validate_cols(x_col_idx, x_nnz, f_in, ST_ERR_CSR_X_INVALID)
                if st != ST_SUCCESS:
                    return finish()

        if load_w:
            if f_out and f_in:
                o, k = np.meshgrid(np.arange(f_out), np.arange(f_in), indexing="ij")
                self.W_cache[:f_out, :f_in] = clamp_q(_read(W, o * w_stride + k, "W"), b.qbits)
            load_iters += f_out * f_in
            self.W_valid = True
            self.cached_w_stride, self.cached_f_in, self.cached_f_out = w_stride, f_in, f_out
            flags |= SF_LOADED_W

        if load_adj and b.legacy and b.validation:
            # original csim behaviour: validate in DDR before touching the cache
            if (self._validate_rowptr(row_ptr, num_nodes, num_edges, ST_ERR_CSR_A_INVALID) != ST_SUCCESS or
                    self._validate_cols(col_idx, num_edges, num_nodes, ST_ERR_CSR_A_INVALID) != ST_SUCCESS):
                st = ST_ERR_CSR_A_INVALID
                return finish()
        if load_adj:
            rp = _read(row_ptr, np.arange(num_nodes + 1), "row_ptr")
            self.adj_rowptr[: num_nodes + 1] = rp
            ci = _read(col_idx, np.arange(num_edges), "col_idx") if num_edges else np.zeros(0, np.int64)
            av = _read(adj_val, np.arange(num_edges), "adj_val") if num_edges else np.zeros(0, np.int64)
            self.adj_colidx[:num_edges] = ci
            self.adj_val_raw[:num_edges] = av
            load_iters += (num_nodes + 1) + num_edges
            ok = True
            if b.check_csr_on_load and not b.legacy:
                prev = np.concatenate([[0], rp[:-1]])
                bad_rows = (rp < prev) | (rp > num_edges)
                bad_rows[0] |= rp[0] != 0
                bad_rows[num_nodes] |= rp[num_nodes] != num_edges
                ok = not bool(bad_rows.any()) and not bool(((ci < 0) | (ci >= num_nodes)).any())
            if not ok:
                self.ADJ_valid = False
                self.cached_num_nodes = self.cached_num_edges = -1
                st = ST_ERR_CSR_A_INVALID
                return finish()
            self.ADJ_valid = True
            self.cached_num_nodes, self.cached_num_edges = num_nodes, num_edges
            flags |= SF_LOADED_ADJ

        if not self.W_valid or not self.ADJ_valid:
            if not load_w and not load_adj:
                if not self.W_valid:
                    flags |= SF_MISSING_W
                    st = ST_ERR_W_NOT_LOADED
                else:
                    flags |= SF_MISSING_ADJ
                    st = ST_ERR_ADJ_NOT_LOADED
            else:
                flags |= SF_COMPUTE_SKIPPED
                if not self.W_valid:
                    flags |= SF_MISSING_W
                if not self.ADJ_valid:
                    flags |= SF_MISSING_ADJ
                st = ST_SUCCESS
            return finish()

        if not load_w and (self.cached_w_stride != w_stride or self.cached_f_in != f_in or self.cached_f_out != f_out):
            st = ST_ERR_W_SHAPE_MISMATCH
            return finish()
        if not load_adj and (self.cached_num_nodes != num_nodes or self.cached_num_edges != num_edges):
            st = ST_ERR_ADJ_SHAPE_MISMATCH
            return finish()

        flags |= SF_COMPUTED
        n_tiles = (f_out + b.tile_fout - 1) // b.tile_fout
        if x_format == 0:
            H, per_tile_proj = self._project_dense(x_dense, x_stride, num_nodes, f_in, f_out)
        else:
            H, per_tile_proj, x_bad = self._project_sparse(x_row_ptr, x_col_idx, x_val, x_nnz,
                                                           num_nodes, f_in, f_out)
        Y, per_tile_agg = self._aggregate(H, num_nodes, num_edges, f_out)
        if num_nodes and f_out:
            rows = np.arange(num_nodes)[:, None] * out_stride + np.arange(f_out)[None, :]
            o = np.asarray(out).reshape(-1)
            if rows.max() >= o.size:
                raise ModelBufferError(f"out: index {int(rows.max())} outside a buffer of {o.size} elements")
            o[rows.reshape(-1)] = Y.reshape(-1).astype(o.dtype)
        tiles = n_tiles
        proj_iters = n_tiles * per_tile_proj
        agg_iters = n_tiles * per_tile_agg
        if x_bad and not b.legacy:
            st = ST_ERR_CSR_X_INVALID
        return finish()

    # ------------------------------------------------------------ pieces
    def _validate_rowptr(self, rp_buf, n, nnz, err) -> int:
        rp = _read(rp_buf, np.arange(n + 1), "row_ptr")
        if rp[0] != 0 or rp[n] != nnz:
            return err
        if n and (np.any(rp[1:] < rp[:-1]) or np.any(rp[1:] < 0) or np.any(rp[1:] > nnz)):
            return err
        return ST_SUCCESS

    def _validate_cols(self, col_buf, nnz, col_max, err) -> int:
        if nnz == 0:
            return ST_SUCCESS
        c = _read(col_buf, np.arange(nnz), "col_idx")
        return err if np.any((c < 0) | (c >= col_max)) else ST_SUCCESS

    def _ranges(self, rp: np.ndarray, nnz: int):
        s, e = rp[:-1].copy(), rp[1:].copy()
        if self.b.safe_mode:
            s = np.clip(s, 0, nnz)
            e = np.clip(e, 0, nnz)
            e = np.maximum(e, s)
        return s, e

    def _project_dense(self, x_dense, x_stride, n, f_in, f_out):
        if n == 0 or f_out == 0:
            return np.zeros((n, f_out), np.int64), n * f_in
        idx = np.arange(n)[:, None] * x_stride + np.arange(f_in)[None, :]
        X = clamp_q(_read(x_dense, idx, "x_dense"), self.b.qbits) if f_in else np.zeros((n, 0), np.int64)
        H = wrap32(X @ self.W_cache[:f_out, :f_in].T)
        return H, n * f_in

    def _project_sparse(self, x_row_ptr, x_col_idx, x_val, x_nnz, n, f_in, f_out):
        rp = _read(x_row_ptr, np.arange(n + 1), "x_row_ptr") if n else np.zeros(1, np.int64)
        bad = False
        if n:
            s_in, e_in = rp[:-1], rp[1:]
            row_bad = (e_in < s_in) | (s_in < 0) | (e_in > x_nnz)
            row_bad[0] |= s_in[0] != 0
            row_bad[n - 1] |= e_in[n - 1] != x_nnz
            bad = bool(row_bad.any())
        s, e = self._ranges(rp, x_nnz) if n else (np.zeros(0, np.int64), np.zeros(0, np.int64))
        if not self.b.safe_mode:
            raise NotImplementedError("the model implements SAFE_MODE=1 only")
        hi = int(e.max()) if n else 0
        k = _read(x_col_idx, np.arange(hi), "x_col_idx") if hi else np.zeros(0, np.int64)
        v = clamp_q(_read(x_val, np.arange(hi), "x_val"), self.b.qbits) if hi else np.zeros(0, np.int64)
        valid = (k >= 0) & (k < f_in)
        # entries that some row actually visits
        cover = np.zeros(hi + 1, np.int64)
        if n:
            np.add.at(cover, s, 1)
            np.add.at(cover, e, -1)
        visited = np.cumsum(cover)[:hi] > 0
        if bool((visited & ~valid).any()):
            bad = True
        kk = np.where(valid, k, 0)
        contrib = np.where(valid[:, None], v[:, None] * self.W_cache[:f_out, :][:, kk].T, 0)
        H = wrap32(_segment_sums(contrib, s, e)) if n else np.zeros((0, f_out), np.int64)
        return H, int(np.sum(np.maximum(e - s, 0))), bad

    def _aggregate(self, H, n, num_edges, f_out):
        if n == 0:
            return np.zeros((0, f_out), np.int64), 0
        s, e = self._ranges(self.adj_rowptr[: n + 1], num_edges)
        if not self.b.safe_mode:
            raise NotImplementedError("the model implements SAFE_MODE=1 only")
        hi = int(e.max())
        j = self.adj_colidx[:hi]
        a = clamp_q(self.adj_val_raw[:hi], self.b.qbits)
        valid = (j >= 0) & (j < n)
        jj = np.where(valid, j, 0)
        contrib = np.where(valid[:, None], a[:, None] * H[jj], 0) if f_out else np.zeros((hi, 0), np.int64)
        Y = sat32(_segment_sums(contrib, s, e)) if f_out else np.zeros((n, 0), np.int64)
        return Y, int(np.sum(np.maximum(e - s, 0)))


def _as_i32(words: np.ndarray) -> np.ndarray:
    """Status words as the int32 values the kernel stores (flags with bit 31 set become negative)."""
    return np.asarray(words, dtype=np.int64).astype(np.uint32).astype(np.int32).astype(np.int64)


# ---------------------------------------------------------------- stateless one-layer helpers
def layer_dense(row_ptr, col_idx, adj_val, x, w, qbits: int = 8) -> np.ndarray:
    """Y = sat32(Q(A) (Q(X) Q(W)^T)) for dense x [N, f_in] and w [f_out, f_in] (int8 containers),
    with SAFE_MODE semantics. Returns int64 [N, f_out]."""
    x = np.asarray(x)
    w = np.asarray(w)
    n, f_in = x.shape
    f_out = w.shape[0]
    H = wrap32(clamp_q(x, qbits) @ clamp_q(w, qbits).T)
    return _aggregate_rows(row_ptr, col_idx, adj_val, H, n, qbits)


def layer_sparse(row_ptr, col_idx, adj_val, x_row_ptr, x_col_idx, x_val, w, n: int, qbits: int = 8) -> np.ndarray:
    """As layer_dense, with X given as CSR (only stored entries contribute)."""
    w = clamp_q(np.asarray(w), qbits)
    f_out, f_in = w.shape
    xr = np.asarray(x_row_ptr, dtype=np.int64)
    xc = np.asarray(x_col_idx, dtype=np.int64)
    xv = clamp_q(np.asarray(x_val), qbits)
    nnz = int(xc.size)
    s = np.clip(xr[:-1], 0, nnz)
    e = np.maximum(np.clip(xr[1:], 0, nnz), s)
    valid = (xc >= 0) & (xc < f_in)
    contrib = np.where(valid[:, None], xv[:, None] * w[:, np.where(valid, xc, 0)].T, 0)
    H = wrap32(_segment_sums(contrib, s, e))
    return _aggregate_rows(row_ptr, col_idx, adj_val, H, n, qbits)


def _aggregate_rows(row_ptr, col_idx, adj_val, H, n, qbits):
    rp = np.asarray(row_ptr, dtype=np.int64)
    ci = np.asarray(col_idx, dtype=np.int64)
    av = clamp_q(np.asarray(adj_val), qbits)
    E = int(ci.size)
    s = np.clip(rp[:-1], 0, E)
    e = np.maximum(np.clip(rp[1:], 0, E), s)
    valid = (ci >= 0) & (ci < n)
    contrib = np.where(valid[:, None], av[:, None] * H[np.where(valid, ci, 0)], 0)
    return sat32(_segment_sums(contrib, s, e))


__all__: List[str] = [
    "Build", "GNNACCModel", "ModelBufferError", "clamp_q", "qmax", "wrap32", "sat32", "decode_flags",
    "status_name", "layer_dense", "layer_sparse", "STATUS_NAMES", "FLAG_NAMES",
] + [n for n in dir() if n.startswith(("ST_", "SF_", "SW_"))]
