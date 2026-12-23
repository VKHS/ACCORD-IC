// Records exchanged between the untrusted sidecar, the checker and the gate (paper Table 2).
#pragma once
#include "accord_arith.h"
#include "accord_contract.h"
#include "accord_tables.h"

namespace accord {

constexpr int MAXMEM = 4;  // a hostile witness may name more members than R_max

// Stored values in the role formats of the paper (Sec. 3).
typedef ACCORD_INT(BR) word_t;             // q10 score words q, k
// q8 payloads and lattice entries are kept as they travel: four signed bytes per word (accord_tables.h: lane)
typedef ACCORD_INT(SHADOW_BITS) shadow_t;  // q24 shadow state

// true iff v is a value of the signed format of the given width
inline bool in_format(i64 v, int bits) {
    const i64 lim = static_cast<i64>(1) << (bits - 1);
    return v >= -lim && v < lim;
}

// Canonical evidence of one frame (assumption A5): q10 words and q8 payloads with their replay
// tags (paper Fig. 1, replay: "current payload; epoch, IDs, CRC").
struct Evidence {
    word_t q[N][DS];
    word_t k[N][DS];
    u32 P[N][DC / LANES];
    i64 frame;
    i64 epoch;
    i32 row_epoch[N];
    i32 row_id[N];
    i32 row_crc[N];
    i32 row_frame[N];      // frame ID stored with each payload row
};
// The score words of a frame once more, four coordinates in the 16-bit fields of a 64-bit word: two words of the
// evidence stream, and what the certifier reads in a cycle. One memory with two ports: w[QUERY] and w[KEY].
constexpr int SCORE_WORDS = DS / LANES;
static_assert(DS % LANES == 0, "score words come in whole groups of four");
enum ScorePart : int { QUERY = 0, KEY = 1 };
struct Scores {
    u64 w[2][N][SCORE_WORDS];
};
inline u32 field16(const word_t& v) { return static_cast<u32>(static_cast<i32>(v)) & 0xFFFFu; }
inline i64 coordinate(u64 w, int l) { return static_cast<std::int16_t>((w >> (16 * l)) & 0xFFFFu); }

inline i64 payload(const Evidence& ev, int j, int c) { return lane(ev.P[j][c / LANES], c % LANES); }
inline void set_payload(Evidence& ev, int j, int c, i64 v) { set_lane(ev.P[j][c / LANES], c % LANES, v); }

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
