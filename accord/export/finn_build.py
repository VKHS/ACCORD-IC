"""FINN dataflow build of the SBE partitions for the Ultra96-V2 (paper Fig. 3, FINN: SBE, q3-q6, 200 MHz).

Takes the QONNX graphs of ``accord.export.to_qonnx`` through FINN's builder: streamlining, conversion to
hardware layers, folding and stitched-IP / bitfile generation. The folding (parallelism per layer) is
supplied as a FINN folding-config JSON or by a target frame rate; the paper does not give the SBE's folding,
so neither is chosen here.

Requires a FINN installation (finn, qonnx) with Vivado; the builder's API (``DataflowBuildConfig`` and the
enumerations used below) follows the FINN releases this was written against and may need adjusting for the
installed version. Not run in the environment this file was written in; see docs/VERIFICATION.md.

    python -m accord.export.finn_build --model build/qonnx/sbe_features.onnx --out build/finn_features \
        [--folding folding.json | --target-fps 2000] [--steps estimates|stitched|bitfile]
"""
from __future__ import annotations

import argparse
import sys

CLOCK_NS = 5.0              # [paper] 200 MHz
BOARD = "Ultra96"           # FINN's name for the Ultra96 boards, part xczu3eg-sbva484-1-e [paper: Ultra96-V2]


def build(model_path, out_dir, *, folding=None, target_fps=None, steps: str = "estimates") -> None:
    import finn.builder.build_dataflow as build_dataflow
    import finn.builder.build_dataflow_config as cfg

    out_types = {
        "estimates": [cfg.DataflowOutputType.ESTIMATE_REPORTS],
        "stitched": [cfg.DataflowOutputType.ESTIMATE_REPORTS, cfg.DataflowOutputType.STITCHED_IP,
                     cfg.DataflowOutputType.RTLSIM_PERFORMANCE],
        "bitfile": [cfg.DataflowOutputType.ESTIMATE_REPORTS, cfg.DataflowOutputType.STITCHED_IP,
                    cfg.DataflowOutputType.BITFILE, cfg.DataflowOutputType.PYNQ_DRIVER,
                    cfg.DataflowOutputType.DEPLOYMENT_PACKAGE],
    }[steps]
    kw = dict(output_dir=str(out_dir), synth_clk_period_ns=CLOCK_NS, board=BOARD,
              shell_flow_type=cfg.ShellFlowType.VIVADO_ZYNQ, generate_outputs=out_types)
    if folding is not None:
        kw["folding_config_file"] = str(folding)
    elif target_fps is not None:
        kw["target_fps"] = int(target_fps)
    else:
        raise ValueError("give --folding or --target-fps: the paper does not specify the SBE folding")
    build_dataflow.build_dataflow_cfg(str(model_path), cfg.DataflowBuildConfig(**kw))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--folding", default=None)
    ap.add_argument("--target-fps", type=int, default=None)
    ap.add_argument("--steps", default="estimates", choices=["estimates", "stitched", "bitfile"])
    a = ap.parse_args(argv)
    build(a.model, a.out, folding=a.folding, target_fps=a.target_fps, steps=a.steps)
    return 0


if __name__ == "__main__":
    sys.exit(main())
