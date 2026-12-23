// Trusted gate (see include/accord_gate.h).
#include "accord_gate.h"

namespace accord {

bool GCT::allocate(const Grant& g) {
    const bool ok = g.frame == frame_ && g.epoch == epoch_ && g.dest >= 0 && g.dest < N && !used_[g.dest]
                    && g.nmem >= 0 && g.nmem <= RMAX && checker_verify_token(g);
    if (ok) {
        used_[g.dest] = true;
        entries_[g.dest] = g;
    }
    return ok;
}

bool Gate::adm_c(const i64 zB[NCLS], const int R[N], const GCT& gct, int Rhat[N]) {
    bool ok = true;
    i64 omitted = 0;
    for (int i = 0; i < N; ++i) Rhat[i] = 0;
    for (int i = 0; i < N; ++i) {
        if (!gct.has(i)) continue;
        const Grant& g = gct.entry(i);
        Rhat[i] = g.r_commit;
        if (g.r_commit == R[i]) continue;
        if (g.r_commit == 1 && R[i] == 2 && g.rescue) omitted += OMEGA[i];
        else ok = false;
    }
    if (omitted != 0 && !rescue_predicate(zB, omitted)) ok = false;
    return ok;
}

int Gate::row_fault(const Evidence& ev, int j, i64 epoch, i64 frame) {
    if (j < 0 || j >= N) return 2;
    if (ev.row_frame[j] != frame) return 4;
    if (ev.row_epoch[j] != epoch) return 1;
    if (ev.row_id[j] != j) return 2;
    if (ev.row_crc[j] != static_cast<i32>(payload_crc(ev.P[j]))) return 3;
    return 0;
}

void Gate::commit(const i64 zB[NCLS], const int R[N], const GCT& gct, const Evidence& ev, i64 cycles,
                  bool checker_fault, Outcome& out) {
    if (retired_) return;           // exactly once: a second Commit has no effect
    retired_ = true;

    int Rhat[N];
    out.adm_ok = adm_c(zB, R, gct, Rhat);

    // replay: current-frame payload rows with valid frame ID, epoch, ownership and CRC
    out.replay_ok = true;
    for (int d = 0; d < N; ++d) {
        if (!gct.has(d)) continue;
        const Grant& g = gct.entry(d);
        for (int m = 0; m < g.nmem; ++m)
            if (row_fault(ev, g.members[m], gct.epoch(), gct.frame()) != 0) out.replay_ok = false;
    }

    // shadow state: messages and correction from granted payload only
    shadow_t M[N][DM];
    for (int i = 0; i < N; ++i) for (int r = 0; r < DM; ++r) M[i][r] = 0;
    for (int d = 0; d < N; ++d) {
        if (!gct.has(d)) continue;
        const Grant& g = gct.entry(d);
        dest_message(d, g.members, g.nmem, ev.P, M[d]);
    }
    correction(M, out.dz);
    out.range_ok = range_ok(out.dz);
    out.deadline_ok = cycles <= T_MAX;
    out.checker_ok = !checker_fault;

    const bool ok = out.adm_ok && out.replay_ok && out.range_ok && out.deadline_ok && out.checker_ok;
    out.c_commit = ok ? 1 : 0;
    for (int c = 0; c < NCLS; ++c) out.z[c] = zB[c] + (ok ? out.dz[c] : 0);
    for (int i = 0; i < N; ++i) out.Rhat[i] = ok ? Rhat[i] : 0;
}

void Gate::retire_base(const i64 zB[NCLS], bool checker_fault, Outcome& out) {
    if (retired_) return;
    retired_ = true;
    out.adm_ok = out.replay_ok = out.range_ok = true;
    out.deadline_ok = false;
    out.checker_ok = !checker_fault;
    out.c_commit = 0;
    for (int c = 0; c < NCLS; ++c) { out.z[c] = zB[c]; out.dz[c] = 0; }
    for (int i = 0; i < N; ++i) out.Rhat[i] = 0;
}

}  // namespace accord
