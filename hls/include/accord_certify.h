// Bit-plane interval certification and CA-ARCS, the untrusted sidecar's side
// (accord/certify.py: Eqs. 4-7, Algorithm 1). Nothing here is trusted: the checker recomputes
// every bound it relies on from the canonical evidence and does not include this header.
#pragma once
#include "accord_types.h"
#include "accord_witness.h"

namespace accord {

enum Scheduler : int { SCHED_GAP = 0, SCHED_LEVEL = 1 };

inline int prefix_mask(int t) { return ((1 << t) - 1) << (DB - t); }

// [lo, hi] of word x when only the residual planes in mask are known.
inline void lo_hi(i64 x, int mask, i64& lo, i64& hi) {
    const i64 full = (static_cast<i64>(1) << DB) - 1;
    const i64 r = x & full;
    lo = (x - r) + (r & mask);
    hi = lo + (full & ~static_cast<i64>(mask));
}

// Eq. (5): [L_j, U_j] after tq query planes and tc[j] planes of candidate j.
inline void bounds(const word_t q[DS], const word_t K[NCAND][DS], const i64 bias[NCAND], int tq,
                   const int tc[NCAND], i64 L[NCAND], i64 U[NCAND]) {
    i64 ql[DS], qh[DS];
    for (int c = 0; c < DS; ++c) lo_hi(static_cast<i64>(q[c]), prefix_mask(tq), ql[c], qh[c]);
    for (int j = 0; j < NCAND; ++j) {
        i64 lo = bias[j], hi = bias[j];
        const int cm = prefix_mask(tc[j]);
        for (int c = 0; c < DS; ++c) {
            i64 kl, kh;
            lo_hi(static_cast<i64>(K[j][c]), cm, kl, kh);
            const i64 p1 = ql[c] * kl, p2 = ql[c] * kh, p3 = qh[c] * kl, p4 = qh[c] * kh;
            i64 mn = p1, mx = p1;
            if (p2 < mn) mn = p2;
            if (p2 > mx) mx = p2;
            if (p3 < mn) mn = p3;
            if (p3 > mx) mx = p3;
            if (p4 < mn) mn = p4;
            if (p4 > mx) mx = p4;
            lo += mn;
            hi += mx;
        }
        lo = ACCORD_W(lo, W_SCORE_ACC);
        hi = ACCORD_W(hi, W_SCORE_ACC);
        L[j] = ACCORD_W(rne_shift(lo, SIGMA), W_SCORE);
        U[j] = ACCORD_W(rne_shift(hi, SIGMA), W_SCORE);
    }
}

// Proposal scores from the q6 codes only.
inline void q6_scores(const word_t q[DS], const word_t K[NCAND][DS], const i64 bias[NCAND], i64 s[NCAND]) {
    for (int j = 0; j < NCAND; ++j) {
        i64 acc = 0;
        for (int c = 0; c < DS; ++c) acc += (static_cast<i64>(q[c]) >> DB) * (static_cast<i64>(K[j][c]) >> DB);   // q6 codes
        s[j] = rne_shift(acc * (static_cast<i64>(1) << (2 * DB)) + bias[j], SIGMA);
    }
}

// Top-R candidates by key (larger first), ties by the smaller tie rank, then the smaller slot.
inline void rank_top(const i64 key[NCAND], const i32 tie[NCAND], int R, int out[RMAX]) {
    bool used[NCAND] = {false};
    for (int r = 0; r < R; ++r) {
        int best = -1;
        for (int c = 0; c < NCAND; ++c) {
            if (used[c]) continue;
            if (best < 0 || key[c] > key[best] || (key[c] == key[best] && tie[c] < tie[best])) best = c;
        }
        used[best] = true;
        out[r] = best;
    }
}

// Proposal re-selected from the current bounds: top-R by interval midpoint (L + U).
inline void select(const i64 L[NCAND], const i64 U[NCAND], const i32 tie[NCAND], int R, int out[RMAX]) {
    i64 key[NCAND];
    for (int c = 0; c < NCAND; ++c) key[c] = L[c] + U[c];
    rank_top(key, tie, R, out);
}

// Eq. (6) with the per-pair tie rule; strict is Eq. (6) alone.
inline void closes(const i64 L[NCAND], const i64 U[NCAND], const i32 tie[NCAND], const int* P, int nP,
                   bool& ok, bool& strict) {
    bool inP[NCAND] = {false};
    for (int m = 0; m < nP; ++m) inP[P[m]] = true;
    ok = true;
    strict = true;
    for (int m = 0; m < nP; ++m) {
        const int j = P[m];
        for (int k = 0; k < NCAND; ++k) {
            if (inP[k]) continue;
            const bool sp = L[j] > U[k];
            const bool tp = (L[j] == U[k]) && (L[j] == U[j]) && (L[k] == U[k]) && (tie[j] < tie[k]);
            if (!sp) strict = false;
            if (!(sp || tp)) ok = false;
        }
    }
}

// Gap gain of revealing the next plane of each candidate (0 when nothing is gained).
inline void gains(const i64 L[NCAND], const i64 U[NCAND], const int* P, int nP, const int tc[NCAND],
                  i64 g[NCAND]) {
    bool inP[NCAND] = {false};
    for (int m = 0; m < nP; ++m) inP[P[m]] = true;
    i64 min_lp = 0, max_uo = 0;
    bool fp = true, fo = true;
    for (int c = 0; c < NCAND; ++c) {
        if (inP[c]) { if (fp || L[c] < min_lp) min_lp = L[c]; fp = false; }
        else        { if (fo || U[c] > max_uo) max_uo = U[c]; fo = false; }
    }
    for (int c = 0; c < NCAND; ++c) {
        g[c] = 0;
        if (inP[c] && L[c] <= max_uo) g[c] = max_uo - L[c] + 1;
        if (!inP[c] && U[c] >= min_lp) g[c] = U[c] - min_lp + 1;
        if (tc[c] >= DB) g[c] = 0;
    }
}

// Requests of one scheduling step; returns their number (0 when nothing is left to gain).
inline int next_requests(const i64 g[NCAND], const int tc[NCAND], int scheduler, int req[NCAND]) {
    bool any = false;
    for (int c = 0; c < NCAND; ++c) if (g[c] > 0) any = true;
    if (!any) return 0;
    if (scheduler == SCHED_GAP) {                       // highest gap gain, first slot on ties
        int best = -1;
        for (int c = 0; c < NCAND; ++c)
            if (g[c] > 0 && (best < 0 || g[c] > g[best])) best = c;
        req[0] = best;
        return 1;
    }
    int tmin = DB + 1;                                  // level: one plane for every ambiguous candidate
    for (int c = 0; c < NCAND; ++c) if (g[c] > 0 && tc[c] < tmin) tmin = tc[c];
    int n = 0;
    for (int c = 0; c < NCAND; ++c) if (g[c] > 0 && tc[c] == tmin) req[n++] = c;
    return n;
}

struct ArcsResult {
    int members[RMAX];
    int nmem;
    int r_claim;     // 0 (refused), R, or 1 after a 2 -> 1 rescue
    int tq;          // query planes disclosed: the stopping depth T_stop
    int tc[NCAND];
    bool tie_claim;
    bool rescue;
    i64 W;           // (candidate, plane) transactions
    i64 WQ;          // query-plane transactions
    int steps;
};

// Algorithm 1 for one destination. slack < 0: unlimited candidate-plane transactions.
inline ArcsResult ca_arcs(const word_t q[DS], const word_t K[NCAND][DS], const i64 bias[NCAND], const i32 tie[NCAND],
                          int R, i64 slack, int scheduler, bool rescue_ok) {
    ArcsResult res{};
    int tc[NCAND] = {0};
    int tq = 0, steps = 0;
    i64 W = 0, WQ = 0;
    i64 L[NCAND], U[NCAND];
    int Pm[RMAX];
    for (int iter = 0; iter <= NCAND * DB; ++iter) {   // every step reveals a plane: NCAND * DB at most
        bounds(q, K, bias, tq, tc, L, U);
        select(L, U, tie, R, Pm);
        bool ok, strict;
        closes(L, U, tie, Pm, R, ok, strict);
        if (ok || (slack >= 0 && W >= slack)) break;
        int P[RMAX];
        if (W == 0) {                                   // before anything is revealed: the NRE's q6 proposal
            i64 key[NCAND];
            q6_scores(q, K, bias, key);
            rank_top(key, tie, R, P);
        } else {
            for (int m = 0; m < R; ++m) P[m] = Pm[m];
        }
        i64 g[NCAND];
        gains(L, U, P, R, tc, g);
        int req[NCAND];
        const int nreq = next_requests(g, tc, scheduler, req);
        if (nreq == 0) break;
        for (int r = 0; r < nreq; ++r) {
            if (slack >= 0 && W >= slack) break;
            const int c = req[r];
            tc[c] += 1;
            W += 1;
            if (tq < tc[c]) { tq += 1; WQ += 1; }
        }
        steps += 1;
    }
    bounds(q, K, bias, tq, tc, L, U);
    select(L, U, tie, R, Pm);
    bool ok, strict;
    closes(L, U, tie, Pm, R, ok, strict);
    res.nmem = 0; res.r_claim = 0; res.tie_claim = false; res.rescue = false;
    if (ok) {
        for (int m = 0; m < R; ++m) res.members[res.nmem++] = Pm[m];
        res.r_claim = R; res.tie_claim = !strict;
    } else if (R == 2 && rescue_ok) {
        int P1[RMAX];
        select(L, U, tie, 1, P1);
        bool ok1, strict1;
        closes(L, U, tie, P1, 1, ok1, strict1);
        if (ok1) {
            res.members[res.nmem++] = P1[0];
            res.r_claim = 1; res.tie_claim = !strict1; res.rescue = true;
        }
    }
    res.tq = tq; res.W = W; res.WQ = WQ; res.steps = steps;
    for (int c = 0; c < NCAND; ++c) res.tc[c] = tc[c];
    return res;
}

// Package a CA-ARCS outcome as the witness handed to the checker.
inline Witness to_witness(i64 frame, i64 epoch, int dest, int r_req, const ArcsResult& r) {
    Witness w{};
    w.frame = frame; w.epoch = epoch; w.dest = dest; w.r_req = r_req; w.r_claim = r.r_claim;
    w.nmem = r.nmem;
    for (int m = 0; m < r.nmem; ++m) w.members[m] = r.members[m];
    w.qmask = prefix_mask(r.tq);
    for (int c = 0; c < NCAND; ++c) w.cmask[c] = prefix_mask(r.tc[c]);
    w.tie_claim = r.tie_claim; w.rescue = r.rescue;
    seal(w);
    return w;
}

}  // namespace accord
