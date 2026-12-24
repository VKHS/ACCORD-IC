#!/usr/bin/env python3
"""Golden vectors for the C simulation of the HLS kernels.

The Python reference (accord/) runs a few hundred frames of the C-simulation contract
(accord.demo.hls_test_contract) and records, for every frame, the inputs and every output the
kernels must reproduce bit for bit: exit flag, requests, visible logits, committed degrees, the
correction, the five Commit conditions, stop depths, plane counts, checker reasons, the cycle
count and the sidecar's own witnesses. The suite also records the integer trunk (lattice H ->
q10 words and q8 payloads with their replay metadata).

Hostile cases are part of the suite: rewritten witnesses (every field), forged grants, payload
rows corrupted after the checker ran, stalled frames that miss the deadline by one cycle, and
checker faults. A tamper is a list of declarative operations so that the same list is applied by
this script (to the Python run) and by the testbench (to the C++ run).

    python scripts/make_golden.py --out build/golden.txt [--seed 7] [--scale 1.0] [--contract test|stress|MANIFEST.json]

``--contract`` also takes a contract manifest (``Contract.to_json()``, e.g. the output of
``python -m accord.export.cli``), so that the kernels built for a deployed contract
(``python contract/gen_contract.py --manifest ...``) can be simulated against vectors for that contract.
The suite was tuned on the two built-in contracts: its tie frames set the keys of the tokens in
``accord.demo.TIE_GROUP`` equal, which produces exact score ties only when the contract's bias of those
tokens coincides too (the built-in contracts are built that way). For another contract those frames
are near-tie cases, and the other frame classes need not all occur: the search for a frame of a class ends after
a number of tries, and ``--stats`` writes the coverage a contract gets and the classes it does not reach.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accord import policy  # noqa: E402
from accord import certify  # noqa: E402
from accord.checker import Grant, closure, interval_bounds  # noqa: E402
from accord import rescue as resc  # noqa: E402
from accord.contract import Contract  # noqa: E402
from accord.demo import CONTRACTS, TIE_GROUP  # noqa: E402
from accord.evidence import make_evidence, trunk  # noqa: E402
from accord.pipeline import Faults, run_frame  # noqa: E402
from accord.witness import Witness, witness_digest  # noqa: E402

REASON = {"ok": 0, "refused": 1, "frame": 2, "epoch": 3, "dest": 4, "digest": 5, "request": 6,
          "rescue_flag": 7, "cardinality": 8, "masks": 9, "closure": 10, "tie_flag": 11,
          "rescue_predicate": 12}
SCHED = {"gap": 0, "level": 1}

# witness tamper op codes (kept in step with hls/tb/tb_accord.cpp)
W_MEMBERS, W_QMASK, W_CMASK, W_FRAME, W_EPOCH, W_DEST, W_RREQ, W_RCLAIM, W_TIE, W_RESCUE, W_DIGEST = range(1, 12)
# evidence corruption op codes
E_ROW_EPOCH, E_ROW_ID, E_ROW_CRC, E_PAYLOAD, E_ROW_FRAME = range(1, 6)


@dataclass
class Case:
    tag: str
    frame: int
    epoch: int
    zB: np.ndarray
    ev: object
    scheduler: str = "gap"
    slack: int = -1
    checker_fault: bool = False
    extra_cycles: int = 0
    H: np.ndarray | None = None
    wit: list = field(default_factory=list)      # [(dest, reseal, [(code, *args), ...])]
    evops: list = field(default_factory=list)    # [(code, j, c, v)]
    forged: list = field(default_factory=list)   # [(frame, epoch, dest, r_commit, members, rescue)]


# ------------------------------------------------------------------------------ tampering
def apply_witness_ops(w: Witness, reseal: bool, ops) -> Witness:
    f = dict(frame=w.frame, epoch=w.epoch, dest=w.dest, r_req=w.r_req, r_claim=w.r_claim,
             members=list(w.members), qmask=w.qmask, cmask=list(w.cmask), tie_claim=w.tie_claim,
             rescue=w.rescue, digest=w.digest)
    for code, *a in ops:
        if code == W_MEMBERS:
            f["members"] = list(a)
        elif code == W_QMASK:
            f["qmask"] = a[0]
        elif code == W_CMASK:
            f["cmask"][a[0]] = a[1]
        elif code == W_FRAME:
            f["frame"] = a[0]
        elif code == W_EPOCH:
            f["epoch"] = a[0]
        elif code == W_DEST:
            f["dest"] = a[0]
        elif code == W_RREQ:
            f["r_req"] = a[0]
        elif code == W_RCLAIM:
            f["r_claim"] = a[0]
        elif code == W_TIE:
            f["tie_claim"] = bool(a[0])
        elif code == W_RESCUE:
            f["rescue"] = bool(a[0])
        elif code == W_DIGEST:
            f["digest"] ^= a[0]
    if reseal:
        f["digest"] = witness_digest(f["frame"], f["epoch"], f["dest"], f["r_req"], f["r_claim"],
                                     f["members"], f["qmask"], f["cmask"], f["tie_claim"],
                                     f["rescue"])
    f["members"] = tuple(f["members"])
    f["cmask"] = tuple(f["cmask"])
    return Witness(**f)


def apply_evidence_ops(ev, ops):
    for code, j, c, v in ops:
        if code == E_ROW_EPOCH:
            ev.row_epoch[j] = v
        elif code == E_ROW_ID:
            ev.row_id[j] = v
        elif code == E_ROW_CRC:
            ev.row_crc[j] = v
        elif code == E_PAYLOAD:
            ev.P[j, c] = v          # payload changes, stored CRC does not
        elif code == E_ROW_FRAME:
            ev.row_frame[j] = v     # a row that belongs to another frame
    return ev


# ------------------------------------------------------------------------------ reference
def run_reference(c, case: Case) -> dict:
    """Run the Python model on a case; returns the expectation record."""
    seen: dict[int, Witness] = {}
    by_dest = {d: (r, ops) for d, r, ops in case.wit}

    def witness_hook(w, ev):
        seen[w.dest] = w                      # the sidecar's own witness, before any rewrite
        if w.dest in by_dest:
            r, ops = by_dest[w.dest]
            return apply_witness_ops(w, bool(r), ops)
        return w

    faults = Faults(
        witness=witness_hook,
        evidence_after_check=(lambda ev: apply_evidence_ops(ev, case.evops)) if case.evops else None,
        forged_grants=(lambda cc, ev: [Grant(f, e, d, rc, tuple(m), bool(rs), b"\x00" * 12)
                                       for f, e, d, rc, m, rs in case.forged]) if case.forged else None,
        checker_fault=case.checker_fault, extra_cycles=case.extra_cycles)
    r = run_frame(c, case.zB, case.ev, scheduler=case.scheduler, slack=case.slack, faults=faults)
    n = c.a.N
    out = r.outcome
    return dict(
        exit=int(r.exit), R=r.R, z=r.z, c_commit=int(r.c_commit), Rhat=r.Rhat,
        dz=out.dz if out is not None else np.zeros(c.ncls, dtype=np.int64),
        flags=[int(x) for x in ((out.adm_ok, out.replay_ok, out.range_ok, out.deadline_ok, out.checker_ok)
                                if out is not None else (1, 1, 1, 1, 1))],
        stop=r.stop_depth, W=r.W, WQ=r.WQ,
        verdict=[REASON[r.verdicts[i]] if i in r.verdicts else -1 for i in range(n)],
        forged_rejected=int(r.forged_rejected), cycles=int(r.cycles), sidecar=seen,
        rescued=list(r.rescued), result=r)


# ------------------------------------------------------------------------------ generators
def _clip(x, lo, hi):
    return np.clip(np.rint(x), lo, hi).astype(np.int64)


class Gen:
    def __init__(self, c, seed: int):
        self.c, self.rng, self.a = c, np.random.default_rng(seed), c.a
        self.n_frames = 0
        self.recent: list[int] = []
        self.unit = min(1.0, c.theta_exit / 500_000)       # base logits are drawn on the scale of the exit threshold

    def ids(self):
        """A frame ID of ID_BITS bits that none of the last 16 frames used (the hardware forbids reuse within
        NONREUSE frames) and that can be incremented without wrapping, and a 15-bit epoch."""
        self.n_frames += 1
        while True:
            frame = int(self.rng.integers(0, (1 << self.a.ID_BITS) - 1))
            if frame not in self.recent and frame + 1 not in self.recent:
                break
        self.recent = (self.recent + [frame])[-16:]
        return frame, int(self.rng.integers(0, 1 << 15))

    def evidence(self, op_scale: float, frame: int, epoch: int):
        a, rng = self.a, self.rng
        q = _clip(rng.normal(0, op_scale, (a.N, a.DS)), -a.XBAR, a.XBAR - 1)
        k = _clip(rng.normal(0, op_scale, (a.N, a.DS)), -a.XBAR, a.XBAR - 1)
        P = _clip(rng.normal(0, 40, (a.N, a.DC)), -(1 << (a.PAY_BITS - 1)), (1 << (a.PAY_BITS - 1)) - 1)
        return make_evidence(self.c, q, k, P, frame, epoch)

    def logits(self, scale: float):
        return _clip(self.rng.normal(0, scale * self.unit, self.c.ncls), -(1 << 30), 1 << 30)

    def random_case(self, tag="random", **kw) -> Case:
        rng = self.rng
        frame, epoch = self.ids()
        op_scale = float(rng.choice([40, 60, 90, 120, 160]))
        zs = float(rng.choice([3000, 60_000, 300_000, 1_500_000]))
        case = Case(tag, frame, epoch, self.logits(zs), self.evidence(op_scale, frame, epoch),
                    scheduler=str(rng.choice(["gap", "level"])),
                    slack=int(rng.choice([-1, -1, -1, 0, 1, 3, 8, 30])))
        for k, v in kw.items():
            setattr(case, k, v)
        return case

    def tie_case(self, near: bool) -> Case:
        """Keys of the tokens in TIE_GROUP coincide (and so do their biases), and every query
        points at them: exact ties across the Top-R boundary at full disclosure."""
        case = self.random_case("near_tie" if near else "tie", scheduler=str(self.rng.choice(["gap", "level"])),
                                slack=-1)
        v = _clip(self.rng.normal(0, 160, self.a.DS), -self.a.XBAR, self.a.XBAR - 1)
        ev = case.ev
        for j in TIE_GROUP:
            ev.k[j] = v
        if near:                                   # one key differs by one unit in one coordinate
            col = int(self.rng.integers(0, self.a.DS))
            ev.k[TIE_GROUP[1], col] = min(ev.k[TIE_GROUP[1], col] + 1, self.a.XBAR - 1)
        for i in range(self.a.N):
            ev.q[i] = v
        return case

    def exit_case(self) -> Case:
        case = self.random_case("exit", slack=-1)
        z = case.zB.copy()
        w = int(self.rng.integers(0, self.c.ncls))
        z[w] = z.max() + 2 * self.c.theta_exit
        case.zB = z
        return case

    def trunk_case(self) -> Case:
        a, rng = self.a, self.rng
        frame, epoch = self.ids()
        H = rng.integers(-(1 << (a.H_BITS - 1)), 1 << (a.H_BITS - 1), (a.N, a.D))
        ev = trunk(self.c, H, frame, epoch)
        zs = float(rng.choice([3000, 60_000, 300_000]))
        return Case("trunk", frame, epoch, self.logits(zs), ev, scheduler=str(rng.choice(["gap", "level"])),
                    slack=int(rng.choice([-1, 3, 30])), H=H)


def nonexit(case: Case, c) -> bool:
    return not policy.exit_test(c, case.zB)


def requested(case: Case, c):
    return [i for i, r in enumerate(policy.requests(c, case.zB)) if r > 0]


TRIES = 600             # frames drawn in search of one with a given property, before the search is given up


def build_cases(c, seed: int, scale: float, unreached: set | None = None) -> list[Case]:
    """The cases of the suite. Some classes need a frame with a property a contract may not allow (an exact score tie, a
    commit, three requests): after TRIES frames without it the class is left short, and its name goes into
    ``unreached``. Both built-in contracts reach every class."""
    g, rng, a = Gen(c, seed), np.random.default_rng(seed + 1), c.a
    unreached = set() if unreached is None else unreached
    n = lambda k: max(1, int(round(k * scale)))  # noqa: E731
    cases: list[Case] = []

    # 1. plain random frames
    for _ in range(n(260)):
        cases.append(g.random_case())
    # 2. exits and boundary margins
    for _ in range(n(14)):
        cases.append(g.exit_case())
    for d in (-1, 0, 1):                                   # margin theta - 1, theta, theta + 1
        case = g.random_case("margin", slack=-1)
        z = rng.integers(-1000, 1000, c.ncls).astype(np.int64)
        w = int(rng.integers(0, c.ncls))
        z[w] = np.delete(z, w).max() + c.theta_exit + d
        case.zB = z
        cases.append(case)
    # 3. exact and near ties
    for i in range(n(24)):
        cases.append(g.tie_case(near=bool(i % 3 == 2)))
    # 3b. tied logits: winner and rival follow the smaller class index
    for _ in range(n(12)):
        case = g.random_case("logit_tie", slack=-1)
        case.zB = (rng.integers(0, 4, c.ncls) * 1000).astype(np.int64)
        cases.append(case)
    # 3c. extreme payloads: large relation messages (24-bit shadow saturation on the stress contract)
    for _ in range(n(14)):
        case = g.random_case("extreme_payload", slack=-1)
        lo, hi = -(1 << (a.PAY_BITS - 1)), (1 << (a.PAY_BITS - 1)) - 1
        case.ev = make_evidence(c, case.ev.q, case.ev.k, rng.choice([lo, hi], size=(a.N, a.DC)),
                                case.frame, case.epoch)
        cases.append(case)
    # 4. integer trunk
    for _ in range(n(16)):
        cases.append(g.trunk_case())

    # 5. witness tampers on live frames
    def tampers(case: Case, dest: int) -> list:
        r = int(policy.requests(c, case.zB)[dest])
        other = [j for j in requested(case, c) if j != dest]
        pool = list(range(a.NCAND))
        return [
            ("digest", 0, [(W_DIGEST, 1 << int(rng.integers(0, 16)))]),
            ("frame", 1, [(W_FRAME, case.frame + 1)]),
            ("epoch", 1, [(W_EPOCH, case.epoch + 1)]),
            ("dest_range", 1, [(W_DEST, 99)]),
            ("dest_dup", 1, [(W_DEST, other[0] if other else dest)]),
            ("request", 1, [(W_RREQ, (r + 1) % 3)]),
            ("claim0_members", 1, [(W_RCLAIM, 0)]),
            ("claim_over", 1, [(W_RCLAIM, 2 if r == 1 else 1)]),
            ("members_random", 1, [(W_MEMBERS, *rng.choice(pool, size=r, replace=False).tolist())]),
            ("members_dup", 1, [(W_MEMBERS, 3, 3)]),
            ("members_range", 1, [(W_MEMBERS, a.NCAND, 2)]),
            ("members_extra", 1, [(W_MEMBERS, 0, 1, 2)]),
            ("cmask_range", 1, [(W_CMASK, int(rng.integers(0, a.NCAND)), 1 << a.DB)]),
            ("qmask_range", 1, [(W_QMASK, (1 << a.DB) + 3)]),
            ("disclosure_cut", 1, [(W_QMASK, 0)] + [(W_CMASK, j, 0) for j in range(a.NCAND)]),
            ("disclosure_full", 1, [(W_QMASK, (1 << a.DB) - 1)] + [(W_CMASK, j, (1 << a.DB) - 1) for j in range(a.NCAND)]),
            ("tie_flip", 1, [(W_TIE, 1)]),
            ("tie_clear", 1, [(W_TIE, 0)]),
            ("rescue_flip", 1, [(W_RESCUE, 1)]),
            ("rescue_clear", 1, [(W_RESCUE, 0)]),
        ]
    for rep in range(n(2)):
        for k in range(20):
            for _ in range(TRIES):
                case = g.random_case("witness_tamper", slack=-1)
                live = requested(case, c)
                if live:
                    break
            else:
                unreached.add("witness_tamper")
                break
            dest = int(rng.choice(live))
            name, reseal, ops = tampers(case, dest)[k]
            case.tag = f"witness_tamper:{name}"
            case.wit = [(dest, reseal, ops)]
            cases.append(case)
    # 6. a hostile sidecar on several destinations at once
    for _ in range(n(6)):
        for _ in range(TRIES):
            case = g.random_case("witness_tamper:multi", slack=-1)
            live = requested(case, c)
            if len(live) >= 3:
                break
        else:
            unreached.add("witness_tamper:multi")
            break
        for dest in rng.choice(live, size=3, replace=False).tolist():
            name, reseal, ops = tampers(case, int(dest))[int(rng.integers(0, 20))]
            case.wit.append((int(dest), reseal, ops))
        cases.append(case)

    # 6b. a sidecar that claims a rescue the omission predicate does not admit: tiny margins, finite
    # slack, a requested Top-2 that stays open while Top-1 closes at the disclosed planes
    found = tries = 0
    while found < n(4) and tries < TRIES:
        tries += 1
        case = g.random_case("witness_tamper:rescue_predicate", slack=int(rng.choice([3, 8, 30])))
        case.zB = g.logits(3000)
        if not nonexit(case, c):
            continue
        probe = run_reference(c, case)
        for d, w in sorted(probe["sidecar"].items()):
            if w.r_req != 2 or w.r_claim != 0:
                continue
            cand = [j for j in range(a.N) if j != d]
            L, U = interval_bounds(case.ev.q[d], [case.ev.k[j] for j in cand], c.bias[d, cand], w.qmask,
                                   w.cmask, a.DB, c.sigma)
            tie = [int(c.tie_rank[j]) for j in cand]
            top1 = certify.select(L, U, 1, tie)
            ok, tie_needed = closure(L, U, tie, top1)
            if ok:
                case.wit = [(d, 1, [(W_RCLAIM, 1), (W_MEMBERS, *top1), (W_RESCUE, 1), (W_TIE, int(tie_needed))])]
                cases.append(case)
                found += 1
                break

    if found < n(4):
        unreached.add("witness_tamper:rescue_predicate")

    # 6c. a sidecar that names a tie-group member the fixed tie order ranks behind a non-member
    found = tries = 0
    while found < n(4) and tries < TRIES:
        tries += 1
        case = g.tie_case(near=False)
        probe = run_reference(c, case)
        for d, w in sorted(probe["sidecar"].items()):
            if w.r_claim < 1 or not w.tie_claim:
                continue
            cand = [j for j in range(a.N) if j != d]
            mem = list(w.members)
            worse = [sl for sl, j in enumerate(cand) if j in TIE_GROUP and sl not in mem
                     and c.tie_rank[j] > c.tie_rank[cand[mem[-1]]]]
            if worse:
                mem[-1] = worse[0]
                case.wit = [(d, 1, [(W_MEMBERS, *mem)])]
                case.tag = "witness_tamper:tie_order"
                cases.append(case)
                found += 1
                break

    if found < n(4):
        unreached.add("witness_tamper:tie_order")

    # 6d. the omission predicate at its boundary: margin = Omega^all + Omega^need + delta
    done, tries = 0, 0
    while done < n(3) and tries < TRIES:
        tries += 1
        a_cls, b_cls = (int(x) for x in rng.choice(c.ncls, size=2, replace=False))
        base = g.random_case("rescue_boundary", slack=int(rng.choice([3, 8, 30])))

        def zfor(margin):
            z = np.full(c.ncls, -3_000_000, dtype=np.int64)
            z[a_cls], z[b_cls] = 0, -int(margin)
            return z
        all_b = int(resc.omega_bound(c, a_cls, int(c.omega_bar.sum()))[b_cls])
        need_max = int(resc.omega_bound(c, a_cls, int(c.omega.sum()))[b_cls])
        if all_b + need_max + 8 >= c.theta_exit:
            continue
        probe = run_reference(c, replace(base, zB=zfor(all_b + need_max + 8)))
        if not probe["rescued"]:
            continue
        need = int(resc.omega_bound(c, a_cls, int(c.omega[probe["rescued"][0]]))[b_cls])
        for delta in (-1, 0, 1, 2):
            frame, epoch = g.ids()                      # the same evidence as a frame of its own
            ev = make_evidence(c, base.ev.q, base.ev.k, base.ev.P, frame, epoch)
            cases.append(replace(base, frame=frame, epoch=epoch, ev=ev, zB=zfor(all_b + need + delta),
                                 tag=f"rescue_boundary:{delta}"))
        done += 1
    if done < n(3):
        unreached.add("rescue_boundary")

    # 6e. two rescues that a frame could each have, but not both: the omissions of a frame add up
    done, tries = 0, 0
    while done < n(4) and tries < TRIES:
        tries += 1
        a_cls, b_cls = (int(x) for x in rng.choice(c.ncls, size=2, replace=False))
        case = g.random_case("rescue_budget", slack=int(rng.choice([3, 8, 30])))
        bound = lambda total: int(resc.omega_bound(c, a_cls, int(total))[b_cls])                  # noqa: B023, E731
        both, z = bound(c.omega_bar.sum()), np.full(c.ncls, -3_000_000, dtype=np.int64)
        z[a_cls], z[b_cls] = 0, -(both + bound(c.omega.sum()) + 8)
        if z[a_cls] - z[b_cls] >= c.theta_exit:
            continue
        first = run_reference(c, replace(case, zB=z.copy()))["rescued"][:2]
        if len(first) < 2:
            continue
        one, two = max(bound(c.omega[d]) for d in first), bound(c.omega[first].sum())
        if two <= one:
            continue
        z[b_cls] = -(both + one + 1)                    # enough for either of them; the second is refused
        case.zB = z
        cases.append(case)
        done += 1
    if done < n(4):
        unreached.add("rescue_budget")

    # 7. payload rows corrupted after the checker ran
    for k in range(n(32)):
        for _ in range(TRIES):
            case = g.random_case("evidence_corrupt", slack=-1)
            probe = run_reference(c, case)
            committed = probe["result"].committed
            if committed:
                break
        else:
            unreached.add("evidence_corrupt")
            break
        srcs = sorted({int(j) for m in committed.values() for j in m})
        j = int(rng.choice(srcs))
        kind = k % 8
        if kind == 6:                                     # a valid row of another frame of the non-reuse window
            case.evops = [(E_ROW_FRAME, j, 0, (int(case.frame) + 1 + k % 3) % (1 << a.ID_BITS))]
        elif kind == 7:                                   # ... in a row nobody was granted: replay never reads it
            free = [x for x in range(a.N) if x not in srcs]
            case.evops = [(E_ROW_FRAME, int(rng.choice(free)), 0, (int(case.frame) + 1) % (1 << a.ID_BITS))] if free else []
        elif kind == 0:
            case.evops = [(E_ROW_EPOCH, j, 0, int(case.epoch) + 1)]
        elif kind == 1:
            case.evops = [(E_ROW_ID, j, 0, (j + 1) % a.N)]
        elif kind == 2:
            case.evops = [(E_ROW_CRC, j, 0, int(case.ev.row_crc[j]) ^ 0x0100)]
        elif kind == 3:
            case.evops = [(E_PAYLOAD, j, int(rng.integers(0, a.DC)), 77)]
        elif kind == 4:                                   # a row nobody was granted: replay never reads it
            free = [x for x in range(a.N) if x not in srcs]
            case.evops = [(E_ROW_CRC, int(rng.choice(free)), 0, 12345)] if free else []
        else:
            case.evops = [(E_ROW_EPOCH, j, 0, 0), (E_PAYLOAD, j, 0, 5)]
        case.tag = f"evidence_corrupt:{kind}"
        cases.append(case)

    # 8. forged grants
    for k in range(n(12)):
        case = g.random_case("forged_grant", slack=-1)
        live = requested(case, c) or [0]
        d = int(rng.choice(live))
        members = [int(x) for x in rng.choice([x for x in range(a.N) if x != d], size=2, replace=False)]
        ok_ids = (case.frame, case.epoch)
        case.forged = [(*ok_ids, d, 2, members, False)]
        if k % 3 == 1:
            case.forged.append((case.frame, case.epoch, (d + 1) % a.N, 1, members[:1], True))
        if k % 3 == 2:
            case.forged.append((case.frame + 1, case.epoch, d, 2, members, False))
        cases.append(case)

    # 9. deadline: exactly at T_MAX passes, one cycle over fails
    for k in range(n(8)):
        for _ in range(TRIES):
            case = g.random_case("deadline", slack=-1)
            if nonexit(case, c) and requested(case, c):
                break
        else:
            unreached.add("deadline")
            break
        base = run_reference(c, case)["cycles"]
        case.extra_cycles = int(c.t_max - base) + (k % 2)
        case.tag = "deadline:over" if k % 2 else "deadline:at"
        cases.append(case)
    # 10. checker fault
    for _ in range(n(8)):
        cases.append(g.random_case("checker_fault", checker_fault=True, slack=-1))

    # 11. claims that name a little less disclosed than they rest on: the lowest plane of the query or of some
    # candidates is taken out of the masks. Whether closure still holds hangs on the exact ends of every interval,
    # those of negative words included.
    for _ in range(n(24)):
        for _ in range(TRIES):
            case = g.random_case("disclosure_less", slack=-1)
            if len(requested(case, c)) >= 3:
                break
        else:
            unreached.add("disclosure_less")
            break
        for d, w in sorted(run_reference(c, case)["sidecar"].items()):
            ops = [(W_QMASK, w.qmask & (w.qmask - 1))] if w.qmask and rng.random() < 0.4 else []
            ops += [(W_CMASK, j, m & (m - 1)) for j, m in enumerate(w.cmask) if m and rng.random() < 0.5]
            if ops:
                case.wit.append((d, 1, ops))
        cases.append(case)
    return cases


# ------------------------------------------------------------------------------ writer
def write(path: Path, c, cases: list[Case]) -> dict:
    a = c.a
    stats = dict(cases=len(cases), exits=0, commits=0, noncommits=0, rescues=0, refusals=0, range_fail=0,
                 deadline_fail=0, checker_fault=0, replay_fail=0, adm_fail=0, ties=0, forged=0,
                 rejected_reasons={}, tags={}, trunk=0, max_stop=0, max_cycles=0)
    toks: list[str] = []

    def put(*vals):
        for v in vals:
            if isinstance(v, np.ndarray):
                toks.extend(str(int(x)) for x in v.reshape(-1))
            elif isinstance(v, (list, tuple)):
                put(*v)
            else:
                toks.append(str(int(v)))

    put_kw = lambda s: toks.append(s)  # noqa: E731
    put_kw("ACCORD_GOLDEN"); put(1); put_kw(c.digest()); put_kw("NCASES"); put(len(cases))
    for idx, case in enumerate(cases):
        exp = run_reference(c, case)
        r = exp["result"]
        put_kw("CASE"); put(idx); put_kw(case.tag.replace(" ", "_"))
        put(case.frame, case.epoch, SCHED[case.scheduler], case.slack, int(case.checker_fault),
            case.extra_cycles)
        put(case.zB)
        put(0 if case.H is None else 1)
        if case.H is not None:
            put(case.H)
        put(case.ev.q, case.ev.k, case.ev.P, case.ev.row_epoch, case.ev.row_id, case.ev.row_crc, case.ev.row_frame)
        put_kw("WIT"); put(len(case.wit))
        for dest, reseal, ops in case.wit:
            put(dest, int(reseal), len(ops))
            for code, *args in ops:
                put(code, len(args), args)
        put_kw("EV"); put(len(case.evops))
        for op in case.evops:
            put(*op)
        put_kw("FORGE"); put(len(case.forged))
        for f, e, d, rc, m, rs in case.forged:
            mm = (list(m) + [-1] * 4)[:4]
            put(f, e, d, rc, len(m), mm, int(rs), 0)
        put_kw("EXPECT")
        put(exp["exit"], exp["R"], exp["z"], exp["c_commit"], exp["Rhat"], exp["dz"], exp["flags"],
            exp["stop"], exp["W"], exp["WQ"], exp["verdict"], exp["forged_rejected"], exp["cycles"])
        for i in range(a.N):
            w = exp["sidecar"].get(i)
            if w is None:
                put(0, 0, [-1] * 4, 0, 0, 0, [0] * a.NCAND, 0)
            else:
                mm = (list(w.members) + [-1] * 4)[:4]
                put(w.r_claim, len(w.members), mm, w.qmask, int(w.tie_claim), int(w.rescue),
                    list(w.cmask), w.digest)
        if case.H is not None:
            stats["trunk"] += 1

        # statistics for the coverage test
        stats["tags"][case.tag.split(":")[0]] = stats["tags"].get(case.tag.split(":")[0], 0) + 1
        stats["exits"] += exp["exit"]
        if not exp["exit"]:
            stats["commits"] += exp["c_commit"]
            stats["noncommits"] += 1 - exp["c_commit"]
            stats["rescues"] += len(exp["rescued"])
            stats["refusals"] += sum(1 for v in exp["verdict"] if v == REASON["refused"])
            f = exp["flags"]
            stats["adm_fail"] += 1 - f[0]
            stats["replay_fail"] += 1 - f[1]
            stats["range_fail"] += 1 - f[2]
            stats["deadline_fail"] += 1 - f[3]
            stats["checker_fault"] += 1 - f[4]
            stats["forged"] += exp["forged_rejected"]
            stats["ties"] += sum(1 for w in exp["sidecar"].values() if w.tie_claim)
            for v in exp["verdict"]:
                if v > 1:
                    name = next(k for k, x in REASON.items() if x == v)
                    stats["rejected_reasons"][name] = stats["rejected_reasons"].get(name, 0) + 1
            stats["max_stop"] = max(stats["max_stop"], int(np.max(exp["stop"])))
            stats["max_cycles"] = max(stats["max_cycles"], exp["cycles"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(" ".join(toks) + "\n")
    return stats


def load_contract(spec: str):
    """A built-in C-simulation contract by name, or a manifest file written by ``Contract.to_json()``."""
    if spec in CONTRACTS:
        return CONTRACTS[spec]()
    path = Path(spec)
    if not path.is_file():
        raise SystemExit(f"--contract: {spec!r} is neither one of {sorted(CONTRACTS)} nor a manifest file")
    return Contract.from_json(path.read_text())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=Path("build/golden.txt"))
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--scale", type=float, default=1.0, help="multiplies the number of cases")
    ap.add_argument("--stats", type=Path, default=None, help="write coverage statistics (JSON)")
    ap.add_argument("--contract", default="test",
                    help="the contract the vectors are written for: " + ", ".join(sorted(CONTRACTS))
                         + ", or the path of a contract manifest (JSON)")
    args = ap.parse_args(argv)
    c = load_contract(args.contract)
    unreached: set = set()
    cases = build_cases(c, args.seed, args.scale, unreached)
    stats = dict(write(args.out, c, cases), unreached=sorted(unreached))
    print(json.dumps(stats, indent=1, sort_keys=True))
    if unreached:
        print(f"this contract does not reach: {', '.join(sorted(unreached))}", file=sys.stderr)
    if args.stats:
        args.stats.parent.mkdir(parents=True, exist_ok=True)
        args.stats.write_text(json.dumps(stats, indent=1, sort_keys=True) + "\n")
    print(f"wrote {args.out}  ({len(cases)} cases, contract {c.digest()})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
