"""Stream formats of the two IPs and the layout of the payload buffer (hls/include/accord_stream.h, word
for word).

    base      z_B of a frame from the Base FIFO to the checker IP: header, then one word per class
    frame     the producer's packet, in the order in which the base engine finishes it: header, the lattice H, four
              entries per word, then a copy of the logits. The tap in front of the producer IP
              (hw/rtl/accord_frame_tap.v) puts the number of the frame behind the header
    evidence  the score words of the canonical evidence of a frame from the trunk to the checker IP: header;
              q and k as q10 words, two per word
    witness   one record per requested destination, then an end record; every record is its own packet
    output    the visible logits of a frame: header, flag word, one word per class

    payload buffer   a memory of the speculative layer with NONREUSE frame slots. The trunk writes the q8
              payload rows of a frame, each with its replay tags (frame ID, epoch, owner, CRC), into the
              frame's slot; the checker IP reads a row only for a granted entry

Words are 32 bits. The header holds the frame ID (ID_BITS bits, 12 in the paper), the 16-bit epoch and a
4-bit record kind. Packets are lists of Python ints; the last word of an evidence packet, a witness record
or an output burst carries TLAST on the wire. tests/test_stream.py compiles hls/tb/stream_dump.cpp and
requires these functions to produce the words the C++ top levels produce.
"""
from __future__ import annotations

import numpy as np

from .config import Anchor
from .evidence import Evidence
from .witness import MAXMEM, Witness, record_digest, witness_words

WK_WITNESS, WK_END = 0, 1
OF_COMMIT, OF_EXIT, OF_ADM, OF_REPLAY, OF_RANGE, OF_DEADLINE, OF_CHECKER, OF_ID = (1 << b for b in range(8))
FLAG_NAMES = ("commit", "exit", "adm_ok", "replay_ok", "range_ok", "deadline_ok", "checker_ok", "id_ok")

# counter indices of the two IPs (hls/include/accord_top.h)
PC = dict(frames=0, exit=1, req_r1=2, req_r2=3, refused=4, rescue=5, W=6, WQ=7, skipped=8, stop0=9)
PC_COUNT = PC["stop0"] + 9
CC = dict(frames=0, exit=1, commit=2, fail_adm=3, fail_replay=4, fail_range=5, fail_deadline=6, fail_fault=7,
          id_reuse=8, grants=9, rescues=10, dropped=11, rows=12, rframe0=13, rframe1=14, rframe2=15, reason0=16)
CC_COUNT = CC["reason0"] + 13
REASONS = ("ok", "refused", "frame", "epoch", "dest", "digest", "request", "rescue_flag", "cardinality",
           "masks", "closure", "tie_flag", "rescue_predicate")


def sizes(a: Anchor, ncls: int) -> dict:
    """Packet and memory sizes in words."""
    if a.D % 4 or a.DC % 4 or a.DS % 2:
        raise ValueError("lattice, payload and word packing need D and d_c multiples of 4 and an even d_s")
    if a.H_BITS != 8 or a.PAY_BITS != 8 or a.BR > 16:
        raise ValueError("lattice entries and payloads travel as bytes, score words in 16-bit fields")
    if (1 << a.ID_BITS) % a.NONREUSE:
        raise ValueError("the slot of a frame follows its ID only if the ID range is a multiple of the non-reuse window")
    row = a.DC // 4 + 2
    return dict(base=1 + ncls, lattice=a.N * a.D // 4, frame=1 + ncls + a.N * a.D // 4, tapped=2 + ncls + a.N * a.D // 4, evidence=1 + a.N * a.DS,
                witness=4 + (a.NCAND + 3) // 4, out=2 + ncls, max_records=4 * a.N,
                payload_row=row, payload_slot=a.N * row, payload=a.NONREUSE * a.N * row)


def _u32(v: int) -> int:
    return int(v) & 0xFFFFFFFF


def _sext(v: int, bits: int) -> int:
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


def head_word(a: Anchor, frame: int, epoch: int, kind: int = 0) -> int:
    return (int(frame) & ((1 << a.ID_BITS) - 1)) | ((int(epoch) & 0xFFFF) << a.ID_BITS) | (int(kind) << 28)


def head_fields(a: Anchor, w: int) -> tuple[int, int, int]:
    """(frame ID, epoch, kind) of a header word."""
    return w & ((1 << a.ID_BITS) - 1), (w >> a.ID_BITS) & 0xFFFF, w >> 28


def head_is(a: Anchor, w: int, frame: int, epoch: int) -> bool:
    """True iff the header names this frame: same frame ID and same epoch."""
    return ((int(w) ^ head_word(a, frame, epoch)) & 0x0FFFFFFF) == 0


# ------------------------------------------------------------------------------------------ base, lattice
def pack_base(a: Anchor, frame: int, epoch: int, zB) -> list[int]:
    return [head_word(a, frame, epoch)] + [_u32(z) for z in np.asarray(zB, dtype=np.int64)]


def unpack_base(a: Anchor, words) -> tuple[int, int, np.ndarray]:
    frame, epoch, _ = head_fields(a, words[0])
    return frame, epoch, np.array([_sext(w, 32) for w in words[1:]], dtype=np.int64)


def pack_lattice(a: Anchor, H) -> list[int]:
    b = (np.asarray(H, dtype=np.int64).reshape(a.N, a.D) & 0xFF).reshape(-1, 4)
    return [int(r[0] | (r[1] << 8) | (r[2] << 16) | (r[3] << 24)) for r in b]


def unpack_lattice(a: Anchor, words) -> np.ndarray:
    out = np.array([[_sext(w >> (8 * k), 8) for k in range(4)] for w in words], dtype=np.int64)
    return out.reshape(a.N, a.D)


def pack_frame(a: Anchor, frame: int, epoch: int, zB, H) -> list[int]:
    """The producer's packet: header, the lattice, its copy of the logits."""
    base = pack_base(a, frame, epoch, zB)
    return base[:1] + pack_lattice(a, H) + base[1:]


def tap(packet: list[int], number: int) -> list[int]:
    """What the producer IP gets of a frame packet: the count of the frames before this one stands behind the header."""
    return [packet[0], _u32(number), *packet[1:]]


def unpack_frame(a: Anchor, words, ncls: int) -> tuple[int, int, np.ndarray, np.ndarray]:
    """(frame ID, epoch, z_B, H) of a frame packet."""
    n = a.N * a.D // 4
    frame, epoch, zB = unpack_base(a, [words[0], *words[1 + n:1 + n + ncls]])
    return frame, epoch, zB, unpack_lattice(a, words[1:1 + n])


# ------------------------------------------------------------------------------------------ payload buffer
def payload_at(a: Anchor, frame: int, j: int) -> int:
    """First word of row j of this frame in the payload buffer. Frames with consecutive IDs lie in different
    slots as long as fewer than NONREUSE of them are in flight."""
    row = a.DC // 4 + 2
    return ((int(frame) & ((1 << a.ID_BITS) - 1)) % a.NONREUSE) * a.N * row + j * row


def pack_payload_row(a: Anchor, ev: Evidence, j: int) -> list[int]:
    """One row: the payload bytes; CRC-16 and owner; row epoch and frame ID (the replay tags)."""
    b = (np.asarray(ev.P[j], dtype=np.int64) & 0xFF).reshape(-1, 4)
    out = [int(r[0] | (r[1] << 8) | (r[2] << 16) | (r[3] << 24)) for r in b]
    out.append((int(ev.row_crc[j]) & 0xFFFF) | ((int(ev.row_id[j]) & 0xFFF) << 16))
    out.append((int(ev.row_epoch[j]) & 0xFFFF) | ((int(ev.row_frame[j]) & 0xFFF) << 16))
    return out


def unpack_payload_row(a: Anchor, words) -> tuple[np.ndarray, int, int, int, int]:
    """(payload row, row CRC, row owner, row epoch, row frame ID)."""
    n = a.DC // 4
    P = np.array([_sext(words[k // 4] >> (8 * (k % 4)), 8) for k in range(a.DC)], dtype=np.int64)
    return P, words[n] & 0xFFFF, words[n] >> 16, words[n + 1] & 0xFFFF, words[n + 1] >> 16


# ------------------------------------------------------------------------------------------ evidence packet
def pack_evidence(a: Anchor, ev: Evidence) -> list[int]:
    """Header and score words."""
    out = [head_word(a, ev.frame, ev.epoch)]
    for i in range(a.N):
        for x in (ev.q[i], ev.k[i]):
            for c in range(0, a.DS, 2):
                out.append((int(x[c]) & 0xFFFF) | ((int(x[c + 1]) & 0xFFFF) << 16))
    return out


def unpack_evidence(a: Anchor, words) -> tuple[int, int, np.ndarray, np.ndarray]:
    """(frame ID, epoch, q, k) of an evidence packet."""
    frame, epoch, _ = head_fields(a, words[0])
    q = np.zeros((a.N, a.DS), dtype=np.int64)
    k = np.zeros((a.N, a.DS), dtype=np.int64)
    n = 1
    for i in range(a.N):
        for x in (q, k):
            for c in range(0, a.DS, 2):
                x[i, c], x[i, c + 1] = _sext(words[n], 16), _sext(words[n] >> 16, 16)
                n += 1
    return frame, epoch, q, k


# ------------------------------------------------------------------------------------------ witness records
def pack_witness(a: Anchor, w: Witness) -> list[int]:
    return [*witness_words(w.frame, w.epoch, w.dest, w.r_req, w.r_claim, w.members, w.qmask, w.cmask, w.tie_claim, w.rescue, a.ID_BITS),
            int(w.digest) & 0xFFFF]


def sealed(words) -> bool:
    """The last word of a record is the digest of the words before it. This is what the checker IP looks at: a bit that is set
    where no field lies breaks the seal as well."""
    return record_digest(words[:-1]) == words[-1] & 0xFFFF


def unpack_witness(a: Anchor, words) -> Witness:
    frame, epoch, _ = head_fields(a, words[0])
    nmem = (words[1] >> 12) & 7
    return Witness(frame=frame, epoch=epoch, dest=words[1] & 0xFF, r_req=(words[1] >> 8) & 3, r_claim=(words[1] >> 10) & 3,
                   members=tuple((words[2] >> (8 * m)) & 0xFF for m in range(min(nmem, MAXMEM))),
                   qmask=words[1] >> 24,
                   cmask=tuple((words[3 + j // 4] >> (8 * (j % 4))) & 0xFF for j in range(a.NCAND)),
                   tie_claim=bool((words[1] >> 15) & 1), rescue=bool((words[1] >> 16) & 1), digest=words[-1] & 0xFFFF)


def end_record(a: Anchor, frame: int, epoch: int) -> list[int]:
    return [head_word(a, frame, epoch, WK_END)] + [0] * (3 + (a.NCAND + 3) // 4)


# ------------------------------------------------------------------------------------------ output
def pack_out(a: Anchor, frame: int, epoch: int, flags: int, z) -> list[int]:
    return [head_word(a, frame, epoch), int(flags)] + [_u32(v) for v in np.asarray(z, dtype=np.int64)]


def unpack_out(a: Anchor, words) -> dict:
    frame, epoch, _ = head_fields(a, words[0])
    flags = int(words[1])
    out = dict(frame=frame, epoch=epoch, flags=flags, z=np.array([_sext(w, 32) for w in words[2:]], dtype=np.int64))
    out.update({name: bool(flags >> bit & 1) for bit, name in enumerate(FLAG_NAMES)})
    return out
