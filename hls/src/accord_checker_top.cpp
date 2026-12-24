// Checker IP: the trusted gate (paper Fig. 1 and Table 2). One call retires one frame.
//
//   1  base logits from the Base FIFO: frame ID, epoch, z_B. The ID must not repeat within the non-reuse
//      window. A frame whose margins close the exit test, and one whose deadline has passed while it waited
//      behind others, retires z_B at once: nothing is prepared for it.
//   2  evidence of this frame (assumption A5): the q10 score words. The trunk works while the base engine still computes, so
//      they often come before the logits and are taken while the gate is idle, straight into the memory the checker
//      reads. Packets of other frames are dropped by frame ID and epoch; those of a frame that has left are no fault and
//      are not counted.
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

// The evidence packet on its way in: the score words go into the memory they are read from as they come, two of the stream
// to one of the memory, and each is held against the q10 format.
struct Inbox {
    int n;                  // words taken so far, the header included
    int token, part, at;    // where the next one goes: word at / 2 of q or k of a token
    u32 head, low;
    bool ok;                // every score so far is a q10 word
    bool held;              // the packet is complete and nobody has looked at it

    void clear() { n = 0; token = 0; part = QUERY; at = 0; ok = true; held = false; }
    bool whole() const { return n == EVID_WORDS; }
    // Never blocks; returns true when the packet is complete.
    ACCORD_INLINE bool take(axis_stream& s, Scores& scores) {
        bool last = false;
    words:
        for (;;) {
            ACCORD_PIPELINE
            axis_t x;
            if (last || !s.read_nb(x)) break;
            const u32 w = axis_word(x);
            const bool header = n == 0, data = (!header) & (n < EVID_WORDS);        // words beyond the packet are counted only
            const bool fits = in_format(sext(w & 0xFFFFu, 16), BR) & in_format(sext(w >> 16, 16), BR);
            if (data) scores.w[part][token][at / 2] = at % 2 == 1 ? (static_cast<u64>(w) << 32) | low : static_cast<u64>(w);
            head = header ? w : head;
            low = w;
            ok = ok & ((!data) | fits);
            const bool end = at == DS / 2 - 1;
            token += (data & end & (part == KEY)) ? 1 : 0;
            part = (data & end) ? 1 - part : part;
            at = data ? (end ? 0 : at + 1) : at;
            ++n;
            last = axis_last(x);
        }
        held = last;
        return last;
    }
};

// The header names one of these frames.
bool has_left(const u32 heads[NONREUSE], int n, u32 head) {
    bool found = false;
each:
    for (int i = 0; i < NONREUSE; ++i) {
        ACCORD_PIPELINE
        found = found | ((i < n) & (((heads[i] ^ head) & 0x0FFFFFFFu) == 0));
    }
    return found;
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
    static Scores scores;               // the evidence the checker reads
    static u64 rows[N][PROW_WORDS / 2]; // payload rows of granted neighbours, copied out of the payload buffer
    static i64 dz[NCLS];                // the correction, which nothing but Eq. (2) reads
    static u32 cnt[CC_COUNT];
    static u32 recent[NONREUSE];        // the headers of the last frames
    static int recent_n = 0, recent_pos = 0;
    // packets being assembled; a packet cut short by a deadline is finished, and dropped, by a later frame
    static Inbox evidence = {0, 0, QUERY, 0, 0, 0, true, false};
    static u32 wbuf[WIT_WORDS];
    static int wn = 0;
    static bool wfull = false;          // wbuf holds a complete record that has not been dealt with
    static u32 out_count = 0;

    // 1. base logits (the strict-priority path). While no frame is there, the evidence of the next one comes in; that of
    // a frame that has left, as every frame does that exits, is thrown away
    u32 head;
    auto gone = [&]() { return evidence.held && evidence.whole() && has_left(recent, recent_n, evidence.head); };
    auto ahead = [&]() {                // true when a packet has been dealt with and more may be there
        if (evidence.held || !evidence.take(s_evidence, scores)) return false;
        if (gone()) evidence.clear();
        return true;
    };
    if (gone()) evidence.clear();       // it was of the frame that has just left
#if !defined(__SYNTHESIS__) && !defined(__BAMBU__)
    while (ahead()) {}                  // C simulation has no clock: what has come by now came while the gate was idle
    head = axis_word(s_base.read());
#else
idle:
    for (;;) {
        axis_t x;
        if (s_base.read_nb(x)) {
            head = axis_word(x);
            break;
        }
        ahead();
    }
#endif
    const i64 id = head_id(head), epoch = head_epoch(head);
    i64 zB[NCLS];
    const Ranking rank = read_logits(s_base, zB);
    const u32 burst_now = *burst;       // as the PS has set it for the burst this frame belongs to
    bool id_ok = true;
    for (int n = 0; n < recent_n; ++n) if (head_id(recent[n]) == static_cast<int>(id)) id_ok = false;
    const int before_n = recent_n;      // the frames before this one, for evidence that is still on its way
    u32 before[NONREUSE];
    for (int n = 0; n < NONREUSE; ++n) before[n] = recent[n];
    recent[recent_pos] = head_word(id, epoch, 0);
    recent_pos = (recent_pos + 1) % NONREUSE;
    if (recent_n < NONREUSE) ++recent_n;

    const bool leaves = exits(rank);    // the base engine is sure of this frame: nothing is prepared for it
    Outcome o;
    o.c_commit = 0;
    o.adm_ok = o.replay_ok = o.range_ok = o.deadline_ok = o.checker_ok = true;

    cnt[CC_FRAMES] += 1;
    cnt[CC_ID_REUSE] += id_ok ? 0u : 1u;
    cnt[CC_EXIT] += leaves ? 1u : 0u;
    if (!leaves) {
        bool fault = !id_ok || *fault_in;                   // the frame ID is in use, or fault_in was seen high
        bool stalled = *deadline_expired;
        gate.open();
        if (!stalled) {
            checker.begin_frame(id, epoch, zB, rank, fault);
            gct.reset(id, epoch);
            Flags<N> fetched, sound;                        // payload row j of this frame has been read, and was right
            bool have = false, ended = false;               // the evidence is here; the end record is here
            int taken = 0;                                  // records of this frame taken so far
            int due = -1;                                   // a destination with a grant whose rows are not replayed yet
        serve:
            while (due >= 0 || !(have && (ended || taken >= MAX_RECORDS))) {
                fault = fault | *fault_in;
                if (*deadline_expired) { stalled = true; break; }     // past T_max nothing more is taken
                if (due >= 0) {
                    // 4. replay and shadow state: the payload rows of the entry, and no others, through the read port
                    const GctEntry g = gct.entry(due);
                    bool all = true;
                replay:
                    for (int m = 0; m < g.nmem; ++m) {
                        const int j = g.members[m];
                        const Flags<N>::Bit bit = Flags<N>::bit(j);
                        if (!fetched.has_bit(bit)) {
                            sound.put_bit(bit, read_payload_row(payload, id, epoch, j, rows));
                            fetched.put_bit(bit, true);
                            cnt[CC_ROWS] += 1;
                        }
                        all = all && sound.has_bit(bit);
                    }
                    gate.relate(due, g, rows, all);
                    due = -1;
                    continue;
                }
                if (!have && !evidence.held) evidence.take(s_evidence, scores);
                if (!have && evidence.held) {
                    // 2. canonical evidence: the right length, this frame and epoch, every word in the q10 format
                    const bool mine = evidence.whole() && head_is(evidence.head, id, epoch);
                    have = mine && evidence.ok;
                    // cut short, too long, not in the format, or of a frame nobody knows
                    const bool known = mine ? evidence.ok : evidence.whole() && has_left(before, before_n, evidence.head);
                    cnt[CC_DROPPED] += known ? 0u : 1u;
                    evidence.clear();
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
                const int reason = checker.judge(scores, id, epoch, w, record_digest(wbuf) == w.digest, g);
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
            gate.retire_base(fault, o);                 // DeadlineOK false: z_B retires, nothing more is computed
        } else {
            gate.settle(zB, checker.requested(), gct, dz, o);
            fault = fault | *fault_in;
            gate.retire(!*deadline_expired, fault, o);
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
    u32 flags = (o.c_commit ? OF_COMMIT : 0u) | (leaves ? OF_EXIT : 0u) | (o.adm_ok ? OF_ADM : 0u) | (o.replay_ok ? OF_REPLAY : 0u)
                | (o.range_ok ? OF_RANGE : 0u) | (o.deadline_ok ? OF_DEADLINE : 0u) | (o.checker_ok ? OF_CHECKER : 0u)
                | (id_ok ? OF_ID : 0u);
    out_count += 1;
    const bool close = out_count >= burst_now;
    if (close) out_count = 0;
    m_out.write(axis_make(head_word(id, epoch, 0), false));
    m_out.write(axis_make(flags, false));
visible:
    for (int c = 0; c < NCLS; ++c) {
        ACCORD_PIPELINE
        const i64 base = zB[c], correction = dz[c];
        const i64 z = visible(base, correction, o.c_commit);          // Eq. (2); c = 0 for a frame that exits
        m_out.write(axis_make(static_cast<u32>(static_cast<i32>(z)), close && c == NCLS - 1));
    }
counters_out:
    for (int n = CC_COUNT - 1; n >= 0; --n) {
        ACCORD_PIPELINE
        counters[n] = cnt[n];                           // the count of frames, element 0, last
    }
}

}  // namespace accord
