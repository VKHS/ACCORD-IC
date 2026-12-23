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

_ARRAYS = ("bias", "tie_source", "tie_coord", "Wq", "Wk", "Wp", "gate", "kappa", "beta", "Bmat", "Wg",
           "lut", "gamma", "pi", "tau", "omega", "omega_bar")
_INTS = ("ncls", "sigma", "sq", "sk", "sp", "s_msg", "s_out", "out_range", "theta_exit",
         "slack", "L_rho", "t_max", "cost_plane", "cost_checker", "cost_replay", "cost_commit")


@dataclass
class Contract:
    a: Anchor
    ncls: int
    sigma: int                 # score rounding shift; 0 means scores are the raw accumulators
    bias: np.ndarray           # (N, N) accumulator-domain bias b_ij of Eq. (1)
    tie_source: np.ndarray     # (N,) source key of every token: second key of the tie order (score, source, coordinate)
    tie_coord: np.ndarray      # (N,) coordinate key of every token: third key of the tie order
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
    lut: np.ndarray            # (ncls, ncls, NGAMMA, NPI, NTAU) request rule L(a, b*, gamma, pi, tau), entries in {0, 1, 2}
    gamma: np.ndarray          # (N,) candidate group gamma_i of every destination
    pi: np.ndarray             # (N,) packet class pi_i
    tau: np.ndarray            # (N,) service class tau_i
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

    @property
    def tie_rank(self) -> np.ndarray:
        """Rank 0..N-1 of every token in the contract's tie order: among equal scores the token with the
        smaller source key comes first, then the one with the smaller coordinate key. The pairs
        (source, coordinate) must be distinct, so the order is strict."""
        src = np.asarray(self.tie_source, dtype=np.int64)
        co = np.asarray(self.tie_coord, dtype=np.int64)
        key = (src.tobytes(), co.tobytes())
        if getattr(self, "_tie_key", None) != key:
            if len({(int(s), int(c)) for s, c in zip(src, co)}) != len(src):
                raise ValueError("tie order: the (source, coordinate) keys of two tokens coincide")
            order = np.lexsort((co, src))                      # by source, then coordinate
            rank = np.empty(len(src), dtype=np.int64)
            rank[order] = np.arange(len(src))
            self._tie_key, self._tie_rank = key, rank
        return self._tie_rank

    @tie_rank.setter
    def tie_rank(self, key) -> None:
        """Set the tie order from one strict key per token: the key becomes the source key and the token
        index the coordinate key."""
        self.tie_source = np.asarray(key, dtype=np.int64).copy()
        self.tie_coord = np.arange(len(self.tie_source), dtype=np.int64)

    def tie_of(self, i: int) -> np.ndarray:
        return self.tie_rank[self.cand(i)]

    def classes(self, i: int) -> tuple[int, int, int]:
        """(gamma_i, pi_i, tau_i): candidate group, packet class and service class of destination i."""
        return int(self.gamma[i]), int(self.pi[i]), int(self.tau[i])

    def class_shape(self) -> tuple[int, int, int]:
        return tuple(int(x) for x in np.asarray(self.lut).shape[2:])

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
               slack: int = -1, classes: tuple = (3, 2, 2), theta_exit: int = 40, s_msg: int = 8,
               s_out: int = 6, out_range: int = 1 << 15, request_shares: tuple = (0.3, 0.3, 0.4)) -> "Contract":
        """A self-consistent contract with random tables. For tests and C simulation only;
        it is not a trained model and says nothing about accuracy. ``classes`` gives the number of
        candidate groups, packet classes and service classes, ``request_shares`` the shares of the
        degrees 0, 1 and 2 in the request rule."""
        rng = np.random.default_rng(seed)
        N = a.N
        ng, npi, nt = classes
        c = cls(
            a=a, ncls=ncls, sigma=sigma,
            bias=rng.integers(-2000, 2001, (N, N)),
            tie_source=np.arange(N) // 4,          # four tokens share a source key: the coordinate decides among them
            tie_coord=np.arange(N),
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
            lut=rng.choice([0, 1, 2], size=(ncls, ncls, ng, npi, nt), p=list(request_shares)).astype(np.int64),
            gamma=rng.integers(0, ng, N), pi=rng.integers(0, npi, N), tau=rng.integers(0, nt, N),
            slack=slack,
        )
        return c.derive_bounds()
