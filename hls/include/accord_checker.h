// Independent checker: the sole source of grants (paper Sec. 6, Table 2; accord/checker.py).
//
// The checker is a separate implementation from the sidecar. It includes none of accord_certify.h,
// reads the contract and the canonical evidence, uses only the plane bits a witness declares
// as disclosed, and recomputes the request, cardinality, mask coverage, the bounds of Eq. (5) for
// the full pool, closure (Eq. 6) with the tie order, the tie and rescue flags and the omission
// predicate (13). Its translation unit (src/accord_checker.cpp) is the only place that can form a
// grant tag; the gate asks it to verify tags and never sees the key. In hardware this is the
// wiring of assumption A2 (the checker is the only block connected to the GCT allocate port); the
// tag models it so that the C simulation can try to forge a grant.
#pragma once
#include "accord_rescue.h"
#include "accord_token.h"
#include "accord_types.h"

namespace accord {

class Checker {
public:
    void begin_frame(i64 frame, i64 epoch, const i64 zB[NCLS], const Ranking& rank, bool fault);
    void begin_frame(i64 frame, i64 epoch, const i64 zB[NCLS], bool fault) { begin_frame(frame, epoch, zB, ranked(zB), fault); }
    // The verdict on one record: its reason, and the grant if the reason is R_ACCEPTED (g is not touched otherwise). s are the
    // canonical score words with the frame ID and the epoch they came under; sealed: the digest of the record is the one of
    // its words.
    int judge(const Scores& s, i64 frame, i64 epoch, const Witness& w, bool sealed, Grant& g);
    // the same with the verdict as one record, for the testbenches
    Verdict check(const Evidence& ev, const Witness& w);
    bool fault() const { return fault_; }
    // the requested degrees R of the frame, as this checker derived them from the base logits; Adm_C compares with them
    const int* requested() const { return R_; }

private:
    int judge_once(const Scores& s, const Witness& w, bool sealed, Grant& g);

    i64 frame_ = 0, epoch_ = 0;
    int R_[N] = {0};
    RescueBudget budget_ = {};
    bool fault_ = false;
    u32 decided_ = 0;                     // bit d: a verdict on destination d has been given
};

}  // namespace accord
