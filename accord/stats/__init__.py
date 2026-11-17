"""Statistics of paper Sec. 7: paired tests, equivalence (Proposition 2), zero-event bounds,
burst-stratified bootstrap and the reported composites."""
from .paired import (PairedResult, mcnemar_exact_log10p, normal_ci, paired_counts,
                     paired_difference, tost)
from .bounds import clopper_pearson_zero_event_ucb, ucb_rule_of_n
from .bootstrap import burst_stratified_bootstrap
from .composites import (aedp, ar, edp99, log_share, reduction_pct, utilization_sigma)

__all__ = [
    "PairedResult", "mcnemar_exact_log10p", "normal_ci", "paired_counts", "paired_difference",
    "tost", "clopper_pearson_zero_event_ucb", "ucb_rule_of_n", "burst_stratified_bootstrap",
    "aedp", "ar", "edp99", "log_share", "reduction_pct", "utilization_sigma",
]
