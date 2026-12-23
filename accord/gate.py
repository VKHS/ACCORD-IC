"""Trusted gate: Graph Commit Table, replay, shadow state and the single atomic Commit.

Paper Sec. 3 (Eq. 2) and Sec. 6. Nothing here trusts the sidecar:

  GCT      allocates an entry only for a grant the checker minted for this frame and epoch;
  replay   reads payload rows only for GCT entries and requires the current epoch, the owning
           source id and a valid CRC for each row (ReplayOK);
  shadow   holds the messages and the correction; it has no path to the visible logits;
  Commit   is the one place where the visible vector is written, and writes z_B + dz_G only if

               Adm_C(R, Rhat)  and  ReplayOK  and  RangeOK  and  DeadlineOK  and no checker fault

           (Eq. 2). Otherwise it retires z_B. Each frame retires exactly once.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from . import graph_int
from .checker import Grant
from .contract import Contract
from .evidence import Evidence, payload_crc
from .rescue import rescue_predicate


class GCT:
    """Graph Commit Table for one frame."""

    def __init__(self, verify: Callable[[Grant], bool], frame: int, epoch: int):
        self._verify = verify
        self.frame, self.epoch = int(frame), int(epoch)
        self.entries: dict[int, Grant] = {}
        self.rejected: list[int] = []

    def allocate(self, g) -> bool:
        ok = (isinstance(g, Grant) and g.frame == self.frame and g.epoch == self.epoch
              and g.dest not in self.entries and self._verify(g))
        if ok:
            self.entries[g.dest] = g
        else:
            self.rejected.append(getattr(g, "dest", -1))
        return ok


def row_fault(ev: Evidence, j: int, epoch: int, frame: int) -> str:
    """'' if payload row j belongs to this frame and epoch, is owned by j and passes its CRC; else the
    failing check (paper Fig. 1: "current payload; epoch, IDs, CRC")."""
    if int(ev.row_frame[j]) != int(frame):
        return "frame"
    if int(ev.row_epoch[j]) != int(epoch):
        return "epoch"
    if int(ev.row_id[j]) != int(j):
        return "owner"
    if int(ev.row_crc[j]) != payload_crc(ev.P[j]):
        return "crc"
    return ""


@dataclass
class Outcome:
    z: np.ndarray                   # the visible logits
    c_commit: int                   # 1 iff the correction became visible
    Rhat: np.ndarray                # committed degree per destination (N,)
    committed: dict                 # destination -> source token ids that were committed
    dz: np.ndarray                  # the correction that was (c=1) or would have been applied
    adm_ok: bool
    replay_ok: bool
    range_ok: bool
    deadline_ok: bool
    checker_ok: bool
    reasons: list = field(default_factory=list)


class Gate:
    """One gate instance retires one frame, once."""

    def __init__(self, c: Contract):
        self.c = c
        self._retired = False

    def adm_c(self, zB, R, gct: GCT) -> tuple[bool, np.ndarray]:
        """Adm_C(R, Rhat): every Rhat_i is 0 or R_i, or 1 after a rescue (R_i = 2) whose
        omission predicate closes for all rescued destinations of the frame."""
        c = self.c
        Rhat = np.zeros(c.a.N, dtype=np.int64)
        omitted = 0
        ok = True
        for i, g in gct.entries.items():
            Rhat[i] = g.r_commit
            if g.r_commit == R[i]:
                continue
            if g.r_commit == 1 and R[i] == 2 and g.rescue:
                omitted += int(c.omega[i])
            else:
                ok = False
        if omitted and not rescue_predicate(c, zB, omitted):
            ok = False
        return ok, Rhat

    def retire_base(self, zB, *, checker_fault: bool) -> Outcome:
        """Retire z_B for a frame whose deadline has passed, without computing anything more: DeadlineOK is
        false, c = 0, and the obligations that were not evaluated are reported as met."""
        if self._retired:
            raise RuntimeError("frame already retired")
        self._retired = True
        zB = np.asarray(zB, dtype=np.int64)
        zero = np.zeros(self.c.a.N, dtype=np.int64)
        reasons = ["deadline"] + (["checker_fault"] if checker_fault else [])
        return Outcome(zB.copy(), 0, zero, {}, np.zeros_like(zB), True, True, True, False, not checker_fault, reasons)

    def commit(self, zB, R, gct: GCT, ev: Evidence, *, cycles: int, checker_fault: bool) -> Outcome:
        if self._retired:
            raise RuntimeError("frame already retired")
        self._retired = True
        c = self.c
        zB = np.asarray(zB, dtype=np.int64)
        reasons: list[str] = []

        adm_ok, Rhat = self.adm_c(zB, R, gct)
        if not adm_ok:
            reasons.append("adm")

        # replay: current-frame payload with valid epoch, frame ID, ownership and CRC
        bad = [(d, j, r) for d, g in sorted(gct.entries.items()) for j in g.members
               if (r := row_fault(ev, j, gct.epoch, gct.frame))]
        replay_ok = not bad
        if not replay_ok:
            reasons += [f"replay:{d}<-{j}:{r}" for d, j, r in bad]

        # shadow state: messages and correction from granted payload only
        committed = {d: tuple(g.members) for d, g in gct.entries.items()}
        M = graph_int.messages(c, committed, ev.P)
        dz = graph_int.correction(c, M)
        range_ok = graph_int.range_ok(c, dz)
        if not range_ok:
            reasons.append("range")
        deadline_ok = cycles <= c.t_max
        if not deadline_ok:
            reasons.append("deadline")
        checker_ok = not checker_fault
        if not checker_ok:
            reasons.append("checker_fault")

        ok = adm_ok and replay_ok and range_ok and deadline_ok and checker_ok
        if ok:
            z = zB + dz
        else:
            z, Rhat, committed = zB.copy(), np.zeros_like(Rhat), {}
        return Outcome(z, int(ok), Rhat, committed, dz, adm_ok, replay_ok, range_ok,
                       deadline_ok, checker_ok, reasons)
