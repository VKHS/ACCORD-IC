// Witness digest: CRC-16 over the words of the record (accord/witness.py). Transport integrity only; it carries no authority,
// because the checker recomputes everything it relies on.
#pragma once
#include "accord_hls.h"
#include "accord_types.h"

namespace accord {

constexpr int WIT_WORDS = 4 + (NCAND + 3) / 4;

// The words of a record as the digest covers them: the header names frame and epoch in full, here and on the stream, as far
// as the stream's header has room for them.
inline void witness_words(const Witness& w, u32 out[WIT_WORDS]) {
    out[0] = (static_cast<u32>(w.frame) & ((1u << ID_BITS) - 1)) | ((static_cast<u32>(w.epoch) & 0xFFFFu) << ID_BITS);
    out[1] = (static_cast<u32>(w.dest) & 0xFFu) | ((static_cast<u32>(w.r_req) & 3u) << 8) | ((static_cast<u32>(w.r_claim) & 3u) << 10)
             | ((static_cast<u32>(w.nmem) & 7u) << 12) | (w.tie_claim ? 1u << 15 : 0u) | (w.rescue ? 1u << 16 : 0u)
             | ((static_cast<u32>(w.qmask) & 0xFFu) << 24);
    u32 members = 0;
    ACCORD_LANES
    for (int m = 0; m < MAXMEM; ++m) {
        ACCORD_UNROLL
        members |= (static_cast<u32>(w.members[m]) & 0xFFu) << (8 * m);
    }
    out[2] = members;
    u64 planes[2] = {0, 0};                                // a byte per candidate
    static_assert(NCAND <= 16, "the planes of a pool fit two words of eight bytes");
    ACCORD_LANES
    for (int j = 0; j < NCAND; ++j) {
        ACCORD_UNROLL
        planes[j / 8] |= static_cast<u64>(static_cast<u32>(w.cmask[j]) & 0xFFu) << (8 * (j % 8));
    }
    ACCORD_LANES
    for (int n = 0; n < (NCAND + 3) / 4; ++n) {
        ACCORD_UNROLL
        out[3 + n] = half(planes[n / 2], n % 2);
    }
    out[WIT_WORDS - 1] = 0;                                // the digest
}
inline u16 record_digest(const u32 words[WIT_WORDS]) {
    u16 crc = 0xFFFF;
words:
    for (int n = 0; n < WIT_WORDS - 1; ++n) {
        ACCORD_PIPELINE
        crc = crc16_word(crc, words[n]);
    }
    return crc;
}
inline u16 witness_digest(const Witness& w) {
    u32 words[WIT_WORDS];
    witness_words(w, words);
    return record_digest(words);
}

inline void seal(Witness& w) { w.digest = witness_digest(w); }

}  // namespace accord
