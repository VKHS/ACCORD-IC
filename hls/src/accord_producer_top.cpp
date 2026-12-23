// Producer IP: the speculative, untrusted layer (paper Fig. 1). For every frame it reads its copy of the
// base logits and the lattice from its own stream, and for a frame that does not exit it runs the integer
// trunk, writes the payload rows with their replay tags into the frame's slot of the payload buffer, sends
// the score words of the canonical evidence, and sends one witness record per requested destination followed
// by an end record. Nothing it writes carries authority: the checker IP recomputes every claim, and no stream
// leads from here into the base path.
//
// Frame window. The payload buffer has NONREUSE slots, and frame a uses the slot frame a - NONREUSE used.
// The producer therefore takes frame a only when frame a - NONREUSE has left the gate, which it sees on
// `retired`. A producer that ignored the window could only harm itself: replay compares the frame ID of
// every row it reads, so an overwritten row costs the earlier frame its correction and nothing else.
//
// Frames that have left. When frames arrive faster than they are served, some retire their base logits at the
// deadline before the producer comes to them. Work for such a frame is lost, and it makes the frames behind it
// late as well. `retired` tells: frame number `admitted` has left the gate exactly if more than `admitted`
// frames have. The producer reads the packet of such a frame, computes nothing and sends nothing, so it is
// back in step after one packet per frame it is behind. A frame that exits is counted as an exit either way.
#include "accord_certify.h"
#include "accord_policy.h"
#include "accord_rescue.h"
#include "accord_top.h"
#include "accord_trunk.h"

namespace accord {

void producer_certify(i64 id, i64 epoch, const i64 zB[NCLS], const Evidence& ev, int scheduler, i64 slack,
                      axis_stream& m_witness, u32 counters[PC_COUNT]) {
    int R[N];
    requests(zB, R);
    RescueBudget budget;          // the producer's own view of the omission budget; the checker keeps its own
    budget.init(zB);
destinations:
    for (int i = 0; i < N; ++i) {
        if (R[i] == 0) continue;
        word_t K[NCAND][DS];
        i64 bias[NCAND];
        i32 tie[NCAND];
        int slot = 0;
    pool:
        for (int j = 0; j < N; ++j) {
            if (j == i) continue;
            for (int c = 0; c < DS; ++c) K[slot][c] = ev.k[j][c];
            bias[slot] = BIAS[i][j];
            tie[slot] = TIE_RANK[j];
            ++slot;
        }
        const bool rescue_ok = (R[i] == 2) && budget.would_admit(i);
        const ArcsResult res = ca_arcs(ev.q[i], K, bias, tie, R[i], slack, scheduler, rescue_ok);
        if (res.rescue) budget.admit(i);
        const Witness w = to_witness(id, epoch, i, R[i], res);
        u32 words[WIT_WORDS];
        pack_witness(w, words);
        write_record(m_witness, words);
        counters[R[i] == 1 ? PC_REQ_R1 : PC_REQ_R2] += 1;
        counters[PC_STOP0 + res.tq] += 1;
        counters[PC_W] += static_cast<u32>(res.W);
        counters[PC_WQ] += static_cast<u32>(res.WQ);
        if (res.r_claim == 0) counters[PC_REFUSED] += 1;
        if (res.rescue) counters[PC_RESCUE] += 1;
    }
    write_end_record(m_witness, id, epoch);
}

void accord_producer(axis_stream& s_frame, axis_stream& m_evidence, axis_stream& m_witness, u32 payload[PAYLOAD_WORDS],
                     volatile const u32* retired, int scheduler, i64 slack, u32 counters[PC_COUNT]) {
#pragma HLS INTERFACE axis port = s_frame
#pragma HLS INTERFACE axis port = m_evidence
#pragma HLS INTERFACE axis port = m_witness
#pragma HLS INTERFACE bram port = payload
#pragma HLS INTERFACE ap_none port = retired
#pragma HLS INTERFACE s_axilite port = scheduler
#pragma HLS INTERFACE s_axilite port = slack
#pragma HLS INTERFACE s_axilite port = counters
#pragma HLS INTERFACE s_axilite port = return
    static u32 cnt[PC_COUNT];
    static lat_t H[N][D];
    static Evidence ev;
    static u32 words[EVID_WORDS];
    static u32 admitted = 0;                  // frames taken so far; reset together with the timer's count
#pragma HLS reset variable = admitted

    // the frame window: NONREUSE frames are in flight, so the slot of the next frame is still in use
    if (static_cast<i32>(admitted - *retired) >= NONREUSE) return;

    i64 id, epoch, zB[NCLS];
    read_base(s_frame, id, epoch, zB);
    read_lattice(s_frame, H);
    const bool left = static_cast<i32>(*retired - admitted) > 0;      // this frame has retired already
    admitted += 1;
    cnt[PC_FRAMES] += 1;
    if (exit_test(zB)) {
        cnt[PC_EXIT] += 1;                    // a frame that exits through the base engine costs no relation work
    } else if (left) {
        cnt[PC_SKIPPED] += 1;                 // nobody waits for its result any more
    } else {
        trunk(H, id, epoch, ev);
        write_payload(payload, ev, id);       // the rows with their replay tags, before anything names the frame
        pack_evidence(ev, words);
    evidence:
        for (int n = 0; n < EVID_WORDS; ++n) m_evidence.write(axis_make(words[n], n == EVID_WORDS - 1));
        producer_certify(id, epoch, zB, ev, scheduler, slack, m_witness, cnt);
    }
counters_out:
    for (int n = 0; n < PC_COUNT; ++n) counters[n] = cnt[n];
}

}  // namespace accord
