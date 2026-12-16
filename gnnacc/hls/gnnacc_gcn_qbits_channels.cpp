/*
 * gnnacc_gcn_qbits_channels.cpp
 * =============================
 *
 * Quantised (int8 container) GCN-style layer accelerator in Vitis HLS.
 *
 * Math (one call = one layer):
 *   H = Q(X) * Q(W)^T            projection, one output tile of TILE_FOUT columns at a time
 *   Y = sat32( Q(A) * H )        aggregation over the CSR adjacency
 *
 * Where:
 *   - Q() saturates an int8 container value to the GNNACC_Q_BITS domain (gnnacc.hpp)
 *   - A is CSR adjacency (row_ptr/col_idx/adj_val), cached on chip by load_adj=1
 *   - X is either dense (x_dense) or CSR-sparse (x_row_ptr/x_col_idx/x_val); it is streamed
 *     from DDR on every call, once per output tile
 *   - W is a dense weight matrix, row-major by output feature, cached on chip by load_w=1
 *
 * Per output tile the two stages run back to back: the projection fills h_tile (all nodes x
 * TILE_FOUT lanes), then the aggregation reads it and writes the tile's output columns.
 *
 * Robustness notes
 * ----------------
 * 1) Stateful caches:
 *    - W_cache and the adjacency caches persist across kernel calls.
 *    - Host must call load_w=1 when W changes and load_adj=1 when the graph (or its values)
 *      changes; host should call clear_state=1 once after the bitstream is loaded.
 *    - A compute call checks the cached shapes against its arguments
 *      (ST_ERR_W_SHAPE_MISMATCH / ST_ERR_ADJ_SHAPE_MISMATCH).
 *
 * 2) Checks:
 *    - Adjacency: fused into the cache loader (GNNACC_CHECK_CSR_ON_LOAD, default on), in C
 *      simulation and in hardware. A malformed CSR leaves the adjacency cache invalid and
 *      returns ST_ERR_CSR_A_INVALID.
 *    - Sparse X: row ranges and column indices are checked while computing; a malformed X CSR
 *      returns ST_ERR_CSR_X_INVALID (the output is still written, with SAFE_MODE clamping).
 *    - debug_level > 0 adds separate validation passes over DDR when GNNACC_ENABLE_VALIDATION=1
 *      (default only in C simulation).
 *
 * 3) "Code Analyzer" pragma parsing:
 *    - Some pragma fields (notably INTERFACE depth=...) are parsed as expressions.
 *      Macros don't always expand reliably there.
 *    - We therefore use const-int aliases (P_*) inside pragmas.
 */

#include "gnnacc.hpp"

// All compile-time options (GNNACC_Q_BITS, SAFE_MODE, GNNACC_ENABLE_SPARSE_X,
// GNNACC_ENABLE_VALIDATION, GNNACC_CHECK_CSR_ON_LOAD, ...) have their defaults in gnnacc.hpp.

// Lane counts used for partial unrolling (defaults to TILE_FOUT)
#ifndef PROJ_FOUT_LANES
#define PROJ_FOUT_LANES TILE_FOUT
#endif

#ifndef FOUT_LANES
#define FOUT_LANES TILE_FOUT
#endif

// ============================================================
// Const-int aliases for pragma expressions (avoid macro parsing issues)
// ============================================================
static const int P_MAX_NODES        = MAX_NODES;
static const int P_MAX_EDGES        = MAX_EDGES;
static const int P_MAX_F_IN         = MAX_F_IN;
static const int P_MAX_F_OUT        = MAX_F_OUT;
static const int P_MAX_X_NNZ        = MAX_X_NNZ;
static const int P_TILE_FOUT        = TILE_FOUT;
static const int P_PROJ_FOUT_LANES  = PROJ_FOUT_LANES;
static const int P_FOUT_LANES       = FOUT_LANES;
static const int P_MAX_TILES        = (MAX_F_OUT + TILE_FOUT - 1) / TILE_FOUT;
static const int P_MAX_NODES_P1     = MAX_NODES + 1;

// ============================================================
// Internal types
// ============================================================

// q_t and the quantisation helpers are defined in gnnacc.hpp so that the kernel and the
// testbenches stay bit-exact across Q settings.

typedef ap_int<32> proj_acc_t;
typedef ap_int<64> agg_acc_t;
typedef ap_uint<32> cnt_t;      // loop-iteration counters (profile words)

// ============================================================
// Global on-chip storage (persistent across kernel calls)
// ============================================================

static q_t   W_cache[MAX_F_OUT][MAX_F_IN];
static idx_t adj_rowptr_cache[MAX_NODES + 1];
static idx_t adj_colidx_cache[MAX_EDGES];
static io_t  adj_val_cache_raw[MAX_EDGES];

// Intermediate buffer for one output tile: H_tile[node][lane]
static proj_acc_t h_tile[MAX_NODES][TILE_FOUT];

// Cache validity + shape guards
static ap_uint<1> W_valid   = 0;
static ap_uint<1> ADJ_valid = 0;
static int cached_w_stride  = -1;
static int cached_f_in      = -1;
static int cached_f_out     = -1;
static int cached_num_nodes = -1;
static int cached_num_edges = -1;

// ============================================================
// Helpers
// ============================================================
// Quantisation helpers (clamp_to_q, q_to_acc) and saturation (sat32) live in gnnacc.hpp so the
// testbench can share identical behaviour.

static inline void safe_range(idx_t start_in, idx_t end_in, idx_t max_exclusive,
                              idx_t &start_out, idx_t &end_out) {
#pragma HLS INLINE
  idx_t s = start_in;
  idx_t e = end_in;
  if (s < 0) s = 0;
  if (e < 0) e = 0;
  if (s > max_exclusive) s = max_exclusive;
  if (e > max_exclusive) e = max_exclusive;
  if (e < s) e = s;
  start_out = s;
  end_out   = e;
}

#if GNNACC_ENFORCE_CHANNEL_SET
static inline bool is_supported_channels(int x) {
#pragma HLS INLINE
  // Adjust this set as needed for your experiments.
  return (x == 16) || (x == 32) || (x == 64) || (x == 128) || (x == 256);
}
#else
static inline bool is_supported_channels(int) {
#pragma HLS INLINE
  return true;
}
#endif

// ============================================================
// Optional CSR validation passes (off-chip reads) - runtime gated by debug_level
// ============================================================

#if GNNACC_ENABLE_VALIDATION
static StatusCode validate_csr_rowptr_a(const idx_t *row_ptr, idx_t num_rows, idx_t nnz) {
#pragma HLS INLINE off
  if (row_ptr == (const idx_t*)0) return ST_ERR_NULLPTR;
  if (row_ptr[0] != 0) return ST_ERR_CSR_A_INVALID;
  if (row_ptr[num_rows] != nnz) return ST_ERR_CSR_A_INVALID;

  idx_t prev = row_ptr[0];
  for (int i = 1; i <= MAX_NODES; i++) {
#pragma HLS PIPELINE II=1
    if (i > num_rows) break;
    idx_t cur = row_ptr[i];
    if (cur < prev) return ST_ERR_CSR_A_INVALID;
    if (cur < 0 || cur > nnz) return ST_ERR_CSR_A_INVALID;
    prev = cur;
  }
  return ST_SUCCESS;
}

static StatusCode validate_csr_cols_range(const idx_t *col_idx, idx_t nnz,
                                         idx_t col_max_excl, StatusCode err_code) {
#pragma HLS INLINE off
  if (col_idx == (const idx_t*)0) return ST_ERR_NULLPTR;
  for (int e = 0; e < MAX_EDGES; e++) {
#pragma HLS PIPELINE II=1
    if (e >= nnz) break;
    idx_t j = col_idx[e];
    if (j < 0 || j >= col_max_excl) return err_code;
  }
  return ST_SUCCESS;
}

#if GNNACC_ENABLE_SPARSE_X
static StatusCode validate_csr_rowptr_x(const idx_t *x_row_ptr, idx_t num_rows, idx_t x_nnz) {
#pragma HLS INLINE off
  if (x_row_ptr == (const idx_t*)0) return ST_ERR_NULLPTR;
  if (x_row_ptr[0] != 0) return ST_ERR_CSR_X_INVALID;
  if (x_row_ptr[num_rows] != x_nnz) return ST_ERR_CSR_X_INVALID;

  idx_t prev = x_row_ptr[0];
  for (int i = 1; i <= MAX_NODES; i++) {
#pragma HLS PIPELINE II=1
    if (i > num_rows) break;
    idx_t cur = x_row_ptr[i];
    if (cur < prev) return ST_ERR_CSR_X_INVALID;
    if (cur < 0 || cur > x_nnz) return ST_ERR_CSR_X_INVALID;
    prev = cur;
  }
  return ST_SUCCESS;
}
#endif
#endif

// ============================================================
// Cache loaders
// ============================================================

// Reads and caches only the active f_out x f_in block of W. The projection never reads
// W_cache outside that block (o < f_out, k < f_in), so the rest may hold stale values.
// Returns the number of loop iterations (f_out * f_in).
static cnt_t load_W_cache(const w_t *W, idx_t w_stride, idx_t f_in, idx_t f_out) {
#pragma HLS INLINE off
  cnt_t iters = 0;
  // W layout: row-major by output feature (o): W[o*w_stride + k]
  for (int o = 0; o < MAX_F_OUT; o++) {
#pragma HLS LOOP_TRIPCOUNT min=1 max=MAX_F_OUT
    if (o >= f_out) break;
    for (int k = 0; k < MAX_F_IN; k++) {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=1 max=MAX_F_IN
      if (k >= f_in) break;
      W_cache[o][k] = clamp_to_q(W[o * w_stride + k]);
    }
    iters += (cnt_t)f_in;
  }
  return iters;
}

// Caches row_ptr[0..num_nodes] and col_idx/adj_val[0..num_edges). With GNNACC_CHECK_CSR_ON_LOAD
// it also checks, on the values it is reading anyway, that the CSR is well formed. Sets `ok` to
// false otherwise; the cache is then partially overwritten and must not be used.
// Returns the number of loop iterations (num_nodes + 1 + num_edges).
static cnt_t load_adj_cache(const idx_t *row_ptr, const idx_t *col_idx, const io_t *adj_val,
                            idx_t num_nodes, idx_t num_edges, bool &ok) {
#pragma HLS INLINE off
  bool good = true;
  idx_t prev = 0;
  for (int i = 0; i < MAX_NODES + 1; i++) {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=1 max=P_MAX_NODES_P1
    if (i > num_nodes) break;
    const idx_t v = row_ptr[i];
    adj_rowptr_cache[i] = v;
#if GNNACC_CHECK_CSR_ON_LOAD
    if ((i == 0 && v != 0) || v < prev || v > num_edges || (i == num_nodes && v != num_edges)) {
      good = false;
    }
#endif
    prev = v;
  }
  for (int e = 0; e < MAX_EDGES; e++) {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=0 max=MAX_EDGES
    if (e >= num_edges) break;
    const idx_t cj = col_idx[e];
    adj_colidx_cache[e]  = cj;
    adj_val_cache_raw[e] = adj_val[e];
#if GNNACC_CHECK_CSR_ON_LOAD
    if (cj < 0 || cj >= num_nodes) good = false;
#endif
  }
  ok = good;
  return (cnt_t)(num_nodes + 1) + (cnt_t)num_edges;
}

// ============================================================
// Projection: compute one tile of H = XW into h_tile
// ============================================================

// Returns the number of MAC-loop iterations (num_nodes * f_in).
static cnt_t project_tile_dense(const io_t *x_dense, idx_t x_stride,
                                idx_t num_nodes, idx_t f_in,
                                idx_t base, idx_t len) {
#pragma HLS INLINE off
  cnt_t iters = 0;

  for (int i = 0; i < MAX_NODES; i++) {
#pragma HLS LOOP_TRIPCOUNT min=1 max=MAX_NODES
    if (i >= num_nodes) break;

    proj_acc_t acc[TILE_FOUT];
#pragma HLS ARRAY_PARTITION variable=acc complete dim=1
    for (int tt = 0; tt < TILE_FOUT; tt++) {
#pragma HLS UNROLL
      acc[tt] = 0;
    }

    for (int k = 0; k < MAX_F_IN; k++) {
#pragma HLS PIPELINE II=1
      if (k >= f_in) break;
      const proj_acc_t xk = q_to_acc(x_dense[i * x_stride + k]);
      for (int tt = 0; tt < TILE_FOUT; tt++) {
#pragma HLS UNROLL factor=P_PROJ_FOUT_LANES
        if (tt < len) {
          const int o = (int)base + tt;
          acc[tt] += (proj_acc_t)(xk * (proj_acc_t)W_cache[o][k]);
        }
      }
    }

    for (int tt = 0; tt < TILE_FOUT; tt++) {
#pragma HLS UNROLL
      if (tt < len) {
        h_tile[i][tt] = acc[tt];
      }
    }
    iters += (cnt_t)f_in;
  }
  return iters;
}

#if GNNACC_ENABLE_SPARSE_X
// Returns the number of MAC-loop iterations (stored entries visited). Sets x_bad if a row range
// is malformed (row 0 not starting at 0, a decreasing or out-of-range range, last row not ending
// at x_nnz) or a column index lies outside [0, f_in).
static cnt_t project_tile_sparse(const idx_t *x_row_ptr, const idx_t *x_col_idx, const io_t *x_val,
                                 idx_t x_nnz,
                                 idx_t num_nodes, idx_t f_in,
                                 idx_t base, idx_t len,
                                 bool &x_bad) {
#pragma HLS INLINE off
  cnt_t iters = 0;
  bool bad = false;

  for (int i = 0; i < MAX_NODES; i++) {
#pragma HLS LOOP_TRIPCOUNT min=1 max=MAX_NODES
    if (i >= num_nodes) break;

    proj_acc_t acc[TILE_FOUT];
#pragma HLS ARRAY_PARTITION variable=acc complete dim=1
    for (int tt = 0; tt < TILE_FOUT; tt++) {
#pragma HLS UNROLL
      acc[tt] = 0;
    }

    const idx_t start_in = x_row_ptr[i];
    const idx_t end_in   = x_row_ptr[i + 1];
    if ((i == 0 && start_in != 0) || end_in < start_in || start_in < 0 || end_in > x_nnz ||
        (i == num_nodes - 1 && end_in != x_nnz)) {
      bad = true;
    }
    idx_t start = start_in;
    idx_t end   = end_in;
#if SAFE_MODE
    safe_range(start_in, end_in, x_nnz, start, end);
#endif

    for (idx_t p = start; p < end; p++) {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=0 max=MAX_F_IN
      const idx_t k = x_col_idx[p];
      if (k < 0 || k >= f_in) { bad = true; continue; }
      const proj_acc_t xv = q_to_acc(x_val[p]);
      for (int tt = 0; tt < TILE_FOUT; tt++) {
#pragma HLS UNROLL factor=P_PROJ_FOUT_LANES
        if (tt < len) {
          const int o = (int)base + tt;
          acc[tt] += (proj_acc_t)(xv * (proj_acc_t)W_cache[o][k]);
        }
      }
    }

    for (int tt = 0; tt < TILE_FOUT; tt++) {
#pragma HLS UNROLL
      if (tt < len) {
        h_tile[i][tt] = acc[tt];
      }
    }
    iters += (end > start) ? (cnt_t)(end - start) : (cnt_t)0;
  }
  if (bad) x_bad = true;
  return iters;
}
#endif

// ============================================================
// Aggregation: compute one tile of Y = A * H_tile and write to out
// ============================================================

// Returns the number of edge-loop iterations (edges visited).
static cnt_t aggregate_tile(const idx_t *row_ptr, const idx_t *col_idx, const io_t *adj_val_raw,
                            idx_t num_nodes, idx_t num_edges,
                            idx_t base, idx_t len,
                            idx_t f_out, idx_t out_stride,
                            y_t *out) {
#pragma HLS INLINE off
  cnt_t iters = 0;

  for (int i = 0; i < MAX_NODES; i++) {
#pragma HLS LOOP_TRIPCOUNT min=1 max=MAX_NODES
    if (i >= num_nodes) break;

    agg_acc_t acc[TILE_FOUT];
#pragma HLS ARRAY_PARTITION variable=acc complete dim=1
    for (int tt = 0; tt < TILE_FOUT; tt++) {
#pragma HLS UNROLL
      acc[tt] = 0;
    }

    const idx_t e_start_in = row_ptr[i];
    const idx_t e_end_in   = row_ptr[i + 1];
    idx_t e_start = e_start_in;
    idx_t e_end   = e_end_in;
#if SAFE_MODE
    safe_range(e_start_in, e_end_in, num_edges, e_start, e_end);
#endif

    for (idx_t e = e_start; e < e_end; e++) {
#pragma HLS PIPELINE II=1
#pragma HLS LOOP_TRIPCOUNT min=0 max=MAX_NODES
      const idx_t j = col_idx[e];
#if SAFE_MODE
      if (j < 0 || j >= num_nodes) continue;
#endif
      const proj_acc_t a = q_to_acc(adj_val_raw[e]);
      for (int tt = 0; tt < TILE_FOUT; tt++) {
#pragma HLS UNROLL factor=P_FOUT_LANES
        if (tt < len) {
          const proj_acc_t h = h_tile[j][tt];
          acc[tt] += (agg_acc_t)a * (agg_acc_t)h;
        }
      }
    }

    for (int tt = 0; tt < TILE_FOUT; tt++) {
#pragma HLS UNROLL
      if (tt < len) {
        const int o = (int)base + tt;
        if (o < f_out) {
          out[i * out_stride + o] = sat32(acc[tt]);
        }
      }
    }
    iters += (e_end > e_start) ? (cnt_t)(e_end - e_start) : (cnt_t)0;
  }
  return iters;
}

// ============================================================
// Sequential tiled execution
// ============================================================

static void gcn_dense_sequential(const idx_t *row_ptr, const idx_t *col_idx, const io_t *adj_val_raw,
                                 const io_t *x_dense, idx_t x_stride,
                                 idx_t num_nodes, idx_t num_edges,
                                 idx_t f_in, idx_t f_out,
                                 idx_t out_stride,
                                 y_t *out,
                                 cnt_t &tiles, cnt_t &proj_iters, cnt_t &agg_iters) {
#pragma HLS INLINE off

  const idx_t n_tiles = (f_out + TILE_FOUT - 1) / TILE_FOUT;
  cnt_t pi = 0, ai = 0;
  for (idx_t t = 0; t < n_tiles; t++) {
#pragma HLS LOOP_TRIPCOUNT min=1 max=P_MAX_TILES
    const idx_t base = t * (idx_t)TILE_FOUT;
    const idx_t len  = ((base + TILE_FOUT) <= f_out) ? (idx_t)TILE_FOUT : (idx_t)(f_out - base);
    pi += project_tile_dense(x_dense, x_stride, num_nodes, f_in, base, len);
    ai += aggregate_tile(row_ptr, col_idx, adj_val_raw, num_nodes, num_edges, base, len, f_out, out_stride, out);
  }
  tiles = (cnt_t)n_tiles;
  proj_iters = pi;
  agg_iters = ai;
}

#if GNNACC_ENABLE_SPARSE_X
static void gcn_sparse_sequential(const idx_t *row_ptr, const idx_t *col_idx, const io_t *adj_val_raw,
                                  const idx_t *x_row_ptr, const idx_t *x_col_idx, const io_t *x_val,
                                  idx_t x_nnz,
                                  idx_t num_nodes, idx_t num_edges,
                                  idx_t f_in, idx_t f_out,
                                  idx_t out_stride,
                                  y_t *out,
                                  cnt_t &tiles, cnt_t &proj_iters, cnt_t &agg_iters,
                                  bool &x_bad) {
#pragma HLS INLINE off

  const idx_t n_tiles = (f_out + TILE_FOUT - 1) / TILE_FOUT;
  cnt_t pi = 0, ai = 0;
  bool bad = false;
  for (idx_t t = 0; t < n_tiles; t++) {
#pragma HLS LOOP_TRIPCOUNT min=1 max=P_MAX_TILES
    const idx_t base = t * (idx_t)TILE_FOUT;
    const idx_t len  = ((base + TILE_FOUT) <= f_out) ? (idx_t)TILE_FOUT : (idx_t)(f_out - base);
    pi += project_tile_sparse(x_row_ptr, x_col_idx, x_val, x_nnz, num_nodes, f_in, base, len, bad);
    ai += aggregate_tile(row_ptr, col_idx, adj_val_raw, num_nodes, num_edges, base, len, f_out, out_stride, out);
  }
  tiles = (cnt_t)n_tiles;
  proj_iters = pi;
  agg_iters = ai;
  x_bad = bad;
}
#endif

// ============================================================
// Top-level kernel
// ============================================================

extern "C" void gnnacc(
    int x_format,
    int load_w,
    int load_adj,
    int clear_state,
    int debug_level,
    int profile_enable,
    int abort_flag,
    int num_nodes,
    int num_edges,
    int x_nnz,
    int f_in,
    int f_out,
    int x_stride,
    int w_stride,
    int out_stride,
    const idx_t *row_ptr,
    const idx_t *col_idx,
    const io_t  *adj_val,
    const io_t  *x_dense,
    const idx_t *x_row_ptr,
    const idx_t *x_col_idx,
    const io_t  *x_val,
    const w_t   *W,
    y_t *out,
    y_t *status_out) {

  // -----------------
  // Interfaces
  // -----------------
  // Control
#pragma HLS INTERFACE s_axilite port=x_format       bundle=control
#pragma HLS INTERFACE s_axilite port=load_w         bundle=control
#pragma HLS INTERFACE s_axilite port=load_adj       bundle=control
#pragma HLS INTERFACE s_axilite port=clear_state    bundle=control
#pragma HLS INTERFACE s_axilite port=debug_level    bundle=control
#pragma HLS INTERFACE s_axilite port=profile_enable bundle=control
#pragma HLS INTERFACE s_axilite port=abort_flag     bundle=control
#pragma HLS INTERFACE s_axilite port=num_nodes      bundle=control
#pragma HLS INTERFACE s_axilite port=num_edges      bundle=control
#pragma HLS INTERFACE s_axilite port=x_nnz          bundle=control
#pragma HLS INTERFACE s_axilite port=f_in           bundle=control
#pragma HLS INTERFACE s_axilite port=f_out          bundle=control
#pragma HLS INTERFACE s_axilite port=x_stride       bundle=control
#pragma HLS INTERFACE s_axilite port=w_stride       bundle=control
#pragma HLS INTERFACE s_axilite port=out_stride     bundle=control

#pragma HLS INTERFACE s_axilite port=row_ptr        bundle=control
#pragma HLS INTERFACE s_axilite port=col_idx        bundle=control
#pragma HLS INTERFACE s_axilite port=adj_val        bundle=control
#pragma HLS INTERFACE s_axilite port=x_dense        bundle=control
#pragma HLS INTERFACE s_axilite port=x_row_ptr      bundle=control
#pragma HLS INTERFACE s_axilite port=x_col_idx      bundle=control
#pragma HLS INTERFACE s_axilite port=x_val          bundle=control
#pragma HLS INTERFACE s_axilite port=W              bundle=control
#pragma HLS INTERFACE s_axilite port=out            bundle=control
#pragma HLS INTERFACE s_axilite port=status_out     bundle=control
#pragma HLS INTERFACE s_axilite port=return         bundle=control

  // AXI masters
#pragma HLS INTERFACE m_axi depth=(P_MAX_NODES + 1)           port=row_ptr    offset=slave bundle=gmem0 max_read_burst_length=64 num_read_outstanding=16
#pragma HLS INTERFACE m_axi depth=P_MAX_EDGES                 port=col_idx    offset=slave bundle=gmem1 max_read_burst_length=64 num_read_outstanding=16
#pragma HLS INTERFACE m_axi depth=P_MAX_EDGES                 port=adj_val    offset=slave bundle=gmem2 max_read_burst_length=64 num_read_outstanding=16

#pragma HLS INTERFACE m_axi depth=(P_MAX_NODES * P_MAX_F_IN)   port=x_dense    offset=slave bundle=gmem3 max_read_burst_length=64 num_read_outstanding=16

#pragma HLS INTERFACE m_axi depth=(P_MAX_NODES + 1)           port=x_row_ptr  offset=slave bundle=gmem0 max_read_burst_length=64 num_read_outstanding=16
#pragma HLS INTERFACE m_axi depth=P_MAX_X_NNZ                 port=x_col_idx  offset=slave bundle=gmem1 max_read_burst_length=64 num_read_outstanding=16
#pragma HLS INTERFACE m_axi depth=P_MAX_X_NNZ                 port=x_val      offset=slave bundle=gmem2 max_read_burst_length=64 num_read_outstanding=16

#pragma HLS INTERFACE m_axi depth=(P_MAX_F_OUT * P_MAX_F_IN)   port=W          offset=slave bundle=gmem4 max_read_burst_length=64 num_read_outstanding=16

#pragma HLS INTERFACE m_axi depth=(P_MAX_NODES * P_MAX_F_OUT)  port=out        offset=slave bundle=gmem5 max_write_burst_length=64 num_write_outstanding=16
#pragma HLS INTERFACE m_axi depth=P_STATUS_WORDS               port=status_out offset=slave bundle=gmem5 max_write_burst_length=64 num_write_outstanding=16

  // -----------------
  // Storage directives
  // -----------------
#pragma HLS BIND_STORAGE   variable=W_cache           type=ram_2p impl=bram
#pragma HLS ARRAY_PARTITION variable=W_cache cyclic factor=P_PROJ_FOUT_LANES dim=1

#pragma HLS BIND_STORAGE   variable=adj_rowptr_cache  type=ram_2p impl=bram
#pragma HLS BIND_STORAGE   variable=adj_colidx_cache  type=ram_2p impl=bram
#pragma HLS BIND_STORAGE   variable=adj_val_cache_raw type=ram_2p impl=bram

#pragma HLS BIND_STORAGE   variable=h_tile            type=ram_2p impl=bram
#pragma HLS ARRAY_PARTITION variable=h_tile complete dim=2

  // -----------------
  // Status init
  // -----------------
  StatusCode st = ST_SUCCESS;
  ap_uint<32> flags = 0;
  cnt_t tiles = 0, proj_iters = 0, agg_iters = 0, load_iters = 0;
  bool x_bad = false;
  bool adj_ok = true;

  // -----------------
  // Clear state
  // -----------------
  if (clear_state) {
    flags |= (ap_uint<32>)SF_CLEARED;
    W_valid   = 0;
    ADJ_valid = 0;
    cached_w_stride  = -1;
    cached_f_in      = -1;
    cached_f_out     = -1;
    cached_num_nodes = -1;
    cached_num_edges = -1;
    // No heavy clears (W_cache/adj caches/h_tile) to keep clear_state cheap.
    st = ST_SUCCESS;
    goto WRITE_STATUS;
  }

  // -----------------
  // Abort check
  // -----------------
  if (abort_flag) {
    flags |= (ap_uint<32>)SF_ABORTED;
    st = ST_ERR_ABORTED;
    goto WRITE_STATUS;
  }

  // -----------------
  // Basic argument checks
  // -----------------
  if (num_nodes < 0 || num_edges < 0 || f_in < 0 || f_out < 0 || x_nnz < 0) {
    st = ST_ERR_INVALID_ARGS;
    goto WRITE_STATUS;
  }
  if (num_nodes > MAX_NODES || num_edges > MAX_EDGES || f_in > MAX_F_IN || f_out > MAX_F_OUT) {
    st = ST_ERR_OUT_OF_BOUNDS;
    goto WRITE_STATUS;
  }
  if (!is_supported_channels(f_in) || !is_supported_channels(f_out)) {
    st = ST_ERR_UNSUPPORTED;
    goto WRITE_STATUS;
  }
  // Stride sanity (we assume row-major dense layouts)
  if (x_stride < f_in || w_stride < f_in || out_stride < f_out) {
    st = ST_ERR_STRIDE;
    goto WRITE_STATUS;
  }
  if (x_stride > MAX_F_IN || w_stride > MAX_F_IN || out_stride > MAX_F_OUT) {
    st = ST_ERR_STRIDE_TOO_LARGE;
    goto WRITE_STATUS;
  }
  if (x_format != 0 && x_format != 1) {
    st = ST_ERR_INVALID_ARGS;
    goto WRITE_STATUS;
  }
  // Pointers that this call will dereference must be non-null: out and status_out always,
  // x_dense for dense X, the A arrays only when loading A, W only when loading W.
  if (out == (y_t*)0 || status_out == (y_t*)0 ||
      (x_format == 0 && x_dense == (const io_t*)0) ||
      (load_adj && (row_ptr == (const idx_t*)0 || col_idx == (const idx_t*)0 ||
                    adj_val == (const io_t*)0)) ||
      (load_w && W == (const w_t*)0)) {
    st = ST_ERR_NULLPTR;
    goto WRITE_STATUS;
  }

#if GNNACC_ENABLE_SPARSE_X
  if (x_format == 1) {
    if (x_row_ptr == (const idx_t*)0 || x_col_idx == (const idx_t*)0 || x_val == (const io_t*)0) {
      st = ST_ERR_NULLPTR;
      goto WRITE_STATUS;
    }
    if (x_nnz > MAX_X_NNZ) {
      st = ST_ERR_OUT_OF_BOUNDS;
      goto WRITE_STATUS;
    }
  }
#else
  if (x_format == 1) {
    st = ST_ERR_UNSUPPORTED;
    goto WRITE_STATUS;
  }
#endif

  // -----------------
  // Optional CSR validation passes over DDR (before caching)
  // -----------------
#if GNNACC_ENABLE_VALIDATION
  if (debug_level > 0) {
    if (load_adj) {
      st = validate_csr_rowptr_a(row_ptr, (idx_t)num_nodes, (idx_t)num_edges);
      if (st != ST_SUCCESS) goto WRITE_STATUS;
      if (debug_level > 1) {
        st = validate_csr_cols_range(col_idx, (idx_t)num_edges, (idx_t)num_nodes, ST_ERR_CSR_A_INVALID);
        if (st != ST_SUCCESS) goto WRITE_STATUS;
      }
    }

#if GNNACC_ENABLE_SPARSE_X
    if (x_format == 1) {
      st = validate_csr_rowptr_x(x_row_ptr, (idx_t)num_nodes, (idx_t)x_nnz);
      if (st != ST_SUCCESS) goto WRITE_STATUS;
      if (debug_level > 1) {
        st = validate_csr_cols_range(x_col_idx, (idx_t)x_nnz, (idx_t)f_in, ST_ERR_CSR_X_INVALID);
        if (st != ST_SUCCESS) goto WRITE_STATUS;
      }
    }
#endif
  }
#else
  (void)debug_level;  // validation passes compiled out
#endif

  // -----------------
  // Load caches (weights / adjacency)
  // -----------------
  // NOTE: We perform requested cache loads first. Validation for compute happens
  // afterwards so that (for example) the host can pre-load adjacency even if
  // weights are not yet loaded.
  if (load_w) {
    load_iters += load_W_cache(W, (idx_t)w_stride, (idx_t)f_in, (idx_t)f_out);
    W_valid = 1;
    cached_w_stride = w_stride;
    cached_f_in = f_in;
    cached_f_out = f_out;
    flags |= (ap_uint<32>)SF_LOADED_W;
  }

  if (load_adj) {
    load_iters += load_adj_cache(row_ptr, col_idx, adj_val, (idx_t)num_nodes, (idx_t)num_edges, adj_ok);
    if (!adj_ok) {
      // The cache now holds part of a malformed graph: invalidate it.
      ADJ_valid = 0;
      cached_num_nodes = -1;
      cached_num_edges = -1;
      st = ST_ERR_CSR_A_INVALID;
      goto WRITE_STATUS;
    }
    ADJ_valid = 1;
    cached_num_nodes = num_nodes;
    cached_num_edges = num_edges;
    flags |= (ap_uint<32>)SF_LOADED_ADJ;
  }

  // -----------------
  // If caches are not complete, decide whether this is an error
  // (pure compute call) or a valid "load-only" call.
  // -----------------
  if (!W_valid || !ADJ_valid) {
    if (!load_w && !load_adj) {
      // Nothing loaded and no loads requested -> error (W check has priority)
      if (!W_valid) {
        flags |= (ap_uint<32>)SF_MISSING_W;
        st = ST_ERR_W_NOT_LOADED;
      } else {
        flags |= (ap_uint<32>)SF_MISSING_ADJ;
        st = ST_ERR_ADJ_NOT_LOADED;
      }
    } else {
      // Loads were requested, but we cannot compute yet.
      flags |= (ap_uint<32>)SF_COMPUTE_SKIPPED;
      if (!W_valid) flags |= (ap_uint<32>)SF_MISSING_W;
      if (!ADJ_valid) flags |= (ap_uint<32>)SF_MISSING_ADJ;
      st = ST_SUCCESS;
    }
    goto WRITE_STATUS;
  }

  // -----------------
  // Validate caches (only if they were NOT updated in this call)
  // -----------------
  if (!load_w) {
    if (cached_w_stride != w_stride || cached_f_in != f_in || cached_f_out != f_out) {
      st = ST_ERR_W_SHAPE_MISMATCH;
      goto WRITE_STATUS;
    }
  }

  if (!load_adj) {
    if (cached_num_nodes != num_nodes || cached_num_edges != num_edges) {
      st = ST_ERR_ADJ_SHAPE_MISMATCH;
      goto WRITE_STATUS;
    }
  }

  flags |= (ap_uint<32>)SF_COMPUTED;

  // -----------------
  // Compute
  // -----------------
  if (x_format == 0) {
    gcn_dense_sequential(adj_rowptr_cache, adj_colidx_cache, adj_val_cache_raw,
                         x_dense, (idx_t)x_stride,
                         (idx_t)num_nodes, (idx_t)num_edges,
                         (idx_t)f_in, (idx_t)f_out,
                         (idx_t)out_stride,
                         out,
                         tiles, proj_iters, agg_iters);
  }
#if GNNACC_ENABLE_SPARSE_X
  else {
    gcn_sparse_sequential(adj_rowptr_cache, adj_colidx_cache, adj_val_cache_raw,
                          x_row_ptr, x_col_idx, x_val,
                          (idx_t)x_nnz,
                          (idx_t)num_nodes, (idx_t)num_edges,
                          (idx_t)f_in, (idx_t)f_out,
                          (idx_t)out_stride,
                          out,
                          tiles, proj_iters, agg_iters,
                          x_bad);
    if (x_bad) st = ST_ERR_CSR_X_INVALID;
  }
#endif

WRITE_STATUS:
  // -----------------
  // Status / profile
  // -----------------
  // Build identification: Q bits and status-layout revision in the upper half of word 1.
  flags |= (ap_uint<32>)(((uint32_t)GNNACC_Q_BITS & SF_QBITS_MASK) << SF_QBITS_SHIFT);
  flags |= (ap_uint<32>)(((uint32_t)GNNACC_IP_REVISION & SF_REV_MASK) << SF_REV_SHIFT);
  if (profile_enable) flags |= (ap_uint<32>)SF_PROFILE;

  // Never store through a null status pointer (address 0 is ordinary DDR on the board).
  if (status_out != (y_t*)0) {
    status_out[0] = (y_t)st;
    if (P_STATUS_WORDS > 1) status_out[1] = (y_t)flags;
    if (P_STATUS_WORDS > 2) status_out[2] = (y_t)num_nodes;
    if (P_STATUS_WORDS > 3) status_out[3] = (y_t)num_edges;
    if (P_STATUS_WORDS > 4) status_out[4] = profile_enable ? (y_t)tiles : (y_t)0;
    if (P_STATUS_WORDS > 5) status_out[5] = profile_enable ? (y_t)proj_iters : (y_t)0;
    if (P_STATUS_WORDS > 6) status_out[6] = profile_enable ? (y_t)agg_iters : (y_t)0;
    if (P_STATUS_WORDS > 7) status_out[7] = profile_enable ? (y_t)load_iters : (y_t)0;
    // Zero any remaining words (if the build overrides P_STATUS_WORDS).
    for (int i = 8; i < P_STATUS_WORDS; i++) {
#pragma HLS UNROLL
      status_out[i] = 0;
    }
  }
}
