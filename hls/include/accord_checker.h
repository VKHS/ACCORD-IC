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
    void begin_frame(i64 frame, i64 epoch, const i64 zB[NCLS], bool fault);
    Verdict check(const Evidence& ev, const Witness& w);
    bool fault() const { return fault_; }

private:
    Verdict reject(int reason) const;
    Verdict check_once(const Evidence& ev, const Witness& w);

    i64 frame_ = 0, epoch_ = 0;
    int R_[N] = {0};
    RescueBudget budget_;
    bool fault_ = false;
    bool decided_[N] = {false};
};

}  // namespace accord
