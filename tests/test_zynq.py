"""The overlay for a Zynq-7000 in open RTL (hw/rtl/accord_zynq.v, accord/zynq.py), simulated from port to port.

* the PS driver, unmodified, serves frames through registers, DMA and memory, and every word, flag and counter is the one of
  the integer reference, whatever the memory's timing; the ports never see an AXI3 rule broken;
* the DMA by itself copies memory for any word address and any length, touches no byte beside a transfer, and says what
  went wrong when an address is refused or a buffer is too small;
* the recorded scenarios of hw/pynq_z2/run.py repeat, among them a producer that takes nothing and holds up no base packet;
* the class for the real board makes the calls PYNQ offers, in an order that is safe for the logic.
"""
import importlib.util
import json
import random
import shutil
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from accord import rtl, shell
from accord.demo import hls_test_contract
from accord.virtual import VirtualBoard, synthetic_frames
from accord.zynq import CUT, DECERR, DMA, GP0, LENGTH, PATH, Dma, DmaError, PynqZ2, SimulatedZynq

ROOT = Path(__file__).resolve().parents[1]
needs_sim = pytest.mark.skipif(bool(rtl.missing()), reason="needs verilator, g++ and make")


def words(r) -> tuple:
    return r["frame"], r["epoch"], r["flags"], list(r["z"])


# ----------------------------------------------------------------------------------------- the whole overlay
@needs_sim
@pytest.mark.parametrize("delay,jitter,refuse", [(1, 0, 0.0), (30, 20, 0.2), (90, 200, 0.6)])
def test_the_driver_serves_frames_through_registers_dma_and_memory(delay, jitter, refuse):
    c = hls_test_contract()
    board, reference = SimulatedZynq(c, seed=delay, delay=delay, jitter=jitter, refuse=refuse, quiet=True), VirtualBoard(c)
    a, b = board.driver(epoch=7, burst_max=1), reference.driver(epoch=7)
    for d in (a, b):
        d.start(scheduler="gap")
    zB, H = synthetic_frames(c, 10, seed=delay)
    assert [words(r) for r in a.infer(zB, H)] == [words(r) for r in b.infer(zB, H)]
    assert a.counters() == b.counters() and board.check() == []
    n, size = board.traffic(), a.size
    assert (n["base"]["words"], n["frame"]["words"], n["out"]["words"]) == tuple(10 * size[k] for k in ("base", "frame", "out"))
    # the probe of the shell answers through the same port, and sizes the bursts; nothing lies beside the two blocks
    assert a.pace() == shell.frames_in_time(c, a.probe()["max_age"]) >= 1
    assert board.read(GP0 + PATH + rtl.PROBE) == [shell.PROBE_ID] and a.probe()["retired"] == 10
    for hole in (0x300, 0x400, 0xFFC, 0x1200, 0x2000, 0x100000):
        with pytest.raises(RuntimeError, match="response 3"):
            board.read(GP0 + hole)
        with pytest.raises(RuntimeError, match="response 3"):
            board.write(GP0 + hole, [1])


def _run():
    spec = importlib.util.spec_from_file_location("accord_overlay_run", ROOT / "hw" / "pynq_z2" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@needs_sim
@pytest.mark.parametrize("name", ["smoke", "memory", "stalled", "copy"])
def test_the_scenarios_of_the_overlay_reproduce_the_ledger(name):
    run = _run()
    record = json.loads((ROOT / "ledger" / "zynq_overlay.json").read_text())["scenarios"]
    assert set(record) == set(run.SCENARIOS)
    r = json.loads(json.dumps({k: v for k, v in run.SCENARIOS[name](hls_test_contract()).items() if k not in run.BULK}))
    assert r == record[name]


@needs_sim
def test_the_class_for_the_board_makes_the_calls_of_pynq(monkeypatch, tmp_path):
    """A stand-in for the pynq package around the simulated overlay: the clock is set before the bitstream is loaded, the
    memory port is made 64 bits wide, and frames go through."""
    c = hls_test_contract()
    sim, calls, afi = SimulatedZynq(c, quiet=True), [], {0x00: 0x3, 0x14: 0x1}

    class MMIO:
        def __init__(self, base_addr, length=4):
            self.base, self.length = base_addr, length

        def read(self, offset=0):
            assert 0 <= offset < self.length
            return afi[offset] if self.base == 0xF800B000 else sim.read(self.base + offset)[0]

        def write(self, offset, data):
            assert 0 <= offset < self.length
            if self.base == 0xF800B000:
                afi[offset] = data
            else:
                sim.write(self.base + offset, [data])

    class Bitstream:
        def __init__(self, bitfile_name):
            assert isinstance(bitfile_name, str) and Path(bitfile_name).is_file()       # PYNQ refuses a Path

        def download(self):
            calls.append("bitstream")

    class Meta(type):
        @property
        def fclk0_mhz(cls):
            return calls[-1]

        @fclk0_mhz.setter
        def fclk0_mhz(cls, mhz):
            calls.append(mhz)

    fake = types.ModuleType("pynq")
    fake.MMIO, fake.Bitstream, fake.Clocks, fake.allocate = MMIO, Bitstream, Meta("Clocks", (), {}), lambda shape, dtype="u4": sim.allocate(shape, dtype)
    monkeypatch.setitem(sys.modules, "pynq", fake)
    (tmp_path / "accord.bit").write_bytes(b"bits")
    (tmp_path / "contract.json").write_text(c.to_json())
    (tmp_path / "overlay.json").write_text(json.dumps({"clock_mhz": 40.0}))
    board = PynqZ2(tmp_path)
    assert calls == [40.0, "bitstream"] and afi == {0x00: 0x2, 0x14: 0x0} and board.mhz == 40.0
    board.pause = lambda: sim.run(100)
    drv, ref = board.driver(burst_max=1), VirtualBoard(c).driver()
    for d in (drv, ref):
        d.start()
    zB, H = synthetic_frames(c, 4, seed=2)
    assert [words(r) for r in drv.infer(zB, H)] == [words(r) for r in ref.infer(zB, H)] and sim.check() == []


# ----------------------------------------------------------------------------------------- the DMA by itself
@pytest.fixture()
def loop():
    if rtl.missing():
        pytest.skip("needs verilator, g++ and make")
    b = SimulatedZynq(loop=True, seed=5, quiet=True)
    dma = b.mmio(GP0 + DMA, 0x200)
    how = dict(pause=b.pause, patience=2000)
    return b, Dma(dma, 0x000, **how), Dma(dma, 0x100, **how), Dma(dma, 0x030, receives=True, **how)


def test_the_dma_copies_any_number_of_words_from_and_to_any_address(loop):
    b, base, frame, out = loop
    rng, half = random.Random(4), b.size // 2
    for k in range(250):
        b.manner(rng.choice((1, 5, 40)), rng.choice((0, 3, 60)), rng.choice((0, 0.1, 0.5)))
        n = rng.choice((1, 2, 3, rng.randrange(1, 40), rng.randrange(1, 700)))
        b.memory[:] = rng.randrange(256)
        src = b.allocate((n,), np.uint32, at=4 * rng.randrange(3000))
        src[:] = np.random.default_rng(k).integers(0, 1 << 32, n, dtype=np.uint32)
        at = half + 4 * rng.randrange(3000)
        dst = b.allocate((n + rng.choice((0, 0, 1, 5)),), np.uint32, at=at)
        want = b.memory[half:].copy()
        want[at - half:at - half + 4 * n] = np.frombuffer(src.tobytes(), np.uint8)
        out.transfer(dst)
        send = rng.choice((base, frame))
        send.transfer(src)
        assert send.wait() == out.wait() == 4 * n
        assert (b.memory[half:] == want).all(), (k, n, at)                      # the words are there, and nothing beside them moved
    assert b.check() == [] and b.read(GP0) == [250]
    n = b.traffic()
    assert n["base"]["beats"] <= 16 * n["base"]["bursts"] and n["out"]["words"] == n["base"]["words"] + n["frame"]["words"]


def test_the_dma_says_what_went_wrong_and_goes_on_after_a_reset(loop):
    b, base, frame, out = loop
    good, dst = b.allocate((40,), np.uint32), b.allocate((40,), np.uint32)
    good[:] = np.arange(40)
    # a buffer that is full before the packet ends
    out.transfer(b.allocate((8,), np.uint32))
    base.transfer(good)
    with pytest.raises(DmaError, match="full before the packet ended"):
        out.wait()
    out.transfer(dst)                                                           # the rest of the packet
    assert base.wait() == 160 and out.wait() == 128 and list(dst[:32]) == list(range(8, 40))
    # an address nobody answers for: read
    bad = b.allocate((64,), np.uint32)
    bad.physical_address = 0x40
    frame.transfer(bad)
    with pytest.raises(DmaError, match="refused an address"):
        frame.wait()
    # ... and write: the transfer ends, and memory is as it was
    out.transfer(bad)
    before = b.memory.copy()
    base.transfer(good)
    assert base.wait() == 160
    with pytest.raises(DmaError, match="refused an address"):
        out.wait()
    assert (b.memory == before).all()
    # all three channels work again
    for send in (base, frame):
        dst[:] = 0
        out.transfer(dst)
        send.transfer(good)
        assert send.wait() == out.wait() == 160 and list(dst) == list(range(40))
    # what the calls refuse
    frame.transfer(good)
    with pytest.raises(DmaError, match="still has a transfer"):
        frame.transfer(good)
    with pytest.raises(TimeoutError):
        frame.patience = 3
        frame.wait()                                                            # no receive buffer: the packet cannot leave
    with pytest.raises(DmaError, match="busy"):
        Dma(frame.mmio, 0x100)
    odd = b.allocate((4,), np.uint32)
    odd.physical_address += 2
    with pytest.raises(ValueError, match="word address"):
        base.transfer(odd)
    assert b.check() == []


def test_registers_answer_bursts_word_by_word(loop):
    b, base, _, out = loop
    at = GP0 + DMA
    b.write(at + 0x18, [0x12345678])
    b.write(at + 0x48, [0x9ABCDEF0])
    assert b.read(at + 0x18) == [0x12345678] and b.read(at + 0x48) == [0x9ABCDEF0] and b.read(at + 0x118) != [0x12345678]
    whole = b.read(at, 16)                                                      # 0x00 .. 0x3C in one burst
    assert whole == [b.read(at + 4 * k)[0] for k in range(16)] and whole[6] == 0x12345678
    assert b.read(at + 0x18, 5, fixed=True) == [0x12345678] * 5
    with pytest.raises(RuntimeError, match="response 3"):
        b.read(at + 0x1F8, 4)                                                   # the burst leaves the block after two words
    assert b.read(at + 0x34)[0] & (CUT | DECERR) == 0 and b.read(at + 0x30 + LENGTH) == [0]
    assert b.check() == []


@needs_sim
def test_a_bridge_that_takes_an_address_in_reset_is_found_out(tmp_path, monkeypatch):
    """The PS is not in the reset of the logic. An address taken then is never answered, and the PS waits for ever."""
    shutil.copytree(rtl.RTL, tmp_path / "rtl")
    bridge = tmp_path / "rtl" / "accord_gp_bridge.v"
    text, line = bridge.read_text(encoding="utf-8"), "assign s_awready = wstate == IDLE & rst_n;"
    assert text.count(line) == 1
    bridge.write_text(text.replace(line, "assign s_awready = wstate == IDLE;"), encoding="utf-8")
    monkeypatch.setattr(rtl, "RTL", tmp_path / "rtl")
    assert any("not at rest in reset" in said for said in SimulatedZynq(loop=True, quiet=True).check())


@needs_sim
def test_verilog_for_another_contract_is_refused():
    from accord.demo import hls_stress_contract
    with pytest.raises(ValueError, match="another contract"):
        SimulatedZynq(hls_stress_contract())
