// tb_gnnacc_3layer.cpp
// Multi-layer C-simulation testbench for GNNACC.
//
// Despite the filename (kept so the existing hls_config_3layer_*.cfg files keep working), this
// testbench runs 1-, 2-, 3- and 4-layer forward passes.
//
// Coverage:
//   - Layers: 1..4; hidden dims 16, 32, 64, 128, 256 (and one non-multiple-of-16 chain)
//   - Adjacency loaded once and kept in the on-chip cache across layers; W reloaded per layer
//   - Each layer's int32 output is re-quantised on the "host" into the next layer's int8
//     input with the smallest power-of-two right shift that brings it into [-QMAX, QMAX]
//     (optionally after a ReLU), so every layer sees a spread of values rather than a column
//     of saturated ones. GNNACC_TB_LEGACY_CLAMP=1 restores the earlier bare clamp.
//   - Bitwidth: compile-time via -DGNNACC_Q_BITS (1, 2, 4, 8)
//
// Environment: GNNACC_TB_STRESS=1 (Cora-sized node count, needs MAX_NODES >= 2708),
//              GNNACC_TB_RELU=1 (ReLU between layers), GNNACC_TB_LEGACY_CLAMP=1.

#include "gnnacc.hpp"
#include "tb_ref.hpp"

#include <cstdio>
#include <cstdlib>
#include <random>
#include <string>
#include <vector>

using namespace tbref;

static bool g_legacy_clamp = false;
static long g_inputs = 0, g_saturated = 0;

// Host-side re-quantisation of a layer output into the next layer's input.
static void next_input(const std::vector<y_t> &Y, int n, int f, int y_stride, std::vector<io_t> &X,
                       int x_stride, bool relu) {
  if (!g_legacy_clamp) {
    requant_shift(Y, n, f, y_stride, X, x_stride, relu, &g_saturated);
  } else {
    X.assign((size_t)n * x_stride, (io_t)0);
    for (int i = 0; i < n; ++i)
      for (int o = 0; o < f; ++o) {
        int v = (int32_t)Y[(size_t)i * y_stride + o];
        if (relu && v < 0) v = 0;
        const int q = clamp_q(v);
        if (GNNACC_Q_BITS > 1 && (q == qmax() || q == qmin())) ++g_saturated;
        X[(size_t)i * x_stride + o] = (io_t)q;
      }
  }
  g_inputs += (long)n * f;
}

// Runs `dims.size()-1` layers on graph A. Returns false on the first mismatch.
static bool run_case(const std::vector<int> &dims, const Csr &A, std::mt19937 &rng, bool relu) {
  const int n = A.n;
  int max_dim = 0;
  for (int d : dims) max_dim = std::max(max_dim, d);
  const int stride = roundup(max_dim, 16);
  const int span = std::min(7, qmax());

  std::vector<io_t> X = random_dense(n, dims[0], stride, -span, span, rng);
  std::vector<y_t> out((size_t)n * stride, (y_t)0);

  // Clear, then cache the adjacency once (a load-only call: W is not loaded yet).
  clear();
  Call pre;
  pre.load_adj = 1;
  pre.set_graph(A);
  pre.f_in = dims[0];
  pre.f_out = dims[1];
  pre.x_stride = stride;
  pre.w_stride = stride;
  pre.out_stride = stride;
  pre.x_dense = X.data();
  pre.out = out.data();
  auto st = pre.run();
  if (st[0] != ST_SUCCESS || !has_flag(st, SF_COMPUTE_SKIPPED)) {
    std::fprintf(stderr, "[CASE] adjacency pre-load returned %s\n", gnnacc_status_to_str(st[0]));
    return false;
  }

  for (size_t l = 0; l + 1 < dims.size(); ++l) {
    const int f_in = dims[l], f_out = dims[l + 1];
    std::vector<io_t> W = random_dense(f_out, f_in, stride, -span, span, rng);

    auto ref = ref_aggregate(A, ref_project_dense(X, stride, W, stride, n, f_in, f_out), f_out, stride);

    std::fill(out.begin(), out.end(), (y_t)0);
    Call c;
    c.load_w = 1;
    c.set_graph(A);
    c.f_in = f_in;
    c.f_out = f_out;
    c.x_stride = stride;
    c.w_stride = stride;
    c.out_stride = stride;
    c.x_dense = X.data();
    c.W = W.data();
    c.out = out.data();
    st = c.run();
    if (st[0] != ST_SUCCESS) {
      std::fprintf(stderr, "[CASE] layer %zu returned %s\n", l, gnnacc_status_to_str(st[0]));
      return false;
    }
    if (!same(ref, out, n, f_out, stride, "layer " + std::to_string(l))) return false;

    // Next layer input: re-quantise the kernel's output (identical to the reference here).
    std::vector<io_t> X_next;
    next_input(out, n, f_out, stride, X_next, stride, relu);
    X.swap(X_next);
  }
  return true;
}

int main() {
  const bool stress = (std::getenv("GNNACC_TB_STRESS") != nullptr);
  const bool relu = (std::getenv("GNNACC_TB_RELU") != nullptr);
  g_legacy_clamp = (std::getenv("GNNACC_TB_LEGACY_CLAMP") != nullptr);

  const int N = stress ? std::min(MAX_NODES, 2708) : 128;
  int deg_hi = stress ? 16 : 12;
  // Keep the expected edge count (N * deg_hi / 2) within 90% of MAX_EDGES so that no rows are
  // left empty by the generator's cap.
  while (deg_hi > 1 && (long)N * deg_hi / 2 > (long)MAX_EDGES * 9 / 10) --deg_hi;
  const int span = std::min(3, qmax());

  std::mt19937 rng(42);
  Csr A = random_graph(N, 0, deg_hi, /*self_loop=*/true, -span, span, rng);

  std::printf("Running multi-layer sweep: GNNACC_Q_BITS=%d N=%d E=%d%s%s requant=%s\n", GNNACC_Q_BITS,
              A.n, A.nnz(), stress ? " (STRESS)" : "", relu ? " (RELU)" : "",
              g_legacy_clamp ? "clamp (legacy)" : "power-of-two shift");

  const int dims[] = {16, 32, 64, 128, 256};
  for (int L = 1; L <= 4; ++L) {
    for (int d : dims) {
      if (d > MAX_F_IN || d > MAX_F_OUT) {
        std::printf("[SKIP] L=%d d=%d exceeds MAX_F_*\n", L, d);
        continue;
      }
      std::mt19937 case_rng(1000u + (unsigned)(L * 100 + d));
      std::vector<int> chain((size_t)L + 1, d);
      if (!run_case(chain, A, case_rng, relu)) {
        std::fprintf(stderr, "FAIL (multi-layer): L=%d hidden=%d\n", L, d);
        return 1;
      }
      std::printf("PASS: L=%d hidden=%d\n", L, d);
    }
  }
  // A chain whose widths are not multiples of TILE_FOUT (partial last tiles in every layer).
  {
    std::mt19937 case_rng(4242u);
    const std::vector<int> chain = {20, 37, 7, 50};
    if (!run_case(chain, A, case_rng, relu)) {
      std::fprintf(stderr, "FAIL (multi-layer): chain 20-37-7-50\n");
      return 1;
    }
    std::printf("PASS: chain 20-37-7-50\n");
  }

  std::printf("next-layer inputs at +-QMAX: %ld of %ld (%.1f%%)%s\n", g_saturated, g_inputs,
              g_inputs ? 100.0 * (double)g_saturated / (double)g_inputs : 0.0,
              GNNACC_Q_BITS == 1 ? " [Q=1 is bipolar: not counted]" : "");
  std::printf("PASS (multi-layer sweep)\n");
  return 0;
}
