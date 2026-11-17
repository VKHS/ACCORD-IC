"""ACCORD-IC network: SBE + relation path, with the base logits z_B in integer units (2**-z_frac_bits)."""
from __future__ import annotations

import torch.nn as nn

from .relation import RelationHead, round_ste
from .sbe import SBE
from .spec import RelationSpec, SBESpec


class AccordNet(nn.Module):
    def __init__(self, sbe_spec: SBESpec = SBESpec(), rel_spec: RelationSpec = RelationSpec()):
        super().__init__()
        self.sbe = SBE(sbe_spec)
        self.rel = RelationHead(rel_spec, sbe_spec.num_classes)
        self.unit = float(1 << rel_spec.z_frac_bits)

    def forward(self, x):
        """Returns a dict: ``zB`` (integer base logits), ``z = zB + dz`` (every destination served at the
        maximum degree: the no-exit, all-granted case), the lattice ``H`` and every intermediate of the
        relation path."""
        H, z_float = self.sbe(x)
        zB = round_ste(z_float * self.unit)
        out = self.rel(H)
        return dict(zB=zB, z=zB + out["dz"].to(zB.dtype), H=H, **out)
