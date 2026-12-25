#!/usr/bin/env python3
"""A handwritten digit on the RTL of the whole accelerator, from the image to the visible logits, drawn as a timeline in the
terminal.

    python examples/digit_on_rtl.py
    python examples/digit_on_rtl.py --image 54                 another test image of models/digits
    python examples/digit_on_rtl.py --waves digit.fst          and the signals, for GTKWave or Surfer (app.surfer-project.org)

Needs Verilator 5 and a C++ compiler (apt install verilator g++ make, and zlib1g-dev for the signals). The first run
builds the simulation, a minute or two; after that a digit takes a fraction of a second. The signals are those of the shell
with its queues, timer and probe, of the control blocks, and of the pins of the two generated cores.
"""
import argparse

import numpy as np

from accord.demo import Digits
from accord.rtl import SystemBoard, missing

LANES = [("image", "image comes in"), ("engine", "base engine"), ("lattice", "lattice leaves it"), ("trunk", "trunk"), ("base packet", "base logits"),
         ("certification", "certification"), ("record checked", "checker"), ("row read", "replay"), ("output packet", "result goes out")]


def picture(image) -> str:
    """The image as sixteen lines of characters: how far each spot is from the colour of the paper, along the line of colours on
    which the image varies most."""
    x = image.astype(float).reshape(-1, 3)
    x = x - np.median(x, axis=0)
    ink = np.abs(x @ np.linalg.eigh(x.T @ x)[1][:, -1]).reshape(32, 32)
    ink = np.pad(ink, 1, mode="edge")
    ink = sum(ink[1 + dy:33 + dy, 1 + dx:33 + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1)).reshape(16, 2, 32).mean(axis=1)
    ink = np.clip((ink - np.percentile(ink, 40)) / max(np.percentile(ink, 98) - np.percentile(ink, 40), 1.0), 0, 1)
    return "\n".join("    " + "".join(" .:-=+*#%@"[int(v * 9.99)] for v in row) for row in ink)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", type=int, default=None, help="number of a test image; without it the first that asks for relations")
    ap.add_argument("--waves", default=None, help="record the signals into this .fst file (builds a second simulation)")
    args = ap.parse_args()
    if missing():
        print("missing: " + ", ".join(missing()) + " (apt install verilator g++ make)")
        return 2
    net = Digits()
    k = net.asking(1)[0] if args.image is None else args.image
    print(f"\ntest image {k}, a {net.labels[k]}:\n{picture(net.images[k])}")
    board = SystemBoard(net.contract, net.tables, gen=net.rtl, waves=args.waves)
    driver = board.driver()                              # accord/driver.py, the same code as on the Ultra96-V2
    driver.start()
    result = driver.classify(net.images[k])[0]
    reference = net.board().driver()                     # the integer reference behind the same calls
    reference.start()
    want = reference.classify(net.images[k])[0]
    same = list(result["z"]) == list(want["z"]) and result["flags"] == want["flags"]

    events = board.timeline([result])
    start, end = min(a for _, _, a, _ in events), max(b for what, _, _, b in events if what == "output packet")
    first = {what: (a, b) for what, _, a, b in events}
    events.append(("engine", 0, first["image"][0], first["base packet"][1]))
    width = 84
    print(f"\n{end - start:,} clock cycles from the first word to the last, {(end - start) / 200:,.0f} microseconds at 200 MHz; "
          f"one character is {(end - start) / width:,.0f} cycles\n")
    for lane, name in LANES:
        row = [" "] * width
        for what, _, a, b in events:
            if what == lane and a <= end:
                lo, hi = ((min(x, end) - start) * width // (end - start + 1) for x in (a, b))
                for x in range(lo, hi + 1):
                    row[x] = "█"
        print(f"{name:>17} {''.join(row)}")
    z, base = result["z"], net.logits[k]
    print(f"\nthe base engine says {int(np.argmax(base))}, the accelerator {int(np.argmax(z))}; "
          + ("the frame left through the exit: no relation work" if result["exit"] else
             f"the graph correction was {'committed' if result['commit'] else 'not committed'} and moved the logits by up to {int(np.abs(z - base).max())} "
             f"of {int(np.ptp(base)):,}"))
    print(f"equal to the integer reference, bit for bit: {same}")
    if args.waves:
        board.close()                                    # writes the file
        print(f"signals in {args.waves}")
    return 0 if same else 1


if __name__ == "__main__":
    raise SystemExit(main())
