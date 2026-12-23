"""The comparison the board bring-up script makes (hw/ps/bringup.py), exercised without a board.

The "board" here is the software PL behind the driver fakes of tests/test_driver.py. The script's own replay
and comparison functions must report nothing for a faithful board, must stay in step when the board retires
frames at their deadline, and must report a board that differs.
"""
import importlib.util
from pathlib import Path

import numpy as np

from accord.demo import hls_test_contract
from accord.pl import PL
from test_driver import Board, batch

ROOT = Path(__file__).resolve().parents[1]


def load_bringup():
    spec = importlib.util.spec_from_file_location("accord_bringup", ROOT / "hw" / "ps" / "bringup.py")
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
    assert bu.compare(got, model) == [] and bu.compare_counters(drv.counters(), bu.model_counters(pl)) == []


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
