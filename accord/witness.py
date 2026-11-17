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


def witness_digest(frame: int, epoch: int, dest: int, r_req: int, r_claim: int, members,
                   qmask: int, cmask, tie_claim: bool, rescue: bool, rmax: int = 2) -> int:
    """CRC-16 over a fixed byte layout of the witness fields.

    Binds the fields to a frame and epoch for transport integrity. It carries no authority:
    the checker recomputes everything it relies on.
    """
    b = bytearray()
    b += (int(frame) & 0xFFFFFFFF).to_bytes(4, "little")
    b += (int(epoch) & 0xFFFF).to_bytes(2, "little")
    b += bytes([dest & 0xFF, r_req & 0xFF, r_claim & 0xFF,
                (1 if tie_claim else 0) | (2 if rescue else 0)])
    m = list(members)[:rmax] + [0xFF] * max(0, rmax - len(members))
    b += bytes(int(x) & 0xFF for x in m)
    b += bytes([len(members) & 0xFF, qmask & 0xFF]) + bytes(int(x) & 0xFF for x in cmask)
    return crc16(bytes(b))


def make_witness(frame: int, epoch: int, dest: int, r_req: int, *, r_claim: int, members,
                 qmask: int, cmask, tie_claim: bool, rescue: bool, rmax: int = 2) -> Witness:
    members = tuple(int(x) for x in members)
    cmask = tuple(int(x) for x in cmask)
    d = witness_digest(frame, epoch, dest, r_req, r_claim, members, qmask, cmask,
                       tie_claim, rescue, rmax)
    return Witness(int(frame), int(epoch), int(dest), int(r_req), int(r_claim), members,
                   int(qmask), cmask, bool(tie_claim), bool(rescue), d)
