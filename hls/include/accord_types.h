// Records exchanged between the untrusted sidecar, the checker and the gate (paper Table 2).
#pragma once
#include "accord_arith.h"
#include "accord_contract.h"
#include "accord_tables.h"

namespace accord {

constexpr int MAXMEM = 4;  // a hostile witness may name more members than R_max

// true iff v is a value of the signed format of the given width
inline bool in_format(i64 v, int bits) {
    const i64 lim = static_cast<i64>(1) << (bits - 1);
    return v >= -lim && v < lim;
}

// The q10 score words of a frame, four coordinates in the 16-bit fields of a word: two words of the evidence stream, and what
// the certifier and the checker read in a cycle. One memory with two ports: w[QUERY] and w[KEY].
constexpr int SCORE_WORDS = DS / LANES;
static_assert(DS % LANES == 0, "score words come in whole groups of four");
enum ScorePart : int { QUERY = 0, KEY = 1 };
struct Scores {
    u64 w[2][N][SCORE_WORDS];
};
inline i64 coordinate(u64 w, int l) { return static_cast<std::int16_t>((w >> (16 * l)) & 0xFFFFu); }
inline i64 score(const Scores& s, int part, int i, int c) { return coordinate(s.w[part][i][c / LANES], c % LANES); }
inline void set_score(Scores& s, int part, int i, int c, i64 v) {
    u64& w = s.w[part][i][c / LANES];
    const int at = 16 * (c % LANES);
    w = (w & ~(static_cast<u64>(0xFFFF) << at)) | ((static_cast<u64>(v) & 0xFFFFu) << at);
}

// Canonical evidence of one frame (assumption A5): the q10 score words and the q8 payloads with their replay
// tags (paper Fig. 1, replay: "current payload; epoch, IDs, CRC"). Payloads are kept as they travel, a signed byte each.
struct Evidence {
    Scores s;
    i64 frame;
    i64 epoch;
    u64 P[N][ROW_WORDS];
    i32 row_epoch[N];
    i32 row_id[N];
    i32 row_crc[N];
    i32 row_frame[N];      // frame ID stored with each payload row
};
inline i64 payload(const Evidence& ev, int j, int c) { return static_cast<std::int8_t>((ev.P[j][c / 8] >> (8 * (c % 8))) & 0xFFu); }
inline void set_payload(Evidence& ev, int j, int c, i64 v) {
    u64& w = ev.P[j][c / 8];
    const int at = 8 * (c % 8);
    w = (w & ~(static_cast<u64>(0xFF) << at)) | ((static_cast<u64>(v) & 0xFFu) << at);
}

// A claim, not a permission (Table 2, left column).
struct Witness {
    i64 frame;
    i64 epoch;
    int dest;
    int r_req;
    int r_claim;
    int nmem;
    int members[MAXMEM];   // candidate slots of the destination's pool
    int qmask;             // revealed residual planes of q_i (bit DB-1 is the MSB plane)
    int cmask[NCAND];      // revealed residual planes of every candidate key
    bool tie_claim;
    bool rescue;
    u16 digest;
};

// Reasons of a checker verdict; the numbering is shared with the golden vectors.
enum Reason : int {
    R_ACCEPTED = 0, R_REFUSED = 1, R_FRAME = 2, R_EPOCH = 3, R_DEST = 4, R_DIGEST = 5, R_REQUEST = 6,
    R_RESCUE_FLAG = 7, R_CARDINALITY = 8, R_MASKS = 9, R_CLOSURE = 10, R_TIE_FLAG = 11,
    R_RESCUE_PREDICATE = 12
};

// A grant exists only if the checker minted it. members are source token ids.
struct Grant {
    i64 frame;
    i64 epoch;
    int dest;
    int r_commit;
    int nmem;
    int members[RMAX];
    bool rescue;
    u64 tag;  // models the checker-only wire to the GCT allocate port (assumption A2)
};

struct Verdict {
    bool ok;
    int reason;
    bool has_grant;
    Grant grant;
};

}  // namespace accord
