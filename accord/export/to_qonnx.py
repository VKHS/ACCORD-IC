"""Brevitas -> QONNX export of the SBE (paper Fig. 3: Brevitas QAT -> QONNX -> FINN: SBE).

Two graphs are written, split at the lattice:

    sbe_features.onnx   image (1, 3, 32, 32)         -> lattice feature map (1, D, 4, 4)
    sbe_head.onnx       lattice feature map (1,D,4,4) -> base logits (1, classes)

The lattice leaves the first graph twice: as the integers the relation sidecar reads (value / step) and
as the feature map the head classifies. The step of the lattice quantizer is written next to the graphs.

Requires torch, Brevitas and its QONNX export (``brevitas.export.export_qonnx``; its argument names have
changed between Brevitas releases, adjust the two calls if yours differs). Not run in the environment this
file was written in; see docs/VERIFICATION.md.

    python -m accord.export.to_qonnx --ckpt runs/seed0/last.pt --out build/qonnx
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def export(ckpt_path, out_dir) -> dict:
    import torch
    import torch.nn as nn
    from brevitas.export import export_qonnx

    from ..model.network import AccordNet

    ck = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    net = AccordNet(ck["sbe_spec"], ck["rel_spec"])
    net.load_state_dict(ck["model"])
    net.eval()
    spec = ck["sbe_spec"]

    class Features(nn.Module):
        def __init__(self, f):
            super().__init__()
            self.f = f

        def forward(self, x):
            return self.f.lattice_q(self.f.body(self.f.input_q(x))).value

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    side = 32
    for st in spec.stages:
        side //= st.stride
    export_qonnx(Features(net.sbe.features), torch.randn(1, spec.in_ch, 32, 32),
                 export_path=str(out / "sbe_features.onnx"))
    export_qonnx(net.sbe.head, torch.randn(1, spec.stages[-1].out_ch, side, side),
                 export_path=str(out / "sbe_head.onnx"))
    info = dict(lattice_side=side, tokens=side * side, width=spec.stages[-1].out_ch, classes=spec.num_classes,
                seed=int(ck["seed"]), checkpoint_epoch=int(ck["epoch"]))
    try:
        info["lattice_step"] = float(net.sbe.features.lattice_q.quant_act_scale())
    except Exception:       # older / newer Brevitas without this accessor: read it from the graph instead
        info["lattice_step"] = None
    (out / "sbe_export.json").write_text(json.dumps(info, indent=1))
    return info


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    print(json.dumps(export(a.ckpt, a.out)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
