// Independent checker (see include/accord_checker.h).
#include "accord_checker.h"

#include "accord_witness.h"

namespace accord {
namespace {

// Keyed tag of a grant. Not a cryptographic MAC: it stands for the checker-only wire of assumption
// A2 and lets the simulation attempt forgeries. The key is private to this translation unit.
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

// (lo, unknown span) of one word from its q6 part and the residual planes in mask.
void known(i64 word, int mask, i64& lo, i64& unknown) {
    const i64 full = (static_cast<i64>(1) << DB) - 1;
    const i64 r = word & full;
    lo = (word - r) + (r & mask);
    unknown = full & ~static_cast<i64>(mask);
}

// Eq. (5) over the whole pool of destination i, written coordinate by coordinate from the evidence.
void interval_bounds(const Evidence& ev, int i, const Witness& w, i64 L[NCAND], i64 U[NCAND]) {
    i64 ql[DS], qu[DS];
    for (int c = 0; c < DS; ++c) known(static_cast<i64>(ev.q[i][c]), w.qmask, ql[c], qu[c]);
    int slot = 0;
    for (int j = 0; j < N; ++j) {
        if (j == i) continue;
        i64 lo = BIAS[i][j], hi = BIAS[i][j];
        for (int c = 0; c < DS; ++c) {
            i64 kl, ku;
            known(static_cast<i64>(ev.k[j][c]), w.cmask[slot], kl, ku);
            const i64 qh = ql[c] + qu[c], kh = kl + ku;
            const i64 prods[4] = {ql[c] * kl, ql[c] * kh, qh * kl, qh * kh};
            i64 mn = prods[0], mx = prods[0];
            for (int p = 1; p < 4; ++p) { if (prods[p] < mn) mn = prods[p]; if (prods[p] > mx) mx = prods[p]; }
            lo += mn;
            hi += mx;
        }
        lo = ACCORD_W(lo, W_SCORE_ACC);
        hi = ACCORD_W(hi, W_SCORE_ACC);
        L[slot] = ACCORD_W(rne_shift(lo, SIGMA), W_SCORE);
        U[slot] = ACCORD_W(rne_shift(hi, SIGMA), W_SCORE);
        ++slot;
    }
}

// Closure of the claimed members over the whole pool (Eq. 6 with the fixed tie order).
bool closure(const i64 L[NCAND], const i64 U[NCAND], const int tie[NCAND], const int* members, int nmem,
             bool& tie_needed) {
    tie_needed = false;
    for (int m = 0; m < nmem; ++m) {
        const int j = members[m];
        for (int k = 0; k < NCAND; ++k) {
            bool member = false;
            for (int t = 0; t < nmem; ++t) if (members[t] == k) member = true;
            if (member) continue;
            if (L[j] > U[k]) continue;
            if (L[j] == U[j] && U[j] == L[k] && L[k] == U[k] && tie[j] < tie[k]) { tie_needed = true; continue; }
            return false;
        }
    }
    return true;
}

}  // namespace

bool checker_verify_token(const Grant& g) { return g.tag == tag_of(g); }

void Checker::begin_frame(i64 frame, i64 epoch, const i64 zB[NCLS], bool fault) {
    frame_ = frame;
    epoch_ = epoch;
    requests(zB, R_);
    budget_.init(zB);
    fault_ = fault;
    for (int i = 0; i < N; ++i) decided_[i] = false;
}

Verdict Checker::reject(int reason) const {
    Verdict v{};
    v.ok = false;
    v.reason = reason;
    v.has_grant = false;
    return v;
}

Verdict Checker::check(const Evidence& ev, const Witness& w) {
    if (w.frame != frame_) return reject(R_FRAME);
    if (w.epoch != epoch_ || ev.epoch != epoch_ || ev.frame != frame_) return reject(R_EPOCH);
    if (w.dest < 0 || w.dest >= N || decided_[w.dest]) return reject(R_DEST);
    decided_[w.dest] = true;
    return check_once(ev, w);
}

Verdict Checker::check_once(const Evidence& ev, const Witness& w) {
    if (w.digest != witness_digest(w)) return reject(R_DIGEST);
    if (w.r_req != R_[w.dest]) return reject(R_REQUEST);
    if (w.r_claim == 0) {   // a refusal carries no authority; nothing more to verify
        if (w.nmem != 0 || w.rescue || w.tie_claim) return reject(R_CARDINALITY);
        Verdict v{};
        v.ok = true; v.reason = R_REFUSED; v.has_grant = false;
        return v;
    }
    if (w.r_req == 0) return reject(R_REQUEST);
    const bool rescue = (w.r_req == 2 && w.r_claim == 1);
    if (w.rescue != rescue || !(w.r_claim == w.r_req || rescue)) return reject(R_RESCUE_FLAG);
    if (w.nmem != w.r_claim || w.nmem > MAXMEM) return reject(R_CARDINALITY);
    for (int m = 0; m < w.nmem; ++m) {
        if (w.members[m] < 0 || w.members[m] >= NCAND) return reject(R_CARDINALITY);
        for (int t = m + 1; t < w.nmem; ++t) if (w.members[t] == w.members[m]) return reject(R_CARDINALITY);
    }
    const int full = (1 << DB) - 1;
    if (w.qmask < 0 || w.qmask > full) return reject(R_MASKS);
    for (int j = 0; j < NCAND; ++j) if (w.cmask[j] < 0 || w.cmask[j] > full) return reject(R_MASKS);

    const int i = w.dest;
    i64 L[NCAND], U[NCAND];
    interval_bounds(ev, i, w, L, U);
    int tie[NCAND];
    int slot = 0;
    for (int j = 0; j < N; ++j) if (j != i) tie[slot++] = TIE_RANK[j];
    bool tie_needed;
    if (!closure(L, U, tie, w.members, w.nmem, tie_needed)) return reject(R_CLOSURE);
    if (tie_needed != w.tie_claim) return reject(R_TIE_FLAG);
    if (rescue && !budget_.admit(i)) return reject(R_RESCUE_PREDICATE);

    Verdict v{};
    v.ok = true; v.reason = R_OK; v.has_grant = true;
    Grant& g = v.grant;
    g.frame = w.frame; g.epoch = w.epoch; g.dest = i; g.r_commit = w.r_claim; g.nmem = w.nmem; g.rescue = rescue;
    for (int m = 0; m < w.nmem; ++m) g.members[m] = (w.members[m] < i) ? w.members[m] : w.members[m] + 1;  // token ids
    g.tag = tag_of(g);
    return v;
}

}  // namespace accord
