"""Software model of the programmable logic: the two IPs and the queues between them.

``ProducerIP`` and ``CheckerIP`` do, packet for packet, what hls/src/accord_producer_top.cpp and
hls/src/accord_checker_top.cpp do, on top of the integer reference (accord.certify, accord.checker,
accord.gate). ``PL`` connects them as the block design does: the base packet goes to the checker IP, the
producer IP gets its own packet (a copy of the base logits and the lattice), and the evidence and witness
queues run from the producer to the checker. The payload rows travel in the evidence packet and are read by
the checker's replay stage for granted entries only.

The model exists so that the PS driver (accord/driver.py) and the board scripts can be exercised without a
board, and so that the word streams of the C++ top levels can be compared with an independent implementation
(tests/test_stream.py). It has no notion of time: the deadline timer of the block design is an input.
"""
from __future__ import annotations

from collections import deque

import numpy as np

from . import policy, stream as st
from .certify import DestProblem, ca_arcs, to_witness
from .checker import Checker
from .contract import Contract
from .evidence import Evidence, trunk
from .gate import GCT, Gate
from .rescue import RescueBudget


class ProducerIP:
    """Speculative layer: integer trunk, admission, NRE and CA-ARCS."""

    def __init__(self, c: Contract, scheduler: str = "gap", slack: int | None = None):
        self.c, self.scheduler = c, scheduler
        self.slack = c.slack if slack is None else slack
        self.counters = [0] * st.PC_COUNT

    def certify(self, frame: int, epoch: int, zB, ev: Evidence) -> list[list[int]]:
        """Witness records of one frame, the end record last."""
        c, a, cnt = self.c, self.c.a, self.counters
        R = policy.requests(c, zB)
        budget = RescueBudget(c, zB)
        records = []
        for i in range(a.N):
            if R[i] == 0:
                continue
            cand = c.cand(i)
            p = DestProblem(ev.q[i], ev.k[cand], c.bias[i, cand], c.tie_rank[cand])
            res = ca_arcs(p, int(R[i]), db=a.DB, sigma=c.sigma, slack=self.slack, scheduler=self.scheduler,
                          rescue_ok=bool(R[i] == 2 and budget.would_admit(i)))
            if res.rescue:
                budget.admit(i)
            records.append(st.pack_witness(a, to_witness(frame, epoch, i, int(R[i]), res, a.DB, a.RMAX)))
            cnt[st.PC["req_r1" if R[i] == 1 else "req_r2"]] += 1
            cnt[st.PC["stop0"] + int(res.tq)] += 1
            cnt[st.PC["W"]] += int(res.W)
            cnt[st.PC["WQ"]] += int(res.WQ)
            cnt[st.PC["refused"]] += int(res.r_claim == 0)
            cnt[st.PC["rescue"]] += int(res.rescue)
        records.append(st.end_record(a, frame, epoch))
        return records

    def frame(self, packet: list[int]):
        """One frame from the producer's packet (base copy and lattice): (evidence packet or None, witness
        records). The evidence packet carries the payload rows with their replay tags."""
        c, a = self.c, self.c.a
        frame, epoch, zB, H = st.unpack_frame(a, packet, c.ncls)
        self.counters[st.PC["frames"]] += 1
        if policy.exit_test(c, zB):
            self.counters[st.PC["exit"]] += 1
            return None, []
        ev = trunk(c, H, frame, epoch)
        return st.pack_evidence(a, ev), self.certify(frame, epoch, zB, ev)


class CheckerIP:
    """Trusted gate: checker, Graph Commit Table, payload buffer and replay, messages, shadow state and the
    single Commit. Packets are whole lists here; the C++ top level assembles them word by word."""

    def __init__(self, c: Contract):
        self.c = c
        self.checker = Checker(c)
        self.recent: list[int] = []
        self.pending: list[int] | None = None       # a record taken from the queue and not yet dealt with
        self.counters = [0] * st.CC_COUNT

    def frame(self, base: list[int], evidence: deque, witness: deque, *, deadline_expired: bool = False,
              fault_in: bool = False) -> list[int]:
        """Serve one frame. An empty queue is a producer that stays silent until the deadline (the model has
        no clock); ``deadline_expired`` is the timer's answer when the frame is taken up."""
        c, a, cnt = self.c, self.c.a, self.counters
        size = st.sizes(a, c.ncls)
        frame, epoch, zB = st.unpack_base(a, base)
        id_ok = frame not in self.recent
        self.recent = (self.recent + [frame])[-a.NONREUSE:]
        R = policy.requests(c, zB)
        exits = policy.exit_test(c, zB)
        cnt[st.CC["frames"]] += 1
        cnt[st.CC["id_reuse"]] += int(not id_ok)
        flags = st.OF_ADM | st.OF_REPLAY | st.OF_RANGE | st.OF_DEADLINE | st.OF_CHECKER
        z = zB
        if exits:
            cnt[st.CC["exit"]] += 1
            flags |= st.OF_EXIT
        else:
            self.checker.begin_frame(frame, epoch, zB, fault=fault_in or not id_ok)
            gct = GCT(self.checker.verify_token, frame, epoch)
            N = a.N
            ev = Evidence(np.zeros((N, a.DS), dtype=np.int64), np.zeros((N, a.DS), dtype=np.int64),
                          np.zeros((N, a.DC), dtype=np.int64), frame, epoch, np.full(N, -1, dtype=np.int64),
                          np.full(N, -1, dtype=np.int64), np.full(N, -1, dtype=np.int64), np.full(N, -1, dtype=np.int64))
            have, ended, stalled, taken = None, False, False, 0
            while not (have is not None and (ended or taken >= size["max_records"])):
                if deadline_expired:                    # past T_max nothing more is taken
                    stalled = True
                    break
                progress = False
                if have is None and evidence:
                    p = evidence.popleft()
                    progress = True
                    ok = len(p) == size["evidence"] and st.head_is(a, p[0], frame, epoch)
                    if ok:                              # canonical evidence holds q10 words only
                        _, _, q, k = st.unpack_evidence(a, p)
                        ok = min(int(q.min()), int(k.min())) >= -a.XBAR and max(int(q.max()), int(k.max())) < a.XBAR
                    if ok:
                        have, ev.q, ev.k = p, q, k
                    else:
                        cnt[st.CC["dropped"]] += 1
                if self.pending is None and witness:
                    self.pending = witness.popleft()
                if self.pending is not None:
                    p = self.pending
                    if len(p) != size["witness"] or not st.head_is(a, p[0], frame, epoch):
                        cnt[st.CC["dropped"]] += 1      # cut short, too long, or of another frame
                        self.pending, progress = None, True
                    elif have is not None:
                        self.pending, progress = None, True
                        taken += 1
                        if st.head_fields(a, p[0])[2] == st.WK_END:
                            ended = True
                        else:
                            v = self.checker.check(ev, st.unpack_witness(a, p))
                            cnt[st.CC["reason0"] + st.REASONS.index(v.reason)] += 1
                            if v.grant is not None and gct.allocate(v.grant):
                                cnt[st.CC["grants"]] += 1
                                cnt[st.CC["rescues"]] += int(v.grant.rescue)
                    # else: a record of this frame waits for its evidence
                if not progress:
                    stalled = True
                    break
            if stalled or deadline_expired:
                o = Gate(c).retire_base(zB, checker_fault=self.checker.fault)
            else:
                # replay: payload rows of granted entries only, out of the payload buffer
                for g in gct.entries.values():
                    for j in g.members:
                        if 0 <= j < N:
                            ev.P[j], ev.row_crc[j], ev.row_id[j], ev.row_epoch[j], ev.row_frame[j] = \
                                st.unpack_payload_row(a, st.evidence_row(a, have, j))
                o = Gate(c).commit(zB, R, gct, ev, cycles=0, checker_fault=self.checker.fault)
            z = o.z
            flags = ((st.OF_COMMIT if o.c_commit else 0) | (st.OF_ADM if o.adm_ok else 0) | (st.OF_REPLAY if o.replay_ok else 0)
                     | (st.OF_RANGE if o.range_ok else 0) | (st.OF_DEADLINE if o.deadline_ok else 0)
                     | (st.OF_CHECKER if o.checker_ok else 0))
            cnt[st.CC["commit"]] += int(o.c_commit)
            for name, ok in (("fail_adm", o.adm_ok), ("fail_replay", o.replay_ok), ("fail_range", o.range_ok),
                             ("fail_deadline", o.deadline_ok), ("fail_fault", o.checker_ok)):
                cnt[st.CC[name]] += int(not ok)
            cnt[st.CC["rframe0"] + int(np.max(o.Rhat))] += 1
        return st.pack_out(a, frame, epoch, flags | (st.OF_ID if id_ok else 0), z)


class PL:
    """The two IPs wired as in the block design. ``frame`` serves one frame and returns its output packet."""

    def __init__(self, c: Contract, scheduler: str = "gap", slack: int | None = None):
        self.c = c
        self.producer = ProducerIP(c, scheduler, slack)
        self.checker = CheckerIP(c)
        self.evidence: deque = deque()
        self.witness: deque = deque()

    def produce(self, packet: list[int]) -> None:
        """The producer IP works on one frame packet; what it sends goes into the two queues."""
        evidence, records = self.producer.frame(packet)
        if evidence is not None:
            self.evidence.append(evidence)
        self.witness.extend(records)

    def frame(self, base: list[int], packet: list[int], *, deadline_expired: bool = False, fault_in: bool = False) -> list[int]:
        self.produce(packet)
        return self.checker.frame(base, self.evidence, self.witness, deadline_expired=deadline_expired, fault_in=fault_in)
