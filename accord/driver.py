"""PS-side frame control (paper Sec. 7: "the PS only does DMA and control").

``run_frame`` drives one frame over an ``Engine``, the set of operations the three IPs offer: begin the
frame, run the sidecar for a destination, ask the checker, allocate a grant in the GCT, commit. Two engines
implement it:

* ``SoftEngine`` (here): the Python reference model behind the same interface. It exists so that the control
  flow below is tested against ``accord.pipeline.run_frame`` frame by frame, with no hardware.
* ``PynqEngine`` (hw/ps/pynq_engine.py): the same operations through the IPs' AXI-Lite registers and
  shared buffers on the board. Not run in the environment this repository was written in.

The driver is untrusted. It computes the requested degrees only to know which destinations to send to the
sidecar; the checker recomputes them from z_B (verdict reason ``request``) and the gate re-derives
admissibility from the grants it holds, so a wrong or hostile driver can at worst cost a refusal.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from . import policy
from .certify import DestProblem, ca_arcs, to_witness
from .checker import Checker, Grant, Verdict
from .contract import Contract
from .evidence import Evidence
from .gate import GCT, Gate, Outcome
from .rescue import RescueBudget
from .witness import Witness


class Engine(Protocol):
    def begin(self, frame: int, epoch: int, zB, fault: bool) -> None: ...
    def sidecar(self, ev: Evidence, dest: int, r_req: int, *, slack: int, scheduler: str,
                rescue_ok: bool) -> Witness: ...
    def check(self, ev: Evidence, w: Witness) -> Verdict: ...
    def allocate(self, grant: Grant) -> bool: ...
    def commit(self, zB, ev: Evidence, *, checker_fault: bool) -> Outcome: ...
    def cycles(self) -> int: ...


@dataclass
class FrameRecord:
    z: np.ndarray
    R: np.ndarray
    exit: bool
    c_commit: int
    Rhat: np.ndarray
    committed: dict
    verdicts: dict = field(default_factory=dict)
    rescued: tuple = ()
    cycles: int = 0
    outcome: Outcome | None = None


class SoftEngine:
    """The reference model behind the ``Engine`` interface (functional cycle model of the contract)."""

    def __init__(self, c: Contract, checker: Checker | None = None):
        self.c = c
        self.checker = checker or Checker(c)
        self._cycles = 0
        self.gct = None

    def begin(self, frame, epoch, zB, fault):
        self.checker.begin_frame(frame, epoch, zB, fault=fault)
        self.gct = GCT(self.checker.verify_token, frame, epoch)
        self._cycles = 0

    def sidecar(self, ev, dest, r_req, *, slack, scheduler, rescue_ok):
        c, a = self.c, self.c.a
        cand = c.cand(dest)
        p = DestProblem(ev.q[dest], ev.k[cand], c.bias[dest, cand], c.tie_rank[cand])
        res = ca_arcs(p, r_req, db=a.DB, sigma=c.sigma, slack=slack, scheduler=scheduler, rescue_ok=rescue_ok)
        self._cycles += c.cost_plane * int(res.W + res.WQ)
        return to_witness(ev.frame, ev.epoch, dest, r_req, res, a.DB, a.RMAX)

    def check(self, ev, w):
        self._cycles += self.c.cost_checker
        return self.checker.check(ev, w)

    def allocate(self, grant):
        ok = self.gct.allocate(grant)
        self._cycles += self.c.cost_replay * len(grant.members)
        return ok

    def commit(self, zB, ev, *, checker_fault):
        self._cycles += self.c.cost_commit
        R = policy.requests(self.c, zB)
        return Gate(self.c).commit(zB, R, self.gct, ev, cycles=self._cycles, checker_fault=checker_fault)

    def cycles(self):
        return self._cycles


def run_frame(engine: Engine, c: Contract, zB, ev: Evidence, *, scheduler: str = "gap",
              slack: int | None = None, checker_fault: bool = False) -> FrameRecord:
    """One frame: exit through the base engine, or request, certify, allocate and Commit."""
    a = c.a
    zB = np.asarray(zB, dtype=np.int64)
    slack = c.slack if slack is None else slack
    R = policy.requests(c, zB)
    if policy.exit_test(c, zB):                     # no relation work: z_B retires as it is
        return FrameRecord(zB.copy(), R, True, 0, np.zeros(a.N, dtype=np.int64), {})

    engine.begin(ev.frame, ev.epoch, zB, checker_fault)
    budget = RescueBudget(c, zB)                    # the sidecar's own view of the omission budget
    verdicts, rescued = {}, []
    for i in range(a.N):
        if R[i] == 0:
            continue
        w = engine.sidecar(ev, i, int(R[i]), slack=slack, scheduler=scheduler,
                           rescue_ok=bool(R[i] == 2 and budget.would_admit(i)))
        if w.rescue:
            budget.admit(i)
        v = engine.check(ev, w)
        verdicts[i] = v.reason
        if v.grant is not None:
            engine.allocate(v.grant)
            if v.grant.rescue:
                rescued.append(i)
    out = engine.commit(zB, ev, checker_fault=checker_fault)
    return FrameRecord(out.z, R, False, out.c_commit, out.Rhat, out.committed, verdicts, tuple(rescued),
                       engine.cycles(), out)
