"""Stable Base Engine: a Brevitas CNN with role-dependent q3-q6 precision whose last feature map is
the lattice H (16 tokens x 128). It is a complete classifier on its own (paper Sec. 3).

Quantizers are Brevitas' defaults with the bit widths of ``SBESpec``: learned per-tensor step sizes and
weight clipping initialised from statistics (the "clipping and step-size QAT" of Sec. 7 [3, 9]).

Not executed in the environment this file was written in (no torch / Brevitas there); see
docs/VERIFICATION.md. The layer layout is an implementation choice sized to the paper's 0.84M parameters.
"""
from __future__ import annotations

import torch.nn as nn
import brevitas.nn as qnn

from .relation import round_ste
from .spec import SBESpec


class SBEFeatures(nn.Module):
    """Image -> lattice. ``forward`` returns the integer lattice (B, N_tokens, D) and the float feature
    map used by the classifier."""

    def __init__(self, spec: SBESpec = SBESpec()):
        super().__init__()
        self.spec = spec
        self.input_q = qnn.QuantIdentity(bit_width=8, return_quant_tensor=False)
        layers, ch = [], spec.in_ch
        for st in spec.stages[:-1]:
            layers += [qnn.QuantConv2d(ch, st.out_ch, 3, stride=st.stride, padding=1, bias=False,
                                       weight_bit_width=st.w_bits),
                       nn.BatchNorm2d(st.out_ch), qnn.QuantReLU(bit_width=st.a_bits)]
            ch = st.out_ch
        last = spec.stages[-1]
        layers += [qnn.QuantConv2d(ch, last.out_ch, 3, stride=last.stride, padding=1, bias=False,
                                   weight_bit_width=last.w_bits), nn.BatchNorm2d(last.out_ch)]
        self.body = nn.Sequential(*layers)
        # signed lattice quantizer; a QuantTensor so that the integer lattice can be read back
        self.lattice_q = qnn.QuantIdentity(bit_width=last.a_bits, return_quant_tensor=True)

    def forward(self, x):
        h = self.lattice_q(self.body(self.input_q(x)))               # QuantTensor (B, D, 4, 4)
        h_int = round_ste(h.value / h.scale)                           # integers in [-2^(b-1), 2^(b-1) - 1]
        tokens = h_int.flatten(2).transpose(1, 2)                      # (B, 16, D), row-major token order
        return tokens, h.value


class SBEHead(nn.Module):
    """Lattice feature map -> base logits: global average pooling, a q8 activation, a quantized linear."""

    def __init__(self, spec: SBESpec = SBESpec()):
        super().__init__()
        self.pool = nn.AdaptiveAvgPool2d(1)
        self.pool_q = qnn.QuantIdentity(bit_width=8, return_quant_tensor=False)
        self.fc = qnn.QuantLinear(spec.stages[-1].out_ch, spec.num_classes, bias=False,
                                  weight_bit_width=spec.head_w_bits)

    def forward(self, feat):
        return self.fc(self.pool_q(self.pool(feat).flatten(1)))


class SBE(nn.Module):
    def __init__(self, spec: SBESpec = SBESpec()):
        super().__init__()
        self.spec, self.features, self.head = spec, SBEFeatures(spec), SBEHead(spec)

    def forward(self, x):
        """Returns (H, z): the integer-valued lattice (B, N, D) and the float logits (B, classes)."""
        tokens, feat = self.features(x)
        return tokens, self.head(feat)
