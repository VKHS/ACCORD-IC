#!/usr/bin/env python3
"""The library in a few lines: propose a neighbour set from low-bit codes, prove it, have it checked, commit it.

    python examples/certify_and_check.py
"""
import numpy as np

from accord import policy
from accord.certify import DestProblem, ca_arcs, to_witness
from accord.checker import Checker
from accord.demo import hls_test_contract
from accord.evidence import trunk
from accord.gate import GCT, Gate
from accord.virtual import synthetic_frames

c = hls_test_contract()                                  # frozen tables, word lengths and rules: "the contract"
zB, H = synthetic_frames(c, 1, seed=3, exits=False)      # base logits and the token lattice of one frame
frame, epoch = 17, 0
evidence = trunk(c, H[0], frame, epoch)                  # 10-bit queries and keys, 8-bit payloads
requests = policy.requests(c, zB[0])                     # how many neighbours each destination asks for: 0, 1 or 2

checker = Checker(c)                                     # the only one that can hand out a grant
checker.begin_frame(frame, epoch, zB[0])
table = GCT(checker.verify_token, frame, epoch)          # the Graph Commit Table takes nothing but grants

planes = 0
for i in np.flatnonzero(requests):
    pool = c.cand(i)
    problem = DestProblem(evidence.q[i], evidence.k[pool], c.bias[i, pool], c.tie_rank[pool])
    result = ca_arcs(problem, int(requests[i]), db=c.a.DB, sigma=c.sigma)          # untrusted: reads bits until it is sure
    witness = to_witness(frame, epoch, int(i), int(requests[i]), result, c.a.DB, c.a.RMAX)
    verdict = checker.check(evidence, witness)                                      # trusted: computes everything again
    if verdict.grant is not None:
        table.allocate(verdict.grant)
    planes += int(result.W + result.WQ)
    print(f"token {i:>2} asks for {requests[i]}: neighbours {[int(pool[m]) for m in result.members]}, "
          f"{int(result.W + result.WQ):>2} bit planes read, {verdict.reason}")

outcome = Gate(c).commit(zB[0], requests, table, evidence, cycles=0, checker_fault=False)
print(f"\n{len(table.entries)} grants, {planes} bit planes read where 10-bit scoring reads {int((requests > 0).sum()) * (1 + c.a.NCAND) * c.a.DB}")
print(f"commit: {bool(outcome.c_commit)}; logits {zB[0].tolist()}\n         -> {[int(z) for z in outcome.z]}")
