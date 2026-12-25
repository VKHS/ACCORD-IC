// Bit-plane interval certification and CA-ARCS, the untrusted sidecar's side
// (accord/certify.py: Eqs. 4-7, Algorithm 1). Nothing here is trusted: the checker recomputes
// every bound it relies on from the canonical evidence and does not include this header.
//
// What the hardware does differently from the text of Algorithm 1, with the same result:
//
//   - A revealed plane changes the bounds of the candidate it belongs to, and of the others only if it was a
//     new query plane as well. Only the bounds that changed are computed again, not those of the whole pool.
//   - The two best candidates come out of one pass over the pool, and that pass is the one which computes the bounds when
//     it goes over the whole pool. The best one alone, which the 2 -> 1 rescue asks for, is the first of them.
//   - Closure and the frontier, the largest upper bound outside the proposed set, come out of one pass as well.
//   - The words that agree with what is known of a word have the sign of its q6 code, so each bound of a
//     product of two intervals is one product of their ends, chosen by the signs: two multipliers, not four.
//   - The state in which the loop stops has been evaluated already; it is not evaluated once more.
//
// A destination whose set closes on the q6 codes, as most do, so costs one pass over the pool at a candidate per
// DS / 4 cycles and one at a candidate per cycle.
#pragma once
#include "accord_hls.h"
#include "accord_rescue.h"
#include "accord_types.h"
#include "accord_witness.h"

#include <type_traits>

namespace accord {

static_assert(W_SCORE_ACC <= 32, "scores, their sums and their bounds are 32-bit words at most");
static_assert(RMAX == 2 && DB < 16, "the pool pass keeps the two best candidates; four bits hold a disclosure depth");

enum Scheduler : int { SCHED_GAP = 0, SCHED_LEVEL = 1 };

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

// The planes of the candidate keys disclosed so far. mask_in_pass(): what a pass over the candidates (refresh, below) knows of the one
// it is at, which is number e of the pool or an entry of the list of a shorter pass.
template <int POOL, bool AT_ONCE> struct DepthsOf;
struct Nothing {};                                          // where a claim's planes would be, if it is wanted without them
// A small pool: how many of each key, four bits per candidate in one word.
template <int POOL> struct DepthsOf<POOL, true> {
    u64 w = 0;
    void clear() { w = 0; }
    int of(int c) const { return static_cast<int>((w >> (4 * c)) & 15u); }
    void deepen(int c) { w += static_cast<u64>(1) << (4 * c); }
    int entry(int c) const { return c; }
    static int candidate(int entry) { return entry; }
    int mask_in_pass(bool, int, int, int c) const { return prefix_mask(of(c)); }
    void declare(PlanesOf<POOL, true>& planes) const {
        ACCORD_LANES
        for (int c = 0; c < POOL; ++c) {
            ACCORD_UNROLL
            planes.set(c, prefix_mask(of(c)));
        }
    }
};
// A large pool: the masks themselves, in the words in which a claim declares them. There is one such memory, for the destination that is
// being served; its claim is sent before the next one begins. An entry of the list brings its mask along, so that no pass has to read
// one memory after the other.
template <int POOL> struct DepthsOf<POOL, false> {
    static inline PlanesOf<POOL, false> known;
    void clear() {
    nothing_known:
        for (int n = 0; n < PlanesOf<POOL, false>::WORDS; ++n) {
            ACCORD_PIPELINE
            known.w[n] = 0;
        }
    }
    int of(int c) const {
        const int m = known.of(c);
        int t = 0;
        ACCORD_LANES
        for (int b = 0; b < DB; ++b) {
            ACCORD_UNROLL
            t += (m >> b) & 1;
        }
        return t;
    }
    void deepen(int c) { known.set(c, (known.of(c) >> 1) | (1 << (DB - 1))); }
    int entry(int c) const { return c | (known.of(c) << 8); }
    static int candidate(int entry) { return entry & 0xFF; }
    int mask_in_pass(bool whole_pool, int e, int entry, int) const {
        const int mask = known.of(e);
        return whole_pool ? mask : entry >> 8;
    }
    void declare(PlanesOf<POOL, false>& planes) const {
    declared:
        for (int n = 0; n < PlanesOf<POOL, false>::WORDS; ++n) {
            ACCORD_PIPELINE
            planes.w[n] = known.w[n];
        }
    }
    void declare(Nothing&) const {}
};
typedef DepthsOf<NCAND, SMALL_POOL> Depths;

constexpr int bits_for(int n) { return n <= 1 ? 0 : 1 + bits_for((n + 1) / 2); }
constexpr int RANK_BITS = bits_for(N);                  // a tie rank or a slot

// The two best candidates in the fixed total order: the larger key, then the smaller tie rank, which no two tokens share. Key
// and rank are one word, so the order is one comparison, and two comparisons and a shift place a candidate. Its slot goes along.
struct Best {
    static constexpr i64 LOW = (static_cast<i64>(1) << RANK_BITS) - 1;
    static constexpr int W = W_SCORE + 1 + RANK_BITS;
    typedef typename std::conditional<(W <= 32), i32, i64>::type word_type;
    static constexpr word_type NONE = static_cast<word_type>(-(static_cast<i64>(1) << (W - 1)));      // below every candidate
    word_type first = NONE, second = NONE;
    int at_first = 0, at_second = 0;
    // valid: slot s, with this key and tie rank, is a candidate; otherwise nothing changes
    void offer(bool valid, int s, i32 key, i32 tie) {
        const u64 low = static_cast<u64>((LOW ^ tie) & LOW);
        const word_type w = static_cast<word_type>(ACCORD_W(static_cast<i64>((static_cast<u64>(static_cast<i64>(key)) << RANK_BITS) | low), W));
        const bool top = valid & (w > first), next = valid & (w > second);
        second = top ? first : (next ? w : second);
        at_second = top ? at_first : (next ? s : at_second);
        first = top ? w : first;
        at_first = top ? s : at_first;
    }
    int slot(int m) const { return m == 0 ? at_first : at_second; }
};
// A bound out of its memory. It has W_SCORE bits, which a tool does not see in a word of 32.
inline i32 bound(const i32 of[NCAND], int c) { return static_cast<i32>(ACCORD_W(of[c], W_SCORE)); }
inline i32 midpoint(i32 lo, i32 hi) { return static_cast<i32>(ACCORD_W(static_cast<i64>(lo) + hi, W_SCORE + 1)); }

// Eq. (5) for the candidates listed in stale[0..n-1], or for the whole pool: their bounds with tq planes of the
// query and tc of their keys known. Four coordinates per cycle, one candidate after the other. Returns the two best by
// interval midpoint among the candidates it went over, which is what is asked for when it was the whole pool.
inline Best refresh(const Scores& s, int dest, int tq, const Depths& tc, const int stale[NCAND], int n, bool whole_pool,
                    i32 L[NCAND], i32 U[NCAND]) {
    const int qm = prefix_mask(tq);
    const int count = whole_pool ? NCAND : n;
    Best mid;
    i64 lo = 0, hi = 0;
    int e = 0, x = 0;
coordinates:
    for (int t = 0; t < count * SCORE_WORDS; ++t) {
        ACCORD_PIPELINE
        const int listed = stale[e], named = Depths::candidate(listed);
        const int c = whole_pool ? e : named;
        const int j = pool_token(dest, c);
        const int km = tc.mask_in_pass(whole_pool, e, listed, c);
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
        // the bias comes in behind the sums: what goes round from word to word is one addition
        const i64 bias = BIAS[dest][j];
        lo = ACCORD_W((x == 0 ? static_cast<i64>(0) : lo) + pl, W_SCORE_ACC);
        hi = ACCORD_W((x == 0 ? static_cast<i64>(0) : hi) + ph, W_SCORE_ACC);
        const i32 lc = static_cast<i32>(ACCORD_W(rne_shift(lo + bias, SIGMA), W_SCORE));
        const i32 uc = static_cast<i32>(ACCORD_W(rne_shift(hi + bias, SIGMA), W_SCORE));
        const bool last = x == SCORE_WORDS - 1;
        L[c] = lc;                                                          // the last value stays
        U[c] = uc;
        mid.offer(last, c, midpoint(lc, uc), TIE_RANK[j]);
        x = last ? 0 : x + 1;
        e += last ? 1 : 0;
    }
    return mid;
}

// The two best by interval midpoint of the whole pool.
inline Best rank_pool(int dest, const i32 L[NCAND], const i32 U[NCAND]) {
    Best mid;
rank:
    for (int c = 0; c < NCAND; ++c) {
        ACCORD_PIPELINE
        mid.offer(true, c, midpoint(bound(L, c), bound(U, c)), TIE_RANK[pool_token(dest, c)]);
    }
    return mid;
}

// The proposal of the NRE: the two best by the scores of the q6 codes alone. The scores first, their order after that: a
// destination that closes on its q6 codes never asks.
inline Best q6_proposal(const Scores& sc, int dest) {
    i32 S6[NCAND];                                      // a score is an interval of one point
    i64 acc = 0;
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
        acc = ACCORD_W((x == 0 ? static_cast<i64>(0) : acc) + p, W_SCORE_ACC);
        const i32 s = static_cast<i32>(ACCORD_W(rne_shift(acc * (static_cast<i64>(1) << (2 * DB)) + bias, SIGMA), W_SCORE));
        const bool last = x == SCORE_WORDS - 1;
        S6[c] = s;                                                          // the last value stays
        x = last ? 0 : x + 1;
        c += last ? 1 : 0;
    }
    return rank_pool(dest, S6, S6);
}

// A proposed set P, its first nP slots, against the rest of the pool: Eq. (6) with the per-pair tie rule (ok) and alone
// (strict), and the frontier, the smallest lower bound inside P and the largest upper bound outside.
struct Survey {
    bool ok, strict;
    i32 min_lp, max_uo;
};
inline Survey survey(int dest, const i32 L[NCAND], const i32 U[NCAND], int p0, int p1, int nP) {
    const bool pair = nP > 1;
    const int second = pair ? p1 : p0;
    const i32 la = bound(L, p0), ua = bound(U, p0), lb = bound(L, second), ub = bound(U, second);
    const i32 ta = TIE_RANK[pool_token(dest, p0)], tb = TIE_RANK[pool_token(dest, second)];
    bool all = true, all_strict = true;
    bool none = true;
    i32 most = 0;
others:
    for (int k = 0; k < NCAND; ++k) {
        ACCORD_PIPELINE
        const i32 lk = bound(L, k), uk = bound(U, k);
        const i32 tk = TIE_RANK[pool_token(dest, k)];
        const bool member = (k == p0) | (k == second);
        const bool sa = la > uk, sb = lb > uk;
        const bool ea = (la == uk) & (la == ua) & (lk == uk) & (ta < tk);       // both words are known and equal
        const bool eb = (lb == uk) & (lb == ub) & (lk == uk) & (tb < tk);
        all_strict = all_strict & (member | (sa & sb));
        all = all & (member | ((sa | ea) & (sb | eb)));
        most = ((!member) & (none | (uk > most))) ? uk : most;
        none = none & member;
    }
    Survey r;
    r.ok = all; r.strict = all_strict;
    r.min_lp = la < lb ? la : lb;
    r.max_uo = most;
    return r;
}

struct ArcsResult {
    int members[RMAX];
    int nmem;
    int r_claim;     // 0 (refused), R, or 1 after a 2 -> 1 rescue
    int tq;          // query planes disclosed: the stopping depth T_stop
    Depths tc;       // planes of every candidate key
    bool tie_claim;
    bool rescue;
    i64 W;           // (candidate, plane) transactions
    i64 WQ;          // query-plane transactions
    int steps;
};

// Algorithm 1 for destination dest. slack < 0: unlimited candidate-plane transactions. budget keeps the omission bounds of the
// frame's rescues; it is asked, and charged, only when a set of two does not close and its first member alone does.
inline ArcsResult ca_arcs(const Scores& sc, int dest, int R, i64 slack, int scheduler, RescueBudget& budget) {
    i32 L[NCAND], U[NCAND];
    Depths tc;
    tc.clear();
    int stale[NCAND];                                   // the candidates whose bounds have to be computed again
    int n_stale = 0;
    bool whole_pool = true;                             // all of them
    int tq = 0, steps = 0;
    i64 W = 0, WQ = 0;
    int top0 = 0, top1 = 0;                             // the two best by interval midpoint: the only set that can close
    Survey now;
steps:
    for (int iter = 0; iter <= NCAND * DB; ++iter) {    // every step reveals a plane: NCAND * DB at most
        Best mid = refresh(sc, dest, tq, tc, stale, n_stale, whole_pool, L, U);
        if (!whole_pool) mid = rank_pool(dest, L, U);
        top0 = mid.slot(0);
        top1 = mid.slot(1);
        now = survey(dest, L, U, top0, top1, R);
        if (now.ok || (slack >= 0 && W >= slack)) break;

        // what the next planes are measured against: the best by midpoint, and before anything is revealed the q6 proposal
        int p0 = top0, p1 = R > 1 ? top1 : top0;
        i32 min_lp = now.min_lp, max_uo = now.max_uo;
        if (W == 0) {
            const Best q6 = q6_proposal(sc, dest);
            p0 = q6.slot(0);
            p1 = R > 1 ? q6.slot(1) : p0;
            const Survey proposed = survey(dest, L, U, p0, p1, R);
            min_lp = proposed.min_lp;
            max_uo = proposed.max_uo;
        }
        // gap gain of the next plane of each candidate: the scheduler takes the highest gain, the first slot on ties, or every
        // ambiguous candidate of the lowest level. The gain is the distance between two bounds plus one, and nothing is gained
        // when that is not positive. Here the distance itself is kept, and -1 where nothing is gained: its sign says it all
        i32 far = -1;                                   // the longest distance
        int c_best = -1, t_min = DB + 1;
        Flags<NCAND> gain;                              // the next plane of candidate c gains something
    gains:
        for (int c = 0; c < NCAND; ++c) {
            ACCORD_PIPELINE
            const bool inP = (c == p0) | (c == p1);
            const i32 lc = bound(L, c), uc = bound(U, c);
            const i32 over = (inP ? max_uo : uc) - (inP ? lc : min_lp);       // how far it reaches past the frontier
            const int depth = tc.of(c);
            const bool worth = (over >= 0) & (depth < DB);
            const i32 d = worth ? over : -1;
            const bool best = d > far;
            gain.put(c, worth);
            c_best = best ? c : c_best;
            t_min = (worth & (depth < t_min)) ? depth : t_min;
            far = best ? d : far;
        }
        if (c_best < 0) break;                          // nothing is left to gain
        whole_pool = false;
        n_stale = 0;
        const bool one = scheduler == SCHED_GAP;
    reveal:
        for (int c = one ? c_best : 0; c < (one ? c_best + 1 : NCAND); ++c) {
            if (!one && !(gain.has(c) && tc.of(c) == t_min)) continue;
            if (slack >= 0 && W >= slack) break;
            tc.deepen(c);
            W += 1;
            stale[n_stale++] = tc.entry(c);
            if (tq < tc.of(c)) { tq += 1; WQ += 1; whole_pool = true; }     // a new query plane moves every bound
        }
        steps += 1;
    }

    ArcsResult res{};
    if (now.ok) {
        res.members[0] = top0;
        res.members[1] = R > 1 ? top1 : 0;
        res.nmem = R; res.r_claim = R; res.tie_claim = !now.strict;
    } else if (R == 2) {
        const Survey one = survey(dest, L, U, top0, top0, 1);
        if (one.ok && budget.admit(dest)) {
            res.members[0] = top0;
            res.nmem = 1; res.r_claim = 1; res.tie_claim = !one.strict; res.rescue = true;
        }
    }
    res.tq = tq; res.tc = tc; res.W = W; res.WQ = WQ; res.steps = steps;
    return res;
}

// A CA-ARCS outcome as the witness handed to the checker, without its digest (accord_witness.h: seal), or as what it says besides the
// planes of the keys.
struct ButThePlanes {
    i64 frame, epoch;
    int dest, r_req, r_claim, nmem;
    int members[MAXMEM];
    int qmask;
    Nothing cmask;
    bool tie_claim, rescue;
};
template <class Record = Witness> inline Record to_witness(i64 frame, i64 epoch, int dest, int r_req, const ArcsResult& r) {
    Record w{};
    w.frame = frame; w.epoch = epoch; w.dest = dest; w.r_req = r_req; w.r_claim = r.r_claim;
    w.nmem = r.nmem;
    ACCORD_LANES
    for (int m = 0; m < RMAX; ++m) {
        ACCORD_UNROLL
        w.members[m] = r.members[m];
    }
    w.qmask = prefix_mask(r.tq);
    r.tc.declare(w.cmask);
    w.tie_claim = r.tie_claim; w.rescue = r.rescue;
    return w;
}

}  // namespace accord
