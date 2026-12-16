// tb_case_runner.cpp
// Replays a sequence of GNNACC calls from a binary file and writes every call's output and
// status words. The kernel keeps its on-chip state between the calls, as in hardware.
// Used by tests/test_gnnacc_hls.py to compare the C++ kernel with the Python model
// (pynq/gnnacc_ref.py), which is what the board sanity check compares the hardware against.
//
//   tb_case_runner <calls.bin> <results.bin>
//
// calls.bin (little-endian):
//   "GNAC" u32 version=1 u32 n_calls, then per call:
//     15 x i32  x_format load_w load_adj clear_state debug_level profile_enable abort_flag
//               num_nodes num_edges x_nnz f_in f_out x_stride w_stride out_stride
//     8 arrays  row_ptr(i32) col_idx(i32) adj_val(i8) x_dense(i8) x_row_ptr(i32) x_col_idx(i32)
//               x_val(i8) W(i8), each as i32 length (-1 = NULL pointer) + data
//     i32 out_len (-1 = NULL), i32 out_fill, i32 with_status (0 = NULL status pointer)
// results.bin: per call, out_len x i32 (nothing if NULL) then STATUS_WORDS x i32
//              (-12345 when the status pointer was NULL).
#include "gnnacc.hpp"

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>

static bool rd(FILE *f, void *p, size_t n) { return std::fread(p, 1, n, f) == n; }

template <typename T, typename C>
static bool read_array(FILE *f, std::vector<C> &v, bool &is_null) {
  int32_t len = 0;
  if (!rd(f, &len, 4)) return false;
  is_null = (len < 0);
  v.clear();
  if (len <= 0) {
    v.resize(1);  // keeps data() non-null for empty arrays
    return true;
  }
  std::vector<T> raw((size_t)len);
  if (!rd(f, raw.data(), sizeof(T) * (size_t)len)) return false;
  v.resize((size_t)len);
  for (int32_t i = 0; i < len; ++i) v[(size_t)i] = (C)raw[(size_t)i];
  return true;
}

int main(int argc, char **argv) {
  if (argc != 3) {
    std::fprintf(stderr, "usage: %s calls.bin results.bin\n", argv[0]);
    return 2;
  }
  FILE *in = std::fopen(argv[1], "rb");
  FILE *out = std::fopen(argv[2], "wb");
  if (!in || !out) {
    std::fprintf(stderr, "cannot open files\n");
    return 2;
  }
  char magic[4];
  uint32_t version = 0, n_calls = 0;
  if (!rd(in, magic, 4) || std::memcmp(magic, "GNAC", 4) != 0 || !rd(in, &version, 4) ||
      version != 1 || !rd(in, &n_calls, 4)) {
    std::fprintf(stderr, "bad header\n");
    return 2;
  }
  for (uint32_t c = 0; c < n_calls; ++c) {
    int32_t s[15];
    if (!rd(in, s, sizeof s)) { std::fprintf(stderr, "truncated scalars\n"); return 2; }
    std::vector<idx_t> row_ptr, col_idx, x_row_ptr, x_col_idx;
    std::vector<io_t> adj_val, x_dense, x_val;
    std::vector<w_t> W;
    bool n_rp, n_ci, n_av, n_xd, n_xrp, n_xci, n_xv, n_w;
    bool ok = read_array<int32_t>(in, row_ptr, n_rp) && read_array<int32_t>(in, col_idx, n_ci) &&
              read_array<int8_t>(in, adj_val, n_av) && read_array<int8_t>(in, x_dense, n_xd) &&
              read_array<int32_t>(in, x_row_ptr, n_xrp) && read_array<int32_t>(in, x_col_idx, n_xci) &&
              read_array<int8_t>(in, x_val, n_xv) && read_array<int8_t>(in, W, n_w);
    int32_t out_len = 0, out_fill = 0, with_status = 1;
    ok = ok && rd(in, &out_len, 4) && rd(in, &out_fill, 4) && rd(in, &with_status, 4);
    if (!ok) { std::fprintf(stderr, "truncated call %u\n", c); return 2; }
    std::vector<y_t> y(out_len > 0 ? (size_t)out_len : 1, (y_t)out_fill);
    std::vector<y_t> st((size_t)STATUS_WORDS, (y_t)-12345);
    gnnacc(s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[7], s[8], s[9], s[10], s[11], s[12], s[13],
           s[14], n_rp ? nullptr : row_ptr.data(), n_ci ? nullptr : col_idx.data(),
           n_av ? nullptr : adj_val.data(), n_xd ? nullptr : x_dense.data(),
           n_xrp ? nullptr : x_row_ptr.data(), n_xci ? nullptr : x_col_idx.data(),
           n_xv ? nullptr : x_val.data(), n_w ? nullptr : W.data(), out_len < 0 ? nullptr : y.data(),
           with_status ? st.data() : nullptr);
    for (int32_t i = 0; i < out_len; ++i) {
      const int32_t v = (int32_t)y[(size_t)i];
      std::fwrite(&v, 4, 1, out);
    }
    for (int i = 0; i < STATUS_WORDS; ++i) {
      const int32_t v = (int32_t)st[(size_t)i];
      std::fwrite(&v, 4, 1, out);
    }
  }
  std::fclose(in);
  std::fclose(out);
  return 0;
}
