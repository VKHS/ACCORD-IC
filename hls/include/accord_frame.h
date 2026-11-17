// One frame end to end (paper Fig. 1; accord/pipeline.py): base path, untrusted sidecar, checker,
// trusted gate. Hooks let a testbench act as a hostile sidecar or faulty memory; the production
// top level (src/accord_top.cpp) passes none.
#pragma once
#include "accord_certify.h"
#include "accord_checker.h"
#include "accord_gate.h"

namespace accord {

struct FrameIn {
    i64 frame, epoch;
    i64 zB[NCLS];
    Evidence ev;
    int scheduler;
    i64 slack;               // < 0: unlimited candidate-plane transactions per destination
    bool checker_fault;
    i64 extra_cycles;        // stall injected before Commit (exercises DeadlineOK)
};

struct FrameOut {
    bool exit;
    int R[N];
    i64 z[NCLS];
    int c_commit;
    int Rhat[N];
    i64 dz[NCLS];
    bool adm_ok, replay_ok, range_ok, deadline_ok, checker_ok;
    int stop[N];
    i64 W[N], WQ[N];
    int verdict[N];          // checker reason per requested destination, -1 when nothing was requested
    Verdict verdicts[N];
    Witness sidecar[N];      // the sidecar's own witnesses, before any hook rewrites them
    int forged_rejected;
    i64 cycles;
};

struct Hooks {
    void* ctx = nullptr;
    void (*witness)(void* ctx, int dest, const Evidence& ev, Witness& w) = nullptr;
    void (*evidence_after_check)(void* ctx, Evidence& ev) = nullptr;
    int (*forged_grants)(void* ctx, Grant* out, int cap) = nullptr;
};

void run_frame(const FrameIn& in, const Hooks& hooks, FrameOut& out);

}  // namespace accord
