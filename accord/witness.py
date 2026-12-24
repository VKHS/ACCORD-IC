"""The witness record the untrusted sidecar hands to the checker (paper Table 2, left column).

A witness is a claim, not a permission. It names the frame and epoch it belongs to, the
destination, the requested and claimed degrees, the proposed set (as candidate slots of the
destination's pool C_i), the disclosure masks (which residual planes of q_i and of every key
were revealed), the tie and rescue flags, and a digest binding the fields together.
"""
from __future__ import annotations

from dataclasses import dataclass

from .arith import crc16


@dataclass(frozen=True)
class Witness:
    frame: int
    epoch: int
    dest: int
    r_req: int                 # requested degree R_i
    r_claim: int               # claimed committed degree: 0 (refusal), R_i, or 1 after a rescue
    members: tuple[int, ...]   # proposed set, candidate slots of C_i, in proposal order
    qmask: int                 # residual planes of q_i that were revealed (bit db-1 = MSB plane)
    cmask: tuple[int, ...]     # residual planes of each candidate key that were revealed
    tie_claim: bool            # closure uses the fixed tie order at full disclosure
    rescue: bool               # 2 -> 1 omission-bounded rescue
    digest: int


MAXMEM = 4                     # members a record has room for; a hostile record may name more than R_max


def witness_words(frame: int, epoch: int, dest: int, r_req: int, r_claim: int, members, qmask: int, cmask,
                  tie_claim: bool, rescue: bool, id_bits: int = 12) -> list[int]:
    """The 32-bit words of the record as it goes over the witness stream, without the last one, the digest: header with
    frame ID and epoch; destination, degrees, number of members, flags, planes of q; members; planes of every key."""
    cmask, members = [int(m) for m in cmask], [int(m) for m in members]
    out = [0] * (3 + (len(cmask) + 3) // 4)
    out[0] = (int(frame) & ((1 << id_bits) - 1)) | ((int(epoch) & 0xFFFF) << id_bits)
    out[1] = ((int(dest) & 0xFF) | ((int(r_req) & 3) << 8) | ((int(r_claim) & 3) << 10) | ((len(members) & 7) << 12)
              | (int(bool(tie_claim)) << 15) | (int(bool(rescue)) << 16) | ((int(qmask) & 0xFF) << 24))
    for m, j in enumerate(members[:MAXMEM]):
        out[2] |= (j & 0xFF) << (8 * m)
    for j, m in enumerate(cmask):
        out[3 + j // 4] |= (m & 0xFF) << (8 * (j % 4))
    return out


def record_digest(words) -> int:
    """CRC-16 over 32-bit words, the lowest byte of each first."""
    return crc16(b"".join((int(w) & 0xFFFFFFFF).to_bytes(4, "little") for w in words))


def witness_digest(frame: int, epoch: int, dest: int, r_req: int, r_claim: int, members,
                   qmask: int, cmask, tie_claim: bool, rescue: bool, id_bits: int = 12) -> int:
    """The digest of a record with these fields: ``record_digest`` of its words.

    Binds the fields to a frame and epoch for transport integrity. It carries no authority:
    the checker recomputes everything it relies on.
    """
    return record_digest(witness_words(frame, epoch, dest, r_req, r_claim, members, qmask, cmask, tie_claim, rescue, id_bits))


def make_witness(frame: int, epoch: int, dest: int, r_req: int, *, r_claim: int, members,
                 qmask: int, cmask, tie_claim: bool, rescue: bool) -> Witness:
    members = tuple(int(x) for x in members)
    cmask = tuple(int(x) for x in cmask)
    d = witness_digest(frame, epoch, dest, r_req, r_claim, members, qmask, cmask, tie_claim, rescue)
    return Witness(int(frame), int(epoch), int(dest), int(r_req), int(r_claim), members,
                   int(qmask), cmask, bool(tie_claim), bool(rescue), d)
