"""The overlay of the Ultra96-V2 (hw/rtl/accord_ultra96.v, accord/ultra96.py), simulated from port to port.

* the PS driver, unmodified, serves images through registers, DMA and memory, and every word, flag and counter is the one of
  the integer reference, whatever the memory's timing; the ports never see an AXI4 rule broken;
* the DMA by itself copies memory for any word address and any length, touches no byte beside a transfer, and says what
  went wrong when an address is refused or a buffer is too small;
* the recorded scenarios of hw/ultra96/run.py repeat, among them a producer that never starts and holds nothing up;
* the class for the real board makes the calls PYNQ offers.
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
from accord.demo import Digits
from accord.ultra96 import ACCELERATOR, CUT, DECERR, DMA, HPM0, LENGTH, Dma, DmaError, SimulatedUltra96, Ultra96

ROOT = Path(__file__).resolve().parents[1]
needs_sim = pytest.mark.skipif(bool(rtl.missing()), reason="needs verilator, g++ and make")


def words(r) -> tuple:
    return r["frame"], r["epoch"], r["flags"], list(r["z"])


@pytest.fixture(scope="module")
def net():
    return Digits()


# ----------------------------------------------------------------------------------------- the whole overlay
@needs_sim
@pytest.mark.parametrize("delay,jitter,refuse", [(1, 0, 0.0), (30, 20, 0.2), (90, 200, 0.6)])
def test_the_driver_serves_images_through_registers_dma_and_memory(net, delay, jitter, refuse):
    board = SimulatedUltra96(net.contract, net.tables, net.rtl, seed=delay, delay=delay, jitter=jitter, refuse=refuse, quiet=True)
    a, b = board.driver(epoch=7), net.board().driver(epoch=7)
    for d in (a, b):
        d.start(scheduler="gap")
    pick = net.asking(4) + net.easy(2)
    x = a.classify(net.images[pick[:2]]) + a.classify(net.images[pick[2:]])                      # two calls, one after the other
    y = b.classify(net.images[pick[:2]]) + b.classify(net.images[pick[2:]])
    assert [words(r) for r in x] == [words(r) for r in y] and [r["exit"] for r in x] == [False] * 4 + [True] * 2
    assert a.counters() == b.counters() and board.check() == []
    n = board.traffic()
    assert (n["image"]["words"], n["out"]["words"]) == (6 * shell.image_words(), 6 * a.size["out"])
    # the probe of the shell answers through the same port; nothing lies beside the two blocks
    p = a.probe()
    assert board.read(HPM0 + ACCELERATOR + rtl.PROBE) == [shell.PROBE_ID] and p["retired"] == 6 and p["passed_over"] == p["expired_events"] == 0
    for hole in (0x300, 0x400, 0xFFC, 0x1200, 0x2000, 0x100000):
        with pytest.raises(RuntimeError, match="response 3"):
            board.read(HPM0 + hole)
        with pytest.raises(RuntimeError, match="response 3"):
            board.write(HPM0 + hole, [1])


def _run():
    spec = importlib.util.spec_from_file_location("accord_overlay_run", ROOT / "hw" / "ultra96" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@needs_sim
@pytest.mark.parametrize("name", ["smoke", "burst", "memory", "stalled", "copy"])
def test_the_scenarios_of_the_overlay_reproduce_the_ledger(net, name):
    run = _run()
    record = json.loads((ROOT / "ledger" / "ultra96_overlay.json").read_text())["scenarios"]
    assert set(record) == set(run.SCENARIOS)
    r = json.loads(json.dumps({k: v for k, v in run.SCENARIOS[name](net).items() if k not in run.BULK}))
    assert r == record[name]


@needs_sim
def test_the_class_for_the_board_makes_the_calls_of_pynq(net, monkeypatch, tmp_path):
    """A stand-in for the pynq package around the simulated overlay: the bitstream is loaded by its path, registers are pages
    of the PS, buffers come from ``allocate``, and images go through."""
    sim, calls = SimulatedUltra96(net.contract, net.tables, net.rtl, quiet=True), []

    class MMIO:
        def __init__(self, base_addr, length=4):
            self.base, self.length = base_addr, length

        def read(self, offset=0):
            assert 0 <= offset < self.length
            return sim.read(self.base + offset)[0]

        def write(self, offset, data):
            assert 0 <= offset < self.length
            sim.write(self.base + offset, [data])

    class Overlay:
        def __init__(self, bitfile_name):
            assert isinstance(bitfile_name, str) and Path(bitfile_name).is_file()                 # PYNQ refuses a Path
            assert Path(bitfile_name).with_suffix(".hwh").is_file()                                # and reads this file beside it
            calls.append("bitstream")

    fake = types.ModuleType("pynq")
    fake.MMIO, fake.Overlay, fake.allocate = MMIO, Overlay, lambda shape, dtype="u4": sim.allocate(shape, dtype)
    monkeypatch.setitem(sys.modules, "pynq", fake)
    for f in ("accord.bit", "accord.hwh"):
        (tmp_path / f).write_bytes(b"bits")
    (tmp_path / "contract.json").write_text(net.contract.to_json())
    (tmp_path / "overlay.json").write_text(json.dumps({"clock_mhz": 200}))
    board = Ultra96(tmp_path)
    assert calls == ["bitstream"] and board.about["clock_mhz"] == 200
    board.pause = lambda: sim.run(100)
    drv, ref = board.driver(), net.board().driver()
    for d in (drv, ref):
        d.start()
    pick = net.asking(2) + net.easy(1)
    assert [words(r) for r in drv.classify(net.images[pick])] == [words(r) for r in ref.classify(net.images[pick])] and sim.check() == []


@needs_sim
def test_verilog_for_another_contract_is_refused(net):
    from accord.demo import hls_test_contract
    with pytest.raises(ValueError, match="another contract"):
        SimulatedUltra96(hls_test_contract(), net.tables, net.rtl)
    with pytest.raises(ValueError, match="tables"):
        SimulatedUltra96(net.contract)


# ----------------------------------------------------------------------------------------- the DMA by itself
@pytest.fixture()
def loop():
    if rtl.missing():
        pytest.skip("needs verilator, g++ and make")
    b = SimulatedUltra96(loop=True, seed=5, quiet=True)
    dma = b.mmio(HPM0 + DMA, 0x200)
    how = dict(pause=b.pause, patience=2000)
    return b, Dma(dma, 0x000, **how), Dma(dma, 0x030, receives=True, **how)


def test_the_dma_copies_any_number_of_words_from_and_to_any_address(loop):
    b, send, recv = loop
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
        recv.transfer(dst)
        send.transfer(src)
        assert send.wait() == recv.wait() == 4 * n
        assert (b.memory[half:] == want).all(), (k, n, at)                      # the words are there, and nothing beside them moved
    assert b.check() == [] and b.read(HPM0) == [250]                            # the packets the loop has counted
    n = b.traffic()
    assert n["image"]["beats"] <= 16 * n["image"]["bursts"] and n["out"]["words"] == n["image"]["words"]


def test_the_dma_says_what_went_wrong_and_goes_on_after_a_reset(loop):
    b, send, recv = loop
    good, dst = b.allocate((40,), np.uint32), b.allocate((40,), np.uint32)
    good[:] = np.arange(40)
    # a buffer that is full before the packet ends
    recv.transfer(b.allocate((8,), np.uint32))
    send.transfer(good)
    with pytest.raises(DmaError, match="full before the packet ended"):
        recv.wait()
    recv.transfer(dst)                                                          # the rest of the packet
    assert send.wait() == 160 and recv.wait() == 128 and list(dst[:32]) == list(range(8, 40))
    # an address nobody answers for: write, and memory is as it was
    bad = b.allocate((64,), np.uint32)
    bad.physical_address = 0x40
    recv.transfer(bad)
    before = b.memory.copy()
    send.transfer(good)
    assert send.wait() == 160
    with pytest.raises(DmaError, match="refused an address"):
        recv.wait()
    assert (b.memory == before).all()
    # ... and read
    send.transfer(bad)
    with pytest.raises(DmaError, match="refused an address"):
        send.wait()
    # nothing of the refused address has reached the stream, and both channels work again
    dst[:] = 0
    recv.transfer(dst)
    send.transfer(good)
    assert send.wait() == recv.wait() == 160 and list(dst) == list(range(40))
    # what the calls refuse
    long = b.allocate((4000,), np.uint32)
    send.transfer(long)
    with pytest.raises(DmaError, match="still has a transfer"):
        send.transfer(good)
    with pytest.raises(TimeoutError):
        send.patience = 3
        send.wait()                                                             # no receive buffer: the packet cannot leave
    with pytest.raises(DmaError, match="busy"):
        Dma(send.mmio, 0x000)
    odd = b.allocate((4,), np.uint32)
    odd.physical_address += 2
    with pytest.raises(ValueError, match="word address"):
        recv.transfer(odd)
    assert b.check() == []


def test_registers_answer_bursts_word_by_word(loop):
    b, send, recv = loop
    at = HPM0 + DMA
    b.write(at + 0x18, [0x12345678])
    b.write(at + 0x48, [0x9ABCDEF0])
    assert b.read(at + 0x18) == [0x12345678] and b.read(at + 0x48) == [0x9ABCDEF0]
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
    bridge = tmp_path / "rtl" / "accord_reg_bridge.v"
    text, line = bridge.read_text(encoding="utf-8"), "assign s_awready = wstate == IDLE & rst_n;"
    assert text.count(line) == 1
    bridge.write_text(text.replace(line, "assign s_awready = wstate == IDLE;"), encoding="utf-8")
    monkeypatch.setattr(rtl, "RTL", tmp_path / "rtl")
    assert any("not at rest in reset" in said for said in SimulatedUltra96(loop=True, quiet=True).check())
