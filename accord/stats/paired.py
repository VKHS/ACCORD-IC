"""Paired decision rules (paper Sec. 7, Proposition 2).

For n paired images with discordances n01 (only the first system is right) and n10 (only the
second is right) and n+- = n01 + n10:

    Delta_hat = (n01 - n10) / n,        s = sqrt((n+-/n - Delta_hat**2) / n),

and the level-alpha TOST with predeclared margin delta declares equivalence iff
|Delta_hat| <= delta - z_{1-alpha} s. Equivalence can therefore be declared only if
s < delta / z_{1-alpha}, and under a true difference of zero it is declared with probability
2 Phi((delta - z_{1-alpha} s) / s) - 1.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import stats as sps


def paired_counts(correct_a, correct_b) -> tuple[int, int, int]:
    """(n01, n10, n) from two boolean correctness vectors over the same images."""
    a = np.asarray(correct_a, dtype=bool)
    b = np.asarray(correct_b, dtype=bool)
    if a.shape != b.shape:
        raise ValueError("correctness vectors must be paired")
    return int((a & ~b).sum()), int((~a & b).sum()), int(a.size)


def paired_difference(n01: int, n10: int, n: int) -> tuple[float, float]:
    """(Delta_hat, s) as fractions (multiply by 100 for percentage points)."""
    d = (n01 - n10) / n
    var = ((n01 + n10) / n - d * d) / n
    return d, math.sqrt(max(var, 0.0))


def normal_ci(d: float, s: float, level: float = 0.95) -> tuple[float, float]:
    z = float(sps.norm.ppf(0.5 + level / 2))
    return d - z * s, d + z * s


def mcnemar_exact_log10p(n01: int, n10: int) -> float:
    """log10 of the exact (two-sided, binomial) McNemar p-value; capped at 0.

    Works in log space so that the p < 1e-80 values of Table 5 are representable."""
    m = n01 + n10
    if m == 0:
        return 0.0
    k = min(n01, n10)
    logp = sps.binom.logcdf(k, m, 0.5) / math.log(10) + math.log10(2)
    return min(0.0, float(logp))


@dataclass(frozen=True)
class PairedResult:
    n: int
    n01: int
    n10: int
    delta: float            # Delta_hat
    s: float                # standard error
    ci95: tuple[float, float]
    ci90: tuple[float, float]
    log10_p_mcnemar: float
    margin: float
    threshold: float        # delta_margin - z_{1-alpha} s
    equivalent: bool
    z_tost: float           # margin / s: the statistic of both one-sided tests at Delta_hat = 0
    p_tost_at_zero: float   # 1 - Phi(margin / s)
    s_max: float            # margin / z_{1-alpha}: equivalence is only possible below this
    power_at_zero: float    # 2 Phi(threshold / s) - 1 (0 when the threshold is negative)


def tost(n01: int, n10: int, n: int, margin: float = 0.0025, alpha: float = 0.05) -> PairedResult:
    d, s = paired_difference(n01, n10, n)
    z = float(sps.norm.ppf(1 - alpha))
    thr = margin - z * s
    power = max(0.0, 2 * float(sps.norm.cdf(thr / s)) - 1) if s > 0 and thr > 0 else 0.0
    return PairedResult(
        n=n, n01=n01, n10=n10, delta=d, s=s,
        ci95=normal_ci(d, s, 0.95), ci90=normal_ci(d, s, 0.90),
        log10_p_mcnemar=mcnemar_exact_log10p(n01, n10), margin=margin, threshold=thr,
        equivalent=bool(abs(d) <= thr), z_tost=margin / s if s > 0 else math.inf,
        p_tost_at_zero=float(sps.norm.sf(margin / s)) if s > 0 else 0.0,
        s_max=margin / z, power_at_zero=power)
