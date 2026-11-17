"""Analysis of board records: rail energy, latency tails, retirement and counter validation
(paper Sec. 7, "Measurement"). These functions consume recorded data; nothing here produces a
measurement by itself."""
from .reduce import reduce_run
from .rails import (counter_validation, energy_per_frame, initiation_interval_kfps,
                    latency_percentiles, retirement_report)

__all__ = ["reduce_run", "counter_validation", "energy_per_frame", "initiation_interval_kfps",
           "latency_percentiles", "retirement_report"]
