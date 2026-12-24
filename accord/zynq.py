"""The overlay for a Zynq-7000 as the PS sees it: registers behind the general-purpose port, packets through the DMA.

    from accord.zynq import SimulatedZynq, PynqZ2
    board = SimulatedZynq()                 # the RTL of the overlay with a memory and a register master at its ports
    board = PynqZ2("hw/pynq_z2/overlay")    # the bitstream on a PYNQ-Z2
    drv = board.driver()                    # the PS driver of accord.driver
    drv.start()
    results = drv.infer(zB, H)

Both boards share everything the PS does: ``Dma`` programs the registers of the DMA (hw/rtl/accord_dma.v, laid out like the
direct register mode of the AXI DMA), buffers live in memory both sides see, and the address map is the one of
hw/rtl/accord_gp_bridge.v. What differs is who answers: a mapped page of the PS, or a simulation.

``SimulatedZynq`` runs hw/rtl/accord_zynq.v, the complete programmable logic from port to port, under Verilator. Its memory
answers late, out of order between channels and with pauses, and checks the AXI3 rules on the way (hw/pynq_z2/model.cpp).
"""
from __future__ import annotations

import ctypes
import json
import os
import time
from pathlib import Path

import numpy as np

from . import rtl as pl
from . import shell as sh
from .contract import Contract
from .driver import AccordDriver
from .regmap import RegMap
from .virtual import REGMAP

HERE = pl.ROOT / "hw" / "pynq_z2"
DESIGN = ["accord_zynq.v", "accord_gp_bridge.v", "accord_dma.v", "accord_dma_mm2s.v", "accord_dma_s2mm.v", *pl.DESIGN]
GP0 = 0x40000000                                                # where the general-purpose port lies for the PS
PATH, DMA = 0x0000, 0x1000                                      # accord_path and the DMA behind it
CONTROL, STATUS, ADDRESS, LENGTH = 0x00, 0x04, 0x18, 0x28        # the registers of a DMA channel
RUN, RESET = 1 << 0, 1 << 2
IDLE, CUT, SLVERR, DECERR, COMPLETE = 1 << 1, 1 << 4, 1 << 5, 1 << 6, 1 << 12


class DmaError(RuntimeError):
    pass


class Dma:
    """One channel of the DMA with the calls of a PYNQ DMA channel: ``transfer`` starts, ``wait`` ends.

    ``mmio`` reads and writes registers, ``offset`` is where those of the channel begin. ``pause`` is called between two
    looks at the status; ``patience`` is the number of looks after which a transfer counts as stuck."""

    def __init__(self, mmio, offset: int, *, receives: bool = False, pause=lambda: None, patience: int = 200_000):
        self.mmio, self.offset, self.receives = mmio, offset, receives
        self.pause, self.patience = pause, patience
        self.buffer = None
        self.mmio.write(offset + CONTROL, RESET)
        self.mmio.write(offset + CONTROL, RUN)
        if self.status() & (SLVERR | DECERR | CUT | COMPLETE) or not self.status() & IDLE:
            raise DmaError(f"DMA channel at 0x{offset:X} is busy with an earlier transfer; load the bitstream again")

    def status(self) -> int:
        return self.mmio.read(self.offset + STATUS)

    def transfer(self, buffer) -> None:
        address = getattr(buffer, "device_address", None) or buffer.physical_address
        if not self.status() & IDLE:
            raise DmaError("the channel still has a transfer")
        if address % 4 or buffer.nbytes % 4 or not 0 < buffer.nbytes < 1 << 24:
            raise ValueError("a transfer is a whole number of 32-bit words at a word address, and less than 16 MB")
        if not self.receives:
            buffer.flush()
        self.buffer = buffer                                    # the PL uses it until the transfer is over
        self.mmio.write(self.offset + ADDRESS, address)
        self.mmio.write(self.offset + LENGTH, buffer.nbytes)

    def wait(self) -> int:
        """Until the transfer is complete; returns the bytes moved."""
        for _ in range(self.patience):
            s = self.status()
            if s & COMPLETE:
                break
            self.pause()
        else:
            raise TimeoutError(f"DMA channel at 0x{self.offset:X}: not complete, status 0x{s:04X}")
        self.mmio.write(self.offset + STATUS, COMPLETE)
        if s & (SLVERR | DECERR | CUT):
            what = "the memory refused an address" if s & (SLVERR | DECERR) else "the buffer was full before the packet ended"
            self.mmio.write(self.offset + CONTROL, RESET)
            self.mmio.write(self.offset + CONTROL, RUN)
            raise DmaError(f"DMA channel at 0x{self.offset:X}: {what}")
        buffer, self.buffer = self.buffer, None
        if not self.receives:
            return buffer.nbytes
        buffer.invalidate()
        return self.mmio.read(self.offset + LENGTH)


class ZynqBoard:
    """What both boards share. A subclass offers ``mmio(address, size)`` and ``allocate(shape, dtype)``."""

    c: Contract
    patience = 200_000

    def mmio(self, address: int, size: int):
        raise NotImplementedError

    def allocate(self, shape, dtype):
        raise NotImplementedError

    def pause(self) -> None:
        pass

    def driver(self, **kw) -> AccordDriver:
        dma = self.mmio(GP0 + DMA, 0x200)
        how = dict(pause=self.pause, patience=self.patience)
        return AccordDriver(self.c, send_base=Dma(dma, 0x000, **how), send_frame=Dma(dma, 0x100, **how),
                            recv_out=Dma(dma, 0x030, receives=True, **how), allocate=self.allocate,
                            producer=RegMap(self.mmio(GP0 + PATH + pl.PRODUCER, 0x100), REGMAP["producer"]),
                            checker=RegMap(self.mmio(GP0 + PATH + pl.CHECKER, 0x100), REGMAP["checker"]),
                            shell=self.mmio(GP0 + PATH + pl.PROBE, 0x100), **kw)


class PynqZ2(ZynqBoard):
    """The overlay on a PYNQ-Z2. ``folder`` holds accord.bit, contract.json and overlay.json (hw/pynq_z2/build.py)."""

    AFI3 = 0xF800B000                                           # the settings of S_AXI_HP3 in the PS

    def __init__(self, folder=HERE / "overlay", mhz: float | None = None):
        from pynq import MMIO, Bitstream, Clocks, allocate
        folder = Path(folder).resolve()
        self.c = Contract.from_json((folder / "contract.json").read_text(encoding="utf-8"))
        self.about = json.loads((folder / "overlay.json").read_text(encoding="utf-8"))
        self._mmio, self._allocate = MMIO, allocate
        # first the clock, so that the logic never sees one that is too fast for it, then the bitstream
        Clocks.fclk0_mhz = self.mhz = mhz or self.about["clock_mhz"]
        Bitstream(str(folder / "accord.bit")).download()
        # the DMA is 64 bits wide: bit 0 of the read and of the write channel register would halve the port
        afi = MMIO(self.AFI3, 0x1000)
        for channel in (0x00, 0x14):
            afi.write(channel, afi.read(channel) & ~1)

    def mmio(self, address: int, size: int):
        return self._mmio(address, size)

    def allocate(self, shape, dtype):
        return self._allocate(shape=shape, dtype=dtype)

    def pause(self) -> None:
        time.sleep(20e-6)


class Buffer(np.ndarray):
    """A piece of the simulated memory, with what a PYNQ buffer knows about itself."""

    physical_address: int

    def __array_finalize__(self, obj):
        self.physical_address = getattr(obj, "physical_address", 0)

    def flush(self) -> None:
        pass

    def invalidate(self) -> None:
        pass


class SimulatedZynq(ZynqBoard):
    """The programmable logic of the overlay under Verilator, a memory of ``size`` bytes at ``base`` and a register master.

    ``delay`` and ``jitter`` are the cycles the memory takes to answer, ``refuse`` the share of cycles in which a side that
    could go on does not. ``check()`` says whether the design kept to the rules of the memory port. ``netlist`` names the
    Verilog of the synthesised design to take the place of the RTL (hw/pynq_z2/netlist.py)."""

    def __init__(self, c: Contract | None = None, *, gen: Path = pl.GEN, seed: int = 1, base: int = 0x10000000, size: int = 1 << 22,
                 delay: int = 30, jitter: int = 20, refuse: float = 0.2, params: dict | None = None, waves=None, loop: bool = False,
                 netlist: list[Path] | None = None, quiet: bool = False):
        if c is None:
            from .demo import hls_test_contract
            c = hls_test_contract()
        if pl.missing():
            raise RuntimeError("missing: " + ", ".join(pl.missing()) + " (apt install verilator g++ make)")
        self.c, self.base, self.size, self.used = c, base, size, 0
        if loop:                                                # the DMA alone, its streams joined (hw/pynq_z2/dma_loop.v)
            sources = [HERE / "dma_loop.v", *(pl.RTL / f for f in (*DESIGN[1:5], "accord_axis_fifo.v"))]
            path = pl.verilate("loop", "dma_loop", sources, HERE / "model.cpp", HERE, {}, [], waves is not None, quiet, "DMA",
                               prefix="Vaccord_zynq")
        elif netlist:
            path = pl.verilate("netlist", "accord_zynq", netlist, HERE / "model.cpp", HERE, {}, [], waves is not None, quiet, "synthesised netlist",
                               netlist=True)
        elif pl.contract_of(gen) != c.digest():
            raise ValueError(f"the Verilog in {gen} was generated for another contract; generate it for yours with hls/bambu/build.py --contract")
        else:
            sources = [pl.RTL / f for f in DESIGN] + [gen / f for f in pl.GENERATED]
            path = pl.verilate("zynq", "accord_zynq", sources, HERE / "model.cpp", gen, dict(sh.parameters(c), **(params or {})), [],
                               waves is not None, quiet, "overlay")
        lib = ctypes.CDLL(str(path))
        ptr, u32, u64, u32p, u64p = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint64, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint64)
        for name, res, args in (("new", ptr, [u32, u32, u32]), ("free", None, [ptr]), ("waves", ctypes.c_int, [ptr, ctypes.c_char_p]),
                                ("reset", None, [ptr]), ("run", None, [ptr, u64]), ("memory", ctypes.POINTER(ctypes.c_uint8), [ptr]),
                                ("manner", None, [ptr, u32, u32, u32]), ("read", ctypes.c_int, [ptr, u32, u32p, u32, u32]),
                                ("write", ctypes.c_int, [ptr, u32, u32p, u32, u32]), ("cycle", u64, [ptr]), ("violations", u64, [ptr]),
                                ("counts", None, [ptr, u64p]), ("moved", None, [ptr, u64p]), ("said", ctypes.c_int, [ptr, u32, ctypes.c_char_p, u32])):
            f = getattr(lib, "zq_" + name)
            f.restype, f.argtypes = res, args
        self.lib = lib
        here = os.getcwd()
        os.chdir(path.parent)                                   # the memories read their initial contents by file name
        try:
            self.h = lib.zq_new(seed, base, size)
            self.manner(delay, jitter, refuse)
            if waves is not None and lib.zq_waves(self.h, str(Path(here, waves).resolve()).encode()) != 0:
                raise RuntimeError("the library was built without waveforms")
            lib.zq_reset(self.h)
        finally:
            os.chdir(here)
        self.memory = np.ctypeslib.as_array(lib.zq_memory(self.h), shape=(size,))

    def close(self) -> None:
        if getattr(self, "h", None):
            self.lib.zq_free(self.h)
            self.h = None

    __del__ = close

    # ---- memory and registers
    def manner(self, delay: int, jitter: int, refuse: float) -> None:
        self.lib.zq_manner(self.h, delay, jitter, round(1000 * refuse))

    def allocate(self, shape, dtype, at: int | None = None) -> Buffer:
        """An array in the simulated memory. New ones follow each other on 64-byte lines and start over when the memory is
        full, so the last few megabytes are always valid; ``at`` asks for an offset."""
        n = int(np.prod(shape)) * np.dtype(dtype).itemsize
        if at is None:
            at = (self.used + 63) & ~63
            if at + n > self.size:
                at = 0
            self.used = at + n
        if at + n > self.size:
            raise MemoryError(f"{n} bytes do not fit into the simulated memory")
        b = self.memory[at:at + n].view(dtype).reshape(shape).view(Buffer)
        b.physical_address = self.base + at
        return b

    class Mmio:
        def __init__(self, board, address: int):
            self.board, self.address = board, address

        def read(self, offset: int) -> int:
            return self.board.read(self.address + offset)[0]

        def write(self, offset: int, word: int) -> None:
            self.board.write(self.address + offset, [word])

    def mmio(self, address: int, size: int):
        return self.Mmio(self, address)

    def read(self, address: int, words: int = 1, fixed: bool = False) -> list[int]:
        """A read burst on the general-purpose port."""
        a = (ctypes.c_uint32 * words)()
        r = self.lib.zq_read(self.h, address, a, words, 0 if fixed else 1)
        if r != 0:
            raise RuntimeError(f"read from 0x{address:08X}: response {r}")
        return list(a)

    def write(self, address: int, words, fixed: bool = False) -> None:
        a = (ctypes.c_uint32 * len(words))(*[int(w) & 0xFFFFFFFF for w in words])
        r = self.lib.zq_write(self.h, address, a, len(words), 0 if fixed else 1)
        if r != 0:
            raise RuntimeError(f"write to 0x{address:08X}: response {r}")

    # ---- time, and what happened
    @property
    def cycle(self) -> int:
        return int(self.lib.zq_cycle(self.h))

    def run(self, cycles: int) -> None:
        self.lib.zq_run(self.h, int(cycles))

    def pause(self) -> None:
        self.run(100)

    def traffic(self) -> dict:
        """Bursts and beats of 64 bits on the memory port, and words on the three streams."""
        n, m = (ctypes.c_uint64 * 6)(), (ctypes.c_uint64 * 3)()
        self.lib.zq_counts(self.h, n)
        self.lib.zq_moved(self.h, m)
        return {k: {"bursts": int(n[2 * i]), "beats": int(n[2 * i + 1]), "words": int(m[i])} for i, k in enumerate(("base", "frame", "out"))}

    def check(self) -> list[str]:
        """The first rules of the ports the design has broken; empty when there are none."""
        out, text = [], ctypes.create_string_buffer(200)
        while self.lib.zq_said(self.h, len(out), text, 200):
            out.append(text.value.decode())
        return out
