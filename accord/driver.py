"""PS side: DMA and control. In the paper (Sec. 7) inference runs in the PL at 200 MHz and "the PS only does DMA
and control".

The driver starts the two IPs once, streams frames in through DMA channels, reads the output packets back
and reads the counters the IPs keep and the probe of the shell. It never touches a witness, a grant or a payload row: those exist only
in the PL.

Per burst of F frames it makes three DMA transfers:

    base channel       F base packets (frame ID, epoch, z_B) into the Base FIFO of the checker IP
    producer channel   F frame packets (a copy of the base packet, then the lattice) into the producer IP
    output channel     F output packets back; the checker IP sets TLAST on the F-th one (its ``burst``
                       register), so the receive transfer ends exactly with the burst

The base channel shares nothing with the producer channel: if the producer stops, the base packets still
reach the checker IP, which retires their base logits at the deadline.

A frame's deadline counts from the cycle its base packet enters the Base FIFO, and a burst enters it as fast as
the DMA sends. With a PL that needs a frame interval of a third of the deadline, the later frames of a long burst
would wait past their deadline and retire their base logits. ``pace`` sizes the bursts so that none does.

Two overlays use it:

    relation-path overlay   the PS streams the base logits and the lattice of every frame; the Stable Base
                            Engine is not in the bitstream. This is the overlay hw/pl/accord_overlay.tcl builds.
    full overlay            the PS streams images; the FINN-built base engine in the PL produces the lattice
                            and the base logits.

``AccordDriver`` works with anything that offers the PYNQ calls it uses: DMA channels with ``transfer`` and
``wait``, buffers from ``allocate``, and MMIO objects with ``read`` and ``write``. tests/test_driver.py gives it
a software PL (accord.pl) behind those calls.
"""
from __future__ import annotations

import numpy as np

from . import shell as sh
from . import stream as st
from .contract import Contract
from .regmap import RegMap

SCHEDULERS = {"gap": 0, "level": 1}


class AccordDriver:
    def __init__(self, c: Contract, *, send_base, send_frame, recv_out, allocate, producer: RegMap | None = None,
                 checker: RegMap | None = None, shell=None, epoch: int = 0, burst_max: int | None = None):
        self.c, self.a = c, c.a
        self.size = st.sizes(c.a, c.ncls)
        self.send_base, self.send_frame, self.recv_out = send_base, send_frame, recv_out
        self.allocate = allocate
        self.producer, self.checker = producer, checker
        self.shell = shell                              # MMIO of the shell's probe, if the PS can reach it
        self.burst_max = burst_max                      # frames per burst at most; None: a call to infer is one burst
        self.sent = 0                                   # frames sent since the counters were read at the start
        self.counted: dict = {id(ip): 0 for ip in (producer, checker) if ip is not None}     # what they read then
        self.settle_reads = 20000                       # reads after which a counter is taken as it is
        self.next_id = 0
        self.epoch = int(epoch) & 0xFFFF

    # ------------------------------------------------------------------ control
    def start(self, scheduler: str = "gap", slack: int = -1) -> None:
        """Write the scheduler and the slack and let both IPs restart themselves after every frame."""
        self.sent = 0
        for ip in (self.producer, self.checker):
            if ip is not None:
                self.counted[id(ip)] = ip.read_array("counters", 1)[0]
        if self.producer is not None:
            self.producer.write("scheduler", SCHEDULERS[scheduler])
            self.producer.write("slack", slack)
            self.producer.autostart()
        if self.checker is not None:
            self.checker.write("burst", 1)
            self.checker.autostart()

    def _settled(self, ip: RegMap, count: int) -> list[int]:
        """The counters of an IP once they include every frame this driver has sent since ``start``.

        An IP writes them when it is done with a frame, which is a little after the output packet has reached the
        PS, and the producer can be frames behind; it writes the count of frames, element 0, last. An IP that has
        stopped never gets there: after ``settle_reads`` reads the counters are returned as they are."""
        for _ in range(self.settle_reads):
            if (ip.read_array("counters", 1)[0] - self.counted[id(ip)]) & 0xFFFFFFFF >= self.sent:
                break
        return ip.read_array("counters", count)

    def counters(self) -> dict:
        """The counters of both IPs by name: the demand ledger and stopping depths of the producer, the
        outcomes and verdict reasons of the checker."""
        out = {}
        if self.producer is not None:
            raw = self._settled(self.producer, st.PC_COUNT)
            out["producer"] = {k: raw[i] for k, i in st.PC.items() if k != "stop0"}
            out["producer"]["stop_depth"] = raw[st.PC["stop0"]:st.PC["stop0"] + self.a.DB + 1]
        if self.checker is not None:
            raw = self._settled(self.checker, st.CC_COUNT)
            out["checker"] = {k: raw[i] for k, i in st.CC.items() if k != "reason0"}
            out["checker"]["reasons"] = dict(zip(st.REASONS, raw[st.CC["reason0"]:]))
        return out

    def pace(self, interval: int | None = None) -> int | None:
        """Size the bursts so that every frame of a burst is served before its deadline; returns and keeps the
        limit (``burst_max``, None for no limit).

        ``interval`` is the time the PL needs per frame, in cycles. Without it the driver reads it from the probe:
        the longest time a frame has spent in the system since the statistics were cleared. For frames that were
        served alone that is the time the PL needed, and it depends on the frame, so serve a few representative
        frames one at a time (``burst_max`` = 1) and then call ``pace()``."""
        if interval is None:
            if self.shell is None:
                raise RuntimeError("no frame interval given, and no probe to read it from")
            interval = sh.read_probe(self.shell.read)["max_age"]
        self.burst_max = sh.frames_in_time(self.c, interval)
        return self.burst_max

    def probe(self) -> dict | None:
        """The registers of the shell's probe (accord.shell): frames retired and in the system, how often the
        deadline expired, the time the last and the slowest frame spent in the system with a histogram of all
        of them, words written to and read from the payload buffer, and the occupancy of the four queues, now
        and at its highest. None when the driver was given no access to the probe."""
        return None if self.shell is None else sh.read_probe(self.shell.read)

    def clear_probe(self) -> None:
        """Clear the probe's statistics (the count of retired frames stays)."""
        if self.shell is not None:
            sh.clear_probe(self.shell.write)

    # ------------------------------------------------------------------ data
    def frame_id(self) -> tuple[int, int]:
        """(frame ID, epoch) of the next frame. The ID counts modulo 2**ID_BITS, so it never repeats within
        the non-reuse window; the epoch advances whenever the ID wraps, so the pair does not repeat for
        2**(ID_BITS + 16) frames and a packet left over from an earlier pass of the IDs is told apart."""
        fid, epoch = self.next_id, self.epoch
        self.next_id += 1
        if self.next_id == 1 << self.a.ID_BITS:
            self.next_id = 0
            self.epoch = (self.epoch + 1) & 0xFFFF
        return fid, epoch

    def infer(self, zB, H) -> list[dict]:
        """Serve frames: zB (F, classes) base logits and H (F, N, D) lattices, in one burst or in bursts of at
        most ``burst_max`` frames. Returns one dict per frame with the visible logits ``z`` and the flags of the
        output packet."""
        zB = np.asarray(zB, dtype=np.int64).reshape(-1, self.c.ncls)
        H = np.asarray(H, dtype=np.int64).reshape(len(zB), self.a.N, self.a.D)
        step = self.burst_max or max(len(zB), 1)
        return [r for lo in range(0, len(zB), step) for r in self._burst(zB[lo:lo + step], H[lo:lo + step])]

    def _burst(self, zB, H) -> list[dict]:
        F = len(zB)
        tags = [self.frame_id() for _ in range(F)]
        nb, nf, no = self.size["base"], self.size["frame"], self.size["out"]
        base = self.allocate(shape=(F * nb,), dtype=np.uint32)
        frames = self.allocate(shape=(F * nf,), dtype=np.uint32)
        out = self.allocate(shape=(F * no,), dtype=np.uint32)
        for f, (fid, epoch) in enumerate(tags):
            base[f * nb:(f + 1) * nb] = st.pack_base(self.a, fid, epoch, zB[f])
            frames[f * nf:(f + 1) * nf] = st.pack_frame(self.a, fid, epoch, zB[f], H[f])
        if self.checker is not None:
            self.checker.write("burst", F)             # TLAST on the F-th output packet ends the receive transfer
        self.sent += F
        self.recv_out.transfer(out)
        self.send_base.transfer(base)
        self.send_frame.transfer(frames)
        self.send_base.wait()
        self.send_frame.wait()
        self.recv_out.wait()
        res = []
        for f, (fid, epoch) in enumerate(tags):
            r = st.unpack_out(self.a, [int(w) for w in out[f * no:(f + 1) * no]])
            if (r["frame"], r["epoch"]) != (fid, epoch):
                raise RuntimeError(f"output packet {f} carries frame ID {r['frame']} in epoch {r['epoch']}, "
                                   f"expected {fid} in epoch {epoch}")
            res.append(r)
        return res


def from_overlay(c: Contract, overlay, regmaps: dict) -> AccordDriver:
    """Bind the driver to a loaded PYNQ overlay built by hw/pl/accord_overlay.tcl. ``regmaps`` holds the parsed
    register maps of the two IPs (accord.regmap.parse_hw_header)."""
    from pynq import allocate

    return AccordDriver(c, send_base=overlay.dma_base.sendchannel, send_frame=overlay.dma_producer.sendchannel,
                        recv_out=overlay.dma_base.recvchannel, allocate=allocate,
                        producer=RegMap(overlay.accord_producer.mmio, regmaps["producer"]),
                        checker=RegMap(overlay.accord_checker.mmio, regmaps["checker"]),
                        shell=overlay.shell.mmio if "shell" in overlay.ip_dict else None)
