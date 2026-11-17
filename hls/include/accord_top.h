// Top-level functions of the three IPs (paper Fig. 1). They are separate translation units so
// that the checker IP contains none of the sidecar's code, and the gate IP contains neither:
//
//   src/accord_sidecar_top.cpp   untrusted NRE / CA-ARCS: evidence -> witness
//   src/accord_checker_top.cpp   independent checker: witness + evidence -> verdict, the only
//                                block that can mint a grant (assumption A2)
//   src/accord_gate_top.cpp      trusted gate: GCT, replay, shadow state, the single Commit
//
// The interface pragmas make every record pointer (evidence, witness, grant, verdict, outcome, statistics)
// an AXI4 master port whose base address the PS writes into an AXI4-Lite register, and keep the scalars
// and the z_B array on AXI4-Lite. The records are laid out as accord/hwlayout.py describes. None of this
// has been synthesised in the repository's development environment.
#pragma once
#include "accord_types.h"
#include "accord_gate.h"

namespace accord {

struct SidecarStats {
    i64 W, WQ;
    int tq, steps;
};

void accord_sidecar_top(const Evidence* ev, int dest, int r_req, i64 slack, int scheduler, bool rescue_ok,
                        Witness* witness, SidecarStats* stats);

enum CheckerCmd : int { CK_BEGIN = 0, CK_CHECK = 1 };
void accord_checker_top(int cmd, i64 frame, i64 epoch, const i64 zB[NCLS], bool fault, const Evidence* ev,
                        const Witness* w, Verdict* verdict);

enum GateCmd : int { GT_BEGIN = 0, GT_ALLOCATE = 1, GT_COMMIT = 2 };
void accord_gate_top(int cmd, i64 frame, i64 epoch, const Grant* grant, const i64 zB[NCLS], const Evidence* ev,
                     i64 cycles, bool checker_fault, bool* allocated, Outcome* outcome);

}  // namespace accord
