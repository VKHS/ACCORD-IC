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
};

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
enum { E_ROW_EPOCH = 1, E_ROW_ID, E_ROW_CRC, E_PAYLOAD };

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
            case W_CMASK: w.cmask[a[0]] = static_cast<int>(a[1]); break;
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
            case E_PAYLOAD: ev.P[o.j][o.c] = static_cast<i32>(o.v); break;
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
    for (int i = 0; i < N; ++i) for (int c = 0; c < DS; ++c) ev.q[i][c] = static_cast<i32>(r.num());
    for (int i = 0; i < N; ++i) for (int c = 0; c < DS; ++c) ev.k[i][c] = static_cast<i32>(r.num());
    for (int i = 0; i < N; ++i) for (int c = 0; c < DC; ++c) ev.P[i][c] = static_cast<i32>(r.num());
    for (int i = 0; i < N; ++i) ev.row_epoch[i] = static_cast<i32>(r.num());
    for (int i = 0; i < N; ++i) ev.row_id[i] = static_cast<i32>(r.num());
    for (int i = 0; i < N; ++i) ev.row_crc[i] = static_cast<i32>(r.num());
    ev.frame = frame;
    ev.epoch = epoch;
}

int golden(const char* path, Tally& t) {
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
    long trunk_cases = 0, witnesses = 0;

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
        static i32 H[N][D];
        if (has_h) for (int i = 0; i < N; ++i) for (int d = 0; d < D; ++d) H[i][d] = static_cast<i32>(r.num());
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
                for (int c = 0; c < DS; ++c) same = same && mine.q[i][c] == given.q[i][c] && mine.k[i][c] == given.k[i][c];
                for (int c = 0; c < DC; ++c) same = same && mine.P[i][c] == given.P[i][c];
                same = same && mine.row_crc[i] == given.row_crc[i] && mine.row_id[i] == given.row_id[i]
                       && mine.row_epoch[i] == given.row_epoch[i];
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
            for (int j = 0; j < NCAND; ++j) { const long long w = r.num(); t.ok(s.cmask[j] == w, "witness cmask", s.cmask[j], w, ctx); }
            const long long dg = r.num();
            t.ok(s.digest == dg, "witness digest", s.digest, dg, ctx);
            if (rc != 0 || dg != 0) ++witnesses;
        }
    }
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
        for (int c = 0; c < DS; ++c) { ev.q[i][c] = static_cast<i32>(g.range(-160, 160)); ev.k[i][c] = static_cast<i32>(g.range(-160, 160)); }
        for (int c = 0; c < DC; ++c) ev.P[i][c] = static_cast<i32>(g.range(-60, 60));
        ev.row_epoch[i] = static_cast<i32>(epoch);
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
        i32 K[NCAND][DS]; i64 bias[NCAND]; i32 tie[NCAND];
        int slot = 0;
        for (int j = 0; j < N; ++j) {
            if (j == i) continue;
            for (int c = 0; c < DS; ++c) K[slot][c] = ev.k[j][c];
            bias[slot] = BIAS[i][j]; tie[slot] = TIE_RANK[j];
            ++slot;
        }
        const ArcsResult res = ca_arcs(ev.q[i], K, bias, tie, m.R[i], slack, scheduler, m.R[i] == 2 && budget.would_admit(i));
        if (res.rescue) budget.admit(i);
        const Witness w = to_witness(ev.frame, ev.epoch, i, m.R[i], res);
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
        logits_with_lead(g, static_cast<int>(g.range(0, NCLS - 1)), 1000, zB);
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
        Outcome o1{}, o2{};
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
    t.ok(frames >= 8, "attack frames generated", frames, 8, "attack");

    // --- the gate re-derives Adm_C: a rescue grant minted under larger margins fails it under the real z_B ---
    for (int trial = 0; trial < 400 && rescue_attack < 4; ++trial) {
        Evidence ev{};
        const i64 frame = 5000 + trial, epoch = 3;
        random_evidence(g, frame, epoch, ev);
        const int a = static_cast<int>(g.range(0, NCLS - 1));
        i64 zA[NCLS], zB[NCLS];
        logits_with_lead(g, a, 2000, zA);                 // small margins: the omission predicate never admits
        for (int c = 0; c < NCLS; ++c) zB[c] = zA[c];
        zB[a] += 400000;                                  // same winner and rival, far larger margins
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
        Outcome out{};
        Gate gate;
        gate.commit(zA, RA, gct, ev, 100, false, out);
        t.ok(!out.adm_ok, "Adm_C fails for a rescue the real z_B does not admit", out.adm_ok, 0, "attack");
        bool base = true;
        for (int c = 0; c < NCLS; ++c) base = base && out.z[c] == zA[c];
        t.ok(out.c_commit == 0 && base, "the frame retires z_B", out.c_commit, 0, "attack");
    }
    t.ok(rescue_attack >= 1, "rescue attack frames generated", rescue_attack, 1, "attack");
    std::printf("attacks: %d live frames, %d rescue-mismatch frames\n", frames, rescue_attack);
}

// ------------------------------------------------------- part 3: the three IP top levels
// The synthesisable tops (separate translation units) must reproduce run_frame exactly.
void tops(Tally& t) {
    Lcg g(777);
    int frames = 0;
    for (int trial = 0; trial < 60 && frames < 12; ++trial) {
        static Evidence ev;
        const i64 frame = 9000 + trial, epoch = 11;
        random_evidence(g, frame, epoch, ev);
        i64 zB[NCLS];
        logits_with_lead(g, static_cast<int>(g.range(0, NCLS - 1)), g.range(500, 400000), zB);
        if (exit_test(zB)) continue;
        ++frames;
        const int scheduler = static_cast<int>(g.range(0, 1));
        const i64 slack = (trial % 3 == 0) ? 6 : -1;

        FrameIn in{};
        in.frame = frame; in.epoch = epoch; in.scheduler = scheduler; in.slack = slack;
        for (int c = 0; c < NCLS; ++c) in.zB[c] = zB[c];
        in.ev = ev;
        FrameOut ref{};
        run_frame(in, Hooks{}, ref);

        accord_checker_top(CK_BEGIN, frame, epoch, zB, false, &ev, nullptr, nullptr);
        accord_gate_top(GT_BEGIN, frame, epoch, nullptr, zB, &ev, 0, false, nullptr, nullptr);
        RescueBudget budget;
        budget.init(zB);
        i64 cycles = 0;
        int R[N];
        requests(zB, R);
        for (int i = 0; i < N; ++i) {
            if (R[i] == 0) continue;
            Witness w;
            SidecarStats st{};
            accord_sidecar_top(&ev, i, R[i], slack, scheduler, R[i] == 2 && budget.would_admit(i), &w, &st);
            if (w.rescue) budget.admit(i);
            t.ok(w.digest == ref.sidecar[i].digest && w.r_claim == ref.sidecar[i].r_claim, "top: sidecar witness", w.digest, ref.sidecar[i].digest, "tops");
            t.ok(st.W == ref.W[i] && st.WQ == ref.WQ[i] && st.tq == ref.stop[i], "top: sidecar plane counts", st.W, ref.W[i], "tops");
            cycles += static_cast<i64>(COST_PLANE) * (st.W + st.WQ);
            Verdict v{};
            accord_checker_top(CK_CHECK, frame, epoch, zB, false, &ev, &w, &v);
            cycles += COST_CHECKER;
            t.ok(v.reason == ref.verdict[i], "top: checker verdict", v.reason, ref.verdict[i], "tops");
            if (v.has_grant) {
                bool allocated = false;
                accord_gate_top(GT_ALLOCATE, frame, epoch, &v.grant, zB, &ev, 0, false, &allocated, nullptr);
                t.ok(allocated, "top: gate accepts the checker's grant", 0, 1, "tops");
                cycles += static_cast<i64>(COST_REPLAY) * v.grant.nmem;
            }
        }
        cycles += COST_COMMIT;
        Outcome o{};
        accord_gate_top(GT_COMMIT, frame, epoch, nullptr, zB, &ev, cycles, false, nullptr, &o);
        bool same = o.c_commit == ref.c_commit && cycles == ref.cycles;
        for (int c = 0; c < NCLS; ++c) same = same && o.z[c] == ref.z[c] && o.dz[c] == ref.dz[c];
        for (int i = 0; i < N; ++i) same = same && o.Rhat[i] == ref.Rhat[i];
        t.ok(same, "top: commit equals run_frame", 0, 1, "tops");
    }
    t.ok(frames >= 8, "top-level frames generated", frames, 8, "tops");
    std::printf("tops: %d frames through the three IP top levels\n", frames);
}

}  // namespace

int main(int argc, char** argv) {
    if (argc < 2) { std::fprintf(stderr, "usage: %s golden.txt\n", argv[0]); return 2; }
    Tally gold, atk, top;
    const int rc = golden(argv[1], gold);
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
