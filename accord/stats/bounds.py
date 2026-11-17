"""Zero-event upper bounds (paper Sec. 7, Table 6).

For n independent event-free units the one-sided Clopper-Pearson upper bound at level alpha is
UCB = 1 - alpha**(1/n), approximately -ln(alpha)/n. The paper uses alpha = 0.0125 per endpoint
(family-wise 0.05 over four endpoints), for which -ln(alpha) = 4.38.
"""
from __future__ import annotations

import math


def clopper_pearson_zero_event_ucb(n: float, alpha: float = 0.0125) -> float:
    if n <= 0:
        raise ValueError("n must be positive")
    return -math.expm1(math.log(alpha) / n)       # 1 - alpha**(1/n), accurate for large n


def ucb_rule_of_n(n: float, alpha: float = 0.0125) -> float:
    return -math.log(alpha) / n
