// C simulation testbench for the ACCORD-IC kernels.
//
//   tb_accord <golden.txt>
//
// Part 1 replays the golden vectors written by scripts/make_golden.py and compares every output
// of every frame bit for bit with the Python reference: exit flag, requests, visible logits,
// committed degrees, the correction, the five Commit conditions, stop depths, plane counts,
// checker reasons, cycle count and the sidecar's own witnesses; and, for trunk cases, the
// evidence produced from the lattice.
//
// Part 2 attacks the trusted side directly with attacks no vector can express (a grant is a
// keyed tag, so a Python file cannot carry a valid one): modified and replayed grants, a second
// Commit, and a gate that re-derives Adm_C against grants minted under different base logits.
//
// Exit status is zero only if every check passes.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>

#include "accord_frame.h"
#include "accord_top.h"
#include "accord_trunk.h"

using namespace accord;

namespace {

struct Tally {
    long checks = 0, fails = 0;
    int shown = 0;
    void ok(bool good, const char* what, long long got = 0, long long want = 0, const char* ctx = "") {
        ++checks;
        if (good) return;
        ++fails;
        if (shown++ < 25)
            std::printf("  MISMATCH %s%s%s  got %lld  want %lld\n", ctx, *ctx ? ": " : "", what, got, want);
    }
    // A check that the random frames have reached a situation. The two built-in contracts must; with
    // ACCORD_ANY_CONTRACT (make csim-manifest) a contract that does not is told so, and nothing has failed.
    void reached(bool good, const char* what, long long got = 0, long long want = 0, const char* ctx = "") {
#if defined(ACCORD_ANY_CONTRACT)
        if (!good) { std::printf("  not reached with this contract: %s\n", what); return; }
#endif
        ok(good, what, got, want, ctx);
    }
};

// The margins of the frames drawn here lie below the exit threshold of the contract.
constexpr i64 LEAD_HI = THETA_EXIT - 1 < 400000 ? THETA_EXIT - 1 : 400000;
constexpr i64 LEAD_LO = LEAD_HI / 800;
static_assert(LEAD_HI >= 2, "with this exit threshold every frame exits: there is no relation work to simulate");

struct Reader {
    std::ifstream in;
    explicit Reader(const char* path) : in(path) {}
    bool good() const { return static_cast<bool>(in); }
    long long num() {
        long long v = 0;
        in >> v;
        if (!in) { std::fprintf(stderr, "golden file ended early\n"); std::exit(2); }
        return v;
    }
    std::string word() {
        std::string w;
        in >> w;
        if (!in) { std::fprintf(stderr, "golden file ended early\n"); std::exit(2); }
        return w;
    }
    void expect(const char* kw) {
        const std::string w = word();
        if (w != kw) { std::fprintf(stderr, "golden format: expected %s, got %s\n", kw, w.c_str()); std::exit(2); }
    }
};

// ---- declarative hostile-sidecar operations (same codes as scripts/make_golden.py) ----
enum { W_MEMBERS = 1, W_QMASK, W_CMASK, W_FRAME, W_EPOCH, W_DEST, W_RREQ, W_RCLAIM, W_TIE, W_RESCUE, W_DIGEST };
enum { E_ROW_EPOCH = 1, E_ROW_ID, E_ROW_CRC, E_PAYLOAD, E_ROW_FRAME };

struct WitOp { int code; std::vector<long long> args; };
struct WitSpec { int dest; bool reseal; std::vector<WitOp> ops; };
struct EvOp { int code, j, c; long long v; };

struct CaseHooks {
    std::vector<WitSpec> wit;
    std::vector<EvOp> ev;
    std::vector<Grant> forged;
};

void apply_witness(const WitSpec& s, Witness& w) {
    for (const WitOp& op : s.ops) {
        const auto& a = op.args;
        switch (op.code) {
            case W_MEMBERS:
                w.nmem = static_cast<int>(a.size());
                for (int m = 0; m < MAXMEM; ++m) w.members[m] = m < w.nmem ? static_cast<int>(a[m]) : 0;
                break;
            case W_QMASK: w.qmask = static_cast<int>(a[0]); break;
            case W_CMASK: w.cmask.set(static_cast<int>(a[0]), static_cast<int>(a[1])); break;
            case W_FRAME: w.frame = a[0]; break;
            case W_EPOCH: w.epoch = a[0]; break;
            case W_DEST: w.dest = static_cast<int>(a[0]); break;
            case W_RREQ: w.r_req = static_cast<int>(a[0]); break;
            case W_RCLAIM: w.r_claim = static_cast<int>(a[0]); break;
            case W_TIE: w.tie_claim = a[0] != 0; break;
            case W_RESCUE: w.rescue = a[0] != 0; break;
            case W_DIGEST: w.digest = static_cast<u16>(w.digest ^ static_cast<u16>(a[0])); break;
            default: std::fprintf(stderr, "unknown witness op %d\n", op.code); std::exit(2);
        }
    }
    if (s.reseal) seal(w);
}

void witness_hook(void* ctx, int dest, const Evidence&, Witness& w) {
    const CaseHooks* h = static_cast<const CaseHooks*>(ctx);
    for (const WitSpec& s : h->wit)
        if (s.dest == dest) apply_witness(s, w);
}

void evidence_hook(void* ctx, Evidence& ev) {
    const CaseHooks* h = static_cast<const CaseHooks*>(ctx);
    for (const EvOp& o : h->ev) {
        switch (o.code) {
            case E_ROW_EPOCH: ev.row_epoch[o.j] = static_cast<i32>(o.v); break;
            case E_ROW_ID: ev.row_id[o.j] = static_cast<i32>(o.v); break;
            case E_ROW_CRC: ev.row_crc[o.j] = static_cast<i32>(o.v); break;
            case E_PAYLOAD: set_payload(ev, o.j, o.c, o.v); break;
            case E_ROW_FRAME: ev.row_frame[o.j] = static_cast<i32>(o.v); break;
            default: std::fprintf(stderr, "unknown evidence op %d\n", o.code); std::exit(2);
        }
    }
}

int forged_hook(void* ctx, Grant* out, int cap) {
    const CaseHooks* h = static_cast<const CaseHooks*>(ctx);
    int n = 0;
    for (const Grant& g : h->forged) if (n < cap) out[n++] = g;
    return n;
}

// ------------------------------------------------------------------------ part 1: golden
void read_evidence(Reader& r, Evidence& ev, i64 frame, i64 epoch) {
    for (int i = 0; i < N; ++i) for (int c = 0; c < DS; ++c) set_score(ev.s, QUERY, i, c, r.num());
    for (int i = 0; i < N; ++i) for (int c = 0; c < DS; ++c) set_score(ev.s, KEY, i, c, r.num());
    for (int i = 0; i < N; ++i) for (int c = 0; c < DC; ++c) set_payload(ev, i, c, r.num());
    for (int i = 0; i < N; ++i) ev.row_epoch[i] = static_cast<i32>(r.num());
    for (int i = 0; i < N; ++i) ev.row_id[i] = static_cast<i32>(r.num());
    for (int i = 0; i < N; ++i) ev.row_crc[i] = static_cast<i32>(r.num());
    for (int i = 0; i < N; ++i) ev.row_frame[i] = static_cast<i32>(r.num());
    ev.frame = frame;
    ev.epoch = epoch;
}

void streams_case(const FrameIn& in, const u64 (*H)[LAT_WORDS], const CaseHooks& hk, const FrameOut& ref, Tally& t, const char* ctx);

int golden(const char* path, Tally& t, Tally& top) {
    Reader r(path);
    if (!r.good()) { std::fprintf(stderr, "cannot open %s\n", path); return 2; }
    r.expect("ACCORD_GOLDEN");
    r.num();
    const std::string digest = r.word();
    if (digest != CONTRACT_DIGEST) {
        std::fprintf(stderr, "golden vectors are for contract %s, the kernels were built for %s\n",
                     digest.c_str(), CONTRACT_DIGEST);
        return 2;
    }
    r.expect("NCASES");
    const long ncases = static_cast<long>(r.num());
    long trunk_cases = 0, witnesses = 0, stream_cases = 0;

    for (long idx = 0; idx < ncases; ++idx) {
        r.expect("CASE");
        r.num();
        const std::string tag = r.word();
        char ctx[96];
        std::snprintf(ctx, sizeof ctx, "case %ld (%s)", idx, tag.c_str());

        FrameIn in{};
        in.frame = r.num();
        in.epoch = r.num();
        in.scheduler = static_cast<int>(r.num());
        in.slack = r.num();
        in.checker_fault = r.num() != 0;
        in.extra_cycles = r.num();
        for (int c = 0; c < NCLS; ++c) in.zB[c] = r.num();
        const bool has_h = r.num() != 0;
        static u64 H[N][LAT_WORDS];
        if (has_h) for (int i = 0; i < N; ++i) for (int d = 0; d < D; ++d) set_entry(H[i], d, r.num());
        Evidence given{};
        read_evidence(r, given, in.frame, in.epoch);

        CaseHooks hk;
        r.expect("WIT");
        for (long n = r.num(); n > 0; --n) {
            WitSpec s;
            s.dest = static_cast<int>(r.num());
            s.reseal = r.num() != 0;
            for (long k = r.num(); k > 0; --k) {
                WitOp op;
                op.code = static_cast<int>(r.num());
                for (long a = r.num(); a > 0; --a) op.args.push_back(r.num());
                s.ops.push_back(op);
            }
            hk.wit.push_back(s);
        }
        r.expect("EV");
        for (long n = r.num(); n > 0; --n) {
            EvOp o;
            o.code = static_cast<int>(r.num()); o.j = static_cast<int>(r.num());
            o.c = static_cast<int>(r.num()); o.v = r.num();
            hk.ev.push_back(o);
        }
        r.expect("FORGE");
        for (long n = r.num(); n > 0; --n) {
            Grant g{};
            g.frame = r.num(); g.epoch = r.num(); g.dest = static_cast<int>(r.num());
            g.r_commit = static_cast<int>(r.num()); g.nmem = static_cast<int>(r.num());
            for (int m = 0; m < 4; ++m) { const long long v = r.num(); if (m < RMAX) g.members[m] = static_cast<int>(v); }
            g.rescue = r.num() != 0; g.tag = static_cast<u64>(r.num());
            hk.forged.push_back(g);
        }

        // trunk: the evidence of a trunk case must be reproduced from the lattice
        if (has_h) {
            ++trunk_cases;
            Evidence mine{};
            trunk(H, in.frame, in.epoch, mine);
            bool same = true;
            for (int i = 0; i < N; ++i) {
                for (int part = QUERY; part <= KEY; ++part)
                    for (int c = 0; c < DS; ++c) same = same && score(mine.s, part, i, c) == score(given.s, part, i, c);
                for (int c = 0; c < DC; ++c) same = same && payload(mine, i, c) == payload(given, i, c);
                same = same && mine.row_crc[i] == given.row_crc[i] && mine.row_id[i] == given.row_id[i]
                       && mine.row_epoch[i] == given.row_epoch[i] && mine.row_frame[i] == given.row_frame[i];
            }
            t.ok(same, "trunk evidence", 0, 1, ctx);
            in.ev = mine;
        } else {
            in.ev = given;
        }

        Hooks hooks;
        hooks.ctx = &hk;
        hooks.witness = hk.wit.empty() ? nullptr : witness_hook;
        hooks.evidence_after_check = hk.ev.empty() ? nullptr : evidence_hook;
        hooks.forged_grants = hk.forged.empty() ? nullptr : forged_hook;
        FrameOut out{};
        run_frame(in, hooks, out);

        r.expect("EXPECT");
        t.ok(out.exit == (r.num() != 0), "exit", out.exit, 0, ctx);
        for (int i = 0; i < N; ++i) { const long long w = r.num(); t.ok(out.R[i] == w, "R", out.R[i], w, ctx); }
        for (int c = 0; c < NCLS; ++c) { const long long w = r.num(); t.ok(out.z[c] == w, "z", out.z[c], w, ctx); }
        { const long long w = r.num(); t.ok(out.c_commit == w, "c_commit", out.c_commit, w, ctx); }
        for (int i = 0; i < N; ++i) { const long long w = r.num(); t.ok(out.Rhat[i] == w, "Rhat", out.Rhat[i], w, ctx); }
        for (int c = 0; c < NCLS; ++c) { const long long w = r.num(); t.ok(out.dz[c] == w, "dz", out.dz[c], w, ctx); }
        const bool got[5] = {out.adm_ok, out.replay_ok, out.range_ok, out.deadline_ok, out.checker_ok};
        const char* names[5] = {"adm_ok", "replay_ok", "range_ok", "deadline_ok", "checker_ok"};
        for (int f = 0; f < 5; ++f) { const long long w = r.num(); t.ok(got[f] == (w != 0), names[f], got[f], w, ctx); }
        for (int i = 0; i < N; ++i) { const long long w = r.num(); t.ok(out.stop[i] == w, "stop", out.stop[i], w, ctx); }
        for (int i = 0; i < N; ++i) { const long long w = r.num(); t.ok(out.W[i] == w, "W", out.W[i], w, ctx); }
        for (int i = 0; i < N; ++i) { const long long w = r.num(); t.ok(out.WQ[i] == w, "WQ", out.WQ[i], w, ctx); }
        for (int i = 0; i < N; ++i) { const long long w = r.num(); t.ok(out.verdict[i] == w, "verdict", out.verdict[i], w, ctx); }
        { const long long w = r.num(); t.ok(out.forged_rejected == w, "forged_rejected", out.forged_rejected, w, ctx); }
        { const long long w = r.num(); t.ok(out.cycles == w, "cycles", static_cast<long long>(out.cycles), w, ctx); }
        for (int i = 0; i < N; ++i) {
            const Witness& s = out.sidecar[i];
            const long long rc = r.num(), nm = r.num();
            long long mem[4];
            for (int m = 0; m < 4; ++m) mem[m] = r.num();
            const long long qm = r.num(), tie = r.num(), resc = r.num();
            t.ok(s.r_claim == rc, "witness r_claim", s.r_claim, rc, ctx);
            t.ok(s.nmem == nm, "witness members", s.nmem, nm, ctx);
            for (int m = 0; m < nm && m < MAXMEM; ++m) t.ok(s.members[m] == mem[m], "witness member", s.members[m], mem[m], ctx);
            t.ok(s.qmask == qm, "witness qmask", s.qmask, qm, ctx);
            t.ok(s.tie_claim == (tie != 0), "witness tie", s.tie_claim, tie, ctx);
            t.ok(s.rescue == (resc != 0), "witness rescue", s.rescue, resc, ctx);
            for (int j = 0; j < NCAND; ++j) { const long long w = r.num(); t.ok(s.cmask.of(j) == w, "witness cmask", s.cmask.of(j), w, ctx); }
            const long long dg = r.num();
            t.ok(s.digest == dg, "witness digest", s.digest, dg, ctx);
            if (rc != 0 || dg != 0) ++witnesses;
        }
        // the same case through the two IP top levels; a forged grant has no port to arrive on, so the
        // cases that inject one are served at kernel level only
        if (hk.forged.empty()) { streams_case(in, has_h ? H : nullptr, hk, out, top, ctx); ++stream_cases; }
    }
    std::printf("streams: %ld of the cases replayed through the two IP top levels\n", stream_cases);
    std::printf("golden: %ld cases (%ld trunk), %ld witnesses compared, contract %s\n", ncases, trunk_cases,
                witnesses, CONTRACT_DIGEST);
    return 0;
}

// ---------------------------------------------------------------------- part 2: attacks
struct Lcg {
    u64 s;
    explicit Lcg(u64 seed) : s(seed) {}
    u32 next() { s = s * 6364136223846793005ULL + 1442695040888963407ULL; return static_cast<u32>(s >> 33); }
    i64 range(i64 lo, i64 hi) { return lo + static_cast<i64>(next() % static_cast<u32>(hi - lo + 1)); }
};

void random_evidence(Lcg& g, i64 frame, i64 epoch, Evidence& ev) {
    for (int i = 0; i < N; ++i) {
        for (int c = 0; c < DS; ++c) { set_score(ev.s, QUERY, i, c, g.range(-160, 160)); set_score(ev.s, KEY, i, c, g.range(-160, 160)); }
        for (int c = 0; c < DC; ++c) set_payload(ev, i, c, g.range(-60, 60));
        ev.row_epoch[i] = static_cast<i32>(epoch);
        ev.row_frame[i] = static_cast<i32>(frame);
        ev.row_id[i] = i;
        ev.row_crc[i] = static_cast<i32>(payload_crc(ev.P[i]));
    }
    ev.frame = frame;
    ev.epoch = epoch;
}

// base logits whose winner leads every other class by about `lead`, winner class `a`
void logits_with_lead(Lcg& g, int a, i64 lead, i64 z[NCLS]) {
    for (int c = 0; c < NCLS; ++c) z[c] = g.range(-50, 50);
    i64 mx = -(1LL << 60);
    for (int c = 0; c < NCLS; ++c) if (c != a && z[c] > mx) mx = z[c];
    z[a] = mx + lead;
}

// the sidecar -> checker -> GCT loop of one frame under the given base logits
struct Minted {
    std::vector<Grant> grants;
    std::vector<Witness> witnesses;
    int R[N];
};

Minted mint(const Evidence& ev, const i64 zB[NCLS], int scheduler, i64 slack, Checker& chk, GCT& gct) {
    Minted m{};
    requests(zB, m.R);
    chk.begin_frame(ev.frame, ev.epoch, zB, false);
    RescueBudget budget;
    budget.init(zB);
    for (int i = 0; i < N; ++i) {
        if (m.R[i] == 0) continue;
        const ArcsResult res = ca_arcs(ev.s, i, m.R[i], slack, scheduler, budget);
        Witness w = to_witness(ev.frame, ev.epoch, i, m.R[i], res);
        seal(w);
        m.witnesses.push_back(w);
        const Verdict v = chk.check(ev, w);
        if (v.has_grant) { m.grants.push_back(v.grant); gct.allocate(v.grant); }
    }
    return m;
}

void attacks(Tally& t) {
    Lcg g(12345);
    int frames = 0, rescue_attack = 0;

    // --- arithmetic anchors (the vectors cover the rest) ---
    {
        const char* s = "123456789";
        u16 crc = 0xFFFF;
        for (const char* p = s; *p; ++p) crc = crc16_update(crc, static_cast<u8>(*p));
        t.ok(crc == 0x29B1, "CRC-16/CCITT-FALSE check value", crc, 0x29B1, "arith");
        t.ok(rne_shift(5, 1) == 2 && rne_shift(7, 1) == 4 && rne_shift(-5, 1) == -2 && rne_shift(-7, 1) == -4,
             "round-half-to-even shift", rne_shift(-5, 1), -2, "arith");
        t.ok(rne_div(5, 2) == 2 && rne_div(7, 2) == 4 && rne_div(-5, 2) == -2 && rne_div(-7, 2) == -4 && rne_div(15, 16) == 1,
             "round-half-to-even division", rne_div(-5, 2), -2, "arith");
        t.ok(sat(1000, 8) == 127 && sat(-1000, 8) == -128 && sat(5, 8) == 5, "saturation", sat(1000, 8), 127, "arith");
    }

    // --- grants that were not minted for this frame, or were modified, never enter the GCT ---
    for (int trial = 0; trial < 60 && frames < 12; ++trial) {
        Evidence ev{};
        const i64 frame = 1000 + trial, epoch = 7;
        random_evidence(g, frame, epoch, ev);
        i64 zB[NCLS];
        logits_with_lead(g, static_cast<int>(g.range(0, NCLS - 1)), LEAD_HI / 400, zB);
        Checker chk;
        GCT gct(frame, epoch);
        Minted m = mint(ev, zB, SCHED_GAP, -1, chk, gct);
        if (m.grants.empty()) continue;
        ++frames;
        const Grant good = m.grants[0];
        t.ok(checker_verify_token(good), "a minted grant verifies", 0, 1, "attack");

        GCT fresh(frame, epoch);
        t.ok(fresh.allocate(good), "first allocation", 0, 1, "attack");
        t.ok(!fresh.allocate(good), "a second grant for one destination is refused", 1, 0, "attack");

        auto refused = [&](Grant bad, const char* what) {
            GCT only(frame, epoch);
            t.ok(!only.allocate(bad), what, 1, 0, "attack");
        };
        Grant b;
        b = good; b.members[0] = (b.members[0] + 1) % N;            refused(b, "modified member");
        b = good; b.r_commit = good.r_commit == 1 ? 2 : 1;           refused(b, "modified degree");
        b = good; b.dest = (b.dest + 1) % N;                         refused(b, "redirected destination");
        b = good; b.rescue = !b.rescue;                              refused(b, "flipped rescue flag");
        b = good; b.nmem = good.nmem + 1;                            refused(b, "extra member");
        b = good; b.frame += 1;                                      refused(b, "wrong frame");
        b = good; b.epoch += 1;                                      refused(b, "wrong epoch");
        b = good; b.tag ^= 1;                                        refused(b, "flipped tag bit");
        b = good; b.tag = 0;                                         refused(b, "zero tag");
        {
            GCT next_frame(frame + 1, epoch);                        // a grant replayed into the next frame
            t.ok(!next_frame.allocate(good), "grant replayed into the next frame", 1, 0, "attack");
            GCT next_epoch(frame, epoch + 1);
            t.ok(!next_epoch.allocate(good), "grant replayed into the next epoch", 1, 0, "attack");
        }

        // evidence of another frame or epoch is refused by the checker, whatever the witness says
        {
            const Witness& w0 = m.witnesses[0];
            Evidence stale = ev;
            stale.epoch += 1;
            Checker c1;
            c1.begin_frame(frame, epoch, zB, false);
            t.ok(c1.check(stale, w0).reason == R_EPOCH, "evidence of another epoch", c1.check(stale, w0).reason, R_EPOCH, "attack");
            stale = ev;
            stale.frame += 1;
            Checker c2;
            c2.begin_frame(frame, epoch, zB, false);
            t.ok(c2.check(stale, w0).reason == R_EPOCH, "evidence of another frame", 0, R_EPOCH, "attack");
            Checker c3;                                                 // the honest pair is accepted
            c3.begin_frame(frame, epoch, zB, false);
            t.ok(c3.check(ev, w0).ok, "the honest witness is accepted", 0, 1, "attack");
        }

        // a second Commit has no effect
        Retired o1{}, o2{};
        Gate gate;
        gate.commit(zB, m.R, gct, ev, 100, false, o1);
        o2 = o1;
        i64 other[NCLS];
        for (int c = 0; c < NCLS; ++c) other[c] = zB[c] + 999;
        gate.commit(other, m.R, gct, ev, 100, true, o2);
        bool same = true;
        for (int c = 0; c < NCLS; ++c) same = same && o1.z[c] == o2.z[c] && o1.dz[c] == o2.dz[c];
        t.ok(same && o1.c_commit == o2.c_commit, "a frame retires exactly once", 0, 1, "attack");

        // the visible vector is z_B or z_B + dz_G, nothing else (Theorem 1, checked on live frames)
        bool is_base = true, is_corr = true;
        for (int c = 0; c < NCLS; ++c) { is_base = is_base && o1.z[c] == zB[c]; is_corr = is_corr && o1.z[c] == zB[c] + o1.dz[c]; }
        t.ok(o1.c_commit ? is_corr : is_base, "visible logits are z_B or z_B + dz_G", 0, 1, "attack");
    }
    t.reached(frames >= 8, "attack frames", frames, 8, "attack");

    // --- the gate re-derives Adm_C: a rescue grant minted under larger margins fails it under the real z_B ---
    for (int trial = 0; trial < 400 && rescue_attack < 4; ++trial) {
        Evidence ev{};
        const i64 frame = 5000 + trial, epoch = 3;
        random_evidence(g, frame, epoch, ev);
        const int a = static_cast<int>(g.range(0, NCLS - 1));
        i64 zA[NCLS], zB[NCLS];
        logits_with_lead(g, a, LEAD_HI / 200, zA);        // small margins: the omission predicate never admits
        for (int c = 0; c < NCLS; ++c) zB[c] = zA[c];
        zB[a] += LEAD_HI + LEAD_HI / 200 < THETA_EXIT ? LEAD_HI : LEAD_HI - LEAD_HI / 200;     // same winner and rival, far larger margins
        int RA[N], RB[N];
        requests(zA, RA);
        requests(zB, RB);
        bool same_req = true;
        for (int i = 0; i < N; ++i) same_req = same_req && RA[i] == RB[i];
        if (!same_req || exit_test(zB)) continue;
        Checker chkB;
        GCT gct(frame, epoch);
        Minted m = mint(ev, zB, SCHED_GAP, 6, chkB, gct);     // finite slack leaves Top-2 open
        bool has_rescue = false;
        for (const Grant& gr : m.grants) has_rescue = has_rescue || gr.rescue;
        if (!has_rescue) continue;
        ++rescue_attack;
        Retired out{};
        Gate gate;
        gate.commit(zA, RA, gct, ev, 100, false, out);
        t.ok(!out.adm_ok, "Adm_C fails for a rescue the real z_B does not admit", out.adm_ok, 0, "attack");
        bool base = true;
        for (int c = 0; c < NCLS; ++c) base = base && out.z[c] == zA[c];
        t.ok(out.c_commit == 0 && base, "the frame retires z_B", out.c_commit, 0, "attack");
    }
    t.reached(rescue_attack >= 1, "a rescue that smaller margins do not admit", rescue_attack, 1, "attack");
    std::printf("attacks: %d live frames, %d rescue-mismatch frames\n", frames, rescue_attack);
}

// ------------------------------------------------------- part 3: the two IP top levels
// The synthesisable tops (accord_producer, accord_checker) run stream to stream, with the payload buffer
// between them. streams_case replays one golden case through them and requires the visible result of
// run_frame; tops() adds what a vector cannot express: packets of other frames, a producer that stops, a
// reused frame ID, a flood of records, payload rows of another frame, a slot overwritten by a later frame,
// the frame window, frames that left the gate before the producer came to them, an evidence packet cut short,
// and the TLAST of an output burst.
struct Rig {
    axis_stream frame, base, evidence, witness, out;
    u32 payload[PAYLOAD_WORDS];         // the payload buffer: written by the producer IP, read by the checker IP
    u32 pc[PC_COUNT], cc[CC_COUNT];
    Rig() { for (u32& w : payload) w = 0; for (u32& w : pc) w = 0; for (u32& w : cc) w = 0; }
};

// What the block design shows the producer IP as `retired`: the output packets the checker IP has written. The tap in front
// of the producer numbers the frames (g_offered); g_admitted follows those the producer IP has taken.
u32 g_retired = 0, g_admitted = 0, g_offered = 0;

// A frame packet at the producer's port, as the tap hands it on.
void offer_frame(Rig& rig, const FrameIn& f, const u64 H[N][LAT_WORDS]) { write_frame(rig.frame, f.frame, f.epoch, g_offered++, f.zB, H); }

// The producer IP on the frame packet at its port; true when it took the packet. The testbench serves frames
// one at a time unless a case keeps the count itself, so every frame before this one counts as retired and this
// one does not (in the cases where the testbench plays the trunk, frames retire that the producer never took).
bool produce(Rig& rig, int scheduler, i64 slack, bool own_window = false) {
    if (!own_window) g_retired = g_admitted;
    const std::size_t before = rig.frame.size();
    accord_producer(rig.frame, rig.evidence, rig.witness, rig.payload, &g_retired, &scheduler, &slack, rig.pc);
    const bool taken = before - rig.frame.size() > 2;       // a frame that has to wait keeps all but its first two words
    if (taken) ++g_admitted;
    return taken;
}

// The checker IP on the base packet at its port: one frame leaves the gate.
void check(Rig& rig, bool* expired, bool fault, u32 burst) {
    accord_checker(rig.base, rig.evidence, rig.witness, rig.out, rig.payload, expired, &fault, &burst, rig.cc);
    ++g_retired;
}

// The evidence packet of a frame: the score words of `ev`.
void evidence_to_stream(const Evidence& ev, axis_stream& s) {
    write_evidence(s, ev.frame, ev.epoch, ev.s);
}

struct Visible {
    int id, epoch;
    u32 flags;
    i64 z[NCLS];
    int tlast;          // words of the packet that carried TLAST
    bool last_word;     // ... and whether its last word did
};

Visible read_visible(axis_stream& s) {
    Visible v{};
    axis_t x = s.read();
    v.id = head_id(axis_word(x));
    v.epoch = head_epoch(axis_word(x));
    v.tlast += axis_last(x) ? 1 : 0;
    x = s.read();
    v.flags = axis_word(x);
    v.tlast += axis_last(x) ? 1 : 0;
    for (int c = 0; c < NCLS; ++c) {
        x = s.read();
        v.z[c] = static_cast<i32>(axis_word(x));
        v.tlast += axis_last(x) ? 1 : 0;
        v.last_word = axis_last(x);
    }
    return v;
}

// late: the frame's deadline had passed. The checker IP then retires z_B without evaluating the other
// obligations, while the reference evaluates all of them, so only DeadlineOK is compared.
void compare_visible(const Visible& v, const FrameIn& in, const FrameOut& ref, Tally& t, const char* ctx, bool late = false) {
    bool same = v.id == static_cast<int>(in.frame) && v.epoch == static_cast<int>(in.epoch);
    for (int c = 0; c < NCLS; ++c) same = same && v.z[c] == ref.z[c];
    t.ok(same, "stream: visible logits", 0, 1, ctx);
    t.ok(((v.flags & OF_COMMIT) != 0) == (ref.c_commit != 0), "stream: c_commit", v.flags, ref.c_commit, ctx);
    t.ok(((v.flags & OF_EXIT) != 0) == ref.exit, "stream: exit", v.flags, ref.exit, ctx);
    if (late && !ref.exit) {
        t.ok((v.flags & OF_DEADLINE) == 0 && !ref.deadline_ok, "stream: DeadlineOK false past the deadline", v.flags, 0, ctx);
    } else if (!ref.exit) {
        const bool got[5] = {(v.flags & OF_ADM) != 0, (v.flags & OF_REPLAY) != 0, (v.flags & OF_RANGE) != 0,
                             (v.flags & OF_DEADLINE) != 0, (v.flags & OF_CHECKER) != 0};
        const bool want[5] = {ref.adm_ok, ref.replay_ok, ref.range_ok, ref.deadline_ok, ref.checker_ok};
        for (int f = 0; f < 5; ++f) t.ok(got[f] == want[f], "stream: obligation flag", got[f], want[f], ctx);
    }
}

// One golden case through the two IPs. H is the lattice of a trunk case, or null when the evidence is given
// (then the testbench plays the trunk and the producer's certification stage does the rest).
void streams_case(const FrameIn& in, const u64 (*H)[LAT_WORDS], const CaseHooks& hk, const FrameOut& ref, Tally& t, const char* ctx) {
    static Rig rig;
    static Evidence changed;
    if (H != nullptr) {
        offer_frame(rig, in, H);
        t.ok(produce(rig, in.scheduler, in.slack), "stream: the producer takes the frame", 0, 1, ctx);
    } else if (!ref.exit) {
        // payload rows changed after the check: the rows the replay stage will read out of the payload buffer
        changed = in.ev;
        if (!hk.ev.empty()) evidence_hook(const_cast<CaseHooks*>(&hk), changed);
        write_payload(rig.payload, changed, in.frame);
        evidence_to_stream(in.ev, rig.evidence);
        producer_certify(in.frame, in.epoch, in.zB, ranked(in.zB), in.ev.s, in.scheduler, in.slack, rig.witness, rig.pc);
    }
    // a hostile producer: the case's witness rewrites, applied to the records on their way to the checker
    if (!hk.wit.empty()) {
        axis_stream through;
        while (!rig.witness.empty()) {
            u32 words[WIT_WORDS];
            for (int n = 0; n < WIT_WORDS; ++n) words[n] = axis_word(rig.witness.read());
            if (head_kind(words[0]) == WK_WITNESS) {
                Witness w{};
                unpack_witness(words, w);
                const int dest = w.dest;
                for (const WitSpec& s : hk.wit) if (s.dest == dest) apply_witness(s, w);
                // a rewrite that moves the record to another frame or epoch is one the checker IP drops at its
                // port; the kernel-level reference rejects it with the reasons frame or epoch. Same visible result.
                pack_witness(w, words);
            }
            write_record(through, words);
        }
        while (!through.empty()) rig.witness.write(through.read());
    }
    write_base(rig.base, in.frame, in.epoch, in.zB);
    bool expired = ref.cycles > T_MAX;                     // what the deadline timer of the block design reports
    check(rig, &expired, in.checker_fault, 1);
    const Visible v = read_visible(rig.out);
    compare_visible(v, in, ref, t, ctx, expired);
    t.ok((v.flags & OF_ID) != 0, "stream: frame ID accepted", v.flags, OF_ID, ctx);
    t.ok(v.tlast == 1 && v.last_word, "stream: TLAST on the last word of the output packet", v.tlast, 1, ctx);
    t.ok(rig.out.empty() && rig.base.empty() && rig.frame.empty(), "stream: one packet per frame", 0, 0, ctx);
    // an expired frame leaves the producer's packets behind; the next frame with relation work drops them by their ID
    // (one that exits leaves at once and looks at neither queue)
    if (!expired && !ref.exit) t.ok(rig.evidence.empty() && rig.witness.empty(), "stream: producer packets consumed", 0, 0, ctx);
}

void tops(Tally& t) {
    Lcg g(777);
    Rig rig;
    bool no = false, yes = true;
    int frames = 0, next_id = 100;
    static FrameIn in;
    static FrameOut ref;
    static u64 H[N][LAT_WORDS];
    auto draw = [&](i64 lead_lo, i64 lead_hi) {             // a new non-exiting frame, and what the reference makes of it
        for (;;) {
            in = FrameIn{};
            in.frame = next_id++; in.epoch = 11 + (next_id % 5); in.scheduler = static_cast<int>(g.range(0, 1)); in.slack = -1;
            logits_with_lead(g, static_cast<int>(g.range(0, NCLS - 1)), g.range(lead_lo, lead_hi), in.zB);
            if (exit_test(in.zB)) continue;
            for (int i = 0; i < N; ++i) for (int d = 0; d < D; ++d) set_entry(H[i], d, g.range(-60, 60));
            trunk(H, in.frame, in.epoch, in.ev);
            run_frame(in, Hooks{}, ref);
            return;
        }
    };
    auto give = [&]() {                                     // ... through the producer IP
        offer_frame(rig, in, H);
        t.ok(produce(rig, in.scheduler, in.slack), "tops: the producer takes the frame", 0, 1, "tops");
    };
    auto fresh = [&](i64 lead_lo, i64 lead_hi) { draw(lead_lo, lead_hi); give(); };
    auto serve = [&](bool* expired, bool fault, u32 burst = 1) {
        write_base(rig.base, in.frame, in.epoch, in.zB);
        check(rig, expired, fault, burst);
        return read_visible(rig.out);
    };
    auto granted_rows = [&](bool granted[N]) {              // the rows the reference grants in this frame
        int n = 0;
        for (int j = 0; j < N; ++j) granted[j] = false;
        for (int i = 0; i < N; ++i)
            if (ref.verdicts[i].has_grant)
                for (int m = 0; m < ref.verdicts[i].grant.nmem; ++m) {
                    const int j = ref.verdicts[i].grant.members[m];
                    if (!granted[j]) { granted[j] = true; ++n; }
                }
        return n;
    };
    auto until = [&](auto wanted, const char* what) {       // the next frame that is as wanted, through the producer IP
        for (int n = 0; n < 20000; ++n) {
            draw(LEAD_LO, LEAD_HI);
            if (wanted()) { give(); return; }
        }
        std::printf("no frame in 20,000 random ones %s: with this contract there is nothing to simulate\n", what);
        std::exit(1);
    };
    // ... one the reference commits, with the correction of at least one destination
    auto committing = [&]() { until([&]() { bool any[N]; return ref.c_commit && granted_rows(any) > 0; }, "commits a correction"); };
    auto asking = [&]() { until([&]() { bool any = false; for (int i = 0; i < N; ++i) any = any || ref.R[i] > 0; return any; }, "requests anything"); };
    auto tag2 = [&](int j) -> u32& { return rig.payload[payload_at(in.frame, j) + DC / 4 + 1]; };   // row epoch and frame ID
    auto is_base = [&](const Visible& v) {
        bool base = (v.flags & OF_COMMIT) == 0;
        for (int c = 0; c < NCLS; ++c) base = base && v.z[c] == in.zB[c];
        return base;
    };
    auto drain = [&]() { while (!rig.evidence.empty()) rig.evidence.read(); while (!rig.witness.empty()) rig.witness.read(); };
    auto evidence_words = [&](u32 words[EVID_WORDS]) { for (int n = 0; n < EVID_WORDS; ++n) words[n] = axis_word(rig.evidence.read()); };
    auto put_evidence = [&](const u32 words[EVID_WORDS]) { for (int n = 0; n < EVID_WORDS; ++n) rig.evidence.write(axis_make(words[n], n == EVID_WORDS - 1)); };
    static u32 words[EVID_WORDS];

    // producer and checker end to end on random lattices: the visible result of run_frame
    fresh(LEAD_LO, LEAD_HI);
    compare_visible(serve(&no, false), in, ref, t, "tops: end to end");
    const u32 f0 = rig.cc[CC_FRAMES], p0 = rig.pc[PC_FRAMES], d0 = rig.cc[CC_DROPPED];
    const u32 reached0 = rig.cc[CC_COMMIT] + rig.cc[CC_FAIL_RANGE];
    for (int n = 0; n < 24; ++n) {
        fresh(LEAD_LO, LEAD_HI);
        const Visible v = serve(&no, false);
        compare_visible(v, in, ref, t, "tops: end to end");
        ++frames;
    }
    t.ok(rig.cc[CC_FRAMES] == f0 + 24 && rig.pc[PC_FRAMES] == p0 + 24 && rig.cc[CC_DROPPED] == d0, "tops: counters after 24 frames",
         rig.cc[CC_FRAMES] - f0, 24, "tops");
    t.ok(rig.cc[CC_COMMIT] + rig.cc[CC_FAIL_RANGE] > reached0, "tops: frames reached Commit", rig.cc[CC_COMMIT], 1, "tops");

    // packets of another frame, and of this frame ID in another epoch, in front of the real ones are dropped
    {
        fresh(LEAD_LO, LEAD_HI);
        axis_stream ev2, wit2;
        Evidence stale = in.ev;
        stale.frame = (in.frame + 7) & ID_MASK;
        evidence_to_stream(stale, ev2);
        stale.frame = in.frame; stale.epoch = in.epoch + 1;                    // the same ID, one epoch on
        evidence_to_stream(stale, ev2);
        write_end_record(wit2, (in.frame + 7) & ID_MASK, in.epoch);
        write_end_record(wit2, in.frame, in.epoch + 1);
        while (!rig.evidence.empty()) ev2.write(rig.evidence.read());
        while (!rig.witness.empty()) wit2.write(rig.witness.read());
        while (!ev2.empty()) rig.evidence.write(ev2.read());
        while (!wit2.empty()) rig.witness.write(wit2.read());
        const u32 dropped = rig.cc[CC_DROPPED];
        const Visible v = serve(&no, false);
        compare_visible(v, in, ref, t, "tops: stale packets");
        t.ok(rig.cc[CC_DROPPED] == dropped + 4, "tops: four stale packets dropped", rig.cc[CC_DROPPED], dropped + 4, "tops");
    }
    // a malformed record (cut short) is dropped; the frame is still served from the complete records
    {
        asking();
        axis_stream wit2;
        wit2.write(axis_make(head_word(in.frame, in.epoch, WK_WITNESS), false));
        wit2.write(axis_make(0x12345u, true));
        while (!rig.witness.empty()) wit2.write(rig.witness.read());
        while (!wit2.empty()) rig.witness.write(wit2.read());
        const u32 dropped = rig.cc[CC_DROPPED];
        const Visible v = serve(&no, false);
        compare_visible(v, in, ref, t, "tops: malformed record");
        t.ok(rig.cc[CC_DROPPED] == dropped + 1, "tops: malformed record dropped", rig.cc[CC_DROPPED], dropped + 1, "tops");
    }
    // the bytes of a record behind its last candidate stand for nothing: whatever is in them, the claim is judged as it was
    if (NCAND % 4 != 0) {
        committing();
        axis_stream wit2;
        while (!rig.witness.empty()) {
            u32 rec[WIT_WORDS];
            for (int n = 0; n < WIT_WORDS; ++n) rec[n] = axis_word(rig.witness.read());
            if (head_kind(rec[0]) == WK_WITNESS) {
                rec[WIT_WORDS - 2] |= 0xFFFFFFFFu << (8 * (NCAND % 4));
                rec[WIT_WORDS - 1] = record_digest(rec);
            }
            write_record(wit2, rec);
        }
        while (!wit2.empty()) rig.witness.write(wit2.read());
        const Visible v = serve(&no, false);
        compare_visible(v, in, ref, t, "tops: bytes behind the last candidate");
    }
    // a producer that never ends the frame: the base logits retire with DeadlineOK false
    {
        asking();
        axis_stream wit2;
        int kept = 0;
        while (!rig.witness.empty()) {                         // drop the end record
            u32 rec[WIT_WORDS];
            for (int n = 0; n < WIT_WORDS; ++n) rec[n] = axis_word(rig.witness.read());
            if (head_kind(rec[0]) == WK_WITNESS) { write_record(wit2, rec); ++kept; }
        }
        while (!wit2.empty()) rig.witness.write(wit2.read());
        const Visible v = serve(&no, false);
        t.ok(is_base(v) && (v.flags & OF_DEADLINE) == 0 && kept > 0, "tops: a stalled producer retires the base logits", v.flags, 0, "tops");
    }
    // no evidence at all: the records wait for it in vain; the next frame drops what is left; an expired deadline
    {
        fresh(LEAD_LO, LEAD_HI);
        while (!rig.evidence.empty()) rig.evidence.read();
        const std::size_t records = rig.witness.size() / WIT_WORDS;
        const Visible v = serve(&no, false);
        t.ok(is_base(v) && (v.flags & OF_DEADLINE) == 0, "tops: no evidence retires the base logits", v.flags, 0, "tops");
        t.ok(rig.witness.size() == (records - 1) * WIT_WORDS,
             "tops: one record held back for its evidence, the rest untouched", static_cast<long long>(rig.witness.size()), 0, "tops");
        const u32 dropped = rig.cc[CC_DROPPED];
        fresh(LEAD_LO, LEAD_HI);                                    // the next frame drops what the last one left behind
        const Visible v2 = serve(&no, false);
        compare_visible(v2, in, ref, t, "tops: frame after a stalled one");
        t.ok(rig.cc[CC_DROPPED] == dropped + records, "tops: leftovers of the stalled frame dropped", rig.cc[CC_DROPPED],
             dropped + records, "tops");
        committing();
        const u32 grants = rig.cc[CC_GRANTS];
        const std::size_t waiting = rig.witness.size();
        const Visible v3 = serve(&yes, false);
        t.ok(is_base(v3) && (v3.flags & OF_DEADLINE) == 0, "tops: an expired deadline retires the base logits", v3.flags, 0, "tops");
        t.ok(rig.cc[CC_GRANTS] == grants && rig.witness.size() == waiting,
             "tops: past the deadline nothing more is taken or checked", rig.cc[CC_GRANTS], grants, "tops");
        fresh(LEAD_LO, LEAD_HI);                                    // what the expired frame left is dropped by the next one
        compare_visible(serve(&no, false), in, ref, t, "tops: frame after an expired one");
        t.ok(rig.evidence.empty() && rig.witness.empty(), "tops: queues empty again", 0, 0, "tops");
    }
    // an evidence packet cut short (the producer stopped inside it): this frame and the next lose their correction,
    // the one after is served again
    {
        committing();
        evidence_words(words);
        const int part = EVID_WORDS / 2 < 100 ? EVID_WORDS / 2 : 100;
        for (int n = 0; n < part; ++n) rig.evidence.write(axis_make(words[n], false));    // no TLAST: the packet never ends
        const Visible v = serve(&no, false);
        t.ok(is_base(v) && (v.flags & OF_DEADLINE) == 0, "tops: a packet cut short retires the base logits", v.flags, 0, "tops");
        committing();                                          // its evidence runs into the leftover and is dropped with it
        const u32 dropped = rig.cc[CC_DROPPED];
        const Visible v2 = serve(&no, false);
        t.ok(is_base(v2) && rig.cc[CC_DROPPED] > dropped, "tops: the packet behind a cut one is dropped with it", v2.flags, 0, "tops");
        committing();
        compare_visible(serve(&no, false), in, ref, t, "tops: served again after a cut packet");
        t.ok(rig.evidence.empty() && rig.witness.empty(), "tops: queues empty after recovery", 0, 0, "tops");
    }
    // a raised fault input retires the base logits
    {
        fresh(LEAD_LO, LEAD_HI);
        const Visible v = serve(&no, true);
        t.ok(is_base(v) && (v.flags & OF_CHECKER) == 0, "tops: fault input retires the base logits", v.flags, 0, "tops");
    }
    // evidence with a word outside the q10 format is not canonical evidence: the packet is dropped, nothing is
    // checked against it and the base logits retire
    {
        fresh(LEAD_LO, LEAD_HI);
        evidence_words(words);
        words[3] = (words[3] & 0xFFFF0000u) | (static_cast<u32>(1) << (BR - 1));    // one past the largest q10 word
        put_evidence(words);
        const u32 dropped = rig.cc[CC_DROPPED], grants = rig.cc[CC_GRANTS];
        const Visible v = serve(&no, false);
        t.ok(is_base(v) && (v.flags & OF_DEADLINE) == 0 && rig.cc[CC_DROPPED] == dropped + 1 && rig.cc[CC_GRANTS] == grants,
             "tops: out-of-format evidence is dropped", v.flags, 0, "tops");
        drain();
    }
    // the read port serves granted rows only, each once per frame: the row counter moves by the rows the reference
    // grants, also when several destinations were granted the same row
    {
        int shared = 0;
        for (int n = 0; n < 12; ++n) {
            committing();
            bool granted[N];
            const int rows = granted_rows(granted);
            int members = 0;
            for (int i = 0; i < N; ++i) if (ref.verdicts[i].has_grant) members += ref.verdicts[i].grant.nmem;
            shared += members - rows;
            const u32 before = rig.cc[CC_ROWS];
            compare_visible(serve(&no, false), in, ref, t, "tops: rows read");
            t.ok(rows > 0 && rig.cc[CC_ROWS] == before + static_cast<u32>(rows), "tops: one read per granted row", rig.cc[CC_ROWS] - before, rows, "tops");
        }
        t.reached(shared > 0, "tops: a row granted to more than one destination", shared, 1, "tops");
    }
    // payload rows of another frame in the slot: valid CRC, right owner, same epoch, but the frame ID of the next
    // frame. The checker grants as before (the score words are this frame's); replay refuses the rows.
    {
        committing();
        for (int j = 0; j < N; ++j) tag2(j) ^= 1u << 16;        // frame ID field of the row tag
        const u32 grants = rig.cc[CC_GRANTS];
        const Visible v = serve(&no, false);
        t.ok(is_base(v) && (v.flags & OF_REPLAY) == 0 && (v.flags & OF_DEADLINE) != 0 && rig.cc[CC_GRANTS] > grants,
             "tops: payload rows of another frame fail replay", v.flags, 0, "tops");
    }
    // ... and only granted rows are read: rows nobody was granted may hold anything at all
    {
        committing();
        bool granted[N];
        granted_rows(granted);
        int foreign = 0;
        for (int j = 0; j < N; ++j)
            if (!granted[j]) {
                for (int w = 0; w < PROW_WORDS; ++w) rig.payload[payload_at(in.frame, j) + w] = static_cast<u32>(g.next());
                ++foreign;
            }
        compare_visible(serve(&no, false), in, ref, t, "tops: ungranted rows are never read");
        t.reached(foreign > 0, "tops: a row that was not granted", foreign, 1, "tops");
    }
    // the other slots of the payload buffer may hold anything: a frame reads its own slot
    {
        committing();
        for (int n = 0; n < PAYLOAD_WORDS; ++n)
            if (n / SLOT_WORDS != payload_at(in.frame, 0) / SLOT_WORDS) rig.payload[n] = static_cast<u32>(g.next());
        compare_visible(serve(&no, false), in, ref, t, "tops: other slots are not this frame's");
    }
    // a non-exiting frame with a given ID at the producer's port, not yet taken; with `commit` one the reference commits
    // a frame at the producer's port; commit: one whose correction the reference commits, with a grant at least
    auto offer = [&](i64 id, FrameIn& f, FrameOut& r, u64 Hx[N][LAT_WORDS], bool commit) {
        auto corrected = [&]() {
            bool any = false;
            for (int i = 0; i < N; ++i) any = any || r.verdicts[i].has_grant;
            return any && r.c_commit;
        };
        do {
            f = FrameIn{};
            f.frame = id; f.epoch = 21; f.scheduler = static_cast<int>(g.range(0, 1)); f.slack = -1;
            logits_with_lead(g, static_cast<int>(g.range(0, NCLS - 1)), g.range(LEAD_LO, LEAD_HI), f.zB);
            if (exit_test(f.zB)) continue;
            for (int i = 0; i < N; ++i) for (int d = 0; d < D; ++d) set_entry(Hx[i], d, g.range(-60, 60));
            trunk(Hx, f.frame, f.epoch, f.ev);
            run_frame(f, Hooks{}, r);
        } while (exit_test(f.zB) || (commit && !corrected()));
        offer_frame(rig, f, Hx);
    };
    // the frame window: with NONREUSE frames in flight the producer leaves the next frame at its port, and takes
    // it when one of them has left the gate. Inside the window the producer may be ahead: every frame is served
    // from its own slot.
    {
        static FrameIn ins[NONREUSE + 1];
        static FrameOut refs[NONREUSE + 1];
        static u64 Hs[NONREUSE + 1][N][LAT_WORDS];
        next_id += 20;
        g_retired = g_admitted;                                // nothing in flight
        for (int n = 0; n <= NONREUSE; ++n) offer(next_id + n, ins[n], refs[n], Hs[n], false);   // consecutive IDs
        int taken = 0;
        while (taken <= NONREUSE && produce(rig, ins[taken].scheduler, -1, true)) ++taken;
        t.ok(taken == NONREUSE && rig.frame.size() == static_cast<std::size_t>(TAPPED_WORDS - 2),
             "tops: the producer stops at the frame window", taken, NONREUSE, "tops");
        t.ok(payload_at(ins[0].frame, 0) == payload_at(ins[NONREUSE].frame, 0), "tops: the held frame would use the first frame's slot", 0, 0, "tops");
        for (int n = 0; n <= NONREUSE; ++n) {
            in = ins[n];
            const Visible v = serve(&no, false);
            compare_visible(v, in, refs[n], t, "tops: frame inside the window");
            if (n == 0) t.ok(produce(rig, ins[NONREUSE].scheduler, -1, true), "tops: a retired frame opens the window", 0, 1, "tops");
        }
        t.ok(rig.evidence.empty() && rig.witness.empty() && rig.frame.empty(), "tops: window frames consumed", 0, 0, "tops");
        next_id += NONREUSE + 1;
    }
    // frames that left the gate before the producer came to them: they retired z_B at their deadline. The producer
    // takes their packets, computes and sends nothing for them and writes no payload row; a frame that exits is
    // counted as an exit all the same; the first frame that is still in the gate is served as usual
    {
        static FrameIn ins[4];
        static FrameOut refs[4];
        static u64 Hs[4][N][LAT_WORDS];
        next_id += 20;
        g_retired = g_admitted;                                // nothing in flight
        for (int n = 0; n < 4; ++n) {
            if (n == 1) {                                      // the second of them is a frame that exits
                ins[n] = FrameIn{};
                ins[n].frame = next_id + n; ins[n].epoch = 21;
                logits_with_lead(g, 0, THETA_EXIT + 5, ins[n].zB);
                offer_frame(rig, ins[n], Hs[0]);
            } else {
                offer(next_id + n, ins[n], refs[n], Hs[n], true);
            }
        }
        bool late = true;
        for (int n = 0; n < 3; ++n) {                          // three frames retire while the producer has taken none
            in = ins[n];
            const Visible v = serve(&late, false);
            t.ok(is_base(v) && ((v.flags & OF_EXIT) != 0) == (n == 1) && ((v.flags & OF_DEADLINE) != 0) == (n == 1),
                 "tops: a frame without a producer retires z_B", v.flags, n, "tops");
        }
        static u32 before[PAYLOAD_WORDS], pc0[PC_COUNT];
        for (int n = 0; n < PAYLOAD_WORDS; ++n) before[n] = rig.payload[n];
        for (int n = 0; n < PC_COUNT; ++n) pc0[n] = rig.pc[n];
        bool taken = true;
        for (int n = 0; n < 3; ++n) taken = produce(rig, ins[n].scheduler, -1, true) && taken;
        bool untouched = true, no_work = true;
        for (int n = 0; n < PAYLOAD_WORDS; ++n) untouched = untouched && before[n] == rig.payload[n];
        for (int n = PC_REQ_R1; n < PC_COUNT; ++n) no_work = no_work && (n == PC_SKIPPED || rig.pc[n] == pc0[n]);
        t.ok(taken && rig.evidence.empty() && rig.witness.empty() && untouched && no_work,
             "tops: nothing is computed for frames that have left", 0, 1, "tops");
        t.ok(rig.pc[PC_FRAMES] == pc0[PC_FRAMES] + 3 && rig.pc[PC_SKIPPED] == pc0[PC_SKIPPED] + 2 && rig.pc[PC_EXIT] == pc0[PC_EXIT] + 1,
             "tops: skipped frames are counted, an exit as an exit", rig.pc[PC_SKIPPED] - pc0[PC_SKIPPED], 2, "tops");
        t.ok(produce(rig, ins[3].scheduler, -1, true) && !rig.evidence.empty() && rig.frame.empty(),
             "tops: the producer is back in step", 0, 1, "tops");
        const u32 dropped = rig.cc[CC_DROPPED];
        in = ins[3];
        compare_visible(serve(&no, false), in, refs[3], t, "tops: the frame after skipped ones");
        t.ok(rig.pc[PC_SKIPPED] == pc0[PC_SKIPPED] + 2 && rig.cc[CC_DROPPED] == dropped, "tops: a frame in the gate is not skipped", 0, 0, "tops");
        next_id += 5;
    }
    // a frame the tap had no room for: the producer never sees it. It retires z_B at its deadline, and the number behind the
    // header of the next frame keeps the producer in step with the gate, which has seen one frame more than it
    {
        static FrameIn pair[2];
        static FrameOut pair_ref[2];
        static u64 Hp[2][N][LAT_WORDS];
        next_id += 20;
        g_retired = g_admitted = g_offered;                    // nothing in flight
        offer(next_id, pair[0], pair_ref[0], Hp[0], true);
        while (!rig.frame.empty()) rig.frame.read();           // passed over as a whole
        offer(next_id + 1, pair[1], pair_ref[1], Hp[1], true);
        bool late = true;
        in = pair[0];
        const Visible v = serve(&late, false);
        t.ok(is_base(v) && (v.flags & OF_DEADLINE) == 0, "tops: a frame the tap passed over retires z_B", v.flags, 0, "tops");
        const u32 skipped = rig.pc[PC_SKIPPED];
        t.ok(produce(rig, pair[1].scheduler, -1, true) && rig.pc[PC_SKIPPED] == skipped, "tops: the producer takes the frame after it", rig.pc[PC_SKIPPED], skipped, "tops");
        in = pair[1];
        compare_visible(serve(&no, false), in, pair_ref[1], t, "tops: the frame after one the tap passed over");
        ++g_admitted;                                          // the frame the producer never saw
        next_id += 5;
    }
    // a producer that ignores the window writes the slot of a frame that is still being served: that frame loses
    // its correction at replay and nothing else happens; the later frame is served from the slot it wrote
    {
        static FrameIn two[2];
        static FrameOut two_ref[2];
        static u64 Ht[2][N][LAT_WORDS];
        next_id += 20;
        offer(next_id, two[0], two_ref[0], Ht[0], true);
        offer(next_id + NONREUSE, two[1], two_ref[1], Ht[1], true);              // the frame that shares the slot
        t.ok(produce(rig, two[0].scheduler, -1) && produce(rig, two[1].scheduler, -1),      // the testbench opens the window
             "tops: both frames taken", 0, 1, "tops");
        t.ok(head_id(rig.payload[payload_at(two[0].frame, 0) + DC / 4 + 1] >> 16) == static_cast<int>(two[1].frame & ID_MASK),
             "tops: the slot holds the later frame's rows", 0, 0, "tops");
        in = two[0];
        const u32 grants = rig.cc[CC_GRANTS];
        const Visible v = serve(&no, false);
        t.ok(is_base(v) && (v.flags & OF_REPLAY) == 0 && (v.flags & OF_DEADLINE) != 0 && (v.flags & OF_ADM) != 0 && rig.cc[CC_GRANTS] > grants,
             "tops: an overwritten slot fails replay", v.flags, 0, "tops");
        in = two[1];
        compare_visible(serve(&no, false), in, two_ref[1], t, "tops: the frame that wrote the slot");
        t.ok(rig.evidence.empty() && rig.witness.empty(), "tops: both frames consumed", 0, 0, "tops");
        next_id += NONREUSE + 10;
    }
    // a frame ID reused inside the non-reuse window fails closed; outside the window it is served
    {
        fresh(LEAD_LO, LEAD_HI);
        const i64 first = in.frame;
        const Visible v = serve(&no, false);
        compare_visible(v, in, ref, t, "tops: first use of an ID");
        next_id = static_cast<int>(first);                     // the very next frame reuses the ID
        fresh(LEAD_LO, LEAD_HI);
        const u32 reuse = rig.cc[CC_ID_REUSE];
        const Visible v2 = serve(&no, false);
        t.ok(is_base(v2) && (v2.flags & OF_ID) == 0 && (v2.flags & OF_CHECKER) == 0 && rig.cc[CC_ID_REUSE] == reuse + 1,
             "tops: a reused frame ID fails closed", v2.flags, 0, "tops");
        next_id = static_cast<int>(first) + 50;
        for (int n = 0; n < NONREUSE; ++n) { fresh(LEAD_LO, LEAD_HI); const Visible w = serve(&no, false); compare_visible(w, in, ref, t, "tops: window frame"); }
        next_id = static_cast<int>(first);                     // NONREUSE frames later the ID is free again
        fresh(LEAD_LO, LEAD_HI);
        const Visible v3 = serve(&no, false);
        compare_visible(v3, in, ref, t, "tops: ID free after the window");
        t.ok((v3.flags & OF_ID) != 0, "tops: ID accepted after the window", v3.flags, OF_ID, "tops");
    }
    // a flood of records for one frame: the checker takes MAX_RECORDS and retires; the rest is dropped later
    {
        next_id += 100;
        asking();
        axis_stream wit2;
        u32 first[WIT_WORDS];
        for (int n = 0; n < WIT_WORDS; ++n) first[n] = axis_word(rig.witness.read());
        for (int n = 0; n < MAX_RECORDS + 5; ++n) write_record(wit2, first);        // the same record again and again
        while (!rig.witness.empty()) rig.witness.read();
        while (!wit2.empty()) rig.witness.write(wit2.read());
        const u32 frames_before = rig.cc[CC_FRAMES];
        const Visible v = serve(&no, false);
        t.ok(rig.cc[CC_FRAMES] == frames_before + 1 && rig.witness.size() == static_cast<std::size_t>(5 * WIT_WORDS),
             "tops: a flood ends after MAX_RECORDS", static_cast<long long>(rig.witness.size()), 5 * WIT_WORDS, "tops");
        t.ok(v.id == static_cast<int>(in.frame), "tops: flooded frame retires", v.id, in.frame, "tops");
        const u32 dropped = rig.cc[CC_DROPPED];
        fresh(LEAD_LO, LEAD_HI);
        const Visible v2 = serve(&no, false);
        compare_visible(v2, in, ref, t, "tops: frame after a flood");
        t.ok(rig.cc[CC_DROPPED] == dropped + 5, "tops: flood leftovers dropped", rig.cc[CC_DROPPED], dropped + 5, "tops");
    }
    // an exiting frame waits for nothing. Its evidence and its payload rows were made while the base engine still worked; no
    // record follows, no row is read, and the gate throws the evidence away without counting it as a fault
    {
        in = FrameIn{};
        in.frame = next_id++; in.epoch = 3;
        logits_with_lead(g, 0, THETA_EXIT + 5, in.zB);
        offer_frame(rig, in, H);
        produce(rig, 0, -1);
        t.ok(rig.evidence.size() == static_cast<std::size_t>(EVID_WORDS) && rig.witness.empty() && rig.frame.empty(),
             "tops: evidence and no record for an exiting frame", static_cast<long long>(rig.evidence.size()), EVID_WORDS, "tops");
        const u32 exits = rig.cc[CC_EXIT], dropped = rig.cc[CC_DROPPED], rows = rig.cc[CC_ROWS];
        const Visible v = serve(&no, false);
        t.ok(is_base(v) && (v.flags & OF_EXIT) != 0 && rig.cc[CC_EXIT] == exits + 1 && rig.pc[PC_EXIT] >= 1,
             "tops: exiting frame retires at once", v.flags, OF_EXIT, "tops");
        for (int n = 0; n < 2; ++n) {                          // two more of them, then a frame with relation work
            in.frame = next_id++;
            offer_frame(rig, in, H);
            produce(rig, 0, -1);
            serve(&no, false);
        }
        t.ok(rig.cc[CC_ROWS] == rows, "tops: no payload row is read for an exiting frame", rig.cc[CC_ROWS], rows, "tops");
        fresh(LEAD_LO, LEAD_HI);
        compare_visible(serve(&no, false), in, ref, t, "tops: the frame after exits");
        t.ok(rig.cc[CC_DROPPED] == dropped && rig.evidence.empty(), "tops: evidence of frames that left is not a fault", rig.cc[CC_DROPPED], dropped, "tops");
    }
    // output bursts: TLAST closes every burst-th packet, so one DMA transfer can take the whole burst
    {
        int closed = 0;
        for (int n = 0; n < 6; ++n) {
            fresh(LEAD_LO, LEAD_HI);
            const Visible v = serve(&no, false, 3);
            compare_visible(v, in, ref, t, "tops: burst frame");
            t.ok(v.tlast == (n % 3 == 2 ? 1 : 0) && v.last_word == (n % 3 == 2), "tops: TLAST only on the last packet of a burst", v.tlast, n % 3 == 2, "tops");
            closed += v.tlast;
        }
        fresh(LEAD_LO, LEAD_HI);
        const Visible v = serve(&no, false, 0);                // 0 behaves as 1: every packet is a transfer
        t.ok(closed == 2 && v.tlast == 1 && v.last_word, "tops: burst 0 or 1 closes every packet", v.tlast, 1, "tops");
    }
    t.ok(frames >= 24, "top-level frames generated", frames, 24, "tops");
    std::printf("tops: %u frames through the two IP top levels, %u packets dropped by frame ID, epoch or length\n",
                rig.cc[CC_FRAMES], rig.cc[CC_DROPPED]);
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) { std::fprintf(stderr, "usage: %s golden.txt\n", argv[0]); return 2; }
    Tally gold, atk, top;
    const int rc = golden(argv[1], gold, top);
    if (rc != 0) return rc;
    attacks(atk);
    tops(top);
    std::printf("golden checks: %ld, mismatches: %ld\n", gold.checks, gold.fails);
    std::printf("attack checks: %ld, failures: %ld\n", atk.checks, atk.fails);
    std::printf("top-level checks: %ld, failures: %ld\n", top.checks, top.fails);
    const bool pass = gold.fails == 0 && atk.fails == 0 && top.fails == 0;
    std::printf("%s\n", pass ? "PASS" : "FAIL");
    return pass ? 0 : 1;
}
