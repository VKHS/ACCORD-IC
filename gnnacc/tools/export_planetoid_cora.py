#!/usr/bin/env python3
"""Export a Planetoid graph (Cora, CiteSeer, PubMed) to GNNACC-layout NumPy arrays.

PyTorch Geometric is needed only to download/load the dataset; normalisation, projection and
quantisation are NumPy.

Exported into --out_dir:
  adj_row_ptr.npy  int32 [N+1]   CSR of D^-1/2 (A + I) D^-1/2 (self loops added, duplicates merged)
  adj_col_idx.npy  int32 [E]
  adj_val_i8.npy   int8  [E]     normalised values in (0, 1] mapped to [0, QMAX] (see below)
  x_dense_i8.npy   int8  [N, F]  features randomly projected to F = --f_in_target, then quantised
  y.npy            int64 [N]     labels;  train_mask.npy / val_mask.npy / test_mask.npy  bool [N]
  x_raw_*.npy      (--raw_sparse) the raw bag-of-words features as CSR int8 (all values 1), for the
                   sparse-X path of a build with MAX_F_IN >= the raw dimension (1433 for Cora)
  meta.json / meta.txt

Quantisation (GNNACC saturates every operand to the Q-bit domain, QMAX = 127/7/1/1 for Q=8/4/2/1):
  * adjacency: round(v * QMAX); with --min_nonzero_adj_to_one an edge that rounds to 0 is kept at 1.
    At Q <= 2 every stored edge is 0 or 1: the normalisation weights are lost. At Q = 1 the kernel's
    bipolar quantiser maps a stored 0 to +1, so a 0 must never be stored for Q = 1 (this script
    stores 1 for every edge there).
  * features: symmetric max-abs scaling to [-QMAX, QMAX]; at Q = 1 the sign (0 -> +1).

Example:
  python3 export_planetoid_cora.py --dataset Cora --out_dir datasets/cora_q8_f256 --qbits 8 --fin 256
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, Tuple

import numpy as np


def qmax(qbits: int) -> int:
    if qbits not in (1, 2, 4, 8):
        raise ValueError("qbits must be one of {1,2,4,8}")
    return 1 if qbits == 1 else (1 << (qbits - 1)) - 1


def normalized_adjacency(edge_index: np.ndarray, n: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """CSR (indptr, indices, values) of D^-1/2 (A + I) D^-1/2 for an unweighted edge list
    [2, E] (rows = edge_index[0]). Duplicate edges are merged; every node gets a self loop."""
    ei = np.asarray(edge_index, dtype=np.int64)
    if ei.ndim != 2 or ei.shape[0] != 2:
        raise ValueError("edge_index must have shape [2, E]")
    if ei.size and (ei.min() < 0 or ei.max() >= n):
        raise ValueError("edge index outside [0, n)")
    src = np.concatenate([ei[0], np.arange(n)])
    dst = np.concatenate([ei[1], np.arange(n)])
    key = np.unique(src * n + dst)                    # merged, sorted by (row, col)
    rows, cols = key // n, key % n
    deg = np.bincount(rows, minlength=n).astype(np.float64)
    dis = np.zeros(n)
    np.power(deg, -0.5, out=dis, where=deg > 0)
    vals = dis[rows] * dis[cols]
    indptr = np.zeros(n + 1, dtype=np.int64)
    np.cumsum(np.bincount(rows, minlength=n), out=indptr[1:])
    return indptr, cols, vals


def quantize_nonneg_to_int8(x: np.ndarray, qbits: int, *, min_nonzero_to_one: bool = True) -> np.ndarray:
    """Map non-negative values in [0, 1] to [0, QMAX]. Q=1: 1 for every value > 0."""
    x = np.asarray(x, dtype=np.float64)
    if qbits == 1:
        return np.where(x > 0, 1, 0).astype(np.int8)
    y = np.rint(np.clip(x, 0.0, 1.0) * qmax(qbits)).astype(np.int32)
    if min_nonzero_to_one:
        y = np.where((x > 0) & (y == 0), 1, y)
    return y.astype(np.int8)


def random_projection_binary_features(X: np.ndarray, out_dim: int, seed: int = 1) -> np.ndarray:
    """Project features with a dense random {-1,+1} matrix, scaled by 1/sqrt(F_in)."""
    rng = np.random.default_rng(seed)
    R = rng.integers(0, 2, size=(X.shape[1], out_dim), dtype=np.int8).astype(np.int32) * 2 - 1
    Y = (np.asarray(X).astype(np.int32) @ R).astype(np.float32)
    return Y / np.float32(np.sqrt(X.shape[1]))


def quantize_signed_to_int8(x: np.ndarray, qbits: int) -> np.ndarray:
    """Symmetric max-abs quantisation to [-QMAX, QMAX]; Q=1: sign with 0 -> +1."""
    x = np.asarray(x, dtype=np.float64)
    if qbits == 1:
        return np.where(x >= 0, 1, -1).astype(np.int8)
    m = float(np.max(np.abs(x))) if x.size else 0.0
    if m == 0.0:
        return np.zeros_like(x, dtype=np.int8)
    q = qmax(qbits)
    return np.clip(np.rint(x / m * q), -q, q).astype(np.int8)


def export_arrays(edge_index: np.ndarray, x: np.ndarray, *, qbits: int, f_in_target: int, seed: int,
                  min_nonzero_adj_to_one: bool) -> Dict[str, np.ndarray]:
    n = x.shape[0]
    indptr, cols, vals = normalized_adjacency(edge_index, n)
    out = {
        "adj_row_ptr": indptr.astype(np.int32),
        "adj_col_idx": cols.astype(np.int32),
        "adj_val_i8": quantize_nonneg_to_int8(vals, qbits, min_nonzero_to_one=(min_nonzero_adj_to_one or qbits == 1)),
        "x_dense_i8": quantize_signed_to_int8(random_projection_binary_features(x, f_in_target, seed), qbits),
    }
    return out


def raw_sparse(x: np.ndarray) -> Dict[str, np.ndarray]:
    nz = np.asarray(x) != 0
    rows, cols = np.nonzero(nz)
    indptr = np.zeros(x.shape[0] + 1, dtype=np.int32)
    np.cumsum(nz.sum(1), out=indptr[1:])
    return {"x_raw_row_ptr": indptr, "x_raw_col_idx": cols.astype(np.int32),
            "x_raw_val_i8": np.ones(cols.size, dtype=np.int8)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    ap.add_argument("--dataset", default="Cora", choices=["Cora", "CiteSeer", "PubMed"])
    ap.add_argument("--dataset_root", default=str(Path.home() / ".pyg"))
    ap.add_argument("--out_dir", required=True)
    ap.add_argument("--qbits", type=int, default=8, choices=[1, 2, 4, 8])
    ap.add_argument("--f_in_target", "--fin", dest="f_in_target", type=int, default=256,
                    help="projected feature width (must not exceed the build's MAX_F_IN)")
    ap.add_argument("--max_f_in", type=int, default=256, help="MAX_F_IN of the bitstream (default build: 256)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--min_nonzero_adj_to_one", action="store_true")
    ap.add_argument("--raw_sparse", action="store_true", help="also export the raw features as CSR")
    args = ap.parse_args(argv)
    if not 1 <= args.f_in_target <= args.max_f_in:
        ap.error(f"--f_in_target must lie in [1, --max_f_in={args.max_f_in}]")

    try:
        from torch_geometric.datasets import Planetoid
    except Exception as e:  # pragma: no cover - depends on the environment
        raise SystemExit("PyTorch Geometric is needed to load the dataset (pip install torch torch-geometric).\n"
                         f"Import error: {e}")
    data = Planetoid(root=args.dataset_root, name=args.dataset)[0]
    x = data.x.cpu().numpy()
    ei = data.edge_index.cpu().numpy()
    n = int(data.num_nodes)
    print(f"Loaded {args.dataset}: N={n}, F={x.shape[1]}, edges={ei.shape[1]}")

    arrays = export_arrays(ei, x, qbits=args.qbits, f_in_target=args.f_in_target, seed=args.seed,
                           min_nonzero_adj_to_one=args.min_nonzero_adj_to_one)
    if args.raw_sparse:
        arrays.update(raw_sparse(x))
    arrays.update(y=data.y.cpu().numpy(), train_mask=data.train_mask.cpu().numpy(),
                  val_mask=data.val_mask.cpu().numpy(), test_mask=data.test_mask.cpu().numpy())
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for k, v in arrays.items():
        np.save(out_dir / f"{k}.npy", v)
    meta = {"dataset": args.dataset, "num_nodes": n, "num_edges_csr": int(arrays["adj_col_idx"].size),
            "F_original": int(x.shape[1]), "F_target": int(args.f_in_target), "qbits": int(args.qbits),
            "seed": int(args.seed), "adjacency": "D^-1/2 (A+I) D^-1/2, self loops added, duplicates merged",
            "files": sorted(f"{k}.npy" for k in arrays)}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    (out_dir / "meta.txt").write_text("".join(f"{k}={v}\n" for k, v in meta.items() if k != "files"))
    print(f"Wrote {len(arrays)} arrays and meta.json to {out_dir}")
    print(f"Per layer: num_nodes={n} num_edges={meta['num_edges_csr']} f_in={args.f_in_target} "
          f"(x_stride={args.f_in_target}); pad the class count of the last layer as needed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
