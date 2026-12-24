"""One relation transaction in the terminal, step by step.

    python -m accord                 the tour
    python -m accord --seed 5        with another frame
    python -m accord --rtl           and then the same frame through the RTL of the relation path (needs verilator, g++)

Everything printed is computed while it runs: the integer reference of this package proposes a neighbour set from
6-bit codes, discloses further bits where they are needed, and hands the claim to the independent checker; then a
producer that lies sends its versions of the same claim. The frame is synthetic and the contract holds random tables,
not a trained model, so the classes mean nothing.
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

from . import policy
from .certify import DestProblem, bounds, ca_arcs, reference_topr, to_witness
from .checker import Checker
from .contract import Contract
from .demo import hls_test_contract
from .evidence import Evidence, trunk
from .pipeline import Faults, run_frame
from .rescue import RescueBudget
from .virtual import synthetic_frames
from .witness import Witness, make_witness


class Ink:
    """Colours for a terminal; plain text for a pipe or with NO_COLOR set."""

    def __init__(self, on: bool):
        self.on = on

    def __call__(self, text: str, *codes: int) -> str:
        return f"\x1b[{';'.join(map(str, codes))}m{text}\x1b[0m" if self.on else text

    def bold(self, t: str) -> str: return self(t, 1)
    def dim(self, t: str) -> str: return self(t, 2)
    def good(self, t: str) -> str: return self(t, 1, 32)
    def bad(self, t: str) -> str: return self(t, 1, 31)
    def lead(self, t: str) -> str: return self(t, 36)


def interesting(c: Contract, seed: int) -> tuple:
    """A frame that commits, and a destination of it that asks for two neighbours and closes after a few more planes:
    (z_B, H, evidence, destination, its problem, the certifier's result)."""
    zB, H = synthetic_frames(c, 40, seed=seed, exits=False)
    best = None
    for f in range(len(zB)):
        ev = trunk(c, H[f], frame=100 + f, epoch=7)
        R = policy.requests(c, zB[f])
        if not run_frame(c, zB[f], ev).c_commit:
            continue
        for i in np.flatnonzero(R == 2):
            cand = c.cand(i)
            p = DestProblem(ev.q[i], ev.k[cand], c.bias[i, cand], c.tie_rank[cand])
            r = ca_arcs(p, 2, db=c.a.DB, sigma=c.sigma)
            score = abs(r.tq - 1) * 10 + abs(int(r.W) - 3)
            if r.r_claim == 2 and r.W > 0 and not r.tie_claim and (best is None or score < best[0]):
                best = (score, zB[f], H[f], ev, int(i), p, r)
        if best is not None and best[0] == 0:
            break
    return best[1:]


def picture(c: Contract, dest: int, L, U, members, show, lo: int, hi: int, ink: Ink, width: int = 46) -> list[str]:
    """Score intervals of a few candidates as bars; the members of the leading set are marked."""
    cand, out = c.cand(dest), []
    worst_in = min(int(L[m]) for m in members)
    for s in show:
        a, b = (int((v - lo) * (width - 1) / max(hi - lo, 1)) for v in (int(L[s]), int(U[s])))
        bar = " " * a + "├" + "━" * max(b - a - 1, 0) + ("┤" if b > a else "")
        inside, over = s in members, int(U[s]) >= worst_in and s not in members
        line = f"     token {cand[s]:>2}  {ink.lead(bar.ljust(width)) if inside else bar.ljust(width)}"
        out.append(line + ("  leads" if inside else ink.bad("  could still win") if over else ink.dim("  out")))
    return out


def lies(c: Contract, w: Witness, zB) -> list[tuple[str, Witness]]:
    """What a producer may send instead of an honest witness. Each comes with a digest that fits, because the digest is
    no secret."""
    base = dict(r_claim=w.r_claim, members=w.members, qmask=w.qmask, cmask=w.cmask, tie_claim=w.tie_claim, rescue=w.rescue)

    def forged(frame=w.frame, epoch=w.epoch, dest=w.dest, r_req=w.r_req, **kw) -> Witness:
        return make_witness(frame, epoch, dest, r_req, **dict(base, **kw))
    other = next(s for s in range(c.a.NCAND) if s not in w.members)
    quiet = next(int(i) for i in np.flatnonzero(policy.requests(c, zB) == 0)) if (policy.requests(c, zB) == 0).any() else None
    out = [("another neighbour in place of one of the two", forged(members=(w.members[0], other))),
           ("the right set, without the bits that prove it", forged(qmask=0, cmask=(0,) * c.a.NCAND)),
           ("a tie where there is none", forged(tie_claim=True)),
           ("the claim of another frame", forged(frame=w.frame + 1)),
           ("one bit changed on the way", Witness(**{**w.__dict__, "members": (w.members[1], other)}))]
    if quiet is not None:
        out.insert(4, ("a destination nobody asked for", forged(dest=quiet)))
    if not RescueBudget(c, zB).would_admit(w.dest):         # otherwise omitting one is safe, and the claim is true
        out.insert(2, ("one neighbour instead of two, as if omitting one were safe", forged(r_claim=1, members=w.members[:1], rescue=True)))
    return out


def tour(seed: int = 7, ink: Ink | None = None, say=print) -> dict:
    """Print the tour; returns what it found, for the tests."""
    ink = ink or Ink(False)
    c = hls_test_contract()
    a = c.a
    zB, H, ev, i, p, r = interesting(c, seed)
    cand = c.cand(i)
    zeros = np.zeros(a.NCAND, dtype=np.int64)
    L0, U0 = bounds(p.q, p.K, p.bias, 0, zeros, a.DB, c.sigma)
    L1, U1 = bounds(p.q, p.K, p.bias, r.tq, r.tc, a.DB, c.sigma)
    members = tuple(int(m) for m in r.members)
    lead = sorted(range(a.NCAND), key=lambda s: -(int(L0[s]) + int(U0[s])))
    show = sorted({*members, *lead[:5]}, key=lambda s: -(int(L0[s]) + int(U0[s])))
    lo, hi = min(int(L0[s]) for s in show), max(int(U0[s]) for s in show)
    planes = (1 + a.NCAND) * a.DB
    read = int(r.tq) + int(np.sum(r.tc))
    say("")
    say(ink.bold("  ACCORD-IC: one relation transaction"))
    say("")
    say(f"  {ink.bold('1')}  Token {i} needs its 2 best neighbours out of {a.NCAND}. The fast path has read {a.BP} of the {a.BR} bits of each")
    say("     score word, so every score is an interval:")
    say("")
    for line in picture(c, i, L0, U0, tuple(lead[:2]), show, lo, hi, ink):
        say(line)
    say("")
    say(f"  {ink.bold('2')}  Not certain. It reads {read} more bit planes, {r.tq} of the query and {int(np.sum(r.tc))} of the keys, where they help most:")
    say("")
    for line in picture(c, i, L1, U1, members, show, lo, hi, ink):
        say(line)
    say("")
    same = set(members) == set(reference_topr(np.array([int(x) for x in _scores(c, ev, i)]), c.tie_rank[cand], 2))
    say(f"     Certain now, whatever the {planes - read} planes hold that were not read: tokens {', '.join(str(int(cand[m])) for m in members)}.")
    say(ink.dim(f"     (the full {a.BR}-bit scores give {'the same two' if same else 'something else, which must not happen'})"))
    say("")
    w = to_witness(ev.frame, ev.epoch, i, 2, r, a.DB)

    def verdict(x: Witness) -> str:
        chk = Checker(c)
        chk.begin_frame(ev.frame, ev.epoch, zB)
        return chk.check(ev, x).reason
    honest = verdict(w)
    say(f"  {ink.bold('3')}  The claim goes to an independent checker, which trusts nothing in it and computes the request, the bounds and")
    say(f"     the closure again.  {ink.good('granted') if honest == 'ok' else ink.bad(honest)}")
    say("")
    say(f"  {ink.bold('4')}  The same checker, and a producer that lies:")
    say("")
    refused = {}
    for what, x in lies(c, w, zB):
        refused[what] = verdict(x)
        say(f"     {what:<60} {ink.bad('refused') if refused[what] != 'ok' else ink.good('granted')}  {ink.dim('(' + refused[what] + ')')}")
    say("")
    res = run_frame(c, zB, ev)

    def upset(e: Evidence) -> Evidence:
        e = e.copy()
        j = next(iter(res.committed.values()))[0]
        e.P[j, 0] ^= 1
        return e
    hit = run_frame(c, zB, ev, faults=Faults(evidence_after_check=upset))
    changed = int(np.count_nonzero(res.z != zB))
    say(f"  {ink.bold('5')}  The frame commits once: base logits plus the correction of {len(res.committed)} granted destinations, {changed} of {c.ncls} logits changed.")
    say(f"     With one bit of a granted payload row flipped after the check:  {ink.bad('nothing of it becomes visible')}, the base")
    say("     logits leave as they came." if np.array_equal(hit.z, zB) else "     logits do NOT leave as they came, which must not happen.")
    say("")
    return {"dest": i, "members": members, "same_as_reference": same, "honest": honest, "refused": refused, "commit": int(res.c_commit),
            "fault_shows_base": bool(np.array_equal(hit.z, zB)), "zB": zB, "H": H, "z": res.z, "planes_read": read}


def _scores(c: Contract, ev: Evidence, i: int):
    from .certify import scores
    cand = c.cand(i)
    return scores(ev.q[i], ev.k[cand], c.bias[i, cand], c.sigma)


def on_rtl(found: dict, ink: Ink, say=print) -> int:
    """The frame of the tour through the generated Verilog of the relation path; returns its cycles."""
    from .rtl import RtlBoard, missing
    if missing():
        say(f"  The RTL needs {', '.join(missing())}: apt install verilator g++ make")
        return 0
    board = RtlBoard()
    drv = board.driver()
    drv.start()
    r = drv.infer(found["zB"][None], found["H"][None])[0]
    cycles = drv.probe()["last_age"]
    equal = list(r["z"]) == [int(v) for v in found["z"]]
    say(f"  {ink.bold('6')}  The same frame through the RTL of the relation path, sent by the PS driver: {cycles:,} clock cycles,")
    say(f"     {ink.good('every logit equal') if equal else ink.bad('the logits differ')}.")
    say("")
    return cycles if equal else -1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m accord", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=7, help="seed of the synthetic frames")
    ap.add_argument("--rtl", action="store_true", help="also run the frame on the RTL of the relation path")
    args = ap.parse_args(argv)
    ink = Ink(sys.stdout.isatty() and "NO_COLOR" not in os.environ)
    if hasattr(sys.stdout, "reconfigure") and (sys.stdout.encoding or "").lower() not in ("utf-8", "utf8"):
        sys.stdout.reconfigure(encoding="utf-8")
    found = tour(args.seed, ink)
    ok = found["honest"] == "ok" and "ok" not in found["refused"].values() and found["same_as_reference"] and found["fault_shows_base"]
    if args.rtl:
        ok = on_rtl(found, ink) > 0 and ok
    else:
        print(ink.dim("     Next:  python -m accord --rtl              the same frame on the RTL of the relation path"))
        print(ink.dim("            python examples/digit_on_rtl.py     a handwritten digit on the RTL of the whole accelerator"))
        print("")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
