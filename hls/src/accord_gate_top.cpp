// Trusted gate IP: GCT, replay, shadow state and the single Commit. The tag check is the wire from
// the checker (accord_token.h); the HLS project adds src/accord_checker.cpp only to resolve it.
#include "accord_gate.h"
#include "accord_top.h"

namespace accord {

void accord_gate_top(int cmd, i64 frame, i64 epoch, const Grant* grant, const i64 zB[NCLS], const Evidence* ev,
                     i64 cycles, bool checker_fault, bool* allocated, Outcome* outcome) {
#pragma HLS INTERFACE m_axi port = ev offset = slave bundle = gmem depth = 1
#pragma HLS INTERFACE m_axi port = grant offset = slave bundle = gmem depth = 1
#pragma HLS INTERFACE m_axi port = allocated offset = slave bundle = gmem depth = 1
#pragma HLS INTERFACE m_axi port = outcome offset = slave bundle = gmem depth = 1
#pragma HLS INTERFACE s_axilite port = ev
#pragma HLS INTERFACE s_axilite port = grant
#pragma HLS INTERFACE s_axilite port = allocated
#pragma HLS INTERFACE s_axilite port = outcome
#pragma HLS INTERFACE s_axilite port = cmd
#pragma HLS INTERFACE s_axilite port = frame
#pragma HLS INTERFACE s_axilite port = epoch
#pragma HLS INTERFACE s_axilite port = zB
#pragma HLS INTERFACE s_axilite port = cycles
#pragma HLS INTERFACE s_axilite port = checker_fault
#pragma HLS INTERFACE s_axilite port = return
    static GCT gct;
    static Gate gate;
    if (cmd == GT_BEGIN) {
        gct.reset(frame, epoch);
        gate.reset();
    } else if (cmd == GT_ALLOCATE) {
        *allocated = gct.allocate(*grant);
    } else {
        int R[N];
        requests(zB, R);
        gate.commit(zB, R, gct, *ev, cycles, checker_fault, *outcome);
    }
}

}  // namespace accord
