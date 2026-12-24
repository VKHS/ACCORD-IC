#!/usr/bin/env python3
"""A design point of your own: another number of tokens, other word lengths, other tables. Writes the contract, checks it
on the integer reference, and says how to turn it into hardware.

    python examples/my_contract.py --out my.json
    python examples/my_contract.py --out my.json --csim        and simulate the C++ of both IPs for it (needs g++)

The tables are random here. A trained model gives a contract with ``python -m accord.export.cli`` (accord/export).
"""
import argparse
import subprocess
from pathlib import Path

from accord import shell, stream
from accord.config import Anchor
from accord.contract import Contract
from accord.virtual import VirtualBoard, synthetic_frames
from accord.widths import signal_widths

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("my.json"))
    ap.add_argument("--tokens", type=int, default=8)
    ap.add_argument("--csim", action="store_true", help="run the C simulation of the kernels and the two IPs for this contract")
    args = ap.parse_args()

    sizes = Anchor(N=args.tokens, D=64, DC=16, DS=8, DM=12, BR=10, BP=6)            # tokens, lattice, payload, score, message, bits
    c = Contract.random(seed=1, a=sizes, ncls=10, sigma=2, theta_exit=400_000, s_msg=8, s_out=8, classes=(2, 2, 1))
    args.out.write_text(c.to_json())

    board = VirtualBoard(c).driver()
    board.start()
    zB, H = synthetic_frames(c, 50, seed=2)
    r = board.infer(zB, H)
    packets = stream.sizes(c.a, c.ncls)
    print(f"{args.out}: contract {c.digest()}, {c.a.N} tokens, {c.a.BR}-bit scores proposed from {c.a.BP} bits")
    print(f"  50 frames on the reference: {sum(x['commit'] for x in r)} commit, {sum(x['exit'] for x in r)} exit")
    print(f"  packets in words: frame {packets['frame']}, evidence {packets['evidence']}, witness {packets['witness']}")
    print(f"  widest accumulator: {max(w['bits'] for w in signal_widths(c).values())} bits; guard band of the deadline: {shell.guard(c):,} cycles")
    print("\nNext:")
    print(f"  python3 hls/bambu/build.py --contract {args.out}                 Verilog of both IPs (open HLS tool)")
    print(f"  python3 hw/path/run.py --contract {args.out} --gen build/bambu/{args.out.stem}/verilog --only smoke     the relation path as RTL")
    print(f"  python3 hw/synth/run.py --all --rtl build/bambu/{args.out.stem}/verilog      its cells (Yosys)")
    print("The base engine of this repository delivers 16 tokens of 128 entries; the complete accelerator needs a contract for these.")
    if args.csim:
        print("\nC simulation of the kernels and both IPs against the reference:")
        r = subprocess.run(["make", "-C", str(ROOT / "hls"), "csim-manifest", f"MANIFEST={args.out.resolve()}"], capture_output=True, text=True)
        print("  " + "\n  ".join((r.stdout + r.stderr).strip().splitlines()[-5:]))
        return r.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
