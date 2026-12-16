// tb_ref.hpp
// Shared C++ reference model and helpers for the GNNACC testbenches.
//
// The reference reproduces the kernel's arithmetic exactly (it is the specification the
// testbenches compare against), independently of the kernel's own code:
//   - every operand is saturated to the Q-bit domain (Q=1: bipolar, 0 -> +1);
//   - projection accumulates in 32 bits (ap_int<32> wraps; within the MAX_* bounds it never
//     overflows), aggregation in 64 bits, the result is saturated to 32 bits;
//   - SAFE_MODE semantics: CSR row ranges are clamped to [0, nnz), out-of-range column indices
//     are skipped.
// The same rules are implemented in Python in pynq/gnnacc_ref.py.
#ifndef GNNACC_TB_REF_HPP
#define GNNACC_TB_REF_HPP

#include "gnnacc.hpp"

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <limits>
#include <random>
#include <string>
#include <vector>

namespace tbref {

inline int qmax() { return (GNNACC_Q_BITS == 1) ? 1 : ((1 << (GNNACC_Q_BITS - 1)) - 1); }
inline int qmin() { return -qmax(); }

// Saturate an int8 container value to the Q-bit domain (identical rule to clamp_to_q()).
inline int clamp_q(int v) {
  if (GNNACC_Q_BITS == 1) return (v < 0) ? -1 : +1;
  if (v > qmax()) return qmax();
  if (v < qmin()) return qmin();
  return v;
}

inline int32_t sat32(int64_t x) {
  if (x > (int64_t)std::numeric_limits<int32_t>::max()) return std::numeric_limits<int32_t>::max();
  if (x < (int64_t)std::numeric_limits<int32_t>::min()) return std::numeric_limits<int32_t>::min();
  return (int32_t)x;
}

inline int32_t wrap32(int64_t x) { return (int32_t)(uint32_t)(uint64_t)x; }

inline int roundup(int x, int m) { return (m <= 0) ? x : ((x + m - 1) / m) * m; }

inline int rand_int(std::mt19937 &rng, int lo, int hi) {
  std::uniform_int_distribution<int> d(lo, hi);
  return d(rng);
}

struct Csr {
  int n = 0;                  // rows
  std::vector<idx_t> row_ptr; // n + 1
  std::vector<idx_t> col_idx; // nnz
  std::vector<io_t> val;      // nnz
  int nnz() const { return (int)col_idx.size(); }
};

// Random adjacency: degree uniform in [deg_lo, deg_hi], optional self loop as first edge,
// values uniform in [val_lo, val_hi] (int8 container values).
inline Csr random_graph(int n, int deg_lo, int deg_hi, bool self_loop, int val_lo, int val_hi,
                        std::mt19937 &rng, int max_edges = MAX_EDGES) {
  Csr g;
  g.n = n;
  g.row_ptr.assign((size_t)n + 1, 0);
  for (int r = 0; r < n; ++r) {
    g.row_ptr[(size_t)r] = (idx_t)g.col_idx.size();
    int deg = rand_int(rng, deg_lo, deg_hi);
    for (int k = 0; k < deg && (int)g.col_idx.size() < max_edges; ++k) {
      const int c = (self_loop && k == 0) ? r : rand_int(rng, 0, n - 1);
      g.col_idx.push_back((idx_t)c);
      g.val.push_back((io_t)rand_int(rng, val_lo, val_hi));
    }
  }
  g.row_ptr[(size_t)n] = (idx_t)g.col_idx.size();
  return g;
}

// Random dense row-major matrix rows x cols with row stride `stride` (padding left at `pad`).
inline std::vector<io_t> random_dense(int rows, int cols, int stride, int lo, int hi,
                                      std::mt19937 &rng, double zero_prob = 0.0, int pad = 0) {
  std::vector<io_t> m((size_t)rows * (size_t)stride, (io_t)pad);
  std::uniform_real_distribution<double> u(0.0, 1.0);
  for (int r = 0; r < rows; ++r)
    for (int c = 0; c < cols; ++c)
      m[(size_t)r * stride + c] = (zero_prob > 0.0 && u(rng) < zero_prob) ? (io_t)0
                                                                          : (io_t)rand_int(rng, lo, hi);
  return m;
}

// CSR of the non-zero entries of a dense matrix.
inline Csr dense_to_csr(const std::vector<io_t> &m, int rows, int cols, int stride) {
  Csr x;
  x.n = rows;
  x.row_ptr.assign((size_t)rows + 1, 0);
  for (int r = 0; r < rows; ++r) {
    x.row_ptr[(size_t)r] = (idx_t)x.col_idx.size();
    for (int c = 0; c < cols; ++c) {
      const int v = (int)m[(size_t)r * stride + c];
      if (v != 0) { x.col_idx.push_back((idx_t)c); x.val.push_back((io_t)v); }
    }
  }
  x.row_ptr[(size_t)rows] = (idx_t)x.col_idx.size();
  return x;
}

// SAFE_MODE row range.
inline void safe_range(int s, int e, int max_excl, int &so, int &eo) {
  s = std::max(0, std::min(s, max_excl));
  e = std::max(0, std::min(e, max_excl));
  so = s;
  eo = std::max(e, s);
}

// H = Q(X) Q(W)^T, dense X. Returns N x f_out (row-major, stride f_out).
inline std::vector<int32_t> ref_project_dense(const std::vector<io_t> &X, int x_stride,
                                              const std::vector<io_t> &W, int w_stride,
                                              int n, int f_in, int f_out) {
  std::vector<int32_t> H((size_t)n * f_out, 0);
  for (int i = 0; i < n; ++i)
    for (int o = 0; o < f_out; ++o) {
      int64_t acc = 0;
      for (int k = 0; k < f_in; ++k)
        acc += (int64_t)clamp_q((int)X[(size_t)i * x_stride + k]) *
               (int64_t)clamp_q((int)W[(size_t)o * w_stride + k]);
      H[(size_t)i * f_out + o] = wrap32(acc);
    }
  return H;
}

// H = Q(X) Q(W)^T, CSR X (only stored entries contribute).
inline std::vector<int32_t> ref_project_sparse(const Csr &X, const std::vector<io_t> &W,
                                               int w_stride, int f_in, int f_out) {
  const int n = X.n;
  std::vector<int32_t> H((size_t)n * f_out, 0);
  for (int i = 0; i < n; ++i) {
    int s, e;
    safe_range((int)X.row_ptr[(size_t)i], (int)X.row_ptr[(size_t)i + 1], X.nnz(), s, e);
    for (int o = 0; o < f_out; ++o) {
      int64_t acc = 0;
      for (int p = s; p < e; ++p) {
        const int k = (int)X.col_idx[(size_t)p];
        if (k < 0 || k >= f_in) continue;
        acc += (int64_t)clamp_q((int)X.val[(size_t)p]) *
               (int64_t)clamp_q((int)W[(size_t)o * w_stride + k]);
      }
      H[(size_t)i * f_out + o] = wrap32(acc);
    }
  }
  return H;
}

// Y = sat32(Q(A) H). Returns N x out_stride with untouched padding = `pad_value`.
inline std::vector<int32_t> ref_aggregate(const Csr &A, const std::vector<int32_t> &H, int f_out,
                                          int out_stride, int32_t pad_value = 0) {
  const int n = A.n;
  std::vector<int32_t> Y((size_t)n * out_stride, pad_value);
  for (int i = 0; i < n; ++i) {
    int s, e;
    safe_range((int)A.row_ptr[(size_t)i], (int)A.row_ptr[(size_t)i + 1], A.nnz(), s, e);
    for (int o = 0; o < f_out; ++o) {
      int64_t acc = 0;
      for (int p = s; p < e; ++p) {
        const int j = (int)A.col_idx[(size_t)p];
        if (j < 0 || j >= n) continue;
        acc += (int64_t)clamp_q((int)A.val[(size_t)p]) * (int64_t)H[(size_t)j * f_out + o];
      }
      Y[(size_t)i * out_stride + o] = sat32(acc);
    }
  }
  return Y;
}

// One kernel call with every argument named; defaults describe a dense compute call.
struct Call {
  int x_format = 0, load_w = 0, load_adj = 0, clear_state = 0, debug_level = 0;
  int profile_enable = 0, abort_flag = 0;
  int num_nodes = 0, num_edges = 0, x_nnz = 0, f_in = 0, f_out = 0;
  int x_stride = 0, w_stride = 0, out_stride = 0;
  const idx_t *row_ptr = nullptr, *col_idx = nullptr;
  const io_t *adj_val = nullptr, *x_dense = nullptr;
  const idx_t *x_row_ptr = nullptr, *x_col_idx = nullptr;
  const io_t *x_val = nullptr;
  const w_t *W = nullptr;
  y_t *out = nullptr;

  void set_graph(const Csr &A) {
    num_nodes = A.n;
    num_edges = A.nnz();
    row_ptr = A.row_ptr.data();
    col_idx = A.col_idx.empty() ? dummy_idx() : A.col_idx.data();
    adj_val = A.val.empty() ? dummy_io() : A.val.data();
  }
  void set_sparse_x(const Csr &X) {
    x_format = 1;
    x_nnz = X.nnz();
    x_row_ptr = X.row_ptr.data();
    x_col_idx = X.col_idx.empty() ? dummy_idx() : X.col_idx.data();
    x_val = X.val.empty() ? dummy_io() : X.val.data();
  }

  // Runs the kernel; returns the status words (STATUS_WORDS of them).
  std::vector<int32_t> run(bool with_status = true) const {
    std::vector<y_t> st((size_t)STATUS_WORDS, (y_t)-12345);
    gnnacc(x_format, load_w, load_adj, clear_state, debug_level, profile_enable, abort_flag,
           num_nodes, num_edges, x_nnz, f_in, f_out, x_stride, w_stride, out_stride, row_ptr,
           col_idx, adj_val, x_dense, x_row_ptr, x_col_idx, x_val, W, out,
           with_status ? st.data() : nullptr);
    std::vector<int32_t> r;
    for (auto &v : st) r.push_back((int32_t)v);
    return r;
  }

  static const idx_t *dummy_idx() { static idx_t d[1] = {0}; return d; }
  static const io_t *dummy_io() { static io_t d[1] = {0}; return d; }
};

inline uint32_t flags_of(const std::vector<int32_t> &st) { return (uint32_t)st[1]; }
inline bool has_flag(const std::vector<int32_t> &st, uint32_t f) { return (flags_of(st) & f) != 0; }
inline int qbits_of(const std::vector<int32_t> &st) {
  return (int)((flags_of(st) >> SF_QBITS_SHIFT) & SF_QBITS_MASK);
}
inline int revision_of(const std::vector<int32_t> &st) {
  return (int)((flags_of(st) >> SF_REV_SHIFT) & SF_REV_MASK);
}

inline void clear(int x_format = 0) {
  Call c;
  c.x_format = x_format;
  c.clear_state = 1;
  static y_t out_dummy[1];
  c.out = out_dummy;
  c.run();
}

// Compare N x f_out values of `got` (stride out_stride) against `ref` (same stride).
inline bool same(const std::vector<int32_t> &ref, const std::vector<y_t> &got, int n, int f_out,
                 int out_stride, const std::string &what, int max_print = 6) {
  int bad = 0;
  for (int i = 0; i < n; ++i)
    for (int o = 0; o < f_out; ++o) {
      const size_t idx = (size_t)i * out_stride + o;
      if ((int32_t)got[idx] != ref[idx]) {
        if (bad < max_print)
          std::fprintf(stderr, "  MISMATCH %s node=%d out=%d ref=%d got=%d\n", what.c_str(), i, o,
                       ref[idx], (int)(int32_t)got[idx]);
        ++bad;
      }
    }
  if (bad) std::fprintf(stderr, "  %s: %d mismatches\n", what.c_str(), bad);
  return bad == 0;
}

// Power-of-two re-quantisation of a layer output into the next layer's int8 input: the
// smallest right shift that brings max|Y| into [-QMAX, QMAX], with round-half-away and an
// optional ReLU. Returns the shift used; *saturated counts values that still hit +-QMAX after
// shifting (with shift >= 1 this is only the largest values).
inline int requant_shift(const std::vector<y_t> &Y, int n, int f_out, int y_stride,
                         std::vector<io_t> &X, int x_stride, bool relu, long *saturated = nullptr) {
  int64_t m = 0;
  for (int i = 0; i < n; ++i)
    for (int o = 0; o < f_out; ++o) {
      int64_t v = (int32_t)Y[(size_t)i * y_stride + o];
      if (relu && v < 0) v = 0;
      m = std::max<int64_t>(m, v < 0 ? -v : v);
    }
  int sh = 0;
  while (sh < 31 && (m >> sh) > qmax()) ++sh;
  X.assign((size_t)n * x_stride, (io_t)0);
  long sat = 0;
  for (int i = 0; i < n; ++i)
    for (int o = 0; o < f_out; ++o) {
      int64_t v = (int32_t)Y[(size_t)i * y_stride + o];
      if (relu && v < 0) v = 0;
      int64_t q = (sh == 0) ? v : ((v >= 0) ? ((v + (1LL << (sh - 1))) >> sh)
                                            : -(((-v) + (1LL << (sh - 1))) >> sh));
      if (q > qmax()) q = qmax();
      if (q < qmin()) q = qmin();
      if (GNNACC_Q_BITS > 1 && (q == qmax() || q == qmin())) ++sat;
      X[(size_t)i * x_stride + o] = (io_t)(int)q;
    }
  if (saturated) *saturated += sat;
  return sh;
}

}  // namespace tbref

#endif  // GNNACC_TB_REF_HPP
