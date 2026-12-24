// Trusted gate (see include/accord_gate.h).
#include "accord_gate.h"

namespace accord {

bool GCT::allocate(const Grant& g) {
    const bool ok = g.frame == frame_ && g.epoch == epoch_ && g.dest >= 0 && g.dest < N && !has(g.dest)
                    && g.nmem >= 0 && g.nmem <= RMAX && checker_verify_token(g);
    if (ok) {
        used_ |= static_cast<u32>(1) << g.dest;
        words_[g.dest] = (static_cast<u32>(g.r_commit) & 3u) | ((static_cast<u32>(g.nmem) & 3u) << 2) | (g.rescue ? 1u << 4 : 0u)
                         | ((static_cast<u32>(g.members[0]) & 0xFFu) << 8) | ((static_cast<u32>(g.members[1]) & 0xFFu) << 16);
    }
    return ok;
}

bool Gate::adm_c(const i64 zB[NCLS], const int R[N], const GCT& gct, int Rhat[N], int& most) {
    bool ok = true;
    i64 omitted = 0;
    int top = 0;
destinations:
    for (int i = 0; i < N; ++i) {
        ACCORD_PIPELINE
        const GctEntry g = gct.entry(i);
        const bool granted = gct.has(i);
        const int r = granted ? g.r_commit : 0;            // no entry, no message
        const bool rescued = granted & (r == 1) & (R[i] == 2) & g.rescue;
        Rhat[i] = r;
        top = r > top ? r : top;
        omitted += rescued ? static_cast<i64>(OMEGA[i]) : static_cast<i64>(0);
        ok = ok & ((!granted) | (r == R[i]) | rescued);
    }
    most = top;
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

void Gate::settle(const i64 zB[NCLS], const int R[N], const GCT& gct, i64 dz[NCLS], Outcome& out) {
    out.adm_ok = adm_c(zB, R, gct, Rhat_, Rmax_);
    out.replay_ok = replay_ok_;
    out.range_ok = shadow_.correction(dz);
}

void Gate::retire(bool deadline_ok, bool checker_fault, Outcome& out) {
    if (retired_) return;           // exactly once: a second Commit has no effect
    retired_ = true;
    out.deadline_ok = deadline_ok;
    out.checker_ok = !checker_fault;
    const bool ok = out.adm_ok && out.replay_ok && out.range_ok && out.deadline_ok && out.checker_ok;
    out.c_commit = ok ? 1 : 0;
    out.Rmax = ok ? Rmax_ : 0;
}

void Gate::commit(const i64 zB[NCLS], const int R[N], const GCT& gct, const Evidence& ev, i64 cycles,
                  bool checker_fault, Retired& out) {
    if (retired_) return;
    open();
    const i64 epoch = gct.epoch(), frame = gct.frame();
    for (int d = 0; d < N; ++d) {
        if (!gct.has(d)) continue;
        const GctEntry g = gct.entry(d);
        bool sound = true;
        for (int m = 0; m < g.nmem; ++m) sound = sound && row_fault(ev, g.members[m], epoch, frame) == 0;
        relate(d, g, ev.P, sound);
    }
    settle(zB, R, gct, out.dz, out);
    retire(cycles <= T_MAX, checker_fault, out);
    for (int c = 0; c < NCLS; ++c) out.z[c] = visible(zB[c], out.dz[c], out.c_commit);
    for (int i = 0; i < N; ++i) out.Rhat[i] = out.c_commit != 0 ? Rhat_[i] : 0;
}

void Gate::retire_base(bool checker_fault, Outcome& out) {
    if (retired_) return;
    retired_ = true;
    out.adm_ok = out.replay_ok = out.range_ok = true;
    out.deadline_ok = false;
    out.checker_ok = !checker_fault;
    out.c_commit = 0;
    out.Rmax = 0;
}

}  // namespace accord
