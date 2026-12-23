#!/usr/bin/env python3
"""Try to fool the checker. Change ``my_attack`` and see whether anything wrong becomes visible.

    python examples/fool_the_checker.py              200 frames
    python examples/fool_the_checker.py --frames 2000

The attack replaces what the fast path sends to the checker. It may do what it likes with the claim, and its digest
fits, because the digest is no secret. What counts is the committed neighbour set: whenever the checker lets one through,
it has to be the set the full 10-bit scores give.
"""
import argparse
import collections
import random

from accord.certify import reference_topr, scores
from accord.demo import hls_test_contract
from accord.evidence import trunk
from accord.pipeline import Faults, run_frame
from accord.virtual import synthetic_frames
from accord.witness import Witness, make_witness

rng = random.Random(1)


def my_attack(w: Witness, pool_size: int) -> dict:
    """Return the fields of the claim you want to change. This one swaps a neighbour and pretends to have read every bit."""
    if not w.members:
        return {}
    others = [s for s in range(pool_size) if s not in w.members]
    return {"members": (rng.choice(others),) + tuple(w.members[1:]), "qmask": 15, "cmask": (15,) * pool_size}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--frames", type=int, default=200)
    args = ap.parse_args()
    c = hls_test_contract()

    def forge(w: Witness, _evidence) -> Witness:
        fields = dict(r_claim=w.r_claim, members=w.members, qmask=w.qmask, cmask=w.cmask, tie_claim=w.tie_claim, rescue=w.rescue)
        fields.update(my_attack(w, c.a.NCAND))
        return make_witness(w.frame, w.epoch, w.dest, w.r_req, rmax=c.a.RMAX, **fields)

    zB, H = synthetic_frames(c, args.frames, seed=11, exits=False)
    verdicts, wrong, committed = collections.Counter(), 0, 0
    for f in range(args.frames):
        ev = trunk(c, H[f], f, 0)
        r = run_frame(c, zB[f], ev, faults=Faults(witness=forge))
        verdicts.update(r.verdicts.values())
        for i, members in r.committed.items():
            pool = c.cand(i)
            truth = {int(pool[s]) for s in reference_topr(scores(ev.q[i], ev.k[pool], c.bias[i, pool], c.sigma), c.tie_rank[pool], len(members))}
            committed += 1
            wrong += set(int(m) for m in members) != truth
    print(f"{sum(verdicts.values())} forged claims: " + ", ".join(f"{n} {why}" for why, n in verdicts.most_common()))
    print(f"{committed} neighbour sets committed, {wrong} of them wrong")
    if wrong:
        print("You have found a hole. Please open an issue with this attack.")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
