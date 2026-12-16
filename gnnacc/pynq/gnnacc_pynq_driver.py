"""
GNNACC PYNQ driver (Ultra96)
============================

Host-side (PS) driver for the ``gnnacc`` HLS IP in a PYNQ overlay. One call of the IP is one
GCN-style layer ``Y = sat32(Q(A) (Q(X) Q(W)^T))`` (see hls/gnnacc_gcn_qbits_channels.cpp); the
IP keeps W and the adjacency in on-chip caches between calls.

    from pynq import Overlay, allocate
    from gnnacc_pynq_driver import GNNACCDriver, GNNACCError

    ol = Overlay("gnnacc_q8.bit")
    acc = GNNACCDriver(ol, "gnnacc_0")
    print(acc.clear_state())          # also reports the bitstream's Q bits (revision >= 1)
    res = acc.run_dense(num_nodes=N, num_edges=E, f_in=16, f_out=16,
                        x_stride=16, w_stride=16, out_stride=16,
                        row_ptr=rp, col_idx=ci, adj_val=av, x_dense=x, W=w, out=y)

What the driver does on every call
  * writes the scalar and pointer argument registers (it accepts every pointer naming the HLS
    flow produces: <name>_1/_2, <name>_0/_1, one 64-bit <name>, and the out -> out_r rename);
  * flushes the input buffers and the output/status buffers (so no dirty cache line of the CPU
    can later overwrite what the IP wrote), starts the IP, waits for ap_done with a timeout,
    invalidates the output/status buffers;
  * decodes the status words; with ``check=True`` (default) a non-zero status code raises
    GNNACCError instead of returning an output buffer that the IP did not write.

The IP checks shapes, strides and the CSR structure itself and reports violations in the status
code. It cannot check buffer addresses or sizes: a buffer that is too small makes it read or
write past the buffer in DDR. The driver therefore checks, before starting the IP, that every
buffer the call will touch is large enough and has the element width the IP expects
(``check_sizes=True``). Python timing (``RunResult.elapsed_s``) includes PS overhead and is not
a measurement of the PL.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

try:  # the status decoding is shared with the reference model when it is next to this file
    from gnnacc_ref import STATUS_NAMES, decode_flags
except ImportError:  # pragma: no cover - standalone copy on the board
    STATUS_NAMES = {0: "ST_SUCCESS", 1: "ST_ERR_INVALID_ARGS", 2: "ST_ERR_OUT_OF_BOUNDS", 3: "ST_ERR_STRIDE",
                    4: "ST_ERR_STRIDE_TOO_LARGE", 5: "ST_ERR_CSR_A_INVALID", 6: "ST_ERR_CSR_X_INVALID",
                    7: "ST_ERR_UNSUPPORTED", 8: "ST_ERR_NULLPTR", 9: "ST_ERR_W_NOT_LOADED",
                    10: "ST_ERR_W_SHAPE_MISMATCH", 11: "ST_ERR_ABORTED", 12: "ST_ERR_ADJ_NOT_LOADED",
                    13: "ST_ERR_ADJ_SHAPE_MISMATCH"}

    def decode_flags(flags: int) -> Dict[str, object]:
        names = ["CLEARED", "LOADED_W", "LOADED_ADJ", "MISSING_W", "MISSING_ADJ", "COMPUTE_SKIPPED",
                 "COMPUTED", "ABORTED", "PROFILE"]
        f = int(flags) & 0xFFFFFFFF
        return {"flags": [n for i, n in enumerate(names) if f >> i & 1],
                "qbits": (f >> 16) & 0xF, "revision": (f >> 24) & 0xFF}

AP_START, AP_DONE, AP_IDLE = 0x1, 0x2, 0x4
STATUS_WORDS = 8

SCALARS = ("x_format", "load_w", "load_adj", "clear_state", "debug_level", "profile_enable", "abort_flag",
           "num_nodes", "num_edges", "x_nnz", "f_in", "f_out", "x_stride", "w_stride", "out_stride")
POINTERS = ("row_ptr", "col_idx", "adj_val", "x_dense", "x_row_ptr", "x_col_idx", "x_val", "W", "out",
            "status_out")
INPUT_POINTERS = POINTERS[:-2]


class GNNACCError(RuntimeError):
    """The IP returned a non-zero status code."""

    def __init__(self, result: "RunResult"):
        super().__init__(f"gnnacc returned {result.name} ({result.status0}); flags={result.flags}")
        self.result = result


@dataclass
class RunResult:
    status0: int
    status_words: np.ndarray
    name: str = ""
    flags: List[str] = field(default_factory=list)
    qbits: int = 0              # Q bits the bitstream was built with (0: older build, not reported)
    revision: int = 0           # status-layout revision (0: older build)
    profile: Optional[Dict[str, int]] = None   # loop-iteration counters when profile_enable=1
    elapsed_s: float = 0.0      # PS wall time of start..done (Python overhead included)

    @property
    def ok(self) -> bool:
        return self.status0 == 0


def decode_status(words) -> RunResult:
    w = np.asarray(words, dtype=np.int64).reshape(-1)
    code = int(w[0]) if w.size else -1
    info = decode_flags(int(w[1]) if w.size > 1 else 0)
    prof = None
    if "PROFILE" in info["flags"] and w.size >= 8:
        prof = {"tiles": int(w[4]), "proj_iters": int(w[5]), "agg_iters": int(w[6]), "load_iters": int(w[7])}
    return RunResult(status0=code, status_words=w.copy(), name=STATUS_NAMES.get(code, f"unknown({code})"),
                     flags=list(info["flags"]), qbits=int(info["qbits"]), revision=int(info["revision"]), profile=prof)


class GNNACCDriver:
    def __init__(self, overlay: Any, ip_name: str = "gnnacc_0", *, timeout_s: float = 10.0,
                 allocator: Optional[Callable[..., Any]] = None):
        if not hasattr(overlay, ip_name):
            raise AttributeError(f"Overlay does not contain IP '{ip_name}'. "
                                 f"Available IPs: {list(getattr(overlay, 'ip_dict', {}).keys())}")
        self.ol = overlay
        self.ip = getattr(overlay, ip_name)
        self.rm = self.ip.register_map
        self.timeout_s = float(timeout_s)
        self._allocator = allocator
        self._status_buf = None
        self._regs: Dict[str, Tuple[str, ...]] = {}
        self._resolve_registers()
        self.qbits: Optional[int] = None      # learnt from the first status word that reports it
        self.revision: Optional[int] = None

    # ------------------------------------------------------------ registers
    def _has(self, name: str) -> bool:
        try:
            return hasattr(self.rm, name)
        except Exception:
            return False

    def _resolve_registers(self) -> None:
        for s in SCALARS:
            if not self._has(s):
                raise AttributeError(f"register '{s}' not found in the IP register map")
            self._regs[s] = (s,)
        for p in POINTERS:
            bases = (p, f"{p}_r")
            for b in bases:
                if self._has(f"{b}_1") and self._has(f"{b}_2"):
                    self._regs[p] = (f"{b}_1", f"{b}_2")
                    break
                if self._has(f"{b}_0") and self._has(f"{b}_1"):
                    self._regs[p] = (f"{b}_0", f"{b}_1")
                    break
                if self._has(b):
                    self._regs[p] = (b,)
                    break
            else:
                raise AttributeError(f"could not locate the pointer registers for '{p}' "
                                     f"(tried {p}, {p}_r with _1/_2, _0/_1 and a single 64-bit register)")

    def _write_reg(self, name: str, value: int) -> None:
        setattr(self.rm, name, int(value))

    def _set_ptr(self, arg: str, buf: Any) -> None:
        addr = 0 if buf is None else int(getattr(buf, "physical_address", getattr(buf, "device_address", 0)))
        regs = self._regs[arg]
        if len(regs) == 2:
            self._write_reg(regs[0], addr & 0xFFFFFFFF)
            self._write_reg(regs[1], (addr >> 32) & 0xFFFFFFFF)
        else:
            self._write_reg(regs[0], addr)

    # ------------------------------------------------------------ control
    def start(self) -> None:
        self.ip.write(0x00, AP_START)

    def is_idle(self) -> bool:
        return bool(self.ip.read(0x00) & AP_IDLE)

    def wait(self, timeout_s: Optional[float] = None) -> None:
        limit = self.timeout_s if timeout_s is None else float(timeout_s)
        t0 = time.perf_counter()
        while not (self.ip.read(0x00) & AP_DONE):
            if limit and time.perf_counter() - t0 > limit:
                raise TimeoutError(f"gnnacc: no ap_done after {limit:.1f} s")

    def _dummy(self):
        if getattr(self, "_dummy_buf", None) is None:
            alloc = self._allocator
            if alloc is None:
                from pynq import allocate as alloc  # type: ignore
            self._dummy_buf = alloc(shape=(16,), dtype=np.int32)
        return self._dummy_buf

    def _status_buffer(self, status_out):
        if status_out is not None:
            return status_out
        if self._status_buf is None:
            alloc = self._allocator
            if alloc is None:
                from pynq import allocate as alloc  # type: ignore
            self._status_buf = alloc(shape=(16,), dtype=np.int32)
        return self._status_buf

    # ------------------------------------------------------------ one call
    def call(self, *, x_format: int = 0, load_w: int = 0, load_adj: int = 0, clear_state: int = 0,
             debug_level: int = 0, profile_enable: int = 0, abort_flag: int = 0,
             num_nodes: int = 0, num_edges: int = 0, x_nnz: int = 0, f_in: int = 0, f_out: int = 0,
             x_stride: int = 0, w_stride: int = 0, out_stride: int = 0,
             row_ptr: Any = None, col_idx: Any = None, adj_val: Any = None, x_dense: Any = None,
             x_row_ptr: Any = None, x_col_idx: Any = None, x_val: Any = None, W: Any = None,
             out: Any = None, status_out: Any = None, check: bool = True,
             check_sizes: bool = True) -> RunResult:
        """One IP call with every argument explicit (None = NULL pointer). Returns the decoded
        status; raises GNNACCError on a non-zero status code when check=True and ValueError,
        before touching the IP, when a buffer is too small for the call (check_sizes=True)."""
        status_out = self._status_buffer(status_out)
        if check_sizes and not clear_state:
            check_buffer_sizes(x_format=x_format, load_w=load_w, load_adj=load_adj, num_nodes=num_nodes,
                               num_edges=num_edges, x_nnz=x_nnz, f_in=f_in, f_out=f_out, x_stride=x_stride,
                               w_stride=w_stride, out_stride=out_stride, row_ptr=row_ptr, col_idx=col_idx,
                               adj_val=adj_val, x_dense=x_dense, x_row_ptr=x_row_ptr, x_col_idx=x_col_idx,
                               x_val=x_val, W=W, out=out, status_out=status_out)
        if not self.is_idle():
            self.wait()
        scalars = dict(x_format=x_format, load_w=load_w, load_adj=load_adj, clear_state=clear_state,
                       debug_level=debug_level, profile_enable=profile_enable, abort_flag=abort_flag,
                       num_nodes=num_nodes, num_edges=num_edges, x_nnz=x_nnz, f_in=f_in, f_out=f_out,
                       x_stride=x_stride, w_stride=w_stride, out_stride=out_stride)
        for k, v in scalars.items():
            self._write_reg(self._regs[k][0], int(v))
        bufs = dict(row_ptr=row_ptr, col_idx=col_idx, adj_val=adj_val, x_dense=x_dense, x_row_ptr=x_row_ptr,
                    x_col_idx=x_col_idx, x_val=x_val, W=W, out=out, status_out=status_out)
        for k, b in bufs.items():
            self._set_ptr(k, b)
        if self.revision == 0:
            # Older bitstreams (status-layout revision 0) reject a NULL row_ptr / col_idx / adj_val /
            # x_dense / W even when the call does not read them. Point those the call will not read
            # at a small dummy buffer; a pointer the call does read stays NULL and is reported.
            unused = []
            if not load_adj:
                unused += ["row_ptr", "col_idx", "adj_val"]
            if not load_w:
                unused.append("W")
            if x_format == 1:
                unused.append("x_dense")
            for k in unused:
                if bufs[k] is None:
                    bufs[k] = self._dummy()
                    self._set_ptr(k, bufs[k])
        for b in bufs.values():          # inputs, and outputs too: no dirty line may be evicted later
            if b is not None and hasattr(b, "flush"):
                b.flush()
        t0 = time.perf_counter()
        self.start()
        self.wait()
        elapsed = time.perf_counter() - t0
        for b in (out, status_out):
            if b is not None and hasattr(b, "invalidate"):
                b.invalidate()
        res = decode_status(np.array(status_out[:STATUS_WORDS], dtype=np.int64))
        res.elapsed_s = elapsed
        if res.revision >= 1:
            self.qbits, self.revision = res.qbits, res.revision
        elif self.revision is None:
            self.revision = 0
        if check and res.status0 != 0:
            raise GNNACCError(res)
        return res

    # ------------------------------------------------------------ public API
    def clear_state(self, check: bool = True) -> RunResult:
        """Invalidate the IP's W and adjacency caches. Call once after loading the bitstream.
        With a revision >= 1 bitstream the result also carries its Q bits (``self.qbits``)."""
        return self.call(clear_state=1, check=check)

    def load(self, *, num_nodes: int = 0, num_edges: int = 0, f_in: int = 0, f_out: int = 0,
             x_stride: int = 0, w_stride: int = 0, out_stride: int = 0, W: Any = None,
             row_ptr: Any = None, col_idx: Any = None, adj_val: Any = None, x_dense: Any = None,
             out: Any = None, status_out: Any = None, check: bool = True) -> RunResult:
        """Load W and/or the adjacency without requiring both. When both caches are valid after the
        loads the IP also computes (x_dense and out must then be valid buffers)."""
        return self.call(load_w=int(W is not None), load_adj=int(row_ptr is not None), num_nodes=num_nodes,
                         num_edges=num_edges, f_in=f_in, f_out=f_out, x_stride=x_stride or f_in,
                         w_stride=w_stride or f_in, out_stride=out_stride or f_out, W=W, row_ptr=row_ptr,
                         col_idx=col_idx, adj_val=adj_val, x_dense=x_dense, out=out, status_out=status_out,
                         check=check)

    def run_dense(self, *, num_nodes: int, num_edges: int, f_in: int, f_out: int, x_stride: int,
                  w_stride: int, out_stride: int, row_ptr: Any, col_idx: Any, adj_val: Any, x_dense: Any,
                  W: Any, out: Any, status_out: Any = None, load_w: int = 1, load_adj: int = 1,
                  debug_level: int = 0, profile_enable: int = 0, abort_flag: int = 0,
                  check: bool = True) -> RunResult:
        """One layer with dense X. With load_w=0 / load_adj=0 the cached W / adjacency are used
        (their shapes must match, else ST_ERR_*_SHAPE_MISMATCH)."""
        return self.call(x_format=0, load_w=load_w, load_adj=load_adj, debug_level=debug_level,
                         profile_enable=profile_enable, abort_flag=abort_flag, num_nodes=num_nodes,
                         num_edges=num_edges, f_in=f_in, f_out=f_out, x_stride=x_stride, w_stride=w_stride,
                         out_stride=out_stride, row_ptr=row_ptr, col_idx=col_idx, adj_val=adj_val,
                         x_dense=x_dense, W=W, out=out, status_out=status_out, check=check)

    def run_sparse(self, *, num_nodes: int, num_edges: int, x_nnz: int, f_in: int, f_out: int,
                   w_stride: int, out_stride: int, row_ptr: Any, col_idx: Any, adj_val: Any,
                   x_row_ptr: Any, x_col_idx: Any, x_val: Any, W: Any, out: Any, status_out: Any = None,
                   load_w: int = 1, load_adj: int = 1, debug_level: int = 0, profile_enable: int = 0,
                   abort_flag: int = 0, check: bool = True) -> RunResult:
        """One layer with X as CSR (x_row_ptr / x_col_idx / x_val). Note: at Q=1 only the stored
        entries are bipolarised; absent entries stay 0 (dense X would turn them into +1)."""
        return self.call(x_format=1, load_w=load_w, load_adj=load_adj, debug_level=debug_level,
                         profile_enable=profile_enable, abort_flag=abort_flag, num_nodes=num_nodes,
                         num_edges=num_edges, x_nnz=x_nnz, f_in=f_in, f_out=f_out, x_stride=f_in,
                         w_stride=w_stride, out_stride=out_stride, row_ptr=row_ptr, col_idx=col_idx,
                         adj_val=adj_val, x_row_ptr=x_row_ptr, x_col_idx=x_col_idx, x_val=x_val, W=W,
                         out=out, status_out=status_out, check=check)


def _elements(buf) -> Tuple[int, int]:
    a = np.asarray(buf)
    return int(a.size), int(a.dtype.itemsize)


def check_buffer_sizes(*, x_format, load_w, load_adj, num_nodes, num_edges, x_nnz, f_in, f_out, x_stride,
                       w_stride, out_stride, row_ptr, col_idx, adj_val, x_dense, x_row_ptr, x_col_idx, x_val,
                       W, out, status_out) -> None:
    """Raise ValueError if a buffer the call reads or writes is too small or has the wrong element
    width (index arrays: 4 bytes, int8 data: 1 byte, outputs: 4 bytes). NULL buffers are left to
    the IP, which reports them as ST_ERR_NULLPTR."""
    need = []
    if load_adj:
        need += [("row_ptr", row_ptr, num_nodes + 1, 4), ("col_idx", col_idx, num_edges, 4),
                 ("adj_val", adj_val, num_edges, 1)]
    if load_w and f_out > 0:
        need.append(("W", W, (f_out - 1) * w_stride + f_in, 1))
    if x_format == 0 and num_nodes > 0:
        need.append(("x_dense", x_dense, (num_nodes - 1) * x_stride + f_in, 1))
    if x_format == 1:
        need += [("x_row_ptr", x_row_ptr, num_nodes + 1, 4), ("x_col_idx", x_col_idx, x_nnz, 4),
                 ("x_val", x_val, x_nnz, 1)]
    if num_nodes > 0 and f_out > 0:
        need.append(("out", out, (num_nodes - 1) * out_stride + f_out, 4))
    need.append(("status_out", status_out, STATUS_WORDS, 4))
    for name, buf, n, width in need:
        if buf is None:
            continue
        size, itemsize = _elements(buf)
        if itemsize != width:
            raise ValueError(f"{name}: elements of {itemsize} bytes, the IP reads {width}-byte elements")
        if size < n:
            raise ValueError(f"{name}: {size} elements, the call needs {n}")


def qbits_from_bitfile(path: str) -> Optional[int]:
    """Q bits encoded in an overlay file name such as gnnacc_q4.bit (None if absent)."""
    import re
    m = re.search(r"_q(\d+)[^/\\]*\.bit$", str(path))
    q = int(m.group(1)) if m else None
    return q if q in (1, 2, 4, 8) else None
