#!/usr/bin/env python3
"""The overlay of the Ultra96-V2 at work without a board: its complete programmable logic (hw/rtl/accord_ultra96.v) under the
PS driver, with the network for handwritten digits (models/digits).

    python3 hw/ultra96/run.py                 every scenario, a line each
    python3 hw/ultra96/run.py --only smoke    a table with the frames
    python3 hw/ultra96/run.py --check         ... compared with ledger/ultra96_overlay.json
    python3 hw/ultra96/run.py --write         ... which is written again

The driver writes registers through M_AXI_HPM0_FPD, the DMA of the design fetches images and stores results through
S_AXI_HP0_FPD, and a model of the memory answers (hw/ultra96/model.cpp). Every scenario compares what comes out with the
integer reference and asks the memory port whether an AXI4 rule was broken.

smoke     digits one at a time: every word, flag and counter
burst     digits in one call of the driver: how many frames per second the PS sees at 200 MHz
memory    the same digits with a quick, an ordinary and a slow memory: the same results, other times
stalled   the producer IP is never started: the base engine runs on at its own pace, and base logits leave at the deadline
copy      the DMA with its streams joined copies memory, at every alignment and many lengths

Cycles are those of a simulation. The memory's delays are assumptions, not those of a particular controller, and 200 MHz is
the clock of the paper, not a timing report.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from accord.demo import Digits                                                        # noqa: E402
from accord.rtl import missing                                                        # noqa: E402
from accord.ultra96 import DMA, HPM0, Dma, SimulatedUltra96                           # noqa: E402

LEDGER = ROOT / "ledger" / "ultra96_overlay.json"
MANNERS = {"quick": (8, 0, 0.0), "ordinary": (30, 20, 0.2), "slow": (90, 200, 0.6)}   # delay, jitter (cycles), share of idle cycles
MHZ = 200


def kind(r: dict) -> str:
    return "exit" if r["exit"] else "commit" if r["commit"] else "base logits"


def words(r: dict) -> tuple:
    return r["frame"], r["epoch"], r["flags"], list(r["z"])


def spread(v) -> dict:
    v = sorted(int(x) for x in v)
    return {"min": v[0], "median": float(np.median(v)), "max": v[-1]}


def board_for(net: Digits, manner: str, seed: int, **kw) -> SimulatedUltra96:
    delay, jitter, refuse = MANNERS[manner]
    return SimulatedUltra96(net.contract, net.tables, net.rtl, seed=seed, delay=delay, jitter=jitter, refuse=refuse, **kw)


def serve(net: Digits, pick: list[int], manner: str, seed: int) -> tuple[list[dict], dict, dict]:
    """Digits one at a time on the simulated overlay, compared with the reference; times as the PS and as the PL see them."""
    board = board_for(net, manner, seed)
    a, b = board.driver(epoch=1), net.board().driver(epoch=1)
    a.start()
    b.start()
    rows = []
    for f, k in enumerate(pick):
        t0 = board.cycle
        got, want = a.classify(net.images[k])[0], b.classify(net.images[k])[0]
        assert words(got) == words(want), f"digit {k} differs from the reference"
        rows.append({"digit": k, "label": int(net.labels[k]), "says": int(np.argmax(got["z"])), "outcome": kind(got), "in_system": a.probe()["last_age"],
                     "for_the_ps": board.cycle - t0})
    assert a.counters() == b.counters(), "the counters differ from those of the reference"
    broken = board.check()
    assert not broken, f"rules of the ports broken: {broken}"
    return rows, board.traffic(), a.probe()


def smoke(net: Digits) -> dict:
    rows, traffic, probe = serve(net, net.asking(8) + net.easy(4), "ordinary", 7)
    of = lambda what, exits: spread(r[what] for r in rows if (r["outcome"] == "exit") == exits)      # noqa: E731
    return {"frames": len(rows), "equals_reference": True, "outcomes": {k: sum(r["outcome"] == k for r in rows) for k in ("commit", "base logits", "exit")},
            "relation_frames": {"in_system": of("in_system", False), "for_the_ps": of("for_the_ps", False)},
            "exit_frames": {"in_system": of("in_system", True), "for_the_ps": of("for_the_ps", True)}, "traffic": traffic,
            "beats_per_burst": {k: round(v["beats"] / v["bursts"], 1) for k, v in traffic.items()}, "expired": probe["expired_events"], "table": rows}


def burst(net: Digits) -> dict:
    n = 32
    pick = (net.asking(n // 4) + net.easy(n))[:n]
    pick = [pick[(5 * k) % n] for k in range(n)]                                 # hard and easy ones mixed
    board = board_for(net, "ordinary", 3)
    a, b = board.driver(), net.board().driver()
    a.start()
    b.start()
    t0 = board.cycle
    got = a.classify(net.images[pick])
    cycles = board.cycle - t0
    assert [words(r) for r in got] == [words(r) for r in b.classify(net.images[pick])] and board.check() == []
    p = a.probe()
    return {"frames": n, "equals_reference": True, "outcomes": {k: [kind(r) for r in got].count(k) for k in ("commit", "base logits", "exit")},
            "cycles": cycles, "cycles_per_frame": round(cycles / n, 1), "frames_per_second_at_200_mhz": round(MHZ * 1e6 * n / cycles, 1),
            "max_in_system": p["max_in_system"], "passed_over": p["passed_over"], "largest_age": p["max_age"], "expired": p["expired_events"]}


def memory(net: Digits) -> dict:
    out = {}
    pick = net.asking(3) + net.easy(2)
    for name in MANNERS:
        rows, _, _ = serve(net, pick, name, 5)
        out[name] = {"delay": MANNERS[name][0], "jitter": MANNERS[name][1], "idle_share": MANNERS[name][2],
                     "for_the_ps": spread(r["for_the_ps"] for r in rows if r["outcome"] != "exit")}
    return {"frames": len(pick), "equals_reference": True, **out}


def stalled(net: Digits) -> dict:
    """Nothing starts the producer IP. The base engine does not notice: its logits come at the same pace, frames that exit leave
    at once, and the others retire their base logits at the deadline."""
    board = board_for(net, "ordinary", 3)
    drv = board.driver()
    drv.checker.autostart()
    pick = [net.asking(2)[0], net.easy(2)[0], net.asking(2)[1], net.easy(2)[1]]
    got = drv.classify(net.images[pick])
    p = drv.probe()
    for r, k in zip(got, pick):
        assert list(r["z"]) == list(net.logits[k]) and not r["commit"] and (r["exit"] or not r["deadline_ok"]), "a frame without a producer did not retire its base logits"
    assert board.check() == [] and p["passed_over"] + p["occ_frame"] > 0
    return {"frames": len(pick), "outcomes": [kind(r) for r in got], "expired": p["expired_events"], "largest_age": p["max_age"],
            "t_max": net.contract.t_max, "lattices_passed_over": p["passed_over"], "payload_written": p["payload_written"]}


def copy(net: Digits) -> dict:
    """Memory to memory through the read and the write channel, for random addresses and lengths."""
    board = SimulatedUltra96(net.contract, loop=True, seed=5)
    regs, rng, half = board.mmio(HPM0 + DMA, 0x200), random.Random(4), board.size // 2
    channel = lambda at, **kw: Dma(regs, at, pause=lambda: board.run(4), **kw)                       # noqa: E731
    send, recv = channel(0x000), channel(0x030, receives=True)
    total, copies = 0, 400
    for k in range(copies):
        board.manner(rng.choice((1, 5, 40)), rng.choice((0, 3, 60)), rng.choice((0, 0.1, 0.5)))
        n = rng.choice((1, 2, 3, rng.randrange(1, 40), rng.randrange(1, 700)))
        board.memory[:] = rng.randrange(256)
        src = board.allocate((n,), np.uint32, at=4 * rng.randrange(3000))
        src[:] = np.random.default_rng(k).integers(0, 1 << 32, n, dtype=np.uint32)
        at = half + 4 * rng.randrange(3000)
        dst = board.allocate((n + rng.choice((0, 0, 1, 5)),), np.uint32, at=at)
        want = board.memory[half:].copy()
        want[at - half:at - half + 4 * n] = np.frombuffer(src.tobytes(), np.uint8)
        recv.transfer(dst)
        send.transfer(src)
        assert send.wait() == recv.wait() == 4 * n and (board.memory[half:] == want).all(), f"copy {k} is wrong"
        total += n
    assert board.check() == []
    # a long copy at full speed: how much of the way back to memory the joined streams use
    board.manner(8, 0, 0.0)
    src, dst = board.allocate((4096,), np.uint32, at=0), board.allocate((4096,), np.uint32, at=half)
    src[:] = np.arange(4096)
    recv.transfer(dst)
    t0 = board.cycle
    send.transfer(src)
    recv.wait()
    assert (dst == src).all()
    return {"copies": copies, "words": total, "wrong_bytes": 0, "traffic": board.traffic(), "cycles_for_4096_words": board.cycle - t0}


SCENARIOS = {"smoke": smoke, "burst": burst, "memory": memory, "stalled": stalled, "copy": copy}
BULK = {"table"}


def headline(name: str, r: dict) -> str:
    if name == "smoke":
        a, b = r["relation_frames"], r["exit_frames"]
        return (f"{r['frames']} digits through registers, DMA and memory, every word equal; from the driver's call to the last word in memory "
                f"{b['for_the_ps']['median']:,.0f} cycles for an exit, {a['for_the_ps']['median']:,.0f} with relation work (medians)")
    if name == "burst":
        return f"{r['frames']} digits in one call, every word equal: {r['cycles_per_frame']:,.0f} cycles per frame, {r['frames_per_second_at_200_mhz']:,.0f} frames per second at 200 MHz"
    if name == "memory":
        return "the same results at any speed of the memory: " + ", ".join(f"{k} {r[k]['for_the_ps']['median']:,.0f}" for k in MANNERS) + " cycles per frame (median)"
    if name == "stalled":
        return (f"no producer: {r['outcomes'].count('exit')} frames exit, {r['outcomes'].count('base logits')} leave with their base logits, "
                f"the last after {r['largest_age']:,} of {r['t_max']:,} cycles")
    return f"{r['copies']} copies of {r['words']:,} words at random addresses and lengths, no byte wrong; 4,096 words in {r['cycles_for_4096_words']:,} cycles"


def table(r: dict) -> None:
    print("digit  label  answer  outcome       cycles in the system    from call to result  equal to the reference")
    for row in r["table"]:
        print(f"{row['digit']:5}  {row['label']:5}  {row['says']:6}  {row['outcome']:11} {row['in_system']:16,} {row['for_the_ps']:20,}      yes")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", default=None, choices=list(SCENARIOS))
    ap.add_argument("--check", action="store_true", help="compare with ledger/ultra96_overlay.json")
    ap.add_argument("--write", action="store_true", help="rewrite ledger/ultra96_overlay.json")
    args = ap.parse_args(argv)
    if missing():
        print("missing: " + ", ".join(missing()) + " (apt install verilator g++ make)", file=sys.stderr)
        return 2
    net, results = Digits(), {}
    for name in args.only or SCENARIOS:
        t0 = time.time()
        try:
            r = SCENARIOS[name](net)
        except AssertionError as e:
            print(f"FAIL {name:8} {e}")
            return 1
        if name == "smoke":
            table(r)
        print(f"PASS {name:8} {headline(name, r)}  [{time.time() - t0:.0f} s]")
        results[name] = json.loads(json.dumps({k: v for k, v in r.items() if k not in BULK}))
    book = json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.is_file() else {}
    if args.write:
        book = {"what": "simulated runs of hw/rtl/accord_ultra96.v, the programmable logic of the Ultra96-V2 overlay, under the PS driver (hw/ultra96/run.py)",
                "cycles": "clock cycles of generated and hand-written RTL with a modelled memory; no measurement on a device",
                "scenarios": {**book.get("scenarios", {}), **results}}
        LEDGER.write_text(json.dumps(book, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {LEDGER.relative_to(ROOT)}")
    if args.check:
        wrong = [k for k, r in results.items() if book.get("scenarios", {}).get(k) != r]
        print("FAIL: differs from ledger/ultra96_overlay.json: " + ", ".join(wrong) if wrong else f"{len(results)} scenarios equal ledger/ultra96_overlay.json")
        return 1 if wrong else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
