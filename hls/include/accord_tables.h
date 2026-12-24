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
static_assert(D % (4 * LANES) == 0 && DC % (2 * LANES) == 0 && DM % LANES == 0, "lattice rows, payload rows and channels in whole groups");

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

// Two products with one multiplier. a and b are signed bytes that multiply the same signed byte x: (a 2^18 + b) x holds
// b x in its lower 18 bits and a x above them, which a DSP48E2 forms in its 27 x 18 multiplier. The sum of four such words
// still keeps the two sums apart, |4 x 2^14| < 2^17, so four multipliers give sum a_l x_l and sum b_l x_l in a cycle.
inline void paired_products(u32 a, u32 b, u32 x, i32& sum_a, i32& sum_b) {
    i64 s = 0;
    ACCORD_LANES
    for (int l = 0; l < LANES; ++l) {
        ACCORD_UNROLL
        const i64 both = static_cast<i64>(static_cast<std::int8_t>(a >> (8 * l))) * (1 << 18) + static_cast<std::int8_t>(b >> (8 * l));
        s += both * static_cast<std::int8_t>(x >> (8 * l));
    }
    const i64 low = static_cast<i64>(static_cast<u64>(s) << 46) >> 46;
    sum_a = static_cast<i32>((s - low) >> 18);
    sum_b = static_cast<i32>(low);
}
// The same for eight bytes of x.
inline void paired_products(u64 a, u64 b, u64 x, i32& sum_a, i32& sum_b) {
    i32 a0, b0, a1, b1;
    paired_products(half(a, 0), half(b, 0), half(x, 0), a0, b0);
    paired_products(half(a, 1), half(b, 1), half(x, 1), a1, b1);
    sum_a = a0 + a1;
    sum_b = b0 + b1;
}

// CRC-16 over the four bytes of a payload word, in one cycle.
inline u16 crc16_word(u16 crc, u32 w) {
    ACCORD_LANES
    for (int l = 0; l < LANES; ++l) {
        ACCORD_UNROLL
        crc = crc16_update(crc, static_cast<u8>(w >> (8 * l)));
    }
    return crc;
}
// A payload row holds eight bytes per word where it is worked on, and four where it travels.
constexpr int ROW_WORDS = DC / (2 * LANES);
inline u16 payload_crc(const u64 row[ROW_WORDS]) {
    u16 crc = 0xFFFF;
words:
    for (int n = 0; n < DC / LANES; ++n) {
        ACCORD_PIPELINE
        crc = crc16_word(crc, half(row[n / 2], n % 2));
    }
    return crc;
}

template <int ROWS, int WORDS> struct ByteTable {
    u32 w[ROWS][WORDS];
    bool fits;                                             // every entry is a signed byte
};
template <int ROWS, int WORDS> struct WordTable { u64 w[ROWS][WORDS]; };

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
// channel r of message basis beta, DC entries, as DC / 4 words at index beta * DM + r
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
// class b of the graph head, DM entries, as DM / 4 words
template <typename T> constexpr ByteTable<NCLS, DM / LANES> head_table(const T (&m)[NCLS][DM]) {
    ByteTable<NCLS, DM / LANES> t{};
    t.fits = true;
    for (int b = 0; b < NCLS; ++b)
        for (int r = 0; r < DM; ++r) {
            t.w[b][r / LANES] |= to_lane(m[b][r], r % LANES);
            t.fits = t.fits && m[b][r] >= -128 && m[b][r] <= 127;
        }
    return t;
}

constexpr auto TWQ4 = trunk_table(TW_Q);
constexpr auto TWK4 = trunk_table(TW_K);
constexpr auto TWP4 = trunk_table(TW_P);
constexpr auto BMAT4 = basis_table(BMAT);
constexpr auto WG4 = head_table(WG);
static_assert(TWQ4.fits && TWK4.fits && TWP4.fits && BMAT4.fits && WG4.fits, "trunk weights, message bases and graph head are at most q8");

// The trunk forms two sums at a time: a coordinate of q and the same one of k, then two bytes of the payload. Both sums
// read the same sixteen lattice entries in a cycle, two words; the weights of either word are a table of their own.
constexpr int TRUNK_ROWS = DS + DC / 2;
constexpr int TRUNK_STEPS = LAT_WORDS / 2;
constexpr WordTable<TRUNK_ROWS, TRUNK_STEPS> trunk_weights(int sum, int word) {
    WordTable<TRUNK_ROWS, TRUNK_STEPS> t{};
    for (int r = 0; r < TRUNK_ROWS; ++r)
        for (int n = 0; n < TRUNK_STEPS; ++n) {
            const int p = 2 * (r - DS) + sum, d = 2 * (2 * n + word);
            const u32 lo = r < DS ? (sum == 0 ? TWQ4.w[r][d] : TWK4.w[r][d]) : TWP4.w[p][d];
            const u32 hi = r < DS ? (sum == 0 ? TWQ4.w[r][d + 1] : TWK4.w[r][d + 1]) : TWP4.w[p][d + 1];
            t.w[r][n] = static_cast<u64>(lo) | (static_cast<u64>(hi) << 32);
        }
    return t;
}
constexpr auto TRUNK_A0 = trunk_weights(0, 0), TRUNK_A1 = trunk_weights(0, 1);       // q, then the even bytes of the payload
constexpr auto TRUNK_B0 = trunk_weights(1, 0), TRUNK_B1 = trunk_weights(1, 1);       // k, then the odd ones

// The relation messages are formed two channels at a time: r even and r + 1, each a table of its own.
constexpr int PAIRS = DM / 2;
constexpr WordTable<NBASIS * PAIRS, ROW_WORDS> basis_words(int odd) {
    WordTable<NBASIS * PAIRS, ROW_WORDS> t{};
    for (int b = 0; b < NBASIS; ++b)
        for (int r = 0; r < PAIRS; ++r)
            for (int n = 0; n < ROW_WORDS; ++n) {
                const int row = b * DM + 2 * r + odd;
                t.w[b * PAIRS + r][n] = static_cast<u64>(BMAT4.w[row][2 * n]) | (static_cast<u64>(BMAT4.w[row][2 * n + 1]) << 32);
            }
    return t;
}
constexpr auto BASIS_EVEN = basis_words(0), BASIS_ODD = basis_words(1);

// Two 32-bit values in one word
inline u64 two(i64 a, i64 b) { return static_cast<u64>(static_cast<u32>(a)) | (static_cast<u64>(static_cast<u32>(b)) << 32); }
inline i32 first(u64 w) { return static_cast<i32>(static_cast<u32>(w)); }
inline i32 second(u64 w) { return static_cast<i32>(static_cast<u32>(w >> 32)); }

}  // namespace accord
