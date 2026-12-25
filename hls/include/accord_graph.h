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

// Words of the head's table that are read in a cycle: eight channels of a class where the number of channels allows it, else four.
constexpr int HEAD_WORDS = DM % (2 * LANES) == 0 ? 2 : 1;
// Four channels of a class: a word of the table and two of the channels, which have W_POOLED bits each.
inline i64 head_products(u32 w, u64 x, u64 y) {
    return lane(w, 0) * ACCORD_W(first(x), W_POOLED) + lane(w, 1) * ACCORD_W(second(x), W_POOLED)
           + lane(w, 2) * ACCORD_W(first(y), W_POOLED) + lane(w, 3) * ACCORD_W(second(y), W_POOLED);
}

// The shadow state of a frame: the sum per channel of the finished destination messages. No port reads it.
struct Shadow {
    // words of the sum that one pass of add() brings up to date. They are read and written in the same memory, so a pass begins a
    // few cycles after the one before, whatever it does
    static constexpr int AT_ONCE = PAIRS % 4 == 0 ? 4 : 2;
    u64 pool[PAIRS];                                       // two channels per word
    bool empty;                                            // nothing of this frame is in it yet

    void clear() { empty = true; }                         // the first message overwrites what is there
    void add(const u64 message[PAIRS]) {
        const bool fresh = empty;
    channels:
        for (int g = 0; g < PAIRS; g += AT_ONCE) {
            ACCORD_PIPELINE
            ACCORD_LANES
            for (int k = 0; k < AT_ONCE; ++k) {
                ACCORD_UNROLL
                const u64 m = message[g + k], before = pool[g + k];
                const i64 even = (fresh ? static_cast<i64>(0) : static_cast<i64>(first(before))) + first(m);
                const i64 odd = (fresh ? static_cast<i64>(0) : static_cast<i64>(second(before))) + second(m);
                pool[g + k] = two(ACCORD_W(even, W_POOL_SUM), ACCORD_W(odd, W_POOL_SUM));
            }
        }
        empty = false;
    }
    // dz_G from the finished messages (destinations without a grant contribute zero), and RangeOK: no class is
    // moved by more than the contract allows
    bool correction(i64 dz[NCLS]) const {
        u64 act[PAIRS], act_too[PAIRS];                                           // words 0, 1, 4, 5, ... and words 2, 3, 6, 7, ...
    pooling:
        for (int r = 0; r < PAIRS; ++r) {
            ACCORD_PIPELINE
            const u64 before = pool[r], sum = empty ? 0 : before;
            const i64 even = ACCORD_W(rne_div(first(sum), N), W_POOLED), odd = ACCORD_W(rne_div(second(sum), N), W_POOLED);
            const u64 v = two(even > 0 ? even : 0, odd > 0 ? odd : 0);            // rho = ReLU (L_rho = 1)
            const int group = r / 2, at = group / HEAD_WORDS * 2 + r % 2;
            if (group % HEAD_WORDS == 0) act[at] = v;
            if (group % HEAD_WORDS != 0) act_too[at] = v;
        }
        i64 s = 0;
        int b = 0, c = 0;
        bool in_range = true;
    head:
        for (int n = 0; n < NCLS * (DM / LANES / HEAD_WORDS); ++n) {
            ACCORD_PIPELINE
            i64 p = head_products(WG4.w[b][HEAD_WORDS * c], act[2 * c], act[2 * c + 1]);
            if constexpr (HEAD_WORDS == 2) p += head_products(WG4.w[b][HEAD_WORDS * c + 1], act_too[2 * c], act_too[2 * c + 1]);
            s = ACCORD_W((c == 0 ? static_cast<i64>(0) : s) + p, W_HEAD_ACC);
            const i64 v = ACCORD_W(sat(rne_shift(s, S_OUT), OUT_BITS), W_DZ);
            const bool last = c == DM / LANES / HEAD_WORDS - 1;
            dz[b] = v;                                                            // the last value stays
            in_range = in_range & ((!last) | ((v <= OUT_RANGE) & (v >= -OUT_RANGE)));
            c = last ? 0 : c + 1;
            b += last ? 1 : 0;
        }
        return in_range;
    }
};

}  // namespace accord
