"""The accelerator as RTL behind the calls of a board.

    from accord.rtl import SystemBoard, RtlBoard
    board = SystemBoard(contract, tables)   # base engine and relation path: builds the simulation the first time (minutes)
    drv = board.driver()                    # the PS driver of accord.driver, as on hardware
    drv.start()
    results = drv.classify(images)
    drv.probe()["last_age"]                 # cycles the last frame spent in the system
    board.timeline(results)                 # when each stage of each frame ran

    board = RtlBoard()                      # the relation path alone; the PS plays the base engine
    results = board.driver().infer(zB, H)

There are three kinds of board the driver runs on without knowing which: the virtual one (accord.virtual: the integer
reference, no clock), these, and the overlay of the Ultra96-V2, simulated or on the board (accord.ultra96). Behind ``SystemBoard`` is
the Verilog of the accelerator, hw/rtl/accord_system.v: the base engine (accord.engine), the shell, and the producer IP and the
checker IP as the open HLS flow generates them from hls/ (hls/bambu/build.py).
``RtlBoard`` is the relation path without the base engine, hw/rtl/accord_path.v, for frames no trained network would
produce. Verilator turns either into a library (hw/path/model.cpp); the library also plays the DMA channels and the
AXI4-Lite master at its pins.

So a number read here is a number of clock cycles of generated RTL. It is not a measurement on a device: no place
and route has confirmed the clock of 200 MHz on the ZU3EG, and the PS costs no time except for its register
accesses.

``GateRtl`` is the same without the producer IP: the caller plays the producer, word by word, against the RTL of
the trusted side.

Needs a repository checkout (the RTL is not part of the Python package), Verilator 5 and a C++ compiler.
"""
from __future__ import annotations

import contextlib
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from . import shell as sh
from . import stream as st
from .contract import Contract
from .driver import AccordDriver
from .regmap import RegMap
from .virtual import REGMAP

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "hw" / "rtl"
GEN = ROOT / "hw" / "gen"
BENCH = ROOT / "hw" / "path"
CACHE = ROOT / "build" / "path"
DESIGN = ["accord_path.v", "accord_axil_decoder.v", "accord_ip_regs.v", "accord_producer_ip.v", "accord_checker_ip.v",
          "accord_pl_shell.v", "accord_axis_fifo.v", "accord_frame_tap.v", "accord_tdp_ram.v", "accord_probe.v", "accord_deadline_timer.v"]
ENGINE = ["accord_system.v", "accord_sbe_input.v", "accord_sbe_stage.v", "accord_sbe_sum.v", "accord_sbe_requant.v", "accord_sbe_head.v"]
GENERATED = ["accord_producer_hls.v", "accord_checker_hls.v", "accord_hls_lib.v"]
PROBE, PRODUCER, CHECKER = 0x000, 0x100, 0x200                  # the blocks behind the control port of accord_path
EVENTS = ("base", "frame", "write", "evidence_in", "witness_in", "evidence", "witness", "read", "out", "expired", "received", "enter")
WAIT_LIMIT = 50_000_000                                         # cycles after which a transfer counts as lost
WAVE_DEPTH = 4      # levels of the hierarchy a waveform shows: everything down to the pins of the two generated cores
                    # (900 signals); 5 adds the first level inside them, 99 everything, and takes ten minutes to build


def missing() -> list[str]:
    """The tools that are not installed."""
    return [t for t in ("verilator", "g++", "make") if shutil.which(t) is None]


def _verilator_version() -> str:
    return subprocess.run(["verilator", "--version"], capture_output=True, text=True).stdout.strip()


def contract_of(gen: Path) -> str:
    """The fingerprint of the contract a directory of generated Verilog was made for."""
    return json.loads((gen / "manifest.json").read_text(encoding="utf-8"))["contract"]


def build(c: Contract, top: str = "path", gen: Path = GEN, *, params: dict | None = None, waves: bool = False,
          rtl: Path = RTL, quiet: bool = False, engine: Path | None = None, extra: tuple = ()) -> Path:
    """The library for the design with the parameters of contract c; built once per set of sources and parameters.

    ``top`` is ``system`` (the complete accelerator; ``engine`` is the directory accord/engine.py wrote), ``path`` (without the
    base engine) or ``gate`` (without the producer IP too), ``params`` overrides parameters of the shell, ``waves``
    builds a library that can record waveforms (``WAVE_DEPTH`` levels; needs zlib1g-dev), ``extra`` are more Verilog files:
    an observer bound to the testbench, as docs/clock/record.py writes one."""
    if missing():
        raise RuntimeError("missing: " + ", ".join(missing()) + " (apt install verilator g++ make)")
    gen = Path(gen).resolve()                                                    # the simulation is built in a directory of its own
    if not (gen / "manifest.json").is_file():
        raise FileNotFoundError(f"no generated Verilog in {gen} (hls/bambu/build.py)")
    if contract_of(gen) != c.digest():
        raise ValueError(f"the Verilog in {gen} was generated for contract {contract_of(gen)}, not for {c.digest()}: "
                         "generate it for yours with hls/bambu/build.py --contract")
    p = dict(sh.parameters(c, top == "system"), **(params or {}))
    sources = [rtl / f for f in DESIGN if top != "gate" or f not in ("accord_path.v", "accord_producer_ip.v")]
    sources += [gen / f for f in GENERATED if top != "gate" or f != "accord_producer_hls.v"] + [BENCH / f"{top}_tb.v"]
    memories = [gen]
    if top == "system":
        sources += [rtl / f for f in ENGINE] + [engine / "accord_sbe.v"]
        memories.append(engine)
    sources += [Path(f) for f in extra]
    return verilate(top, f"{top}_tb", sources, BENCH / "model.cpp", memories, p, {"gate": ["-DGATE"], "system": ["-DSYSTEM"]}.get(top, []),
                    waves, quiet, {"system": "accelerator", "path": "relation path"}.get(top, "gate"))


def verilate(name: str, module: str, sources: list[Path], model: Path, gen: Path | list[Path], params: dict, defines: list[str], waves: bool,
             quiet: bool, what: str, prefix: str | None = None, netlist: bool = False) -> Path:
    """Verilog and the C++ that plays its surroundings, as a library in build/path. Built once per contents. ``gen`` is where
    the initial contents of the memories lie, ``prefix`` the class name of the model, ``V<module>`` if it is not given. A
    netlist has no variables whose value at the start could matter but its registers and memories, so its wires need none."""
    prefix = prefix or f"V{module}"
    contents = [m for d in (gen if isinstance(gen, list) else [gen]) for m in sorted(d.glob("*.mem"))]
    key = hashlib.sha256(json.dumps([name, params, waves and WAVE_DEPTH, _verilator_version()], sort_keys=True).encode())
    for f in [*sources, model, *contents]:
        key.update(f.name.encode() + b"\0" + f.read_bytes())
    out = CACHE / f"{name}_{key.hexdigest()[:16]}"
    lib = out / "libpl.so"
    if lib.is_file():
        return lib
    CACHE.mkdir(parents=True, exist_ok=True)
    if not quiet:
        print(f"building the simulation of the {what} (once, some minutes) ...", file=sys.stderr, flush=True)
    t0 = time.time()
    tmp = Path(tempfile.mkdtemp(prefix="new_", dir=CACHE))
    try:
        for m in contents:
            shutil.copy(m, tmp)
        jobs = str(os.cpu_count() or 1)
        flags = ["--trace-fst", "--trace-structs", "--trace-depth", str(WAVE_DEPTH)] if waves else []
        cmd = ["verilator", "--cc", "-O3", "--x-assign", "unique", "--x-initial", "fast" if netlist else "unique", "-Wno-fatal", "-Wno-lint",
               "-Wno-style", "--top-module", module, "--prefix", prefix, "-j", jobs, "--build", "-CFLAGS", "-fPIC",
               "-MAKEFLAGS", "OPT_FAST=-O1 OPT_GLOBAL=-O1 OPT_SLOW=-O0", "--Mdir", str(tmp / "obj"), *flags,
               *[f"-G{k}={v}" for k, v in params.items()], *map(str, sources)]
        r = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("verilator failed:\n" + (r.stdout + r.stderr)[-3000:])
        root = subprocess.run(["verilator", "--getenv", "VERILATOR_ROOT"], capture_output=True, text=True).stdout.strip()
        obj = tmp / "obj"
        cmd = ["g++", "-std=c++17", "-O2", "-fPIC", "-shared", f"-I{obj}", f"-I{root}/include", f"-I{root}/include/vltstd",
               *defines, *(["-DWAVES"] if waves else []), str(model),
               "-Wl,--whole-archive", str(obj / f"{prefix}__ALL.a"), "-Wl,--no-whole-archive", str(obj / "libverilated.a"),
               "-o", str(tmp / "libpl.so"), "-lpthread", *(["-lz"] if waves else [])]
        r = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("the C++ compiler failed:\n" + r.stderr[-3000:])
        shutil.rmtree(obj)
        try:
            tmp.rename(out)
        except OSError:                                         # somebody else has built the same in the meantime
            if not lib.is_file():
                raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not quiet:
        print(f"built in {time.time() - t0:.0f} s: {out.relative_to(ROOT)}", file=sys.stderr, flush=True)
    return lib


class Rtl:
    """The simulated design at its pins: registers, send and receive transfers, a clock that runs when asked to."""

    def __init__(self, c: Contract, top: str = "path", *, gen: Path = GEN, params: dict | None = None, seed: int = 1,
                 waves: Path | str | None = None, rtl: Path = RTL, quiet: bool = False, engine: Path | None = None, extra: tuple = ()):
        self.c, self.top = c, top
        self.params = dict(sh.parameters(c, top == "system"), **(params or {}))
        self.size = st.sizes(c.a, c.ncls)
        self.enter = sh.image_words() if top == "system" else self.size["base"]       # words of the packet a frame enters with
        path = build(c, top, gen, params=params, waves=waves is not None, rtl=rtl, quiet=quiet, engine=engine, extra=extra)
        self.built = path.parent                                # where the library lies, and what it writes itself
        lib = ctypes.CDLL(str(path))
        ptr, u32p, u64p = ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint64)
        u32, u64 = ctypes.c_uint32, ctypes.c_uint64
        for name, res, args in (("pl_new", ptr, [u32, u32p]), ("pl_free", None, [ptr]), ("pl_waves", ctypes.c_int, [ptr, ctypes.c_char_p]),
                                ("pl_reset", None, [ptr]), ("pl_cycle", u64, [ptr]), ("pl_run", None, [ptr, u64]), ("pl_fault", None, [ptr, ctypes.c_int]),
                                ("pl_write", ctypes.c_int, [ptr, u32, u32]), ("pl_read", ctypes.c_int, [ptr, u32, u32p]),
                                ("pl_send", None, [ptr, ctypes.c_int, u32p, u64, u64]), ("pl_pending", u64, [ptr, ctypes.c_int]),
                                ("pl_idle", None, [ptr, ctypes.c_int, u32]), ("pl_receive", None, [ptr, u32p, u64]), ("pl_received", u64, [ptr]),
                                ("pl_wait", ctypes.c_int, [ptr, ctypes.c_int, u64]), ("pl_script", None, [ptr, u32p, u64]),
                                ("pl_log", u64, [ptr, u64p, u64])):
            f = getattr(lib, name)
            f.restype, f.argtypes = res, args
        self.lib, s = lib, self.size
        sizes = [s["base"], s["frame"], s["payload_slot"], s["evidence"], s["witness"], s["evidence"], s["witness"], s["payload_row"],
                 s["out"], 0, s["out"], self.enter]
        here = os.getcwd()
        os.chdir(path.parent)                                   # the memories read their initial contents by file name
        try:
            self.h = lib.pl_new(seed, (u32 * len(sizes))(*sizes))
        finally:
            os.chdir(here)
        self._rx = None
        if waves is not None and lib.pl_waves(self.h, str(Path(waves).resolve()).encode()) != 0:
            raise RuntimeError("the library was built without waveforms")

    def close(self) -> None:
        if getattr(self, "h", None):
            self.lib.pl_free(self.h)
            self.h = None

    __del__ = close

    # ---- time and pins
    @property
    def cycle(self) -> int:
        """Clock cycles since the end of reset."""
        return int(self.lib.pl_cycle(self.h))

    def run(self, cycles: int) -> None:
        self.lib.pl_run(self.h, int(cycles))

    def fault(self, level: bool) -> None:
        """The input of the external fault monitor."""
        self.lib.pl_fault(self.h, int(level))

    def write(self, addr: int, word: int) -> None:
        r = self.lib.pl_write(self.h, int(addr), int(word) & 0xFFFFFFFF)
        if r != 0:
            raise RuntimeError(f"write to 0x{addr:03X}: response {r}")

    def read(self, addr: int) -> int:
        w = ctypes.c_uint32()
        r = self.lib.pl_read(self.h, int(addr), ctypes.byref(w))
        if r != 0:
            raise RuntimeError(f"read from 0x{addr:03X}: response {r}")
        return int(w.value)

    # ---- transfers
    def send(self, channel: int, words, at: int = 0) -> None:
        """A send transfer: channel 0 carries base packets (images for the complete accelerator), 1 frame packets; not
        offered before cycle ``at``."""
        w = np.ascontiguousarray(words, dtype=np.uint32)
        self.lib.pl_send(self.h, channel, w.ctypes.data_as(ctypes.POINTER(ctypes.c_uint32)), w.size, int(at))

    def receive(self, buf: np.ndarray) -> None:
        """A receive transfer into a uint32 array; it ends at TLAST or when the array is full."""
        if buf.dtype != np.uint32 or not buf.flags.c_contiguous:
            raise ValueError("receive needs a contiguous uint32 array")
        self._rx = buf                                          # the library writes into it until the transfer is over
        self.lib.pl_receive(self.h, buf.ctypes.data_as(ctypes.POINTER(ctypes.c_uint32)), buf.size)

    @property
    def received(self) -> int:
        """Words of the receive transfer so far."""
        return int(self.lib.pl_received(self.h))

    def wait(self, what: int, limit: int = WAIT_LIMIT) -> None:
        """Run until a transfer is over: 0 base, 1 frame, 2 receive, 3 the script of the played producer."""
        if self.lib.pl_wait(self.h, what, limit) != 0:
            raise TimeoutError(f"{('base', 'frame', 'receive', 'script')[what]} transfer not over after {limit:,} cycles")

    def idle(self, channel: int, share: float) -> None:
        """The share of cycles in which the base channel (0), the frame channel (1) or the receiver (2) pauses."""
        self.lib.pl_idle(self.h, channel, int(round(1000 * share)))

    def script(self, ops) -> None:
        """Steps of the producer the caller plays (``gate``), or memory upsets (``path``: poke only)."""
        w = np.ascontiguousarray(ops, dtype=np.uint32).reshape(-1, 3)
        self.lib.pl_script(self.h, w.ctypes.data_as(ctypes.POINTER(ctypes.c_uint32)), len(w))

    # ---- what happened
    def log(self) -> dict:
        """Per kind of packet the cycles of its first and last words, as (cycle, word number) pairs."""
        n = int(self.lib.pl_log(self.h, None, 0))
        a = np.zeros((n, 3), dtype=np.uint64)
        if n:
            self.lib.pl_log(self.h, a.ctypes.data_as(ctypes.POINTER(ctypes.c_uint64)), n)
        a = a.astype(np.int64)
        return {k: a[a[:, 1] == i][:, [0, 2]] for i, k in enumerate(EVENTS)}


class RtlBoard(Rtl):
    """The relation path with the calls of a PYNQ overlay; the PS plays the base engine."""

    def __init__(self, c: Contract | None = None, **kw):
        if c is None:
            from .demo import hls_test_contract                 # the contract hw/gen was generated for
            c = hls_test_contract()
        super().__init__(c, "path", **kw)

    class Channel:
        def __init__(self, board, name: str):
            self.board, self.name = board, name

        def transfer(self, buf) -> None:
            if self.name == "out":
                self.board.receive(buf)
            else:
                self.board.send(("base", "frame").index(self.name), buf)

        def wait(self) -> None:
            self.board.wait(("base", "frame", "out").index(self.name))

    class Mmio:
        def __init__(self, board, base: int):
            self.board, self.base = board, base

        def read(self, addr: int) -> int:
            return self.board.read(self.base + addr)

        def write(self, addr: int, word: int) -> None:
            self.board.write(self.base + addr, word)

    @staticmethod
    def allocate(shape, dtype):
        return np.zeros(shape, dtype=dtype)

    def driver(self, **kw) -> AccordDriver:
        """The PS driver at the pins of this design."""
        return AccordDriver(self.c, send_base=self.Channel(self, "base"), send_frame=self.Channel(self, "frame"),
                            recv_out=self.Channel(self, "out"), allocate=self.allocate,
                            producer=RegMap(self.Mmio(self, PRODUCER), REGMAP["producer"]),
                            checker=RegMap(self.Mmio(self, CHECKER), REGMAP["checker"]), shell=self.Mmio(self, PROBE), **kw)

    def clashes(self) -> int:
        """Bit 0: the producer IP, bit 1: the checker IP has used two ports of a memory in one cycle; must be 0."""
        return self.read(PRODUCER + 0x04) | self.read(CHECKER + 0x04) << 1

    def frame_cycles(self) -> list[dict]:
        """Per retired frame: the cycle its first header entered the programmable logic, the cycle its last output word left
        the checker IP, and the time in the system as the deadline timer counts it."""
        log = self.log()
        first = log["enter"][log["enter"][:, 1] % self.enter == 0][:, 0]
        last = log["out"][log["out"][:, 1] % self.size["out"] == self.size["out"] - 1][:, 0]
        return [{"entered": int(a), "left": int(b), "in_system": int(b - a - 1)} for a, b in zip(first, last)]

    def timeline(self, results) -> list[tuple]:
        """(stage, frame number, first cycle, last cycle) for the frames served so far. ``results`` are the driver's
        results of all of them, in order: they say which frames did relation work. Frames the producer skipped are
        not told apart, so this is for runs without any (counter ``skipped`` of the producer).

        ``lattice`` is when the lattice and the logits' copy come, ``trunk`` when the producer works on them: the evidence of
        the frame begins and ends with it."""
        s, log = self.size, self.log()

        def packets(kind: str, size: int) -> list[tuple[int, int]]:
            a = log[kind]
            return list(zip(a[a[:, 1] % size == 0][:, 0].tolist(), a[a[:, 1] % size == size - 1][:, 0].tolist()))
        out = [("image", f, a, b) for f, (a, b) in enumerate(packets("enter", self.enter))] if self.top == "system" else []
        out += [("base packet", f, a, b) for f, (a, b) in enumerate(packets("base", s["base"]))]
        frames, sent, rows = packets("frame", s["frame"]), packets("evidence_in", s["evidence"]), packets("write", s["payload_slot"])
        out += [("lattice", f, a, b) for f, (a, b) in enumerate(frames)]
        records, taken = packets("witness_in", s["witness"]), packets("evidence", s["evidence"])
        checked, reads, left = packets("witness", s["witness"]), packets("read", s["payload_row"]), packets("out", s["out"])
        k = 0                                                   # records so far: they are checked in the order they are sent
        for f, r in enumerate(results):
            if f < len(sent):
                out += [("trunk", f, *sent[f]), ("payload rows", f, *rows[f])]
            if f < len(taken):
                out.append(("evidence taken", f, *taken[f]))
            if f < len(left):
                out.append(("output packet", f, *left[f]))
            if r["exit"] or f >= len(sent):
                continue
            until = sent[f + 1][0] if f + 1 < len(sent) else self.cycle
            mine = [x for x in records[k:] if x[0] < until]
            seen = checked[k:k + len(mine)]
            k += len(mine)
            if mine:
                out.append(("certification", f, max(sent[f][1], frames[f][1]) + 1, mine[-1][1]))
            out += [("record", f, a, b) for a, b in mine] + [("record checked", f, a, b) for a, b in seen]
            if f < len(left):
                begin = left[f - 1][1] if f else 0
                out += [("row read", f, a, b) for a, b in reads if begin < a < left[f][0]]
        return out


@contextlib.contextmanager
def engine_verilog(tables):
    """A directory with the Verilog of a base engine (accord/engine.py), as long as it is needed."""
    from . import engine as engine_rtl
    work = Path(tempfile.mkdtemp(prefix="engine_", dir=_made(CACHE)))
    try:
        engine_rtl.write(tables, work, "simulation")
        yield work
    finally:
        shutil.rmtree(work, ignore_errors=True)


class SystemBoard(RtlBoard):
    """The complete accelerator, base engine included, with the calls of a PYNQ overlay: images in, visible logits out.
    ``tables`` are the integer tables of the base engine (accord.sbe.SBETables)."""

    def __init__(self, c: Contract, tables, **kw):
        if tables.head.shape[0] != c.ncls:
            raise ValueError(f"the base engine has {tables.head.shape[0]} classes, the contract {c.ncls}")
        self.tables = tables
        with engine_verilog(tables) as engine:
            Rtl.__init__(self, c, "system", engine=engine, **kw)

    def driver(self, **kw) -> AccordDriver:
        return AccordDriver(self.c, send_image=self.Channel(self, "base"), recv_out=self.Channel(self, "out"), allocate=self.allocate,
                            producer=RegMap(self.Mmio(self, PRODUCER), REGMAP["producer"]),
                            checker=RegMap(self.Mmio(self, CHECKER), REGMAP["checker"]), shell=self.Mmio(self, PROBE), **kw)


def _made(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    return d


class GateRtl(Rtl):
    """The trusted side alone: the caller plays the producer with a script of steps."""

    WRITE, EVIDENCE, WITNESS, WAIT, POKE = range(5)

    def __init__(self, c: Contract | None = None, **kw):
        if c is None:
            from .demo import hls_test_contract
            c = hls_test_contract()
        super().__init__(c, "gate", **kw)
        self.checker = RegMap(RtlBoard.Mmio(self, CHECKER), REGMAP["checker"])
        self.checker.write("burst", 1)
        self.checker.autostart()

    def packet(self, kind: int, words) -> list[tuple[int, int, int]]:
        """The steps that send a packet on the evidence or the witness stream."""
        return [(kind, int(w) & 0xFFFFFFFF, int(i == len(words) - 1)) for i, w in enumerate(words)]

    def rows(self, words: dict) -> list[tuple[int, int, int]]:
        """The steps that write payload words: address -> word."""
        return [(self.WRITE, int(a), int(w) & 0xFFFFFFFF) for a, w in words.items()]
