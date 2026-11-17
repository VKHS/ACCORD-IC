// Independent checker IP. State (frame metadata, request vector, omission budget, one verdict per
// destination) lives in the object and is reset by CK_BEGIN.
#include "accord_checker.h"
#include "accord_top.h"

namespace accord {

void accord_checker_top(int cmd, i64 frame, i64 epoch, const i64 zB[NCLS], bool fault, const Evidence* ev,
                        const Witness* w, Verdict* verdict) {
#pragma HLS INTERFACE m_axi port = ev offset = slave bundle = gmem depth = 1
#pragma HLS INTERFACE m_axi port = w offset = slave bundle = gmem depth = 1
#pragma HLS INTERFACE m_axi port = verdict offset = slave bundle = gmem depth = 1
#pragma HLS INTERFACE s_axilite port = ev
#pragma HLS INTERFACE s_axilite port = w
#pragma HLS INTERFACE s_axilite port = verdict
#pragma HLS INTERFACE s_axilite port = cmd
#pragma HLS INTERFACE s_axilite port = frame
#pragma HLS INTERFACE s_axilite port = epoch
#pragma HLS INTERFACE s_axilite port = zB
#pragma HLS INTERFACE s_axilite port = fault
#pragma HLS INTERFACE s_axilite port = return
    static Checker checker;
    if (cmd == CK_BEGIN) {
        checker.begin_frame(frame, epoch, zB, fault);
    } else {
        *verdict = checker.check(*ev, *w);
    }
}

}  // namespace accord
