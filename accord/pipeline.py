"""One frame end to end (paper Fig. 1): base path, untrusted sidecar, trusted gate.

    z_B  --> admission (exit test + degree LUT) --> NRE / CA-ARCS (sidecar, untrusted)
                                                      |  witnesses
                                                      v
                                              checker (sole grant source)
                                                      |  grants
                                                      v
                                       GCT --> replay --> shadow messages --> one Commit
                                                      |
                                         z = z_B + c dz_G,  c = 1 only by Commit

Fault hooks let tests act as a hostile sidecar or a faulty memory: replace the proposer, rewrite
witnesses, forge grants, corrupt payload rows after the grants, stall the frame, or raise a
checker fault. None of them can make a visible result other than z_B or a Commit-admitted
z_B + dz_G (Theorem 1), which is what tests/test_pipeline.py checks.

The cycle count is a functional model (cost constants live in the contract), used to exercise
DeadlineOK. It is not a timing measurement of any hardware.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from . import policy
from .certify import DestProblem, ca_arcs, to_witness
from .checker import Checker, Grant
from .contract import Contract
from .evidence import Evidence
from .gate import GCT, Gate, Outcome
from .rescue import RescueBudget
from .witness import Witness


@dataclass
class Faults:
    proposer: Callable | None = None                 # (c, ev, dest, r_req, frame_state) -> Witness
    witness: Callable[[Witness, Evidence], Witness] | None = None
    evidence_after_check: Callable[[Evidence], Evidence] | None = None
    forged_grants: Callable[[Contract, Evidence], list] | None = None
    checker_fault: bool = False
    extra_cycles: int = 0


@dataclass
class FrameResult:
    z: np.ndarray
    zB: np.ndarray
    R: np.ndarray
    Rhat: np.ndarray
    exit: bool
    committed: dict
    c_commit: int
    stop_depth: np.ndarray        # T_stop per destination (0 where nothing was requested)
    W: np.ndarray                 # (candidate, plane) transactions per destination
    WQ: np.ndarray                # query-plane transactions per destination
    verdicts: dict               # destination -> checker reason
    forged_rejected: int
    cycles: int
    outcome: Outcome | None
    rescued: tuple = ()


def run_frame(c: Contract, zB, ev: Evidence, *, scheduler: str = "gap", proposal: str = "q6",
              slack: int | None = None, faults: Faults | None = None,
              checker: Checker | None = None, plane_cost=None) -> FrameResult:
    faults = faults or Faults()
    a = c.a
    zB = np.asarray(zB, dtype=np.int64)
    slack = c.slack if slack is None else slack
    R = policy.requests(c, zB)
    stop = np.zeros(a.N, dtype=np.int64)
    W = np.zeros(a.N, dtype=np.int64)
    WQ = np.zeros(a.N, dtype=np.int64)

    # A frame that exits through the base engine retires z_B with no relation work.
    if policy.exit_test(c, zB):
        return FrameResult(zB.copy(), zB, R, np.zeros(a.N, dtype=np.int64), True, {}, 0,
                           stop, W, WQ, {}, 0, 0, None)

    checker = checker or Checker(c)
    checker.begin_frame(ev.frame, ev.epoch, zB, fault=faults.checker_fault)
    gct = GCT(checker.verify_token, ev.frame, ev.epoch)
    budget = RescueBudget(c, zB)          # the sidecar's own view; the checker keeps its own
    cycles = 0
    verdicts: dict[int, str] = {}
    rescued = []

    for i in range(a.N):
        if R[i] == 0:
            continue
        if faults.proposer is not None:
            w = faults.proposer(c, ev, i, int(R[i]), (budget, slack))
        else:
            cand = c.cand(i)
            p = DestProblem(ev.q[i], ev.k[cand], c.bias[i, cand], c.tie_rank[cand])
            res = ca_arcs(p, int(R[i]), db=a.DB, sigma=c.sigma, slack=slack, scheduler=scheduler,
                          rescue_ok=bool(R[i] == 2 and budget.would_admit(i)), proposal=proposal,
                          plane_cost=plane_cost)
            if res.rescue:
                budget.admit(i)
            stop[i], W[i], WQ[i] = res.tq, res.W, res.WQ
            cycles += c.cost_plane * int(res.W + res.WQ)
            w = to_witness(ev.frame, ev.epoch, i, int(R[i]), res, a.DB, a.RMAX)
        if faults.witness is not None:
            w = faults.witness(w, ev)
        v = checker.check(ev, w)
        cycles += c.cost_checker
        verdicts[i] = v.reason
        if v.grant is not None:
            gct.allocate(v.grant)
            cycles += c.cost_replay * len(v.grant.members)
            if v.grant.rescue:
                rescued.append(i)

    forged_rejected = 0
    if faults.forged_grants is not None:
        for g in faults.forged_grants(c, ev):
            if not gct.allocate(g):
                forged_rejected += 1

    ev_replay = faults.evidence_after_check(ev.copy()) if faults.evidence_after_check else ev
    cycles += c.cost_commit + int(faults.extra_cycles)
    out = Gate(c).commit(zB, R, gct, ev_replay, cycles=cycles, checker_fault=checker.fault)
    return FrameResult(out.z, zB, R, out.Rhat, False, out.committed, out.c_commit, stop, W, WQ,
                       verdicts, forged_rejected, cycles, out, tuple(rescued))
