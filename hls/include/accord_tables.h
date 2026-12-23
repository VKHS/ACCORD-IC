// The frozen tables in the shape the datapaths read them: four signed bytes per 32-bit word, along the
// dimension a product sum runs over. A memory with one read port then feeds four multipliers per cycle, in any
// HLS tool and without partitioning directives. The values are those of the contract header; the compiler builds
// these tables, nothing is generated twice.
#pragma once
#include "accord_arith.h"
#include "accord_contract.h"
#include "accord_hls.h"

namespace accord {

constexpr int LANES = 4;                                   // bytes of a table, lattice or payload word
static_assert(D % (2 * LANES) == 0 && DC % LANES == 0, "lattice rows are whole pairs of words, payload rows whole words");

// lane l of a word of four signed bytes
constexpr i64 lane(u32 w, int l) { return static_cast<std::int8_t>((w >> (8 * l)) & 0xFFu); }
constexpr u32 to_lane(i64 v, int l) { return (static_cast<u32>(v) & 0xFFu) << (8 * l); }
inline void set_lane(u32& w, int l, i64 v) { w = (w & ~to_lane(0xFF, l)) | to_lane(v, l); }
// A lattice word holds eight entries, two words of the stream: the lower half came first.
constexpr int LAT_WORDS = D / (2 * LANES);
constexpr u32 half(u64 w, int h) { return static_cast<u32>(w >> (32 * h)); }
inline void set_entry(u64 row[LAT_WORDS], int d, i64 v) {
    const int at = 8 * (d % 8);
    row[d / 8] = (row[d / 8] & ~(static_cast<u64>(0xFF) << at)) | (static_cast<u64>(static_cast<u64>(v) & 0xFFu) << at);
}

// The sum of the four products of two words. It is formed in 32 bits before it meets a 64-bit accumulator, so that
// no compiler folds the four additions into the accumulator's loop, which has to close in one cycle.
inline i64 lane_products(u32 a, u32 b) {
    i32 s = 0;
    ACCORD_LANES
    for (int l = 0; l < LANES; ++l) {
        ACCORD_UNROLL
        s += static_cast<i32>(static_cast<std::int8_t>(a >> (8 * l))) * static_cast<i32>(static_cast<std::int8_t>(b >> (8 * l)));
    }
    return s;
}

template <int ROWS, int WORDS> struct ByteTable {
    u32 w[ROWS][WORDS];
    bool fits;                                             // every entry is a signed byte
};

// column s of a trunk weight matrix, D entries, as D / 4 words
template <typename T, int OUT> constexpr ByteTable<OUT, D / LANES> trunk_table(const T (&m)[D][OUT]) {
    ByteTable<OUT, D / LANES> t{};
    t.fits = true;
    for (int s = 0; s < OUT; ++s)
        for (int d = 0; d < D; ++d) {
            t.w[s][d / LANES] |= to_lane(m[d][s], d % LANES);
            t.fits = t.fits && m[d][s] >= -128 && m[d][s] <= 127;
        }
    return t;
}
// row r of message basis beta, DC entries, as DC / 4 words at index beta * DM + r
template <typename T> constexpr ByteTable<NBASIS * DM, DC / LANES> basis_table(const T (&m)[NBASIS][DM][DC]) {
    ByteTable<NBASIS * DM, DC / LANES> t{};
    t.fits = true;
    for (int b = 0; b < NBASIS; ++b)
        for (int r = 0; r < DM; ++r)
            for (int c = 0; c < DC; ++c) {
                t.w[b * DM + r][c / LANES] |= to_lane(m[b][r][c], c % LANES);
                t.fits = t.fits && m[b][r][c] >= -128 && m[b][r][c] <= 127;
            }
    return t;
}

constexpr auto TWQ4 = trunk_table(TW_Q);
constexpr auto TWK4 = trunk_table(TW_K);
constexpr auto TWP4 = trunk_table(TW_P);
constexpr auto BMAT4 = basis_table(BMAT);
static_assert(TWQ4.fits && TWK4.fits && TWP4.fits && BMAT4.fits, "trunk weights and message bases are at most q8");

// the payload weights once more, eight per word: the payload pass takes a whole lattice word per cycle
struct PayloadWeights { u64 w[DC][LAT_WORDS]; };
constexpr PayloadWeights payload_weights() {
    PayloadWeights t{};
    for (int s = 0; s < DC; ++s)
        for (int d = 0; d < LAT_WORDS; ++d)
            t.w[s][d] = static_cast<u64>(TWP4.w[s][2 * d]) | (static_cast<u64>(TWP4.w[s][2 * d + 1]) << 32);
    return t;
}
constexpr PayloadWeights TWP8 = payload_weights();

}  // namespace accord
