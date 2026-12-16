#ifndef GNNACC_HPP
#define GNNACC_HPP
/*
 * gnnacc.hpp
 * ==========
 * Shared definitions for the GNNACC HLS kernel, its C/C++ testbenches and the host-side models.
 *
 * Every compile-time option has its default HERE, so the kernel and any file that includes this
 * header always agree on it (a testbench that relied on a default defined only in the kernel
 * source would silently test a different configuration). Override any of them with -D... on the
 * command line or in the Vitis HLS config (syn.cflags / tb.cflags), e.g.
 *   -DGNNACC_Q_BITS=4 -DMAX_NODES=4096 -DMAX_EDGES=65536 -DMAX_F_IN=1536
 *
 * Keep this header synthesizable and identical for design and testbench:
 *  - indices and control are plain 32-bit ints (idx_t = int);
 *  - quantised data live in DDR as int8 containers (io_t / w_t);
 *  - outputs and status words are 32-bit (y_t).
 */

#include <ap_int.h>
#include <cstdint>

// ------------------------------------------------------------
// Compile-time options (defaults)
// ------------------------------------------------------------

// Logical quantisation width applied to every operand (X, W and the adjacency values) before
// the multiply-accumulate. The DDR containers stay int8 for every setting.
#ifndef GNNACC_Q_BITS
#define GNNACC_Q_BITS 8
#endif
#if !((GNNACC_Q_BITS == 1) || (GNNACC_Q_BITS == 2) || (GNNACC_Q_BITS == 4) || (GNNACC_Q_BITS == 8))
#error "GNNACC_Q_BITS must be 1, 2, 4 or 8"
#endif

// Sparse (CSR) X input path. 0 removes it from the design; x_format=1 then returns
// ST_ERR_UNSUPPORTED.
#ifndef GNNACC_ENABLE_SPARSE_X
#define GNNACC_ENABLE_SPARSE_X 1
#endif

// SAFE_MODE clamps every CSR row range to [0, nnz) and skips out-of-range column indices inside
// the compute loops, so a malformed CSR can never index outside the on-chip arrays.
#ifndef SAFE_MODE
#define SAFE_MODE 1
#endif

// Separate validation passes over the CSR arrays in DDR (debug_level > 0). They add AXI reads
// and are off by default in C synthesis; in C simulation they are on.
#ifndef GNNACC_ENABLE_VALIDATION
#  ifdef __SYNTHESIS__
#    define GNNACC_ENABLE_VALIDATION 0
#  else
#    define GNNACC_ENABLE_VALIDATION 1
#  endif
#endif

// Adjacency checks fused into the cache loader (row_ptr[0] == 0, non-decreasing row_ptr,
// row_ptr[num_nodes] == num_edges, 0 <= col_idx < num_nodes). They reuse the loader's own reads,
// cost a few comparators, and are active in C simulation and in hardware alike, so status codes
// do not depend on how the kernel was built.
#ifndef GNNACC_CHECK_CSR_ON_LOAD
#define GNNACC_CHECK_CSR_ON_LOAD 1
#endif

// Limit supported channel counts (1: hard-fail sizes outside {16, 32, 64, 128, 256}).
#ifndef GNNACC_ENFORCE_CHANNEL_SET
#define GNNACC_ENFORCE_CHANNEL_SET 0
#endif

// ------------------------------------------------------------
// Capacity / tiling knobs (compile-time)
// ------------------------------------------------------------
#ifndef MAX_NODES
#define MAX_NODES 1024
#endif

#ifndef MAX_EDGES
#define MAX_EDGES 16384
#endif

#ifndef MAX_F_IN
#define MAX_F_IN 256
#endif

#ifndef MAX_F_OUT
#define MAX_F_OUT 256
#endif

// Maximum nnz for sparse-X input CSR (x_row_ptr/x_col_idx/x_val).
// Default is the dense upper bound; tighten it if you know your workload.
#ifndef MAX_X_NNZ
#define MAX_X_NNZ (MAX_NODES * MAX_F_IN)
#endif

// Output-feature tiling width (also the default lane count of both compute engines)
#ifndef TILE_FOUT
#define TILE_FOUT 16
#endif

// Node tiling width (reserved; the current projection walks nodes one at a time)
#ifndef TILE_N
#define TILE_N 16
#endif

// Words written to status_out (m_axi): see StatusWord below.
#ifndef STATUS_WORDS
#define STATUS_WORDS 8
#endif

// Revision of the status-word layout. Reported in status word 1, bits 31..24, so the host can
// tell this kernel (revision 1) from earlier builds, which leave those bits at 0.
#define GNNACC_IP_REVISION 1

// ------------------------------------------------------------
// Interface types
// ------------------------------------------------------------
typedef int idx_t;       // 32-bit signed indices (CSR row_ptr/col_idx)

// DDR "container" types for quantised data (always 8-bit in memory)
typedef ap_int<8> io_t;  // input features X and adjacency A values
typedef ap_int<8> w_t;   // weights W

// Output / status words (32-bit)
typedef ap_int<32> y_t;

// ------------------------------------------------------------
// Quantisation helpers
// ------------------------------------------------------------
// The 8-bit containers are SATURATED (not wrapped) into the Q-bit domain and then widened to
// the 32-bit accumulators:
//   Q > 1 : symmetric, Q_MAX = 2^(Q-1) - 1, Q_MIN = -Q_MAX   (8b -> [-127,127], 4b -> [-7,7],
//           2b -> [-1,1])
//   Q = 1 : bipolar {-1, +1}; a value < 0 maps to -1, every other value (0 included) to +1.
//
// Consequence of the Q = 1 rule: a stored 0 becomes +1. Dense X therefore turns every zero
// feature into +1, while sparse X only ever sees its stored (non-zero) entries; at Q = 1 the two
// X formats compute different functions. The same holds for W (an identity matrix is all +1 at
// Q = 1) and for the adjacency values.

#if (GNNACC_Q_BITS == 1)
typedef ap_int<2> q_t;   // ap_int<2> so that +1 is representable
#elif (GNNACC_Q_BITS == 2)
typedef ap_int<2> q_t;
#elif (GNNACC_Q_BITS == 4)
typedef ap_int<4> q_t;
#else
typedef ap_int<8> q_t;
#endif

typedef ap_int<32> acc_t;
typedef ap_int<64> acc64_t;

static constexpr int GNNACC_QMAX = (GNNACC_Q_BITS == 1) ? 1 : ((1 << (GNNACC_Q_BITS - 1)) - 1);
static constexpr int GNNACC_QMIN = -GNNACC_QMAX;

template <typename T>
static inline q_t clamp_to_q(T v_in) {
#pragma HLS INLINE
#if (GNNACC_Q_BITS == 1)
  return ((int)v_in < 0) ? (q_t)-1 : (q_t)+1;
#else
  int iv = (int)v_in;
  if (iv > GNNACC_QMAX) iv = GNNACC_QMAX;
  if (iv < GNNACC_QMIN) iv = GNNACC_QMIN;
  return (q_t)iv;
#endif
}

static inline acc_t q_to_acc(io_t v) {
#pragma HLS INLINE
  return (acc_t)clamp_to_q(v);
}

static inline acc_t q_to_acc_qt(q_t v) {
#pragma HLS INLINE
  return (acc_t)v;
}

// Saturate a 64-bit aggregate to the 32-bit output word.
static inline acc_t sat32(acc64_t s) {
#pragma HLS INLINE
  const acc64_t mn = (acc64_t)(-0x80000000LL);  // -2^31
  const acc64_t mx = (acc64_t)0x7fffffffLL;     // +2^31-1
  if (s > mx) return (acc_t)mx;
  if (s < mn) return (acc_t)mn;
  return (acc_t)s;
}

// ------------------------------------------------------------
// Status / error reporting
// status_out[0] returns one of these codes.
// ------------------------------------------------------------
enum StatusCode : int {
  ST_SUCCESS                = 0,

  // Generic / argument errors
  ST_ERR_INVALID_ARGS       = 1,
  ST_ERR_OUT_OF_BOUNDS      = 2,
  ST_ERR_STRIDE             = 3,
  ST_ERR_STRIDE_TOO_LARGE   = 4,
  ST_ERR_UNSUPPORTED        = 7,
  ST_ERR_NULLPTR            = 8,
  ST_ERR_ABORTED            = 11,

  // CSR validation errors
  ST_ERR_CSR_A_INVALID      = 5,
  ST_ERR_CSR_X_INVALID      = 6,

  // Cache/state errors
  ST_ERR_W_NOT_LOADED       = 9,
  ST_ERR_W_SHAPE_MISMATCH   = 10,
  ST_ERR_ADJ_NOT_LOADED     = 12,
  ST_ERR_ADJ_SHAPE_MISMATCH = 13
};

// Backwards-compatible aliases (some older TBs used different names).
#ifndef ST_OK
#define ST_OK ST_SUCCESS
#endif
#ifndef ST_MISSING_W
#define ST_MISSING_W ST_ERR_W_NOT_LOADED
#endif
#ifndef ST_MISSING_ADJ
#define ST_MISSING_ADJ ST_ERR_ADJ_NOT_LOADED
#endif
// Older name used in early experiments.
#ifndef ST_ERR_SHAPE_MISMATCH
#define ST_ERR_SHAPE_MISMATCH ST_ERR_W_SHAPE_MISMATCH
#endif
#ifndef P_STATUS_WORDS
static const int P_STATUS_WORDS = STATUS_WORDS;
#endif

// Meaning of each status word.
enum StatusWord : int {
  SW_CODE       = 0,  // StatusCode
  SW_FLAGS      = 1,  // StatusFlags | Q bits << 16 | revision << 24
  SW_NUM_NODES  = 2,  // echo of num_nodes
  SW_NUM_EDGES  = 3,  // echo of num_edges
  // Words 4..7 are written only when profile_enable = 1 (SF_PROFILE set), else 0.
  // They count loop iterations (each a pipelined II=1 step), not clock cycles.
  SW_TILES      = 4,  // output tiles processed (ceil(f_out / TILE_FOUT) when computed)
  SW_PROJ_ITERS = 5,  // projection MAC-loop iterations (dense: tiles*N*f_in; sparse: tiles*nnz)
  SW_AGG_ITERS  = 6,  // aggregation edge-loop iterations (tiles * edges visited)
  SW_LOAD_ITERS = 7   // cache-loader iterations in this call (W: f_out*f_in; A: N+1+E)
};

// Status word[1] bitfield (word[0] remains the primary status code)
enum StatusFlags : uint32_t {
  SF_NONE            = 0u,

  // State / control
  SF_CLEARED         = 1u << 0,   // clear_state=1 was processed
  SF_CLEAR_STATE     = SF_CLEARED, // alias
  SF_ABORTED         = 1u << 7,   // abort_flag=1 observed
  SF_ABORT           = SF_ABORTED, // alias

  // Load/compute bookkeeping
  SF_LOADED_W        = 1u << 1,
  SF_LOADED_ADJ      = 1u << 2,
  SF_MISSING_W       = 1u << 3,
  SF_MISSING_ADJ     = 1u << 4,
  SF_COMPUTE_SKIPPED = 1u << 5,
  SF_COMPUTED        = 1u << 6,

  // Profile words 4..7 are valid
  SF_PROFILE         = 1u << 8,
};

// Build identification carried in the upper half of status word 1.
static const int SF_QBITS_SHIFT = 16;      // bits 19..16: GNNACC_Q_BITS
static const uint32_t SF_QBITS_MASK = 0xFu;
static const int SF_REV_SHIFT = 24;        // bits 31..24: GNNACC_IP_REVISION (0 = older builds)
static const uint32_t SF_REV_MASK = 0xFFu;

#ifndef __SYNTHESIS__
static inline const char* gnnacc_status_to_str(int code) {
  switch (code) {
    case ST_SUCCESS:                return "ST_SUCCESS";
    case ST_ERR_INVALID_ARGS:       return "ST_ERR_INVALID_ARGS";
    case ST_ERR_OUT_OF_BOUNDS:      return "ST_ERR_OUT_OF_BOUNDS";
    case ST_ERR_STRIDE:             return "ST_ERR_STRIDE";
    case ST_ERR_STRIDE_TOO_LARGE:   return "ST_ERR_STRIDE_TOO_LARGE";
    case ST_ERR_CSR_A_INVALID:      return "ST_ERR_CSR_A_INVALID";
    case ST_ERR_CSR_X_INVALID:      return "ST_ERR_CSR_X_INVALID";
    case ST_ERR_UNSUPPORTED:        return "ST_ERR_UNSUPPORTED";
    case ST_ERR_NULLPTR:            return "ST_ERR_NULLPTR";
    case ST_ERR_W_NOT_LOADED:       return "ST_ERR_W_NOT_LOADED";
    case ST_ERR_W_SHAPE_MISMATCH:   return "ST_ERR_W_SHAPE_MISMATCH";
    case ST_ERR_ADJ_NOT_LOADED:     return "ST_ERR_ADJ_NOT_LOADED";
    case ST_ERR_ABORTED:            return "ST_ERR_ABORTED";
    case ST_ERR_ADJ_SHAPE_MISMATCH: return "ST_ERR_ADJ_SHAPE_MISMATCH";
    default:                        return "ST_ERR_(unknown)";
  }
}

// Backward-compatible helper used by some testbenches/logging.
static inline const char* status_code_name(int code) {
  return gnnacc_status_to_str((StatusCode)code);
}

#endif

// ------------------------------------------------------------
// Top kernel prototype
// ------------------------------------------------------------
extern "C" void gnnacc(
    int x_format,          // 0=dense X, 1=sparse X (CSR)
    int load_w,            // 1=load W into on-chip cache
    int load_adj,          // 1=load adjacency CSR into on-chip cache (checked while loading)
    int clear_state,       // 1=invalidate caches (W/Adj) and clear internal flags, nothing else
    int debug_level,       // >0: extra CSR validation passes over DDR (GNNACC_ENABLE_VALIDATION)
    int profile_enable,    // 1=write loop-iteration counters into status words 4..7
    int abort_flag,        // 1=return ST_ERR_ABORTED at entry (checked once, not mid-run)
    int num_nodes,
    int num_edges,
    int x_nnz,             // nnz for sparse X, ignored for dense X
    int f_in,
    int f_out,
    int x_stride,          // stride in elements for dense X rows
    int w_stride,          // stride in elements for W rows
    int out_stride,        // stride in elements for output rows

    // Adjacency CSR (A): num_nodes+1 / num_edges / num_edges (read only when load_adj=1)
    const idx_t *row_ptr,
    const idx_t *col_idx,
    const io_t  *adj_val,

    // Dense X (read when x_format==0): num_nodes * x_stride
    const io_t  *x_dense,

    // Sparse X CSR (read when x_format==1): num_nodes+1 / x_nnz / x_nnz
    const idx_t *x_row_ptr,
    const idx_t *x_col_idx,
    const io_t  *x_val,

    // Weight matrix (W): f_out * w_stride (read only when load_w=1)
    const w_t   *W,

    // Output: num_nodes * out_stride (columns f_out..out_stride-1 are not written)
    y_t *out,

    // Status / profile words (STATUS_WORDS)
    y_t *status_out
);

#endif // GNNACC_HPP
