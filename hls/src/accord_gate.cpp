// Trusted gate (see include/accord_gate.h).
#include "accord_gate.h"

namespace accord {

bool GCT::allocate(const Grant& g) {
    const bool ok = g.frame == frame_ && g.epoch == epoch_ && g.dest >= 0 && g.dest < N && !has(g.dest)
                    && g.nmem >= 0 && g.nmem <= RMAX && checker_verify_token(g);
    if (ok) {
        used_ |= static_cast<u32>(1) << g.dest;
        GctEntry& e = entries_[g.dest];
        e.r_commit = g.r_commit; e.nmem = g.nmem; e.rescue = g.rescue;
        e.members[0] = g.members[0]; e.members[1] = g.members[1];
    }
    return ok;
}

bool Gate::adm_c(const i64 zB[NCLS], const int R[N], const GCT& gct, int Rhat[N]) {
    bool ok = true;
    i64 omitted = 0;
    for (int i = 0; i < N; ++i) Rhat[i] = 0;
    for (int i = 0; i < N; ++i) {
        if (!gct.has(i)) continue;
        const GctEntry& g = gct.entry(i);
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

// replay and shadow state: the rows of d's granted neighbours must carry this frame's ID and epoch, the right
// owner and a valid CRC; its message is formed from them and from nothing else
void Gate::relate(const GCT& gct, int d, const Evidence& ev) {
    const GctEntry& g = gct.entry(d);
    const int nmem = g.nmem, a = g.members[0], b = g.members[1];
    if (nmem < 1) return;
    i64 ma[DM], mb[DM];
    if (row_fault(ev, a, gct.epoch(), gct.frame()) != 0) replay_ok_ = false;
    relation_message(d, a, ev.P[a], ma);
    if (nmem > 1) {
        if (row_fault(ev, b, gct.epoch(), gct.frame()) != 0) replay_ok_ = false;
        relation_message(d, b, ev.P[b], mb);
    }
    shadow_.add(ma, mb, nmem > 1);
}

void Gate::settle(const i64 zB[NCLS], const int R[N], const GCT& gct, Outcome& out) {
    out.adm_ok = adm_c(zB, R, gct, Rhat_);
    int most = 0;
    for (int i = 0; i < N; ++i) {
        ACCORD_PIPELINE
        const int r = Rhat_[i];
        most = r > most ? r : most;
    }
    Rmax_ = most;
    out.replay_ok = replay_ok_;
    shadow_.correction(out.dz);
    out.range_ok = range_ok(out.dz);
}

void Gate::retire(const i64 zB[NCLS], bool deadline_ok, bool checker_fault, Outcome& out) {
    if (retired_) return;           // exactly once: a second Commit has no effect
    retired_ = true;
    out.deadline_ok = deadline_ok;
    out.checker_ok = !checker_fault;
    const bool ok = out.adm_ok && out.replay_ok && out.range_ok && out.deadline_ok && out.checker_ok;
    out.c_commit = ok ? 1 : 0;
    for (int c = 0; c < NCLS; ++c) out.z[c] = zB[c] + (ok ? out.dz[c] : 0);
    for (int i = 0; i < N; ++i) out.Rhat[i] = ok ? Rhat_[i] : 0;
    out.Rmax = ok ? Rmax_ : 0;
}

void Gate::commit(const i64 zB[NCLS], const int R[N], const GCT& gct, const Evidence& ev, i64 cycles,
                  bool checker_fault, Outcome& out) {
    if (retired_) return;
    open();
    for (int d = 0; d < N; ++d) if (gct.has(d)) relate(gct, d, ev);
    settle(zB, R, gct, out);
    retire(zB, cycles <= T_MAX, checker_fault, out);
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
    out.Rmax = 0;
}

}  // namespace accord
