#!/usr/bin/env python3
"""Analytical models of the GNNACC kernel: on-chip memory and loop-iteration counts.

These are estimates derived from the source, not synthesis or measurement results:

  * block RAM: the five on-chip arrays of gnnacc_gcn_qbits_channels.cpp with their BIND_STORAGE
    (block RAM) and ARRAY_PARTITION pragmas, each bank mapped to the cheapest BRAM18 aspect
    ratio (16Kx1 ... 512x36). The m_axi adapters' buffers and any LUTRAM are not counted, and
    Vitis HLS may pack banks differently; csynth reports the real number.
  * loop iterations: what one call iterates (= the profile words of a revision-1 bitstream).
    With every loop pipelined at II=1 an iteration costs one clock at best, so cycles at
    100 MHz give a LOWER BOUND on the PL time of a call; loop entry/exit (pipeline fill and
    flush per row and per tile), AXI latency and the PS overhead come on top.

  python3 gnnacc_resources.py                      # default build and the three configs that differ
  python3 gnnacc_resources.py --max-nodes 4096 --max-edges 65536 --max-f-in 1536 --qbits 8
  python3 gnnacc_resources.py --iterations --nodes 1024 --edges 4096 --f-in 16 --f-out 16
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass
from typing import Dict, List

# Zynq UltraScale+ ZU3 programmable logic (DS891): 216 x 36Kb block RAM (= 432 x 18Kb), no UltraRAM
ZU3EG = {"BRAM_18K": 432, "DSP": 360, "LUT": 70560, "FF": 141120, "URAM": 0}
BRAM18_SHAPES = ((16384, 1), (8192, 2), (4096, 4), (2048, 9), (1024, 18), (512, 36))
QT_BITS = {1: 2, 2: 2, 4: 4, 8: 8}       # width of q_t in gnnacc.hpp (Q=1 uses ap_int<2>)


def bram18(depth: int, width: int) -> int:
    """BRAM18 blocks for one depth x width memory (cheapest aspect ratio)."""
    if depth <= 0 or width <= 0:
        return 0
    return min(math.ceil(width / w) * math.ceil(depth / d) for d, w in BRAM18_SHAPES)


@dataclass(frozen=True)
class BuildParams:
    qbits: int = 8
    max_nodes: int = 1024
    max_edges: int = 16384
    max_f_in: int = 256
    max_f_out: int = 256
    tile_fout: int = 16
    proj_fout_lanes: int = 16


def bram_estimate(p: BuildParams) -> Dict[str, object]:
    banks = p.proj_fout_lanes
    arrays = [
        # name, banks, depth per bank, width
        ("W_cache", banks, math.ceil(p.max_f_out / banks) * p.max_f_in, QT_BITS[p.qbits]),
        ("h_tile", p.tile_fout, p.max_nodes, 32),
        ("adj_rowptr_cache", 1, p.max_nodes + 1, 32),
        ("adj_colidx_cache", 1, p.max_edges, 32),
        ("adj_val_cache_raw", 1, p.max_edges, 8),
    ]
    rows = []
    for name, nb, depth, width in arrays:
        per = bram18(depth, width)
        rows.append({"array": name, "banks": nb, "depth": depth, "width": width, "bram18": nb * per})
    total = sum(r["bram18"] for r in rows)
    return {"build": asdict(p), "arrays": rows, "bram18_total": total, "device_bram18": ZU3EG["BRAM_18K"],
            "fits_zu3eg": total <= ZU3EG["BRAM_18K"], "utilisation": total / ZU3EG["BRAM_18K"],
            "note": "array-size estimate; m_axi adapter buffers not counted; csynth reports the real figure"}


def iterations(*, nodes: int, edges: int, f_in: int, f_out: int, x_nnz: int = 0, sparse: bool = False,
               load_w: bool = True, load_adj: bool = True, original: bool = False,
               max_nodes: int = 1024, max_edges: int = 16384, max_f_in: int = 256, max_f_out: int = 256,
               tile_fout: int = 16) -> Dict[str, int]:
    """Loop iterations of one call. original=True: the loaders of the earlier kernel, which always
    iterate over the MAX_* bounds."""
    tiles = math.ceil(f_out / tile_fout)
    w = (max_f_out * max_f_in if original else f_out * f_in) if load_w else 0
    a = ((max_nodes + 1 + max_edges) if original else (nodes + 1 + edges)) if load_adj else 0
    proj = tiles * (x_nnz if sparse else nodes * f_in)
    agg = tiles * edges
    return {"tiles": tiles, "load_w": w, "load_adj": a, "projection": proj, "aggregation": agg,
            "total": w + a + proj + agg}


def _print_bram(e: Dict[str, object]) -> None:
    b = e["build"]
    print(f"Q={b['qbits']} MAX_NODES={b['max_nodes']} MAX_EDGES={b['max_edges']} MAX_F_IN={b['max_f_in']} "
          f"MAX_F_OUT={b['max_f_out']}")
    for r in e["arrays"]:
        print(f"  {r['array']:18s} {r['banks']:3d} x {r['depth']:6d} x {r['width']:2d} bit -> {r['bram18']:4d} BRAM18")
    print(f"  total {e['bram18_total']} of {e['device_bram18']} BRAM18 on the ZU3EG "
          f"({100 * e['utilisation']:.1f}%) -> {'fits' if e['fits_zu3eg'] else 'DOES NOT FIT'}  [estimate]")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    ap.add_argument("--qbits", type=int, choices=[1, 2, 4, 8], default=None)
    ap.add_argument("--max-nodes", type=int, default=None)
    ap.add_argument("--max-edges", type=int, default=None)
    ap.add_argument("--max-f-in", type=int, default=None)
    ap.add_argument("--max-f-out", type=int, default=None)
    ap.add_argument("--iterations", action="store_true", help="loop iterations of one call instead")
    ap.add_argument("--nodes", type=int, default=1024)
    ap.add_argument("--edges", type=int, default=4096)
    ap.add_argument("--f-in", type=int, default=16)
    ap.add_argument("--f-out", type=int, default=16)
    ap.add_argument("--clock-mhz", type=float, default=100.0)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.iterations:
        res = {}
        for label, kw in (("original kernel, W and A loaded", dict(original=True)),
                          ("this kernel, W and A loaded", {}),
                          ("this kernel, A loaded, W cached", dict(load_w=False))):
            it = iterations(nodes=args.nodes, edges=args.edges, f_in=args.f_in, f_out=args.f_out, **kw)
            res[label] = it
            if not args.json:
                print(f"{label:34s} {it['total']:8d} iterations  >= {it['total'] / args.clock_mhz:8.1f} us at "
                      f"{args.clock_mhz:.0f} MHz  (W {it['load_w']}, A {it['load_adj']}, proj {it['projection']}, "
                      f"agg {it['aggregation']})")
        if args.json:
            print(json.dumps(res, indent=1))
        return 0

    given = {k: getattr(args, k) for k in ("qbits", "max_nodes", "max_edges", "max_f_in", "max_f_out")
             if getattr(args, k) is not None}
    builds: List[BuildParams] = [BuildParams(**given)] if given else [
        BuildParams(), BuildParams(qbits=4), BuildParams(max_nodes=4096, max_edges=32768),
        BuildParams(max_nodes=4096), BuildParams(max_nodes=4096, max_edges=65536, max_f_in=1536)]
    ests = [bram_estimate(b) for b in builds]
    if args.json:
        print(json.dumps(ests, indent=1))
    else:
        for e in ests:
            _print_bram(e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
