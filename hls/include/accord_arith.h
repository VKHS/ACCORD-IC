// Integer helpers shared by every kernel. Each function is the C++ counterpart of the
// function of the same name in accord/arith.py; the C simulation compares them bit for bit.
#pragma once
#include <cstdint>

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

// CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection, no final xor); check value 0x29B1.
inline u16 crc16_update(u16 crc, u8 byte) {
    crc = static_cast<u16>(crc ^ (static_cast<u16>(byte) << 8));
    for (int i = 0; i < 8; ++i)
        crc = static_cast<u16>((crc & 0x8000) ? ((crc << 1) ^ 0x1021) : (crc << 1));
    return crc;
}

}  // namespace accord
