// tb_gnnacc_sweep.cpp
// Sweep C-simulation testbench for GNNACC (used by the hls_config_sweep_*.cfg files).
//
// Ported to the current kernel interface (gnnacc.hpp): the previous version of this file was
// written for an older argument order and type set and no longer compiled.
//
// Test matrix (as before):
//   - layers {1, 2, 3, 4} x hidden dims {16, 32, 64, 128, 256}, 64 nodes / 256 random edges,
//     dense X, and the same with a sparse (CSR) first layer, ReLU between layers when L > 1;
//   - mixed widths: dense 32 -> 64 -> 32 (128 nodes, 1024 edges) and sparse-first
//     256 -> 64 -> 256 (256 nodes, 2048 edges);
//   - strides fixed at MAX_F_IN / MAX_F_OUT (maximum padding), as before.
// The reference is tb_ref.hpp (saturating quantisation, identical to the kernel; the earlier
// sweep reference wrapped the low Q bits instead). Between layers the host re-quantises with a
// power-of-two shift (GNNACC_TB_LEGACY_CLAMP=1: bare clamp).

#include "gnnacc.hpp"
#include "tb_ref.hpp"

#include <cstdio>
#include <cstdlib>
#include <random>
#include <string>
#include <vector>

using namespace tbref;

struct TestCase {
  int num_nodes;
  int num_edges;
  bool x_sparse_first_layer;
  bool relu_between_layers;
  std::vector<int> dims;  // num_layers + 1 widths
};

// E random directed edges dst <- src with values in [1, max(1, QMAX)], grouped by dst.
static Csr make_random_graph(int n, int e, std::mt19937 &rng) {
  std::vector<std::vector<std::pair<int, int>>> rows((size_t)n);
  std::uniform_int_distribution<int> node(0, n - 1), val(1, std::max(1, qmax()));
  for (int k = 0; k < e; ++k) {
    const int src = node(rng), dst = node(rng);
    rows[(size_t)dst].push_back({src, val(rng)});
  }
  Csr g;
  g.n = n;
  g.row_ptr.assign((size_t)n + 1, 0);
  for (int r = 0; r < n; ++r) {
    g.row_ptr[(size_t)r] = (idx_t)g.col_idx.size();
    for (auto &p : rows[(size_t)r]) { g.col_idx.push_back((idx_t)p.first); g.val.push_back((io_t)p.second); }
  }
  g.row_ptr[(size_t)n] = (idx_t)g.col_idx.size();
  return g;
}

// ~12.5% density CSR features with non-zero values in [QMIN, QMAX].
static Csr make_random_x_csr(int n, int f_in, std::mt19937 &rng) {
  const int per_row = std::max(1, f_in / 8);
  std::vector<int> idx((size_t)f_in);
  for (int i = 0; i < f_in; ++i) idx[(size_t)i] = i;
  std::uniform_int_distribution<int> val(qmin(), qmax());
  Csr x;
  x.n = n;
  x.row_ptr.assign((size_t)n + 1, 0);
  for (int r = 0; r < n; ++r) {
    x.row_ptr[(size_t)r] = (idx_t)x.col_idx.size();
    std::shuffle(idx.begin(), idx.end(), rng);
    std::vector<int> chosen(idx.begin(), idx.begin() + std::min(per_row, f_in));
    std::sort(chosen.begin(), chosen.end());
    for (int c : chosen) {
      int v = val(rng);
      if (v == 0) v = 1;
      x.col_idx.push_back((idx_t)c);
      x.val.push_back((io_t)v);
    }
  }
  x.row_ptr[(size_t)n] = (idx_t)x.col_idx.size();
  return x;
}

static bool run_case(const TestCase &tc, const std::string &name, unsigned seed, bool legacy) {
  const int x_stride = MAX_F_IN, w_stride = MAX_F_IN, out_stride = MAX_F_OUT;
  std::mt19937 rng(seed);
  Csr A = make_random_graph(tc.num_nodes, tc.num_edges, rng);

  std::vector<io_t> X_dense((size_t)tc.num_nodes * x_stride, (io_t)0);
  Csr Xs;
  if (tc.x_sparse_first_layer) {
    Xs = make_random_x_csr(tc.num_nodes, tc.dims[0], rng);
  } else {
    X_dense = random_dense(tc.num_nodes, tc.dims[0], x_stride, qmin(), qmax(), rng);
  }
  std::vector<y_t> out((size_t)tc.num_nodes * out_stride, (y_t)0);

  std::printf("\n=== Test: %s | Q_BITS=%d | nodes=%d edges=%d | layers=%zu | x0_format=%s | relu=%s ===\n",
              name.c_str(), GNNACC_Q_BITS, tc.num_nodes, A.nnz(), tc.dims.size() - 1,
              tc.x_sparse_first_layer ? "sparse" : "dense", tc.relu_between_layers ? "on" : "off");

  clear(tc.x_sparse_first_layer ? 1 : 0);
  for (size_t l = 0; l + 1 < tc.dims.size(); ++l) {
    const int f_in = tc.dims[l], f_out = tc.dims[l + 1];
    const bool sparse = tc.x_sparse_first_layer && l == 0;
    std::mt19937 rngW(seed ^ (0x9E3779B9u * (unsigned)(l + 1)));
    std::vector<io_t> W = random_dense(f_out, f_in, w_stride, qmin(), qmax(), rngW);

    std::fill(out.begin(), out.end(), (y_t)0);
    Call c;
    c.load_w = 1;
    c.load_adj = (l == 0);
    c.set_graph(A);
    c.f_in = f_in;
    c.f_out = f_out;
    c.x_stride = x_stride;
    c.w_stride = w_stride;
    c.out_stride = out_stride;
    c.W = W.data();
    c.out = out.data();
    if (sparse) {
      c.set_sparse_x(Xs);
    } else {
      c.x_dense = X_dense.data();
    }
    auto st = c.run();
    if (st[0] != ST_SUCCESS) {
      std::printf("FAIL(%s): gnnacc returned %s at layer %zu\n", name.c_str(), gnnacc_status_to_str(st[0]), l);
      return false;
    }
    auto H = sparse ? ref_project_sparse(Xs, W, w_stride, f_in, f_out)
                    : ref_project_dense(X_dense, x_stride, W, w_stride, tc.num_nodes, f_in, f_out);
    auto ref = ref_aggregate(A, H, f_out, out_stride);
    char what[96];
    std::snprintf(what, sizeof what, "%s:L%zu(%d->%d)", name.c_str(), l, f_in, f_out);
    if (!same(ref, out, tc.num_nodes, f_out, out_stride, what)) {
      std::printf("FAIL(%s)\n", what);
      return false;
    }
    std::printf("PASS(%s)\n", what);

    if (l + 2 < tc.dims.size()) {
      if (!legacy) {
        requant_shift(out, tc.num_nodes, f_out, out_stride, X_dense, x_stride, tc.relu_between_layers);
      } else {
        X_dense.assign((size_t)tc.num_nodes * x_stride, (io_t)0);
        for (int i = 0; i < tc.num_nodes; ++i)
          for (int o = 0; o < f_out; ++o) {
            int v = (int32_t)out[(size_t)i * out_stride + o];
            if (tc.relu_between_layers && v < 0) v = 0;
            X_dense[(size_t)i * x_stride + o] = (io_t)clamp_q(v);
          }
      }
    }
  }
  return true;
}

int main() {
  const bool legacy = (std::getenv("GNNACC_TB_LEGACY_CLAMP") != nullptr);
  std::printf("GNNACC robust sweep testbench\n");
  std::printf("  GNNACC_Q_BITS=%d\n", (int)GNNACC_Q_BITS);
  std::printf("  MAX_NODES=%d MAX_EDGES=%d MAX_F_IN=%d MAX_F_OUT=%d\n", (int)MAX_NODES, (int)MAX_EDGES,
              (int)MAX_F_IN, (int)MAX_F_OUT);
  std::printf("  GNNACC_ENABLE_SPARSE_X=%d  requant=%s\n", GNNACC_ENABLE_SPARSE_X,
              legacy ? "clamp (legacy)" : "power-of-two shift");

  int total = 0, failed = 0;
  const int hs[] = {16, 32, 64, 128, 256};
  for (int L = 1; L <= 4; ++L) {
    for (int h : hs) {
      if (h > MAX_F_IN || h > MAX_F_OUT) continue;
      TestCase tc{64, 256, false, L > 1, std::vector<int>((size_t)L + 1, h)};
      ++total;
      if (!run_case(tc, "dense_L" + std::to_string(L) + "_H" + std::to_string(h), 1000u + (unsigned)(L * 31 + h), legacy)) ++failed;
#if GNNACC_ENABLE_SPARSE_X
      tc.x_sparse_first_layer = true;
      ++total;
      if (!run_case(tc, "sparse1st_L" + std::to_string(L) + "_H" + std::to_string(h), 2000u + (unsigned)(L * 31 + h), legacy)) ++failed;
#endif
    }
  }
  {
    TestCase tc{128, 1024, false, true, {32, 64, 32}};
    ++total;
    if (!run_case(tc, "dense_mixed_32_64_32", 3001u, legacy)) ++failed;
  }
#if GNNACC_ENABLE_SPARSE_X
  if (MAX_F_IN >= 256 && MAX_F_OUT >= 256) {
    TestCase tc{256, 2048, true, true, {256, 64, 256}};
    ++total;
    if (!run_case(tc, "sparse1st_mixed_256_64_256", 3002u, legacy)) ++failed;
  }
#endif

  if (failed) {
    std::printf("\nFAIL (robust sweep) %d/%d tests failed\n", failed, total);
    return 1;
  }
  std::printf("\nPASS (robust sweep) %d/%d tests passed\n", total, total);
  return 0;
}
