// Omission-bounded 2 -> 1 rescue, Eqs. (12)-(13) (accord/rescue.py). Exact integer arithmetic.
#pragma once
#include "accord_hls.h"
#include "accord_policy.h"

namespace accord {

// Bits of a signed word that holds 0 .. most.
constexpr int signed_bits(i64 most) { return most == 0 ? 1 : 1 + signed_bits(most >> 1); }

// |WG[a] - WG[b]|_1 for every class b: how far a unit of omitted message can move the margin of a over b.
constexpr int W_DISTANCE = signed_bits(255 * DM);
inline void head_distance(int a, i64 l1[NCLS]) {
    i32 s = 0;
    int b = 0, c = 0;
channels:
    for (int n = 0; n < NCLS * (DM / LANES); ++n) {        // four channels of a class per cycle
        ACCORD_PIPELINE
        const u32 wa = WG4.w[a][c], wb = WG4.w[b][c];
        i32 four = 0;
        ACCORD_LANES
        for (int l = 0; l < LANES; ++l) {
            ACCORD_UNROLL
            const i32 d = static_cast<i32>(lane(wa, l)) - static_cast<i32>(lane(wb, l));
            four += d < 0 ? -d : d;
        }
        s = static_cast<i32>(ACCORD_W((c == 0 ? 0 : s) + four, W_DISTANCE));
        l1[b] = s;                                         // the last value stays
        const bool last = c == DM / LANES - 1;
        c = last ? 0 : c + 1;
        b += last ? 1 : 0;
    }
}

constexpr i64 omega_bar_sum() {
    i64 s = 0;
    for (int i = 0; i < N; ++i) s += OMEGA_BAR[i];
    return s;
}
constexpr i64 omega_sum() {
    i64 s = 0;
    for (int i = 0; i < N; ++i) s += OMEGA[i];
    return s;
}
static_assert(omega_bar_sum() <= INT32_MAX && omega_sum() <= INT32_MAX, "a sum of omission bounds is a 32-bit word");

// Omega_{a,b} of Eq. (12) for a total omitted-message bound sum_omega; l1 is the head distance of a and b.
// The sum is narrowed first: for an N that is no power of two this is a divider, and of 32 bits, not of 64. Both factors of the
// product are small, and where a tool knows that, one multiplier forms it.
constexpr int W_OMITTED = signed_bits((omega_sum() > omega_bar_sum() ? omega_sum() : omega_bar_sum()) / N + 2);      // of a sum, pooled
inline i64 omega_bound(i64 l1, i64 sum_omega) {
    const i64 pooled = ACCORD_W(ceil_div(static_cast<i32>(ACCORD_W(sum_omega, 32)), N) + 1, W_OMITTED);
    return ceil_div(ACCORD_W(l1, W_DISTANCE) * pooled * L_RHO, static_cast<i64>(1) << S_OUT) + 2;
}

// What Eq. (13) needs of a frame besides its base logits: the winner, its logit and the head distances. They depend on the
// base logits alone, so they are computed once per frame and serve every question asked about it.
struct OmissionTest {
    i64 l1[NCLS];
    i64 za;
    int a;
    ACCORD_INLINE void init(const i64 z[NCLS]) {
        const Ranking r = ranked(z);
        a = r.a;
        za = r.za;
        head_distance(a, l1);
    }
    // Eq. (13): the winner stays the winner when the rescued destinations omit a total bound sum_rescued. The margin over a
    // rival, less the bound of what the whole graph can add to it, has to exceed the bound of what was omitted
    ACCORD_INLINE bool keeps(const i64 z[NCLS], i64 sum_rescued) const {
        constexpr i64 ALL = omega_bar_sum();
        const int winner = a;
        const i64 top = za;
        bool ok = true;
    rivals:
        for (int c = 0; c < NCLS; ++c) {
            ACCORD_PIPELINE
            const i64 l = l1[c], slack = (top - z[c]) - omega_bound(l, ALL);
            ok = ok & ((c == winner) | (slack > omega_bound(l, sum_rescued)));
        }
        return ok;
    }
};

// Eq. (13) for a frame with base logits z whose rescued destinations omit total bound sum_rescued.
inline bool rescue_predicate(const i64 z[NCLS], i64 sum_rescued) {
    OmissionTest t;
    t.init(z);
    return t.keeps(z, sum_rescued);
}

// Running omission budget of one frame; the sidecar and the checker each keep their own. The frame's part of
// the test is computed when the first question comes: most frames ask none.
struct RescueBudget {
    i64 z[NCLS];
    i64 total;
    OmissionTest test;
    bool ready;
    void init(const i64 zB[NCLS]) {
        for (int c = 0; c < NCLS; ++c) z[c] = zB[c];
        total = 0;
        ready = false;
    }
    bool would_admit(int dest) {
        if (!ready) { test.init(z); ready = true; }
        return test.keeps(z, total + OMEGA[dest]);
    }
    bool admit(int dest) {
        if (!would_admit(dest)) return false;
        total += OMEGA[dest];
        return true;
    }
};

}  // namespace accord
