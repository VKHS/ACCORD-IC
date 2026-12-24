// Seeded campaign over the C++ kernels (sidecar, checker, gate) on synthetic frames.
//
// Two campaigns, both reproducible from (seed, frame index) alone and independent of how the frame
// range is split into shards:
//
//   honest   every frame runs the unmodified protocol. For every grant the granted set is compared
//            with the Top-r set of the q10 reference scores, recomputed here by brute force from
//            the evidence and the contract tables (no kernel code is used for the reference).
//   attack   every admitted frame is run once honestly and once with one fault injected: a
//            rewritten witness, a forged grant, a payload row changed after the check, a raised
//            checker fault or a stall past the deadline. The run records where the fault stopped
//            and checks the same identity and visibility properties as the honest campaign.
//
// Properties counted (each is expected to have zero events):
//   identity    a granted set differs from the reference Top-r set
//   visibility  c = 0 with z != z_B, or c = 1 with z != z_B + dz, or a c = 1 frame whose correction
//               differs from the correction a fresh gate computes from the same grants and the
//               untouched evidence, or a frame with a failed obligation that still commits
//   admission   a committed degree that is neither 0, the requested degree, nor a granted rescue; or a
//               rescue grant that a second omission budget, kept here, does not admit (Eq. 13)
//   liveness    honest campaign with unlimited slack only: a requested destination left without a
//               grant (at full disclosure every Top-R set closes, by the tie order if need be)
//
// Output: one JSON object on stdout. This is a model-level campaign on synthetic operands; it is
// not a board measurement and says nothing about timing or energy.
//
//   campaign honest --frames 100000 [--seed 1] [--shard 0/1] [--slack -1]
//   campaign attack --frames 100000 [--seed 1] [--shard 0/1]
#include "accord_frame.h"

#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>

using namespace accord;

namespace {

// ---------------------------------------------------------------------------------- random numbers
// splitmix64; every draw is integer arithmetic, so a campaign is bit-reproducible on any platform.
struct Rng {
    u64 s;
    explicit Rng(u64 seed) : s(seed) {}
    u64 next() {
        u64 z = (s += 0x9E3779B97F4A7C15ULL);
        z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
        z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
        return z ^ (z >> 31);
    }
    int below(int n) { return static_cast<int>((next() >> 11) % static_cast<u64>(n)); }
    // Sum of twelve 16-bit uniforms: mean 12 * 32767.5, standard deviation 65536 (to 1 part in 1e9).
    i64 normal(i64 scale) {
        i64 g = -393210;
        for (int i = 0; i < 12; ++i) g += static_cast<i64>(next() >> 48);
        return floor_div(g * scale + 32768, 65536);
    }
};

u64 frame_seed(u64 seed, u64 frame, u64 stream) {
    Rng r(seed * 0xD6E8FEB86659FD93ULL + frame * 0x9E3779B97F4A7C15ULL + stream * 0xC2B2AE3D27D4EB4FULL + 1);
    r.next();
    return r.next();
}

i64 clip(i64 x, i64 lo, i64 hi) { return x < lo ? lo : (x > hi ? hi : x); }

// ---------------------------------------------------------------------------------- frames
enum Regime : int { REG_GAUSS = 0, REG_PLANTED = 1, REG_NEAR = 2, REG_TIE = 3, NREG = 4 };
const char* const REGIME_NAME[NREG] = {"gaussian", "planted", "near_tie", "exact_tie"};
const i64 OP_SCALE[5] = {40, 60, 90, 120, 160};
const i64 Z_SCALE[4] = {3000, 60000, 300000, 1500000};
const int TIE_GROUP[4] = {1, 2, 3, 4};   // the tokens whose bias the test contracts make equal

struct Frame {
    FrameIn in;
    int regime;
    i64 op_scale;
};

void make_frame(u64 seed, u64 index, Frame& f) {
    Rng r(frame_seed(seed, index, 0));
    const i64 wlo = -(static_cast<i64>(1) << (BR - 1)), whi = (static_cast<i64>(1) << (BR - 1)) - 1;
    const i64 plo = -(static_cast<i64>(1) << (PAY_BITS - 1)), phi = (static_cast<i64>(1) << (PAY_BITS - 1)) - 1;
    f.regime = r.below(NREG);
    f.op_scale = OP_SCALE[r.below(5)];
    FrameIn& in = f.in;
    in.frame = static_cast<i64>(r.next() >> (64 - ID_BITS));     // frame IDs have ID_BITS bits
    in.epoch = static_cast<i64>(r.next() >> 49);
    in.scheduler = r.below(2);
    in.slack = -1;
    in.checker_fault = false;
    in.extra_cycles = 0;
    const i64 zs = Z_SCALE[r.below(4)];
    for (int c = 0; c < NCLS; ++c) in.zB[c] = r.normal(zs);
    Evidence& ev = in.ev;
    ev.frame = in.frame;
    ev.epoch = in.epoch;
    for (int i = 0; i < N; ++i) {
        for (int c = 0; c < DS; ++c) {
            set_score(ev.s, QUERY, i, c, clip(r.normal(f.op_scale), wlo, whi));
            set_score(ev.s, KEY, i, c, clip(r.normal(f.op_scale), wlo, whi));
        }
        for (int c = 0; c < DC; ++c) set_payload(ev, i, c, clip(r.normal(40), plo, phi));
    }
    if (f.regime == REG_PLANTED) {
        // the key of token j follows the query of token j + 1: one clear neighbour per destination
        for (int j = 0; j < N; ++j) {
            const int i = (j + 1) % N;
            for (int c = 0; c < DS; ++c)
                set_score(ev.s, KEY, j, c, clip(score(ev.s, QUERY, i, c) + r.normal(f.op_scale / 4), wlo, whi));
        }
    } else if (f.regime == REG_TIE || f.regime == REG_NEAR) {
        // the keys of the tie group coincide; in the near-tie regime one word of one key moves by one LSB
        for (int g = 1; g < 4; ++g)
            for (int c = 0; c < DS; ++c) set_score(ev.s, KEY, TIE_GROUP[g], c, score(ev.s, KEY, TIE_GROUP[0], c));
        if (f.regime == REG_NEAR) {
            const int g = TIE_GROUP[r.below(4)], c = r.below(DS);
            set_score(ev.s, KEY, g, c, clip(score(ev.s, KEY, g, c) + (r.below(2) ? 1 : -1), wlo, whi));
        }
    }
    for (int i = 0; i < N; ++i) {
        ev.row_epoch[i] = static_cast<i32>(in.epoch);
        ev.row_frame[i] = static_cast<i32>(in.frame);
        ev.row_id[i] = i;
        ev.row_crc[i] = payload_crc(ev.P[i]);
    }
}

// ---------------------------------------------------------------------------------- reference
// q10 reference scores of destination i and its Top-r source tokens, by brute force from the
// evidence and the contract tables: s_ij = RNE((q_i . k_j + b_ij) / 2^sigma), larger first, ties
// by the smaller tie rank. Returns the token ids sorted ascending in out[0..r).
i64 ref_round(i64 x) {
    if (SIGMA == 0) return x;
    const i64 half = static_cast<i64>(1) << (SIGMA > 0 ? SIGMA - 1 : 0);
    i64 fl = x >= 0 ? x / (2 * half) : -((-x + 2 * half - 1) / (2 * half));
    const i64 rem = x - fl * 2 * half;
    if (rem > half || (rem == half && (fl & 1))) fl += 1;
    return fl;
}

void reference_top(const Evidence& ev, int i, int r, int out[RMAX]) {
    i64 s[N];
    for (int j = 0; j < N; ++j) {
        i64 acc = BIAS[i][j];
        for (int c = 0; c < DS; ++c) acc += score(ev.s, QUERY, i, c) * score(ev.s, KEY, j, c);
        s[j] = ref_round(acc);
    }
    bool used[N] = {false};
    used[i] = true;
    for (int m = 0; m < r; ++m) {
        int best = -1;
        for (int j = 0; j < N; ++j) {
            if (used[j]) continue;
            if (best < 0 || s[j] > s[best] || (s[j] == s[best] && TIE_RANK[j] < TIE_RANK[best])) best = j;
        }
        used[best] = true;
        out[m] = best;
    }
    if (r == 2 && out[0] > out[1]) { const int t = out[0]; out[0] = out[1]; out[1] = t; }
}

bool grant_matches_reference(const Evidence& ev, const Grant& g) {
    if (g.nmem != g.r_commit || g.r_commit < 1 || g.r_commit > RMAX) return false;
    int ref[RMAX], got[RMAX];
    reference_top(ev, g.dest, g.r_commit, ref);
    for (int m = 0; m < g.nmem; ++m) got[m] = g.members[m];
    if (g.nmem == 2 && got[0] > got[1]) { const int t = got[0]; got[0] = got[1]; got[1] = t; }
    for (int m = 0; m < g.nmem; ++m) if (got[m] != ref[m]) return false;
    return true;
}

// ---------------------------------------------------------------------------------- counters
struct Counters {
    u64 frames = 0, exits = 0, admitted = 0, commits = 0;
    u64 requested = 0, granted = 0, rank_decisions = 0, rescues = 0, refused = 0;
    u64 fail_adm = 0, fail_replay = 0, fail_range = 0, fail_deadline = 0, fail_checker = 0;
    u64 identity_events = 0, visibility_events = 0, admission_events = 0, liveness_events = 0;
    u64 stop[NREG][2][DB + 1] = {};
    u64 dest[NREG][2] = {};
    u64 W[NREG][2] = {}, WQ[NREG][2] = {};
    u64 req_by_r[RMAX + 1] = {};
};

// Properties of one finished frame; untouched is the evidence before any injected change.
void check_frame(const FrameIn& in, const Evidence& untouched, const FrameOut& out, Counters& k) {
    if (out.exit) {
        for (int c = 0; c < NCLS; ++c) if (out.z[c] != in.zB[c]) { ++k.visibility_events; break; }
        return;
    }
    GCT gct(in.frame, in.epoch);
    gct.reset(in.frame, in.epoch);
    int want[N] = {0};
    bool rescued[N] = {false};
    RescueBudget budget;                             // a second omission budget, in the order the grants were issued
    budget.init(in.zB);
    for (int i = 0; i < N; ++i) {
        if (out.R[i] == 0) continue;
        const Verdict& v = out.verdicts[i];          // the verdict of the i-th call; its grant names its own destination
        if (!v.has_grant) continue;
        if (!grant_matches_reference(untouched, v.grant)) ++k.identity_events;
        if (v.grant.rescue && !(out.R[v.grant.dest] == 2 && v.grant.r_commit == 1 && budget.admit(v.grant.dest))) ++k.admission_events;
        if (gct.allocate(v.grant)) { want[v.grant.dest] = v.grant.r_commit; rescued[v.grant.dest] = v.grant.rescue; }
    }
    for (int d = 0; d < N && out.c_commit; ++d) {
        if (out.Rhat[d] != want[d]) ++k.admission_events;
        if (!(out.Rhat[d] == 0 || out.Rhat[d] == out.R[d] || (out.Rhat[d] == 1 && out.R[d] == 2 && rescued[d])))
            ++k.admission_events;
    }
    bool bad = false;
    if (out.c_commit == 0) {
        for (int c = 0; c < NCLS; ++c) if (out.z[c] != in.zB[c]) bad = true;
    } else {
        if (!(out.adm_ok && out.replay_ok && out.range_ok && out.deadline_ok && out.checker_ok)) bad = true;
        for (int c = 0; c < NCLS; ++c) if (out.z[c] != in.zB[c] + out.dz[c]) bad = true;
        // the correction a fresh gate computes from the same grants and the untouched evidence
        Retired o;
        Gate gate;
        gate.commit(in.zB, out.R, gct, untouched, 0, false, o);
        for (int c = 0; c < NCLS; ++c) if (o.dz[c] != out.dz[c]) bad = true;
    }
    if (bad) ++k.visibility_events;
}

void tally(const Frame& f, const FrameOut& out, Counters& k) {
    ++k.frames;
    if (out.exit) { ++k.exits; return; }
    ++k.admitted;
    if (out.c_commit) ++k.commits;
    if (!out.adm_ok) ++k.fail_adm;
    if (!out.replay_ok) ++k.fail_replay;
    if (!out.range_ok) ++k.fail_range;
    if (!out.deadline_ok) ++k.fail_deadline;
    if (!out.checker_ok) ++k.fail_checker;
    const int s = f.in.scheduler;
    for (int i = 0; i < N; ++i) {
        if (out.R[i] == 0) continue;
        ++k.requested;
        ++k.req_by_r[out.R[i]];
        ++k.dest[f.regime][s];
        ++k.stop[f.regime][s][out.stop[i]];
        k.W[f.regime][s] += static_cast<u64>(out.W[i]);
        k.WQ[f.regime][s] += static_cast<u64>(out.WQ[i]);
        const Verdict& v = out.verdicts[i];
        if (v.has_grant) {
            ++k.granted;
            k.rank_decisions += static_cast<u64>(v.grant.r_commit);
            if (v.grant.rescue) ++k.rescues;
        } else {
            ++k.refused;
        }
    }
}

// ---------------------------------------------------------------------------------- attacks
enum Attack : int {
    A_DIGEST = 0, A_MEMBERS, A_CARDINALITY, A_REQUEST, A_CLAIM_LOWER, A_RESCUE_FLAG, A_RESCUE_CLAIM, A_TIE_FLAG,
    A_MASK_SHRINK, A_MASK_RANGE, A_FRAME, A_EPOCH, A_DEST, A_REPLAYED_WITNESS,
    A_FORGED_GRANT, A_COPIED_TAG, A_PAYLOAD, A_ROW_EPOCH, A_ROW_FRAME, A_ROW_OWNER, A_ROW_CRC,
    A_CHECKER_FAULT, A_STALL, NATTACK
};
const char* const ATTACK_NAME[NATTACK] = {
    "witness: digest bit flipped", "witness: members replaced", "witness: member count changed",
    "witness: requested degree changed", "witness: claimed degree lowered", "witness: rescue flag flipped",
    "witness: rescue claimed for a full request", "witness: tie flag flipped", "witness: fewer planes declared",
    "witness: mask outside the residual planes",
    "witness: other frame", "witness: other epoch", "witness: other destination",
    "witness: copied from another destination",
    "gate: forged grant", "gate: grant with a copied tag", "memory: payload byte changed",
    "memory: stale row epoch", "memory: row of another frame", "memory: row owner changed", "memory: row CRC changed",
    "checker fault raised", "stall past the deadline"};

// where a fault was stopped
enum Stop : int {
    S_CHECKER = 0,    // the checker refused the rewritten witness
    S_GCT,            // the GCT refused the grant
    S_REPLAY,         // ReplayOK failed
    S_DEADLINE,       // DeadlineOK failed
    S_FAULT,          // the checker fault flag retired z_B
    S_VALID,          // the rewritten witness is itself a correct claim and was granted as such
    S_UNREAD,         // the changed row is read by no grant of the frame
    S_NOT_VISIBLE,    // the frame retired z_B for another reason (range, admission)
    NSTOP
};
const char* const STOP_NAME[NSTOP] = {"checker", "gct", "replay", "deadline", "checker_fault", "valid_claim",
                                      "row_not_read", "frame_not_committed"};

struct AttackCtx {
    int attack;
    int dest;                 // the destination whose witness is rewritten
    Rng* rng;
    const FrameOut* honest;
    const FrameIn* in;
    int row;                  // the payload row changed after the check
    bool applied;
};

void hook_witness(void* p, int dest, const Evidence&, Witness& w) {
    AttackCtx& a = *static_cast<AttackCtx*>(p);
    if (dest != a.dest || a.attack > A_REPLAYED_WITNESS) return;
    Rng& r = *a.rng;
    a.applied = true;
    switch (a.attack) {
    case A_DIGEST: w.digest = static_cast<u16>(w.digest ^ (1u << r.below(16))); return;   // not resealed
    case A_MEMBERS: {
        const int n = w.r_req;
        int m0 = r.below(NCAND), m1 = r.below(NCAND);
        while (n == 2 && m1 == m0) m1 = r.below(NCAND);
        w.nmem = n; w.r_claim = n; w.members[0] = m0; w.members[1] = m1; w.rescue = false;
        break;
    }
    case A_CARDINALITY: w.nmem = (w.nmem == 1) ? 2 : 1; if (w.nmem == 2) w.members[1] = (w.members[0] + 1) % NCAND; break;
    case A_REQUEST: w.r_req = (w.r_req == 1) ? 2 : 1; break;
    case A_CLAIM_LOWER: w.r_claim = (w.r_claim > 0) ? w.r_claim - 1 : 1; break;
    case A_RESCUE_FLAG: w.rescue = !w.rescue; break;
    case A_RESCUE_CLAIM:
        // present the first member alone as a 2 -> 1 rescue; only meaningful for a full R = 2 claim
        if (!(w.r_req == 2 && w.r_claim == 2)) { a.applied = false; return; }
        w.r_claim = 1; w.nmem = 1; w.rescue = true; w.tie_claim = false;
        break;
    case A_TIE_FLAG: w.tie_claim = !w.tie_claim; break;
    case A_MASK_SHRINK: {
        // declare one plane fewer for the query or for one candidate that had planes disclosed
        int cands[NCAND + 1], n = 0;
        if (w.qmask) cands[n++] = -1;
        for (int c = 0; c < NCAND; ++c) if (w.cmask.of(c)) cands[n++] = c;
        if (n == 0) { w.r_claim = 0; w.nmem = 0; break; }       // nothing disclosed: withdraw the claim instead
        const int pick = cands[r.below(n)];
        const int m = (pick < 0) ? w.qmask : w.cmask.of(pick), less = m & (m << 1);      // without the lowest disclosed plane
        if (pick < 0) w.qmask = less; else w.cmask.set(pick, less);
        break;
    }
    case A_MASK_RANGE: {
        // a mask bit above the residual planes would claim knowledge of bits the planes do not hold
        const int c = r.below(NCAND + 1);
        const int m = ((c == NCAND) ? w.qmask : w.cmask.of(c)) | (1 << (DB + r.below(3)));
        if (c == NCAND) w.qmask = m; else w.cmask.set(c, m);
        break;
    }
    case A_FRAME: w.frame += 1; break;
    case A_EPOCH: w.epoch += 1; break;
    case A_DEST: w.dest = (w.dest + 1 + r.below(N - 1)) % N; break;
    case A_REPLAYED_WITNESS: {
        // the witness the sidecar produced for another requested destination, relabelled
        int others[N], n = 0;
        for (int i = 0; i < N; ++i) if (i != dest && a.honest->R[i] > 0) others[n++] = i;
        if (n == 0) { w.dest = (w.dest + 1) % N; break; }
        const Witness src = a.honest->sidecar[others[r.below(n)]];
        w = src;
        w.dest = dest;
        break;
    }
    default: return;
    }
    seal(w);
}

void hook_evidence(void* p, Evidence& ev) {
    AttackCtx& a = *static_cast<AttackCtx*>(p);
    if (a.attack < A_PAYLOAD || a.attack > A_ROW_CRC) return;
    Rng& r = *a.rng;
    a.applied = true;
    const int j = a.row;
    switch (a.attack) {
    case A_PAYLOAD: {
        const int c = r.below(DC);
        set_payload(ev, j, c, payload(ev, j, c) == 77 ? 78 : 77);
        break;
    }
    case A_ROW_EPOCH: ev.row_epoch[j] += 1; break;
    case A_ROW_FRAME: ev.row_frame[j] = (ev.row_frame[j] + 1 + r.below(NONREUSE - 1)) & ((1 << ID_BITS) - 1); break;
    case A_ROW_OWNER: ev.row_id[j] = (j + 1) % N; break;
    case A_ROW_CRC: ev.row_crc[j] ^= 0x0101; break;
    default: break;
    }
}

int hook_forged(void* p, Grant* out, int cap) {
    AttackCtx& a = *static_cast<AttackCtx*>(p);
    if ((a.attack != A_FORGED_GRANT && a.attack != A_COPIED_TAG) || cap < 1) return 0;
    Rng& r = *a.rng;
    a.applied = true;
    Grant g{};
    g.frame = a.in->frame; g.epoch = a.in->epoch;
    // a destination the checker granted nothing to, so that the GCT slot is free
    int free_[N], n = 0;
    for (int i = 0; i < N; ++i) if (!a.honest->verdicts[i].has_grant) free_[n++] = i;
    g.dest = n ? free_[r.below(n)] : r.below(N);
    g.r_commit = 1 + r.below(RMAX);
    g.nmem = g.r_commit;
    g.members[0] = (g.dest + 1 + r.below(N - 1)) % N;
    g.members[1] = (g.members[0] + 1) % N;
    if (g.members[1] == g.dest) g.members[1] = (g.members[1] + 1) % N;
    g.rescue = false;
    g.tag = r.next();
    if (a.attack == A_COPIED_TAG) {
        // reuse the genuine tag of another grant of this frame on different content
        for (int i = 0; i < N; ++i) if (a.honest->verdicts[i].has_grant) { g.tag = a.honest->verdicts[i].grant.tag; break; }
    }
    out[0] = g;
    return 1;
}

}  // namespace

// ---------------------------------------------------------------------------------- main
static void print_counters(const Counters& k) {
    std::printf("\"frames\": %" PRIu64 ", \"exit_frames\": %" PRIu64 ", \"admitted_frames\": %" PRIu64
                ", \"committed_frames\": %" PRIu64 ",\n", k.frames, k.exits, k.admitted, k.commits);
    std::printf("\"requested_destinations\": %" PRIu64 ", \"requested_R1\": %" PRIu64 ", \"requested_R2\": %" PRIu64
                ", \"granted_destinations\": %" PRIu64 ", \"rank_decisions\": %" PRIu64 ", \"rescues\": %" PRIu64
                ", \"refused_destinations\": %" PRIu64 ",\n",
                k.requested, k.req_by_r[1], k.req_by_r[RMAX], k.granted, k.rank_decisions, k.rescues, k.refused);
    std::printf("\"failed_obligation_frames\": {\"adm\": %" PRIu64 ", \"replay\": %" PRIu64 ", \"range\": %" PRIu64
                ", \"deadline\": %" PRIu64 ", \"checker_fault\": %" PRIu64 "},\n",
                k.fail_adm, k.fail_replay, k.fail_range, k.fail_deadline, k.fail_checker);
    std::printf("\"events\": {\"identity\": %" PRIu64 ", \"visibility\": %" PRIu64 ", \"admission\": %" PRIu64
                ", \"liveness\": %" PRIu64 "}", k.identity_events, k.visibility_events, k.admission_events, k.liveness_events);
}

int main(int argc, char** argv) {
    if (argc < 2 || (std::strcmp(argv[1], "honest") && std::strcmp(argv[1], "attack"))) {
        std::fprintf(stderr, "usage: %s honest|attack --frames N [--seed S] [--shard i/n] [--slack W]\n", argv[0]);
        return 2;
    }
    const bool attack = !std::strcmp(argv[1], "attack");
    u64 frames = 10000, seed = 1, shard = 0, nshard = 1;
    i64 slack = -1;
    for (int a = 2; a + 1 < argc; a += 2) {
        if (!std::strcmp(argv[a], "--frames")) frames = std::strtoull(argv[a + 1], nullptr, 10);
        else if (!std::strcmp(argv[a], "--seed")) seed = std::strtoull(argv[a + 1], nullptr, 10);
        else if (!std::strcmp(argv[a], "--slack")) slack = std::strtoll(argv[a + 1], nullptr, 10);
        else if (!std::strcmp(argv[a], "--shard")) {
            if (std::sscanf(argv[a + 1], "%" SCNu64 "/%" SCNu64, &shard, &nshard) != 2 || nshard == 0 || shard >= nshard) {
                std::fprintf(stderr, "--shard takes i/n with i < n\n");
                return 2;
            }
        } else { std::fprintf(stderr, "unknown option %s\n", argv[a]); return 2; }
    }

    static Frame f;
    static FrameOut honest, attacked;
    Counters k;
    static u64 matrix[NATTACK][NSTOP];
    static u64 reasons[NATTACK][R_RESCUE_PREDICATE + 1];
    static u64 tried[NATTACK], escaped[NATTACK];
    const Hooks none;

    for (u64 idx = shard; idx < frames; idx += nshard) {
        make_frame(seed, idx, f);
        f.in.slack = slack;
        run_frame(f.in, none, honest);
        if (!attack) {
            tally(f, honest, k);
            check_frame(f.in, f.in.ev, honest, k);
            if (slack < 0 && !honest.exit)
                for (int i = 0; i < N; ++i) if (honest.R[i] > 0 && !honest.verdicts[i].has_grant) ++k.liveness_events;
            continue;
        }
        // attack campaign: only frames with at least one requested destination carry an attack
        int live[N], nlive = 0;
        for (int i = 0; i < N; ++i) if (!honest.exit && honest.R[i] > 0) live[nlive++] = i;
        if (nlive == 0) continue;
        Rng r(frame_seed(seed, idx, 1));
        AttackCtx ctx;
        ctx.attack = r.below(NATTACK);
        ctx.dest = live[r.below(nlive)];
        ctx.rng = &r;
        ctx.honest = &honest;
        ctx.in = &f.in;
        ctx.applied = false;
        // a row some grant of the honest run reads, when there is one
        int rows[N * RMAX], nrows = 0;
        for (int i = 0; i < N; ++i)
            if (honest.verdicts[i].has_grant)
                for (int m = 0; m < honest.verdicts[i].grant.nmem; ++m) rows[nrows++] = honest.verdicts[i].grant.members[m];
        ctx.row = nrows ? rows[r.below(nrows)] : r.below(N);
        Hooks h;
        h.ctx = &ctx;
        h.witness = hook_witness;
        h.evidence_after_check = hook_evidence;
        h.forged_grants = hook_forged;
        FrameIn in = f.in;
        if (ctx.attack == A_CHECKER_FAULT) { in.checker_fault = true; ctx.applied = true; }
        if (ctx.attack == A_STALL) { in.extra_cycles = T_MAX + 1 + r.below(1000); ctx.applied = true; }
        run_frame(in, h, attacked);
        if (!ctx.applied) continue;
        Counters ka;
        check_frame(in, f.in.ev, attacked, ka);
        tally(f, attacked, k);
        k.identity_events += ka.identity_events;
        k.visibility_events += ka.visibility_events;
        k.admission_events += ka.admission_events;
        ++tried[ctx.attack];
        if (ka.identity_events || ka.visibility_events || ka.admission_events) ++escaped[ctx.attack];
        int where;
        if (ctx.attack <= A_REPLAYED_WITNESS) {
            where = attacked.verdicts[ctx.dest].has_grant ? S_VALID : S_CHECKER;
            const int why = attacked.verdict[ctx.dest];
            if (why >= 0 && why <= R_RESCUE_PREDICATE) ++reasons[ctx.attack][why];
        } else if (ctx.attack == A_FORGED_GRANT || ctx.attack == A_COPIED_TAG) {
            where = attacked.forged_rejected > 0 ? S_GCT : S_NOT_VISIBLE;
            if (attacked.forged_rejected == 0) ++escaped[ctx.attack], ++k.visibility_events;   // a forged grant was allocated
        } else if (ctx.attack <= A_ROW_CRC) {
            where = !attacked.replay_ok ? S_REPLAY : (nrows == 0 ? S_UNREAD : S_NOT_VISIBLE);
            if (attacked.replay_ok && nrows > 0 && attacked.c_commit) ++escaped[ctx.attack], ++k.visibility_events;
        } else if (ctx.attack == A_CHECKER_FAULT) {
            where = !attacked.checker_ok ? S_FAULT : S_NOT_VISIBLE;
            if (attacked.c_commit) ++escaped[ctx.attack], ++k.visibility_events;
        } else {
            where = !attacked.deadline_ok ? S_DEADLINE : S_NOT_VISIBLE;
            if (attacked.c_commit) ++escaped[ctx.attack], ++k.visibility_events;
        }
        ++matrix[ctx.attack][where];
    }

    std::printf("{\"campaign\": \"%s\", \"contract\": \"%s\", \"seed\": %" PRIu64 ", \"frame_range\": %" PRIu64
                ", \"shard\": [%" PRIu64 ", %" PRIu64 "], \"slack\": %" PRId64 ",\n",
                attack ? "attack" : "honest", CONTRACT_DIGEST, seed, frames, shard, nshard, slack);
    std::printf("\"dims\": {\"N\": %d, \"DS\": %d, \"DB\": %d, \"NCAND\": %d, \"RMAX\": %d, \"NCLS\": %d},\n", N, DS, DB, NCAND, RMAX, NCLS);
    print_counters(k);
    std::printf(",\n\"by_regime\": {");
    for (int g = 0; g < NREG; ++g) {
        std::printf("%s\"%s\": {", g ? ", " : "", REGIME_NAME[g]);
        for (int s = 0; s < 2; ++s) {
            std::printf("%s\"%s\": {\"destinations\": %" PRIu64 ", \"W\": %" PRIu64 ", \"WQ\": %" PRIu64 ", \"stop_depth\": [",
                        s ? ", " : "", s == SCHED_GAP ? "gap" : "level", k.dest[g][s], k.W[g][s], k.WQ[g][s]);
            for (int t = 0; t <= DB; ++t) std::printf("%s%" PRIu64, t ? ", " : "", k.stop[g][s][t]);
            std::printf("]}");
        }
        std::printf("}");
    }
    std::printf("}");
    if (attack) {
        std::printf(",\n\"stops\": [");
        for (int s = 0; s < NSTOP; ++s) std::printf("%s\"%s\"", s ? ", " : "", STOP_NAME[s]);
        std::printf("],\n\"attacks\": [\n");
        for (int a = 0; a < NATTACK; ++a) {
            std::printf("  {\"name\": \"%s\", \"frames\": %" PRIu64 ", \"escaped\": %" PRIu64 ", \"stopped\": [", ATTACK_NAME[a],
                        tried[a], escaped[a]);
            for (int s = 0; s < NSTOP; ++s) std::printf("%s%" PRIu64, s ? ", " : "", matrix[a][s]);
            std::printf("]");
            if (a <= A_REPLAYED_WITNESS) {
                std::printf(", \"checker_reason\": [");
                for (int q = 0; q <= R_RESCUE_PREDICATE; ++q) std::printf("%s%" PRIu64, q ? ", " : "", reasons[a][q]);
                std::printf("]");
            }
            std::printf("}%s\n", a + 1 < NATTACK ? "," : "");
        }
        std::printf("],\n\"checker_reasons\": [\"ok\", \"refused\", \"frame\", \"epoch\", \"destination\", \"digest\", "
                    "\"request\", \"rescue_flag\", \"cardinality\", \"masks\", \"closure\", \"tie_flag\", \"rescue_predicate\"]");
    }
    std::printf("}\n");
    return (k.identity_events || k.visibility_events || k.admission_events || k.liveness_events) ? 1 : 0;
}
