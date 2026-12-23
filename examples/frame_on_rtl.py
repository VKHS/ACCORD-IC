#!/usr/bin/env python3
"""One frame on the RTL of the whole accelerator, drawn as a timeline in the terminal.

    python examples/frame_on_rtl.py
    python examples/frame_on_rtl.py --waves frame.fst      and the signals, for GTKWave or Surfer (app.surfer-project.org)

Needs Verilator 5 and a C++ compiler (apt install verilator g++ make, and zlib1g-dev for the signals). The first run
builds the simulation, about a minute; after that a frame takes a fraction of a second. The signals are those of the shell
with its queues, timer and probe, of the control blocks, and of the pins of the two generated cores.
"""
import argparse

from accord.demo import hls_test_contract
from accord.rtl import RtlBoard, missing
from accord.virtual import VirtualBoard, synthetic_frames

LANES = ["base packet", "frame packet", "trunk", "payload rows", "evidence", "certification", "record", "record checked", "row read", "output packet"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--waves", default=None, help="record the signals into this .fst file (builds a second simulation)")
    args = ap.parse_args()
    if missing():
        print("missing: " + ", ".join(missing()) + " (apt install verilator g++ make)")
        return 2
    c = hls_test_contract()
    zB, H = synthetic_frames(c, 1, seed=args.seed, exits=False)
    board = RtlBoard(c, waves=args.waves)
    driver = board.driver()                              # accord/driver.py, the same code as on a Zynq
    driver.start()
    result = driver.infer(zB, H)[0]
    reference = VirtualBoard(c).driver()                 # the integer reference behind the same calls
    reference.start()
    same = list(result["z"]) == list(reference.infer(zB, H)[0]["z"])

    events = board.timeline([result])
    start, end = min(a for _, _, a, _ in events), max(b for _, _, _, b in events)
    width = 84
    print(f"\n{end - start + 1:,} clock cycles; one character is {(end - start + 1) / width:,.0f} cycles\n")
    for lane in LANES:
        row = [" "] * width
        for what, _, a, b in events:
            if what == lane:
                lo, hi = ((x - start) * width // (end - start + 1) for x in (a, b))
                for x in range(lo, hi + 1):
                    row[x] = "█"
        print(f"{lane:>15} {''.join(row)}")
    print(f"\ncommitted: {result['commit']}, equal to the integer reference: {same}")
    if args.waves:
        board.close()                                    # writes the file
        print(f"signals in {args.waves}")
    return 0 if same else 1


if __name__ == "__main__":
    raise SystemExit(main())
