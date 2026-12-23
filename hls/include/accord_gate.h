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
#include "accord_trunk.h"
#include "accord_types.h"

namespace accord {

static_assert(N <= Q_GCT, "the grants of one frame fit the Graph Commit Table");

class GCT {
public:
    GCT() : frame_(0), epoch_(0) {}
    GCT(i64 frame, i64 epoch) : frame_(frame), epoch_(epoch) {}
    void reset(i64 frame, i64 epoch) {
        frame_ = frame;
        epoch_ = epoch;
        for (int i = 0; i < N; ++i) used_[i] = false;
    }
    // true iff the grant is for this frame and epoch, its destination is unused and its tag verifies
    bool allocate(const Grant& g);
    bool has(int d) const { return used_[d]; }
    const Grant& entry(int d) const { return entries_[d]; }
    i64 epoch() const { return epoch_; }
    i64 frame() const { return frame_; }

private:
    i64 frame_, epoch_;
    bool used_[N] = {false};
    Grant entries_[N];
};

struct Outcome {
    i64 z[NCLS];
    int c_commit;
    int Rhat[N];
    i64 dz[NCLS];
    bool adm_ok, replay_ok, range_ok, deadline_ok, checker_ok;
};

class Gate {
public:
    // Adm_C(R, Rhat): every Rhat_i is 0 or R_i, or 1 after a rescue (R_i = 2) whose omission predicate
    // closes for all rescued destinations of the frame.
    static bool adm_c(const i64 zB[NCLS], const int R[N], const GCT& gct, int Rhat[N]);
    // 0: of this frame and epoch, owned by j and CRC-valid; otherwise 1 epoch, 2 owner, 3 crc, 4 frame
    static int row_fault(const Evidence& ev, int j, i64 epoch, i64 frame);
    // Retires the frame once; calling it a second time is a programming error.
    void commit(const i64 zB[NCLS], const int R[N], const GCT& gct, const Evidence& ev, i64 cycles,
                bool checker_fault, Outcome& out);
    // Retires z_B for a frame whose deadline has passed, without computing anything more: DeadlineOK is
    // false, c = 0, and the obligations that were not evaluated are reported as met.
    void retire_base(const i64 zB[NCLS], bool checker_fault, Outcome& out);

    void reset() { retired_ = false; }

private:
    bool retired_ = false;
};

}  // namespace accord
