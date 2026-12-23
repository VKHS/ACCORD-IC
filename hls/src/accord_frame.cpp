// One frame end to end (see include/accord_frame.h).
#include "accord_frame.h"

namespace accord {

void run_frame(const FrameIn& in, const Hooks& hooks, FrameOut& out) {
    for (int i = 0; i < N; ++i) {
        out.stop[i] = 0; out.W[i] = 0; out.WQ[i] = 0; out.verdict[i] = -1; out.Rhat[i] = 0;
        out.verdicts[i] = Verdict{};
        out.sidecar[i] = Witness{};
    }
    out.forged_rejected = 0;
    out.cycles = 0;
    out.c_commit = 0;
    out.adm_ok = out.replay_ok = out.range_ok = out.deadline_ok = out.checker_ok = true;
    for (int c = 0; c < NCLS; ++c) { out.z[c] = in.zB[c]; out.dz[c] = 0; }
    requests(in.zB, out.R);

    // a frame that exits through the base engine retires z_B with no relation work
    out.exit = exit_test(in.zB);
    if (out.exit) return;

    Checker checker;
    checker.begin_frame(in.frame, in.epoch, in.zB, in.checker_fault);
    GCT gct(in.frame, in.epoch);
    RescueBudget budget;
    budget.init(in.zB);     // the sidecar's own view; the checker keeps its own
    i64 cycles = 0;

    for (int i = 0; i < N; ++i) {
        if (out.R[i] == 0) continue;
        word_t K[NCAND][DS];
        i64 bias[NCAND];
        i32 tie[NCAND];
        int slot = 0;
        for (int j = 0; j < N; ++j) {
            if (j == i) continue;
            for (int c = 0; c < DS; ++c) K[slot][c] = in.ev.k[j][c];
            bias[slot] = BIAS[i][j];
            tie[slot] = TIE_RANK[j];
            ++slot;
        }
        const bool rescue_ok = (out.R[i] == 2) && budget.would_admit(i);
        const ArcsResult res = ca_arcs(in.ev.q[i], K, bias, tie, out.R[i], in.slack, in.scheduler, rescue_ok);
        if (res.rescue) budget.admit(i);
        out.stop[i] = res.tq; out.W[i] = res.W; out.WQ[i] = res.WQ;
        cycles += static_cast<i64>(COST_PLANE) * (res.W + res.WQ);
        Witness w = to_witness(in.ev.frame, in.ev.epoch, i, out.R[i], res);
        out.sidecar[i] = w;
        if (hooks.witness) hooks.witness(hooks.ctx, i, in.ev, w);
        const Verdict v = checker.check(in.ev, w);
        cycles += COST_CHECKER;
        out.verdict[i] = v.reason;
        out.verdicts[i] = v;
        if (v.has_grant) {
            gct.allocate(v.grant);
            cycles += static_cast<i64>(COST_REPLAY) * v.grant.nmem;
        }
    }

    if (hooks.forged_grants) {
        Grant forged[8];
        const int n = hooks.forged_grants(hooks.ctx, forged, 8);
        for (int g = 0; g < n; ++g) if (!gct.allocate(forged[g])) ++out.forged_rejected;
    }

    Evidence replayed = in.ev;
    if (hooks.evidence_after_check) hooks.evidence_after_check(hooks.ctx, replayed);
    cycles += COST_COMMIT + in.extra_cycles;
    Outcome o;
    Gate gate;
    gate.commit(in.zB, out.R, gct, replayed, cycles, checker.fault(), o);
    for (int c = 0; c < NCLS; ++c) { out.z[c] = o.z[c]; out.dz[c] = o.dz[c]; }
    for (int i = 0; i < N; ++i) out.Rhat[i] = o.Rhat[i];
    out.c_commit = o.c_commit;
    out.adm_ok = o.adm_ok; out.replay_ok = o.replay_ok; out.range_ok = o.range_ok;
    out.deadline_ok = o.deadline_ok; out.checker_ok = o.checker_ok;
    out.cycles = cycles;
}

}  // namespace accord
