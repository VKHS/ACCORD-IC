// Bit-plane interval certification and CA-ARCS, the untrusted sidecar's side
// (accord/certify.py: Eqs. 4-7, Algorithm 1). Nothing here is trusted: the checker recomputes
// every bound it relies on from the canonical evidence and does not include this header.
//
// What the hardware does differently from the text of Algorithm 1, with the same result:
//
//   - A revealed plane changes the bounds of the candidate it belongs to, and of the others only if it was a
//     new query plane as well. Only the bounds that changed are computed again, not those of the whole pool.
//   - The two best candidates come out of one pass over the pool. The best one alone, which the 2 -> 1 rescue
//     asks for, is the first of them.
//   - The words that agree with what is known of a word have the sign of its q6 code, so each bound of a
//     product of two intervals is one product of their ends, chosen by the signs: two multipliers, not four.
//   - The state in which the loop stops has been evaluated already; it is not evaluated once more.
#pragma once
#include "accord_hls.h"
#include "accord_types.h"
#include "accord_witness.h"

#include <type_traits>

namespace accord {

static_assert(W_SCORE_ACC <= 32, "scores, their sums and their bounds are 32-bit words at most");
static_assert(RMAX == 2 && NCAND <= 32, "the pool pass keeps the two best candidates; one bit per candidate");

enum Scheduler : int { SCHED_GAP = 0, SCHED_LEVEL = 1 };

// The score words of the evidence as the certifier reads them, four coordinates of q and of k every second cycle.
inline void gather_scores(const Evidence& ev, Scores& s) {
tokens:
    for (int i = 0; i < N; ++i) {
    groups:
        for (int x = 0; x < SCORE_WORDS; ++x) {
            ACCORD_PIPELINE2
            u64 q = 0, k = 0;
            ACCORD_LANES
            for (int l = 0; l < LANES; ++l) {
                ACCORD_UNROLL
                q |= static_cast<u64>(field16(ev.q[i][LANES * x + l])) << (16 * l);
                k |= static_cast<u64>(field16(ev.k[i][LANES * x + l])) << (16 * l);
            }
            s.w[QUERY][i][x] = q;
            s.w[KEY][i][x] = k;
        }
    }
}
inline int prefix_mask(int t) { return ((1 << t) - 1) << (DB - t); }

// The pool of a destination is every token but itself, in token order: slot -> token.
inline int pool_token(int dest, int slot) { return slot < dest ? slot : slot + 1; }

// [lo, hi] of word x when only the residual planes in mask are known. Both are q10 words.
inline void lo_hi(i64 x, int mask, i64& lo, i64& hi) {
    const i64 full = (static_cast<i64>(1) << DB) - 1;
    const i64 r = x & full;
    lo = ACCORD_W((x - r) + (r & mask), BR);
    hi = ACCORD_W(lo + (full & ~static_cast<i64>(mask)), BR);
}

// Eq. (5) for the candidates listed in slots[0..n-1], or for the whole pool: their bounds with tq planes of the
// query and tc of their keys known. Four coordinates per cycle, one candidate after the other.
inline void refresh(const Scores& s, int dest, int tq, const int tc[NCAND], const int slots[NCAND], int n, bool whole_pool,
                    i32 L[NCAND], i32 U[NCAND]) {
    const int qm = prefix_mask(tq);
    const int count = whole_pool ? NCAND : n;
    i32 lo = 0, hi = 0;
    int e = 0, x = 0;
coordinates:
    for (int t = 0; t < count * SCORE_WORDS; ++t) {
        ACCORD_PIPELINE
        const int listed = slots[e];
        const int c = whole_pool ? e : listed;
        const int j = pool_token(dest, c);
        const int km = prefix_mask(tc[c]);
        const u64 qw = s.w[QUERY][dest][x], kw = s.w[KEY][j][x];
        i32 pl = 0, ph = 0;
        ACCORD_LANES
        for (int l = 0; l < LANES; ++l) {
            ACCORD_UNROLL
            i64 ql, qh, kl, kh;
            lo_hi(coordinate(qw, l), qm, ql, qh);
            lo_hi(coordinate(kw, l), km, kl, kh);
            const bool qn = ql < 0, kn = kl < 0;            // the sign of the code is the sign of the whole interval
            pl += static_cast<i32>((kn ? qh : ql) * (qn ? kh : kl));
            ph += static_cast<i32>((kn ? ql : qh) * (qn ? kl : kh));
        }
        const i32 bias = BIAS[dest][j];
        lo = static_cast<i32>(ACCORD_W((x == 0 ? bias : lo) + pl, W_SCORE_ACC));
        hi = static_cast<i32>(ACCORD_W((x == 0 ? bias : hi) + ph, W_SCORE_ACC));
        L[c] = static_cast<i32>(ACCORD_W(rne_shift(lo, SIGMA), W_SCORE));   // the last value stays
        U[c] = static_cast<i32>(ACCORD_W(rne_shift(hi, SIGMA), W_SCORE));
        const bool last = x == SCORE_WORDS - 1;
        x = last ? 0 : x + 1;
        e += last ? 1 : 0;
    }
}

// Proposal scores from the q6 codes alone, for the whole pool.
inline void q6_scores(const Scores& sc, int dest, i32 s[NCAND]) {
    i32 acc = 0;
    int c = 0, x = 0;
codes:
    for (int t = 0; t < NCAND * SCORE_WORDS; ++t) {
        ACCORD_PIPELINE
        const int j = pool_token(dest, c);
        const u64 qw = sc.w[QUERY][dest][x], kw = sc.w[KEY][j][x];
        i32 p = 0;
        ACCORD_LANES
        for (int l = 0; l < LANES; ++l) {
            ACCORD_UNROLL
            p += static_cast<i32>(ACCORD_W(coordinate(qw, l) >> DB, BP) * ACCORD_W(coordinate(kw, l) >> DB, BP));
        }
        const i64 bias = BIAS[dest][j];
        acc = static_cast<i32>(ACCORD_W((x == 0 ? 0 : acc) + p, W_SCORE_ACC));
        s[c] = static_cast<i32>(ACCORD_W(rne_shift(static_cast<i64>(acc) * (static_cast<i64>(1) << (2 * DB)) + bias, SIGMA), W_SCORE));
        const bool last = x == SCORE_WORDS - 1;
        x = last ? 0 : x + 1;
        c += last ? 1 : 0;
    }
}

constexpr int bits_for(int n) { return n <= 1 ? 0 : 1 + bits_for((n + 1) / 2); }
constexpr int RANK_BITS = bits_for(N);                  // a tie rank or a slot

// The two best candidates in the fixed total order: the larger key, then the smaller tie rank, then the smaller
// slot. The three are one word, so the order is one comparison, and two comparisons and a shift place a candidate.
struct Best {
    static constexpr i64 LOW = (static_cast<i64>(1) << RANK_BITS) - 1;
    static constexpr int W = W_SCORE + 1 + 2 * RANK_BITS;
    typedef typename std::conditional<(W <= 32), i32, i64>::type word_type;
    word_type first = static_cast<word_type>(-(static_cast<i64>(1) << (W - 1))), second = first;      // below every candidate
    void offer(int s, i32 key, i32 tie) {
        const word_type word = static_cast<word_type>(ACCORD_W(static_cast<i64>(key) * (static_cast<i64>(1) << (2 * RANK_BITS))
                                                               + ((LOW - tie) << RANK_BITS) + (LOW - s), W));
        const bool top = word > first, next = word > second;
        second = top ? first : (next ? word : second);
        first = top ? word : first;
    }
    int slot(int m) const { return static_cast<int>(LOW - ((m == 0 ? first : second) & LOW)); }
};

// Eq. (6) with the per-pair tie rule for the first nP slots of P; strict is Eq. (6) alone.
inline void closes(const i32 L[NCAND], const i32 U[NCAND], const i32 tie[NCAND], const int P[RMAX], int nP,
                   bool& ok, bool& strict) {
    i32 lm[RMAX], um[RMAX];
    i32 tm[RMAX];
members:
    for (int m = 0; m < RMAX; ++m) { lm[m] = L[P[m]]; um[m] = U[P[m]]; tm[m] = tie[P[m]]; }
    bool all = true, all_strict = true;
others:
    for (int k = 0; k < NCAND; ++k) {
        ACCORD_PIPELINE
        const i32 lk = L[k], uk = U[k];
        const i32 tk = tie[k];
        const bool member = (k == P[0]) | ((nP > 1) & (k == P[1]));
    each:
        ACCORD_LANES
        for (int m = 0; m < RMAX; ++m) {
            ACCORD_UNROLL
            const bool sp = lm[m] > uk;
            const bool tp = (lm[m] == uk) & (lm[m] == um[m]) & (lk == uk) & (tm[m] < tk);
            const bool idle = member | (m >= nP);
            all_strict = all_strict & (idle | sp);
            all = all & (idle | sp | tp);
        }
    }
    ok = all;
    strict = all_strict;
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

// Algorithm 1 for destination dest. slack < 0: unlimited candidate-plane transactions.
inline ArcsResult ca_arcs(const Scores& sc, int dest, int R, i64 slack, int scheduler, bool rescue_ok) {
    i32 L[NCAND], U[NCAND], s6[NCAND];
    i32 tie[NCAND];
    int tc[NCAND];
    int stale[NCAND];                                   // the candidates whose bounds have to be computed again
    int n_stale = 0;
    bool whole_pool = true;                             // all of them
pool:
    for (int c = 0; c < NCAND; ++c) {
        ACCORD_PIPELINE
        tie[c] = TIE_RANK[pool_token(dest, c)];
        tc[c] = 0;
    }
    int tq = 0, steps = 0;
    i64 W = 0, WQ = 0;
    Best mid;                                           // the two best by interval midpoint: the only set that can close
    bool ok = false, strict = false;
steps:
    for (int iter = 0; iter <= NCAND * DB; ++iter) {    // every step reveals a plane: NCAND * DB at most
        refresh(sc, dest, tq, tc, stale, n_stale, whole_pool, L, U);
        mid = Best();
    rank:
        for (int c = 0; c < NCAND; ++c) {
            ACCORD_PIPELINE
            mid.offer(c, static_cast<i32>(ACCORD_W(static_cast<i64>(L[c]) + U[c], W_SCORE + 1)), tie[c]);
        }
        const int top[RMAX] = {mid.slot(0), mid.slot(1)};
        closes(L, U, tie, top, R, ok, strict);
        if (ok || (slack >= 0 && W >= slack)) break;

        Best P = mid;                                   // what the next planes are measured against:
        if (W == 0) {                                   // before anything is revealed, the NRE's q6 proposal
            P = Best();
            q6_scores(sc, dest, s6);
        propose:
            for (int c = 0; c < NCAND; ++c) {
                ACCORD_PIPELINE
                P.offer(c, s6[c], tie[c]);
            }
        }
        const int p0 = P.slot(0), p1 = R > 1 ? P.slot(1) : p0;
        i32 min_lp = 0, max_uo = 0;                     // the smallest L inside P and the largest U outside
        bool fp = true, fo = true;
    frontier:
        for (int c = 0; c < NCAND; ++c) {
            ACCORD_PIPELINE
            const bool inP = (c == p0) | (c == p1);
            const i32 lc = L[c], uc = U[c];
            min_lp = (inP & (fp | (lc < min_lp))) ? lc : min_lp;
            max_uo = (inP | !(fo | (uc > max_uo))) ? max_uo : uc;
            fp = fp & (!inP);
            fo = fo & inP;
        }
        // gap gain of the next plane of each candidate (0 when nothing is gained): the scheduler takes the
        // highest gain, the first slot on ties, or every ambiguous candidate of the lowest level
        i32 g_best = 0;
        int c_best = -1, t_min = DB + 1;
        u32 gain = 0;                                   // bit c: the next plane of candidate c gains something
    gains:
        for (int c = 0; c < NCAND; ++c) {
            ACCORD_PIPELINE
            const bool inP = (c == p0) | (c == p1);
            const i32 lc = L[c], uc = U[c];
            const i32 over = inP ? max_uo - lc + 1 : uc - min_lp + 1;         // how far it reaches past the frontier
            const int depth = tc[c];
            const i32 g = ((over > 0) & (depth < DB)) ? over : 0;
            gain |= static_cast<u32>(g > 0) << c;
            c_best = g > g_best ? c : c_best;
            t_min = ((g > 0) & (depth < t_min)) ? depth : t_min;
            g_best = g > g_best ? g : g_best;
        }
        if (c_best < 0) break;                          // nothing is left to gain
        whole_pool = false;
        n_stale = 0;
        const bool one = scheduler == SCHED_GAP;
    reveal:
        for (int c = one ? c_best : 0; c < (one ? c_best + 1 : NCAND); ++c) {
            if (!one && !(((gain >> c) & 1u) != 0 && tc[c] == t_min)) continue;
            if (slack >= 0 && W >= slack) break;
            tc[c] += 1;
            W += 1;
            stale[n_stale++] = c;
            if (tq < tc[c]) { tq += 1; WQ += 1; whole_pool = true; }        // a new query plane moves every bound
        }
        steps += 1;
    }

    ArcsResult res{};
    if (ok) {
        for (int m = 0; m < R; ++m) res.members[m] = mid.slot(m);
        res.nmem = R; res.r_claim = R; res.tie_claim = !strict;
    } else if (R == 2 && rescue_ok) {
        bool ok1, strict1;
        const int top[RMAX] = {mid.slot(0), mid.slot(1)};
        closes(L, U, tie, top, 1, ok1, strict1);
        if (ok1) {
            res.members[0] = top[0];
            res.nmem = 1; res.r_claim = 1; res.tie_claim = !strict1; res.rescue = true;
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
