"""The comparison the board bring-up script makes (hw/ultra96/bringup.py), exercised without a board.

The "board" here is the software PL behind the driver fakes of tests/test_driver.py. The script's own replay
and comparison functions must report nothing for a faithful board, must stay in step when the board retires
frames at their deadline, and must report a board that differs.
"""
import importlib.util
from pathlib import Path

import numpy as np

from accord import stream as st
from accord.demo import hls_test_contract
from accord.pl import PL
from test_driver import Board, batch

ROOT = Path(__file__).resolve().parents[1]


def load_bringup():
    spec = importlib.util.spec_from_file_location("accord_bringup", ROOT / "hw" / "ultra96" / "bringup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_faithful_board_shows_no_difference():
    bu = load_bringup()
    c = hls_test_contract()
    board = Board(c)
    drv = board.driver()
    drv.start()
    zB, H = batch(c, 40, 6)
    pl = PL(c)
    got, model = [], []
    for lo in range(0, 40, 16):
        g = drv.infer(zB[lo:lo + 16], H[lo:lo + 16])
        got += g
        model += bu.replay(pl, g, zB[lo:lo + 16], H[lo:lo + 16])
    assert bu.compare(got, model) == [] and bu.compare_counters(drv.counters(), bu.model_counters(pl)) == []
    assert sum(r["commit"] for r in got) > 0 and sum(r["exit"] for r in got) > 0


def test_frames_the_board_retires_at_its_deadline_keep_the_model_in_step():
    bu = load_bringup()
    c = hls_test_contract()

    class LateBoard(Board):                    # the timer of this board expires for every third frame with relation work
        def __init__(self, c):
            super().__init__(c)
            self.served = 0
            inner = self.pl.checker.frame

            def frame(base, evidence, witness, payload, **kw):
                self.served += 1
                return inner(base, evidence, witness, payload, deadline_expired=self.served % 3 == 0)
            self.pl.checker.frame = frame

    board = LateBoard(c)
    drv = board.driver()
    drv.start()
    zB, H = batch(c, 30, 8)
    got = drv.infer(zB, H)
    late = [f for f, r in enumerate(got) if not r["exit"] and not r["deadline_ok"]]
    assert len(late) >= 5 and all(np.array_equal(got[f]["z"], zB[f]) and not got[f]["commit"] for f in late)
    pl = PL(c)
    model = bu.replay(pl, got, zB, H)
    assert bu.compare(got, model) == [] and bu.compare_counters(drv.counters(), bu.model_counters(pl), len(late)) == []
    assert drv.counters() == bu.model_counters(pl)         # here the deadline had passed before anything was taken: all equal


def run_late(c, zB, H, serve):
    """A board that serves one burst through ``serve(pl, n, base)``; its outputs, its counters, and the bring-up
    comparison with the model."""
    bu = load_bringup()
    pl = PL(c)
    a = c.a
    bases = [st.pack_base(a, n, 0, z) for n, z in enumerate(zB)]
    for n, (z, h) in enumerate(zip(zB, H)):
        pl.offer(st.pack_frame(a, n, 0, z, h))
    got = [st.unpack_out(a, serve(pl, n, b)) for n, b in enumerate(bases)]
    while pl.produce():
        pass
    late = sum(not r["exit"] and not r["deadline_ok"] for r in got)
    board, model_pl = bu.model_counters(pl), PL(c)
    model = bu.replay(model_pl, got, zB, H)
    return bu, got, late, board, bu.model_counters(model_pl), bu.compare(got, model)


def test_a_board_whose_producer_skipped_late_frames_shows_no_difference():
    """Frames 3 to 6 retire at their deadline before the producer comes to them, and it skips them."""
    c = hls_test_contract()
    zB, H = batch(c, 12, 21)

    def serve(pl, n, base):
        # the producer gets no further than frame 2 until frame 6 has left
        while (n > 6 or pl.producer.admitted < 3) and pl.produce():
            pass
        return pl.serve(base, deadline_expired=3 <= n <= 6)
    bu, got, late, board, model, diffs = run_late(c, zB, H, serve)
    assert late >= 3 and board["producer"]["skipped"] == late and model["producer"]["skipped"] == 0
    assert board["checker"]["dropped"] == 0 < model["checker"]["dropped"] and board["producer"]["W"] < model["producer"]["W"]
    assert diffs == [] and bu.compare_counters(board, model, late) == []
    assert sum(r["commit"] for r in got[7:]) > 0           # the frames behind them are served
    # bounds still catch a board that did more than it can have done
    board["producer"]["skipped"] = late + 1
    assert any("only" in d for d in bu.compare_counters(board, model, late))
    board["producer"]["skipped"] = late
    board["producer"]["W"] = model["producer"]["W"] + 1
    board["checker"]["commit"] += 1
    assert len(bu.compare_counters(board, model, late)) == 2


def test_a_board_whose_deadline_passes_among_the_records_shows_no_difference():
    """The timer expires after the checker has dealt with three records of frame 4."""
    c = hls_test_contract()
    zB, H = batch(c, 10, 22)

    def serve(pl, n, base):
        while pl.produce():
            pass
        if n != 4:
            return pl.serve(base)
        steps, answer, checked = pl.checker.steps(base), None, 0
        while True:
            try:
                ask = steps.send(answer)
            except StopIteration as done:
                pl.retired += 1
                return done.value
            if ask[0] == "poll":
                answer = (True, None, None) if checked == 3 else (
                    False, pl.evidence.popleft() if ask[1] and pl.evidence else None, pl.witness.popleft() if ask[2] and pl.witness else None)
            elif ask[0] == "row":
                answer = pl.payload.read_row(ask[1], ask[2])
            else:
                checked += ask[0] == "checked"
                answer = None
    bu, got, late, board, model, diffs = run_late(c, zB, H, serve)
    assert late == 1 and not got[4]["commit"] and np.array_equal(got[4]["z"], zB[4])
    assert board["checker"]["grants"] > model["checker"]["grants"] and board["checker"]["dropped"] < model["checker"]["dropped"]
    assert diffs == [] and bu.compare_counters(board, model, late) == []
    assert bu.compare_counters(board, model) != []         # without knowing of the late frame these are differences


def test_a_board_that_differs_is_reported():
    bu = load_bringup()
    c = hls_test_contract()
    board = Board(c)
    drv = board.driver()
    zB, H = batch(c, 12, 9)
    got = drv.infer(zB, H)
    pl = PL(c)
    model = bu.replay(pl, got, zB, H)
    f = next(i for i, r in enumerate(got) if r["commit"])
    got[f]["z"] = got[f]["z"].copy()
    got[f]["z"][0] += 1                                    # one visible logit off by one
    got[f + 1 if f + 1 < len(got) else 0]["flags"] ^= 1    # and a flag word
    diffs = bu.compare(got, model)
    assert any("visible logits" in d for d in diffs) and len(diffs) >= 2
    counters = drv.counters()
    counters["checker"]["commit"] += 1
    assert bu.compare_counters(counters, bu.model_counters(pl)) == ["checker counter commit: board %d, model %d"
                                                                    % (counters["checker"]["commit"], counters["checker"]["commit"] - 1)]
    assert bu.compare(got[:-1], model)[-1].startswith("11 output packets from the board")
