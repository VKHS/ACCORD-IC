// Omission-bounded 2 -> 1 rescue, Eqs. (12)-(13) (accord/rescue.py). Exact integer arithmetic.
#pragma once
#include "accord_policy.h"

namespace accord {

// Omega_{a,b} for every class b, for a total omitted-message bound sum_omega.
inline void omega_bound(int a, i64 sum_omega, i64 out[NCLS]) {
    const i64 pooled = ceil_div(sum_omega, N) + 1;
    for (int b = 0; b < NCLS; ++b) {
        i64 l1 = 0;
        for (int m = 0; m < DM; ++m) {
            const i64 d = static_cast<i64>(WG[a][m]) - WG[b][m];
            l1 += d < 0 ? -d : d;
        }
        out[b] = ceil_div(l1 * L_RHO * pooled, static_cast<i64>(1) << S_OUT) + 2;
    }
}

inline i64 omega_bar_sum() {
    i64 s = 0;
    for (int i = 0; i < N; ++i) s += OMEGA_BAR[i];
    return s;
}

// Eq. (13) for a frame with base logits z whose rescued destinations omit total bound sum_rescued.
inline bool rescue_predicate(const i64 z[NCLS], i64 sum_rescued) {
    int a, b; i64 m;
    winner_rival(z, a, b, m);
    i64 all_bound[NCLS], need[NCLS];
    omega_bound(a, omega_bar_sum(), all_bound);
    omega_bound(a, sum_rescued, need);
    for (int c = 0; c < NCLS; ++c) {
        if (c == a) continue;
        if (!((z[a] - z[c]) - all_bound[c] > need[c])) return false;
    }
    return true;
}

// Running omission budget of one frame; the sidecar and the checker each keep their own.
struct RescueBudget {
    i64 z[NCLS];
    i64 total;
    void init(const i64 zB[NCLS]) {
        for (int c = 0; c < NCLS; ++c) z[c] = zB[c];
        total = 0;
    }
    bool would_admit(int dest) const { return rescue_predicate(z, total + OMEGA[dest]); }
    bool admit(int dest) {
        if (!would_admit(dest)) return false;
        total += OMEGA[dest];
        return true;
    }
};

}  // namespace accord
