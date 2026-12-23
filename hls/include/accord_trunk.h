// Integer trunk: lattice H -> q10 words q, k and q8 payloads P (accord/evidence.py: trunk).
#pragma once
#include "accord_types.h"

namespace accord {

inline u16 payload_crc(const pay_t row[DC]) {
    u16 crc = 0xFFFF;
    for (int c = 0; c < DC; ++c) crc = crc16_update(crc, static_cast<u8>(static_cast<i32>(row[c]) & 0xFF));
    return crc;
}

inline void trunk(const lat_t H[N][D], i64 frame, i64 epoch, Evidence& ev) {
    for (int i = 0; i < N; ++i) {
        for (int s = 0; s < DS; ++s) {
            i64 aq = 0, ak = 0;
            for (int d = 0; d < D; ++d) {
                const i64 h = static_cast<i64>(H[i][d]);
                aq += h * TW_Q[d][s];
                ak += h * TW_K[d][s];
            }
            aq = ACCORD_W(aq, W_TRUNK_ACC);
            ak = ACCORD_W(ak, W_TRUNK_ACC);
            ev.q[i][s] = static_cast<i32>(sat(rne_shift(aq, SQ), BR));
            ev.k[i][s] = static_cast<i32>(sat(rne_shift(ak, SK), BR));
        }
        for (int c = 0; c < DC; ++c) {
            i64 ap = 0;
            for (int d = 0; d < D; ++d) ap += static_cast<i64>(H[i][d]) * TW_P[d][c];
            ap = ACCORD_W(ap, W_TRUNK_ACC);
            ev.P[i][c] = static_cast<i32>(sat(rne_shift(ap, SP), PAY_BITS));
        }
        ev.row_epoch[i] = static_cast<i32>(epoch);
        ev.row_frame[i] = static_cast<i32>(frame);
        ev.row_id[i] = i;
        ev.row_crc[i] = payload_crc(ev.P[i]);
    }
    ev.frame = frame;
    ev.epoch = epoch;
}

}  // namespace accord
