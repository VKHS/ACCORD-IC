// Top-level functions of the two HLS IPs. In the paper (Sec. 3, Fig. 3a) producer and checker are "distinct
// HLS IPs generated from the same manifest", so that grant authority and recomputation are physically apart.
//
//   src/accord_producer_top.cpp   speculative layer: integer trunk, admission, NRE and CA-ARCS. Reads its
//                                 copy of the base logits and the lattice, writes the payload rows of the
//                                 frame into the payload buffer, and sends the score words of the canonical
//                                 evidence and one witness record per requested destination.
//   src/accord_checker_top.cpp    trusted gate: the independent checker, the Graph Commit Table, replay,
//                                 messages, shadow state and the single Commit. Reads the base logits from
//                                 the Base FIFO, the evidence and the witness records; reads a payload row
//                                 through the read port of the payload buffer only for a granted entry;
//                                 writes the visible logits once per frame.
//
// The payload buffer is a memory of the speculative layer between the two IPs (Fig. 1: "q8; guarded read
// port"): the producer IP holds its write port, the checker IP its read port. Payload reaches the trusted
// layer on no other way, so a row nobody was granted never crosses the permission boundary.
//
// The two translation units share no certification code: the checker IP is built without accord_certify.h
// and the producer IP without the checker or the gate. A grant never leaves the checker IP: it goes from
// the checker function to the GCT inside it, so no port exists on which a grant could be presented
// (assumption A2). Both run in the PL from stream to stream; the PS starts them once and reads counters.
#pragma once
#include "accord_stream.h"

namespace accord {

// Counters of the producer (the demand ledger and the stopping depths the hardware records).
enum ProducerCounter : int {
    PC_FRAMES = 0, PC_EXIT, PC_REQ_R1, PC_REQ_R2, PC_REFUSED, PC_RESCUE, PC_W, PC_WQ,
    PC_SKIPPED,                             // frames that had left the gate before the producer came to them
    PC_STOP0,                               // PC_STOP0 + t: destinations that stopped at depth t = 0..DB
    PC_COUNT = PC_STOP0 + 9
};
// Counters of the checker IP.
enum CheckerCounter : int {
    CC_FRAMES = 0, CC_EXIT, CC_COMMIT, CC_FAIL_ADM, CC_FAIL_REPLAY, CC_FAIL_RANGE, CC_FAIL_DEADLINE, CC_FAIL_FAULT,
    CC_ID_REUSE, CC_GRANTS, CC_RESCUES, CC_DROPPED,
    CC_ROWS,                                // payload rows read through the read port: granted rows, each once per frame
    CC_RFRAME0, CC_RFRAME1, CC_RFRAME2,
    CC_REASON0,                             // CC_REASON0 + r: verdicts with checker reason r (accord_types.h)
    CC_COUNT = CC_REASON0 + 13
};
static_assert(DB + 1 <= 9, "stop-depth counters");

// Certification stage of the producer for one frame whose score words are given (the trunk output); rank is the ranking of
// its base logits.
void producer_certify(i64 id, i64 epoch, const i64 zB[NCLS], const Ranking& rank, const Scores& sc, int scheduler, i64 slack,
                      axis_stream& m_witness, u32 counters[PC_COUNT]);

// payload is the write port of the payload buffer. retired is the number of frames that have left the gate
// (the count of output packets, from the deadline timer): the producer takes a frame only while fewer than
// NONREUSE frames lie between it and the last retired one, so the slot it writes is never the slot of a
// frame that is still being served. A frame that has already left the gate when its packet has been read (it
// retired its base logits at the deadline while the producer was behind) is skipped: its packet is consumed
// and nothing is computed for it. Both rules number the frames by counting, so they rest on the PS sending one
// frame packet per base packet, in the same order (accord/driver.py).
//
// The registers the PS writes (scheduler and slack here, burst below) are read through a volatile pointer when the
// packet of a frame has arrived, and so apply from the next frame on. A plain argument would leave it to the
// schedule of the HLS tool when it is read, and an IP that restarts itself waits inside a call for its next frame:
// it could serve that frame with what the register held before. counters is written when the frame is done, element
// 0 (the count of frames) last: a PS that reads the frame it is waiting for in element 0 reads a complete set
// (accord/driver.py: counters).
void accord_producer(axis_stream& s_frame, axis_stream& m_evidence, axis_stream& m_witness, u32 payload[PAYLOAD_WORDS],
                     volatile const u32* retired, volatile const int* scheduler, volatile const i64* slack,
                     u32 counters[PC_COUNT]);

// payload is the read port of the payload buffer. deadline_expired comes from the deadline timer
// (hw/rtl/accord_deadline_timer.v): the oldest frame in the system, which is the one being served, has been
// there for more than T_max cycles. fault_in is the escalation input of an external fault monitor; it is looked at
// together with the timer, and a frame during whose service it was seen high does not commit. burst is the number of
// output packets after which TLAST is set (0 or 1: every packet), so that one DMA transfer can receive a burst of
// frames.
void accord_checker(axis_stream& s_base, axis_stream& s_evidence, axis_stream& s_witness, axis_stream& m_out,
                    const u32 payload[PAYLOAD_WORDS], volatile const bool* deadline_expired, volatile const bool* fault_in,
                    volatile const u32* burst, u32 counters[CC_COUNT]);

}  // namespace accord
