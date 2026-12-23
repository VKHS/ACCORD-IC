// Independent checker (see include/accord_checker.h).
#include "accord_checker.h"

#include "accord_hls.h"
#include "accord_witness.h"

namespace accord {
namespace {

// Keyed tag of a grant. Not a cryptographic MAC: it stands for the checker-only wire of assumption
// A2 and lets the simulation attempt forgeries. The key is private to this translation unit. In synthesis
// there is nothing to stand for: the grant goes from the checker to the GCT on wires inside the checker IP, no
// port leads there, and the tag and its 64-bit multipliers are left out.
#if defined(__SYNTHESIS__)
u64 tag_of(const Grant&) { return 0; }
#else
constexpr u64 kSecret = 0x9E3779B97F4A7C15ULL ^ 0xD1B54A32D192ED03ULL;

u64 mix(u64 x) {  // splitmix64 finalizer
    x += 0x9E3779B97F4A7C15ULL;
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ULL;
    x = (x ^ (x >> 27)) * 0x94D049BB133111EBULL;
    return x ^ (x >> 31);
}

u64 tag_of(const Grant& g) {
    u64 h = mix(kSecret);
    auto feed = [&h](u64 v) { h = mix(h ^ v); };
    feed(static_cast<u64>(g.frame));
    feed(static_cast<u64>(g.epoch));
    feed(static_cast<u64>(g.dest));
    feed(static_cast<u64>(g.r_commit));
    feed(static_cast<u64>(g.nmem));
    for (int m = 0; m < g.nmem && m < RMAX; ++m) feed(static_cast<u64>(g.members[m]));
    feed(g.rescue ? 1u : 0u);
    return h;
}
#endif

// The ends of what one word can be, from its q6 part and the residual planes in mask. Both are q10 words.
void known(i64 word, int mask, i64& lo, i64& hi) {
    const i64 full = (static_cast<i64>(1) << DB) - 1;
    const i64 r = word & full;
    lo = ACCORD_W((word - r) + (r & mask), BR);
    hi = ACCORD_W(lo + (full & ~static_cast<i64>(mask)), BR);
}

// Eq. (5) over the whole pool of destination i, written coordinate by coordinate from the evidence: one per
// cycle, the coordinates of one candidate after those of the other. The q6 part fixes the sign of a word
// whatever its residual bits are, so of the four products of the ends of two intervals the smallest and the
// largest are known beforehand: two multipliers.
void interval_bounds(const Evidence& ev, int i, const Witness& w, i64 L[NCAND], i64 U[NCAND]) {
    i64 lo = 0, hi = 0;
    int slot = 0, c = 0;
pool:
    for (int n = 0; n < NCAND * DS; ++n) {
        ACCORD_PIPELINE
        const int j = slot < i ? slot : slot + 1;           // every token but i, in token order
        i64 ql, qh, kl, kh;
        known(static_cast<i64>(ev.q[i][c]), w.qmask, ql, qh);
        known(static_cast<i64>(ev.k[j][c]), w.cmask[slot], kl, kh);
        const bool qn = ql < 0, kn = kl < 0;
        const i64 bias = BIAS[i][j];
        lo = ACCORD_W((c == 0 ? bias : lo) + (kn ? qh : ql) * (qn ? kh : kl), W_SCORE_ACC);
        hi = ACCORD_W((c == 0 ? bias : hi) + (kn ? ql : qh) * (qn ? kl : kh), W_SCORE_ACC);
        L[slot] = ACCORD_W(rne_shift(lo, SIGMA), W_SCORE);  // the last of the DS values stays
        U[slot] = ACCORD_W(rne_shift(hi, SIGMA), W_SCORE);
        const bool last = c == DS - 1;
        c = last ? 0 : c + 1;
        slot += last ? 1 : 0;
    }
}

// Closure of the claimed members (one or two) over the whole pool of destination i (Eq. 6 with the fixed tie
// order), one candidate per cycle.
bool closure(const i64 L[NCAND], const i64 U[NCAND], int i, const int members[MAXMEM], int nmem, bool& tie_needed) {
    static_assert(RMAX == 2, "a claim names at most two members");
    const int a = members[0], b = nmem > 1 ? members[1] : members[0];
    const i64 la = L[a], ua = U[a], lb = L[b], ub = U[b];
    const int ta = TIE_RANK[a < i ? a : a + 1], tb = TIE_RANK[b < i ? b : b + 1];
    bool closed = true, tie = false;
others:
    for (int k = 0; k < NCAND; ++k) {
        ACCORD_PIPELINE
        const i64 lk = L[k], uk = U[k];
        const int tk = TIE_RANK[k < i ? k : k + 1];
        const bool other = k != a && k != b;
        const bool above_a = la > uk, above_b = lb > uk;
        const bool tie_a = la == ua && ua == lk && lk == uk && ta < tk;     // both words are known and equal
        const bool tie_b = lb == ub && ub == lk && lk == uk && tb < tk;
        if (other && !((above_a || tie_a) && (above_b || tie_b))) closed = false;
        if (other && ((!above_a && tie_a) || (!above_b && tie_b))) tie = true;
    }
    tie_needed = tie;
    return closed;
}

}  // namespace

bool checker_verify_token(const Grant& g) { return g.tag == tag_of(g); }

void Checker::begin_frame(i64 frame, i64 epoch, const i64 zB[NCLS], bool fault) {
    frame_ = frame;
    epoch_ = epoch;
    requests(zB, R_);
    budget_.init(zB);
    fault_ = fault;
    decided_ = 0;
}

Verdict Checker::check(const Evidence& ev, const Witness& w) {
    Verdict v{};
    v.reason = judge(ev, w, v.grant);
    v.has_grant = v.reason == R_ACCEPTED;
    v.ok = v.reason == R_ACCEPTED || v.reason == R_REFUSED;
    return v;
}

int Checker::judge(const Evidence& ev, const Witness& w, Grant& g) {
    if (w.frame != frame_) return R_FRAME;
    if (w.epoch != epoch_ || ev.epoch != epoch_ || ev.frame != frame_) return R_EPOCH;
    if (w.dest < 0 || w.dest >= N || ((decided_ >> w.dest) & 1u) != 0) return R_DEST;
    decided_ |= static_cast<u32>(1) << w.dest;
    return judge_once(ev, w, g);
}

int Checker::judge_once(const Evidence& ev, const Witness& w, Grant& g) {
    if (w.digest != witness_digest(w)) return R_DIGEST;
    if (w.r_req != R_[w.dest]) return R_REQUEST;
    if (w.r_claim == 0) {   // a refusal carries no authority; nothing more to verify
        if (w.nmem != 0 || w.rescue || w.tie_claim) return R_CARDINALITY;
        return R_REFUSED;
    }
    if (w.r_req == 0) return R_REQUEST;
    const bool rescue = (w.r_req == 2 && w.r_claim == 1);
    if (w.rescue != rescue || !(w.r_claim == w.r_req || rescue)) return R_RESCUE_FLAG;
    if (w.nmem != w.r_claim || w.nmem > MAXMEM) return R_CARDINALITY;
    for (int m = 0; m < w.nmem; ++m) {
        if (w.members[m] < 0 || w.members[m] >= NCAND) return R_CARDINALITY;
        for (int t = m + 1; t < w.nmem; ++t) if (w.members[t] == w.members[m]) return R_CARDINALITY;
    }
    const int full = (1 << DB) - 1;
    bool masks_ok = w.qmask >= 0 && w.qmask <= full;
masks:
    for (int j = 0; j < NCAND; ++j) {
        ACCORD_PIPELINE
        if (w.cmask[j] < 0 || w.cmask[j] > full) masks_ok = false;
    }
    if (!masks_ok) return R_MASKS;

    const int i = w.dest;
    i64 L[NCAND], U[NCAND];
    interval_bounds(ev, i, w, L, U);
    bool tie_needed;
    if (!closure(L, U, i, w.members, w.nmem, tie_needed)) return R_CLOSURE;
    if (tie_needed != w.tie_claim) return R_TIE_FLAG;
    if (rescue && !budget_.admit(i)) return R_RESCUE_PREDICATE;

    g.frame = w.frame; g.epoch = w.epoch; g.dest = i; g.r_commit = w.r_claim; g.nmem = w.nmem; g.rescue = rescue;
    for (int m = 0; m < w.nmem; ++m) g.members[m] = (w.members[m] < i) ? w.members[m] : w.members[m] + 1;  // token ids
    g.tag = tag_of(g);
    return R_ACCEPTED;
}

}  // namespace accord
