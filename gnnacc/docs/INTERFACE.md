# GNNACC interface

The contract between the host and `gnnacc_0`: registers, arguments, buffer layouts, status words, and the order
of calls. [ARCHITECTURE.md](ARCHITECTURE.md) explains what happens inside a call.

## Registers

One AXI4-Lite slave (`s_axi_control`), `ap_ctrl_hs` block protocol. The offsets below are the layout Vitis HLS
generates for the top function's argument order (scalars 8 bytes apart, 64-bit pointers 12 bytes apart);
confirm them in the generated `xgnnacc_hw.h` or with `print(ol.gnnacc_0.register_map)` on the board. The driver
finds registers by name, not by offset.

| Offset | Register | | Offset | Register |
|---|---|---|---|---|
| 0x00 | control: bit 0 `ap_start`, 1 `ap_done` (clears on read), 2 `ap_idle`, 3 `ap_ready` | | 0x88 | `row_ptr` (low, high at 0x8C) |
| 0x04 | global interrupt enable | | 0x94 | `col_idx` |
| 0x08 | IP interrupt enable | | 0xA0 | `adj_val` |
| 0x0C | IP interrupt status | | 0xAC | `x_dense` |
| 0x10 | `x_format` | | 0xB8 | `x_row_ptr` |
| 0x18 | `load_w` | | 0xC4 | `x_col_idx` |
| 0x20 | `load_adj` | | 0xD0 | `x_val` |
| 0x28 | `clear_state` | | 0xDC | `W` |
| 0x30 | `debug_level` | | 0xE8 | `out` |
| 0x38 | `profile_enable` | | 0xF4 | `status_out` |
| 0x40 | `abort_flag` | | | |
| 0x48 | `num_nodes` | | | |
| 0x50 | `num_edges` | | | |
| 0x58 | `x_nnz` | | | |
| 0x60 | `f_in` | | | |
| 0x68 | `f_out` | | | |
| 0x70 | `x_stride` | | | |
| 0x78 | `w_stride` | | | |
| 0x80 | `out_stride` | | | |

![register map](figures/register_map.svg)

*Figure 1. The register map as the emulated IP lays it out (`pynq/gnnacc_emulated.py`), with each pointer's element
type and `m_axi` bundle read from the kernel's INTERFACE pragmas. Orange: call flags; blue: sizes; white: strides;
purple: pointers to DDR buffers.*

PYNQ names a 64-bit pointer `<name>_1` / `<name>_2`, `<name>_0` / `<name>_1` or one 64-bit `<name>`, depending
on the tool versions, and may rename `out` to `out_r`. `GNNACCDriver` accepts all of these, and `gnnacc_emulated.py`
can present each naming to the tests.

## Arguments

| Argument | Values | Meaning |
|---|---|---|
| `x_format` | 0, 1 | dense X (`x_dense`) or CSR X (`x_row_ptr`, `x_col_idx`, `x_val`) |
| `load_w` | 0, 1 | read W from DDR into the W cache |
| `load_adj` | 0, 1 | read the adjacency CSR into the adjacency cache, checking it |
| `clear_state` | 0, 1 | invalidate both caches and do nothing else |
| `debug_level` | ≥ 0 | > 0: separate CSR validation passes over DDR (builds with `GNNACC_ENABLE_VALIDATION=1`, by default C simulation only); > 1 also checks every column index |
| `profile_enable` | 0, 1 | write the loop-iteration counters into status words 4–7 |
| `abort_flag` | 0, 1 | return `ST_ERR_ABORTED` at once (read only at the start of a call) |
| `num_nodes` N | 0 … MAX_NODES | rows of X, A and Y |
| `num_edges` E | 0 … MAX_EDGES | stored entries of A |
| `x_nnz` | 0 … MAX_X_NNZ | stored entries of sparse X (ignored for dense X) |
| `f_in`, `f_out` | 0 … MAX_F_IN, MAX_F_OUT | feature widths |
| `x_stride` | f_in … MAX_F_IN | elements between rows of dense X |
| `w_stride` | f_in … MAX_F_IN | elements between rows of W |
| `out_stride` | f_out … MAX_F_OUT | elements between rows of `out` |

## Buffers

![buffer layouts](figures/memory_layout.svg)

*Figure 2. a: a five-node graph and its CSR arrays. b: dense X, W and out with their strides. c: the status words
and the fields of word 1.*

| Pointer | Element | Elements the call touches | Read or written when |
|---|---|---|---|
| `row_ptr` | int32 | N + 1 | read with `load_adj = 1` |
| `col_idx` | int32 | E | read with `load_adj = 1` |
| `adj_val` | int8 | E | read with `load_adj = 1` |
| `x_dense` | int8 | N · x_stride (row i at i · x_stride) | read with `x_format = 0`, once per output tile |
| `x_row_ptr` | int32 | N + 1 | read with `x_format = 1` |
| `x_col_idx` | int32 | x_nnz (feature indices k < f_in) | read with `x_format = 1` |
| `x_val` | int8 | x_nnz | read with `x_format = 1` |
| `W` | int8 | f_out · w_stride, `W[o][k]` at o · w_stride + k | read with `load_w = 1` |
| `out` | int32 | N · out_stride; columns ≥ f_out are not written | written by a computing call |
| `status_out` | int32 | 8 | written at the end of every call |

The adjacency is a CSR whose row `i` lists the nodes `j` that node `i` aggregates from:
`y_i = Σ_e Q(adj_val[e]) · h_{col_idx[e]}` for `e` in `row_ptr[i] .. row_ptr[i+1]`. The loader checks
`row_ptr[0] = 0`, non-decreasing row pointers, `row_ptr[N] = E` and `0 ≤ col_idx < N`. Pointers that a call will
not read may be NULL (revision 1); `out` and `status_out` never may.

The IP cannot know how large a buffer is: a buffer shorter than the table above makes it read or write past its
end in DDR. `GNNACCDriver` checks every buffer the call touches for length and element width before it starts
the IP (`check_sizes=True`).

## Status words

![status words](figures/status_words.svg)

*Figure 3. The eight status words, the bit fields of word 1 and the status codes, drawn from `gnnacc.hpp` and
`pynq/gnnacc_ref.py`. Dashed: written only with `profile_enable = 1`.*

| Word | Content |
|---|---|
| 0 | status code (below) |
| 1 | flags: bit 0 CLEARED, 1 LOADED_W, 2 LOADED_ADJ, 3 MISSING_W, 4 MISSING_ADJ, 5 COMPUTE_SKIPPED, 6 COMPUTED, 7 ABORTED, 8 PROFILE; bits 19–16 the build's Q bits; bits 31–24 the status-layout revision (1) |
| 2, 3 | N and E of the call |
| 4–7 | with `profile_enable = 1`: tiles, projection iterations, aggregation iterations, loader iterations; 0 otherwise |

| Code | Name | Cause | Cache state after |
|---:|---|---|---|
| 0 | `ST_SUCCESS` | computed, cleared, or a load-only call (`COMPUTE_SKIPPED`) | as loaded |
| 1 | `ST_ERR_INVALID_ARGS` | a negative count, or `x_format` not 0 or 1 | unchanged |
| 2 | `ST_ERR_OUT_OF_BOUNDS` | N, E, f_in, f_out or x_nnz above its MAX | unchanged |
| 3 | `ST_ERR_STRIDE` | `x_stride` or `w_stride` < f_in, or `out_stride` < f_out | unchanged |
| 4 | `ST_ERR_STRIDE_TOO_LARGE` | a stride above MAX_F_IN / MAX_F_OUT | unchanged |
| 5 | `ST_ERR_CSR_A_INVALID` | the adjacency failed the loader's check (or a validation pass) | adjacency invalid; a W loaded by the same call is kept |
| 6 | `ST_ERR_CSR_X_INVALID` | a malformed sparse-X row range or column index; the output is still written, with ranges clamped | as loaded |
| 7 | `ST_ERR_UNSUPPORTED` | channel set enforced and not met, or sparse X compiled out | unchanged |
| 8 | `ST_ERR_NULLPTR` | a pointer the call would use is NULL; with a NULL `status_out` nothing at all is written | unchanged |
| 9 | `ST_ERR_W_NOT_LOADED` | compute call, no load requested, W cache invalid | unchanged |
| 10 | `ST_ERR_W_SHAPE_MISMATCH` | W cache reused with another `w_stride`, `f_in` or `f_out` | an adjacency loaded by the same call is kept |
| 11 | `ST_ERR_ABORTED` | `abort_flag = 1` | unchanged |
| 12 | `ST_ERR_ADJ_NOT_LOADED` | compute call, no load requested, W valid, adjacency invalid | unchanged |
| 13 | `ST_ERR_ADJ_SHAPE_MISMATCH` | adjacency cache reused with another N or E | a W loaded by the same call is kept |

"Unchanged" holds because every check up to the validation passes returns before the loads, and codes 9 and 12
occur only when no load was requested. The order of the checks is in ARCHITECTURE.md, Figure 4.

## Calling sequence

![one batch on the board](figures/ps_pl_sequence.svg)

*Figure 4. One evaluation batch of the notebook: setup once, the CSR structure once per batch, then one call per
head.*

1. After loading the bitstream: `clear_state = 1` once. Its status word 1 reports Q and the revision, so the host
   learns what it is talking to (`load_gnnacc()` checks both against the file name).
2. Loads and computes may be combined or separate: `load_w = 1, load_adj = 1` and compute in one call, or a
   load-only call followed by compute calls with `load_w = load_adj = 0`.
3. A compute call that reuses a cache must pass the shape it was loaded with. Values are not compared: loading a
   new W or new adjacency values with the same shape is the host's responsibility (`load_w = 1` / `load_adj = 1`).
4. Status code 0 is the only result that makes `out` meaningful, with one exception: `CSR_X_INVALID` writes an
   output computed from clamped ranges.

```python
from block7_gnnacc import load_gnnacc
S = load_gnnacc()                                    # clear_state, Q and revision checked
acc, allocate = S.driver, S.allocate
r = acc.load(num_nodes=N, num_edges=E, f_in=F, f_out=F, W=w, row_ptr=rp, col_idx=ci, adj_val=av,
             x_dense=x, out=y)                       # loads both caches (and computes, as both are valid)
for x_batch in batches:                              # new X, cached W and A
    x[:] = x_batch
    r = acc.run_dense(num_nodes=N, num_edges=E, f_in=F, f_out=F, x_stride=F, w_stride=F, out_stride=F,
                      row_ptr=rp, col_idx=ci, adj_val=av, x_dense=x, W=w, out=y, load_w=0, load_adj=0)
```

## Bitstreams built from the uploaded kernel

| | revision 0 (uploaded kernel) | revision 1 (this repository) |
|---|---|---|
| status word 1 bits 31–8 | 0 | PROFILE, Q bits, revision |
| profile words 4–7 | always 0 | iteration counters with `profile_enable = 1` |
| adjacency check in hardware | none (C simulation only) | fused into the loader |
| sparse-X check | none | row ranges and columns |
| NULL pointers a call does not read | rejected (`ST_ERR_NULLPTR`) | allowed |
| NULL `status_out` | writes through address 0 | rejected, nothing written |
| loader iterations | over the MAX bounds | over the call's sizes |

`GNNACCDriver` works with both: it reads the revision from the first status it sees, and for revision 0 it
points the pointers a call does not read at a small dummy buffer. `gnnacc_ref.Build(legacy=True)` models the
uploaded kernel; on 2 592 calls it matched that kernel's C simulation word for word (sequences without a NULL
`status_out`, which crashes the uploaded kernel's C simulation).
