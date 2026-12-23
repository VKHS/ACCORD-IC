// Checker IP: the trusted gate (paper Fig. 1 and Table 2). One call retires one frame.
//
//   1  base logits from the Base FIFO: frame ID, epoch, z_B. The ID must not repeat within the non-reuse
//      window. A frame whose margins close the exit test, and one whose deadline has passed while it waited
//      behind others, retires z_B at once: nothing is prepared for it.
//   2  evidence of this frame (assumption A5): the q10 score words. Packets of other frames are dropped by
//      frame ID and epoch.
//   3  witness records of this frame until the end record. Each is checked by the independent checker, which
//      recomputes the request, the bounds over the full pool, closure, the tie and rescue flags and the
//      omission predicate; a grant goes straight into the Graph Commit Table. No port carries a grant.
//   4  replay, as soon as a destination has its entry: a payload row is read through the read port of the payload
//      buffer only for a granted entry, each row once, and must carry the frame ID and epoch of this frame,
//      its owner and a valid CRC. The row is copied before it is checked, and what is checked is what the
//      message uses. The message goes into shadow state.
//   5  the correction, then the one Commit: z_B + dz_G iff Adm_C, ReplayOK, RangeOK, DeadlineOK and no checker
//      fault (Eq. 2); otherwise z_B.
//
// Steps 2 to 4 are one loop. Each pass looks at the deadline timer and then does one piece of work: it takes the
// evidence, or judges a record, or replays the destination granted before. A frame whose deadline passes while it
// is served retires z_B at the next look: nothing more is taken from the producer and nothing more is computed.
//
// The producer cannot stall retirement. Its two streams are read without blocking, a word at a time as words
// arrive, and both are watched while either is awaited, so a record nobody is waiting for cannot fill a queue
// and hold the producer up. Whatever the producer sends late for a frame carries its ID and is dropped while a
// later frame is served.
#include "accord_checker.h"
#include "accord_gate.h"
#include "accord_hls.h"
#include "accord_top.h"

namespace accord {
namespace {

// The words of one packet as they arrive, appended to buf (words beyond cap are counted and not stored).
// Never blocks. Returns true when the packet is complete (TLAST seen); n then holds its length.
bool take(axis_stream& s, u32* buf, int cap, int& n) {
    int m = n;
    bool last = false;
words:
    for (;;) {
        ACCORD_PIPELINE
        axis_t x;
        if (last || !s.read_nb(x)) break;
        if (m < cap) buf[m] = axis_word(x);
        ++m;
        last = axis_last(x);
    }
    n = m;
    return last;
}

}  // namespace

void accord_checker(axis_stream& s_base, axis_stream& s_evidence, axis_stream& s_witness, axis_stream& m_out,
                    const u32 payload[PAYLOAD_WORDS], volatile const bool* deadline_expired, volatile const bool* fault_in,
                    volatile const u32* burst, u32 counters[CC_COUNT]) {
#if !defined(__BAMBU__)
#pragma HLS INTERFACE axis port = s_base
#pragma HLS INTERFACE axis port = s_evidence
#pragma HLS INTERFACE axis port = s_witness
#pragma HLS INTERFACE axis port = m_out
#pragma HLS INTERFACE bram port = payload
#pragma HLS INTERFACE ap_none port = deadline_expired
#pragma HLS INTERFACE ap_none port = fault_in
#pragma HLS INTERFACE s_axilite port = burst
#pragma HLS INTERFACE s_axilite port = counters
#pragma HLS INTERFACE s_axilite port = return
#endif
    static Checker checker;
    static GCT gct;
    static Gate gate;
    static Evidence ev;
    static u32 cnt[CC_COUNT];
    static int recent[NONREUSE];
    static int recent_n = 0, recent_pos = 0;
    // packets being assembled; a packet cut short by a deadline is finished, and dropped, by a later frame
    static u32 ebuf[EVID_WORDS];
    static int en = 0;
    static u32 wbuf[WIT_WORDS];
    static int wn = 0;
    static bool wfull = false;          // wbuf holds a complete record that has not been dealt with
    static u32 out_count = 0;

    // 1. base logits (the strict-priority path)
    i64 id, epoch, zB[NCLS];
    read_base(s_base, id, epoch, zB);
    const u32 burst_now = *burst;       // as the PS has set it for the burst this frame belongs to
    bool id_ok = true;
    for (int n = 0; n < recent_n; ++n) if (recent[n] == static_cast<int>(id)) id_ok = false;
    recent[recent_pos] = static_cast<int>(id);
    recent_pos = (recent_pos + 1) % NONREUSE;
    if (recent_n < NONREUSE) ++recent_n;

    const bool exits = exit_test(zB);
    Outcome o;
    o.c_commit = 0;
    o.adm_ok = o.replay_ok = o.range_ok = o.deadline_ok = o.checker_ok = true;

    cnt[CC_FRAMES] += 1;
    cnt[CC_ID_REUSE] += id_ok ? 0u : 1u;
    cnt[CC_EXIT] += exits ? 1u : 0u;
    if (!exits) {
        bool fault = !id_ok || *fault_in;                   // the frame ID is in use, or fault_in was seen high
        bool stalled = *deadline_expired;
        gate.open();
        if (!stalled) {
            checker.begin_frame(id, epoch, zB, fault);
            gct.reset(id, epoch);
            u32 fetched = 0;                                // bit j: payload row j of this frame has been read
            for (int j = 0; j < N; ++j) {
                ACCORD_PIPELINE
                ev.row_epoch[j] = -1; ev.row_id[j] = -1; ev.row_crc[j] = -1; ev.row_frame[j] = -1;
            }
            bool have = false, ended = false;               // the evidence is here; the end record is here
            int taken = 0;                                  // records of this frame taken so far
            int due = -1;                                   // a destination with a grant whose rows are not replayed yet
        serve:
            while (due >= 0 || !(have && (ended || taken >= MAX_RECORDS))) {
                fault = fault | *fault_in;
                if (*deadline_expired) { stalled = true; break; }     // past T_max nothing more is taken
                if (due >= 0) {
                    // 4. replay and shadow state: the payload rows of the entry, and no others, through the read port
                    const GctEntry& g = gct.entry(due);
                replay:
                    for (int m = 0; m < g.nmem; ++m) {
                        const int j = g.members[m];
                        if (j < 0 || j >= N || ((fetched >> j) & 1u) != 0) continue;
                        read_payload_row(payload, id, j, ev);
                        fetched |= static_cast<u32>(1) << j;
                        cnt[CC_ROWS] += 1;
                    }
                    gate.relate(gct, due, ev);
                    due = -1;
                    continue;
                }
                if (!have && take(s_evidence, ebuf, EVID_WORDS, en)) {
                    // 2. canonical evidence: the right length, this frame and epoch, every word in the q10 format
                    have = en == EVID_WORDS && head_is(ebuf[0], id, epoch) && unpack_evidence(ebuf, ev);
                    if (!have) cnt[CC_DROPPED] += 1;
                    en = 0;
                    continue;
                }
                if (!wfull && take(s_witness, wbuf, WIT_WORDS, wn)) wfull = true;
                const bool mine = wn == WIT_WORDS && head_is(wbuf[0], id, epoch);
                if (!wfull || (mine && !have)) {            // nothing has come, or a record waits for its evidence
#if !defined(__SYNTHESIS__) && !defined(__BAMBU__)
                    stalled = true;                         // C simulation has no clock: empty streams stay empty,
                    break;                                  // which is a producer that is silent until the deadline
#else
                    continue;
#endif
                }
                wfull = false; wn = 0;
                if (!mine) {                                // cut short, too long, or of another frame
                    cnt[CC_DROPPED] += 1;
                    continue;
                }
                ++taken;
                if (head_kind(wbuf[0]) == WK_END) {
                    ended = true;
                    continue;
                }
                // 3. a claim about one destination, and the verdict on it
                Witness w;
                unpack_witness(wbuf, w);
                Grant g;
                const int reason = checker.judge(ev, w, g);
                cnt[CC_REASON0 + reason] += 1;
                if (reason == R_ACCEPTED && gct.allocate(g)) {
                    cnt[CC_GRANTS] += 1;
                    cnt[CC_RESCUES] += g.rescue ? 1u : 0u;
                    due = g.dest;
                }
            }
        }
        // 5. the one Commit. The last look at the timer is DeadlineOK itself: only the decision and the output
        // packet come after it
        if (stalled) {
            gate.retire_base(zB, fault, o);                 // DeadlineOK false: z_B retires, nothing more is computed
        } else {
            gate.settle(zB, checker.requested(), gct, o);
            fault = fault | *fault_in;
            gate.retire(zB, !*deadline_expired, fault, o);
        }
        cnt[CC_COMMIT] += o.c_commit ? 1u : 0u;
        cnt[CC_FAIL_ADM] += o.adm_ok ? 0u : 1u;
        cnt[CC_FAIL_REPLAY] += o.replay_ok ? 0u : 1u;
        cnt[CC_FAIL_RANGE] += o.range_ok ? 0u : 1u;
        cnt[CC_FAIL_DEADLINE] += o.deadline_ok ? 0u : 1u;
        cnt[CC_FAIL_FAULT] += o.checker_ok ? 0u : 1u;
        cnt[CC_RFRAME0 + o.Rmax] += 1;
    }

    // the visible result, written exactly once per frame; TLAST closes every burst-th packet
    u32 flags = (o.c_commit ? OF_COMMIT : 0u) | (exits ? OF_EXIT : 0u) | (o.adm_ok ? OF_ADM : 0u) | (o.replay_ok ? OF_REPLAY : 0u)
                | (o.range_ok ? OF_RANGE : 0u) | (o.deadline_ok ? OF_DEADLINE : 0u) | (o.checker_ok ? OF_CHECKER : 0u)
                | (id_ok ? OF_ID : 0u);
    out_count += 1;
    const bool close = out_count >= burst_now;
    if (close) out_count = 0;
    m_out.write(axis_make(head_word(id, epoch, 0), false));
    m_out.write(axis_make(flags, false));
visible:
    for (int c = 0; c < NCLS; ++c) {
        const i64 z = exits ? zB[c] : o.z[c];
        m_out.write(axis_make(static_cast<u32>(static_cast<i32>(z)), close && c == NCLS - 1));
    }
counters_out:
    for (int n = CC_COUNT - 1; n >= 0; --n) {
        ACCORD_PIPELINE
        counters[n] = cnt[n];                           // the count of frames, element 0, last
    }
}

}  // namespace accord
