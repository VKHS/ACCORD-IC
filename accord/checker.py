"""Independent checker: the sole source of grants (paper Sec. 6, Table 2).

The checker is a separate implementation from the producer. It reads the contract and the
canonical evidence, uses only the plane bits the witness declares as disclosed, trusts none of the
proposer's bounds or coverage, and recomputes everything in plain Python integers:

    ownership / epoch / digest, the request R_i from the LUT, cardinality, mask coverage,
    bounds (5) for every candidate of the full pool C_i, closure (6) with the tie order,
    the tie and rescue flags, and the omission predicate (13).

A grant is a token minted with a secret that only the checker holds; the Graph Commit Table
verifies tokens and accepts nothing else. In hardware the same property comes from the
checker being the only block wired to the GCT allocate port (assumption A2); here it is
modelled with a keyed MAC so that tests can try to forge a grant.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass

import numpy as np

from . import policy
from .contract import Contract
from .evidence import Evidence
from .rescue import RescueBudget
from .witness import Witness, witness_digest


@dataclass(frozen=True)
class Grant:
    frame: int
    epoch: int
    dest: int
    r_commit: int
    members: tuple[int, ...]   # source token ids (not candidate slots)
    rescue: bool
    token: bytes


@dataclass(frozen=True)
class Verdict:
    ok: bool                   # the witness is acceptable (a refusal is acceptable and carries no grant)
    reason: str                # 'ok', 'refused', or the first failed obligation
    grant: Grant | None = None


def _known(word: int, mask: int, db: int) -> tuple[int, int]:
    """(lo, unknown) of one word using only the q6 part and the residual planes in ``mask``."""
    full = (1 << db) - 1
    r = word & full
    return (word - r) + (r & mask), full & ~mask


def interval_bounds(q, K, bias, qmask: int, cmask, db: int, sigma: int):
    """Eq. (5) in plain Python integers: [L_j, U_j] for every candidate row of K."""
    qk = [_known(int(x), qmask, db) for x in q]
    L, U = [], []
    for j, row in enumerate(K):
        lo = hi = int(bias[j])
        for (ql, qu), x in zip(qk, row):
            kl, ku = _known(int(x), int(cmask[j]), db)
            qh, kh = ql + qu, kl + ku
            prods = (ql * kl, ql * kh, qh * kl, qh * kh)
            lo += min(prods)
            hi += max(prods)
        L.append(_rne_shift(lo, sigma))
        U.append(_rne_shift(hi, sigma))
    return L, U


def _rne_shift(x: int, s: int) -> int:
    if s == 0:
        return x
    q, rem, half = x >> s, x & ((1 << s) - 1), 1 << (s - 1)
    return q + (1 if (rem > half or (rem == half and (q & 1))) else 0)


def closure(L, U, tie, members) -> tuple[bool, bool]:
    """(closed, tie_needed) for ``members`` over the whole pool (Eq. 6 with the fixed tie order)."""
    tie_needed = False
    out = [k for k in range(len(L)) if k not in members]
    for j in members:
        for k in out:
            if L[j] > U[k]:
                continue
            if L[j] == U[j] == L[k] == U[k] and tie[j] < tie[k]:
                tie_needed = True
                continue
            return False, False
    return True, tie_needed


class Checker:
    """One checker per frame stream; ``begin_frame`` loads the trusted frame metadata."""

    def __init__(self, c: Contract, secret: bytes | None = None):
        self.c = c
        self._secret = secret if secret is not None else secrets.token_bytes(32)
        self._open = False

    # ------------------------------------------------------------------ grants
    def _mac(self, frame, epoch, dest, r_commit, members, rescue) -> bytes:
        msg = repr((int(frame), int(epoch), int(dest), int(r_commit),
                    tuple(int(m) for m in members), bool(rescue))).encode()
        return hmac.new(self._secret, msg, hashlib.sha256).digest()[:12]

    def verify_token(self, g: Grant) -> bool:
        """What the GCT sees: a yes/no on a token, never the key."""
        return hmac.compare_digest(
            g.token, self._mac(g.frame, g.epoch, g.dest, g.r_commit, g.members, g.rescue))

    # ------------------------------------------------------------------ frames
    def begin_frame(self, frame: int, epoch: int, zB, fault: bool = False) -> None:
        self.frame, self.epoch = int(frame), int(epoch)
        self.zB = np.asarray(zB, dtype=np.int64)
        self.R = policy.requests(self.c, self.zB)
        self.budget = RescueBudget(self.c, self.zB)
        self.fault = bool(fault)         # checker self-test / redundancy mismatch: escalate
        self.granted: dict[int, Grant] = {}
        self.decided: set[int] = set()     # destinations that already received a verdict
        self.log: list[tuple[int, str]] = []
        self._open = True

    def _reject(self, w: Witness, reason: str) -> Verdict:
        self.log.append((w.dest, reason))
        return Verdict(False, reason)

    def check(self, ev: Evidence, w: Witness, sealed: bool | None = None) -> Verdict:
        """Verdict on one witness. A destination gets one verdict per frame: whatever the first
        witness for it earns (grant, refusal or rejection) is final, so a later witness for the
        same destination is rejected. ``sealed`` says whether the digest is right, where the words of the
        record are at hand; without it the digest is computed from the fields."""
        if not self._open:
            raise RuntimeError("begin_frame first")
        # ownership, epoch, destination, once per destination
        if w.frame != self.frame:
            return self._reject(w, "frame")
        if w.epoch != self.epoch or ev.epoch != self.epoch or ev.frame != self.frame:
            return self._reject(w, "epoch")
        if not (0 <= w.dest < self.c.a.N) or w.dest in self.decided:
            return self._reject(w, "dest")
        self.decided.add(w.dest)
        if sealed is None:
            sealed = w.digest == witness_digest(w.frame, w.epoch, w.dest, w.r_req, w.r_claim, w.members, w.qmask, w.cmask,
                                                w.tie_claim, w.rescue, self.c.a.ID_BITS)
        return self._check(ev, w, sealed)

    def _check(self, ev: Evidence, w: Witness, sealed: bool) -> Verdict:
        c, a = self.c, self.c.a
        if not sealed:
            return self._reject(w, "digest")
        # request recomputed from the LUT
        if w.r_req != int(self.R[w.dest]):
            return self._reject(w, "request")
        # a refusal carries no authority, so there is nothing more to verify
        if w.r_claim == 0:
            if w.members or w.rescue or w.tie_claim:
                return self._reject(w, "cardinality")
            self.log.append((w.dest, "refused"))
            return Verdict(True, "refused")
        if w.r_req == 0:
            return self._reject(w, "request")
        # cardinality and flags
        rescue = (w.r_req == 2 and w.r_claim == 1)
        if w.rescue != rescue or not (w.r_claim == w.r_req or rescue):
            return self._reject(w, "rescue_flag")
        nc = a.N - 1
        if len(w.members) != w.r_claim or len(set(w.members)) != len(w.members) or \
                any(not (0 <= m < nc) for m in w.members):
            return self._reject(w, "cardinality")
        # mask coverage: one mask per candidate of the full pool, planes within range
        full = (1 << a.DB) - 1
        if len(w.cmask) != nc or not all(0 <= m <= full for m in w.cmask) or \
                not (0 <= w.qmask <= full):
            return self._reject(w, "masks")
        # bounds over the full pool from canonical evidence and the disclosed planes only
        i = w.dest
        cand = [j for j in range(a.N) if j != i]
        L, U = interval_bounds(ev.q[i], [ev.k[j] for j in cand], c.bias[i, cand],
                               w.qmask, w.cmask, a.DB, c.sigma)
        tie = [int(c.tie_rank[j]) for j in cand]
        ok, tie_needed = closure(L, U, tie, w.members)
        if not ok:
            return self._reject(w, "closure")
        if tie_needed != w.tie_claim:
            return self._reject(w, "tie_flag")
        # omission predicate (13) over everything rescued so far in this frame
        if rescue and not self.budget.admit(i):
            return self._reject(w, "rescue_predicate")
        members = tuple(cand[m] for m in w.members)
        g = Grant(w.frame, w.epoch, i, w.r_claim, members, rescue,
                  self._mac(w.frame, w.epoch, i, w.r_claim, members, rescue))
        self.granted[i] = g
        self.log.append((i, "ok"))
        return Verdict(True, "ok", g)
