// Witness digest: CRC-16 over a fixed byte layout (accord/witness.py). Transport integrity only;
// it carries no authority, because the checker recomputes everything it relies on.
#pragma once
#include "accord_types.h"

namespace accord {

inline u16 witness_digest(const Witness& w) {
    u16 crc = 0xFFFF;
    auto put = [&crc](i64 b) { crc = crc16_update(crc, static_cast<u8>(b & 0xFF)); };
    const u32 f = static_cast<u32>(w.frame & 0xFFFFFFFFLL);
    put(f); put(f >> 8); put(f >> 16); put(f >> 24);
    const u32 e = static_cast<u32>(w.epoch & 0xFFFFLL);
    put(e); put(e >> 8);
    put(w.dest); put(w.r_req); put(w.r_claim); put((w.tie_claim ? 1 : 0) | (w.rescue ? 2 : 0));
    for (int m = 0; m < RMAX; ++m) put(m < w.nmem ? w.members[m] : 0xFF);
    put(w.nmem); put(w.qmask);
    for (int j = 0; j < NCAND; ++j) put(w.cmask[j]);
    return crc;
}

inline void seal(Witness& w) { w.digest = witness_digest(w); }

}  // namespace accord
