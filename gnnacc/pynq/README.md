# GNNACC on PYNQ (Ultra96-V2): host-side code

Everything in this folder runs on the Ultra96's ARM cores (PS) under PYNQ, and, except for the
`pynq` import itself, also on a PC against the emulated overlay. Only NumPy is required.

![host software](../docs/figures/host_stack.svg)

*The stack from the notebook to the IP: the GAT helper, the overlay loader, the driver, and either the PYNQ
overlay on the board or the emulated IP around the bit-exact model.*

| File | Role |
|---|---|
| `gnnacc_pynq_driver.py` | `GNNACCDriver`: register access, buffer checks, cache coherence, start/wait with timeout, status decoding, `GNNACCError` |
| `gnnacc_ref.py` | Bit-exact NumPy model of the IP (every output word and status word); `Build(legacy=True)` models the earlier kernel |
| `block7_gnnacc.py` | `load_gnnacc()`: finds and loads `gnnacc_q<Q>.bit`, checks the `.hwh`, the IP name and the Q bits, returns a checked driver |
| `gat_pl.py` | `GATAggregatorPL`: GAT neighbour aggregation on the IP (identity W, attention as adjacency values), with its error bound |
| `gnnacc_health.py` | `board_health()`: SoC temperatures, CPU frequencies, memory, read from sysfs; never raises |
| `gnnacc_emulated.py` | `EmulatedOverlay` / `allocate`: a `pynq.Overlay` look-alike whose IP runs the model (no board) |
| `gnnacc_ultra96_sanity.py` / `.ipynb` | IP vs model on random graphs: outputs and status codes must all match |

## On the board

```bash
# on the PC that built the overlay (copies the .bit/.hwh pair and every file above)
gnnacc/tools/scp_overlay_and_driver_to_ultra96.sh gnnacc/ultra96_overlay/overlay_out_q8 \
    xilinx@192.168.3.1 /home/xilinx/jupyter_notebooks/gnnacc_q8
```

Then, in that folder on the Ultra96, open `gnnacc_ultra96_sanity.ipynb` and run it, or
`python3 gnnacc_ultra96_sanity.py --overlay_dir . --bit gnnacc_q8.bit` from a root shell in the
PYNQ environment. Exit status 0 = PASS, 1 = mismatch, 2 = setup problem.

In a notebook:

```python
from block7_gnnacc import load_gnnacc
S = load_gnnacc()                     # the only gnnacc_q*.bit here, or load_gnnacc("gnnacc_q8.bit")
acc, allocate = S.driver, S.allocate  # S.qbits, S.revision, S.notes
```

## Driver

One IP call computes one layer, `Y = sat32(Q(A) · (Q(X) · Q(W)ᵀ))`, with W and the adjacency kept
in on-chip caches between calls (`docs/INTERFACE.md` has the register map, the status codes and
the buffer layouts).

```python
import numpy as np
N, E, F_IN, F_OUT = 64, 400, 16, 16
rp  = allocate(shape=(N + 1,), dtype=np.int32)        # CSR of A: row_ptr, col_idx, values
ci  = allocate(shape=(E,), dtype=np.int32)
av  = allocate(shape=(E,), dtype=np.int8)
x   = allocate(shape=(N * F_IN,), dtype=np.int8)      # dense X, row-major, stride x_stride
w   = allocate(shape=(F_OUT * F_IN,), dtype=np.int8)  # W as [F_OUT][F_IN], stride w_stride
y   = allocate(shape=(N * F_OUT,), dtype=np.int32)

acc.clear_state()                                     # once after loading the bitstream
r = acc.run_dense(num_nodes=N, num_edges=E, f_in=F_IN, f_out=F_OUT, x_stride=F_IN, w_stride=F_IN,
                  out_stride=F_OUT, row_ptr=rp, col_idx=ci, adj_val=av, x_dense=x, W=w, out=y)
r = acc.run_dense(..., load_w=0, load_adj=0)          # reuse both caches: only X is read
```

* `run_dense`, `run_sparse` (X as CSR), `load` (fill caches only), `clear_state` and the general
  `call` all return a `RunResult` (`status0`, `name`, `flags`, `qbits`, `revision`, `profile`,
  `elapsed_s`). A non-zero status raises `GNNACCError` unless `check=False`: an output buffer the IP
  did not write is never returned silently.
* Before starting the IP the driver checks that every buffer the call reads or writes is large
  enough and has the element width the IP expects (index arrays 4 bytes, values 1 byte, output 4
  bytes). The IP checks shapes, strides and CSR structure itself but cannot check addresses.
* Every buffer is flushed before the start (outputs too, so no dirty CPU cache line can later
  overwrite what the IP wrote) and the output and status buffers are invalidated after `ap_done`.
* `wait()` has a timeout (10 s by default, `timeout_s=`).
* `profile_enable=1` makes a revision-1 bitstream report its loop-iteration counters in status
  words 4–7. `elapsed_s` is PS wall time around start/wait, not a PL measurement.
* Bitstreams built from the earlier kernel (status revision 0) work too: the driver points the
  pointers such a call does not read at a dummy buffer, because that kernel rejects them as NULL.

Pitfalls that the model and the tests make explicit:

* **Q = 1 is bipolar**: every operand becomes ±1 and a stored 0 becomes +1. Dense and sparse X
  therefore compute different functions at Q = 1 (absent sparse entries stay 0), and an identity
  W is no longer an identity. `GATAggregatorPL` refuses Q = 1.
* Operands are saturated to ±QMAX (127, 7, 1 for Q = 8, 4, 2): a value of −128 at Q = 8 is read
  as −127.
* The projection accumulates in 32 bits (wraps), the aggregation in 64 bits, and the output is
  saturated to 32 bits.

## GAT aggregation

```python
from gat_pl import GATAggregatorPL
agg = GATAggregatorPL(acc, allocate, max_nodes=1024, max_edges=4096, features=16)  # Q from the IP
agg.set_graph(src, dst, n)            # once per batch graph
h = agg.aggregate(Wh_head, alpha)     # per head: float [n, 16] -> float32 [n, 16]
```

The identity W is loaded once; the adjacency values (the head's attention) are reloaded per head.
`aggregate_reference()` gives what the PL returns, computed with the model. When every node's
attention sums to 1 (softmax), the two roundings bound the difference to the float result by
`s · (1/2 + deg/2 + deg/(2·QMAX))` per output (s = max|Wh|/QMAX, the per-head feature scale; deg:
the node's degree); the tests check this bound.

## On a PC

```bash
python3 gnnacc_ultra96_sanity.py --emulate --qbits 4
python3 -m pytest ../../tests/test_gnnacc_driver.py -q
```

`EmulatedOverlay` exposes `gnnacc_0` with an `ap_ctrl_hs` control register (`ap_done` clears on
read) and the pointer register naming of a chosen HLS version; its IP runs `gnnacc_ref` when
`ap_start` is written. Use it to test host code, not to estimate performance.
