// Untrusted sidecar IP: CA-ARCS for one destination.
#include "accord_certify.h"
#include "accord_top.h"

namespace accord {

void accord_sidecar_top(const Evidence* ev, int dest, int r_req, i64 slack, int scheduler, bool rescue_ok,
                        Witness* witness, SidecarStats* stats) {
#pragma HLS INTERFACE m_axi port = ev offset = slave bundle = gmem depth = 1
#pragma HLS INTERFACE m_axi port = witness offset = slave bundle = gmem depth = 1
#pragma HLS INTERFACE m_axi port = stats offset = slave bundle = gmem depth = 1
#pragma HLS INTERFACE s_axilite port = ev
#pragma HLS INTERFACE s_axilite port = witness
#pragma HLS INTERFACE s_axilite port = stats
#pragma HLS INTERFACE s_axilite port = dest
#pragma HLS INTERFACE s_axilite port = r_req
#pragma HLS INTERFACE s_axilite port = slack
#pragma HLS INTERFACE s_axilite port = scheduler
#pragma HLS INTERFACE s_axilite port = rescue_ok
#pragma HLS INTERFACE s_axilite port = return
    i32 K[NCAND][DS];
    i64 bias[NCAND];
    i32 tie[NCAND];
#pragma HLS ARRAY_PARTITION variable = K complete dim = 2
    int slot = 0;
pool:
    for (int j = 0; j < N; ++j) {
        if (j == dest) continue;
        for (int c = 0; c < DS; ++c) K[slot][c] = ev->k[j][c];
        bias[slot] = BIAS[dest][j];
        tie[slot] = TIE_RANK[j];
        ++slot;
    }
    const ArcsResult res = ca_arcs(ev->q[dest], K, bias, tie, r_req, slack, scheduler, rescue_ok);
    *witness = to_witness(ev->frame, ev->epoch, dest, r_req, res);
    stats->W = res.W;
    stats->WQ = res.WQ;
    stats->tq = res.tq;
    stats->steps = res.steps;
}

}  // namespace accord
