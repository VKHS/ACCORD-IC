"""Cycle-level bench around the RTL of the relation-path shell (hw/rtl/accord_pl_shell.v), for cocotb.

What is RTL and what is a model:

    RTL (simulated by Icarus Verilog)   the shell: the four stream queues, the payload buffer, the deadline
                                        timer and the probe, exactly as the block design instantiates it
    timed models (this file)            the producer IP and the checker IP, and the PS with its DMA channels
                                        and its AXI4-Lite master

The two IP models take every decision from the integer reference (accord.pl: ``ProducerIP`` and the step
generator of ``CheckerIP``), so what they send and conclude is what the C++ top levels send and conclude
(tests/test_stream.py compares the two word for word). What this file adds is the pins and the clock: every
stream word is a valid/ready handshake with the shell, every payload word a memory access through port A or
port B, and the deadline is the ``expired`` pin of the RTL timer.

The time the IPs take is an ASSUMPTION, collected in ``Timing``: one cycle per stream or memory word, and the
cycle costs of the contract's functional model for the work in between. None of it is an HLS report or a
measurement, and no cycle count of this bench is a statement about the latency of the hardware; hw/path runs the
two IPs as generated RTL and counts their cycles. What this bench establishes holds for any timing: what the
shell does with the handshakes it is given. ``jitter`` tests that: it adds random delays to every step of the two
IPs and random gaps to their streams.
"""
from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.task import resume
from cocotb.triggers import ClockCycles, Event, RisingEdge
from cocotb.utils import get_sim_time

from accord import shell, stream as st
from accord.contract import Contract
from accord.driver import AccordDriver
from accord.pl import CheckerIP, ProducerIP
from accord.regmap import RegMap
from accord.virtual import REGMAP, IpRegisters

PERIOD_NS = 5                                           # 200 MHz


@dataclass(frozen=True)
class Timing:
    """Assumed cycle costs of the two IPs (see the module text). Streams and memory ports move one word per
    cycle; these are the costs of the work between the words."""
    trunk: int          # integer trunk of the producer, per frame
    plane: int          # per residual plane the producer fetches (contract cost_plane)
    checker: int        # per witness record the checker checks (cost_checker)
    replay: int         # per replayed row, after its words are read (cost_replay)
    commit: int         # messages, shadow state, correction and range before the Commit (cost_commit)

    @classmethod
    def of(cls, c: Contract) -> "Timing":
        """The contract's functional cost fields, and one cycle per lattice entry for the trunk."""
        return cls(trunk=c.a.N * c.a.D, plane=c.cost_plane, checker=c.cost_checker, replay=c.cost_replay, commit=c.cost_commit)


class Source:
    """Drives an AXI4-Stream slave port of the shell: a word stays until it is taken."""

    def __init__(self, bench, prefix: str):
        d = bench.dut
        self.b = bench
        self.data, self.last = getattr(d, prefix + "_tdata"), getattr(d, prefix + "_tlast")
        self.valid, self.ready = getattr(d, prefix + "_tvalid"), getattr(d, prefix + "_tready")
        self.valid.value = 0
        self.data.value = 0
        self.last.value = 0
        self.stalled = 0                                # cycles a word waited for tready
        self.beats: list[int] = []                      # cycle of every word handed over

    async def send(self, words, last: bool = True, gap=None) -> int:
        """Send the words, TLAST on the final one if ``last``. Returns the cycle of the first handshake."""
        first = None
        for i, w in enumerate(words):
            if gap is not None:
                for _ in range(gap()):
                    await self.b.edge
            self.data.value = int(w) & 0xFFFFFFFF
            self.last.value = int(last and i == len(words) - 1)
            self.valid.value = 1
            while True:
                await self.b.edge
                if int(self.ready.value):
                    break
                self.stalled += 1
            self.valid.value = 0
            self.beats.append(self.b.now())
            if first is None:
                first = self.b.now()
        return first


class Sink:
    """Takes words from an AXI4-Stream master port of the shell."""

    def __init__(self, bench, prefix: str):
        d = bench.dut
        self.b = bench
        self.data, self.last = getattr(d, prefix + "_tdata"), getattr(d, prefix + "_tlast")
        self.valid, self.ready = getattr(d, prefix + "_tvalid"), getattr(d, prefix + "_tready")
        self.ready.value = 0
        self.beats: list[int] = []                      # cycle of every word taken

    async def word(self, hold=None):
        """The next word and its TLAST. ``hold()`` true keeps tready low for that cycle."""
        while True:
            self.ready.value = 0 if (hold is not None and hold()) else 1
            await self.b.edge
            if int(self.ready.value) and int(self.valid.value):
                w, last = int(self.data.value), int(self.last.value)
                self.ready.value = 0
                self.beats.append(self.b.now())
                return w, last


class Rows:
    """Stands where the payload buffer stands for accord.pl.ProducerIP: collects the rows of one frame, which
    the timed producer then writes through port A."""

    def __init__(self, a):
        self.a, self.writes = a, []

    def write(self, ev, frame: int) -> None:
        for j in range(self.a.N):
            self.writes.append((st.payload_at(self.a, frame, j), st.pack_payload_row(self.a, ev, j)))


class Ps:
    """The PS: two DMA send channels, one receive channel, and the AXI4-Lite master that reads the probe."""

    def __init__(self, bench):
        self.b = bench
        self.base = Source(bench, "s_base")
        self.out = Sink(bench, "m_out")
        self.frames: deque = deque()                    # frame packets the producer's DMA channel holds
        self.headers: list[int] = []                    # cycle in which the header word of each base packet entered
        self.hold_out = None                            # callable: keep m_out_tready low in this cycle
        self.gap = None                                 # callable: idle cycles before a base word
        d = bench.dut
        for s in ("awaddr", "awvalid", "wdata", "wstrb", "wvalid", "bready", "araddr", "arvalid", "rready"):
            getattr(d, "s_axi_" + s).value = 0

    async def send_base(self, packets) -> None:
        """One DMA transfer: the base packets back to back, TLAST on the last word of the transfer."""
        for n, p in enumerate(packets):
            self.headers.append(await self.base.send(p, last=n == len(packets) - 1, gap=self.gap))

    def offer_frames(self, packets) -> None:
        """One DMA transfer to the producer IP: the packets wait at its port until it takes them."""
        self.frames.extend(list(p) for p in packets)

    async def receive(self, n: int) -> list[list[int]]:
        """n output packets, and where TLAST was seen (``self.tlast``: index of the packet it closed)."""
        size, got, self.tlast = self.b.size["out"], [], []
        for k in range(n):
            words = []
            for i in range(size):
                w, last = await self.out.word(self.hold_out)
                words.append(w)
                if last:
                    self.tlast.append((k, i))
            got.append(words)
        return got

    async def read(self, addr: int) -> int:
        d = self.b.dut
        d.s_axi_araddr.value = addr
        d.s_axi_arvalid.value = 1
        d.s_axi_rready.value = 1
        while True:
            await self.b.edge
            if int(d.s_axi_arready.value):
                break
        d.s_axi_arvalid.value = 0
        while True:
            await self.b.edge
            if int(d.s_axi_rvalid.value):
                word = int(d.s_axi_rdata.value)
                break
        d.s_axi_rready.value = 0
        return word

    async def write(self, addr: int, word: int) -> None:
        d = self.b.dut
        d.s_axi_awaddr.value = addr
        d.s_axi_wdata.value = word
        d.s_axi_wstrb.value = 15
        d.s_axi_awvalid.value = 1
        d.s_axi_wvalid.value = 1
        d.s_axi_bready.value = 1
        while True:
            await self.b.edge
            if int(d.s_axi_awready.value):
                break
        d.s_axi_awvalid.value = 0
        d.s_axi_wvalid.value = 0
        while True:
            await self.b.edge
            if int(d.s_axi_bvalid.value):
                break
        d.s_axi_bready.value = 0

    async def probe(self) -> dict:
        """The probe's registers, read over AXI4-Lite."""
        words = {}
        for off in list(shell.PROBE.values()) + [shell.PROBE_HIST + 4 * k for k in range(shell.PROBE_BINS)]:
            words[off] = await self.read(off)
        return shell.read_probe(words.__getitem__)


class Producer:
    """Timed model of the producer IP (speculative layer)."""

    def __init__(self, bench):
        self.b, self.ip = bench, ProducerIP(bench.c, skip=bench.skip)
        self.evidence, self.witness = Source(bench, "s_evidence"), Source(bench, "s_witness")
        self.alive = True                               # False: takes no frame (a producer that has stopped)
        self.trunk_extra: dict = {}                     # frame ID -> extra trunk cycles
        self.tamper = None                              # (frame ID, records) -> records put on the wire
        self.after_rows = None                          # coroutine function(frame ID), run after the payload rows
        self.widest = 0                                 # most frames taken and not yet retired
        self.writes: dict = {}                          # cycle -> word address written through port A
        d = bench.dut
        for s in ("pa_addr", "pa_en", "pa_we", "pa_din"):
            getattr(d, s).value = 0

    async def run(self) -> None:
        b, d, a, t = self.b, self.b.dut, self.b.a, self.b.t
        while True:
            # the frame window: no frame is taken while NONREUSE frames have been taken and not retired
            while not (self.alive and b.ps.frames and self.ip.admitted - int(d.retired.value) < a.NONREUSE):
                await b.edge
            packet = b.ps.frames.popleft()
            t0 = b.now()
            await b.wait(len(packet) + b.delay(400))    # the frame packet from the DMA, a word per cycle
            rows, skipped = Rows(a), self.ip.counters[st.PC["skipped"]]
            got = self.ip.frame(packet, rows, int(d.retired.value))
            assert got is not None
            self.widest = max(self.widest, self.ip.admitted - int(d.retired.value))
            frame = st.head_fields(a, packet[0])[0]
            b.event("frame packet", frame, t0)
            evidence, records = got
            if evidence is None:                        # the frame exits, or has left the gate: nothing is produced
                if self.ip.counters[st.PC["skipped"]] > skipped:
                    b.event("skipped", frame, t0)
                continue
            work = list(self.ip.work)
            if self.tamper is not None:
                records = self.tamper(frame, records)
            t0 = b.now()
            b.event("trunk start", frame, t0)
            await b.wait(t.trunk + self.trunk_extra.get(frame, 0) + b.delay(3000))
            b.event("trunk", frame, t0)
            t0 = b.now()                                # the payload rows through the write port
            d.pa_en.value = 1
            d.pa_we.value = 15
            for at, words in rows.writes:
                for i, w in enumerate(words):
                    d.pa_addr.value = 4 * (at + i)
                    d.pa_din.value = w
                    await b.edge
                    self.writes[b.now()] = at + i
            d.pa_en.value = 0
            d.pa_we.value = 0
            b.event("payload rows", frame, t0)
            if self.after_rows is not None:
                await self.after_rows(frame)
            t0 = b.now()
            await self.evidence.send(evidence, gap=b.gap)
            b.event("evidence", frame, t0)
            t0 = b.now()
            for rec, planes in zip(records, work + [0] * len(records)):
                await b.wait(t.plane * planes + b.delay(30))
                await self.witness.send(rec, gap=b.gap)
            b.event("witness records", frame, t0)


class Checker:
    """Timed model of the checker IP (trusted gate): accord.pl.CheckerIP.steps, answered at the pins."""

    def __init__(self, bench):
        self.b, self.ip = bench, CheckerIP(bench.c)
        self.base, self.out = Sink(bench, "m_base"), Source(bench, "s_out")
        self.burst, self.out_count = 1, 0
        self.fault_in = False
        self.ebuf: list[int] = []                       # packets being assembled; they outlive a frame
        self.wbuf: list[int] = []
        self.expired_seen = False
        self.rows: list = []                            # (frame ID, row) of every row read through port B
        self.reads: dict = {}                           # cycle -> word address read through port B
        self.evidence_beats: list[int] = []             # cycle of every word taken from the evidence queue
        self.witness_beats: list[int] = []              # ... and from the witness queue
        self.retired: list[int] = []                    # cycle of the last output word of each frame
        self.looked: list = []                          # cycle of the last look at the timer, the one of the Commit
                                                        # (None: the frame did not get there)
        d = bench.dut
        for s in ("m_evidence_tready", "m_witness_tready", "pb_addr", "pb_en"):
            getattr(d, s).value = 0

    async def poll(self, want_evidence: bool, want_record: bool):
        d = self.b.dut
        if self.expired_seen:
            return True, None, None
        await self.b.wait(self.b.delay(2))
        d.m_evidence_tready.value = int(want_evidence)
        d.m_witness_tready.value = int(want_record)
        await self.b.edge
        evidence = record = None
        if want_evidence and int(d.m_evidence_tvalid.value):
            self.evidence_beats.append(self.b.now())
            self.ebuf.append(int(d.m_evidence_tdata.value))
            if int(d.m_evidence_tlast.value):
                evidence, self.ebuf = self.ebuf, []
        if want_record and int(d.m_witness_tvalid.value):
            self.witness_beats.append(self.b.now())
            self.wbuf.append(int(d.m_witness_tdata.value))
            if int(d.m_witness_tlast.value):
                record, self.wbuf = self.wbuf, []
        d.m_evidence_tready.value = 0
        d.m_witness_tready.value = 0
        self.expired_seen = bool(int(d.expired.value))
        return False, evidence, record

    async def row(self, frame: int, j: int):
        """Row j of this frame through the read port: an address per cycle, the word a cycle later."""
        b, d, a = self.b, self.b.dut, self.b.a
        at, n, words = st.payload_at(a, frame, j), b.size["payload_row"], []
        for i in range(n + 1):
            d.pb_en.value = int(i < n)
            d.pb_addr.value = 4 * (at + min(i, n - 1))
            await b.edge
            if i < n:
                self.reads[b.now()] = at + i
            if i > 0:
                words.append(int(d.pb_dout.value))
        d.pb_en.value = 0
        self.rows.append((frame, j))
        await b.wait(b.t.replay + b.delay(10))
        return st.unpack_payload_row(a, words)

    async def run(self) -> None:
        b, d, a = self.b, self.b.dut, self.b.a
        while True:
            base = [(await self.base.word())[0]]
            t0 = b.now() - 1
            base += [(await self.base.word())[0] for _ in range(b.size["base"] - 1)]
            frame = st.head_fields(a, base[0])[0]
            b.event("base packet", frame, t0)
            self.expired_seen = bool(int(d.expired.value))
            steps, answer, look, phase = self.ip.steps(base, fault_in=self.fault_in), None, None, b.now()
            stage = None                                # serving, replay, settled: how far the frame has come
            while True:
                try:
                    ask = steps.send(answer)
                except StopIteration as done:
                    out = done.value
                    if stage in ("serving", "replay"):  # the frame stopped at its deadline
                        b.event("wait to the deadline", frame, phase)
                    break
                kind, answer = ask[0], None
                if kind == "poll":
                    stage = "serving"
                    answer = await self.poll(ask[1], ask[2])
                elif kind == "idle":
                    answer = True                       # a cycle has passed; the timer ends the wait
                elif kind == "checked":
                    await b.wait(b.t.checker + b.delay(20))
                elif kind == "deadline":
                    answer = bool(int(d.expired.value))
                    if stage == "serving":              # every record is in: the first look of the replay stage
                        b.event("evidence and records", frame, phase)
                        stage, phase = "replay", b.now()
                    elif stage == "settled":            # the look that decides the Commit
                        look = b.now()
                elif kind == "row":
                    answer = await self.row(ask[1], ask[2])
                elif kind == "settle":
                    b.event("replay", frame, phase)
                    stage, phase = "settled", b.now()
                    await b.wait(b.t.commit + b.delay(40))
                    b.event("commit", frame, phase)
            self.looked.append(look)
            self.out_count += 1
            close = self.out_count >= self.burst        # TLAST closes every burst-th output packet
            if close:
                self.out_count = 0
            t0 = b.now()
            await self.out.send(out, last=close, gap=b.gap)
            self.retired.append(b.now())
            b.event("output packet", frame, t0)
            b.done.set()


class Bench:
    """The shell with the PS and the two IP models around it. ``jitter`` adds random delays to the steps of the
    IPs and random gaps to their streams; ``skip=False`` gives a producer without the rule for frames that have
    already left the gate (accord.pl.ProducerIP), for comparison."""

    def __init__(self, dut, c: Contract, timing: Timing | None = None, seed: int = 1, jitter: bool = False, skip: bool = True):
        self.dut, self.c, self.a, self.skip = dut, c, c.a, skip
        self.size = st.sizes(c.a, c.ncls)
        self.t = timing or Timing.of(c)
        self.rng = random.Random(seed)
        self.jitter = jitter
        self.gap = (lambda: self.rng.choice((0, 0, 0, 1, 3))) if jitter else None      # idle cycles before a stream word
        self.edge = RisingEdge(dut.clk)
        self.zero = 0
        self.events: list = []                          # (what, frame ID, first cycle, last cycle)
        self.trace: list = []
        self.done = Event()
        self.params = {k: int(getattr(dut, k).value) for k in shell.parameters(c)}

    def now(self) -> int:
        """Cycles since the end of reset."""
        return int(get_sim_time("ns")) // PERIOD_NS - self.zero

    def delay(self, most: int) -> int:
        """A random number of extra cycles up to ``most`` with jitter, else none."""
        return self.rng.randint(0, most) if self.jitter else 0

    async def wait(self, cycles: int) -> None:
        if cycles > 0:
            await ClockCycles(self.dut.clk, cycles)

    def event(self, what: str, frame: int, since: int) -> None:
        self.events.append((what, int(frame), int(since), self.now()))

    async def start(self, trace_step: int = 0) -> None:
        d = self.dut
        cocotb.start_soon(Clock(d.clk, PERIOD_NS, unit="ns").start())
        d.rst_n.value = 0
        self.ps, self.producer, self.checker = Ps(self), Producer(self), Checker(self)
        await ClockCycles(d.clk, 4)
        d.rst_n.value = 1
        await self.edge
        self.zero = int(get_sim_time("ns")) // PERIOD_NS
        cocotb.start_soon(self.producer.run())
        cocotb.start_soon(self.checker.run())
        if trace_step:
            cocotb.start_soon(self.sample(trace_step))

    async def sample(self, step: int) -> None:
        """Every ``step`` cycles: occupancy of the four queues, frames in the system, age of the oldest frame,
        ``expired``, and how far the producer is ahead of retirement."""
        d = self.dut
        fifos = [d.base_fifo.occupancy, d.evidence_fifo.occupancy, d.witness_fifo.occupancy, d.out_fifo.occupancy]
        while True:
            await ClockCycles(d.clk, step)
            self.trace.append([self.now()] + [int(f.value) for f in fifos]
                              + [int(d.deadline_timer.frames.value), int(d.deadline_timer.elapsed.value), int(d.expired.value),
                                 self.producer.ip.admitted - int(d.retired.value)])

    async def serve(self, base_packets, frame_packets, receive: bool = True):
        """One burst as the PS driver sends it: the base packets, the frame packets, and the output packets
        back. Returns the output packets."""
        self.checker.burst = len(base_packets)
        self.ps.offer_frames(frame_packets)
        send = cocotb.start_soon(self.ps.send_base(base_packets))
        out = await self.ps.receive(len(base_packets)) if receive else None
        await send
        return out

    def peaks(self) -> dict:
        """Most words each queue held at once, counted at the pins of the shell: words handed in minus words
        taken out. This uses no signal inside the shell, so it checks the occupancy the shell reports."""
        pins = {"base": (self.ps.base.beats, self.checker.base.beats), "out": (self.checker.out.beats, self.ps.out.beats),
                "evidence": (self.producer.evidence.beats, self.checker.evidence_beats),
                "witness": (self.producer.witness.beats, self.checker.witness_beats)}
        out = {}
        for q, (put, got) in pins.items():
            put, got = np.array(put, dtype=np.int64), np.array(got, dtype=np.int64)
            out[q] = int((np.arange(1, len(put) + 1) - np.searchsorted(got, put, side="right")).max()) if len(put) else 0
        return out

    def collisions(self) -> list:
        """Cycles in which port B read a word that port A wrote in the same cycle."""
        return sorted(k for k, at in self.checker.reads.items() if self.producer.writes.get(k) == at)

    def ages(self) -> list[int]:
        """Cycles each retired frame spent in the system, as the RTL timer counts them: from the cycle after
        the header word of its base packet entered the Base FIFO to the last word of its output packet."""
        return [r - h - 1 for h, r in zip(self.ps.headers, self.checker.retired)]


class SimBoard:
    """The calls of a PYNQ overlay that accord.driver.AccordDriver uses, answered by the bench.

    The driver is ordinary blocking code. It runs in a thread of its own (``cocotb.task.bridge``), and each of
    its calls that needs simulated time comes back into the simulation (``cocotb.task.resume``): a DMA
    transfer starts the PS model of the bench, ``wait`` returns when the transfer is over, and a read of the
    probe is an AXI4-Lite read at the pins of the shell. The control registers of the two IPs are inside the
    IPs, so they are registers of the two models (accord.virtual.IpRegisters)."""

    def __init__(self, bench: Bench):
        self.b = bench
        self.regs = {"producer": IpRegisters("producer", bench.producer.ip),
                     "checker": IpRegisters("checker", bench.checker.ip, bench.checker)}
        self.tasks: dict = {}
        self.transfers: list = []

    class Channel:
        def __init__(self, board, name: str):
            self.board, self.name = board, name

        def transfer(self, buf) -> None:
            self.board._begin(self.name, buf)

        def wait(self) -> None:
            self.board._join(self.name)

    class Probe:
        def __init__(self, board):
            self.board = board

        def read(self, addr: int) -> int:
            return self.board._read(addr)

        def write(self, addr: int, word: int) -> None:
            self.board._write(addr, word)

    @staticmethod
    def allocate(shape, dtype):
        return np.zeros(shape, dtype=dtype)

    async def _receive(self, buf) -> None:
        for i in range(len(buf)):                       # an AXI DMA ends a receive transfer at TLAST
            buf[i], last = await self.b.ps.out.word(self.b.ps.hold_out)
            if last:
                break

    async def _taken(self, upto: int) -> None:
        while self.b.producer.ip.admitted < upto:       # the transfer is over when the producer has taken the packets
            await self.b.edge

    @resume
    async def _begin(self, name: str, buf) -> None:
        b, words = self.b, [int(w) for w in buf]
        self.transfers.append((name, len(words)))
        if name == "out":
            self.tasks[name] = cocotb.start_soon(self._receive(buf))
        elif name == "base":
            n = b.size["base"]
            self.tasks[name] = cocotb.start_soon(b.ps.send_base([words[k:k + n] for k in range(0, len(words), n)]))
        else:
            n = b.size["frame"]
            b.ps.offer_frames([words[k:k + n] for k in range(0, len(words), n)])
            self.tasks[name] = cocotb.start_soon(self._taken(b.producer.ip.admitted + len(b.ps.frames)))

    @resume
    async def _join(self, name: str) -> None:
        await self.tasks[name]

    @resume
    async def _read(self, addr: int) -> int:
        return await self.b.ps.read(addr)

    @resume
    async def _write(self, addr: int, word: int) -> None:
        await self.b.ps.write(addr, word)

    def driver(self, **kw) -> AccordDriver:
        return AccordDriver(self.b.c, send_base=self.Channel(self, "base"), send_frame=self.Channel(self, "frame"),
                            recv_out=self.Channel(self, "out"), allocate=self.allocate,
                            producer=RegMap(self.regs["producer"], REGMAP["producer"]),
                            checker=RegMap(self.regs["checker"], REGMAP["checker"]), shell=self.Probe(self), **kw)
