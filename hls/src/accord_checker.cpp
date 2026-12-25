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

// What a claim is worth against the evidence: closure (Eq. 6 with the fixed tie order), whether closure needs the tie order,
// and whether the declared planes are planes at all.
struct Finding {
    bool closed, tie_needed, masks_ok;
};

// The declared planes of the pool as the pass below reads them, one candidate at a time: out of two words of eight bytes for a small pool,
// out of the memory of the record's words for a large one. ok becomes false if a claim names anything but residual planes.
template <int POOL, bool AT_ONCE> struct DeclaredOf;
template <int POOL> struct DeclaredOf<POOL, true> {
    u64 low, high;
    DeclaredOf(const PlanesOf<POOL, true>& p, bool& ok) {
        u64 planes_of[2] = {0, 0};                          // a byte per candidate
        ACCORD_LANES
        for (int j = 0; j < POOL; ++j) {
            ACCORD_UNROLL
            planes_of[j / 8] |= static_cast<u64>(p.mask[j] & 0xFF) << (8 * (j % 8));
            ok = ok & (p.mask[j] >= 0) & (p.mask[j] < (1 << DB));
        }
        low = planes_of[0];
        high = planes_of[1];
    }
    int of(int slot) const { return static_cast<int>(((slot < 8 ? low : high) >> (8 * (slot % 8))) & 0xFFu); }
};
template <int POOL> struct DeclaredOf<POOL, false> {
    const PlanesOf<POOL, false>& p;
    DeclaredOf(const PlanesOf<POOL, false>& planes, bool& ok) : p(planes) {
        constexpr u32 NOT_A_PLANE = 0x01010101u * (0xFFu & ~((1u << DB) - 1));
    bytes:
        for (int n = 0; n < PlanesOf<POOL, false>::WORDS; ++n) {
            ACCORD_PIPELINE
            ok = ok & ((p.w[n] & NOT_A_PLANE) == 0);
        }
    }
    int of(int slot) const { return p.of(slot); }
};

// Eq. (5) and Eq. (6) in one pass, on this checker's own terms: first the claimed members (one or two), then every token of
// the pool, each bounded with nothing but the planes the claim declares and held against the members at once. Four coordinates per
// cycle. The q6 part fixes the sign of a word whatever its residual bits are, so of the four products of the ends of two
// intervals the smallest and the largest are known beforehand: two multipliers per coordinate.
Finding examine(const Scores& s, const Witness& w) {
    static_assert(RMAX == 2, "a claim names at most two members");
    bool masks_ok = w.qmask >= 0 && w.qmask < (1 << DB);
    const DeclaredOf<NCAND, SMALL_POOL> declared(w.cmask, masks_ok);
    const int i = w.dest, nmem = w.nmem, a = w.members[0], b = nmem > 1 ? w.members[1] : w.members[0];
    const int ta = TIE_RANK[a < i ? a : a + 1], tb = TIE_RANK[b < i ? b : b + 1];
    i64 la = 0, ua = 0, lb = 0, ub = 0, lo = 0, hi = 0;
    bool closed = true, tie = false;
    int turn = 0, x = 0;
pool:
    for (int n = 0; n < (nmem + NCAND) * SCORE_WORDS; ++n) {
        ACCORD_PIPELINE
        const bool member = turn < nmem;
        const int slot = member ? (turn == 0 ? a : b) : turn - nmem;
        const int j = slot < i ? slot : slot + 1;           // every token but i, in token order
        const int planes = declared.of(slot);
        const u64 q = s.w[QUERY][i][x], k = s.w[KEY][j][x];
        i64 dl = 0, dh = 0;
        ACCORD_LANES
        for (int l = 0; l < LANES; ++l) {
            ACCORD_UNROLL
            i64 ql, qh, kl, kh;
            known(coordinate(q, l), w.qmask, ql, qh);
            known(coordinate(k, l), planes, kl, kh);
            const bool qn = ql < 0, kn = kl < 0;
            dl += static_cast<i32>((kn ? qh : ql) * (qn ? kh : kl));
            dh += static_cast<i32>((kn ? ql : qh) * (qn ? kl : kh));
        }
        const i64 bias = BIAS[i][j];
        lo = ACCORD_W((x == 0 ? bias : lo) + dl, W_SCORE_ACC);
        hi = ACCORD_W((x == 0 ? bias : hi) + dh, W_SCORE_ACC);
        const i64 L = ACCORD_W(rne_shift(lo, SIGMA), W_SCORE), U = ACCORD_W(rne_shift(hi, SIGMA), W_SCORE);
        const bool last = x == SCORE_WORDS - 1;
        const bool is_a = last & member & (turn == 0), is_b = last & member & (turn == nmem - 1);     // a single member is both
        la = is_a ? L : la; ua = is_a ? U : ua;
        lb = is_b ? L : lb; ub = is_b ? U : ub;
        const bool other = last & (!member) & (slot != a) & (slot != b);
        const int t = TIE_RANK[j];
        const bool known_word = L == U;
        const bool above_a = la > U, above_b = lb > U;
        const bool tie_a = (la == ua) & (ua == L) & known_word & (ta < t);        // both words are known and equal
        const bool tie_b = (lb == ub) & (ub == L) & known_word & (tb < t);
        closed = closed & ((!other) | ((above_a | tie_a) & (above_b | tie_b)));
        tie = tie | (other & (((!above_a) & tie_a) | ((!above_b) & tie_b)));
        turn += last ? 1 : 0;
        x = last ? 0 : x + 1;
    }
    return Finding{closed, tie, masks_ok};
}

}  // namespace

bool checker_verify_token(const Grant& g) { return g.tag == tag_of(g); }

void Checker::begin_frame(i64 frame, i64 epoch, const i64 zB[NCLS], const Ranking& rank, bool fault) {
    frame_ = frame;
    epoch_ = epoch;
    requests(rank, R_);
    budget_.init(zB);
    fault_ = fault;
    decided_ = Flags<N>();
}

Verdict Checker::check(const Evidence& ev, const Witness& w) {
    Verdict v{};
    v.reason = judge(ev.s, ev.frame, ev.epoch, w, w.digest == witness_digest(w), v.grant);
    v.has_grant = v.reason == R_ACCEPTED;
    v.ok = v.reason == R_ACCEPTED || v.reason == R_REFUSED;
    return v;
}

int Checker::judge(const Scores& s, i64 frame, i64 epoch, const Witness& w, bool sealed, Grant& g) {
    if (w.frame != frame_) return R_FRAME;
    if (w.epoch != epoch_ || epoch != epoch_ || frame != frame_) return R_EPOCH;
    if (w.dest < 0 || w.dest >= N || decided_.has(w.dest)) return R_DEST;
    decided_.put(w.dest, true);
    return judge_once(s, w, sealed, g);
}

int Checker::judge_once(const Scores& s, const Witness& w, bool sealed, Grant& g) {
    // the fields as wide as the record has them (claim_words): what the digest covers, and a few bits to compare
    const int r_req = w.r_req & 3, r_claim = w.r_claim & 3, nmem = w.nmem & 7, requested = R_[w.dest] & 3;
    if (!sealed) return R_DIGEST;
    if (r_req != requested) return R_REQUEST;
    if (r_claim == 0) {     // a refusal carries no authority; nothing more to verify
        if (nmem != 0 || w.rescue || w.tie_claim) return R_CARDINALITY;
        return R_REFUSED;
    }
    if (r_req == 0) return R_REQUEST;
    const bool rescue = (r_req == 2 && r_claim == 1);
    if (w.rescue != rescue || !(r_claim == r_req || rescue)) return R_RESCUE_FLAG;
    if (nmem != r_claim || nmem > RMAX) return R_CARDINALITY;
    const int a = w.members[0], b = nmem > 1 ? w.members[1] : a;
    if (a < 0 || a >= NCAND || b < 0 || b >= NCAND || (nmem > 1 && a == b)) return R_CARDINALITY;

    const Finding f = examine(s, w);
    if (!f.masks_ok) return R_MASKS;
    if (!f.closed) return R_CLOSURE;
    if (f.tie_needed != w.tie_claim) return R_TIE_FLAG;
    if (rescue && !budget_.admit(w.dest)) return R_RESCUE_PREDICATE;

    const int i = w.dest;
    g.frame = w.frame; g.epoch = w.epoch; g.dest = i; g.r_commit = r_claim; g.nmem = nmem; g.rescue = rescue;
    g.members[0] = a < i ? a : a + 1;                       // token ids
    g.members[1] = b < i ? b : b + 1;
    g.tag = tag_of(g);
    return R_ACCEPTED;
}

}  // namespace accord
