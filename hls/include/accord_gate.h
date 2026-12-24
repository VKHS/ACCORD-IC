// Trusted gate: Graph Commit Table, replay, shadow state and the single atomic Commit
// (paper Sec. 3, Eq. 2, and Sec. 6; accord/gate.py). Nothing here trusts the sidecar.
//
//   GCT     allocates an entry only for a grant whose tag the checker verifies for this frame/epoch;
//   replay  reads payload rows only for GCT entries and requires the current frame ID and epoch, the
//           owning source id and a valid CRC for each row (ReplayOK);
//   shadow  holds the messages and the correction and has no path to the visible logits;
//   Commit  is the one place the visible vector is written: z_B + dz_G iff
//           Adm_C and ReplayOK and RangeOK and DeadlineOK and no checker fault (Eq. 2),
//           otherwise z_B. A frame retires exactly once.
#pragma once
#include "accord_graph.h"
#include "accord_rescue.h"
#include "accord_token.h"
#include "accord_types.h"

namespace accord {

static_assert(N <= Q_GCT && N <= 32, "the grants of one frame fit the Graph Commit Table; one bit per destination");

// What the table keeps of a grant. Frame and epoch are those of the table, the destination is the index.
struct GctEntry {
    int r_commit;
    int nmem;
    int members[RMAX];
    bool rescue;
};

class GCT {
public:
    GCT() = default;
    GCT(i64 frame, i64 epoch) : frame_(frame), epoch_(epoch) {}
    void reset(i64 frame, i64 epoch) {
        frame_ = frame;
        epoch_ = epoch;
        used_ = 0;
    }
    // true iff the grant is for this frame and epoch, its destination is unused and its tag verifies
    bool allocate(const Grant& g);
    bool has(int d) const { return ((used_ >> d) & 1u) != 0; }
    GctEntry entry(int d) const {
        const u32 w = words_[d];
        GctEntry e;
        e.r_commit = static_cast<int>(w & 3u); e.nmem = static_cast<int>((w >> 2) & 3u); e.rescue = ((w >> 4) & 1u) != 0;
        e.members[0] = static_cast<int>((w >> 8) & 0xFFu); e.members[1] = static_cast<int>((w >> 16) & 0xFFu);
        return e;
    }
    i64 epoch() const { return epoch_; }
    i64 frame() const { return frame_; }

private:
    i64 frame_ = 0, epoch_ = 0;
    u32 used_ = 0;                       // bit d: destination d has an entry
    u32 words_[N] = {0};                 // an entry is one word
};

// What the gate has decided about a frame.
struct Outcome {
    int c_commit;
    int Rmax;                            // the largest committed degree of the frame
    bool adm_ok, replay_ok, range_ok, deadline_ok, checker_ok;
};
// ... with the values that go with it, as commit() below gives them
struct Retired : Outcome {
    i64 z[NCLS];
    i64 dz[NCLS];
    int Rhat[N];
};

// Eq. (2) for one class. Every visible logit of a frame that did relation work is formed here and nowhere else.
inline i64 visible(i64 zB, i64 dz, int c_commit) { return zB + (c_commit != 0 ? dz : static_cast<i64>(0)); }

// The gate takes a frame in four steps, so that the checker IP can look at the deadline timer between them and
// once more for the Commit itself:
//
//   open     shadow state is empty and nothing has retired
//   relate   one destination with a grant: ReplayOK over its rows, its message into shadow state
//   settle   every destination is done: Adm_C, the correction and its range
//   retire   the one Commit
class Gate {
public:
    // Adm_C(R, Rhat): every Rhat_i is 0 or R_i, or 1 after a rescue (R_i = 2) whose omission predicate
    // closes for all rescued destinations of the frame. most: the largest Rhat_i.
    static bool adm_c(const i64 zB[NCLS], const int R[N], const GCT& gct, int Rhat[N], int& most);
    // 0: of this frame and epoch, owned by j and CRC-valid; otherwise 1 epoch, 2 owner, 3 crc, 4 frame
    static int row_fault(const Evidence& ev, int j, i64 epoch, i64 frame);
    void open() { retired_ = false; replay_ok_ = true; shadow_.clear(); }
    // sound: every row the entry names carries this frame's ID and epoch, the right owner and a valid CRC. The message is
    // formed from these rows and from nothing else
    template <int WORDS> void relate(int d, const GctEntry& g, const u64 rows[N][WORDS], bool sound) {
        if (g.nmem < 1) return;
        replay_ok_ = replay_ok_ && sound;
        u64 message[PAIRS];
        destination_message(d, g.members, g.nmem, rows, message);
        shadow_.add(message);
    }
    void settle(const i64 zB[NCLS], const int R[N], const GCT& gct, i64 dz[NCLS], Outcome& out);
    // The commit bit c of Eq. (2). Retires the frame once: a second call has no effect.
    void retire(bool deadline_ok, bool checker_fault, Outcome& out);
    // Retires z_B for a frame whose deadline has passed, without computing anything more: DeadlineOK is
    // false, c = 0, and the obligations that were not evaluated are reported as met.
    void retire_base(bool checker_fault, Outcome& out);
    // The steps in one call, with the functional cycle count in place of the timer (DeadlineOK: at most T_max).
    void commit(const i64 zB[NCLS], const int R[N], const GCT& gct, const Evidence& ev, i64 cycles,
                bool checker_fault, Retired& out);

private:
    bool retired_ = false;
    bool replay_ok_ = true;
    Shadow shadow_ = {};
    int Rhat_[N] = {0};
    int Rmax_ = 0;
};

}  // namespace accord
