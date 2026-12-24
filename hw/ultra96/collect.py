#!/usr/bin/env python3
"""Everything the overlay of the Ultra96-V2 consists of, in one directory: the Verilog of the accelerator, of its two generated
IPs and of its base engine with the initial contents of the memories, and the parameters that follow from the contract.

    python3 hw/ultra96/collect.py build/overlay/verilog                                      the digits (models/digits)
    python3 hw/ultra96/collect.py out --contract c.json --engine engine.npz [--gen DIR]      a network of your own

``--gen`` is the directory with the Verilog of the two IPs for that contract; without it hls/bambu/build.py makes them, which
needs the open HLS tool. hw/ultra96/build_overlay.sh calls this script; the directory also serves any other synthesis flow.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from accord import engine, rtl, shell                                                       # noqa: E402
from accord.contract import Contract                                                  # noqa: E402
from accord.demo import Digits                                                        # noqa: E402
from accord.sbe import SBETables                                                      # noqa: E402
from accord.ultra96 import DESIGN                                                     # noqa: E402


def collect(out: Path, c: Contract, tables: SBETables, gen: Path) -> dict:
    """Fills ``out`` and returns the parameters of accord_ultra96."""
    if rtl.contract_of(gen) != c.digest():
        raise SystemExit(f"the Verilog in {gen} was generated for contract {rtl.contract_of(gen)}, not for {c.digest()}")
    if tables.head.shape[0] != c.ncls:
        raise SystemExit(f"the base engine has {tables.head.shape[0]} classes, the contract {c.ncls}")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for f in DESIGN:
        shutil.copy(ROOT / "hw" / "rtl" / f, out)
    for f in [*rtl.GENERATED, *(m.name for m in gen.glob("*.mem"))]:
        shutil.copy(gen / f, out)
    engine.write(tables, out, "overlay")
    p = shell.parameters(c, True)
    (out / "parameters.tcl").write_text("# parameters of accord_ultra96 for contract " + c.digest() + " (hw/ultra96/collect.py)\n"
                                        "array set P {" + " ".join(f"{k} {v}" for k, v in p.items()) + "}\n", encoding="utf-8")
    return p


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--contract", type=Path, default=None, help="contract manifest (.json)")
    ap.add_argument("--engine", type=Path, default=None, help="tables of the base engine (.npz, accord.export.sbe_tables)")
    ap.add_argument("--gen", type=Path, default=None, help="directory with the generated Verilog of the two IPs")
    a = ap.parse_args(argv)
    if (a.contract is None) != (a.engine is None):
        ap.error("--contract and --engine belong together")
    if a.contract is None:
        net = Digits()
        c, tables, gen = net.contract, net.tables, a.gen or net.rtl
    else:
        c, tables, gen = Contract.from_json(a.contract.read_text(encoding="utf-8")), SBETables.from_npz(a.engine), a.gen
        if gen is None:
            gen = a.out.resolve().parent / "ips"
            r = subprocess.run([sys.executable, str(ROOT / "hls" / "bambu" / "build.py"), "--contract", str(a.contract), "--out", str(gen)])
            if r.returncode != 0:
                return r.returncode
    p = collect(a.out.resolve(), c, tables, gen.resolve())
    print(f"{len(list(a.out.glob('*.v')))} Verilog files and {len(list(a.out.glob('*.mem')))} memory images in {a.out}; contract {c.digest()}, T_MAX {p['T_MAX']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
