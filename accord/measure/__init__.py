"""Analysis of board records: energy from externally measured supply rails, latency tails, retirement and counter validation
(paper Sec. 7, "Measurement"). These functions consume recorded data; nothing here produces a
measurement by itself."""
from .rails import (counter_validation, energy_per_frame, initiation_interval_kfps,
                    latency_percentiles, retirement_report)

__all__ = ["reduce_run", "counter_validation", "energy_per_frame", "initiation_interval_kfps",
           "latency_percentiles", "retirement_report"]


def __getattr__(name: str):                             # loaded when it is asked for, so that `python -m accord.measure.reduce` runs it once
    if name == "reduce_run":
        from .reduce import reduce_run
        return reduce_run
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
