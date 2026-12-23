// Integer relation messages and the graph correction, Eq. (3) (accord/graph_int.py).
//
// One granted relation costs DM * DC / 4 cycles (144 at the anchor): a word of four payload bytes and a word of
// four basis entries per cycle, on four multipliers. The message of a destination goes into a running sum per
// channel as soon as it is complete: the correction needs the sum over the destinations, not the messages one
// by one.
#pragma once
#include "accord_hls.h"
#include "accord_types.h"

namespace accord {

constexpr int OUT_BITS = 32;  // width of the logit-correction word

// Q_msg(g_ij 2^kappa_ij B_beta p_j) for one granted relation (i <- j), written channel by channel.
inline void relation_message(int i, int j, const u32 p[DC / LANES], i64 out[DM]) {
    const int basis = BETA[i][j] * DM;
    const i64 mult = static_cast<i64>(GATE[i][j]) << KAPPA[i][j];
    u32 row[DC / LANES];                                   // the row on its own, so that nothing else uses its port
copy:
    for (int n = 0; n < DC / LANES; ++n) {
        ACCORD_PIPELINE
        row[n] = p[n];
    }
    i64 v = 0;
    int r = 0, c = 0;
products:
    for (int n = 0; n < DM * (DC / LANES); ++n) {
        ACCORD_PIPELINE
        v = ACCORD_W((c == 0 ? static_cast<i64>(0) : v) + lane_products(row[c], BMAT4.w[basis + r][c]), W_MSG_ACC);
        out[r] = ACCORD_W(rne_shift(ACCORD_W(v * mult, W_MSG_SCALED), S_MSG), W_MSG);   // the last value stays
        const bool last = c == DC / LANES - 1;
        c = last ? 0 : c + 1;
        r += last ? 1 : 0;
    }
}

// The shadow state of a frame: the sum per channel of the finished destination messages. No port reads it.
struct Shadow {
    i64 pool[DM];
    bool empty;                                            // nothing of this frame is in it yet

    void clear() { empty = true; }                         // the first message overwrites what is there
    // the message of a destination, the sum of its one or two relation messages saturated to the shadow width
    void add(const i64 a[DM], const i64 b[DM], bool two) {
        const bool first = empty;
    channels:
        for (int r = 0; r < DM; ++r) {
            ACCORD_PIPELINE
            const i64 ar = a[r], br = b[r], before = pool[r];
            const i64 s = ACCORD_W(ar + (two ? br : static_cast<i64>(0)), W_DEST_SUM);
            pool[r] = ACCORD_W((first ? static_cast<i64>(0) : before) + sat(s, SHADOW_BITS), W_POOL_SUM);
        }
        empty = false;
    }
    // dz_G from the finished messages (destinations without a grant contribute zero)
    void correction(i64 dz[NCLS]) const {
        i64 act[DM];
    pooling:
        for (int r = 0; r < DM; ++r) {
            ACCORD_PIPELINE
            const i64 sum = pool[r];
            const i64 pooled = ACCORD_W(rne_div(empty ? static_cast<i64>(0) : sum, N), W_POOLED);
            act[r] = pooled > 0 ? pooled : 0;              // rho = ReLU (L_rho = 1)
        }
        i64 s = 0;
        int b = 0, r = 0;
    head:
        for (int n = 0; n < NCLS * DM; ++n) {
            ACCORD_PIPELINE
            s = ACCORD_W((r == 0 ? static_cast<i64>(0) : s) + static_cast<i64>(WG[b][r]) * act[r], W_HEAD_ACC);
            dz[b] = ACCORD_W(sat(rne_shift(s, S_OUT), OUT_BITS), W_DZ);
            const bool last = r == DM - 1;
            r = last ? 0 : r + 1;
            b += last ? 1 : 0;
        }
    }
};

inline bool range_ok(const i64 dz[NCLS]) {
    bool ok = true;
    for (int b = 0; b < NCLS; ++b) {
        ACCORD_PIPELINE
        const i64 v = dz[b] < 0 ? -dz[b] : dz[b];
        if (v > OUT_RANGE) ok = false;
    }
    return ok;
}

}  // namespace accord
