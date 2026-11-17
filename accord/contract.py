"""The frozen C_q10 contract manifest (paper Sec. 3).

One manifest is the single source for the producer, the checker and the C++ kernels
(contract/gen_contract.py turns it into hls/include/accord_contract.h), so grant authority
and recomputation are generated from the same data but live in separate IPs.

The paper fixes the arithmetic (q10 words, round-to-nearest-even), the pool, the tie order,
the request rule, replay ownership and the Commit rule. It does not give the numerical
content of the learned tables; those are inputs here (``Contract.from_dict``), and
``Contract.random`` makes a self-consistent contract for tests and C simulation only.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from dataclasses import dataclass

import numpy as np

from .arith import ceil_div
from .config import ANCHOR, Anchor

_ARRAYS = ("bias", "tie_rank", "Wq", "Wk", "Wp", "gate", "kappa", "beta", "Bmat", "Wg",
           "lut", "dest_group", "omega", "omega_bar")
_INTS = ("ncls", "sigma", "sq", "sk", "sp", "s_msg", "s_out", "out_range", "theta_exit",
         "slack", "L_rho", "t_max", "cost_plane", "cost_checker", "cost_replay", "cost_commit")


@dataclass
class Contract:
    a: Anchor
    ncls: int
    sigma: int                 # score rounding shift; 0 means scores are the raw accumulators
    bias: np.ndarray           # (N, N) accumulator-domain bias b_ij of Eq. (1)
    tie_rank: np.ndarray       # (N,) tie-order key of every source token (score, source, coordinate)
    Wq: np.ndarray             # (D, DS) integer trunk weights
    Wk: np.ndarray             # (D, DS)
    Wp: np.ndarray             # (D, DC)
    sq: int
    sk: int
    sp: int                    # RNE shifts of the three trunk projections
    gate: np.ndarray           # (N, N) gate g_ij of Eq. (3)
    kappa: np.ndarray          # (N, N) shift exponent, alpha_ij = 2**kappa_ij
    beta: np.ndarray           # (N, N) basis index beta_ij
    Bmat: np.ndarray           # (NBASIS, DM, DC) message bases
    s_msg: int                 # RNE shift of Q_msg
    Wg: np.ndarray             # (ncls, DM) graph head W_G
    s_out: int                 # RNE shift of Q_out
    out_range: int             # RangeOK: |dz_G| <= out_range
    theta_exit: int            # exit test threshold on the winner-rival margin
    lut: np.ndarray            # (ncls, ncls, NG) degree LUT, entries in {0, 1, 2}
    dest_group: np.ndarray     # (N,) destination class code (gamma, pi, tau folded into one id)
    slack: int = -1            # plane transactions allowed per destination (-1: unlimited)
    L_rho: int = 1             # Lipschitz constant of the activation (ReLU)
    omega: np.ndarray | None = None      # (N,) bound of one omitted relation message
    omega_bar: np.ndarray | None = None  # (N,) cap on a committed message
    t_max: int = ANCHOR.T_MAX  # deadline (cycles)
    cost_plane: int = 1        # functional cycle model, not a measurement
    cost_checker: int = 4
    cost_replay: int = 2
    cost_commit: int = 8

    # ------------------------------------------------------------------ helpers
    def cand(self, i: int) -> np.ndarray:
        """Candidate pool C_i: every other token."""
        return np.array([j for j in range(self.a.N) if j != i], dtype=np.int64)

    def tie_of(self, i: int) -> np.ndarray:
        return self.tie_rank[self.cand(i)]

    def derive_bounds(self) -> "Contract":
        """Compute omega and omega_bar from the message path (compiler-side bound).

        |p| <= 2**(PAY_BITS-1); one relation message is bounded by
        ceil(g * 2**kappa * ||B_beta||_{inf->inf} * |p|max / 2**s_msg), and a committed message
        by RMAX of them, capped at the shadow word length.
        """
        a = self.a
        pay_max = 1 << (a.PAY_BITS - 1)
        norm = np.abs(self.Bmat).sum(axis=2).max(axis=1)            # (NBASIS,)
        omega = np.zeros(a.N, dtype=np.int64)
        for i in range(a.N):
            best = 0
            for j in self.cand(i):
                mag = abs(int(self.gate[i, j])) * (1 << int(self.kappa[i, j])) \
                    * int(norm[self.beta[i, j]]) * pay_max
                best = max(best, ceil_div(mag, 1 << self.s_msg))
            omega[i] = best
        cap = (1 << (a.SHADOW_BITS - 1)) - 1
        self.omega = omega
        self.omega_bar = np.minimum(omega * a.RMAX, cap).astype(np.int64)
        return self

    # ------------------------------------------------------------- serialization
    def to_dict(self) -> dict:
        d = {"anchor": dataclasses.asdict(self.a)}
        for name in _INTS:
            d[name] = int(getattr(self, name))
        for name in _ARRAYS:
            v = getattr(self, name)
            d[name] = None if v is None else np.asarray(v).astype(np.int64).tolist()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Contract":
        kw = {name: int(d[name]) for name in _INTS}
        for name in _ARRAYS:
            kw[name] = None if d[name] is None else np.asarray(d[name], dtype=np.int64)
        c = cls(a=Anchor(**d["anchor"]), **kw)
        if c.omega is None or c.omega_bar is None:
            c.derive_bounds()
        return c

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    @classmethod
    def from_json(cls, s: str) -> "Contract":
        return cls.from_dict(json.loads(s))

    def digest(self) -> str:
        """Identity of the frozen manifest (first 16 hex digits of SHA-256)."""
        return hashlib.sha256(self.to_json().encode()).hexdigest()[:16]

    # ------------------------------------------------------------ test contracts
    @classmethod
    def random(cls, seed: int = 0, *, a: Anchor = ANCHOR, ncls: int = 10, sigma: int = 0,
               slack: int = -1, ngroups: int = 3, theta_exit: int = 40, s_msg: int = 8,
               s_out: int = 6, out_range: int = 1 << 15) -> "Contract":
        """A self-consistent contract with random tables. For tests and C simulation only;
        it is not a trained model and says nothing about accuracy."""
        rng = np.random.default_rng(seed)
        N = a.N
        c = cls(
            a=a, ncls=ncls, sigma=sigma,
            bias=rng.integers(-2000, 2001, (N, N)),
            tie_rank=np.arange(N),
            Wq=rng.integers(-3, 4, (a.D, a.DS)), Wk=rng.integers(-3, 4, (a.D, a.DS)),
            Wp=rng.integers(-2, 3, (a.D, a.DC)), sq=3, sk=3, sp=5,
            gate=rng.integers(0, 1 << (a.GATE_BITS - 1), (N, N)),
            kappa=rng.integers(0, 4, (N, N)),
            beta=rng.integers(0, a.NBASIS, (N, N)),
            Bmat=rng.integers(-(1 << (a.BASIS_BITS - 1)), 1 << (a.BASIS_BITS - 1),
                              (a.NBASIS, a.DM, a.DC)),
            s_msg=s_msg,
            Wg=rng.integers(-8, 8, (ncls, a.DM)), s_out=s_out, out_range=out_range,
            theta_exit=theta_exit,
            lut=rng.choice([0, 1, 2], size=(ncls, ncls, ngroups), p=[0.3, 0.3, 0.4]).astype(np.int64),
            dest_group=rng.integers(0, ngroups, N),
            slack=slack,
        )
        return c.derive_bounds()
