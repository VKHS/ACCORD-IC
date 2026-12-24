"""A board without hardware: the PYNQ calls the PS driver uses, answered by the software PL (accord.pl).

``accord.driver.AccordDriver`` needs DMA channels with ``transfer`` and ``wait``, buffers from ``allocate``
and MMIO objects with ``read`` and ``write``. ``VirtualBoard`` offers these and puts the integer base engine and the model
of the two IPs, the payload buffer and the queues behind them, so the driver, the bring-up script
(hw/ultra96/bringup.py --virtual) and anything else written for the board run on a laptop with the same calls and the same
data.

    from accord.virtual import VirtualBoard
    board = VirtualBoard(contract, tables)              # tables: the integers of the base engine (accord.sbe.SBETables)
    drv = board.driver()
    drv.start()
    results = drv.classify(images)

Without ``tables`` the board is the relation path alone, and the PS plays the base engine: ``drv.infer(zB, H)``.

The virtual board has no clock: no frame meets its deadline or misses it, and there is no probe, whose
registers are counts of cycles. For behaviour over cycles the same driver runs on the simulated RTL: ``accord.rtl.SystemBoard``
at the streams of the accelerator, ``accord.ultra96.SimulatedUltra96`` at the ports of the PS. On the board it runs on the
overlay: ``accord.ultra96.Ultra96``.

``REGMAP`` is the register layout of the two IPs, the one hw/rtl/accord_ip_regs.v gives the IPs of the open HLS flow. It has
the form Vitis HLS gives an ``s_axilite`` interface (control at 0x00, scalars from 0x10, an array behind its base address);
the addresses of an IP that Vitis HLS has built come from its generated header (accord.regmap.parse_hw_header).
"""
from __future__ import annotations

import numpy as np

from . import sbe, shell as sh, stream as st
from .contract import Contract
from .driver import SCHEDULERS, AccordDriver
from .pl import PL
from .regmap import AP_IDLE, RegMap

REGMAP = {
    "producer": {"control": {"ap_ctrl": 0x00},
                 "scalars": {"SCHEDULER": {"addr": 0x10, "bits": 32}, "SLACK": {"addr": 0x18, "bits": 64}},
                 "arrays": {"COUNTERS": {"base": 0x80, "high": 0xFF, "width": 32, "depth": st.PC_COUNT}}},
    "checker": {"control": {"ap_ctrl": 0x00}, "scalars": {"BURST": {"addr": 0x10, "bits": 32}},
                "arrays": {"COUNTERS": {"base": 0x80, "high": 0xFF, "width": 32, "depth": st.CC_COUNT}}},
}


class IpRegisters:
    """The AXI4-Lite registers of one IP as REGMAP lays them out. ``ip`` is the model of the IP
    (accord.pl.ProducerIP or CheckerIP); ``state`` receives the checker's ``burst``."""

    def __init__(self, which: str, ip, state=None):
        self.which, self.ip, self.state = which, ip, state
        self.ctrl, self.slack_lo = AP_IDLE, 0
        self.writes: list = []

    def read(self, addr: int) -> int:
        if addr >= 0x80:
            return int(self.ip.counters[(addr - 0x80) // 4]) & 0xFFFFFFFF
        return self.ctrl if addr == 0x00 else 0

    def write(self, addr: int, value: int) -> None:
        value = int(value) & 0xFFFFFFFF
        self.writes.append((addr, value))
        if addr == 0x00:
            self.ctrl = value
        elif self.which == "checker" and addr == 0x10:
            self.state.burst = value
        elif self.which == "producer" and addr == 0x10:
            self.ip.scheduler = {v: k for k, v in SCHEDULERS.items()}[value]
        elif self.which == "producer" and addr == 0x18:
            self.slack_lo = value
        elif self.which == "producer" and addr == 0x1C:
            v = (value << 32) | self.slack_lo
            self.ip.slack = v - (1 << 64) if v >> 63 else v


class VirtualBoard:
    """The software PL behind DMA channels and AXI4-Lite registers: the complete accelerator with the ``tables`` of a base
    engine, the relation path without."""

    def __init__(self, c: Contract, tables=None, *, producer_dead: bool = False):
        if tables is not None and tables.head.shape[0] != c.ncls:
            raise ValueError(f"the base engine has {tables.head.shape[0]} classes, the contract {c.ncls}")
        self.c, self.tables, self.pl = c, tables, PL(c)
        self.size = st.sizes(c.a, c.ncls)
        self.producer_dead = producer_dead              # the producer takes nothing: every frame retires z_B
        self.burst, self.out_count = 1, 0
        self.widest = 0                                 # most frames the producer was ahead of retirement
        self.transfers: list = []
        self._pending: dict = {}
        self._out = None
        self.regs = {"producer": IpRegisters("producer", self.pl.producer),
                     "checker": IpRegisters("checker", self.pl.checker, self)}

    class Channel:
        def __init__(self, board, name: str):
            self.board, self.name = board, name

        def transfer(self, buf) -> None:
            self.board._transfer(self.name, buf)

        def wait(self) -> None:                         # the model has done its work when ``transfer`` returns
            pass

    @staticmethod
    def allocate(shape, dtype):
        return np.zeros(shape, dtype=dtype)

    def _transfer(self, name: str, buf) -> None:
        self.transfers.append((name, len(buf)))
        if name == "out":
            self._out = buf
            return
        if name == "image":
            base, frames = self._engine(np.array(buf, dtype=np.uint32))
        else:
            self._pending[name] = np.array(buf, dtype=np.uint32)
            if len(self._pending) < 2:
                return
            base, frames = self._pending.pop("base"), self._pending.pop("frame")
        nb, nf, no = self.size["base"], self.size["frame"], self.size["out"]
        taking = True                                   # the receive transfer still takes words
        if not self.producer_dead:
            for f in range(len(frames) // nf):          # the DMA holds the burst at the producer's port
                self.pl.offer([int(w) for w in frames[f * nf:(f + 1) * nf]])
        for f in range(len(base) // nb):
            while self.pl.produce():                    # the producer runs as far ahead as its frame window allows
                pass
            self.widest = max(self.widest, self.pl.producer.admitted - self.pl.retired)
            words = self.pl.serve([int(w) for w in base[f * nb:(f + 1) * nb]], deadline_expired=self.producer_dead)
            self.out_count += 1
            tlast = self.out_count >= self.burst        # as the checker IP sets it
            if tlast:
                self.out_count = 0
            if taking and self._out is not None:
                self._out[f * no:(f + 1) * no] = words
                taking = not tlast                      # an AXI DMA ends the transfer at TLAST

    def _engine(self, words: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The base packets and the frame packets of a burst of images."""
        a, side = self.c.a, self.tables.side
        base, frames = [], []
        for packet in words.reshape(-1, sh.image_words(side)):
            frame, epoch, _ = st.head_fields(a, int(packet[0]))
            H, zB = sbe.forward(self.tables, packet[1:].astype("<u4").view(np.uint8).reshape(side, side, 3))
            base.append(st.pack_base(a, frame, epoch, zB))
            frames.append(st.pack_frame(a, frame, epoch, zB, H))
        return np.concatenate(base), np.concatenate(frames)

    def driver(self, **kw) -> AccordDriver:
        sends = (dict(send_image=self.Channel(self, "image")) if self.tables is not None else
                 dict(send_base=self.Channel(self, "base"), send_frame=self.Channel(self, "frame")))
        return AccordDriver(self.c, **sends, recv_out=self.Channel(self, "out"), allocate=self.allocate,
                            producer=RegMap(self.regs["producer"], REGMAP["producer"]),
                            checker=RegMap(self.regs["checker"], REGMAP["checker"]), **kw)


def synthetic_frames(c: Contract, n: int, seed: int = 1, exits: bool = True):
    """Seeded frames for runs without recorded data: base logits zB (n, classes) and lattices H (n, N, D).
    They exercise the protocol and say nothing about accuracy. With ``exits`` every sixth frame has margins
    wide enough to close the exit test."""
    rng = np.random.default_rng(seed)
    H = rng.integers(-60, 61, (n, c.a.N, c.a.D))
    zB = np.rint(rng.normal(0, 60000, (n, c.ncls))).astype(np.int64)
    if exits:
        zB[::6] *= 60
    return zB, H
