// Integer helpers shared by every kernel. Each function is the C++ counterpart of the
// function of the same name in accord/arith.py; the C simulation compares them bit for bit.
#pragma once
#include <cstdint>

#include "accord_hls.h"

// Word lengths. The paper fixes the role formats (q10 score words, q8 payloads, q6 proposal codes, q5 gates,
// q4 shifts, a q24 shadow state); the accumulators between them get the widths the contract generator derives
// from those formats and the frozen tables (the W_* constants; accord/widths.py).
//
// ACCORD_INT(W)   a stored signed W-bit value: the element type of the memories and registers
// ACCORD_W(x, W)  signal x narrowed to its signed width W
//
//   synthesis            both are ap_int<W>, so memories and datapaths are W bits wide
//   ACCORD_AP_INT        the same in C simulation, with the ap_int headers on the include path
//   ACCORD_RANGE_CHECK   32-bit storage; every narrowed signal is checked to fit W bits and the simulation
//                        stops if one does not
//   otherwise            32-bit storage and the value unchanged
#if defined(__BAMBU__)
// the narrowest native type for storage; a narrowed signal is sign-extended from its width, which the tool's
// bit-value analysis turns into a datapath of that width
template <int W> struct accord_native { typedef std::int32_t type; };
#define ACCORD_NATIVE(W, T) template <> struct accord_native<W> { typedef T type; };
ACCORD_NATIVE(1, std::int8_t) ACCORD_NATIVE(2, std::int8_t) ACCORD_NATIVE(3, std::int8_t) ACCORD_NATIVE(4, std::int8_t)
ACCORD_NATIVE(5, std::int8_t) ACCORD_NATIVE(6, std::int8_t) ACCORD_NATIVE(7, std::int8_t) ACCORD_NATIVE(8, std::int8_t)
ACCORD_NATIVE(9, std::int16_t) ACCORD_NATIVE(10, std::int16_t) ACCORD_NATIVE(11, std::int16_t) ACCORD_NATIVE(12, std::int16_t)
ACCORD_NATIVE(13, std::int16_t) ACCORD_NATIVE(14, std::int16_t) ACCORD_NATIVE(15, std::int16_t) ACCORD_NATIVE(16, std::int16_t)
#define ACCORD_INT(W) accord_native<W>::type
#define ACCORD_W(x, W) (static_cast<std::int64_t>(static_cast<std::uint64_t>(x) << (64 - (W))) >> (64 - (W)))
#elif defined(__SYNTHESIS__) || defined(ACCORD_AP_INT)
#include <ap_int.h>
#define ACCORD_INT(W) ap_int<W>
#define ACCORD_W(x, W) (static_cast<std::int64_t>(ap_int<W>(x)))
#elif defined(ACCORD_RANGE_CHECK)
#define ACCORD_INT(W) std::int32_t
#include <cstdio>
#include <cstdlib>
inline std::int64_t accord_fits(std::int64_t x, int w, const char* what, const char* file, int line) {
    const std::int64_t lim = static_cast<std::int64_t>(1) << (w - 1);
    if (x < -lim || x >= lim) {
        std::fprintf(stderr, "ACCORD_W: %s = %lld does not fit %d bits (%s:%d)\n", what, static_cast<long long>(x), w, file, line);
        std::abort();
    }
    return x;
}
#define ACCORD_W(x, W) (accord_fits((x), (W), #x, __FILE__, __LINE__))
#else
#define ACCORD_INT(W) std::int32_t
#define ACCORD_W(x, W) (x)
#endif

namespace accord {

using i32 = std::int32_t;
using i64 = std::int64_t;
using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;

// The kernels rely on arithmetic right shift of negative values (guaranteed from C++20,
// implemented that way by every HLS front end and by g++).
static_assert((static_cast<i64>(-1) >> 1) == -1, "arithmetic right shift required");

// floor(a / n) for n > 0
inline i64 floor_div(i64 a, i64 n) {
    i64 q = a / n;
    if ((a % n != 0) && (a < 0)) --q;
    return q;
}

// ceil(a / n) for n > 0
inline i64 ceil_div(i64 a, i64 n) { return -floor_div(-a, n); }

// Round-to-nearest-even of x / 2^s (s >= 0). Monotone, so an interval maps endpoint by endpoint.
inline i64 rne_shift(i64 x, int s) {
    if (s == 0) return x;
    const i64 q = x >> s;
    const i64 rem = x & ((static_cast<i64>(1) << s) - 1);
    const i64 half = static_cast<i64>(1) << (s - 1);
    return q + ((rem > half || (rem == half && (q & 1) == 1)) ? 1 : 0);
}

// Round-to-nearest-even of x / n for n > 0.
inline i64 rne_div(i64 x, i64 n) {
    const i64 q = floor_div(x, n);
    const i64 twice = 2 * (x - q * n);
    return q + ((twice > n || (twice == n && (q & 1) == 1)) ? 1 : 0);
}

// Saturation to a signed word of the given width.
inline i64 sat(i64 x, int bits) {
    const i64 hi = (static_cast<i64>(1) << (bits - 1)) - 1;
    const i64 lo = -(static_cast<i64>(1) << (bits - 1));
    return x < lo ? lo : (x > hi ? hi : x);
}

// CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection, no final xor); check value 0x29B1. The eight
// shift steps of a byte in closed form: x is what the byte feeds back, and x^12 + x^5 + 1 says where it goes. A
// handful of exclusive ors, so several bytes fit into a cycle.
inline u16 crc16_update(u16 crc, u8 byte) {
    u8 x = static_cast<u8>((crc >> 8) ^ byte);
    x = static_cast<u8>(x ^ (x >> 4));
    return static_cast<u16>((crc << 8) ^ (x << 12) ^ (x << 5) ^ x);
}

}  // namespace accord
