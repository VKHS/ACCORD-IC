// Exit test and degree LUT (accord/policy.py).
#pragma once
#include "accord_types.h"

namespace accord {

// Winner a = argmax z, rival b = argmax_{b != a} z (ties to the smaller class index), margin.
inline void winner_rival(const i64 z[NCLS], int& a, int& b, i64& margin) {
    a = 0;
    for (int c = 1; c < NCLS; ++c) if (z[c] > z[a]) a = c;
    b = (a == 0) ? 1 : 0;
    for (int c = 0; c < NCLS; ++c) if (c != a && z[c] > z[b]) b = c;
    margin = z[a] - z[b];
}

inline bool exit_test(const i64 z[NCLS]) {
    int a, b; i64 m;
    winner_rival(z, a, b, m);
    return m >= THETA_EXIT;
}

// Requested degree per destination; all zero for an exiting frame.
inline void requests(const i64 z[NCLS], int R[N]) {
    int a, b; i64 m;
    winner_rival(z, a, b, m);
    for (int i = 0; i < N; ++i) R[i] = (m >= THETA_EXIT) ? 0 : LUT[a][b][DEST_GROUP[i]];
}

}  // namespace accord
