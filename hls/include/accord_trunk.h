// Integer trunk: lattice H -> q10 words q, k and q8 payloads P (accord/evidence.py: trunk).
//
// The trunk is the largest piece of work of the relation path: N * (2 DS + DC) * D products, 114,688 at the
// anchor. Eight multipliers do it, and both passes keep all eight busy:
//
//   scores    four lattice entries per cycle, for a word of q and a word of k at the same time
//   payloads  eight lattice entries per cycle, for one payload byte
//
// A frame therefore takes N * (2 DS + DC) * D / 8 cycles: 14,336 at the anchor. Each pass is one loop without
// inner loops, so nothing is lost between rows. The result of a sum is written in every cycle and the last
// value stays, which keeps the loop body free of branches.
#pragma once
#include "accord_hls.h"
#include "accord_types.h"

namespace accord {

// CRC-16 of a payload row, a word of four bytes per cycle.
inline u16 payload_crc(const u32 row[DC / LANES]) {
    u16 crc = 0xFFFF;
words:
    for (int n = 0; n < DC / LANES; ++n) {
        ACCORD_PIPELINE
        const u32 w = row[n];
        ACCORD_LANES
        for (int l = 0; l < LANES; ++l) {
            ACCORD_UNROLL
            crc = crc16_update(crc, static_cast<u8>(w >> (8 * l)));
        }
    }
    return crc;
}

inline void trunk(const u64 H[N][LAT_WORDS], i64 frame, i64 epoch, Evidence& ev) {
    int i = 0, s = 0, d = 0;
    i64 aq = 0, ak = 0;
scores:
    for (int n = 0; n < N * DS * (D / LANES); ++n) {
        ACCORD_PIPELINE
        const u32 h = half(H[i][d / 2], d % 2);
        aq = ACCORD_W((d == 0 ? static_cast<i64>(0) : aq) + lane_products(h, TWQ4.w[s][d]), W_TRUNK_ACC);
        ak = ACCORD_W((d == 0 ? static_cast<i64>(0) : ak) + lane_products(h, TWK4.w[s][d]), W_TRUNK_ACC);
        ev.q[i][s] = static_cast<i32>(sat(rne_shift(aq, SQ), BR));
        ev.k[i][s] = static_cast<i32>(sat(rne_shift(ak, SK), BR));
        const bool row = d == D / LANES - 1, token = row && s == DS - 1;
        d = row ? 0 : d + 1;
        s = token ? 0 : (row ? s + 1 : s);
        i = token ? i + 1 : i;
    }
    i = 0; s = 0; d = 0;
    i64 ap = 0;
    u32 done = 0;                                          // the finished bytes of the payload word in work
payloads:
    for (int n = 0; n < N * DC * LAT_WORDS; ++n) {
        ACCORD_PIPELINE
        const u64 h = H[i][d], w = TWP8.w[s][d];
        ap = ACCORD_W((d == 0 ? static_cast<i64>(0) : ap) + lane_products(half(h, 0), half(w, 0)) + lane_products(half(h, 1), half(w, 1)),
                      W_TRUNK_ACC);
        const u32 word = done | to_lane(sat(rne_shift(ap, SP), PAY_BITS), s % LANES);
        ev.P[i][s / LANES] = word;
        const bool row = d == LAT_WORDS - 1, token = row && s == DC - 1;
        done = row ? (s % LANES == LANES - 1 ? 0 : word) : done;
        d = row ? 0 : d + 1;
        s = token ? 0 : (row ? s + 1 : s);
        i = token ? i + 1 : i;
    }
tags:
    for (int j = 0; j < N; ++j) {
        ev.row_epoch[j] = static_cast<i32>(epoch);
        ev.row_frame[j] = static_cast<i32>(frame);
        ev.row_id[j] = j;
        ev.row_crc[j] = payload_crc(ev.P[j]);
    }
    ev.frame = frame;
    ev.epoch = epoch;
}

}  // namespace accord
