"""Omission-bounded 2 -> 1 rescue (paper Sec. 6, Eqs. 12-13).

When a requested Top-2 stays open but Top-1 closes, the proposer may commit degree 1 for that
destination, provided the frozen contract's omission predicate closes: the base winner a must
survive every logit perturbation that the omitted relation messages can cause,

    M_{a,b} > Omega_{a,b}   for every b != a.                                   (13)

    Omega_{a,b} = ||W_{G,a} - W_{G,b}||_1 * L_rho * N^-1 * sum_i omega_i
                  + Omega^arith_{a,b}                                           (12)

is evaluated in exact integer arithmetic with ceilings. Omega^arith is made explicit: one RNE
step on the pooled vector (+1 in the pooled bound) and one RNE step per logit of the pair
(+2 on the gap, since each rounding moves a logit by at most one unit between the two frames).
M_{a,b} is the instantiation the paper names, z_{B,a} - z_{B,b} - Omega^all_{a,b}, where
Omega^all uses the contract's cap omega_bar on every committed message.

Output saturation is not part of the composition: RangeOK (Eq. 2) refuses any frame whose
correction leaves the contract's output range, so no committed frame saturates a logit.
"""
from __future__ import annotations

import numpy as np

from .arith import ceil_div
from .contract import Contract
from .policy import winner_rival


def omega_bound(c: Contract, a: int, sum_omega: int) -> np.ndarray:
    """Omega_{a,b} for every class b (entry a is unused), for a total omitted-message bound
    ``sum_omega`` = sum_i omega_i."""
    l1 = np.abs(c.Wg[a][None, :] - c.Wg).sum(axis=1)                 # ||W_Ga - W_Gb||_{inf->inf}
    pooled = ceil_div(sum_omega, c.a.N) + 1                           # N^-1 sum, one RNE step
    num = l1 * int(c.L_rho) * pooled
    return -((-num) // (1 << c.s_out)) + 2                            # ceil, then two RNE steps


def rescue_predicate(c: Contract, zB, sum_omega_rescued: int) -> bool:
    """Eq. (13) for the frame whose base logits are zB and whose rescued destinations omit
    messages of total bound ``sum_omega_rescued``."""
    zB = np.asarray(zB, dtype=np.int64)
    a, _, _ = winner_rival(zB)
    all_bound = omega_bound(c, a, int(c.omega_bar.sum()))
    M = (zB[a] - zB) - all_bound
    need = omega_bound(c, a, int(sum_omega_rescued))
    mask = np.ones(len(zB), dtype=bool)
    mask[a] = False
    return bool(np.all(M[mask] > need[mask]))


class RescueBudget:
    """Running omission budget of one frame; the checker keeps its own instance."""

    def __init__(self, c: Contract, zB):
        self.c = c
        self.zB = np.asarray(zB, dtype=np.int64)
        self.total = 0

    def would_admit(self, dest: int) -> bool:
        return rescue_predicate(self.c, self.zB, self.total + int(self.c.omega[dest]))

    def admit(self, dest: int) -> bool:
        if not self.would_admit(dest):
            return False
        self.total += int(self.c.omega[dest])
        return True
