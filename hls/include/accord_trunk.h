// Integer trunk: lattice H -> q10 words q, k and q8 payloads P (accord/evidence.py: trunk).
#pragma once
#include "accord_types.h"

namespace accord {

inline u16 payload_crc(const i32 row[DC]) {
    u16 crc = 0xFFFF;
    for (int c = 0; c < DC; ++c) crc = crc16_update(crc, static_cast<u8>(row[c] & 0xFF));
    return crc;
}

inline void trunk(const i32 H[N][D], i64 frame, i64 epoch, Evidence& ev) {
    for (int i = 0; i < N; ++i) {
        for (int s = 0; s < DS; ++s) {
            i64 aq = 0, ak = 0;
            for (int d = 0; d < D; ++d) {
                aq += static_cast<i64>(H[i][d]) * TW_Q[d][s];
                ak += static_cast<i64>(H[i][d]) * TW_K[d][s];
            }
            ev.q[i][s] = static_cast<i32>(sat(rne_shift(aq, SQ), BR));
            ev.k[i][s] = static_cast<i32>(sat(rne_shift(ak, SK), BR));
        }
        for (int c = 0; c < DC; ++c) {
            i64 ap = 0;
            for (int d = 0; d < D; ++d) ap += static_cast<i64>(H[i][d]) * TW_P[d][c];
            ev.P[i][c] = static_cast<i32>(sat(rne_shift(ap, SP), PAY_BITS));
        }
        ev.row_epoch[i] = static_cast<i32>(epoch);
        ev.row_id[i] = i;
        ev.row_crc[i] = payload_crc(ev.P[i]);
    }
    ev.frame = frame;
    ev.epoch = epoch;
}

}  // namespace accord
