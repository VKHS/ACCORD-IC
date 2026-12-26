# GNNACC architecture

GNNACC is a Vitis HLS accelerator for one quantised graph layer per call,

```
Y = sat32( Q(A) · ( Q(X) · Q(W)ᵀ ) )        X: N × f_in,  W: f_out × f_in,  A: N × N sparse (CSR, E entries)
```

with the weights and the adjacency kept in on-chip caches between calls. On the Ultra96-V2 it runs as
`gnnacc_0` in its own PYNQ overlay, and the CIFAR-100 GAT notebook uses it to compute the neighbour
aggregation of each attention head. It is a separate IP from the ACCORD-IC blocks in the repository's
top-level `hls/`.

What this document states comes from the source (`hls/gnnacc.hpp`, `hls/gnnacc_gcn_qbits_channels.cpp`,
`ultra96_overlay/create_overlay.tcl`), from the C simulation and tests run in this repository, or from the
analytical model in `tools/gnnacc_resources.py`, and says which. No synthesis report, implementation result or
board measurement was produced here; the figures that need one are marked as estimates or models.

Contents: [1 System](#1-system) · [2 The IP](#2-the-ip) · [3 Control and cache state](#3-control-and-cache-state) ·
[4 Numerics](#4-numerics) · [5 Capacity and on-chip memory](#5-capacity-and-on-chip-memory) ·
[6 Work per call](#6-work-per-call) · [7 Limits of the current microarchitecture](#7-limits-of-the-current-microarchitecture) ·
[8 Build options](#8-build-options) · [9 Files](#9-files)

Register map, buffer layouts and status codes: [INTERFACE.md](INTERFACE.md). The notebook and its recorded run:
[NOTEBOOK.md](NOTEBOOK.md). What changed from the uploaded version and how it was checked:
[REVISION_NOTES.md](REVISION_NOTES.md).

## 1. System

![SoC and overlay](figures/soc_overlay.svg)

*Figure 1. The overlay built by `ultra96_overlay/create_overlay.tcl` on the Ultra96-V2 (Zynq UltraScale+
XCZU3EG-SBVA484-1-I). Blue: processing system and software; orange: programmable logic; purple: DDR and AXI4
data traffic; grey: interconnect.*

| Element | Setting (create_overlay.tcl) | Why it matters |
|---|---|---|
| Processing system | `zynq_ultra_ps_e` 3.5 with the Ultra96-V2 board preset (Avnet board files) | The preset configures DDR, MIO and the PS–PL ports; without it the HP/HPC ports are off |
| PL clock | `pl_clk0` = 100 MHz (`GNNACC_PL_MHZ`), one clock domain for everything | Matches the HLS target (`clock=10ns`, 20 % uncertainty) |
| Control path | `M_AXI_HPM0_FPD` → SmartConnect `sc_ctrl` (1×1) → `s_axi_control` | AXI4-Lite: arguments, pointers, `ap_start` / `ap_done` |
| Data path | `m_axi_gmem0..5` → SmartConnect `sc_ddr` (6×1) → `S_AXI_HPC0_FPD`, 128 bit | All IP traffic shares one PS DDR port |
| Reset | `pl_resetn0` → NOT → `proc_sys_reset` (`ext_reset_in` active high, set and read back) | `interconnect_aresetn` to both SmartConnects, `peripheral_aresetn` to `ap_rst_n` |
| Address map | `assign_bd_address`; the board run's `ip_dict` showed `gnnacc_0` at base `0xA000_0000` | Without an address range in the `.hwh`, PYNQ lists only `'ps'` |
| Timing | `report_timing_summary`; build stops when WNS or WHS < 0 (`GNNACC_ALLOW_TIMING_FAIL=1` overrides) | A bitstream with negative slack can run and compute wrong values |

The host buffers come from `pynq.allocate`: physically contiguous memory (CMA) in the PS DDR, whose physical
addresses the driver writes into the IP's pointer registers. The IP's masters reach DDR through the HPC port
without relying on cache coherence: the driver flushes every buffer before `ap_start` and invalidates the
output and status buffers after `ap_done` (outputs are flushed before the start too, so that no dirty CPU cache
line can be written back over the IP's results later).

## 2. The IP

![IP datapath](figures/ip_datapath.svg)

*Figure 2. Inside `gnnacc_0`: control, the two cache loaders, the on-chip stores (dashed: block RAM), the
projection and aggregation engines that run once per output tile of 16 columns, and the status writer. Left:
the DDR arrays with their AXI master bundles.*

### 2.1 State kept between calls

| Variable | Shape and type | Set by | Meaning |
|---|---|---|---|
| `W_cache` | `[MAX_F_OUT][MAX_F_IN]` of `q_t` (Q-bit) | `load_w = 1` | Q(W), only the active `f_out × f_in` block is written |
| `adj_rowptr_cache` | `[MAX_NODES + 1]` int32 | `load_adj = 1` | CSR row pointers of A |
| `adj_colidx_cache`, `adj_val_cache_raw` | `[MAX_EDGES]` int32, int8 | `load_adj = 1` | CSR columns and raw values of A (Q applied when used) |
| `W_valid`, `ADJ_valid` | 1 bit each | loads, `clear_state` | whether a compute call may use the cache |
| `cached_w_stride / f_in / f_out`, `cached_num_nodes / num_edges` | int | loads | a compute call must match them (shape check) |

`h_tile[MAX_NODES][16]` (int32) is also static but is scratch: it holds one tile of `H = Q(X)·Q(W)ᵀ` within a
call. All of these are `static` in the top function, which Vitis HLS turns into on-chip memories and registers
that keep their contents between calls; `clear_state` only resets the valid flags and cached shapes.

### 2.2 Interfaces

| Bundle | Arrays | Direction | Read when |
|---|---|---|---|
| `s_axi_control` | 15 scalars, 10 pointers, `ap_ctrl_hs` | PS writes | every call |
| `m_axi_gmem0` | `row_ptr`, `x_row_ptr` | read | `load_adj = 1` / sparse X |
| `m_axi_gmem1` | `col_idx`, `x_col_idx` | read | `load_adj = 1` / sparse X |
| `m_axi_gmem2` | `adj_val`, `x_val` | read | `load_adj = 1` / sparse X |
| `m_axi_gmem3` | `x_dense` | read | dense X, once per output tile |
| `m_axi_gmem4` | `W` | read | `load_w = 1` |
| `m_axi_gmem5` | `out`, `status_out` | write | compute; every call |

Every master has `max_read_burst_length = 64` (or write) and 16 outstanding transactions. Bundles are shared
by arrays that are never read in the same phase: the adjacency arrays are read by the loader, the sparse-X
arrays by the projection, after the adjacency is on chip.

### 2.3 Loaders

`load_W_cache` walks `o < f_out`, `k < f_in` (inner loop pipelined at II = 1) and stores `Q(W[o·ws + k])`; it
costs `f_out · f_in` iterations. `load_adj_cache` copies `row_ptr[0..N]` and then `col_idx`, `adj_val[0..E)`, one
element per clock, `N + 1 + E` iterations, and checks the CSR on the values it is reading anyway: `row_ptr[0] = 0`,
non-decreasing, `row_ptr[N] = E`, `0 ≤ col_idx < N`. A failed check leaves the adjacency cache invalid and returns
`ST_ERR_CSR_A_INVALID`. The uploaded kernel's loaders iterated over the `MAX_*` bounds whatever the shape (65 536
iterations for W, 17 409 for A in the default build) and checked the CSR only in C simulation; see
[REVISION_NOTES.md](REVISION_NOTES.md).

### 2.4 Projection engine (one tile)

```
for i < N:                                   # node
    acc[0..15] = 0                           # 16 lanes, ap_int<32>, fully partitioned
    for k < f_in:                            # pipelined, II = 1: one X element per clock
        xk = Q(x_dense[i·xs + k])
        acc[l] += xk · W_cache[base + l][k]  # l < len, 16 MACs per clock
    h_tile[i][l] = acc[l]                    # 16 parallel writes
```

`W_cache` is partitioned cyclically by 16 along the output-feature dimension, so lane `l` of tile `t` always
reads bank `(16t + l) mod 16 = l`: the 16 weight reads of a clock hit 16 different banks. Sparse X replaces the
`k` loop by the stored entries of row `i` (`x_row_ptr`, `x_col_idx`, `x_val`), with the row range clamped
(SAFE_MODE) and every malformed range or column index reported as `ST_ERR_CSR_X_INVALID` after the call (the
output is still written).

### 2.5 h_tile

`h_tile[1024][16]` int32 is completely partitioned along its second dimension: 16 banks of 1024 words, one per
lane. The projection writes the 16 lanes of node `i` in parallel; the aggregation reads row `j` of all 16 banks in
parallel, one row per clock, in whatever order the edges give.

### 2.6 Aggregation engine (one tile)

```
for i < N:
    acc[0..15] = 0                           # ap_int<64>
    for e in rowptr[i] .. rowptr[i+1]:       # pipelined, II = 1: one edge per clock
        j = colidx[e]                        # skipped if outside [0, N) (SAFE_MODE)
        a = Q(val[e])
        acc[l] += a · h_tile[j][l]           # 16 MACs per clock
    out[i·os + base + l] = sat32(acc[l])     # l < len
```

The adjacency arrays are read from the on-chip cache, so after `load_adj` the edge loop issues no DDR reads; the
only DDR traffic of the aggregation is the output write, 16 int32 values per node per tile.

### 2.7 Tiling

![tiling and work](figures/tiling_schedule.svg)

*Figure 3. a: one call in tiles of 16 output columns. b: loop iterations of one call of the notebook's
workload from the iteration model (`tools/gnnacc_resources.py`); a lower bound, not a measurement.*

![one tile, step by step](film/tile.svg)

*One tile at work on a graph of 16 nodes with two neighbours each (`film/make_film.py`): the projection of node 0 step by step, the other nodes in one picture each, then
one edge per picture. The running sums end in the output of the bit-exact model, and the 256 and 32 steps are those of its status words. No recording of hardware.*

The tile loop runs `⌈f_out / 16⌉` times; each pass runs the projection for all `N` nodes and then the
aggregation for all `N` nodes. Consequences that follow from the code:

* dense X is read from DDR once per tile (`⌈f_out / 16⌉ · N · f_in` bytes per call);
* the two stages of a tile do not overlap, and tiles do not overlap (there is no `DATAFLOW`);
* a last tile with `len < 16` leaves `16 − len` lanes idle for the whole tile;
* columns `f_out .. out_stride − 1` of `out` are never written, so the host may pad rows.

### 2.8 Status writer

Unless `status_out` is NULL (rejected by the pointer check), every call ends by writing eight int32 words: the
status code, the flags (with Q and the status-layout revision in the upper half), N, E and, with
`profile_enable = 1`, four loop-iteration counters. [INTERFACE.md](INTERFACE.md#status-words) has the layout.

## 3. Control and cache state

![call flow](figures/call_flow.svg)

*Figure 4. What one call does, in order. Red: exits with an error code; every exit writes the status words.*

The checks run in a fixed order, so a call with several problems reports the first: clear, abort, argument
values, strides, pointers, optional DDR validation passes, cache loads, cache presence, cache shapes, compute.
The cache behaviour follows from three rules:

1. **Loads first.** A call loads W and/or A when asked, before deciding whether it can compute, so a call can
   load only W, only A, or both. If after the loads a cache is still invalid, a call that requested a load
   succeeds with `COMPUTE_SKIPPED` (a load-only call); a call that requested none fails with `W_NOT_LOADED`
   (checked first) or `ADJ_NOT_LOADED`.
2. **Shapes are bound to the cache.** A compute call that reuses a cache must pass the shape it was loaded with:
   `w_stride`, `f_in`, `f_out` for W and `N`, `E` for A (`ST_ERR_*_SHAPE_MISMATCH` otherwise). The values in the
   cache are not compared, only the shape.
3. **clear_state invalidates, it does not erase.** It resets the valid flags and cached shapes and nothing else, so
   it is cheap; after it the next compute call must load both caches again.

| Cache state before the call | `load_w` | `load_adj` | Result |
|---|---|---|---|
| both invalid (after `clear_state`) | 0 | 0 | 9 `W_NOT_LOADED` |
| both invalid | 1 | 0 | 0, `COMPUTE_SKIPPED`, W cached |
| W valid, A invalid | 0 | 0 | 12 `ADJ_NOT_LOADED` |
| W valid, A invalid | 0 | 1 | computes (A loaded and checked in this call) |
| both valid | 0 | 0 | computes if both shapes match |
| both valid | 0 | 1 | computes; a malformed A gives 5 and leaves A invalid |

`abort_flag` is read once, at the start of a call; it cannot stop a running call. `debug_level > 0` adds
separate validation passes over the CSR arrays in DDR when the kernel is compiled with
`GNNACC_ENABLE_VALIDATION=1`, which is the default only in C simulation. The adjacency check that also runs in
hardware is the one fused into the loader; the sparse-X checks run inside the projection in both builds.

## 4. Numerics

![quantisation](figures/quantization.svg)

*Figure 5. a: the operand quantiser Q for each build. b: widths along one output value and the bounds they
imply. c: how one GAT head is mapped onto one call.*

* **Q is a saturating map from the int8 container to the Q-bit domain**: `[−QMAX, QMAX]` with QMAX = 127, 7, 1 for
  Q = 8, 4, 2 (so −128 is read as −127), and the bipolar `{−1, +1}` for Q = 1, where every value ≥ 0, including 0,
  becomes +1. It is applied to X when read, to W when cached and to adjacency values when used.
* **Q = 1 changes what dense and sparse X compute**: dense X turns every zero feature into +1, sparse X never sees
  absent entries. In C simulation of the uploaded kernel, 494 of 512 outputs differed between the two formats on
  the same data at Q = 1, and none at Q = 2, 4, 8. An identity W is all +1 at Q = 1, which is why the GAT mapping
  refuses Q = 1.
* **Accumulators**: the projection sums at most `f_in · QMAX²` in magnitude, below 2²³ at the supported sizes, so its
  32-bit accumulator cannot wrap (that needs `f_in ≥ 133 145` at Q = 8). The aggregation accumulates in 64 bits
  and cannot overflow; its result is saturated to int32, which happens for large values on nodes with five or more
  edges at Q = 8 and is exercised by the testbench.
* **Between layers** the host has to turn the int32 output back into int8. The uploaded multi-layer testbench
  clamped the int32 values directly, which put 83–87 % of the next layer's inputs at ±QMAX for Q = 2, 4, 8; the
  revised testbench uses a power-of-two shift with rounding, after which 8.4 % (Q = 2), 52 of 646 912 (Q = 4) and 3
  of 646 912 (Q = 8) are at ±QMAX (C simulation, `tb_gnnacc_3layer.cpp`).

![accumulator ranges](figures/accumulator_bounds.svg)

*Figure 6. Worst-case ranges from the symmetric quantiser and the accumulator widths in `gnnacc.hpp`. a: the int32
projection accumulator holds `f_in · QMAX²`, which first wraps at f_in = 133 145 for Q = 8, far above every build's
MAX_F_IN (256, or 1536 for the Cora-sized build). b: the aggregation sums in 64 bits and saturates to int32 once;
at f_in = 256 and Q = 8 the saturation is reachable from five edges.*

## 5. Capacity and on-chip memory

The capacity knobs are compile-time macros (section 8). The block-RAM estimate below counts the five on-chip
arrays, each bank mapped to its cheapest BRAM18 shape (16K×1 … 512×36); it leaves out the m_axi adapters'
buffers and whatever packing Vitis HLS chooses, so C synthesis decides the real number
(`python3 tools/gnnacc_resources.py`).

| Build (HLS config) | MAX_NODES | MAX_EDGES | MAX_F_IN | BRAM18 (estimate) | ZU3EG (432) |
|---|---:|---:|---:|---:|---|
| default, Q = 8 (`hls_config_q8.cfg`, the overlays) | 1024 | 16 384 | 256 | 107 | 25 % |
| default, Q = 4 | 1024 | 16 384 | 256 | 91 | 21 % |
| `hls_config_3layer_cora_q8.cfg` | 4096 | 16 384 | 256 | 209 | 48 % |
| `hls_config_sweep_cora_q*.cfg` (Q = 8) | 4096 | 32 768 | 256 | 249 | 58 % |
| `hls_config_cora_q8.cfg` | 4096 | 65 536 | 1536 | 489 | does not fit |

At the default build the split is: `W_cache` 32 (16 banks of 4096 × 8 bit; 16 at Q = 4), `h_tile` 32 (16 banks of
1024 × 32 bit), `adj_colidx_cache` 32, `adj_val_cache_raw` 8, `adj_rowptr_cache` 3. The Cora-sized config is meant
for C simulation of Cora's raw 1433 features; the ZU3EG has 216 BRAM36 (432 BRAM18) and no UltraRAM. Each lane
has one multiplier in each engine (16 + 16); whether they map to DSP slices or LUTs at Q ≤ 8 is decided by
synthesis.

![block RAM per build](figures/bram_estimates.svg)

*Figure 7. The block-RAM estimate per build and per array (`tools/gnnacc_resources.py`); m_axi adapter buffers are
not counted, and C synthesis reports the real figure.*

## 6. Work per call

The revised kernel reports its own loop iterations (`profile_enable = 1`, status words 4–7):

| Counter | Iterations |
|---|---|
| tiles | `⌈f_out / 16⌉` |
| projection | dense: `tiles · N · f_in`; sparse: `tiles · stored X entries` |
| aggregation | `tiles · E` (edges visited) |
| loaders | `f_out · f_in` if `load_w`, plus `N + 1 + E` if `load_adj` |

Each counted iteration is one step of a loop pipelined at II = 1, so at 100 MHz a call takes at least
`iterations / 100` µs. For one head of the notebook (N = 1024, E = 4096, f = 16) that is 25 601 iterations
(≥ 256 µs) with W cached, against 103 425 (≥ 1.03 ms) for the uploaded kernel and notebook (W reloaded per head,
loaders over the MAX bounds); per batch of 32 heads ≥ 8.2 ms against ≥ 33.1 ms (Figure 3b). These are lower
bounds from a model, and loose ones, for the reasons in the next section. The real figures come from C/RTL
co-simulation or from timing calls on the board, neither of which was run here; `elapsed_s` in the driver's
`RunResult` is PS wall time and includes the PS overhead.

![loop iterations per head and per batch](figures/iteration_model.svg)

*Figure 8. a: loop iterations of one call for one GAT head, by loop, for the uploaded kernel (W reloaded per head,
loaders over the MAX bounds) and the revised one. b: the lower bound per batch of 32 heads at 100 MHz. From the
iteration model (`tools/gnnacc_resources.py --iterations`): one iteration per cycle, no memory stalls, no host
time; not a measurement.*

## 7. Limits of the current microarchitecture

These follow from the code; none was changed in this revision, which kept the kernel's datapath as uploaded and
changed control, checks and loaders (see REVISION_NOTES.md). They are the places where cycles go.

| Property | Effect | Possible change (not implemented) |
|---|---|---|
| The inner loops restart for every node | Pipeline fill and drain per node: with `f_in = 16` and 4 edges per node, the per-node overhead is of the order of the iterations themselves, so the lower bound in section 6 is loose | Flatten (node, k) and (node, edge) into single pipelined loops with the accumulator reset by condition |
| Projection and aggregation run one after the other, tiles one after the other | No overlap between the two engines or between tiles | Ping-pong `h_tile` (2 × 32 BRAM18) and `DATAFLOW` over tiles |
| One X element per clock from DDR | The projection is limited to 1 byte per clock of a 16-byte port | Read 16 int8 per clock (128-bit) and feed 16 k-steps per beat |
| GAT heads use the projection only to copy X into `h_tile` (identity W) | 16 384 of the 25 601 iterations of a head are a copy | A bypass mode writing `Q(X)` into `h_tile` directly; at 16 bytes per clock 1 024 iterations |
| X is re-read per tile | `⌈f_out / 16⌉` reads of X | Keep X on chip when `N · f_in` fits, or tile over nodes |
| All six masters share one HPC port | Fine for this kernel (≤ 4 bytes per clock in any phase) | Separate HP ports if the engines are widened |

## 8. Build options

All defaults are in `hls/gnnacc.hpp`; an HLS config only states what differs (`syn.cflags`, `tb.cflags`).

| Macro | Default | Effect |
|---|---|---|
| `GNNACC_Q_BITS` | 8 | operand width: 1, 2, 4 or 8 (any other value is a compile error) |
| `MAX_NODES`, `MAX_EDGES`, `MAX_F_IN`, `MAX_F_OUT` | 1024, 16 384, 256, 256 | capacity of the caches and of `h_tile`; larger calls return `ST_ERR_OUT_OF_BOUNDS` |
| `MAX_X_NNZ` | `MAX_NODES · MAX_F_IN` | bound on sparse X entries |
| `TILE_FOUT` | 16 | output columns per tile = lanes of both engines |
| `GNNACC_ENABLE_SPARSE_X` | 1 | 0 removes the sparse-X path (`x_format = 1` then returns `ST_ERR_UNSUPPORTED`) |
| `SAFE_MODE` | 1 | clamp CSR ranges and skip out-of-range columns inside the compute loops |
| `GNNACC_CHECK_CSR_ON_LOAD` | 1 | adjacency check fused into the loader, in C simulation and hardware |
| `GNNACC_ENABLE_VALIDATION` | 1 in C simulation, 0 in synthesis | separate DDR validation passes when `debug_level > 0` |
| `GNNACC_ENFORCE_CHANNEL_SET` | 0 | 1: only f_in, f_out ∈ {16, 32, 64, 128, 256} |
| `STATUS_WORDS` | 8 | words written to `status_out` |

## 9. Files

| Path | Content |
|---|---|
| `hls/gnnacc.hpp`, `hls/gnnacc_gcn_qbits_channels.cpp` | the kernel |
| `hls/tb_gnnacc.cpp`, `tb_gnnacc_3layer.cpp`, `tb_gnnacc_sweep.cpp`, `tb_ref.hpp` | testbenches and their shared reference |
| `hls/tb_case_runner.cpp` | replays a binary call sequence through the kernel (used by the Python–C++ differential test) |
| `hls/Makefile`, `hls/mutation_test.py`, `hls/gen_hls_configs.py`, `hls/hls_config*.cfg`, `hls/run_*.sh` | g++ C simulation, mutation testing, Vitis configs and scripts |
| `pynq/` | driver, bit-exact model, emulated overlay, overlay loader, GAT helper, board health, sanity check |
| `ultra96_overlay/` | Vivado block design, implementation with timing gate, `.bit` / `.hwh` / `.xsa` |
| `notebooks/` | the CIFAR-100 notebook, its module, the recorded PL-18 log |
| `tools/` | resource and iteration model, Planetoid export, report and handoff tools, copy and diagnosis scripts |
| `docs/figures/make_figures.py` | draws every figure of these documents |
