#!/usr/bin/env python3
"""The overlay of the PYNQ-Z2 at work without a board: its complete RTL (hw/rtl/accord_zynq.v) under the PS driver.

    python3 hw/pynq_z2/run.py                 every scenario, a line each
    python3 hw/pynq_z2/run.py --only smoke    a table with the frames
    python3 hw/pynq_z2/run.py --check         ... compared with ledger/zynq_overlay.json
    python3 hw/pynq_z2/run.py --write         ... which is written again
    python3 hw/pynq_z2/run.py --netlist build/pynq_z2/accord_pynq_z2.json
                                              smoke on the synthesised netlist (hw/pynq_z2/build.py) in place of the RTL: it has to
                                              repeat the record cycle for cycle; with --write the result goes to ledger/pynq_z2.json

The driver writes registers through the general-purpose port, the DMA of the design fetches and stores packets through the
high-performance port, and a model of the memory answers (hw/pynq_z2/model.cpp). Every scenario compares what comes out
with the integer reference and asks the memory port whether an AXI3 rule was broken.

smoke     frames one at a time: every word, flag and counter
memory    the same frames with a quick, an ordinary and a slow memory: the same results, other times
stalled   the producer IP is never started: base packets pass the standing frame channel, base logits leave at the deadline
copy      the DMA with its streams joined copies memory, at every alignment and many lengths

Cycles are those of a simulation. The memory's delays are assumptions, not those of a particular controller.
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from accord import stream as st                                                       # noqa: E402
from accord.demo import hls_test_contract                                             # noqa: E402
from accord.rtl import missing                                                        # noqa: E402
from accord.virtual import VirtualBoard, synthetic_frames                             # noqa: E402
from accord.zynq import DMA, GP0, IDLE, Dma, SimulatedZynq                            # noqa: E402

LEDGER = ROOT / "ledger" / "zynq_overlay.json"
MANNERS = {"quick": (8, 0, 0.0), "ordinary": (30, 20, 0.2), "slow": (90, 200, 0.6)}   # delay, jitter (cycles), share of idle cycles


def kind(r: dict) -> str:
    return "exit" if r["exit"] else "commit" if r["commit"] else "base logits"


def spread(v) -> dict:
    v = sorted(int(x) for x in v)
    return {"min": v[0], "median": float(np.median(v)), "max": v[-1]}


def serve(c, frames: int, manner: str, seed: int, netlist: list[Path] | None = None) -> tuple[list[dict], dict]:
    """Frames one at a time on the simulated overlay, compared with the reference; times as the PS and as the path see them."""
    delay, jitter, refuse = MANNERS[manner]
    board = SimulatedZynq(c, seed=seed, delay=delay, jitter=jitter, refuse=refuse, netlist=netlist)
    a, b = board.driver(epoch=1), VirtualBoard(c).driver(epoch=1)
    a.start()
    b.start()
    zB, H = synthetic_frames(c, frames, seed=seed)
    rows = []
    for f in range(frames):
        t0 = board.cycle
        got, want = a.infer(zB[f:f + 1], H[f:f + 1])[0], b.infer(zB[f:f + 1], H[f:f + 1])[0]
        assert (got["frame"], got["flags"], list(got["z"])) == (want["frame"], want["flags"], list(want["z"])), f"frame {f} differs from the reference"
        rows.append({"outcome": kind(got), "in_system": a.probe()["last_age"], "for_the_ps": board.cycle - t0})
    assert a.counters() == b.counters(), "the counters differ from those of the reference"
    broken = board.check()
    assert not broken, f"rules of the ports broken: {broken}"
    return rows, board.traffic()


def smoke(c, netlist: list[Path] | None = None) -> dict:
    rows, traffic = serve(c, 24, "ordinary", 7, netlist)
    worked = [r for r in rows if r["outcome"] != "exit"]
    n = traffic
    return {"frames": len(rows), "equals_reference": True, "outcomes": {k: sum(r["outcome"] == k for r in rows) for k in ("commit", "base logits", "exit")},
            "in_system": spread(r["in_system"] for r in worked), "for_the_ps": spread(r["for_the_ps"] for r in worked), "traffic": n,
            "beats_per_burst": {k: round(v["beats"] / v["bursts"], 1) for k, v in n.items()}, "table": rows}


def memory(c) -> dict:
    out = {}
    for name in MANNERS:
        rows, _ = serve(c, 10, name, 5)
        out[name] = {"delay": MANNERS[name][0], "jitter": MANNERS[name][1], "idle_share": MANNERS[name][2],
                     "for_the_ps": spread(r["for_the_ps"] for r in rows if r["outcome"] != "exit")}
    return {"frames": 10, "equals_reference": True, **out}


def stalled(c) -> dict:
    """Nothing starts the producer IP. The PS sends frame packets nobody takes, and then base packets."""
    board = SimulatedZynq(c, seed=3)
    drv = board.driver()
    drv.checker.write("burst", 3)
    drv.checker.autostart()
    zB, H = synthetic_frames(c, 3, seed=5, exits=False)

    def packets(values):
        b = board.allocate((len(values),), np.uint32)
        b[:] = np.asarray(values, dtype=np.int64) & 0xFFFFFFFF
        return b
    drv.send_frame.transfer(packets(np.concatenate([st.pack_frame(c.a, f, 0, zB[f], H[f]) for f in range(3)])))
    out = board.allocate((3 * drv.size["out"],), np.uint32)
    t0 = board.cycle
    drv.recv_out.transfer(out)
    drv.send_base.transfer(packets(np.concatenate([st.pack_base(c.a, f, 0, zB[f]) for f in range(3)])))
    drv.send_base.wait()
    base_in = board.cycle - t0
    drv.recv_out.wait()
    n = drv.size["out"]
    got = [st.unpack_out(c.a, [int(w) for w in out[f * n:(f + 1) * n]]) for f in range(3)]
    assert all(not r["commit"] and not r["deadline_ok"] and list(r["z"]) == list(z) for r, z in zip(got, zB)), "a frame without a producer did not retire its base logits"
    assert not drv.send_frame.status() & IDLE and board.check() == []
    return {"frames": 3, "outcomes": [kind(r) for r in got], "base_packets_sent_after": base_in, "frame_words_taken": board.traffic()["frame"]["words"],
            "ages": spread([drv.probe()["max_age"]])["max"], "frame_channel": "still waiting"}


def copy(c) -> dict:
    """Memory to memory through both read channels and the write channel, for random addresses and lengths."""
    board = SimulatedZynq(c, loop=True, seed=5)
    regs, rng, half = board.mmio(GP0 + DMA, 0x200), random.Random(4), board.size // 2
    channel = lambda at, **kw: Dma(regs, at, pause=lambda: board.run(4), **kw)                       # noqa: E731
    send, recv = (channel(0x000), channel(0x100)), channel(0x030, receives=True)
    words, copies = 0, 400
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
        s = send[rng.randrange(2)]
        s.transfer(src)
        assert s.wait() == recv.wait() == 4 * n and (board.memory[half:] == want).all(), f"copy {k} is wrong"
        words += n
    assert board.check() == []
    # a long copy at full speed: how much of the way back to memory the joined streams use
    board.manner(8, 0, 0.0)
    src, dst = board.allocate((4096,), np.uint32, at=0), board.allocate((4096,), np.uint32, at=half)
    src[:] = np.arange(4096)
    recv.transfer(dst)
    t0 = board.cycle
    send[0].transfer(src)
    recv.wait()
    assert (dst == src).all()
    return {"copies": copies, "words": words, "wrong_bytes": 0, "traffic": board.traffic(), "cycles_for_4096_words": board.cycle - t0}


SCENARIOS = {"smoke": smoke, "memory": memory, "stalled": stalled, "copy": copy}
BULK = {"table"}


def headline(name: str, r: dict) -> str:
    if name == "smoke":
        a, b = r["in_system"], r["for_the_ps"]
        return (f"{r['frames']} frames through registers, DMA and memory, every word equal; {a['median']:,.0f} cycles in the path (median), "
                f"{b['median']:,.0f} from the driver's call to the last word in memory")
    if name == "memory":
        return "the same results at any speed of the memory: " + ", ".join(f"{k} {r[k]['for_the_ps']['median']:,.0f}" for k in MANNERS) + " cycles per frame (median)"
    if name == "stalled":
        return (f"no producer: base packets are in after {r['base_packets_sent_after']:,} cycles, the frame channel waits with "
                f"{r['frame_words_taken']:,} words gone, {len(r['outcomes'])} frames leave with their base logits")
    return f"{r['copies']} copies of {r['words']:,} words at random addresses and lengths, no byte wrong; 4,096 words in {r['cycles_for_4096_words']:,} cycles"


def table(r: dict) -> None:
    print("frame  outcome       cycles in the path    from call to result  equal to the reference")
    for f, row in enumerate(r["table"]):
        print(f"{f:5}  {row['outcome']:11} {row['in_system']:14,} {row['for_the_ps']:20,}      yes")


def on_the_netlist(c, path: Path, write: bool) -> int:
    """The frames of the scenario smoke on the design as synthesised. It has to repeat what the RTL did, cycle for cycle."""
    sys.path.insert(0, str(HERE))
    from netlist import simulated
    t0 = time.time()
    r = smoke(c, simulated(path, ROOT / "build" / "netlist", shutil.which("yosys") or "yosys"))
    table(r)

    def shown(x: dict) -> dict:                                              # the words per stream drive LEDs in the chip and have no pin here
        return {**{k: v for k, v in x.items() if k not in BULK | {"traffic"}}, "traffic": {k: {n: m for n, m in v.items() if n != "words"} for k, v in x["traffic"].items()}}
    same = json.loads(json.dumps(shown(r))) == shown(json.loads(LEDGER.read_text(encoding="utf-8"))["scenarios"]["smoke"])
    print(f"{'PASS' if same else 'FAIL'} netlist  {r['frames']} frames on the synthesised netlist, every word equal to the reference; "
          + ("cycles, bursts and beats as in the record of the RTL" if same else "but cycles or bursts are not those of the RTL (ledger/zynq_overlay.json)") + f"  [{time.time() - t0:.0f} s]")
    if write and same:
        made = json.loads((ROOT / "ledger" / "pynq_z2.json").read_text(encoding="utf-8"))
        made["netlist"] = {"frames": r["frames"], "equals_reference": True, "cycles_as_the_rtl": True}
        (ROOT / "ledger" / "pynq_z2.json").write_text(json.dumps(made, indent=1) + "\n", encoding="utf-8")
        print("wrote ledger/pynq_z2.json")
    return int(not same)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", default=None, choices=list(SCENARIOS))
    ap.add_argument("--check", action="store_true", help="compare with ledger/zynq_overlay.json")
    ap.add_argument("--write", action="store_true", help="rewrite ledger/zynq_overlay.json")
    ap.add_argument("--netlist", type=Path, default=None, help="the synthesised design in place of the RTL, for the scenario smoke")
    args = ap.parse_args(argv)
    if missing():
        print("missing: " + ", ".join(missing()) + " (apt install verilator g++ make)", file=sys.stderr)
        return 2
    c, results = hls_test_contract(), {}
    if args.netlist:
        try:
            return on_the_netlist(c, args.netlist, args.write)
        except AssertionError as e:
            print(f"FAIL netlist  {e}")
            return 1
    for name in args.only or SCENARIOS:
        t0 = time.time()
        try:
            r = SCENARIOS[name](c)
        except AssertionError as e:
            print(f"FAIL {name:8} {e}")
            return 1
        if name == "smoke":
            table(r)
        print(f"PASS {name:8} {headline(name, r)}  [{time.time() - t0:.0f} s]")
        results[name] = json.loads(json.dumps({k: v for k, v in r.items() if k not in BULK}))
    book = json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.is_file() else {}
    if args.write:
        book = {"what": "simulated runs of hw/rtl/accord_zynq.v under the PS driver (hw/pynq_z2/run.py)",
                "cycles": "clock cycles of generated and hand-written RTL with a modelled memory; no measurement on a device",
                "scenarios": {**book.get("scenarios", {}), **results}}
        LEDGER.write_text(json.dumps(book, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {LEDGER.relative_to(ROOT)}")
    if args.check:
        wrong = [k for k, r in results.items() if book.get("scenarios", {}).get(k) != r]
        print("FAIL: differs from ledger/zynq_overlay.json: " + ", ".join(wrong) if wrong else f"{len(results)} scenarios equal ledger/zynq_overlay.json")
        return 1 if wrong else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
