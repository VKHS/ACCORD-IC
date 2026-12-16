// tb_gnnacc.cpp
// Single-layer C-simulation testbench for the GNNACC forward-pass accelerator.
//
// What this testbench does:
//   [1] Status/error paths: missing caches, load-only calls, malformed adjacency CSR (four
//       variants; the cache is invalidated), cache-shape mismatches, argument/stride/bounds
//       errors, abort, null pointers, malformed sparse-X CSR.
//   [2] Build identification and profile counters (status words 1 and 4..7).
//   [3] Functional sweep against the reference model (tb_ref.hpp), dense and sparse X:
//       f in {16, 32, 64, 128, 256} plus partial last tiles and padded strides.
//   [4] Dense vs sparse X on the same matrix: identical for Q > 1, different by design for
//       Q = 1 (bipolar quantisation turns stored zeros into +1).
//   [5] 32-bit output saturation (Q = 8) and cache reuse across calls.
//   [6] Optional Cora-sized case (GNNACC_TB_CORA=1; needs a Cora-sized build).
//
// Every check holds with GNNACC_ENABLE_VALIDATION=0 as well (the C-synthesis default), so the
// same testbench is valid for C/RTL co-simulation.
//
// Notes:
//   - Quantisation bitwidth is compile-time via -DGNNACC_Q_BITS={1|2|4|8}.
//   - All options default in gnnacc.hpp; the testbench sees the same configuration as the kernel.

#include "gnnacc.hpp"
#include "tb_ref.hpp"

#include <cstdio>
#include <cstdlib>
#include <random>
#include <string>
#include <vector>

using namespace tbref;

static int g_fail = 0;
#define CHECK(cond, ...)                                    \
  do {                                                      \
    if (!(cond)) {                                          \
      std::fprintf(stderr, "  [FAIL] %s:%d: ", __FILE__, __LINE__); \
      std::fprintf(stderr, __VA_ARGS__);                    \
      std::fprintf(stderr, "\n");                           \
      ++g_fail;                                             \
    }                                                       \
  } while (0)

static const char *nm(int code) { return gnnacc_status_to_str(code); }

// A small valid problem shared by the status tests.
struct Small {
  int n = 8, f_in = 16, f_out = 16;
  Csr A;
  std::vector<io_t> X, W;
  std::vector<y_t> out;
  Small() {
    std::mt19937 rng(7);
    A = random_graph(n, 1, 3, true, 1, 3, rng);
    X = random_dense(n, f_in, f_in, -3, 3, rng);
    W = random_dense(f_out, f_in, f_in, -3, 3, rng);
    out.assign((size_t)n * f_out, 0);
  }
  Call call(int load_w, int load_adj) const {
    Call c;
    c.load_w = load_w;
    c.load_adj = load_adj;
    c.set_graph(A);
    c.f_in = f_in;
    c.f_out = f_out;
    c.x_stride = f_in;
    c.w_stride = f_in;
    c.out_stride = f_out;
    c.x_dense = X.data();
    c.W = W.data();
    c.out = const_cast<y_t *>(out.data());
    return c;
  }
};

static void test_status_paths() {
  std::printf("[1] Status/error-path tests...\n");
  Small s;

  // 1) Nothing loaded => missing W (W check has priority).
  clear();
  auto st = s.call(0, 0).run();
  CHECK(st[0] == ST_ERR_W_NOT_LOADED, "nothing loaded: got %s", nm(st[0]));
  CHECK(has_flag(st, SF_MISSING_W), "nothing loaded: SF_MISSING_W not set");

  // 2) Load W only => load-only call: success, compute skipped, adjacency missing.
  clear();
  st = s.call(1, 0).run();
  CHECK(st[0] == ST_SUCCESS && has_flag(st, SF_LOADED_W) && has_flag(st, SF_COMPUTE_SKIPPED) &&
            has_flag(st, SF_MISSING_ADJ) && !has_flag(st, SF_COMPUTED),
        "load-W-only: st=%s flags=0x%x", nm(st[0]), flags_of(st));

  // 3) Load adjacency only => success, compute skipped, W missing; then W only completes it.
  clear();
  st = s.call(0, 1).run();
  CHECK(st[0] == ST_SUCCESS && has_flag(st, SF_LOADED_ADJ) && has_flag(st, SF_COMPUTE_SKIPPED) &&
            has_flag(st, SF_MISSING_W) && !has_flag(st, SF_COMPUTED),
        "load-A-only: st=%s flags=0x%x", nm(st[0]), flags_of(st));
  st = s.call(1, 0).run();
  CHECK(st[0] == ST_SUCCESS && has_flag(st, SF_COMPUTED), "load W after A: st=%s", nm(st[0]));

  // 4) Malformed adjacency CSR on load => ST_ERR_CSR_A_INVALID and the cache is invalid
  //    afterwards (a compute call without reload reports the adjacency as not loaded).
  struct Variant { const char *what; int kind; };
  const Variant variants[] = {{"row_ptr[0] != 0", 0}, {"row_ptr[N] != E", 1},
                              {"decreasing row_ptr", 2}, {"col_idx >= N", 3}, {"col_idx < 0", 4}};
  for (const auto &v : variants) {
    clear();
    st = s.call(1, 1).run();  // a valid graph is cached first
    CHECK(st[0] == ST_SUCCESS, "pre-load before '%s': %s", v.what, nm(st[0]));
    Csr bad = s.A;
    switch (v.kind) {
      case 0: bad.row_ptr[0] = 1; break;
      case 1: bad.row_ptr[(size_t)bad.n] = bad.nnz() - 1; break;
      case 2: bad.row_ptr[2] = bad.row_ptr[1] - 1; break;
      case 3: bad.col_idx[0] = bad.n; break;
      case 4: bad.col_idx[1] = -1; break;
    }
    Call c = s.call(0, 1);
    c.set_graph(bad);
    st = c.run();
    CHECK(st[0] == ST_ERR_CSR_A_INVALID, "malformed A (%s): got %s", v.what, nm(st[0]));
    CHECK(!has_flag(st, SF_LOADED_ADJ), "malformed A (%s): SF_LOADED_ADJ set", v.what);
    st = s.call(0, 0).run();
    CHECK(st[0] == ST_ERR_ADJ_NOT_LOADED,
          "after malformed A (%s) the old cache must be gone: got %s", v.what, nm(st[0]));
  }

  // 5) Load both => success + computed.
  clear();
  st = s.call(1, 1).run();
  CHECK(st[0] == ST_SUCCESS && has_flag(st, SF_COMPUTED), "load both: %s", nm(st[0]));

  // 6) W shape mismatch: cached f_out=16, call with f_out=8 without reload.
  {
    Call c = s.call(0, 0);
    c.f_out = 8;
    c.out_stride = 8;
    st = c.run();
    CHECK(st[0] == ST_ERR_W_SHAPE_MISMATCH, "W shape mismatch: %s", nm(st[0]));
  }
  // 7) Adjacency shape mismatch: same W, different num_nodes without reload.
  {
    Call c = s.call(0, 0);
    c.num_nodes = s.n - 1;
    st = c.run();
    CHECK(st[0] == ST_ERR_ADJ_SHAPE_MISMATCH, "A shape mismatch: %s", nm(st[0]));
  }

  // 8) Argument checks.
  {
    Call c = s.call(1, 1);
    c.num_nodes = -1;
    CHECK(c.run()[0] == ST_ERR_INVALID_ARGS, "negative num_nodes");
    c = s.call(1, 1);
    c.num_nodes = MAX_NODES + 1;
    CHECK(c.run()[0] == ST_ERR_OUT_OF_BOUNDS, "num_nodes > MAX_NODES");
    c = s.call(1, 1);
    c.f_out = MAX_F_OUT + 1;
    CHECK(c.run()[0] == ST_ERR_OUT_OF_BOUNDS, "f_out > MAX_F_OUT");
    c = s.call(1, 1);
    c.x_stride = s.f_in - 1;
    CHECK(c.run()[0] == ST_ERR_STRIDE, "x_stride < f_in");
    c = s.call(1, 1);
    c.out_stride = MAX_F_OUT + 16;
    CHECK(c.run()[0] == ST_ERR_STRIDE_TOO_LARGE, "out_stride > MAX_F_OUT");
    c = s.call(1, 1);
    c.x_format = 2;
    CHECK(c.run()[0] == ST_ERR_INVALID_ARGS, "x_format=2");
  }

  // 9) Abort at entry.
  {
    Call c = s.call(1, 1);
    c.abort_flag = 1;
    st = c.run();
    CHECK(st[0] == ST_ERR_ABORTED && has_flag(st, SF_ABORTED), "abort: %s", nm(st[0]));
  }

  // 10) Null pointers: out; x_dense for dense X; W only matters when loading it; a null
  //     status pointer is never written through.
  {
    Call c = s.call(1, 1);
    c.out = nullptr;
    CHECK(c.run()[0] == ST_ERR_NULLPTR, "out == NULL");
    c = s.call(1, 1);
    c.x_dense = nullptr;
    CHECK(c.run()[0] == ST_ERR_NULLPTR, "dense X with x_dense == NULL");
    c = s.call(1, 1);
    c.W = nullptr;
    CHECK(c.run()[0] == ST_ERR_NULLPTR, "load_w with W == NULL");
    clear();
    CHECK(s.call(1, 1).run()[0] == ST_SUCCESS, "reload");
    c = s.call(0, 0);
    c.W = nullptr;
    c.row_ptr = nullptr;
    c.col_idx = nullptr;
    c.adj_val = nullptr;
    CHECK(c.run()[0] == ST_SUCCESS, "compute-only call with null W/A pointers (caches used)");
    // A NULL status pointer: the call is rejected before any compute and nothing is stored
    // (neither status words nor outputs).
    std::fill(s.out.begin(), s.out.end(), (y_t)0x13579BDF);
    std::vector<y_t> before = s.out;
    c = s.call(0, 0);
    c.run(/*with_status=*/false);
    CHECK(s.out == before, "a call with status_out == NULL must not write the output");
  }

  // 11) Malformed sparse X (checked while computing; output still written).
#if GNNACC_ENABLE_SPARSE_X
  {
    clear(1);
    CHECK(s.call(1, 1).run()[0] == ST_SUCCESS, "load for sparse-X checks");
    Csr X = dense_to_csr(s.X, s.n, s.f_in, s.f_in);
    for (int kind = 0; kind < 3; ++kind) {
      Csr bad = X;
      const char *what = "";
      if (kind == 0) { bad.row_ptr[0] = 1; what = "x_row_ptr[0] != 0"; }
      if (kind == 1) { bad.col_idx[0] = s.f_in; what = "x_col_idx >= f_in"; }
      if (kind == 2) { std::swap(bad.row_ptr[1], bad.row_ptr[2]); what = "decreasing x_row_ptr"; }
      if (kind == 2 && bad.row_ptr[1] == bad.row_ptr[2]) continue;
      Call c = s.call(0, 0);
      c.set_sparse_x(bad);
      c.x_dense = nullptr;  // allowed for sparse X
      st = c.run();
      CHECK(st[0] == ST_ERR_CSR_X_INVALID && has_flag(st, SF_COMPUTED), "malformed X (%s): %s",
            what, nm(st[0]));
    }
    Call c = s.call(0, 0);
    c.set_sparse_x(X);
    c.x_dense = nullptr;
    st = c.run();
    CHECK(st[0] == ST_SUCCESS, "sparse X with x_dense == NULL: %s", nm(st[0]));
  }
#endif
  std::printf("  done\n");
}

static void test_identification_and_profile() {
  std::printf("[2] Build identification and profile counters...\n");
  Small s;
  clear();
  Call c = s.call(1, 1);
  c.profile_enable = 1;
  auto st = c.run();
  CHECK(st[0] == ST_SUCCESS, "profile call: %s", nm(st[0]));
  CHECK(qbits_of(st) == GNNACC_Q_BITS, "Q bits in flags: %d", qbits_of(st));
  CHECK(revision_of(st) == GNNACC_IP_REVISION, "revision in flags: %d", revision_of(st));
  CHECK(has_flag(st, SF_PROFILE), "SF_PROFILE not set");
  CHECK(st[2] == s.n && st[3] == s.A.nnz(), "echo words: %d %d", st[2], st[3]);
  const int tiles = (s.f_out + TILE_FOUT - 1) / TILE_FOUT;
  CHECK(st[4] == tiles, "tiles %d", st[4]);
  CHECK(st[5] == tiles * s.n * s.f_in, "dense projection iterations %d", st[5]);
  CHECK(st[6] == tiles * s.A.nnz(), "aggregation iterations %d", st[6]);
  CHECK(st[7] == s.f_out * s.f_in + s.n + 1 + s.A.nnz(), "load iterations %d", st[7]);

  c = s.call(0, 0);  // compute only: no loader iterations
  c.profile_enable = 1;
  st = c.run();
  CHECK(st[7] == 0 && st[5] == tiles * s.n * s.f_in, "compute-only counters %d %d", st[7], st[5]);
  c.profile_enable = 0;
  st = c.run();
  CHECK(!has_flag(st, SF_PROFILE) && st[4] == 0 && st[5] == 0 && st[6] == 0 && st[7] == 0,
        "profile words must be 0 with profile_enable=0");
  // Clear-state calls identify the build too (the host reads this right after loading).
  Call cl;
  cl.clear_state = 1;
  std::vector<y_t> o(1);
  cl.out = o.data();
  st = cl.run();
  CHECK(has_flag(st, SF_CLEARED) && qbits_of(st) == GNNACC_Q_BITS, "clear-state identification");
#if GNNACC_ENABLE_SPARSE_X
  clear(1);
  Csr X = dense_to_csr(s.X, s.n, s.f_in, s.f_in);
  c = s.call(1, 1);
  c.set_sparse_x(X);
  c.profile_enable = 1;
  st = c.run();
  CHECK(st[0] == ST_SUCCESS && st[5] == tiles * X.nnz(), "sparse projection iterations %d", st[5]);
#endif
  std::printf("  done\n");
}

// One functional case. Returns true if the kernel matches the reference.
static bool run_case(bool sparse_x, int n, int f_in, int f_out, int x_stride, int w_stride,
                     int out_stride, int deg, unsigned seed, bool verbose = true) {
  std::mt19937 rng(seed);
  const int lo = -128, hi = 127;  // full int8 containers: exercises the Q saturation
  Csr A = random_graph(n, std::max(1, deg - 2), deg + 2, true, lo, hi, rng);
  std::vector<io_t> X = random_dense(n, f_in, x_stride, lo, hi, rng, sparse_x ? 0.9 : 0.0, 99);
  std::vector<io_t> W = random_dense(f_out, f_in, w_stride, lo, hi, rng, 0.0, 99);
  Csr Xs = dense_to_csr(X, n, f_in, x_stride);
  std::vector<int32_t> H = sparse_x ? ref_project_sparse(Xs, W, w_stride, f_in, f_out)
                                    : ref_project_dense(X, x_stride, W, w_stride, n, f_in, f_out);
  const int32_t pad = 0x5A5A5A5A;
  std::vector<int32_t> ref = ref_aggregate(A, H, f_out, out_stride, pad);
  std::vector<y_t> out((size_t)n * out_stride, (y_t)pad);

  clear(sparse_x ? 1 : 0);
  Call c;
  c.load_w = 1;
  c.load_adj = 1;
  c.debug_level = 2;
  c.set_graph(A);
  c.f_in = f_in;
  c.f_out = f_out;
  c.x_stride = x_stride;
  c.w_stride = w_stride;
  c.out_stride = out_stride;
  c.W = W.data();
  c.out = out.data();
  if (sparse_x) {
    c.set_sparse_x(Xs);
  } else {
    c.x_dense = X.data();
  }
  auto st = c.run();
  bool ok = (st[0] == ST_SUCCESS);
  if (!ok) std::fprintf(stderr, "  [FAIL] status %s\n", nm(st[0]));
  char what[160];
  std::snprintf(what, sizeof what, "%s N=%d E=%d f_in=%d f_out=%d strides=%d/%d/%d",
                sparse_x ? "sparse" : "dense", n, A.nnz(), f_in, f_out, x_stride, w_stride, out_stride);
  ok = ok && same(ref, out, n, out_stride, out_stride, what);  // padding columns included
  if (verbose) std::printf("  case(%s) : %s\n", what, ok ? "OK" : "FAIL");
  if (!ok) ++g_fail;
  return ok;
}

static void test_functional() {
  std::printf("[3] Functional sweep...\n");
  const int feats[] = {16, 32, 64, 128, 256};
  for (int f : feats) {
    if (f > MAX_F_IN || f > MAX_F_OUT) continue;
    const int st = roundup(f, 16);
    run_case(false, 64, f, f, st, st, st, 6, 1000u + (unsigned)f);
#if GNNACC_ENABLE_SPARSE_X
    run_case(true, 64, f, f, st, st, st, 6, 2000u + (unsigned)f);
#endif
  }
  // Partial last tiles (f_out not a multiple of TILE_FOUT), odd f_in, padded strides.
  struct Shape { int n, f_in, f_out, xs, ws, os; };
  const Shape shapes[] = {{1, 1, 1, 1, 1, 1},       {5, 7, 17, 7, 9, 17},
                          {40, 33, 20, 40, 33, 24}, {64, 100, 40, 128, 100, 48},
                          {30, 255, 255, 256, 256, 256}};
  for (const auto &s : shapes) {
    if (s.f_in > MAX_F_IN || s.f_out > MAX_F_OUT || s.xs > MAX_F_IN || s.os > MAX_F_OUT) continue;
    run_case(false, s.n, s.f_in, s.f_out, s.xs, s.ws, s.os, 4, 3000u + (unsigned)(s.f_in * 7 + s.f_out));
#if GNNACC_ENABLE_SPARSE_X
    run_case(true, s.n, s.f_in, s.f_out, s.xs, s.ws, s.os, 4, 4000u + (unsigned)(s.f_in * 7 + s.f_out));
#endif
  }
}

static void test_dense_vs_sparse() {
#if GNNACC_ENABLE_SPARSE_X
  std::printf("[4] Dense vs sparse X on the same matrix...\n");
  std::mt19937 rng(11);
  const int n = 32, f_in = 24, f_out = 20;
  Csr A = random_graph(n, 2, 5, true, 1, 3, rng);
  std::vector<io_t> X = random_dense(n, f_in, f_in, -5, 5, rng, 0.5);
  std::vector<io_t> W = random_dense(f_out, f_in, f_in, -5, 5, rng);
  Csr Xs = dense_to_csr(X, n, f_in, f_in);
  std::vector<y_t> yd((size_t)n * f_out), ys((size_t)n * f_out);

  clear();
  Call c;
  c.load_w = 1;
  c.load_adj = 1;
  c.set_graph(A);
  c.f_in = f_in;
  c.f_out = f_out;
  c.x_stride = f_in;
  c.w_stride = f_in;
  c.out_stride = f_out;
  c.W = W.data();
  c.x_dense = X.data();
  c.out = yd.data();
  CHECK(c.run()[0] == ST_SUCCESS, "dense call");
  Call cs = c;
  cs.load_w = 0;
  cs.load_adj = 0;
  cs.set_sparse_x(Xs);
  cs.x_dense = nullptr;
  cs.out = ys.data();
  CHECK(cs.run()[0] == ST_SUCCESS, "sparse call");
  int differ = 0;
  for (size_t i = 0; i < yd.size(); ++i) differ += ((int)yd[i] != (int)ys[i]);
  if (GNNACC_Q_BITS > 1) {
    CHECK(differ == 0, "Q>1: dense and sparse X must agree, %d outputs differ", differ);
  } else {
    // Q=1: dense X turns each stored zero into +1, sparse X has no stored zeros.
    CHECK(differ > 0, "Q=1: dense and sparse X are expected to differ when X has zeros");
    auto rd = ref_aggregate(A, ref_project_dense(X, f_in, W, f_in, n, f_in, f_out), f_out, f_out);
    auto rs = ref_aggregate(A, ref_project_sparse(Xs, W, f_in, f_in, f_out), f_out, f_out);
    CHECK(same(rd, yd, n, f_out, f_out, "Q1 dense"), "Q=1 dense vs reference");
    CHECK(same(rs, ys, n, f_out, f_out, "Q1 sparse"), "Q=1 sparse vs reference");
  }
  std::printf("  %d of %zu outputs differ between the two X formats (%s)\n", differ, yd.size(),
              GNNACC_Q_BITS > 1 ? "expected 0" : "expected > 0 at Q=1");
#endif
}

static void test_saturation_and_reuse() {
  std::printf("[5] Output saturation and cache reuse...\n");
  // Saturation is reachable only with large operands (Q=8): 127*127*f_in per projection
  // entry, times 127 per edge, times the degree, exceeds 2^31 for f_in=256 and degree 5.
  if (GNNACC_Q_BITS == 8 && MAX_F_IN >= 256) {
    const int n = 6, f_in = 256, f_out = 16;
    Csr A;
    A.n = n;
    A.row_ptr.assign(n + 1, 0);
    for (int r = 0; r < n; ++r) {
      A.row_ptr[(size_t)r] = (idx_t)A.col_idx.size();
      for (int k = 0; k < 5; ++k) {
        A.col_idx.push_back((idx_t)k);
        A.val.push_back((io_t)(r % 2 ? -127 : 127));
      }
    }
    A.row_ptr[(size_t)n] = (idx_t)A.col_idx.size();
    std::vector<io_t> X((size_t)n * f_in, (io_t)127), W((size_t)f_out * f_in, (io_t)127);
    std::vector<y_t> y((size_t)n * f_out);
    clear();
    Call c;
    c.load_w = 1;
    c.load_adj = 1;
    c.set_graph(A);
    c.f_in = f_in;
    c.f_out = f_out;
    c.x_stride = f_in;
    c.w_stride = f_in;
    c.out_stride = f_out;
    c.W = W.data();
    c.x_dense = X.data();
    c.out = y.data();
    CHECK(c.run()[0] == ST_SUCCESS, "saturation call");
    CHECK((int32_t)y[0] == 2147483647 && (int32_t)y[(size_t)f_out] == (int32_t)(-2147483647 - 1),
          "expected +2^31-1 / -2^31, got %d / %d", (int)(int32_t)y[0], (int)(int32_t)y[(size_t)f_out]);
  }
  // Cache reuse: W and A loaded once, three different X, then a new W only.
  std::mt19937 rng(21);
  const int n = 48, f_in = 40, f_out = 36;
  Csr A = random_graph(n, 1, 6, true, -128, 127, rng);
  std::vector<io_t> W = random_dense(f_out, f_in, f_in, -128, 127, rng);
  std::vector<y_t> y((size_t)n * f_out);
  clear();
  for (int rep = 0; rep < 4; ++rep) {
    if (rep == 3) W = random_dense(f_out, f_in, f_in, -128, 127, rng);
    std::vector<io_t> X = random_dense(n, f_in, f_in, -128, 127, rng);
    Call c;
    c.load_w = (rep == 0 || rep == 3);
    c.load_adj = (rep == 0);
    c.set_graph(A);
    c.f_in = f_in;
    c.f_out = f_out;
    c.x_stride = f_in;
    c.w_stride = f_in;
    c.out_stride = f_out;
    c.W = W.data();
    c.x_dense = X.data();
    c.out = y.data();
    auto st = c.run();
    CHECK(st[0] == ST_SUCCESS, "reuse call %d: %s", rep, nm(st[0]));
    auto ref = ref_aggregate(A, ref_project_dense(X, f_in, W, f_in, n, f_in, f_out), f_out, f_out);
    CHECK(same(ref, y, n, f_out, f_out, "reuse " + std::to_string(rep)), "reuse %d", rep);
  }
  std::printf("  done\n");
}

int main() {
  std::printf("GNNACC C-simulation testbench (single layer)\n");
  std::printf("  GNNACC_Q_BITS=%d (range [%d, %d])  SPARSE_X=%d  SAFE_MODE=%d  VALIDATION=%d  CSR_CHECK_ON_LOAD=%d\n",
              GNNACC_Q_BITS, qmin(), qmax(), GNNACC_ENABLE_SPARSE_X, SAFE_MODE,
              GNNACC_ENABLE_VALIDATION, GNNACC_CHECK_CSR_ON_LOAD);
  std::printf("  MAX_NODES=%d MAX_EDGES=%d MAX_F_IN=%d MAX_F_OUT=%d TILE_FOUT=%d\n", MAX_NODES,
              MAX_EDGES, MAX_F_IN, MAX_F_OUT, TILE_FOUT);

  test_status_paths();
  test_identification_and_profile();
  test_functional();
  test_dense_vs_sparse();
  test_saturation_and_reuse();

  // Optional Planetoid/Cora-sized case (N=2708, f_in=1433). Enable with GNNACC_TB_CORA=1 and a
  // build with MAX_NODES >= 2708, MAX_F_IN >= 1433 (hls_config_cora_q8.cfg).
  const char *env_cora = std::getenv("GNNACC_TB_CORA");
  if (env_cora && std::string(env_cora) == "1") {
    std::printf("[6] Planetoid/Cora-sized case (optional)\n");
#if (MAX_NODES < 2708)
    std::printf("  Skipped: MAX_NODES=%d < 2708. Rebuild with -DMAX_NODES>=2708 (hls_config_cora_q8.cfg)\n", (int)MAX_NODES);
#elif (MAX_F_IN < 1433)
    std::printf("  Skipped: MAX_F_IN=%d < 1433. Rebuild with -DMAX_F_IN=1536 (hls_config_cora_q8.cfg)\n", (int)MAX_F_IN);
#else
    run_case(true, 2708, 1433, 16, 1433, 1433, 16, 4, 3001, false);
    run_case(true, 2708, 1433, 64, 1433, 1433, 64, 4, 3002, false);
#endif
  }

  if (g_fail == 0) {
    std::printf("PASS (robust single-layer testbench)\n");
    return 0;
  }
  std::fprintf(stderr, "FAIL (robust single-layer testbench): %d check(s) failed\n", g_fail);
  return 1;
}
