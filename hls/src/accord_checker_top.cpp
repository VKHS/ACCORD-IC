// Checker IP: the trusted gate (paper Fig. 1 and Table 2). One call retires one frame.
//
//   1  base logits from the Base FIFO: frame ID, epoch, z_B. The ID must not repeat within the non-reuse
//      window. A frame whose margins close the exit test retires z_B at once and waits for nothing.
//   2  evidence of this frame (assumption A5): the q10 score words. Packets of other frames are dropped by
//      frame ID and epoch.
//   3  witness records of this frame until the end record. Each is checked by the independent checker, which
//      recomputes the request, the bounds over the full pool, closure, the tie and rescue flags and the
//      omission predicate; a grant goes straight into the Graph Commit Table. No port carries a grant.
//   4  replay: a payload row is read through the read port of the payload buffer only for a granted entry,
//      each row once, and must carry the frame ID and epoch of this frame, its owner and a valid CRC. The
//      row is copied before it is checked, and what is checked is what the messages use.
//   5  messages and correction in shadow state, then the one Commit: z_B + dz_G iff Adm_C, ReplayOK, RangeOK,
//      DeadlineOK and no checker fault (Eq. 2); otherwise z_B. A frame whose deadline passes while it is
//      served retires z_B at that point: nothing more is taken from the producer and nothing more is computed.
//
// The producer cannot stall retirement. Its two streams are read without blocking, a word at a time as words
// arrive, and both are watched while either is awaited, so a record nobody is waiting for cannot fill a queue
// and hold the producer up. When the deadline timer expires the frame retires z_B with DeadlineOK false.
// Whatever the producer sends late for that frame carries its ID and is dropped while a later frame is served.
#include "accord_checker.h"
#include "accord_gate.h"
#include "accord_top.h"

namespace accord {
namespace {

// The words of one packet as they arrive, appended to buf (words beyond cap are counted and not stored).
// Never blocks. Returns true when the packet is complete (TLAST seen); n then holds its length.
bool take(axis_stream& s, u32* buf, int cap, int& n) {
    axis_t x;
    while (s.read_nb(x)) {
        if (n < cap) buf[n] = axis_word(x);
        ++n;
        if (axis_last(x)) return true;
    }
    return false;
}

}  // namespace

void accord_checker(axis_stream& s_base, axis_stream& s_evidence, axis_stream& s_witness, axis_stream& m_out,
                    const u32 payload[PAYLOAD_WORDS], volatile const bool* deadline_expired, bool fault_in, u32 burst,
                    u32 counters[CC_COUNT]) {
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
    bool id_ok = true;
    for (int n = 0; n < recent_n; ++n) if (recent[n] == static_cast<int>(id)) id_ok = false;
    recent[recent_pos] = static_cast<int>(id);
    recent_pos = (recent_pos + 1) % NONREUSE;
    if (recent_n < NONREUSE) ++recent_n;

    int R[N];
    requests(zB, R);
    const bool exits = exit_test(zB);
    Outcome o;
    o.c_commit = 0;
    o.adm_ok = o.replay_ok = o.range_ok = o.deadline_ok = o.checker_ok = true;
    for (int c = 0; c < NCLS; ++c) { o.z[c] = zB[c]; o.dz[c] = 0; }
    for (int i = 0; i < N; ++i) o.Rhat[i] = 0;

    cnt[CC_FRAMES] += 1;
    if (!id_ok) cnt[CC_ID_REUSE] += 1;
    if (exits) {
        cnt[CC_EXIT] += 1;
    } else {
        checker.begin_frame(id, epoch, zB, fault_in || !id_ok);
        gct.reset(id, epoch);
        gate.reset();

        // 2 and 3. evidence, then witness records, of this frame
        bool have = false, ended = false, stalled = false;
        int taken = 0;
    serve:
        while (!(have && (ended || taken >= MAX_RECORDS))) {
            if (*deadline_expired) { stalled = true; break; }     // past T_max nothing more is taken
            bool progress = false;
            if (!have && take(s_evidence, ebuf, EVID_WORDS, en)) {
                // canonical evidence: the right length, this frame and epoch, every word in the q10 format
                have = en == EVID_WORDS && head_is(ebuf[0], id, epoch) && unpack_evidence(ebuf, ev);
                if (!have) cnt[CC_DROPPED] += 1;
                en = 0;
                progress = true;
            }
            if (!wfull && take(s_witness, wbuf, WIT_WORDS, wn)) wfull = true;
            if (wfull) {
                if (wn != WIT_WORDS || !head_is(wbuf[0], id, epoch)) {
                    cnt[CC_DROPPED] += 1;               // cut short, too long, or of another frame
                    wfull = false; wn = 0; progress = true;
                } else if (have) {
                    wfull = false; wn = 0; progress = true;
                    ++taken;
                    if (head_kind(wbuf[0]) == WK_END) {
                        ended = true;
                    } else {
                        Witness w;
                        unpack_witness(wbuf, w);
                        const Verdict v = checker.check(ev, w);
                        if (v.reason >= 0 && v.reason < 13) cnt[CC_REASON0 + v.reason] += 1;
                        if (v.has_grant && gct.allocate(v.grant)) {
                            cnt[CC_GRANTS] += 1;
                            if (v.grant.rescue) cnt[CC_RESCUES] += 1;
                        }
                    }
                }                                       // else: a record of this frame waits for its evidence
            }
#ifndef __SYNTHESIS__
            if (!progress) { stalled = true; break; }   // C simulation has no clock: empty streams stay empty,
#endif                                                  // which is a producer that is silent until the deadline
        }

        if (stalled || *deadline_expired) {
            gate.retire_base(zB, checker.fault(), o);   // DeadlineOK false: z_B retires, nothing more is computed
        } else {
            // 4. replay: the payload rows of granted entries, and no others, through the read port
            bool fetched[N];
            for (int j = 0; j < N; ++j) {
                fetched[j] = false;
                ev.row_epoch[j] = -1; ev.row_id[j] = -1; ev.row_crc[j] = -1; ev.row_frame[j] = -1;
            }
        replay:
            for (int d = 0; d < N; ++d) {
                if (!gct.has(d)) continue;
                const Grant& g = gct.entry(d);
                for (int m = 0; m < g.nmem; ++m) {
                    const int j = g.members[m];
                    if (j < 0 || j >= N || fetched[j]) continue;
                    read_payload_row(payload, id, j, ev);
                    fetched[j] = true;
                    cnt[CC_ROWS] += 1;
                }
            }
            // 5. shadow messages and the one Commit
            gate.commit(zB, R, gct, ev, 0, checker.fault(), o);
        }
        if (o.c_commit) cnt[CC_COMMIT] += 1;
        if (!o.adm_ok) cnt[CC_FAIL_ADM] += 1;
        if (!o.replay_ok) cnt[CC_FAIL_REPLAY] += 1;
        if (!o.range_ok) cnt[CC_FAIL_RANGE] += 1;
        if (!o.deadline_ok) cnt[CC_FAIL_DEADLINE] += 1;
        if (!o.checker_ok) cnt[CC_FAIL_FAULT] += 1;
        int rframe = 0;
        for (int i = 0; i < N; ++i) if (o.Rhat[i] > rframe) rframe = o.Rhat[i];
        cnt[CC_RFRAME0 + rframe] += 1;
    }

    // the visible result, written exactly once per frame; TLAST closes every burst-th packet
    u32 flags = (o.c_commit ? OF_COMMIT : 0u) | (exits ? OF_EXIT : 0u) | (o.adm_ok ? OF_ADM : 0u) | (o.replay_ok ? OF_REPLAY : 0u)
                | (o.range_ok ? OF_RANGE : 0u) | (o.deadline_ok ? OF_DEADLINE : 0u) | (o.checker_ok ? OF_CHECKER : 0u)
                | (id_ok ? OF_ID : 0u);
    out_count += 1;
    const bool close = out_count >= burst;
    if (close) out_count = 0;
    m_out.write(axis_make(head_word(id, epoch, 0), false));
    m_out.write(axis_make(flags, false));
visible:
    for (int c = 0; c < NCLS; ++c) m_out.write(axis_make(static_cast<u32>(static_cast<i32>(o.z[c])), close && c == NCLS - 1));
counters_out:
    for (int n = 0; n < CC_COUNT; ++n) counters[n] = cnt[n];
}

}  // namespace accord
