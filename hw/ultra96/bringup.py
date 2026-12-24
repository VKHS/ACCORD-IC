#!/usr/bin/env python3
"""First session on the Ultra96-V2: does the board compute what the reference computes?

Loads the overlay, starts the two IPs, sends images through the PL with ``accord.driver.AccordDriver`` and through the integer
reference (``accord.sbe`` and ``accord.pl.PL``), and compares frame by frame the output packets (visible logits and flags)
and, at the end, every counter of both IPs. Any difference is reported; the exit status is 1 if there is one.

On the board, with the directory hw/ultra96/build_overlay.sh has filled:

    sudo -E python3 hw/ultra96/bringup.py --board board --out bringup.json

Without one, the same script runs on the simulated programmable logic. The comparison means the same there:

    python hw/ultra96/bringup.py --overlay        the overlay from port to port: registers, DMA, memory (needs verilator, g++)
    python hw/ultra96/bringup.py --rtl            the accelerator at its streams

or on the virtual board (accord.virtual), which answers the driver's calls with the software PL. That rehearses the session
and the report in a moment; it compares the model with itself:

    python hw/ultra96/bringup.py --virtual

The network is the one of models/digits with its 297 test images. ``--network FOLDER`` names another one (contract.json, engine.npz;
accord.demo.Network), ``--ips`` the Verilog of its two IPs, and ``--images`` an .npz with ``images`` (n, 32, 32, 3), uint8. A network
without images gets random ones: the comparison is with the integer reference and needs no labels.

The reference has no clock. A frame that the board retires at its deadline (DeadlineOK false) is a legitimate outcome the
reference cannot predict: it must carry its base logits, it is counted separately, and the reference is told about it so
that its queues stay in step with the board's. Counters that depend on when the deadline passed (records checked, packets
dropped, the work of the producer) are then compared as bounds.

The report also carries the probe of the shell: frames retired, how often the deadline expired, the slowest frame in cycles
with the histogram of all frames, words through the two ports of the payload buffer, and the highest occupancy of each
queue. At 200 MHz a cycle is 5 ns, so this is where measured latencies come from.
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

from accord import sbe, stream as st
from accord.demo import Digits, Network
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
    ap.add_argument("--board", type=Path, default=None, metavar="FOLDER", help="on the Ultra96-V2: accord.bit, accord.hwh, contract.json, engine.npz")
    ap.add_argument("--overlay", action="store_true", help="no board: the simulated overlay, from port to port (needs verilator, g++)")
    ap.add_argument("--rtl", action="store_true", help="no board: the simulated accelerator at its streams (needs verilator, g++)")
    ap.add_argument("--virtual", action="store_true", help="no board: the software model behind the calls of the driver")
    ap.add_argument("--network", type=Path, default=None, metavar="FOLDER", help="without a board: a network of your own, contract.json and engine.npz (default: models/digits)")
    ap.add_argument("--ips", type=Path, default=None, metavar="FOLDER", help="the Verilog of its two IPs, for --overlay and --rtl (default: rtl/ of the network)")
    ap.add_argument("--images", type=Path, default=None, help="npz with images (n, 32, 32, 3), uint8 (default: those of the network, else 64 random ones)")
    ap.add_argument("--n", type=int, default=None, help="only the first n images")
    ap.add_argument("--batch", type=int, default=64, help="images per call of the driver")
    ap.add_argument("--scheduler", default="gap", choices=["gap", "level"])
    ap.add_argument("--slack", type=int, default=-1)
    ap.add_argument("--out", type=Path, default=None, help="write the report here")
    a = ap.parse_args(argv)
    if [a.board is not None, a.overlay, a.rtl, a.virtual].count(True) != 1:
        ap.error("give --board FOLDER on the board, or --overlay, --rtl or --virtual without one")
    if a.board is not None and (a.network or a.ips):
        ap.error("--network and --ips are for the simulations; on the board the network lies in the folder of --board")
    net = Network(a.board) if a.board is not None else Network(a.network, a.ips) if a.network is not None else Digits()
    c, tables = net.contract, net.tables
    if a.board is not None:
        from accord.ultra96 import Ultra96
        board = Ultra96(a.board)
        what = lambda: f"Ultra96-V2 at {board.about['clock_mhz']:g} MHz"                                           # noqa: E731
    elif a.overlay:
        from accord.ultra96 import SimulatedUltra96
        board = SimulatedUltra96(c, tables, net.rtl)
        what = lambda: f"simulated overlay ({board.cycle:,} cycles, Verilator); rules of the ports broken: {board.check() or 'none'}"            # noqa: E731
    elif a.rtl:
        from accord.rtl import SystemBoard
        board = SystemBoard(c, tables, gen=net.rtl)
        what = lambda: f"simulated accelerator ({board.cycle:,} cycles, Verilator)"                                  # noqa: E731
    else:
        board = net.board()
        what = lambda: "virtual (accord.virtual: the model compared with itself)"                                    # noqa: E731
    if a.images is not None:
        with np.load(a.images) as z:
            images, labels = z["images"], z["labels"] if "labels" in z else None
    elif net.images is not None:
        images, labels = net.images, net.labels
    elif c.digest() == Digits().contract.digest():                              # the folder of the overlay with the digits
        images, labels = Digits().images, Digits().labels
    else:
        from accord.sbe_random import random_images
        images, labels = random_images(64, 0), None
    images = images[:a.n]
    drv = board.driver()
    drv.start(scheduler=a.scheduler, slack=a.slack)
    pl, got, want = PL(c, a.scheduler, a.slack), [], []
    for lo in range(0, len(images), a.batch):
        part = images[lo:lo + a.batch]
        back = drv.classify(part)
        frames = [sbe.forward(tables, im) for im in part]
        got += back
        want += replay(pl, back, [z for _, z in frames], [h for h, _ in frames])
    late = sum(not r["exit"] and not r["deadline_ok"] for r in got)
    counters = drv.counters()
    diffs = compare(got, want) + compare_counters(counters, model_counters(pl), late)
    report = dict(board=what(), frames=len(got), differences=len(diffs), first=diffs[:20], contract=c.digest(),
                  commits=sum(r["commit"] for r in got), exits=sum(r["exit"] for r in got),
                  retired_at_deadline=late, skipped_by_producer=counters["producer"]["skipped"], probe=drv.probe())
    if labels is not None:
        report["right_answers"] = int(sum(int(np.argmax(r["z"])) == int(y) for r, y in zip(got, labels)))
    print(json.dumps(report, indent=1))
    if a.out:
        a.out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
