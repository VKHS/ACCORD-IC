"""The PS driver (accord/driver.py) over a software PL: DMA and control, nothing else.

The fakes offer the PYNQ calls the driver uses (DMA channels with ``transfer`` and ``wait``, ``allocate``, an
MMIO with ``read`` and ``write``) and put the PL model of accord/pl.py behind them. The receive channel ends
its transfer at TLAST as an AXI DMA does, and the board model sets TLAST where the checker IP sets it: on
every ``burst``-th output packet. A burst waits at the producer's port, and the producer runs ahead of the
checker as far as its frame window allows.
"""
import numpy as np
import pytest

from accord import stream as st
from accord.demo import hls_test_contract
from accord.driver import SCHEDULERS, AccordDriver
from accord.evidence import trunk
from accord.pipeline import run_frame
from accord.pl import PL
from accord.regmap import AP_AUTORESTART, AP_START, RegMap


class Board:
    """A software PL behind DMA channels and AXI4-Lite registers."""

    def __init__(self, c, garble_id: bool = False, producer_dead: bool = False):
        self.c, self.pl = c, PL(c)
        self.size = st.sizes(c.a, c.ncls)
        self.pending = {}
        self.out = None
        self.garble_id, self.producer_dead = garble_id, producer_dead
        self.burst, self.out_count = 1, 0
        self.widest = 0                                        # most frames the producer was ahead of retirement
        self.writes = {"producer": [], "checker": []}
        self.transfers = []

    # ---- DMA
    class Channel:
        def __init__(self, board, name):
            self.board, self.name = board, name

        def transfer(self, buf):
            b = self.board
            b.transfers.append((self.name, len(buf)))
            if self.name == "out":
                b.out = buf
                return
            b.pending[self.name] = np.array(buf, dtype=np.uint32)
            if len(b.pending) == 2:
                base, frames = b.pending.pop("base"), b.pending.pop("frame")
                nb, nf, no = b.size["base"], b.size["frame"], b.size["out"]
                open_ = True                                   # the receive transfer still takes words
                if not b.producer_dead:
                    for f in range(len(frames) // nf):         # the DMA holds the burst at the producer's port
                        b.pl.offer([int(w) for w in frames[f * nf:(f + 1) * nf]])
                for f in range(len(base) // nb):
                    while b.pl.produce():                      # the producer runs as far ahead as its frame window allows
                        pass
                    b.widest = max(b.widest, b.pl.producer.admitted - b.pl.retired)
                    words = b.pl.serve([int(w) for w in base[f * nb:(f + 1) * nb]])
                    if b.garble_id:
                        words[0] ^= 1
                    b.out_count += 1
                    tlast = b.out_count >= b.burst             # as the checker IP sets it
                    if tlast:
                        b.out_count = 0
                    if open_:
                        b.out[f * no:(f + 1) * no] = words
                        open_ = not tlast                      # an AXI DMA ends the transfer at TLAST

        def wait(self):
            pass

    @staticmethod
    def allocate(shape, dtype):
        return np.zeros(shape, dtype=dtype)

    # ---- AXI4-Lite
    REGMAP = {"producer": {"control": {"ap_ctrl": 0x00}, "scalars": {"SCHEDULER": {"addr": 0x10, "bits": 32},
                                                                       "SLACK": {"addr": 0x18, "bits": 64}},
                           "arrays": {"COUNTERS": {"base": 0x80, "high": 0xFF, "width": 32, "depth": st.PC_COUNT}}},
              "checker": {"control": {"ap_ctrl": 0x00}, "scalars": {"BURST": {"addr": 0x10, "bits": 32}},
                          "arrays": {"COUNTERS": {"base": 0x80, "high": 0xFF, "width": 32, "depth": st.CC_COUNT}}}}

    def mmio(self, which):
        board = self

        class MMIO:
            def read(self, addr):
                counters = board.pl.producer.counters if which == "producer" else board.pl.checker.counters
                return counters[(addr - 0x80) // 4] if addr >= 0x80 else 0

            def write(self, addr, value):
                board.writes[which].append((addr, value))
                if which == "checker" and addr == 0x10:
                    board.burst = value
                if which == "producer" and addr == 0x10:
                    board.pl.producer.scheduler = {v: k for k, v in SCHEDULERS.items()}[value]
                if which == "producer" and addr == 0x18:
                    board.slack_lo = value
                if which == "producer" and addr == 0x1C:
                    v = (value << 32) | board.slack_lo
                    board.pl.producer.slack = v - (1 << 64) if v >> 63 else v
        return MMIO()

    def driver(self, **kw):
        return AccordDriver(self.c, send_base=self.Channel(self, "base"), send_frame=self.Channel(self, "frame"),
                            recv_out=self.Channel(self, "out"), allocate=self.allocate,
                            producer=RegMap(self.mmio("producer"), self.REGMAP["producer"]),
                            checker=RegMap(self.mmio("checker"), self.REGMAP["checker"]), **kw)


def batch(c, n, seed):
    rng = np.random.default_rng(seed)
    H = rng.integers(-60, 61, (n, c.a.N, c.a.D))
    zB = np.rint(rng.normal(0, 60000, (n, c.ncls))).astype(np.int64)
    zB[::6] *= 60                                     # some frames exit
    return zB, H


@pytest.mark.parametrize("scheduler,slack", [("gap", -1), ("level", 8)])
def test_driver_streams_frames_and_gets_the_reference_result(scheduler, slack):
    c = hls_test_contract()
    board = Board(c)
    drv = board.driver(epoch=5)
    drv.start(scheduler=scheduler, slack=slack)
    assert (0x00, AP_START | AP_AUTORESTART) in board.writes["producer"] and (0x00, AP_START | AP_AUTORESTART) in board.writes["checker"]
    assert board.pl.producer.scheduler == scheduler and board.pl.producer.slack == slack
    zB, H = batch(c, 36, 1)
    res = drv.infer(zB, H)
    assert board.burst == 36                              # one receive transfer for the whole burst
    assert board.transfers == [("out", 36 * board.size["out"]), ("base", 36 * board.size["base"]), ("frame", 36 * board.size["frame"])]
    exits = commits = 0
    for f, r in enumerate(res):
        ref = run_frame(c, zB[f], trunk(c, H[f], f, 5), scheduler=scheduler, slack=slack)
        np.testing.assert_array_equal(r["z"], ref.z)
        assert r["frame"] == f and r["epoch"] == 5 and r["commit"] == bool(ref.c_commit) and r["exit"] == ref.exit and r["id_ok"]
        exits += ref.exit
        commits += ref.c_commit
    assert exits > 0 and commits > 0
    cnt = drv.counters()
    assert cnt["checker"]["frames"] == cnt["producer"]["frames"] == 36
    assert cnt["checker"]["exit"] == exits and cnt["checker"]["commit"] == commits
    assert sum(cnt["producer"]["stop_depth"]) == cnt["producer"]["req_r1"] + cnt["producer"]["req_r2"]
    assert sum(cnt["checker"]["reasons"].values()) == cnt["producer"]["req_r1"] + cnt["producer"]["req_r2"]
    assert cnt["checker"]["reasons"]["ok"] == cnt["checker"]["grants"] and cnt["checker"]["dropped"] == 0
    assert cnt["checker"]["rframe0"] + cnt["checker"]["rframe1"] + cnt["checker"]["rframe2"] == 36 - exits
    # inside the burst the producer ran ahead as far as its frame window allows, and no further; the read port
    # of the payload buffer served granted rows only, each once per frame
    assert board.widest == c.a.NONREUSE and not board.pl.frames
    assert cnt["checker"]["rows"] == len(board.pl.payload.reads) == len(set(board.pl.payload.reads)) > 0
    # a second burst of another length continues the frame IDs
    res2 = drv.infer(zB[:5], H[:5])
    assert board.burst == 5 and [r["frame"] for r in res2] == [36, 37, 38, 39, 40] and all(r["id_ok"] for r in res2)
    assert drv.infer(zB[:0], H[:0]) == []


def test_frame_ids_wrap_without_reuse_and_the_epoch_moves_on():
    c = hls_test_contract()
    drv = Board(c).driver(epoch=0xFFFF)
    drv.next_id = (1 << c.a.ID_BITS) - 2
    zB, H = batch(c, 5, 2)
    res = drv.infer(zB, H)
    assert [r["frame"] for r in res] == [4094, 4095, 0, 1, 2] and all(r["id_ok"] for r in res)
    assert [r["epoch"] for r in res] == [0xFFFF, 0xFFFF, 0, 0, 0]          # (ID, epoch) pairs never repeat
    tags = set()
    d2 = Board(c).driver()
    for _ in range(3 * 4096 + 5):
        tags.add(d2.frame_id())
    assert len(tags) == 3 * 4096 + 5


def test_a_dead_producer_does_not_stop_the_base_logits():
    """The base channel does not depend on the producer: with a producer that sends nothing, every frame still
    retires, with its base logits (and DeadlineOK false when it had relation work)."""
    c = hls_test_contract()
    board = Board(c, producer_dead=True)
    drv = board.driver()
    drv.start()
    zB, H = batch(c, 12, 4)
    res = drv.infer(zB, H)
    for f, r in enumerate(res):
        np.testing.assert_array_equal(r["z"], zB[f])
        assert not r["commit"] and (r["exit"] or not r["deadline_ok"])
    assert drv.counters()["checker"]["frames"] == 12 and drv.counters()["producer"]["frames"] == 0


def test_the_receive_transfer_ends_at_tlast_so_the_burst_register_matters():
    c = hls_test_contract()
    board = Board(c)
    drv = board.driver()
    zB, H = batch(c, 4, 5)
    drv.checker = None                                    # a driver that does not set the burst register
    with pytest.raises(RuntimeError, match="frame ID"):   # only the first output packet arrived
        drv.infer(zB, H)


def test_an_output_packet_of_another_frame_is_an_error():
    c = hls_test_contract()
    drv = Board(c, garble_id=True).driver()
    zB, H = batch(c, 2, 3)
    with pytest.raises(RuntimeError, match="frame ID"):
        drv.infer(zB, H)


def test_the_driver_has_no_call_that_reaches_a_witness_or_a_grant():
    """The PS side moves frames and reads counters; it has no attribute that reads or writes PL internals. The
    probe of the shell gives it counts only: frames, cycles, words in a queue or through a port."""
    from accord import shell
    public = {n for n in dir(AccordDriver) if not n.startswith("_")}
    assert public == {"start", "counters", "frame_id", "classify", "infer", "pace", "probe", "clear_probe"}
    assert set(shell.PROBE) == {"id", "version", "retired", "in_system", "max_in_system", "expired_events", "last_age", "max_age",
                                "payload_written", "payload_read", "occ_base", "occ_evidence", "occ_witness", "occ_out", "occ_frame", "passed_over"}


def test_paced_bursts_change_the_transfers_and_not_the_results():
    c = hls_test_contract()
    zB, H = batch(c, 11, 31)
    one, paced = Board(c), Board(c)
    a, b = one.driver(), paced.driver(burst_max=4)
    a.start(), b.start()
    ra, rb = a.infer(zB, H), b.infer(zB, H)
    assert [(r["frame"], r["flags"], list(r["z"])) for r in ra] == [(r["frame"], r["flags"], list(r["z"])) for r in rb]
    assert a.counters() == b.counters() and len(one.transfers) == 3 and len(paced.transfers) == 9
    assert [n // st.sizes(c.a, c.ncls)["out"] for name, n in paced.transfers if name == "out"] == [4, 4, 3]
    assert b.infer(zB[:0], H[:0]) == [] and len(paced.transfers) == 9


def test_pace_takes_the_frame_interval_from_the_probe():
    from accord import shell
    c = hls_test_contract()
    limit = c.t_max - shell.guard(c)
    assert shell.frames_in_system(c) == 7 and limit == 77_968
    # seven frames in the system at most: below a seventh of the deadline any burst is served in time
    assert shell.frames_in_time(c, limit // 7) is None and shell.frames_in_time(c, limit // 7 + 1) == 6
    assert shell.frames_in_time(c, 31_000) == 2 and shell.frames_in_time(c, 60_000) == shell.frames_in_time(c, 10 * limit) == 1
    for interval in (12_000, 20_000, 31_000, 38_984, 38_985, 77_968):
        n = shell.frames_in_time(c, interval)
        assert n * interval <= limit < (n + 1) * interval
    with pytest.raises(ValueError):
        shell.frames_in_time(c, 0)

    class Probe:
        def read(self, addr):
            return {0x00: shell.PROBE_ID, 0x18: 161, 0x1C: 31_229}.get(addr, 0)       # the last frame was an exit
    drv = AccordDriver(c, send_base=None, send_frame=None, recv_out=None, allocate=None, shell=Probe())
    assert drv.burst_max is None and drv.pace() == 2 == drv.burst_max
    assert drv.pace(3_100) is None and drv.burst_max is None
    with pytest.raises(RuntimeError, match="no probe"):
        AccordDriver(c, send_base=None, send_frame=None, recv_out=None, allocate=None).pace()
