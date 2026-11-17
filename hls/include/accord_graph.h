// Integer relation messages and the graph correction, Eq. (3) (accord/graph_int.py).
#pragma once
#include "accord_types.h"

namespace accord {

constexpr int OUT_BITS = 32;  // width of the logit-correction word

// Q_msg(g_ij 2^kappa_ij B_beta p_j) for one granted relation (i <- j).
inline void relation_message(int i, int j, const i32 p_row[DC], i64 out[DM]) {
    const int beta = BETA[i][j];
    const i64 mult = static_cast<i64>(GATE[i][j]) << KAPPA[i][j];
    for (int r = 0; r < DM; ++r) {
        i64 v = 0;
        for (int c = 0; c < DC; ++c) v += static_cast<i64>(BMAT[beta][r][c]) * p_row[c];
        out[r] = rne_shift(v * mult, S_MSG);
    }
}

// m_i for the committed neighbours of destination i (token ids), saturated to the shadow width.
inline void dest_message(int i, const int* members, int nmem, const i32 P[N][DC], i64 out[DM]) {
    i64 s[DM] = {0};
    for (int m = 0; m < nmem; ++m) {
        i64 msg[DM];
        relation_message(i, members[m], P[members[m]], msg);
        for (int r = 0; r < DM; ++r) s[r] += msg[r];
    }
    for (int r = 0; r < DM; ++r) out[r] = sat(s[r], SHADOW_BITS);
}

// dz_G from the per-destination messages M (rows of non-committed destinations are zero).
inline void correction(const i64 M[N][DM], i64 dz[NCLS]) {
    i64 act[DM];
    for (int r = 0; r < DM; ++r) {
        i64 s = 0;
        for (int i = 0; i < N; ++i) s += M[i][r];
        const i64 pooled = rne_div(s, N);
        act[r] = pooled > 0 ? pooled : 0;   // rho = ReLU (L_rho = 1)
    }
    for (int b = 0; b < NCLS; ++b) {
        i64 s = 0;
        for (int r = 0; r < DM; ++r) s += static_cast<i64>(WG[b][r]) * act[r];
        dz[b] = sat(rne_shift(s, S_OUT), OUT_BITS);
    }
}

inline bool range_ok(const i64 dz[NCLS]) {
    for (int b = 0; b < NCLS; ++b) {
        const i64 v = dz[b] < 0 ? -dz[b] : dz[b];
        if (v > OUT_RANGE) return false;
    }
    return true;
}

}  // namespace accord
