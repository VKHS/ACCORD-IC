"""A trained Brevitas base engine -> the integer tables of the hardware (``accord.sbe.SBETables``).

A stage of the model computes, for the integer sum ``a`` of a channel,

    clamp(round((a s_w s_x g + t) / s_a), lo, hi),    g = gamma / sqrt(var + eps),   t = beta - mean g,

with the steps s_w of the weights, s_x of its input and s_a of its output. That is one multiplication, one addition and one
rounding, and ``accord.sbe.fit_requant`` finds integers (M, B, S) that give the same result for every sum the weights can
reach, or refuses. A channel whose g is negative gets its weights negated, so that M is positive.

    python -m accord.export.sbe_tables --ckpt RUN/last.pt --out engine.npz
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .. import sbe


def _float(x) -> float:
    return float(x.detach().double().reshape(-1)[0])


def _act_step(module) -> float:
    for read in (lambda: module.act_quant.scale(), lambda: module.quant_act_scale()):          # the accessor moved between releases
        try:
            return _float(read())
        except Exception:                                                                      # noqa: BLE001
            continue
    raise RuntimeError(f"no scale found on {type(module).__name__}")


def tables(net, note: str = "") -> sbe.SBETables:
    """The integer tables of ``accord.model.sbe.SBE`` in evaluation mode."""
    import torch
    import torch.nn as nn
    from brevitas.nn import QuantConv2d, QuantReLU

    was_training = net.training
    net.eval()
    spec, body = net.spec, list(net.features.body)
    s_in, x_max, stages = 1.0 / 128, 128, []
    with torch.no_grad():
        for i, st in enumerate(spec.stages):
            conv = body.pop(0)
            bn = body.pop(0)
            assert isinstance(conv, QuantConv2d) and isinstance(bn, nn.BatchNorm2d)
            q = conv.quant_weight()
            s_w = _float(q.scale)
            w = np.rint((q.value.double() / s_w).cpu().numpy()).astype(np.int64)
            g = (bn.weight.double() / torch.sqrt(bn.running_var.double() + bn.eps)).cpu().numpy()
            t = bn.bias.double().cpu().numpy() - bn.running_mean.double().cpu().numpy() * g
            w = w * np.where(g < 0, -1, 1)[:, None, None, None]
            if st.relu:
                act = body.pop(0)
                assert isinstance(act, QuantReLU)
                s_out, lo, hi = _act_step(act), 0, (1 << st.a_bits) - 1
            else:
                s_out, lo, hi = _act_step(net.features.lattice_q), -(1 << (st.a_bits - 1)), (1 << (st.a_bits - 1)) - 1
            reach = np.abs(w).reshape(len(w), -1).sum(axis=1) * x_max
            mult, bias, shift = sbe.fit_requant(np.maximum(np.abs(g), 1e-12) * s_w * s_in / s_out, t / s_out, reach, lo, hi)
            stages.append(sbe.ConvTable(w, mult, bias, shift, lo, hi, st.stride, st.w_bits, st.sparse))
            s_in, x_max = s_out, max(-lo, hi)
        assert not body
        s_pool = _act_step(net.head.pool_q)
        n_tokens = spec.tokens()[0]
        pm, pb, ps = sbe.fit_requant(np.array([s_in / (n_tokens * s_pool)]), np.zeros(1), np.array([128 * n_tokens]), -128, 127)
        q = net.head.fc.quant_weight()
        s_fc = _float(q.scale)
        head = np.rint((q.value.double() / s_fc).cpu().numpy()).astype(np.int64)
        # base logits are integers in units of 2**-8 (RelationSpec.z_frac_bits)
        hm, hb, hs = sbe.logit_scale(s_fc * s_pool * 256.0)
    net.train(was_training)
    t = sbe.SBETables(stages, (int(pm[0]), int(pb[0]), int(ps)), head, hm, hb, hs, spec.head_w_bits, 32, note)
    sbe.check(t, n_tokens, spec.stages[-1].out_ch)
    return t


def compare(net, t: sbe.SBETables, images: np.ndarray, unit: float = 256.0) -> dict:
    """The model, in double precision, and the tables on the same uint8 images: lattice entries and logits that differ. The lattice
    is equal by construction; a logit can differ by one unit of 2**-8, because its scale is rounded to 17 bits."""
    import torch

    from ..train.data import to_input
    twin = net.double().eval()
    with torch.no_grad():
        H, z = twin(to_input(images).double())
        z = torch.round(z * unit).long().numpy()
        H = H.round().long().numpy()
    got = [sbe.forward(t, im) for im in images]
    out = dict(images=len(images), lattice_entries=int(H.size), lattice_differs=int(sum((a != b).sum() for (a, _), b in zip(got, H))),
               logits=int(z.size), logits_differ=int(sum((a != b).sum() for (_, a), b in zip(got, z))),
               largest_logit_difference=int(max(np.abs(a - b).max() for (_, a), b in zip(got, z))))
    net.float()
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--out", type=Path, required=True, help="tables of the base engine (.npz)")
    ap.add_argument("--note", default="")
    a = ap.parse_args(argv)
    import torch

    from ..model.spec import RelationSpec, SBESpec
    from ..train.loop import build_net
    ck = torch.load(a.ckpt, map_location="cpu", weights_only=False)
    net = build_net(ck, SBESpec(), RelationSpec()).sbe
    t = tables(net, a.note)
    t.to_npz(a.out)
    side = np.random.default_rng(1).integers(0, 256, (4, 32, 32, 3), dtype=np.uint8)
    print(json.dumps(dict(parameters=t.dense_parameters(), bits_per_parameter=round(t.bits_per_parameter(), 4), **compare(net, t, side))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
