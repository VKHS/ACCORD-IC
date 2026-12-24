#!/usr/bin/env python3
"""Hardware-in-the-loop equivalence check on the board (PYNQ), relation-path overlay.

Loads the bitstream built by hw/pl/accord_overlay.tcl, starts the two IPs, streams recorded frames (base
logits and lattices) through the PL with ``accord.driver.AccordDriver`` and through the software model of the
PL (``accord.pl.PL``), and compares frame by frame the output packets (visible logits and flags) and, at the
end, every counter of both IPs. Any difference is reported; the exit status is 1 if there is one.

The model has no clock. A frame that the board retires at its deadline (DeadlineOK false) is a legitimate
outcome the model cannot predict: it must carry its base logits, it is counted separately, and the model is
told about it so that its queues stay in step with the board's. Counters that depend on when the deadline passed
(records checked, packets dropped, the work of the producer) are then compared as bounds.

The frames file holds ``H`` (frames, N, D) and ``zB`` (frames, classes), the ``calib.npz`` format of
``python -m accord.train.cli export``; ``--synthetic N`` takes seeded frames instead. The bitstream, the contract and the
register maps of the two IPs are the files hw/pl/build_overlay.sh collects in ``board/``:

    python hw/ps/bringup.py --bit board/accord.bit --contract board/contract.json --regmaps board/regmaps \
        --frames calib.npz --n 1000 --out bringup.json

On a PYNQ-Z2 with the overlay that open tools build (hw/pynq_z2), whose folder holds all of that:

    python hw/ps/bringup.py --pynq-z2 hw/pynq_z2/overlay --synthetic 200

Without a board the same script runs on the Verilog of the whole programmable logic (accord.rtl: the shell and
both IPs as the open HLS flow generates them, simulated with Verilator). There the comparison means something:

    python hw/ps/bringup.py --rtl --test-contract --synthetic 24
    python hw/ps/bringup.py --zynq --test-contract --synthetic 24       the overlay of the PYNQ-Z2, DMA and ports included

or on the virtual board (accord.virtual), which answers the driver's calls with the software PL. That rehearses
the session, the file formats and the report in a moment; it compares the model with itself:

    python hw/ps/bringup.py --virtual --test-contract --synthetic 200

With a probe to read, the first frames are served one at a time (--alone) and the bursts are then sized from the
slowest of them (AccordDriver.pace), so that no frame waits for its turn until its deadline has passed.

The report also carries the probe of the shell when the PS can reach it: frames retired, how often the
deadline expired, the slowest frame in cycles with the histogram of all frames, words through the two ports
of the payload buffer, and the highest occupancy of each queue.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

try:
    import accord  # noqa: F401
except ImportError:                                     # run from a checkout that is not installed
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from accord import stream as st
from accord.contract import Contract
from accord.pl import PL


def compare(board: list[dict], model: list[dict]) -> list[str]:
    """Differences between the output packets of the board and of the model, as readable lines."""
    diffs = []
    for f, (b, m) in enumerate(zip(board, model)):
        if (b["frame"], b["epoch"]) != (m["frame"], m["epoch"]):
            diffs.append(f"frame {f}: frame ID or epoch differ")
        if not np.array_equal(b["z"], m["z"]):
            diffs.append(f"frame {f}: visible logits differ")
        if b["flags"] != m["flags"]:
            names = [n for n in st.FLAG_NAMES if b[n] != m[n]]
            diffs.append(f"frame {f}: flags differ ({', '.join(names)})")
    if len(board) != len(model):
        diffs.append(f"{len(board)} output packets from the board, {len(model)} from the model")
    return diffs


def compare_counters(board: dict, model: dict, late: int = 0) -> list[str]:
    """Differences between the counters of the board and of the model, as readable lines.

    ``late`` is the number of frames the board retired at their deadline. The model serves such a frame with the
    deadline expired from the start and has its producer compute it. The board may have checked some of its
    records, and read rows granted for them, before the deadline passed, or may have skipped it (the producer's
    counter ``skipped``: the frame had left the gate before the producer came to it). With late frames, what depends
    on when is compared as a bound: the board checked no fewer records, read no fewer rows and dropped no more
    packets than the model, and its producer did no more work. Everything else must be equal, and without late
    frames everything must be."""
    diffs = []
    skipped = board["producer"]["skipped"]
    if skipped > late:
        diffs.append(f"producer counter skipped: board {skipped}, but only {late} frames retired at their deadline")

    def compare(ip: str, name: str, b, m, rule: str) -> None:
        if isinstance(m, (list, dict)):
            for k in (m if isinstance(m, dict) else range(len(m))):
                compare(ip, f"{name}[{k}]", b[k], m[k], rule)
        elif not {"equal": b == m, "at most": b <= m, "at least": b >= m}[rule]:
            diffs.append(f"{ip} counter {name}: board {b}, model {m}" + ("" if rule == "equal" else f" (expected {rule} the model's)"))

    for k, v in model["producer"].items():
        if k != "skipped":
            compare("producer", k, board["producer"][k], v, "equal" if not skipped or k in ("frames", "exit") else "at most")
    for k, v in model["checker"].items():
        rule = "equal" if not late else {"dropped": "at most", "grants": "at least", "rescues": "at least",
                                         "reasons": "at least", "rows": "at least"}.get(k, "equal")
        compare("checker", k, board["checker"][k], v, rule)
    return diffs


def model_counters(pl: PL) -> dict:
    a, pc, cc = pl.c.a, pl.producer.counters, pl.checker.counters
    prod = {k: pc[i] for k, i in st.PC.items() if k != "stop0"}
    prod["stop_depth"] = pc[st.PC["stop0"]:st.PC["stop0"] + a.DB + 1]
    chk = {k: cc[i] for k, i in st.CC.items() if k != "reason0"}
    chk["reasons"] = dict(zip(st.REASONS, cc[st.CC["reason0"]:]))
    return dict(producer=prod, checker=chk)


def replay(pl: PL, got: list[dict], zB, H) -> list[dict]:
    """The model's output packets for the frames of one burst. The whole burst waits at the producer's port, and
    the producer runs as far ahead of the checker as its frame window allows, as on the board; a frame the board
    retired at its deadline is served with the deadline expired."""
    a = pl.c.a
    for r, z, h in zip(got, zB, H):
        pl.offer(st.pack_frame(a, r["frame"], r["epoch"], z, h))
    out = []
    for r, z in zip(got, zB):
        while pl.produce():
            pass
        late = not r["exit"] and not r["deadline_ok"]
        out.append(st.unpack_out(a, pl.serve(st.pack_base(a, r["frame"], r["epoch"], z), deadline_expired=late)))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bit", default=None, help="bitstream of the overlay (on the board)")
    ap.add_argument("--virtual", action="store_true", help="no board: run the driver on the virtual board")
    ap.add_argument("--rtl", action="store_true", help="no board: run the driver on the simulated Verilog of the whole PL (needs verilator, g++)")
    ap.add_argument("--zynq", action="store_true", help="no board: the simulated overlay of the PYNQ-Z2, from port to port (needs verilator, g++)")
    ap.add_argument("--pynq-z2", default=None, metavar="FOLDER", help="on a PYNQ-Z2: the folder with accord.bit, contract.json and overlay.json")
    ap.add_argument("--gen", default=None, help="with --rtl or --zynq: directory with the generated Verilog of the two IPs (default hw/gen, the test contract)")
    ap.add_argument("--contract", default=None, help="contract manifest")
    ap.add_argument("--test-contract", action="store_true", help="the random contract of the C simulation")
    ap.add_argument("--regmaps", default=None, help="directory with producer.json and checker.json (with --bit)")
    ap.add_argument("--frames", default=None, help="npz with H and zB")
    ap.add_argument("--synthetic", type=int, default=0, metavar="N", help="N seeded synthetic frames instead of --frames")
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--alone", type=int, default=8, metavar="K", help="serve the first K frames one at a time and size the bursts from them; 0: do not")
    ap.add_argument("--scheduler", default="gap", choices=["gap", "level"])
    ap.add_argument("--slack", type=int, default=-1)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if [bool(a.bit), bool(a.pynq_z2), a.virtual, a.rtl, a.zynq].count(True) != 1:
        ap.error("give --bit <file> or --pynq-z2 <folder> on the board, or --rtl, --zynq or --virtual without one")
    if a.pynq_z2 and (a.contract or a.test_contract):
        ap.error("the folder given with --pynq-z2 holds the contract")
    if not a.pynq_z2 and bool(a.contract) == a.test_contract:
        ap.error("give --contract <manifest> or --test-contract")
    if bool(a.frames) == bool(a.synthetic):
        ap.error("give --frames <npz> or --synthetic N")
    if a.bit and not a.regmaps:
        ap.error("--bit needs --regmaps")

    if a.test_contract:
        from accord.demo import hls_test_contract
        c = hls_test_contract()
    else:
        c = Contract.from_json((Path(a.pynq_z2) / "contract.json" if a.pynq_z2 else Path(a.contract)).read_text())
    if a.virtual:
        from accord.virtual import VirtualBoard
        drv = VirtualBoard(c).driver()
        what = lambda: "virtual (accord.virtual: the model compared with itself)"                                   # noqa: E731
    elif a.rtl:
        from accord.rtl import GEN, RtlBoard
        rtl = RtlBoard(c, gen=Path(a.gen).resolve() if a.gen else GEN)
        drv = rtl.driver()
        what = lambda: f"RTL ({rtl.cycle:,} cycles of generated Verilog, Verilator)"                                # noqa: E731
    elif a.zynq or a.pynq_z2:
        from accord.rtl import GEN
        from accord.zynq import PynqZ2, SimulatedZynq
        zynq = PynqZ2(a.pynq_z2) if a.pynq_z2 else SimulatedZynq(c, gen=Path(a.gen).resolve() if a.gen else GEN)
        drv = zynq.driver()
        what = lambda: (f"PYNQ-Z2 at {zynq.mhz:g} MHz, bitstream {zynq.about['bitstream'][:16]}" if a.pynq_z2 else    # noqa: E731
                        f"simulated overlay of the PYNQ-Z2 ({zynq.cycle:,} cycles, Verilator); rules of the ports broken: {zynq.check() or 'none'}")
    else:
        from pynq import Overlay

        from accord.driver import from_overlay
        regmaps = {k: json.loads((Path(a.regmaps) / f"{k}.json").read_text()) for k in ("producer", "checker")}
        drv = from_overlay(c, Overlay(a.bit), regmaps)
        what = lambda: a.bit                                                                                        # noqa: E731
    drv.start(scheduler=a.scheduler, slack=a.slack)
    if a.synthetic:
        from accord.virtual import synthetic_frames
        zB, H = synthetic_frames(c, a.synthetic)
    else:
        with np.load(a.frames) as f:
            H, zB = f["H"][:a.n], f["zB"][:a.n]

    pl = PL(c, a.scheduler, a.slack)
    board, model = [], []

    def serve(lo: int, hi: int) -> None:
        got = drv.infer(zB[lo:hi], H[lo:hi])
        board.extend(got)
        model.extend(replay(pl, got, zB[lo:hi], H[lo:hi]))
    alone = min(a.alone, len(zB)) if drv.shell is not None else 0
    for f in range(alone):
        serve(f, f + 1)
    limit = drv.pace() if alone else None
    for lo in range(alone, len(zB), a.batch):
        serve(lo, min(lo + a.batch, len(zB)))
    late = sum(not r["exit"] and not r["deadline_ok"] for r in board)
    counters = drv.counters()
    diffs = compare(board, model) + compare_counters(counters, model_counters(pl), late)
    report = dict(board=what(), burst_max=limit, frames=len(board), differences=len(diffs), first=diffs[:20], contract=c.digest(),
                  commits=sum(r["commit"] for r in board), exits=sum(r["exit"] for r in board),
                  retired_at_deadline=late, skipped_by_producer=counters["producer"]["skipped"], probe=drv.probe())
    print(json.dumps(report, indent=1))
    if a.out:
        Path(a.out).write_text(json.dumps(report, indent=1))
    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
