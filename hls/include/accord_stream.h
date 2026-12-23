// Stream formats of the two IPs and the layout of the payload buffer (paper Fig. 1 and Table 4).
//
//   base      z_B of a frame from the Base FIFO to the checker IP: header, then NCLS logit words
//   frame     what the producer IP works on: a copy of the base packet, then the lattice H of the frame from
//             the tokenizer, N x D entries, four per word. The copy comes on the producer's own stream, so
//             no element of the base path waits for the producer
//   evidence  the score words of the canonical evidence of a frame (assumption A5) from the trunk to the
//             checker IP: header; the q10 words of q and k, two per word
//   witness   one record per requested destination from CA-ARCS to the checker, then an end record;
//             every record is a packet of its own and carries the frame ID and the epoch, so the checker
//             can drop records of a frame it has already retired
//   output    the visible logits of a frame, written once by Commit: header, flag word, NCLS words
//
//   payload buffer   a memory of the speculative layer with NONREUSE frame slots. The trunk writes the N
//             q8 payload rows of a frame, each with its replay tags (frame ID, epoch, owner, CRC), into
//             the slot of the frame; the checker IP reads a row through the read port only for a granted
//             entry. No stream carries payload, so payload that was not granted never leaves the
//             speculative layer
//
// Evidence packets and witness records end with TLAST; the checker takes them by frame ID and epoch. Base
// and frame packets have a fixed length and are counted, so a DMA burst may carry many of them. Frame IDs
// have ID_BITS bits (12 in the paper) and are not reused within NONREUSE frames (4 in the paper); the
// header also carries the 16-bit replay epoch.
#pragma once
#include "accord_hls.h"
#include "accord_types.h"
#include "accord_witness.h"

#if defined(__BAMBU__)
#include <ap_int.h>
#include <hls_stream.h>
#elif defined(__SYNTHESIS__) || defined(ACCORD_VITIS_HEADERS)
#include <ap_axi_sdata.h>
#include <hls_stream.h>
#else
#include "hls_stream.h"      // hls/sim/hls_stream.h: the same calls for C simulation without Vitis
#endif

namespace accord {

#if defined(__BAMBU__)
typedef ap_uint<33> axis_t;          // TLAST above the 32 data bits; the RTL wrapper splits them
inline u32 axis_word(const axis_t& x) { return static_cast<u32>(x.to_uint64()); }
inline bool axis_last(const axis_t& x) { return (x.to_uint64() >> 32) != 0; }
inline axis_t axis_make(u32 data, bool last) { return axis_t(static_cast<u64>(data) | (static_cast<u64>(last ? 1 : 0) << 32)); }
#elif defined(__SYNTHESIS__) || defined(ACCORD_VITIS_HEADERS)
typedef ap_axiu<32, 0, 0, 0> axis_t;
inline u32 axis_word(const axis_t& x) { return x.data.to_uint(); }
inline bool axis_last(const axis_t& x) { return x.last != 0; }
inline axis_t axis_make(u32 data, bool last) {
    axis_t x;
    x.data = data; x.keep = 0xF; x.strb = 0xF; x.last = last ? 1 : 0;
    return x;
}
#else
struct axis_t {
    u32 data;
    bool last;
};
inline u32 axis_word(const axis_t& x) { return x.data; }
inline bool axis_last(const axis_t& x) { return x.last; }
inline axis_t axis_make(u32 data, bool last) {
    axis_t x;
    x.data = data; x.last = last;
    return x;
}
#endif
typedef hls::stream<axis_t> axis_stream;

static_assert(D % 4 == 0 && DC % 4 == 0 && DS % 2 == 0, "lattice, payload and word packing need these multiples");
static_assert(LANES == 4 && H_BITS == 8 && PAY_BITS == 8 && BR <= 16, "lattice entries and payloads travel as bytes, score words in 16-bit fields");
// queue envelope of Fig. 1: the records of one frame fit the witness queue
static_assert(N + 1 <= Q_WITNESS, "one witness record per destination and the end record fit the witness queue");
static_assert(ID_BITS + 16 <= 28 && N <= 256 && NCAND <= 255 && DB <= 5, "header and witness field widths");
static_assert((1 << ID_BITS) % NONREUSE == 0, "the slot of a frame follows its ID across the wrap of the ID counter");

constexpr int ID_MASK = (1 << ID_BITS) - 1;
constexpr int BASE_WORDS = 1 + NCLS;
constexpr int LATTICE_WORDS = N * D / 4;
constexpr int FRAME_WORDS = BASE_WORDS + LATTICE_WORDS;  // the producer's packet: base copy, then the lattice
constexpr int EVID_WORDS = 1 + N * DS;                 // header; DS/2 words of q and DS/2 words of k per token
constexpr int PROW_WORDS = DC / 4 + 2;                 // payload bytes; CRC and owner; row epoch and frame ID
constexpr int SLOT_WORDS = N * PROW_WORDS;             // the payload rows of one frame
constexpr int PAYLOAD_WORDS = NONREUSE * SLOT_WORDS;   // the payload buffer: one slot per frame of the window
constexpr int WIT_WORDS = 4 + (NCAND + 3) / 4;
constexpr int OUT_WORDS = 2 + NCLS;
constexpr int MAX_RECORDS = 4 * N;                     // witness records the checker takes for one frame

enum WitKind : int { WK_WITNESS = 0, WK_END = 1 };
// flag word of the output packet
enum OutFlag : u32 {
    OF_COMMIT = 1u << 0, OF_EXIT = 1u << 1, OF_ADM = 1u << 2, OF_REPLAY = 1u << 3, OF_RANGE = 1u << 4,
    OF_DEADLINE = 1u << 5, OF_CHECKER = 1u << 6, OF_ID = 1u << 7
};

inline u32 head_word(i64 id, i64 epoch, int kind) {
    return (static_cast<u32>(id) & ID_MASK) | ((static_cast<u32>(epoch) & 0xFFFFu) << ID_BITS) | (static_cast<u32>(kind) << 28);
}
inline int head_id(u32 w) { return static_cast<int>(w & ID_MASK); }
inline int head_epoch(u32 w) { return static_cast<int>((w >> ID_BITS) & 0xFFFFu); }
inline int head_kind(u32 w) { return static_cast<int>(w >> 28); }
// true iff the header names this frame: same frame ID and same epoch
inline bool head_is(u32 w, i64 id, i64 epoch) { return ((w ^ head_word(id, epoch, 0)) & 0x0FFFFFFFu) == 0; }
inline i32 sext(u32 v, int bits) { return static_cast<i32>(v << (32 - bits)) >> (32 - bits); }

// ---------------------------------------------------------------------------------------- base
inline void write_base(axis_stream& s, i64 id, i64 epoch, const i64 zB[NCLS], bool last = true) {
    s.write(axis_make(head_word(id, epoch, 0), false));
    for (int c = 0; c < NCLS; ++c) s.write(axis_make(static_cast<u32>(static_cast<i32>(zB[c])), last && c == NCLS - 1));
}
inline void read_base(axis_stream& s, i64& id, i64& epoch, i64 zB[NCLS]) {
    const u32 h = axis_word(s.read());
    id = head_id(h);
    epoch = head_epoch(h);
    for (int c = 0; c < NCLS; ++c) zB[c] = static_cast<i32>(axis_word(s.read()));
}

// ---------------------------------------------------------------------------------------- lattice
inline void write_lattice(axis_stream& s, const u64 H[N][LAT_WORDS]) {
    for (int i = 0; i < N; ++i)
        for (int d = 0; d < 2 * LAT_WORDS; ++d) s.write(axis_make(half(H[i][d / 2], d % 2), i == N - 1 && d == 2 * LAT_WORDS - 1));
}
inline void read_lattice(axis_stream& s, u64 H[N][LAT_WORDS]) {
    int i = 0, d = 0;
    u32 first = 0;
words:
    for (int n = 0; n < LATTICE_WORDS; ++n) {
        ACCORD_PIPELINE
        const u32 w = axis_word(s.read());
        const bool second = n % 2 == 1;
        H[i][d] = second ? (static_cast<u64>(w) << 32) | first : static_cast<u64>(w);      // the second store completes the word
        first = w;
        const bool row = second && d == LAT_WORDS - 1;
        d = row ? 0 : (second ? d + 1 : d);
        i = row ? i + 1 : i;
    }
}

// ---------------------------------------------------------------------------------------- frame packet
// The producer's packet: the base packet without its TLAST, then the lattice.
inline void write_frame(axis_stream& s, i64 id, i64 epoch, const i64 zB[NCLS], const u64 H[N][LAT_WORDS]) {
    write_base(s, id, epoch, zB, false);
    write_lattice(s, H);
}

// ---------------------------------------------------------------------------------------- payload buffer
// Frames with consecutive IDs lie in different slots as long as fewer than NONREUSE of them are in flight
// (the frame window of the producer IP). First word of row j of the frame with this ID:
inline int payload_at(i64 id, int j) {
    return static_cast<int>((static_cast<u32>(id) & ID_MASK) % NONREUSE) * SLOT_WORDS + j * PROW_WORDS;
}
// One row: the DC payload bytes; CRC-16 and owner; row epoch and frame ID (the replay tags).
inline void pack_payload_row(const Evidence& ev, int j, u32 out[PROW_WORDS]) {
    for (int n = 0; n < DC / LANES; ++n) {
        ACCORD_PIPELINE
        out[n] = ev.P[j][n];
    }
    out[DC / 4] = (static_cast<u32>(ev.row_crc[j]) & 0xFFFFu) | ((static_cast<u32>(ev.row_id[j]) & 0xFFFu) << 16);
    out[DC / 4 + 1] = (static_cast<u32>(ev.row_epoch[j]) & 0xFFFFu) | ((static_cast<u32>(ev.row_frame[j]) & 0xFFFu) << 16);
}
inline void unpack_payload_row(const u32 in[PROW_WORDS], Evidence& ev, int j) {
    for (int n = 0; n < DC / LANES; ++n) {
        ACCORD_PIPELINE
        ev.P[j][n] = in[n];
    }
    ev.row_crc[j] = static_cast<i32>(in[DC / 4] & 0xFFFFu);
    ev.row_id[j] = static_cast<i32>((in[DC / 4] >> 16) & 0xFFFu);
    ev.row_epoch[j] = static_cast<i32>(in[DC / 4 + 1] & 0xFFFFu);
    ev.row_frame[j] = static_cast<i32>((in[DC / 4 + 1] >> 16) & 0xFFFu);
}

// The rows of a frame into its slot of the payload buffer (the write port).
inline void write_payload(u32 payload[PAYLOAD_WORDS], const Evidence& ev, i64 id) {
    for (int j = 0; j < N; ++j) {
        u32 row[PROW_WORDS];
        pack_payload_row(ev, j, row);
        const int at = payload_at(id, j);
    words:
        for (int w = 0; w < PROW_WORDS; ++w) {
            ACCORD_PIPELINE
            payload[at + w] = row[w];
        }
    }
}
// Row j of the frame with this ID out of the payload buffer (the guarded read port).
inline void read_payload_row(const u32 payload[PAYLOAD_WORDS], i64 id, int j, Evidence& ev) {
    u32 row[PROW_WORDS];
    const int at = payload_at(id, j);
words:
    for (int w = 0; w < PROW_WORDS; ++w) {
        ACCORD_PIPELINE
        row[w] = payload[at + w];
    }
    unpack_payload_row(row, ev, j);
}

// ---------------------------------------------------------------------------------------- evidence packet
// Header, then token by token the words of q and the words of k.
inline void write_evidence(axis_stream& s, i64 id, i64 epoch, const Scores& sc) {
    s.write(axis_make(head_word(id, epoch, 0), false));
    int i = 0, part = QUERY, w = 0;
words:
    for (int n = 0; n < N * DS; ++n) {
        ACCORD_PIPELINE
        const u64 x = sc.w[part][i][w / 2];
        s.write(axis_make(half(x, w % 2), n == N * DS - 1));
        const bool last = w == DS / 2 - 1;
        w = last ? 0 : w + 1;
        i += (last && part == KEY) ? 1 : 0;
        part = last ? 1 - part : part;
    }
}
// The score words of an evidence packet. Returns false when a field holds a value outside the q10 format:
// such a packet is not canonical evidence, and the words stored from it are not to be used.
inline bool unpack_evidence(const u32 in[EVID_WORDS], Evidence& ev) {
    ev.frame = head_id(in[0]);
    ev.epoch = head_epoch(in[0]);
    bool ok = true;
tokens:
    for (int i = 0; i < N; ++i) {
    pairs:
        for (int c = 0; c < DS; c += 2) {                   // a word of q and a word of k per cycle
            ACCORD_PIPELINE
            const u32 wq = in[1 + i * DS + c / 2], wk = in[1 + i * DS + DS / 2 + c / 2];
            const i32 q0 = sext(wq & 0xFFFFu, 16), q1 = sext(wq >> 16, 16);
            const i32 k0 = sext(wk & 0xFFFFu, 16), k1 = sext(wk >> 16, 16);
            if (!(in_format(q0, BR) && in_format(q1, BR) && in_format(k0, BR) && in_format(k1, BR))) ok = false;
            ev.q[i][c] = q0; ev.q[i][c + 1] = q1;
            ev.k[i][c] = k0; ev.k[i][c + 1] = k1;
        }
    }
    return ok;
}

// ---------------------------------------------------------------------------------------- witness records
inline void pack_witness(const Witness& w, u32 out[WIT_WORDS]) {
    for (int n = 0; n < WIT_WORDS; ++n) out[n] = 0;
    out[0] = head_word(w.frame, w.epoch, WK_WITNESS);
    out[1] = (static_cast<u32>(w.dest) & 0xFFu) | ((static_cast<u32>(w.r_req) & 3u) << 8) | ((static_cast<u32>(w.r_claim) & 3u) << 10)
             | ((static_cast<u32>(w.nmem) & 7u) << 12) | (w.tie_claim ? 1u << 15 : 0u) | (w.rescue ? 1u << 16 : 0u);
    out[2] = static_cast<u32>(w.digest) | ((static_cast<u32>(w.qmask) & 0xFFu) << 16);
    for (int m = 0; m < MAXMEM; ++m) out[3] |= (static_cast<u32>(w.members[m]) & 0xFFu) << (8 * m);
    for (int j = 0; j < NCAND; ++j) out[4 + j / 4] |= (static_cast<u32>(w.cmask[j]) & 0xFFu) << (8 * (j % 4));
}
inline void unpack_witness(const u32 in[WIT_WORDS], Witness& w) {
    w.frame = head_id(in[0]);
    w.epoch = head_epoch(in[0]);
    w.dest = static_cast<int>(in[1] & 0xFFu);
    w.r_req = static_cast<int>((in[1] >> 8) & 3u);
    w.r_claim = static_cast<int>((in[1] >> 10) & 3u);
    w.nmem = static_cast<int>((in[1] >> 12) & 7u);
    w.tie_claim = ((in[1] >> 15) & 1u) != 0;
    w.rescue = ((in[1] >> 16) & 1u) != 0;
    w.digest = static_cast<u16>(in[2] & 0xFFFFu);
    w.qmask = static_cast<int>((in[2] >> 16) & 0xFFu);
    for (int m = 0; m < MAXMEM; ++m) w.members[m] = static_cast<int>((in[3] >> (8 * m)) & 0xFFu);
    for (int j = 0; j < NCAND; ++j) w.cmask[j] = static_cast<int>((in[4 + j / 4] >> (8 * (j % 4))) & 0xFFu);
}
inline void write_record(axis_stream& s, const u32 words[WIT_WORDS]) {
    for (int n = 0; n < WIT_WORDS; ++n) s.write(axis_make(words[n], n == WIT_WORDS - 1));
}
inline void write_end_record(axis_stream& s, i64 id, i64 epoch) {
    u32 words[WIT_WORDS] = {0};
    words[0] = head_word(id, epoch, WK_END);
    write_record(s, words);
}

}  // namespace accord
