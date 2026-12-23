#!/usr/bin/env python3
"""Run the seeded C++ campaigns (hls/tb/campaign.cpp) and record them in ledger/model_campaign.json.

The campaign program runs the kernels of the three IPs (sidecar, checker, gate) on synthetic frames and
counts identity, visibility and admission events; every one is expected to be zero. A frame depends only on
(seed, frame index), so a campaign split into shards gives the same totals as one process.

    python scripts/run_campaign.py              smoke campaigns (seconds); prints the totals
    python scripts/run_campaign.py --check      rerun the smoke campaigns and compare them, count for count,
                                                with the "smoke" block of the ledger
    python scripts/run_campaign.py --full       the recorded campaigns (minutes on two cores); rewrites
                                                ledger/model_campaign.json

These are model-level campaigns on synthetic operands. They exercise the protocol and its implementation in
C++; they are not the paper's board campaigns and carry no timing or energy information.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accord.stats.bounds import clopper_pearson_zero_event_ucb      # noqa: E402

LEDGER = ROOT / "ledger" / "model_campaign.json"
ALPHA = 0.0125                      # per endpoint, as in the paper's Table 6
KEEP = {"campaign", "contract", "seed", "frame_range", "slack", "dims", "stops", "checker_reasons", "name"}

# name -> (contract kind, mode, frames, seed, slack)
SMOKE = {
    "honest_test": ("test", "honest", 4000, 7, -1),
    "honest_test_slack8": ("test", "honest", 2000, 7, 8),
    "honest_stress": ("stress", "honest", 2000, 7, -1),
    "attack_test": ("test", "attack", 4000, 7, -1),
    "attack_stress": ("stress", "attack", 2000, 7, -1),
}
FULL = {
    "honest_test": ("test", "honest", 5_200_000, 2027, -1),
    "honest_test_slack8": ("test", "honest", 1_000_000, 2028, 8),
    "honest_stress": ("stress", "honest", 2_000_000, 2029, -1),
    "attack_test": ("test", "attack", 2_000_000, 2030, -1),
    "attack_stress": ("stress", "attack", 1_000_000, 2031, -1),
}


def merge(a, b):
    """Sum two campaign results; descriptive fields must agree and are kept."""
    if isinstance(a, dict):
        out = {}
        for k in a:
            if k == "shard":
                continue
            if k in KEEP:
                assert a[k] == b[k], (k, a[k], b[k])
                out[k] = a[k]
            else:
                out[k] = merge(a[k], b[k])
        return out
    if isinstance(a, list):
        assert len(a) == len(b)
        return [merge(x, y) for x, y in zip(a, b)]
    return a + b


def build(build_dir: pathlib.Path) -> None:
    r = subprocess.run(["make", "-C", str(ROOT / "hls"), f"BUILD={build_dir}", f"PYTHON={sys.executable}", "campaign-bin"],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout + r.stderr)


def run_one(build_dir: pathlib.Path, spec, shards: int) -> dict:
    kind, mode, frames, seed, slack = spec
    exe = build_dir / f"campaign_{kind}"

    def shard(i):
        cmd = [str(exe), mode, "--frames", str(frames), "--seed", str(seed), "--shard", f"{i}/{shards}"]
        if mode == "honest":
            cmd += ["--slack", str(slack)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode not in (0, 1):
            raise RuntimeError(r.stderr)
        return json.loads(r.stdout)

    with ThreadPoolExecutor(shards) as ex:
        parts = list(ex.map(shard, range(shards)))
    res = parts[0]
    res.pop("shard", None)
    for p in parts[1:]:
        res = merge(res, p)
    res.pop("shard", None)
    return res


def bounds(res: dict) -> dict:
    """Zero-event Clopper-Pearson upper bounds at ALPHA for the endpoints that had no event."""
    ev = res["events"]
    out = {}
    units = {"identity_per_rank_decision": ("identity", res["rank_decisions"]),
             "identity_per_granted_destination": ("identity", res["granted_destinations"]),
             "visibility_per_frame": ("visibility", res["frames"]),
             "admission_per_committed_frame": ("admission", res["committed_frames"])}
    if res["campaign"] == "honest" and res["slack"] < 0:
        units["liveness_per_requested_destination"] = ("liveness", res["requested_destinations"])
    for name, (event, n) in units.items():
        out[name] = {"n": n, "events": ev[event],
                     "ucb": clopper_pearson_zero_event_ucb(n, ALPHA) if ev[event] == 0 and n > 0 else None}
    return out


def run_set(specs: dict, build_dir: pathlib.Path, shards: int, verbose=True) -> dict:
    out = {}
    for name, spec in specs.items():
        res = run_one(build_dir, spec, shards)
        res["bounds"] = bounds(res)
        out[name] = res
        if verbose:
            e = res["events"]
            extra = ""
            if "attacks" in res:
                extra = f", {sum(a['frames'] for a in res['attacks']):,} faults injected, {sum(a['escaped'] for a in res['attacks'])} escaped"
            print(f"{name:20s} {res['frames']:>11,} frames  {res['rank_decisions']:>12,} rank decisions  "
                  f"events: identity {e['identity']}, visibility {e['visibility']}, admission {e['admission']}, "
                  f"liveness {e['liveness']}{extra}", flush=True)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--full", action="store_true", help="run the recorded campaigns and rewrite the ledger")
    ap.add_argument("--check", action="store_true", help="compare the smoke campaigns with the ledger")
    ap.add_argument("--build", default=str(ROOT / "build"), help="build directory (default build/)")
    ap.add_argument("--shards", type=int, default=max(1, min(8, os.cpu_count() or 1)))
    args = ap.parse_args()
    build_dir = pathlib.Path(args.build).resolve()
    build(build_dir)

    smoke = run_set(SMOKE, build_dir, args.shards, verbose=not args.check)
    events = sum(sum(r["events"].values()) for r in smoke.values())
    if args.check:
        led = json.loads(LEDGER.read_text(encoding="utf-8"))
        if led["smoke"] != json.loads(json.dumps(smoke)):
            print("smoke campaigns differ from ledger/model_campaign.json", file=sys.stderr)
            return 1
        print(f"smoke campaigns reproduce the ledger count for count ({sum(r['frames'] for r in smoke.values()):,} frames, "
              f"{events} events)")
        return 1 if events else 0
    if not args.full:
        return 1 if events else 0

    full = run_set(FULL, build_dir, args.shards)
    cxx = subprocess.run([os.environ.get("CXX", "g++"), "--version"], capture_output=True, text=True).stdout.splitlines()[0]
    doc = {
        "_meta": {
            "kind": "model_campaign",
            "note": "Counts produced by hls/tb/campaign.cpp, which runs this repository's C++ kernels on seeded synthetic "
                    "frames. They are results of this repository's model, not of the paper's board campaigns, and carry "
                    "no timing or energy information. Regenerate with: python scripts/run_campaign.py --full",
            "program": "hls/tb/campaign.cpp",
            "alpha_per_endpoint": ALPHA,
            "bound": "one-sided Clopper-Pearson for zero events in n units: 1 - alpha**(1/n) (accord.stats.bounds)",
            "regimes": {"gaussian": "independent Gaussian words", "planted": "one key per destination follows its query",
                        "near_tie": "four coinciding keys, one word moved by one LSB", "exact_tie": "four coinciding keys"},
            "specs": {k: dict(zip(("contract", "mode", "frames", "seed", "slack"), v)) for k, v in FULL.items()},
            "smoke_specs": {k: dict(zip(("contract", "mode", "frames", "seed", "slack"), v)) for k, v in SMOKE.items()},
            "compiler": cxx,
        },
        "smoke": smoke,
        "full": full,
    }
    LEDGER.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {LEDGER.relative_to(ROOT)}")
    return 1 if events or sum(sum(r["events"].values()) for r in full.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
