// Integer relation messages and the graph correction, Eq. (3) (accord/graph_int.py).
//
// One granted relation costs DM * DC / 16 cycles (36 at the anchor): two channels at a time, eight payload bytes per cycle,
// on eight multipliers. The message of a destination goes into a running sum per channel as soon as it is complete: the
// correction needs the sum over the destinations, not the messages one by one.
#pragma once
#include "accord_hls.h"
#include "accord_types.h"

namespace accord {

constexpr int OUT_BITS = 32;  // width of the logit-correction word
static_assert(W_DEST_SUM <= 32 && W_POOL_SUM <= 32 && W_POOLED <= 32, "messages and their sums are 32-bit words at most");

// The message of destination i from the payload rows of its one or two granted neighbours: the sum of the relation
// messages Q_msg(g_ij 2^kappa_ij B_beta p_j), saturated to the shadow width. Two channels per word, the even one first.
template <int WORDS>
inline void destination_message(int i, const int members[RMAX], int nmem, const u64 rows[N][WORDS], u64 out[PAIRS]) {
    static_assert(RMAX == 2 && WORDS >= ROW_WORDS, "one or two neighbours, whole payload rows");
    const int j0 = members[0], j1 = nmem > 1 ? members[1] : members[0];
    const int basis0 = BETA[i][j0] * PAIRS, basis1 = BETA[i][j1] * PAIRS;
    const i64 mult0 = static_cast<i64>(GATE[i][j0]) << KAPPA[i][j0], mult1 = static_cast<i64>(GATE[i][j1]) << KAPPA[i][j1];
    int r = 0, m = 0, c = 0;
    i64 va = 0, vb = 0, sa = 0, sb = 0;
products:
    for (int n = 0; n < PAIRS * ROW_WORDS * nmem; ++n) {
        ACCORD_PIPELINE
        const u64 x = rows[m == 0 ? j0 : j1][c];
        const int row = (m == 0 ? basis0 : basis1) + r;
        const i64 mult = m == 0 ? mult0 : mult1;
        i32 pa, pb;
        paired_products(BASIS_EVEN.w[row][c], BASIS_ODD.w[row][c], x, pa, pb);
        va = ACCORD_W((c == 0 ? static_cast<i64>(0) : va) + pa, W_MSG_ACC);
        vb = ACCORD_W((c == 0 ? static_cast<i64>(0) : vb) + pb, W_MSG_ACC);
        const bool whole = c == ROW_WORDS - 1;                                    // a relation message is complete
        const i64 ra = ACCORD_W(rne_shift(ACCORD_W(va * mult, W_MSG_SCALED), S_MSG), W_MSG);
        const i64 rb = ACCORD_W(rne_shift(ACCORD_W(vb * mult, W_MSG_SCALED), S_MSG), W_MSG);
        const i64 ma = whole ? ra : static_cast<i64>(0), mb = whole ? rb : static_cast<i64>(0);
        const bool fresh = (m == 0) & (c == 0);
        sa = ACCORD_W((fresh ? static_cast<i64>(0) : sa) + ma, W_DEST_SUM);
        sb = ACCORD_W((fresh ? static_cast<i64>(0) : sb) + mb, W_DEST_SUM);
        out[r] = two(sat(sa, SHADOW_BITS), sat(sb, SHADOW_BITS));                 // the last value stays
        const bool done = whole & (m == nmem - 1);
        c = whole ? 0 : c + 1;
        m = done ? 0 : (whole ? m + 1 : m);
        r += done ? 1 : 0;
    }
}

// The shadow state of a frame: the sum per channel of the finished destination messages. No port reads it.
struct Shadow {
    u64 pool[PAIRS];                                       // two channels per word
    bool empty;                                            // nothing of this frame is in it yet

    void clear() { empty = true; }                         // the first message overwrites what is there
    void add(const u64 message[PAIRS]) {
        const bool fresh = empty;
    channels:
        for (int r = 0; r < PAIRS; ++r) {
            ACCORD_PIPELINE
            const u64 m = message[r], before = pool[r];
            const i64 even = (fresh ? static_cast<i64>(0) : static_cast<i64>(first(before))) + first(m);
            const i64 odd = (fresh ? static_cast<i64>(0) : static_cast<i64>(second(before))) + second(m);
            pool[r] = two(ACCORD_W(even, W_POOL_SUM), ACCORD_W(odd, W_POOL_SUM));
        }
        empty = false;
    }
    // dz_G from the finished messages (destinations without a grant contribute zero), and RangeOK: no class is
    // moved by more than the contract allows
    bool correction(i64 dz[NCLS]) const {
        u64 act[PAIRS];
    pooling:
        for (int r = 0; r < PAIRS; ++r) {
            ACCORD_PIPELINE
            const u64 before = pool[r], sum = empty ? 0 : before;
            const i64 even = ACCORD_W(rne_div(first(sum), N), W_POOLED), odd = ACCORD_W(rne_div(second(sum), N), W_POOLED);
            act[r] = two(even > 0 ? even : 0, odd > 0 ? odd : 0);                 // rho = ReLU (L_rho = 1)
        }
        i64 s = 0;
        int b = 0, c = 0;
        bool in_range = true;
    head:
        for (int n = 0; n < NCLS * (DM / LANES); ++n) {                           // four channels of a class per cycle
            ACCORD_PIPELINE
            const u64 x = act[2 * c], y = act[2 * c + 1];
            const u32 w = WG4.w[b][c];
            const i64 p = lane(w, 0) * first(x) + lane(w, 1) * second(x) + lane(w, 2) * first(y) + lane(w, 3) * second(y);
            s = ACCORD_W((c == 0 ? static_cast<i64>(0) : s) + p, W_HEAD_ACC);
            const i64 v = ACCORD_W(sat(rne_shift(s, S_OUT), OUT_BITS), W_DZ);
            const bool last = c == DM / LANES - 1;
            dz[b] = v;                                                            // the last value stays
            in_range = in_range & ((!last) | ((v <= OUT_RANGE) & (v >= -OUT_RANGE)));
            c = last ? 0 : c + 1;
            b += last ? 1 : 0;
        }
        return in_range;
    }
};

}  // namespace accord
