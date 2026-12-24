"""Software model of the programmable logic: the two IPs, the payload buffer and the queues between them.

``ProducerIP`` and ``CheckerIP`` do, packet for packet, what hls/src/accord_producer_top.cpp and
hls/src/accord_checker_top.cpp do, on top of the integer reference (accord.certify, accord.checker,
accord.gate). ``PL`` connects them as the block design does: the base packet goes to the checker IP, the
producer IP gets its own packet (the lattice and a copy of the base logits), the evidence and witness
queues run from the producer to the checker, and the payload buffer lies between them: the producer IP
writes the payload rows of a frame into the frame's slot, and the checker's replay stage reads a row through
the read port for a granted entry only (``PayloadBuffer.reads`` records every read).

The model exists so that the PS driver (accord/driver.py) and the board scripts can be exercised without a
board, and so that the words of the C++ top levels and of the RTL can be compared with an independent implementation
(tests/test_stream.py, hw/path/run.py). It has no notion of time: the deadline timer of the shell is an input, and
its count of retired frames is the number of frames the checker IP has served.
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


class PayloadBuffer:
    """The payload buffer of the speculative layer (paper Fig. 1: "q8; guarded read port"): NONREUSE frame
    slots of N tagged rows. The producer IP holds the write port, the checker IP the read port."""

    def __init__(self, c: Contract):
        self.a = c.a
        self.size = st.sizes(c.a, c.ncls)
        self.words = [0] * self.size["payload"]
        self.reads: list[tuple[int, int]] = []          # (frame ID, row) of every read through the read port

    def write(self, ev: Evidence, frame: int) -> None:
        """The rows of a frame into its slot (the write port)."""
        for j in range(self.a.N):
            at = st.payload_at(self.a, frame, j)
            self.words[at:at + self.size["payload_row"]] = st.pack_payload_row(self.a, ev, j)

    def slot(self, frame: int) -> list[int]:
        """The words of the slot this frame uses."""
        at = st.payload_at(self.a, frame, 0)
        return self.words[at:at + self.size["payload_slot"]]

    def read_row(self, frame: int, j: int):
        """Row j of this frame through the read port: (payload row, CRC, owner, row epoch, row frame ID)."""
        self.reads.append((int(frame), int(j)))
        at = st.payload_at(self.a, frame, j)
        return st.unpack_payload_row(self.a, self.words[at:at + self.size["payload_row"]])


class ProducerIP:
    """Speculative layer: integer trunk, admission, NRE and CA-ARCS. ``skip=False`` gives a producer without the
    rule for frames that have already left the gate, for comparison only: the HLS source has the rule."""

    def __init__(self, c: Contract, scheduler: str = "gap", slack: int | None = None, skip: bool = True):
        self.c, self.scheduler, self.skip = c, scheduler, skip
        self.slack = c.slack if slack is None else slack
        self.counters = [0] * st.PC_COUNT
        self.admitted = 0                               # frames up to the last one taken
        self.work: list[int] = []

    def certify(self, frame: int, epoch: int, zB, ev: Evidence) -> list[list[int]]:
        """Witness records of one frame, the end record last."""
        c, a, cnt = self.c, self.c.a, self.counters
        R = policy.requests(c, zB)
        budget = RescueBudget(c, zB)
        records = []
        self.work = []                                  # planes fetched per record of this frame
        for i in range(a.N):
            if R[i] == 0:
                continue
            cand = c.cand(i)
            p = DestProblem(ev.q[i], ev.k[cand], c.bias[i, cand], c.tie_rank[cand])
            res = ca_arcs(p, int(R[i]), db=a.DB, sigma=c.sigma, slack=self.slack, scheduler=self.scheduler,
                          rescue_ok=bool(R[i] == 2 and budget.would_admit(i)))
            if res.rescue:
                budget.admit(i)
            records.append(st.pack_witness(a, to_witness(frame, epoch, i, int(R[i]), res, a.DB)))
            self.work.append(int(res.W + res.WQ))
            cnt[st.PC["req_r1" if R[i] == 1 else "req_r2"]] += 1
            cnt[st.PC["stop0"] + int(res.tq)] += 1
            cnt[st.PC["W"]] += int(res.W)
            cnt[st.PC["WQ"]] += int(res.WQ)
            cnt[st.PC["refused"]] += int(res.r_claim == 0)
            cnt[st.PC["rescue"]] += int(res.rescue)
        records.append(st.end_record(a, frame, epoch))
        self.work.append(0)
        return records

    def frame(self, packet: list[int], payload: PayloadBuffer, retired: int = 0, now=None):
        """One frame from the producer's packet with its number (``stream.tap``): (evidence packet or None, witness records),
        after the payload rows have been written into the frame's slot of the payload buffer.

        ``retired`` is the number of frames that have left the gate. With NONREUSE frames in flight the frame window is
        closed: nothing is taken and the result is None. A frame that has left already is read to its end and nothing
        is computed for it. ``now`` is the number of frames that have left when the trunk is through (the producer looks a
        second time before it certifies); without it nothing has changed since."""
        c, a = self.c, self.c.a
        number = packet[1]
        if number - retired >= a.NONREUSE:
            return None
        frame, epoch, zB, H = st.unpack_frame(a, [packet[0], *packet[2:]], c.ncls)
        self.admitted = number + 1
        gone = retired > number and self.skip
        evidence = None
        if not gone:                                    # the trunk works while the base engine does: no one knows z_B yet
            ev = trunk(c, H, frame, epoch)
            payload.write(ev, frame)                    # the rows, before anything names the frame
            evidence = st.pack_evidence(a, ev)
        gone = gone or (now is not None and now > number and self.skip)
        self.counters[st.PC["frames"]] += 1
        if policy.exit_test(c, zB):
            self.counters[st.PC["exit"]] += 1
            return evidence, []
        if gone:
            self.counters[st.PC["skipped"]] += 1
            return evidence, []
        return evidence, self.certify(frame, epoch, zB, ev)


class CheckerIP:
    """Trusted gate: checker, Graph Commit Table, replay, messages, shadow state and the single Commit.
    Packets are whole lists here; the C++ top level assembles them word by word."""

    def __init__(self, c: Contract):
        self.c = c
        self.checker = Checker(c)
        self.recent: list[int] = []                 # the headers of the last frames
        self.pending: list[int] | None = None       # a record taken from the queue and not yet dealt with
        self.counters = [0] * st.CC_COUNT

    def left(self, evidence: list[int], heads: list[int] | None = None) -> bool:
        """True for a whole evidence packet of one of the last frames: every frame that exits leaves one behind, and
        nobody asks for it. It is thrown away and not counted."""
        heads = self.recent if heads is None else heads
        return len(evidence) == st.sizes(self.c.a, self.c.ncls)["evidence"] and any(((h ^ evidence[0]) & 0x0FFFFFFF) == 0 for h in heads)

    def steps(self, base: list[int], *, fault_in: bool = False):
        """One frame as a generator: what the checker IP asks of its surroundings, in order, and what it does
        with the answers. It returns the output packet; ``frame`` below drives it without a clock.

            ("deadline",)                          -> expired; a look at the deadline timer: when the base packet is
                 here, before every replay, and as the last thing before the Commit (DeadlineOK of Eq. 2)
            ("poll", want_evidence, want_record)   -> (expired, evidence packet or None, record or None)
                 one look at the deadline timer and the two streams; a packet is handed over when complete
            ("idle",)                              -> True if time has passed and more may come, False if not
                 nothing arrived in the last poll
            ("checked", verdict)                   -> ignored; a witness record has been checked
            ("row", frame, j)                      -> (payload row, CRC, owner, row epoch, row frame ID)
                 row j of this frame through the read port of the payload buffer
            ("message", d)                         -> ignored; the rows of destination d have been read, its replay
                 checks and its message into shadow state follow
            ("settle",)                            -> ignored; Adm_C, the correction and its range follow
        """
        c, a, cnt = self.c, self.c.a, self.counters
        size = st.sizes(a, c.ncls)
        frame, epoch, zB = st.unpack_base(a, base)
        id_ok = frame not in [st.head_fields(a, h)[0] for h in self.recent]
        before = self.recent
        self.recent = (self.recent + [st.head_word(a, frame, epoch)])[-a.NONREUSE:]
        exits = policy.exit_test(c, zB)
        cnt[st.CC["frames"]] += 1
        cnt[st.CC["id_reuse"]] += int(not id_ok)
        flags = st.OF_ADM | st.OF_REPLAY | st.OF_RANGE | st.OF_DEADLINE | st.OF_CHECKER
        z = zB
        if exits:
            cnt[st.CC["exit"]] += 1
            flags |= st.OF_EXIT
        else:
            fault, N = fault_in or not id_ok, a.N
            stalled = bool((yield ("deadline",)))       # it may have waited behind others until its deadline passed
            if not stalled:
                R = policy.requests(c, zB)
                self.checker.begin_frame(frame, epoch, zB, fault=fault)
                gct = GCT(self.checker.verify_token, frame, epoch)
                ev = Evidence(np.zeros((N, a.DS), dtype=np.int64), np.zeros((N, a.DS), dtype=np.int64),
                              np.zeros((N, a.DC), dtype=np.int64), frame, epoch, np.full(N, -1, dtype=np.int64),
                              np.full(N, -1, dtype=np.int64), np.full(N, -1, dtype=np.int64), np.full(N, -1, dtype=np.int64))
                have, ended, taken, due, fetched = False, False, 0, None, set()
            while not stalled and (due is not None or not (have and (ended or taken >= size["max_records"]))):
                if due is not None:                     # replay: the rows of the entry, and no others, each once
                    if (yield ("deadline",)):
                        stalled = True
                        break
                    for j in gct.entries[due].members:
                        if 0 <= j < N and j not in fetched:
                            ev.P[j], ev.row_crc[j], ev.row_id[j], ev.row_epoch[j], ev.row_frame[j] = yield ("row", frame, j)
                            fetched.add(j)
                            cnt[st.CC["rows"]] += 1
                    yield ("message", due)
                    due = None
                    continue
                expired, p, record = yield ("poll", not have, self.pending is None)
                if expired:                             # past T_max nothing more is taken
                    stalled = True
                    break
                progress = False
                if not have and p is not None:
                    progress = True
                    ok = len(p) == size["evidence"] and st.head_is(a, p[0], frame, epoch)
                    if ok:                              # canonical evidence holds q10 words only
                        _, _, q, k = st.unpack_evidence(a, p)
                        ok = min(int(q.min()), int(k.min())) >= -a.XBAR and max(int(q.max()), int(k.max())) < a.XBAR
                    if ok:
                        have, ev.q, ev.k = True, q, k
                    elif not self.left(p, before):
                        cnt[st.CC["dropped"]] += 1
                if self.pending is None and record is not None:
                    self.pending = record
                if self.pending is not None:
                    p = self.pending
                    if len(p) != size["witness"] or not st.head_is(a, p[0], frame, epoch):
                        cnt[st.CC["dropped"]] += 1      # cut short, too long, or of another frame
                        self.pending, progress = None, True
                    elif have:
                        self.pending, progress = None, True
                        taken += 1
                        if st.head_fields(a, p[0])[2] == st.WK_END:
                            ended = True
                        else:
                            v = self.checker.check(ev, st.unpack_witness(a, p), sealed=st.sealed(p))
                            cnt[st.CC["reason0"] + st.REASONS.index(v.reason)] += 1
                            if v.grant is not None and gct.allocate(v.grant):
                                cnt[st.CC["grants"]] += 1
                                cnt[st.CC["rescues"]] += int(v.grant.rescue)
                                due = v.grant.dest
                            yield ("checked", v)
                    # else: a record of this frame waits for its evidence
                if not progress and not (yield ("idle",)):
                    stalled = True
                    break
            if stalled:
                o = Gate(c).retire_base(zB, checker_fault=fault)
            else:
                yield ("settle",)
                late = bool((yield ("deadline",)))      # DeadlineOK itself: only the decision and the output come after
                o = Gate(c).commit(zB, R, gct, ev, cycles=c.t_max + 1 if late else 0, checker_fault=fault)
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

    def frame(self, base: list[int], evidence: deque, witness: deque, payload: PayloadBuffer, *,
              deadline_expired: bool = False, fault_in: bool = False) -> list[int]:
        """Serve one frame without a clock. An empty queue is a producer that stays silent until the deadline;
        ``deadline_expired`` is the timer's answer whenever the frame looks at it. While the gate is idle, before the frame and
        after it, evidence of frames that have left is thrown away."""
        def idle() -> None:
            while evidence and self.left(evidence[0]):
                evidence.popleft()

        idle()
        steps = self.steps(base, fault_in=fault_in)
        answer = None
        while True:
            try:
                ask = steps.send(answer)
            except StopIteration as done:
                idle()
                return done.value
            if ask[0] == "poll":
                answer = (True, None, None) if deadline_expired else (
                    False, evidence.popleft() if ask[1] and evidence else None, witness.popleft() if ask[2] and witness else None)
            elif ask[0] == "idle":
                answer = False                          # no clock: what has not come will not come
            elif ask[0] == "deadline":
                answer = deadline_expired
            elif ask[0] == "row":
                answer = payload.read_row(ask[1], ask[2])
            else:
                answer = None


class PL:
    """The two IPs, the payload buffer and the queues, wired as in the block design.

    ``offer`` puts a frame packet at the producer's port, ``produce`` lets the producer IP take the next one
    if its frame window is open, ``serve`` lets the checker IP retire one frame. ``frame`` does all three for
    one frame and returns its output packet."""

    def __init__(self, c: Contract, scheduler: str = "gap", slack: int | None = None):
        self.c = c
        self.producer = ProducerIP(c, scheduler, slack)
        self.checker = CheckerIP(c)
        self.payload = PayloadBuffer(c)
        self.frames: deque = deque()                    # frame packets waiting at the producer's port
        self.evidence: deque = deque()
        self.witness: deque = deque()
        self.retired = 0                                # output packets so far: the count of the deadline timer
        self.offered = 0                                # frame packets so far: the count of the tap

    def offer(self, packet: list[int]) -> None:
        """A frame packet arrives at the tap in front of the producer."""
        self.frames.append(st.tap(packet, self.offered))
        self.offered += 1

    def produce(self) -> bool:
        """The producer IP takes the next frame packet, if there is one and its frame window is open; what it
        sends goes into the two queues and the payload buffer. True when a packet was taken."""
        if not self.frames:
            return False
        got = self.producer.frame(self.frames[0], self.payload, self.retired)
        if got is None:
            return False
        self.frames.popleft()
        evidence, records = got
        if evidence is not None:
            self.evidence.append(evidence)
        self.witness.extend(records)
        return True

    def serve(self, base: list[int], *, deadline_expired: bool = False, fault_in: bool = False) -> list[int]:
        """The checker IP retires one frame."""
        out = self.checker.frame(base, self.evidence, self.witness, self.payload, deadline_expired=deadline_expired,
                                 fault_in=fault_in)
        self.retired += 1
        return out

    def frame(self, base: list[int], packet: list[int], *, deadline_expired: bool = False, fault_in: bool = False) -> list[int]:
        self.offer(packet)
        while self.produce():                           # the producer runs as far ahead as its window allows
            pass
        return self.serve(base, deadline_expired=deadline_expired, fault_in=fault_in)
