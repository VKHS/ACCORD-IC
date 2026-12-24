#!/usr/bin/env python3
"""The relation path as RTL at other points of the paper's breadth: more tokens N, other lattice widths D.

    python3 hw/path/points.py                    the six points below (about an hour with two cores; needs Bambu, Verilator and Yosys)
    python3 hw/path/points.py --only 96x128      one of them
    python3 hw/path/points.py --only 96x128 --no-cells      ... without the estimate of its cells
    python3 hw/path/points.py --check            ... and compare with ledger/rtl_points.json
    python3 hw/path/points.py --write            ... and rewrite it

The 48 co-designed builds of the paper are four tasks at twelve points, N in {16, 32, 64, 96} and D in {64, 128, 256} (Sec. 2, Fig. 5).
The two slices through its anchor are the six points taken here, because for them Fig. 5 (d, e) prints what the load was: the share of
sets that close on their q6 codes and the planes served per set. For each point this script

  1  makes the Verilog of the two IPs from the contract of the point (accord.demo.hls_point_contract; hls/bambu/build.py),
  2  serves random frames with the PS driver at the pins. They are chosen so that together they ask for the paper's share of
     destinations at degree 1 and 2, and so that as many sets close early, with as many planes per set, as the paper reports for
     CIFAR-100 at this point. One frame at a time gives the cycles of each stage; frames back to back give the interval, once with
     frames that all do relation work and once with the paper's share of frames that exit,
  3  has Yosys estimate the cells of both IPs and of the shell around them.

Every visible word is the one of the integer reference, at every point. The tables are random: a point here has the sizes and the load
of the paper's build and not its network, its base engine or its accuracy. Cycles are cycles of this RTL and cells are an estimate;
neither is a result of the paper or of a device.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE), str(ROOT / "hls" / "bambu"), str(ROOT / "hw" / "synth")]

from accord import policy, stream as st  # noqa: E402
from accord.certify import DestProblem, ca_arcs  # noqa: E402
from accord.demo import hls_point_contract  # noqa: E402
from accord.evidence import trunk  # noqa: E402
from accord.rtl import missing  # noqa: E402

LEDGER = ROOT / "ledger" / "rtl_points.json"
PAPER = ROOT / "ledger" / "paper_reported.json"
SLICES = ((16, 64), (16, 128), (16, 256), (32, 128), (64, 128), (96, 128))
FRAMES, STREAM = 40, 50                         # frames served one at a time; frames of the stream in which most exit
PLANES = 28 / 141                               # candidate planes per set at the anchor: scenario ``load`` of run.py


def module(name: str, path: Path):
    """hw/path, hw/synth and hls/bambu each have a script called run.py or build.py: load one by its path."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def source_digest(build) -> str:
    """One fingerprint of all C++ files the two IPs are made of (comments do not count)."""
    return hashlib.sha256(json.dumps(build.source_digests(), sort_keys=True).encode()).hexdigest()[:16]


def key(n: int, d: int) -> str:
    return f"{n}x{d}"


def paper_load(n: int, d: int) -> dict:
    """What the paper reports: the shares of its anchor (Fig. 3), and for the point the sets that close at q6 and the plane-service
    demand relative to the anchor (Fig. 5 (d, e), CIFAR-100)."""
    p = json.loads(PAPER.read_text(encoding="utf-8"))
    rates, five = p["fig3_rates"], p["breadth"]["fig5"]
    q6, demand = five["d_q6_closure_pct"], five["e_demand_over_anchor"]
    if d == 128:
        at = q6["N_at_D128"]["N"].index(n)
        closed, planes = q6["N_at_D128"]["CIFAR-100"][at], demand["N_at_D128"]["CIFAR-100"][at]
    else:
        at = q6["D_at_N16"]["D"].index(d)
        closed, planes = q6["D_at_N16"]["CIFAR-100"][at], demand["D_at_N16"]["CIFAR-100"][at]
    return {"degree_1_pct": rates["requested_R1_pct_of_post_exit_dest"]["optimized"],
            "degree_2_pct": rates["requested_R2_pct_of_post_exit_dest"]["optimized"],
            "exit_pct": rates["base_exit_pct_of_frames"]["optimized"], "closed_at_q6_pct": closed, "planes_over_anchor": planes}


def sets_of(c, h) -> np.ndarray:
    """For a lattice, by degree (0, 1, 2) and by the destinations that ask together: sets of degree 1, of degree 2, sets that close on
    their q6 codes, and candidate planes served."""
    a, groups = c.a, np.asarray(c.lut).shape[2:]
    of = np.ravel_multi_index((np.asarray(c.gamma), np.asarray(c.pi), np.asarray(c.tau)), groups)
    ev, sums = trunk(c, h, 0, 0), np.zeros((3, int(np.prod(groups)), 4))
    for i in range(a.N):
        cand = c.cand(i)
        p = DestProblem(ev.q[i], ev.k[cand], c.bias[i, cand], c.tie_rank[cand])
        for r in (1, 2):
            s = ca_arcs(p, r, db=a.DB, sigma=c.sigma)
            sums[r, of[i]] += (r == 1, r == 2, s.tq == 0, s.W)
    return sums


def frames_like(c, n: int, want: dict, seed: int = 3, tries: int = 6) -> tuple:
    """n random frames that do not exit: lattices, and for each a winner and a rival class, which decide through the request rule which
    destinations ask. Of ``tries`` lattices with every pair of classes the frame is taken that keeps the running sums (sets of degree 1
    and 2, sets closed at q6, planes) closest to those of the paper. Returns zB and H."""
    rng = np.random.default_rng(seed)
    lut = np.asarray(c.lut).reshape(c.ncls, c.ncls, -1)
    one, two = c.a.N * want["degree_1_pct"] / 100, c.a.N * want["degree_2_pct"] / 100
    goal = np.array([one, two, (one + two) * want["closed_at_q6_pct"] / 100, (one + two) * PLANES * want["planes_over_anchor"]])
    weight = np.array([1, 1, 5, 1])                                                 # how early the sets close matters most
    total, H, zB = np.zeros(4), [], []
    for k in range(1, n + 1):
        best = None
        for _ in range(tries):
            h = rng.integers(-60, 61, (c.a.N, c.a.D))
            sums = sets_of(c, h)
            adds = sum(sums[lut[..., g], g] for g in range(lut.shape[-1]))          # [winner][rival]: what the frame would add
            miss = (((total + adds - goal * k) ** 2) * weight / goal).sum(-1)
            np.fill_diagonal(miss, np.inf)
            at = np.unravel_index(int(np.argmin(miss)), miss.shape)
            if best is None or miss[at] < best[0]:
                best = miss[at], h, at, adds[at]
        _, h, (win, rival), add = best
        total += add
        z = np.rint(rng.normal(0, 60000, c.ncls)).astype(np.int64)
        z[win], z[rival] = z.max() + 40000, z.max() + 20000                         # they lead, and by less than the exit asks for
        H.append(h)
        zB.append(z)
    return np.array(zB), np.array(H)


def with_exits(c, zB, H, n: int, share: float, seed: int = 5) -> tuple:
    """n frames of which ``share`` exit, in random order; the others are the given ones, from the first on."""
    rng = np.random.default_rng(seed)
    work = n - round(n * share)
    assert work <= len(zB)
    z, h = np.zeros((n, c.ncls), dtype=np.int64), rng.integers(-60, 61, (n, c.a.N, c.a.D))
    z[:] = np.rint(rng.normal(0, 60000, (n, c.ncls)))
    z[np.arange(n), rng.integers(0, c.ncls, n)] += 2 * c.theta_exit
    at = np.sort(rng.permutation(n)[:work])
    z[at], h[at] = zB[:work], H[:work]
    return z, h


def as_they_come(path, s, zB, H) -> tuple:
    """Frames back to back, and the base logits of a frame behind its lattice, as the base engine has them: whether a frame exits is known
    only when the trunk is through with it. Returns the results, the intervals at which frames leave, and the board."""
    c, n = s.c, len(zB)
    board = s.board()
    drv = board.driver()
    drv.start()
    out = np.zeros(n * s.size["out"], dtype=np.uint32)
    drv.checker.write("burst", n)
    board.receive(out)
    board.send(1, np.concatenate([np.array(st.pack_frame(c.a, i, 0, zB[i], H[i]), dtype=np.uint32) for i in range(n)]))
    for i in range(n):
        leaves = policy.exit_test(c, zB[i])
        while board.read(0x008) < i or (leaves and drv.producer.read_array("counters", 1)[0] <= i):
            board.run(20)
        board.send(0, np.array(st.pack_base(c.a, i, 0, zB[i]), dtype=np.uint32))
    board.wait(2)
    want, _ = path.reference(c, zB, H)
    got = [st.unpack_out(c.a, out[i * s.size["out"]:(i + 1) * s.size["out"]].tolist()) for i in range(n)]
    assert all(map(path.same, got, want)), "a visible result differs from the reference"
    return got, [int(g) for g in np.diff([f["left"] for f in board.frame_cycles()])], board


def simulate(path, n: int, d: int, folder: Path) -> dict:
    s = path.Setup(str(folder / "contract.json"), folder / "verilog", None)
    c, want = s.c, paper_load(n, d)
    zB, H = frames_like(c, FRAMES, want)
    board = s.board()
    drv = board.driver(burst_max=1)
    drv.start()
    got = drv.infer(zB, H)                                                      # one at a time: what each stage takes
    ref, counters = path.reference(c, zB, H)
    assert all(map(path.same, got, ref)) and drv.counters() == counters, "a visible result or a counter differs from the reference"
    assert all(r["commit"] for r in got), "a frame did not commit"
    cnt, ages, probe = counters["producer"], [f["in_system"] for f in board.frame_cycles()], drv.probe()
    asked = cnt["req_r1"] + cnt["req_r2"]
    _, gaps, again = path.back_to_back(s, zB, H)
    mixed = with_exits(c, zB, H, STREAM, want["exit_pct"] / 100)
    results, mixed_gaps, third = as_they_come(path, s, *mixed)
    return {"contract": c.digest(), "frames": FRAMES + len(gaps) + 1 + STREAM, "cycles": board.cycle + again.cycle + third.cycle, "equals_reference": True,
            "load": {"requested_per_frame": round(asked / FRAMES, 2), "degree_2_share": round(100 * cnt["req_r2"] / asked, 1),
                     "closed_at_q6_pct": round(100 * cnt["stop_depth"][0] / asked, 1), "planes_per_set": round(cnt["W"] / asked, 3)},
            "stages": path.stage_cycles(board.timeline(got), got), "in_system": path.spread(ages),
            "most_words": {q: probe[f"max_occ_{q}"] for q in ("evidence", "witness", "frame")},
            "interval": {"every_frame_with_relations": round(float(np.mean(gaps)), 1),
                         "with_the_papers_exits": round(float(np.mean(mixed_gaps)), 1), "exits": sum(r["exit"] for r in results)}, "paper": want}


def cells(synth, c, folder: Path) -> dict:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as pool:
        ips = {w: pool.submit(synth.generated_ip, w, folder / "synth", "xcup", folder / "verilog") for w in synth.IPS}
        ips = {w: {k: v for k, v in f.result().items() if k != "layer"} for w, f in ips.items()}
    shell = synth.shell(folder / "synth" / "shell", "xcup", c)["total"]
    total = synth.add([*ips.values(), shell])
    return {**ips, "shell": shell, "total": total, "share_pct": {k: round(100 * v, 1) for k, v in synth.share(total).items()}}


def point(n: int, d: int, build, path, synth, exe: str, out: Path) -> dict:
    c, folder = hls_point_contract(n, d), out / key(n, d)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "contract.json").write_text(c.to_json(), encoding="utf-8")
    m = build.build(str(folder / "contract.json"), (folder / "verilog").resolve(), folder / "work", exe)
    res = {"trunk_units": 2 if n * d > 8192 else 1, **simulate(path, n, d, folder)}
    assert m["contract"] == res["contract"]
    if synth is not None:
        res["cells"] = cells(synth, c, folder)
    return res


def line(name: str, r: dict) -> str:
    s, cells = r["stages"], r.get("cells")
    text = (f"{name:>7}: {r['load']['requested_per_frame']:5.2f} sets per frame, {r['load']['closed_at_q6_pct']:4.1f} % closed at q6 (paper "
            f"{r['paper']['closed_at_q6_pct']}); trunk {s['trunk']['mean']:7,.0f}, certification {s['certification']['mean']:7,.0f}, then {s['after the end record']['mean']:5,.0f} "
            f"cycles; a frame every {r['interval']['with_the_papers_exits']:7,.0f}")
    return text + (f"; {cells['total']['lut']:,} LUT, {cells['total']['dsp']} DSP, {cells['share_pct']['bram']} % of the block RAM" if cells else "")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    names = [key(*p) for p in SLICES]
    ap.add_argument("--only", nargs="*", choices=names, default=names)
    ap.add_argument("--no-cells", action="store_true", help="leave the estimate of the cells out (the longest part)")
    ap.add_argument("--build", type=Path, default=ROOT / "build" / "points")
    ap.add_argument("--bambu", default=None, help="the executable of the HLS tool (default: $BAMBU or the path)")
    ap.add_argument("--check", action="store_true", help="compare with ledger/rtl_points.json")
    ap.add_argument("--write", action="store_true", help="rewrite the entries of ledger/rtl_points.json")
    args = ap.parse_args(argv)
    build, path, synth = module("bambu_build", ROOT / "hls" / "bambu" / "build.py"), module("path_run", HERE / "run.py"), module("synth_run", ROOT / "hw" / "synth" / "run.py")
    exe = build.find_tool(args.bambu)
    lack = missing() + ([] if exe else ["bambu (docs/OPEN_HLS.md says where to get it)"]) + ([] if args.no_cells or synth.yosys() else ["yosys"])
    if lack:
        print("missing: " + ", ".join(lack), file=sys.stderr)
        return 2
    book = json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.is_file() else {}
    ok = True
    for name in args.only:
        t = time.time()
        r = json.loads(json.dumps(point(*map(int, name.split("x")), build, path, None if args.no_cells else synth, exe, args.build)))
        print(f"{line(name, r)}  [{time.time() - t:.0f} s]", flush=True)
        if args.write:
            old = book.get("points", {})
            book = {"what": "the relation path (hw/rtl/accord_path.v with the IPs of hls/bambu) at the N-D points of the paper's breadth, with random tables "
                            "and the paper's load at each point; hw/path/points.py",
                    "cycles": "cycles of this RTL: no measurement on a device, and no timing report for 200 MHz",
                    "cells": "Yosys, synth_xilinx -family xcup; both IPs and the shell around them, without a base engine; no placement, routing or timing",
                    "sources": source_digest(build), "points": {k: r if k == name else old[k] for k in names if k == name or k in old}}
            if args.no_cells and "cells" in old.get(name, {}):
                book["points"][name]["cells"] = old[name]["cells"]
            LEDGER.write_text(json.dumps(book, indent=1) + "\n", encoding="utf-8")
        if args.check:
            want = book.get("points", {}).get(name, {})
            same = r == ({k: v for k, v in want.items() if k != "cells"} if args.no_cells else want)
            ok = ok and same
            print(f"         {'equals' if same else 'DIFFERS FROM'} ledger/rtl_points.json")
    if args.write:
        print(f"wrote {LEDGER.relative_to(ROOT)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
