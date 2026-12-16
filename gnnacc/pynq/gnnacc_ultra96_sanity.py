#!/usr/bin/env python3
"""Ultra96 / PYNQ sanity check for a GNNACC overlay.

Loads gnnacc_q<Q>.bit (with the .hwh of the same basename next to it), then compares the IP
with the bit-exact model (gnnacc_ref.py) on random graphs:

  1. dense X, W and adjacency loaded in the same call;
  2. sparse (CSR) X reusing the cached W and adjacency;
  3. compute-only calls with new X, then a new W only;
  4. error paths: missing caches after clear, shape mismatch, malformed adjacency (the last
     only for revision >= 1 bitstreams, whose adjacency check runs in hardware).

Every output word and status code must match. Exit status 0 = PASS, 1 = mismatch, 2 = setup.

On the board (copy this file, gnnacc_pynq_driver.py and gnnacc_ref.py next to the overlay):
  python3 gnnacc_ultra96_sanity.py --overlay_dir . --bit gnnacc_q8.bit
On a PC, against the emulated overlay (no board):
  python3 gnnacc_ultra96_sanity.py --emulate --qbits 4

If loading the overlay fails with "list index out of range", the .hwh is missing or is not the
top-level block-design handoff (see ultra96_overlay/README.md).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gnnacc_ref as ref  # noqa: E402
from gnnacc_pynq_driver import GNNACCDriver, GNNACCError, qbits_from_bitfile  # noqa: E402


def random_graph(rng, n, avg_deg):
    deg = rng.integers(max(0, avg_deg - 2), avg_deg + 3, size=n)
    rp = np.concatenate([[0], np.cumsum(deg)]).astype(np.int64)
    ci = rng.integers(0, n, size=int(rp[-1]))
    return rp, ci


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    ap.add_argument("--overlay_dir", default=".", help="folder holding the .bit and .hwh")
    ap.add_argument("--bit", "--overlay", dest="bit", default="gnnacc_q8.bit", help="bitstream file name")
    ap.add_argument("--ip", default="gnnacc_0", help="IP instance name inside the overlay")
    ap.add_argument("--qbits", type=int, default=None, choices=[1, 2, 4, 8],
                    help="Q bits of the bitstream (default: reported by the IP, else from the file name)")
    ap.add_argument("--nodes", type=int, default=64)
    ap.add_argument("--avg_deg", type=int, default=6)
    ap.add_argument("--fin", type=int, default=16)
    ap.add_argument("--fout", type=int, default=16)
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--emulate", action="store_true", help="use the emulated overlay instead of PYNQ")
    ap.add_argument("--json", default=None, help="write a JSON summary to this file")
    args = ap.parse_args(argv)

    if args.emulate:
        from gnnacc_emulated import EmulatedOverlay as Overlay, allocate
    else:
        try:
            from pynq import Overlay, allocate  # type: ignore
        except ImportError:
            print("[sanity] PYNQ not available (use --emulate on a PC)", file=sys.stderr)
            return 2

    bit = os.path.join(args.overlay_dir, args.bit)
    hwh = os.path.splitext(bit)[0] + ".hwh"
    if not args.emulate:
        for f in (bit, hwh):
            if not os.path.exists(f):
                print(f"[sanity] missing {f} (the .bit and .hwh must share a basename)", file=sys.stderr)
                return 2
    ol = Overlay(bit, qbits=args.qbits) if args.emulate else Overlay(bit)
    print("[sanity] overlay IPs:", list(ol.ip_dict.keys()))
    acc = GNNACCDriver(ol, args.ip, allocator=allocate)
    res = acc.clear_state()
    q = args.qbits or (res.qbits if res.revision >= 1 else None) or qbits_from_bitfile(bit)
    if q is None:
        print("[sanity] cannot tell the bitstream's Q bits: pass --qbits", file=sys.stderr)
        return 2
    if res.revision >= 1 and res.qbits != q:
        print(f"[sanity] the IP reports Q={res.qbits}, but Q={q} was requested", file=sys.stderr)
        return 2
    print(f"[sanity] Q={q}  status-layout revision={res.revision}"
          f"{' (older build: no Q report, no hardware adjacency check)' if res.revision == 0 else ''}")

    rng = np.random.default_rng(args.seed)
    n, fi, fo = args.nodes, args.fin, args.fout
    E_max = n * (args.avg_deg + 3)
    bufs = dict(row_ptr=allocate(shape=(n + 1,), dtype=np.int32), col_idx=allocate(shape=(E_max,), dtype=np.int32),
                adj_val=allocate(shape=(E_max,), dtype=np.int8), x_dense=allocate(shape=(n * fi,), dtype=np.int8),
                x_row_ptr=allocate(shape=(n + 1,), dtype=np.int32), x_col_idx=allocate(shape=(n * fi,), dtype=np.int32),
                x_val=allocate(shape=(n * fi,), dtype=np.int8), W=allocate(shape=(fo * fi,), dtype=np.int8),
                out=allocate(shape=(n * fo,), dtype=np.int32))
    failures, checks, timings = [], 0, []

    def expect(cond, what):
        nonlocal checks
        checks += 1
        if not cond:
            failures.append(what)
            print("[sanity] MISMATCH:", what)

    for t in range(args.trials):
        rp, ci = random_graph(rng, n, args.avg_deg)
        E = int(rp[-1])
        av = rng.integers(-128, 128, size=E)
        X = rng.integers(-128, 128, size=(n, fi))
        W = rng.integers(-128, 128, size=(fo, fi))
        bufs["row_ptr"][:] = rp
        bufs["col_idx"][:E] = ci
        bufs["adj_val"][:E] = av
        bufs["x_dense"][:] = X.reshape(-1)
        bufs["W"][:] = W.reshape(-1)
        shape = dict(num_nodes=n, num_edges=E, f_in=fi, f_out=fo, x_stride=fi, w_stride=fi, out_stride=fo)

        # 1. dense, loads in the same call
        r = acc.run_dense(**shape, row_ptr=bufs["row_ptr"], col_idx=bufs["col_idx"], adj_val=bufs["adj_val"],
                          x_dense=bufs["x_dense"], W=bufs["W"], out=bufs["out"], profile_enable=1, check=False)
        timings.append(r.elapsed_s)
        want = ref.layer_dense(rp, ci, av, X, W, q)
        got = np.asarray(bufs["out"]).astype(np.int64).reshape(n, fo)
        expect(r.status0 == 0, f"trial {t} dense: status {r.name}")
        expect(np.array_equal(got, want), f"trial {t} dense: {int(np.sum(got != want))} of {got.size} outputs differ")

        # 2. sparse X on the cached W and adjacency
        Xs = np.where(rng.random((n, fi)) < 0.8, 0, X)
        xr = np.concatenate([[0], np.cumsum((Xs != 0).sum(1))]).astype(np.int64)
        rows, cols = np.nonzero(Xs)
        nnz = int(xr[-1])
        bufs["x_row_ptr"][:] = xr
        bufs["x_col_idx"][:nnz] = cols
        bufs["x_val"][:nnz] = Xs[rows, cols]
        r = acc.run_sparse(num_nodes=n, num_edges=E, x_nnz=nnz, f_in=fi, f_out=fo, w_stride=fi, out_stride=fo,
                           row_ptr=bufs["row_ptr"], col_idx=bufs["col_idx"], adj_val=bufs["adj_val"],
                           x_row_ptr=bufs["x_row_ptr"], x_col_idx=bufs["x_col_idx"], x_val=bufs["x_val"],
                           W=bufs["W"], out=bufs["out"], load_w=0, load_adj=0, check=False)
        want = ref.layer_sparse(rp, ci, av, xr, cols, Xs[rows, cols], W, n, q)
        got = np.asarray(bufs["out"]).astype(np.int64).reshape(n, fo)
        expect(r.status0 == 0, f"trial {t} sparse: status {r.name}")
        expect(np.array_equal(got, want), f"trial {t} sparse: {int(np.sum(got != want))} outputs differ")

        # 3. compute-only with new X, then a new W only
        X2 = rng.integers(-128, 128, size=(n, fi))
        bufs["x_dense"][:] = X2.reshape(-1)
        acc.run_dense(**shape, row_ptr=None, col_idx=None, adj_val=None, x_dense=bufs["x_dense"], W=None,
                      out=bufs["out"], load_w=0, load_adj=0)
        expect(np.array_equal(np.asarray(bufs["out"]).astype(np.int64).reshape(n, fo),
                              ref.layer_dense(rp, ci, av, X2, W, q)), f"trial {t} cached W/A reuse")
        W2 = rng.integers(-128, 128, size=(fo, fi))
        bufs["W"][:] = W2.reshape(-1)
        acc.run_dense(**shape, row_ptr=None, col_idx=None, adj_val=None, x_dense=bufs["x_dense"], W=bufs["W"],
                      out=bufs["out"], load_w=1, load_adj=0)
        expect(np.array_equal(np.asarray(bufs["out"]).astype(np.int64).reshape(n, fo),
                              ref.layer_dense(rp, ci, av, X2, W2, q)), f"trial {t} new W only")

    # 4. error paths
    acc.clear_state()
    r = acc.run_dense(**shape, row_ptr=None, col_idx=None, adj_val=None, x_dense=bufs["x_dense"], W=None,
                      out=bufs["out"], load_w=0, load_adj=0, check=False)
    expect(r.status0 == ref.ST_ERR_W_NOT_LOADED, f"after clear: expected ST_ERR_W_NOT_LOADED, got {r.name}")
    acc.run_dense(**shape, row_ptr=bufs["row_ptr"], col_idx=bufs["col_idx"], adj_val=bufs["adj_val"],
                  x_dense=bufs["x_dense"], W=bufs["W"], out=bufs["out"])
    bad = dict(shape, f_out=max(1, fo - 1), out_stride=fo)
    r = acc.run_dense(**bad, row_ptr=None, col_idx=None, adj_val=None, x_dense=bufs["x_dense"], W=None,
                      out=bufs["out"], load_w=0, load_adj=0, check=False)
    if fo > 1:
        expect(r.status0 == ref.ST_ERR_W_SHAPE_MISMATCH, f"shape mismatch: got {r.name}")
    if res.revision >= 1:
        bufs["row_ptr"][0] = 1
        r = acc.run_dense(**shape, row_ptr=bufs["row_ptr"], col_idx=bufs["col_idx"], adj_val=bufs["adj_val"],
                          x_dense=bufs["x_dense"], W=None, out=bufs["out"], load_w=0, load_adj=1, check=False)
        expect(r.status0 == ref.ST_ERR_CSR_A_INVALID, f"malformed adjacency: got {r.name}")
        bufs["row_ptr"][0] = 0

    summary = dict(bitfile=bit, qbits=q, revision=res.revision, checks=checks, failures=failures,
                   dense_call_s_median=float(np.median(timings)) if timings else None,
                   note="call times are PS wall time of start..done through Python, not PL latency",
                   emulated=bool(args.emulate), time=time.strftime("%Y-%m-%d %H:%M:%S"))
    if args.json:
        with open(args.json, "w") as f:
            json.dump(summary, f, indent=1)
    if failures:
        print(f"[sanity] FAIL: {len(failures)} of {checks} checks")
        return 1
    who = "emulated IP" if args.emulate else "HW"
    print(f"[sanity] PASS: {checks} checks, {who} matches the reference model"
          f" (median dense call {summary['dense_call_s_median'] * 1e3:.2f} ms PS wall time)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
