// Producer IP: the speculative, untrusted layer (paper Fig. 1). It gets a frame in the order in which the base engine
// finishes it: the lattice token by token, then a copy of the base logits.
//
//   while the lattice comes in   the integer trunk works on every token as it arrives. The score words of the token go onto
//                                the evidence stream, its payload row with the replay tags into the frame's slot of the
//                                payload buffer. When the logits are there, little of this is left.
//   with the logits              the exit test and the request rule, then one witness record per requested destination and an
//                                end record. A frame that exits costs nothing more; its evidence is dropped by the gate.
//
// Nothing it writes carries authority: the checker IP recomputes every claim, and no stream leads from here into the base
// path.
//
// Frame window. The payload buffer has NONREUSE slots, and frame a uses the slot frame a - NONREUSE used. The producer
// therefore begins frame a only when frame a - NONREUSE has left the gate, which it sees on `retired`. A producer that
// ignored the window could only harm itself: replay compares the frame ID of every row it reads, so an overwritten row costs
// the earlier frame its correction and nothing else.
//
// The number of a frame, how many came before it, stands behind its header. The tap in front of this IP counts them, so the
// producer stays in step whatever IDs the PS gives and also when the tap had to drop a frame.
//
// Frames that have left. When frames arrive faster than they are served, some retire their base logits at the deadline before
// the producer comes to them. Work for such a frame is lost, and it makes the frames behind it late as well. `retired`
// tells: frame number a has left the gate exactly if more than a frames have. The producer looks when it takes the frame and
// once more before it certifies; from then on it reads the packet to its end and computes nothing.
#include "accord_certify.h"
#include "accord_policy.h"
#include "accord_rescue.h"
#include "accord_top.h"
#include "accord_trunk.h"

namespace accord {
namespace {

// The record of a claim about a large pool onto the stream, sealed with the digest over its words: those with the planes come out of
// their memory as they are sent.
template <class Pool> inline void send_claim(axis_stream& s, i64 id, i64 epoch, int dest, int R, const ArcsResult& res, const Pool& tc) {
    u32 first[3];
    claim_words(to_witness<ButThePlanes>(id, epoch, dest, R, res), first);
    first[0] = head_word(id, epoch, WK_WITNESS);
    u16 crc = 0xFFFF;
    ACCORD_LANES
    for (int n = 0; n < 3; ++n) {
        ACCORD_UNROLL
        s.write(axis_make(first[n], false));
        crc = crc16_word(crc, first[n]);
    }
planes:
    for (int n = 0; n < WIT_WORDS - 4; ++n) {
        ACCORD_PIPELINE
        const u32 x = tc.known.w[n];
        s.write(axis_make(x, false));
        crc = crc16_word(crc, x);
    }
    s.write(axis_make(crc, true));
}

}  // namespace

void producer_certify(i64 id, i64 epoch, const i64 zB[NCLS], const Ranking& rank, const Scores& sc, int scheduler, i64 slack,
                      axis_stream& m_witness, u32 counters[PC_COUNT]) {
    RescueBudget budget;          // the producer's own view of the omission budget; the checker keeps its own
    budget.init(zB);
destinations:
    for (int i = 0; i < N; ++i) {
        const int R = request(rank, i);
        if (R == 0) continue;
        const ArcsResult res = ca_arcs(sc, i, R, slack, scheduler, budget);
        [[maybe_unused]] u32 words[WIT_WORDS];
        if constexpr (SMALL_POOL) {
            pack_witness(to_witness(id, epoch, i, R, res), words);
            write_sealed(m_witness, words);
        } else {
            send_claim(m_witness, id, epoch, i, R, res, res.tc);
        }
        counters[R == 1 ? PC_REQ_R1 : PC_REQ_R2] += 1;
        counters[PC_STOP0 + res.tq] += 1;
        counters[PC_W] += static_cast<u32>(res.W);
        counters[PC_WQ] += static_cast<u32>(res.WQ);
        if (res.r_claim == 0) counters[PC_REFUSED] += 1;
        if (res.rescue) counters[PC_RESCUE] += 1;
    }
    write_end_record(m_witness, id, epoch);
}

void accord_producer(axis_stream& s_frame, axis_stream& m_evidence, axis_stream& m_witness, u32 payload[PAYLOAD_WORDS],
                     volatile const u32* retired, volatile const int* scheduler, volatile const i64* slack,
                     u32 counters[PC_COUNT]) {
#if !defined(__BAMBU__)
#pragma HLS INTERFACE axis port = s_frame
#pragma HLS INTERFACE axis port = m_evidence
#pragma HLS INTERFACE axis port = m_witness
#pragma HLS INTERFACE bram port = payload
#pragma HLS INTERFACE ap_none port = retired
#pragma HLS INTERFACE s_axilite port = scheduler
#pragma HLS INTERFACE s_axilite port = slack
#pragma HLS INTERFACE s_axilite port = counters
#pragma HLS INTERFACE s_axilite port = return
#endif
    static u32 cnt[PC_COUNT];
    static u64 token[LAT_WORDS];
    static TrunkSums<TRUNK_UNITS> sums;
    static Scores sc;
    static u32 head = 0, number = 0;
    static bool begun = false;                // a frame has been announced and waits for its slot
#if !defined(__BAMBU__)
#pragma HLS reset variable = begun
#endif

    if (!begun) {
        head = axis_word(s_frame.read());
        number = axis_word(s_frame.read());
        begun = true;
    }
    const i32 ahead = static_cast<i32>(number - *retired);                // frames in flight before this one; negative if it has left
    // the frame window: NONREUSE frames are in flight, so the slot of this frame is still in use
    if (ahead >= NONREUSE) return;
    begun = false;
    const i64 id = head_id(head), epoch = head_epoch(head);
    bool left = ahead < 0;                                                // this frame has retired already

    if (!left) m_evidence.write(axis_make(head_word(id, epoch, 0), false));
tokens:
    for (int i = 0; i < N; ++i) {
        read_token(s_frame, token);
        if (left) continue;
        trunk_sums(token, sums);
        send_scores(m_evidence, i, sums, sc);
        store_payload(payload, id, epoch, i, sums);                     // before anything names the row
    }
    i64 zB[NCLS];
    const Ranking rank = read_logits(s_frame, zB);
    const int order = *scheduler;             // the PS's settings, as they are when the frame's logits are here
    const i64 limit = *slack;
    left = left | (static_cast<i32>(number - *retired) < 0);
    const bool leaves = exits(rank);          // a frame that exits through the base engine costs no more relation work
    const bool skipped = !leaves && left;     // nobody waits for its result any more
    cnt[PC_FRAMES] += 1;
    cnt[PC_EXIT] += leaves ? 1u : 0u;
    cnt[PC_SKIPPED] += skipped ? 1u : 0u;
    if (!leaves && !skipped) producer_certify(id, epoch, zB, rank, sc, order, limit, m_witness, cnt);
counters_out:
    for (int n = PC_COUNT - 1; n >= 0; --n) {
        ACCORD_PIPELINE
        counters[n] = cnt[n];                 // the count of frames, element 0, last
    }
}

}  // namespace accord
