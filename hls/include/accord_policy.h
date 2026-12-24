// Exit test and degree LUT (accord/policy.py).
#pragma once
#include "accord_hls.h"
#include "accord_types.h"

namespace accord {

// Winner a = argmax z and rival b = argmax_{c != a} z, ties to the smaller class index, from the logits as they come, one
// after the other: the classes seen before a new winner hold nothing above the old one, which so becomes the rival.
struct Ranking {
    int a = 0, b = 0, seen = 0;
    i64 za = 0, zb = 0;
    void offer(int c, i64 z) {
        const bool top = (seen == 0) | (z > za);
        const bool next = (!top) & ((seen == 1) | (z > zb));
        zb = top ? za : (next ? z : zb);
        b = top ? a : (next ? c : b);
        za = top ? z : za;
        a = top ? c : a;
        seen = seen < 2 ? seen + 1 : seen;
    }
    i64 margin() const { return za - zb; }
};
inline Ranking ranked(const i64 z[NCLS]) {
    Ranking r;
classes:
    for (int c = 0; c < NCLS; ++c) {
        ACCORD_PIPELINE
        r.offer(c, z[c]);
    }
    return r;
}

inline bool exits(const Ranking& r) { return r.margin() >= THETA_EXIT; }
inline bool exit_test(const i64 z[NCLS]) { return exits(ranked(z)); }

// Requested degree of destination i, R_i = L(a, b*, gamma_i, pi_i, tau_i); zero for an exiting frame.
inline int request(const Ranking& r, int i) {
    return exits(r) ? 0 : static_cast<int>(LUT[r.a][r.b][GAMMA[i]][PI_CLASS[i]][TAU[i]]);
}
inline void requests(const Ranking& r, int R[N]) {
destinations:
    for (int i = 0; i < N; ++i) {
        ACCORD_PIPELINE
        R[i] = request(r, i);
    }
}
inline void requests(const i64 z[NCLS], int R[N]) { requests(ranked(z), R); }

}  // namespace accord
