#!/usr/bin/env python3
"""Mutation test for the GNNACC kernel: every mutant must make a testbench fail.

Each mutant is one small, deliberate fault in gnnacc_gcn_qbits_channels.cpp or gnnacc.hpp
(an off-by-one, a missing check, a wrong width, ...). The script builds the testbench(es) named
for the mutant against the mutated sources and runs them; a mutant is *detected* when a build of
the testbench exits non-zero, crashes or times out. A mutant that the testbenches cannot detect
points at a gap in the tests. Mutants marked equivalent change nothing observable by design and
are listed for the record, not counted.

  python3 mutation_test.py --ap-include /path/to/include [--only NAME ...] [--sample N]

Exit status: 0 when every non-equivalent mutant is detected, 1 otherwise.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import os
import random
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = ["gnnacc_gcn_qbits_channels.cpp", "gnnacc.hpp", "tb_ref.hpp", "tb_gnnacc.cpp",
           "tb_gnnacc_3layer.cpp", "tb_gnnacc_sweep.cpp"]
K = "gnnacc_gcn_qbits_channels.cpp"
H = "gnnacc.hpp"


@dataclass(frozen=True)
class Mutant:
    name: str
    file: str
    old: str
    new: str
    qs: tuple = (8,)
    tbs: tuple = ("tb_gnnacc",)
    equivalent: str = ""        # reason, if the mutant cannot be observed by design


MUTANTS = [
    # --- quantisation and arithmetic (header) ---
    Mutant("q1_zero_maps_to_minus_one", H, "return ((int)v_in < 0) ? (q_t)-1 : (q_t)+1;",
           "return ((int)v_in <= 0) ? (q_t)-1 : (q_t)+1;", qs=(1,)),
    Mutant("asymmetric_qmin", H, "static constexpr int GNNACC_QMIN = -GNNACC_QMAX;",
           "static constexpr int GNNACC_QMIN = -GNNACC_QMAX - 1;", qs=(4,)),
    Mutant("no_upper_saturation", H, "  if (s > mx) return (acc_t)mx;\n", "\n"),
    Mutant("no_lower_saturation", H, "  if (s < mn) return (acc_t)mn;\n", "\n"),
    # --- widths ---
    Mutant("projection_acc_20_bits", K, "typedef ap_int<32> proj_acc_t;", "typedef ap_int<20> proj_acc_t;"),
    Mutant("aggregation_acc_32_bits", K, "typedef ap_int<64> agg_acc_t;", "typedef ap_int<32> agg_acc_t;"),
    # --- loaders ---
    Mutant("w_loader_drops_last_column", K,
           "      if (k >= f_in) break;\n      W_cache[o][k]",
           "      if (k >= f_in - 1) break;\n      W_cache[o][k]"),
    Mutant("w_loader_ignores_w_stride", K, "clamp_to_q(W[o * w_stride + k])", "clamp_to_q(W[o * f_in + k])"),
    Mutant("csr_check_no_monotone", K, " || v < prev || ", " || "),
    Mutant("csr_check_no_last_row", K, " || (i == num_nodes && v != num_edges)) {", ") {"),
    Mutant("csr_check_no_first_row", K, "if ((i == 0 && v != 0) || v < prev", "if (v < prev"),
    Mutant("csr_check_no_column", K, "    if (cj < 0 || cj >= num_nodes) good = false;\n", "\n"),
    Mutant("bad_csr_keeps_cache", K, "      // The cache now holds part of a malformed graph: invalidate it.\n      ADJ_valid = 0;\n",
           "      // mutant: cache kept\n"),
    # --- compute ---
    Mutant("projection_drops_last_k", K,
           "      if (k >= f_in) break;\n      const proj_acc_t xk",
           "      if (k >= f_in - 1) break;\n      const proj_acc_t xk"),
    Mutant("x_stride_ignored", K, "x_dense[i * x_stride + k]", "x_dense[i * f_in + k]"),
    Mutant("adjacency_value_unclamped", K, "const proj_acc_t a = q_to_acc(adj_val_raw[e]);",
           "const proj_acc_t a = (proj_acc_t)adj_val_raw[e];"),
    Mutant("aggregation_reads_own_row", K, "const proj_acc_t h = h_tile[j][tt];", "const proj_acc_t h = h_tile[i][tt];"),
    Mutant("out_stride_ignored", K, "out[i * out_stride + o] = sat32(acc[tt]);", "out[i * f_out + o] = sat32(acc[tt]);"),
    Mutant("last_partial_tile_dropped", K,
           "  const idx_t n_tiles = (f_out + TILE_FOUT - 1) / TILE_FOUT;\n  cnt_t pi = 0, ai = 0;\n  for",
           "  const idx_t n_tiles = f_out / TILE_FOUT;\n  cnt_t pi = 0, ai = 0;\n  for"),
    Mutant("sparse_column_check_silent", K, "if (k < 0 || k >= f_in) { bad = true; continue; }",
           "if (k < 0 || k >= f_in) { continue; }"),
    Mutant("sparse_row_check_off", K, "(i == num_nodes - 1 && end_in != x_nnz)) {\n      bad = true;",
           "(i == num_nodes - 1 && end_in != x_nnz)) {\n      bad = false;"),
    # --- control and status ---
    Mutant("abort_ignored", K, "  if (abort_flag) {\n    flags |=", "  if (false) {\n    flags |="),
    Mutant("clear_keeps_w", K, "    W_valid   = 0;\n    ADJ_valid = 0;\n    cached_w_stride  = -1;",
           "    ADJ_valid = 0;\n    cached_w_stride  = -1;"),
    Mutant("no_w_shape_guard", K, "if (cached_w_stride != w_stride || cached_f_in != f_in || cached_f_out != f_out) {",
           "if (false) {"),
    Mutant("no_adj_shape_guard", K, "if (cached_num_nodes != num_nodes || cached_num_edges != num_edges) {", "if (false) {"),
    Mutant("missing_w_reported_as_missing_adj", K,
           "      if (!W_valid) {\n        flags |= (ap_uint<32>)SF_MISSING_W;\n        st = ST_ERR_W_NOT_LOADED;",
           "      if (!ADJ_valid) {\n        flags |= (ap_uint<32>)SF_MISSING_W;\n        st = ST_ERR_W_NOT_LOADED;"),
    Mutant("x_dense_required_for_sparse", K, "(x_format == 0 && x_dense == (const io_t*)0)", "(x_dense == (const io_t*)0)"),
    Mutant("w_pointer_always_required", K, "(load_w && W == (const w_t*)0)", "(W == (const w_t*)0)"),
    Mutant("status_written_through_null", K, "if (status_out != (y_t*)0) {\n    status_out[0]", "if (true) {\n    status_out[0]"),
    Mutant("qbits_not_reported", K,
           "  flags |= (ap_uint<32>)(((uint32_t)GNNACC_Q_BITS & SF_QBITS_MASK) << SF_QBITS_SHIFT);\n", "\n"),
    Mutant("profile_counts_rows_not_edges", K,
           "    iters += (e_end > e_start) ? (cnt_t)(e_end - e_start) : (cnt_t)0;", "    iters += (cnt_t)1;"),
    Mutant("profile_words_always_written", K, "status_out[5] = profile_enable ? (y_t)proj_iters : (y_t)0;",
           "status_out[5] = (y_t)proj_iters;"),
    # --- multi-layer path ---
    Mutant("w_cache_not_rewritten", K, "      W_cache[o][k] = clamp_to_q(W[o * w_stride + k]);",
           "      if (!W_valid) W_cache[o][k] = clamp_to_q(W[o * w_stride + k]);", tbs=("tb_gnnacc_3layer",)),
    # --- equivalent by design (documented, not counted) ---
    Mutant("full_width_last_tile", K,
           "    const idx_t len  = ((base + TILE_FOUT) <= f_out) ? (idx_t)TILE_FOUT : (idx_t)(f_out - base);\n    pi += project_tile_dense",
           "    const idx_t len  = (idx_t)TILE_FOUT;\n    pi += project_tile_dense",
           equivalent="extra lanes compute on stale W rows but their outputs are never written (o < f_out guard)"),
    Mutant("no_safe_range_in_aggregation", K,
           "    safe_range(e_start_in, e_end_in, num_edges, e_start, e_end);\n#endif\n\n    for (idx_t e = e_start",
           "#endif\n\n    for (idx_t e = e_start",
           equivalent="the CSR check on load guarantees cached ranges already lie in [0, num_edges)"),
]


def apply(src_dir: Path, m: Mutant) -> None:
    p = src_dir / m.file
    s = p.read_text()
    n = s.count(m.old)
    if n != 1:
        raise RuntimeError(f"mutant {m.name}: pattern found {n} times in {m.file} (must be exactly once)")
    p.write_text(s.replace(m.old, m.new))


def build_and_run(src_dir: Path, ap_include: str, tb: str, q: int, timeout: float) -> tuple[str, str]:
    exe = src_dir / f"{tb}_q{q}"
    cmd = ["g++", "-std=c++14", "-O1", "-w", "-isystem", ap_include, "-I", str(src_dir),
           f"-DGNNACC_Q_BITS={q}", str(src_dir / K), str(src_dir / f"{tb}.cpp"), "-o", str(exe)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        return "build-error", r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "?"
    try:
        r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "detected", "timeout"
    if r.returncode != 0:
        # the testbenches print __FILE__, i.e. the scratch copy: keep the message, drop the directory
        out = (r.stderr or r.stdout).replace(str(src_dir) + os.sep, "")
        tail = out.strip().splitlines()
        return "detected", tail[0][:100] if tail else f"exit {r.returncode}"
    return "survived", "all checks passed"


def run_mutant(m: Mutant, ap_include: str, workdir: Path, timeout: float) -> tuple[Mutant, str, str]:
    d = Path(tempfile.mkdtemp(prefix=m.name + "_", dir=workdir))
    try:
        for f in SOURCES:
            shutil.copy2(HERE / f, d / f)
        apply(d, m)
        for tb in m.tbs:
            for q in m.qs:
                outcome, detail = build_and_run(d, ap_include, tb, q, timeout)
                if outcome != "survived":
                    return m, outcome, f"{tb} Q={q}: {detail}"
        return m, "survived", ", ".join(f"{tb} Q={q}" for tb in m.tbs for q in m.qs)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--ap-include", required=True, help="directory containing ap_int.h")
    ap.add_argument("--workdir", default=None, help="scratch directory (default: a temporary one)")
    ap.add_argument("--only", nargs="*", default=None, help="run only these mutants")
    ap.add_argument("--sample", type=int, default=0, help="run a random sample of N mutants (0 = all)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--json", default=None, help="also write the results to this JSON file")
    args = ap.parse_args(argv)

    if not (Path(args.ap_include) / "ap_int.h").is_file():
        print(f"ap_int.h not found in {args.ap_include}", file=sys.stderr)
        return 2
    chosen = [m for m in MUTANTS if args.only is None or m.name in args.only]
    if args.sample and args.sample < len(chosen):
        chosen = random.Random(args.seed).sample(chosen, args.sample)
    workdir = Path(args.workdir) if args.workdir else Path(tempfile.mkdtemp(prefix="gnnacc_mut_"))
    workdir.mkdir(parents=True, exist_ok=True)

    results = []
    with cf.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
        futs = [ex.submit(run_mutant, m, args.ap_include, workdir, args.timeout) for m in chosen]
        for f in cf.as_completed(futs):
            results.append(f.result())
    results.sort(key=lambda r: [m.name for m in MUTANTS].index(r[0].name))

    bad = 0
    for m, outcome, detail in results:
        tag = outcome
        if m.equivalent:
            tag = "equivalent" if outcome == "survived" else f"equivalent?({outcome})"
        elif outcome != "detected":
            bad += 1
        print(f"{tag:12s} {m.name:38s} {detail}")
    counted = [r for r in results if not r[0].equivalent]
    detected = sum(1 for r in counted if r[1] == "detected")
    if args.json:
        import json
        rows = [{"name": m.name, "file": m.file, "outcome": outcome, "detail": detail,
                 "equivalent": m.equivalent, "testbenches": list(m.tbs), "qbits": list(m.qs)}
                for m, outcome, detail in results]
        Path(args.json).write_text(json.dumps({"mutants": rows, "detected": detected, "counted": len(counted)},
                                              indent=1) + "\n", encoding="utf-8")
    print(f"\n{detected}/{len(counted)} mutants detected"
          f" ({len(results) - len(counted)} equivalent by design not counted)")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
