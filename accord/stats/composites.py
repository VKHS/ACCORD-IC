"""Reported composites and reductions (paper Sec. 7, Table 5, Fig. 5).

    EDP99 = E_mean * T99                          (mean energy times p99 latency)
    U_sigma = mean(LUT/70.56k, FF/141.12k, DSP/360, BRAM/216)     (ZU3EG utilizations)
    AEDP = EDP99 * U_sigma,   AR = Top1 / U_sigma,   AR * AEDP = Top1 * EDP99.
"""
from __future__ import annotations

import math

ZU3EG = {"lut": 70_560, "ff": 141_120, "dsp": 360, "bram": 216}


def edp99(e_mean_mj: float, p99_ms: float) -> float:
    return e_mean_mj * p99_ms


def utilization_sigma(lut: float, ff: float, dsp: float, bram: float) -> float:
    """Mean of the four utilizations; lut and ff in units, dsp and bram in blocks."""
    return (lut / ZU3EG["lut"] + ff / ZU3EG["ff"] + dsp / ZU3EG["dsp"] + bram / ZU3EG["bram"]) / 4


def aedp(edp: float, u_sigma: float) -> float:
    return edp * u_sigma


def ar(top1: float, u_sigma: float) -> float:
    return top1 / u_sigma


def reduction_pct(new: float, old: float) -> float:
    """Percentage change of ``new`` relative to ``old`` (negative = reduction)."""
    return 100.0 * (new / old - 1.0)


def log_share(part_ratio: float, total_ratio: float) -> float:
    """Share of a log-ratio carried by one factor: ln(part) / ln(total)."""
    return math.log(part_ratio) / math.log(total_ratio)
