// Records exchanged between the untrusted sidecar, the checker and the gate (paper Table 2).
#pragma once
#include "accord_arith.h"
#include "accord_contract.h"
#include "accord_tables.h"

namespace accord {

constexpr int MAXMEM = 4;  // a hostile witness may name more members than R_max

// Two sizes of a pool. Up to sixteen candidates, as at the anchor, are looked at together: what is known of all their keys is one word,
// and the planes a claim declares are registers. The paper's builds go up to 96 tokens; there both lie in small memories and are
// worked on a word at a time. The results are the same, the hardware is not.
constexpr bool SMALL_POOL = NCAND <= 16;

// One bit for each of SIZE small numbers: destinations, payload rows or candidates.
template <int SIZE, bool ONE_WORD = (SIZE <= 32)> struct Flags;
template <int SIZE> struct Flags<SIZE, true> {
    typedef u32 Bit;
    u32 w = 0;
    static Bit bit(int i) { return static_cast<u32>(1) << i; }
    bool has(int i) const { return ((w >> i) & 1u) != 0; }
    bool has_bit(Bit b) const { return (w & b) != 0; }
    void put(int i, bool v) { w |= static_cast<u32>(v) << i; }
    void put_bit(Bit b, bool v) { w |= v ? b : 0u; }
};
template <int SIZE> struct Flags<SIZE, false> {
    static_assert(SIZE <= 128, "two words of 64 bits");
    typedef int Bit;
    u64 low = 0, high = 0;
    static Bit bit(int i) { return i; }
    bool has(int i) const { return (((i < 64 ? low : high) >> (i & 63)) & 1u) != 0; }
    bool has_bit(Bit b) const { return has(b); }
    void put(int i, bool v) {
        const u64 one = static_cast<u64>(v) << (i & 63);
        low |= i < 64 ? one : 0;
        high |= i < 64 ? 0 : one;
    }
    void put_bit(Bit b, bool v) { put(b, v); }
};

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

// The residual planes of every candidate key that a claim declares (bit DB-1 is the MSB plane). In a record they are bytes, four to a
// word.
template <int POOL, bool AT_ONCE> struct PlanesOf;
template <int POOL> struct PlanesOf<POOL, true> {              // a register for each
    int mask[POOL];
    int of(int j) const { return mask[j]; }
    void set(int j, int v) { mask[j] = v; }
    void from_words(const u32 words[]) {
        ACCORD_LANES
        for (int j = 0; j < POOL; ++j) {
            ACCORD_UNROLL
            mask[j] = static_cast<int>((words[j / 4] >> (8 * (j % 4))) & 0xFFu);
        }
    }
    void to_words(u32 words[]) const {
        u64 planes[2] = {0, 0};
        ACCORD_LANES
        for (int j = 0; j < POOL; ++j) {
            ACCORD_UNROLL
            planes[j / 8] |= static_cast<u64>(static_cast<u32>(mask[j]) & 0xFFu) << (8 * (j % 8));
        }
        ACCORD_LANES
        for (int n = 0; n < (POOL + 3) / 4; ++n) {
            ACCORD_UNROLL
            words[n] = half(planes[n / 2], n % 2);
        }
    }
};
template <int POOL> struct PlanesOf<POOL, false> {             // a memory of the record's words
    static constexpr int WORDS = (POOL + 3) / 4;
    static constexpr u32 LAST = 0xFFFFFFFFu >> (8 * (4 * WORDS - POOL));        // the bytes of the last word that stand for a candidate
    u32 w[WORDS];
    int of(int j) const { return static_cast<int>((w[j / 4] >> (8 * (j % 4))) & 0xFFu); }
    void set(int j, int v) {
        const int at = 8 * (j % 4);
        w[j / 4] = (w[j / 4] & ~(0xFFu << at)) | ((static_cast<u32>(v) & 0xFFu) << at);
    }
    void from_words(const u32 words[]) {
    words_in:
        for (int n = 0; n < WORDS; ++n) {
            ACCORD_PIPELINE
            w[n] = words[n] & (n == WORDS - 1 ? LAST : 0xFFFFFFFFu);
        }
    }
    void to_words(u32 words[]) const {
    words_out:
        for (int n = 0; n < WORDS; ++n) {
            ACCORD_PIPELINE
            words[n] = w[n];
        }
    }
};
typedef PlanesOf<NCAND, SMALL_POOL> Planes;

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
    Planes cmask;          // revealed residual planes of every candidate key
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
