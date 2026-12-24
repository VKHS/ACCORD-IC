"""Anchor-design constants.

Values marked [paper] are stated in the paper (Sec. 3, Fig. 1, Table 4); values marked
[choice] are implementation choices for details the paper leaves open and are listed in
docs/ASSUMPTIONS.md.
"""
from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Anchor:
    N: int = 16            # [paper] tokens / graph nodes
    D: int = 128           # [paper] lattice width, H in Z^{N x D}
    DC: int = 24           # [paper] payload width d_c
    DS: int = 16           # [paper] score width d_s
    DM: int = 24           # [paper] message width d_m
    BR: int = 10           # [paper] reference operand width
    BP: int = 6            # [paper] proposal width
    RMAX: int = 2          # [paper] maximum requested degree
    NBASIS: int = 2        # [paper] message bases B
    PAY_BITS: int = 8      # [paper] payload format q8
    GATE_BITS: int = 5     # [paper] gate format q5
    SHIFT_BITS: int = 4    # [paper] shift format q4
    SHADOW_BITS: int = 24  # [paper] shadow state q24
    BASIS_BITS: int = 6    # [choice] width of message-basis entries
    H_BITS: int = 8        # [choice] width of lattice entries
    T_MAX: int = 80_000    # [paper] retirement deadline in cycles (0.40 ms at 200 MHz)
    ID_BITS: int = 12      # [paper] width of a frame ID (Table 4)
    NONREUSE: int = 4      # [paper] frames within which an ID is not reused (Table 4)

    @property
    def DB(self) -> int:
        """Number of residual planes, Delta b = b_r - b_p."""
        return self.BR - self.BP

    @property
    def XBAR(self) -> int:
        """Bound on every reference magnitude, 2**(b_r - 1)."""
        return 1 << (self.BR - 1)

    @property
    def NCAND(self) -> int:
        """Candidates per destination (every other token)."""
        return self.N - 1


ANCHOR = Anchor()


@dataclass(frozen=True)
class Envelope:
    """Queue, service and clock envelope of the implementation (paper Fig. 1 and Table 4; all [paper])."""
    clock_mhz: int = 200
    q_base: int = 4            # Base FIFO, strict priority
    q_witness: int = 32        # proposal and witness records, producer to checker
    q_checker: int = 8
    q_gct: int = 32            # Graph Commit Table entries
    q_replay: int = 16
    q_shadow: int = 3
    q_out: int = 4
    axi_stall: int = 256       # stall bounds in cycles
    bank_conflict: int = 4
    output_arbitration: int = 2


ENVELOPE = Envelope()


def envelope(a: Anchor) -> Envelope:
    """The envelope of a design point. The depths above are those of the anchor. [choice] Two of them hold an entry per destination and
    grow with the tokens, to the next power of two: the witness queue takes a record of every destination and the end record, the
    Graph Commit Table a grant of every destination."""
    records, grants = ENVELOPE.q_witness, ENVELOPE.q_gct
    while records < a.N + 1:
        records *= 2
    while grants < a.N:
        grants *= 2
    return replace(ENVELOPE, q_witness=records, q_gct=grants)
