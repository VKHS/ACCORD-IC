#!/usr/bin/env python3
"""Model studies with the integer reference (accord/) on seeded synthetic operands.

    python scripts/run_studies.py            run every study at its recorded size; rewrite ledger/model_studies.json
    python scripts/run_studies.py --check    rerun the studies at the small "smoke" size and compare them, number
                                             for number, with the "smoke" block of the ledger

Studies
  depth_vs_gap      stopping depth T_stop of CA-ARCS against the boundary gap delta of the destination, next to
                    the certifiable depth T_cert(delta) of Lemma 3 / Eq. (8), for both schedulers
  proposal_width    proposal width b_p from 4 to 8 at b_r = 10: q-proposal closure, expected stopping depth and
                    the bit-product fraction of Corollary 1
  pool_size         candidates per destination from 7 to 63: proposal closure and plane-service demand
  rescue_bound      how much of the omission bound Omega of Eq. (12) a real 2 -> 1 omission uses

The operands are synthetic (independent Gaussian words, or one planted neighbour per destination). The
numbers describe the mechanism on those operands; they are not the trained network's rates, which the paper
reports and ledger/paper_reported.json holds.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accord import certify, graph_int, theory                       # noqa: E402
from accord.config import ANCHOR, Anchor                             # noqa: E402
from accord.contract import Contract                                 # noqa: E402
from accord.policy import winner_rival                               # noqa: E402
from accord.rescue import omega_bound                                # noqa: E402

LEDGER = ROOT / "ledger" / "model_studies.json"
SIZES = {"full": {"depth_vs_gap": 24000, "proposal_width": 5000, "pool_size": 3000, "rescue_bound": 6000},
         "smoke": {"depth_vs_gap": 600, "proposal_width": 150, "pool_size": 100, "rescue_bound": 200}}
SIGMA_OP = 160.0


def draw(rng, a: Anchor, regime: str, ncand: int | None = None):
    """One destination: query word, candidate words, zero bias, tie order by slot."""
    nc = a.NCAND if ncand is None else ncand
    lo, hi = -a.XBAR, a.XBAR - 1
    q = np.clip(np.rint(rng.normal(0, SIGMA_OP, a.DS)), lo, hi).astype(np.int64)
    K = np.clip(np.rint(rng.normal(0, SIGMA_OP, (nc, a.DS))), lo, hi).astype(np.int64)
    if regime == "planted":
        j = int(rng.integers(0, nc))
        K[j] = np.clip(q + np.rint(rng.normal(0, SIGMA_OP / 4, a.DS)), lo, hi).astype(np.int64)
    return certify.DestProblem(q, K, np.zeros(nc, dtype=np.int64), np.arange(nc))


def tail(hist) -> list[float]:
    """Pr(T_stop >= t) for t = 1..db from a stop-depth histogram."""
    n = sum(hist)
    return [sum(hist[t:]) / n for t in range(1, len(hist))]


# ------------------------------------------------------------------------------------------ studies
def depth_vs_gap(n: int, seed: int = 11) -> dict:
    a = ANCHOR
    rng = np.random.default_rng(seed)
    edges = [0] + [1 << e for e in range(8, 18)]                      # gap bins: [0, 256), [256, 512), ...
    out = {"n": n, "seed": seed, "gap_bin_edges": edges, "sigma_op": SIGMA_OP}
    joint = {s: np.zeros((a.DB + 1, a.DB + 1), dtype=np.int64) for s in ("gap", "level")}
    by_bin = {s: np.zeros((len(edges), a.DB + 1), dtype=np.int64) for s in ("gap", "level")}
    tcert_bin = np.zeros((len(edges), a.DB + 1), dtype=np.int64)
    above = {"gap": 0, "level": 0}
    wrong = 0
    W = {"gap": 0, "level": 0}
    for i in range(n):
        p = draw(rng, a, "planted" if i % 2 else "gaussian")
        R = 1 + (i // 2) % 2
        s = certify.scores(p.q, p.K, p.bias)
        ref = set(certify.reference_topr(s, p.tie, R))
        delta = certify.boundary_gap(s, p.tie, R)
        tc = theory.t_cert(delta, a)
        b = int(np.searchsorted(edges, delta, side="right") - 1)
        tcert_bin[b, tc] += 1
        for sched in ("gap", "level"):
            res = certify.ca_arcs(p, R, db=a.DB, scheduler=sched)
            wrong += set(res.members) != ref
            joint[sched][tc, res.tq] += 1
            by_bin[sched][b, res.tq] += 1
            above[sched] += res.tq > tc
            W[sched] += res.W
    out["wrong_identity"] = int(wrong)
    out["tcert_by_gap_bin"] = tcert_bin.tolist()
    for sched in ("gap", "level"):
        out[sched] = {"joint_tcert_by_tstop": joint[sched].tolist(), "tstop_by_gap_bin": by_bin[sched].tolist(),
                      "above_tcert": int(above[sched]), "mean_W": W[sched] / n,
                      "mean_tstop": float((joint[sched].sum(axis=0) * np.arange(a.DB + 1)).sum() / n)}
    out["mean_tcert"] = float((tcert_bin.sum(axis=0) * np.arange(a.DB + 1)).sum() / n)
    return out


def proposal_width(n: int, seed: int = 12) -> dict:
    out = {"n_per_cell": n, "seed": seed, "b_r": ANCHOR.BR, "sigma_op": SIGMA_OP, "widths": [4, 5, 6, 7, 8], "cells": []}
    for bp in out["widths"]:
        a = Anchor(BP=bp)
        for regime in ("gaussian", "planted"):
            rng = np.random.default_rng([seed, bp, regime == "planted"])
            hist = np.zeros(a.DB + 1, dtype=np.int64)
            W = WQ = wrong = 0
            for i in range(n):
                p = draw(rng, a, regime)
                R = 1 + i % 2
                res = certify.ca_arcs(p, R, db=a.DB, scheduler="gap")
                s = certify.scores(p.q, p.K, p.bias)
                wrong += set(res.members) != set(certify.reference_topr(s, p.tie, R))
                hist[res.tq] += 1
                W += res.W
                WQ += res.WQ
            t = tail(hist.tolist())
            out["cells"].append({
                "b_p": bp, "regime": regime, "stop_depth": hist.tolist(), "wrong_identity": int(wrong),
                "proposal_closure": float(hist[0] / n), "mean_tstop": float((hist * np.arange(a.DB + 1)).sum() / n),
                "mean_W": W / n, "mean_WQ": WQ / n,
                "floor": bp * bp / a.BR ** 2,                               # b_p^2 / b_r^2
                "phi": theory.phi_from_tail(t, a),                          # Corollary 1 (i)
                "phi_p0_bound": theory.phi_p0_bound(1 - hist[0] / n, a)})
    return out


def pool_size(n: int, seed: int = 13) -> dict:
    out = {"n_per_cell": n, "seed": seed, "sigma_op": SIGMA_OP, "pools": [7, 15, 31, 63], "cells": []}
    a = ANCHOR
    for nc in out["pools"]:
        for regime in ("gaussian", "planted"):
            rng = np.random.default_rng([seed, nc, regime == "planted"])
            hist = np.zeros(a.DB + 1, dtype=np.int64)
            W = wrong = 0
            for i in range(n):
                p = draw(rng, a, regime, ncand=nc)
                R = 1 + i % 2
                res = certify.ca_arcs(p, R, db=a.DB, scheduler="gap")
                s = certify.scores(p.q, p.K, p.bias)
                wrong += set(res.members) != set(certify.reference_topr(s, p.tie, R))
                hist[res.tq] += 1
                W += res.W
            out["cells"].append({"candidates": nc, "tokens": nc + 1, "regime": regime, "stop_depth": hist.tolist(),
                                 "wrong_identity": int(wrong), "proposal_closure": float(hist[0] / n),
                                 "mean_tstop": float((hist * np.arange(a.DB + 1)).sum() / n), "mean_W": W / n,
                                 "W_per_candidate": W / n / nc})
    return out


def rescue_bound(n: int, seed: int = 14) -> dict:
    """For random frames: commit Top-2 everywhere, then omit the second neighbour of a random subset of the
    destinations (what a 2 -> 1 rescue does) and compare the change of every logit gap against the winner
    with the bound Omega_{a,b} of Eq. (12) for that subset. Two payload distributions: Gaussian payloads of the
    size the other studies use, and payloads with every word at full scale and a random sign."""
    c = Contract.random(2027, sigma=4, theta_exit=1_000_000, s_msg=8, s_out=8, out_range=20)
    a = c.a
    edges = [0.0, 1e-4, 3e-4, 1e-3, 3e-3, 1e-2, 3e-2, 0.1, 0.3, 1.0]
    out = {"frames_per_mode": n, "seed": seed, "contract": c.digest(), "ratio_bin_edges": edges, "modes": {}}
    for mode in ("gaussian", "full_scale"):
        rng = np.random.default_rng([seed, mode == "full_scale"])
        ratios = []
        hist = np.zeros(len(edges), dtype=np.int64)
        exceed = 0
        for _ in range(n):
            if mode == "gaussian":
                P = np.clip(np.rint(rng.normal(0, 40, (a.N, a.DC))), -128, 127).astype(np.int64)
            else:
                P = rng.choice(np.array([-128, 127], dtype=np.int64), size=(a.N, a.DC))
            zB = np.rint(rng.normal(0, 60000, c.ncls)).astype(np.int64)
            win, _, _ = winner_rival(zB)
            full = {i: [int(j) for j in rng.choice([j for j in range(a.N) if j != i], size=2, replace=False)]
                    for i in range(a.N)}
            k = int(rng.integers(1, a.N + 1))
            rescued = set(int(i) for i in rng.choice(a.N, size=k, replace=False))
            part = {i: (m[:1] if i in rescued else m) for i, m in full.items()}
            dz_full = graph_int.correction(c, graph_int.messages(c, full, P))
            dz_part = graph_int.correction(c, graph_int.messages(c, part, P))
            bound = omega_bound(c, win, int(sum(int(c.omega[i]) for i in rescued)))
            change = np.abs((dz_full[win] - dz_full) - (dz_part[win] - dz_part))
            for b in range(c.ncls):
                if b == win:
                    continue
                r = float(change[b] / bound[b])
                exceed += change[b] > bound[b]
                ratios.append(r)
                hist[min(int(np.searchsorted(edges, r, side="right") - 1), len(edges) - 1)] += 1
        q = np.quantile(np.array(ratios), [0.5, 0.9, 0.99])
        out["modes"][mode] = {"pairs": len(ratios), "exceed_bound": int(exceed), "largest_ratio": float(max(ratios)),
                              "ratio_quantiles": {"p50": float(q[0]), "p90": float(q[1]), "p99": float(q[2])},
                              "ratio_hist": hist.tolist()}
    return out


STUDIES = {"depth_vs_gap": depth_vs_gap, "proposal_width": proposal_width, "pool_size": pool_size, "rescue_bound": rescue_bound}


def run(size: str, verbose: bool = True) -> dict:
    out = {}
    for name, fn in STUDIES.items():
        out[name] = fn(SIZES[size][name])
        if verbose:
            print(f"{name}: done ({SIZES[size][name]:,})", flush=True)
    return json.loads(json.dumps(out))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="compare the smoke-size studies with the ledger")
    args = ap.parse_args()
    if args.check:
        smoke = run("smoke", verbose=False)
        led = json.loads(LEDGER.read_text(encoding="utf-8"))
        if led["smoke"] != smoke:
            print("smoke studies differ from ledger/model_studies.json", file=sys.stderr)
            return 1
        print("smoke studies reproduce the ledger number for number")
        return 0
    doc = {"_meta": {"kind": "model_study",
                     "note": "Computed by scripts/run_studies.py with the integer reference of accord/ on seeded synthetic "
                             "operands. Results of this repository's model, not measurements and not the trained "
                             "network's rates. Regenerate with: python scripts/run_studies.py",
                     "sizes": SIZES, "numpy": np.__version__},
           "smoke": run("smoke", verbose=False), "full": run("full")}
    LEDGER.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {LEDGER.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
