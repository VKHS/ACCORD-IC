// Integer trunk: lattice H -> q10 words q, k and q8 payloads P (accord/evidence.py: trunk).
//
// The trunk works token by token. The base engine finishes the lattice in this order, so the trunk of a frame runs while
// the base engine still computes the rest of it (paper Fig. 1: H goes to the trunk, the margins of z_B come later), and little
// of it is left when the base logits are there.
//
// It is the largest piece of work of the relation path: N * (2 DS + DC) * D products, 114,688 at the anchor. Sixteen
// multipliers form thirty-two of them in a cycle, since a lattice entry meets two weights at a time (accord_tables.h:
// paired_products), and one loop without inner loops keeps them busy: DS rows give a coordinate of q and of k, DC / 2
// rows give two bytes of the payload. A token takes (DS + DC / 2) * D / 16 cycles, 224 at the anchor, about half of the
// time in which the base engine delivers one. The result of a sum is written in every cycle and the last value stays, which
// keeps the loop body free of branches.
#pragma once
#include "accord_hls.h"
#include "accord_stream.h"
#include "accord_types.h"

namespace accord {

// The sums of one token before rounding, two to a word: q_r and k_r for r < DS, then the payload bytes 2 (r - DS) and
// 2 (r - DS) + 1. One memory for both, so that a choice between them is a choice of bits and not of memories.
inline void trunk_sums(const u64 h[LAT_WORDS], u64 sums[TRUNK_ROWS]) {
    static_assert(W_TRUNK_ACC <= 32, "a trunk sum is a 32-bit word at most");
    int r = 0, n = 0;
    i64 a = 0, b = 0;
rows:
    for (int t = 0; t < TRUNK_ROWS * TRUNK_STEPS; ++t) {
        ACCORD_PIPELINE
        const u64 x0 = h[2 * n], x1 = h[2 * n + 1];
        i32 a0, b0, a1, b1;
        paired_products(TRUNK_A0.w[r][n], TRUNK_B0.w[r][n], x0, a0, b0);
        paired_products(TRUNK_A1.w[r][n], TRUNK_B1.w[r][n], x1, a1, b1);
        a = ACCORD_W((n == 0 ? static_cast<i64>(0) : a) + a0 + a1, W_TRUNK_ACC);
        b = ACCORD_W((n == 0 ? static_cast<i64>(0) : b) + b0 + b1, W_TRUNK_ACC);
        sums[r] = two(a, b);
        const bool last = n == TRUNK_STEPS - 1;
        n = last ? 0 : n + 1;
        r += last ? 1 : 0;
    }
}
inline u32 score_field(i32 sum, int shift) { return static_cast<u32>(sat(rne_shift(sum, shift), BR)) & 0xFFFFu; }
// Two coordinates of q (part QUERY) or k (KEY) as a word of the evidence stream.
inline u32 score_pair(const u64 sums[TRUNK_ROWS], int part, int c) {
    const u64 x = sums[c], y = sums[c + 1];
    const u32 q = score_field(first(x), SQ) | (score_field(first(y), SQ) << 16);
    const u32 k = score_field(second(x), SK) | (score_field(second(y), SK) << 16);
    return part == QUERY ? q : k;
}
// Word w of the payload row: four signed bytes.
inline u32 payload_word(const u64 sums[TRUNK_ROWS], int w) {
    const u64 x = sums[DS + 2 * w], y = sums[DS + 2 * w + 1];
    return to_lane(sat(rne_shift(first(x), SP), PAY_BITS), 0) | to_lane(sat(rne_shift(second(x), SP), PAY_BITS), 1)
           | to_lane(sat(rne_shift(first(y), SP), PAY_BITS), 2) | to_lane(sat(rne_shift(second(y), SP), PAY_BITS), 3);
}

// The score words of token i: two coordinates per word onto the evidence stream, q before k, and four per word into the
// memory the certifier reads.
inline void send_scores(axis_stream& s, int i, const u64 sums[TRUNK_ROWS], Scores& sc) {
    u32 low = 0;
    int part = QUERY, c = 0;
words:
    for (int n = 0; n < DS; ++n) {
        ACCORD_PIPELINE
        const u32 w = score_pair(sums, part, 2 * c);
        s.write(axis_make(w, i == N - 1 && n == DS - 1));
        sc.w[part][i][c / 2] = c % 2 == 1 ? (static_cast<u64>(w) << 32) | low : static_cast<u64>(w);
        low = w;
        const bool last = c == DS / 2 - 1;
        c = last ? 0 : c + 1;
        part = last ? static_cast<int>(KEY) : part;
    }
}

// The payload row of token i with its replay tags into the slot of the frame (the write port of the payload buffer).
inline void store_payload(u32 payload[PAYLOAD_WORDS], i64 id, i64 epoch, int i, const u64 sums[TRUNK_ROWS]) {
    const int at = payload_at(id, i), last = DC / LANES;
    const u32 tag = (static_cast<u32>(epoch) & 0xFFFFu) | (static_cast<u32>(id) << 16);
    u16 crc = 0xFFFF;
words:
    for (int w = 0; w < PROW_WORDS; ++w) {                 // one write per cycle: the buffer has one write port
        ACCORD_PIPELINE
        const bool data = w < last;
        const u32 x = payload_word(sums, data ? w : 0);
        const u16 next = crc16_word(crc, x);
        payload[at + w] = data ? x : (w == last ? static_cast<u32>(crc) | (static_cast<u32>(i) << 16) : tag);
        crc = data ? next : crc;
    }
}

// The evidence of a whole frame at once, for the kernels that are simulated without streams and for the testbench.
inline void trunk(const u64 H[N][LAT_WORDS], i64 frame, i64 epoch, Evidence& ev) {
    for (int i = 0; i < N; ++i) {
        u64 sums[TRUNK_ROWS];
        trunk_sums(H[i], sums);
        for (int c = 0; c < DS; ++c) {
            set_score(ev.s, QUERY, i, c, sat(rne_shift(first(sums[c]), SQ), BR));
            set_score(ev.s, KEY, i, c, sat(rne_shift(second(sums[c]), SK), BR));
        }
        for (int w = 0; w < ROW_WORDS; ++w)
            ev.P[i][w] = static_cast<u64>(payload_word(sums, 2 * w)) | (static_cast<u64>(payload_word(sums, 2 * w + 1)) << 32);
        ev.row_epoch[i] = static_cast<i32>(epoch);
        ev.row_frame[i] = static_cast<i32>(frame);
        ev.row_id[i] = i;
        ev.row_crc[i] = payload_crc(ev.P[i]);
    }
    ev.frame = frame;
    ev.epoch = epoch;
}

}  // namespace accord
