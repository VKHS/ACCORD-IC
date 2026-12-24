"""Relation path in torch: the integer-faithful training forward (accord/model/functional.py) with
straight-through gradients.

The arithmetic is the one of ``relation_forward``, whose NumPy backend tests/test_model_functional.py compares with the integer
reference; tests/test_torch_model.py compares this backend with that one.
"""
from __future__ import annotations

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from .functional import export_qparams, init_latents, quant, relation_forward
from .spec import RelationSpec


def round_ste(x):
    """Round half to even in the forward pass (exactly), identity gradient."""
    return x + (torch.round(x) - x).detach()


class TorchOps:
    """The ``ops`` interface of accord/model/functional.py on torch tensors (float64 internally)."""
    differentiable = True

    def __init__(self, device):
        self.device = device

    def cast(self, x):
        if torch.is_tensor(x):
            return x.double()
        return torch.as_tensor(np.asarray(x), dtype=torch.float64, device=self.device)

    const = cast

    def round(self, x):
        return round_ste(x)

    def clamp(self, x, lo, hi):
        return torch.clamp(x, lo, hi)

    def relu(self, x):
        return torch.relu(x)

    def pow2(self, k):
        return torch.pow(2.0, k)

    def einsum(self, eq, *xs):
        return torch.einsum(eq, *xs)

    def topr_selection(self, key, scores, r, temperature):
        idx = key.detach().topk(r, dim=-1).indices
        hard = torch.zeros_like(scores).scatter_(-1, idx, 1.0)
        soft = torch.softmax(scores / temperature, dim=-1)
        return hard + (soft - soft.detach())          # exactly ``hard`` in the forward pass

    def basis_selection(self, logits):
        hard = F.one_hot(logits.argmax(-1), logits.shape[-1]).to(logits.dtype)
        soft = torch.softmax(logits, dim=-1)
        return hard + (soft - soft.detach())

    def detach(self, x):
        return x.detach()

    def step(self, x):
        return (x > 0).to(torch.float64)


class RelationHead(nn.Module):
    def __init__(self, spec: RelationSpec = RelationSpec(), ncls: int = 100, classes=None):
        super().__init__()
        from ..export.qparams import grid_classes
        self.spec, self.ncls = spec, ncls
        rng = np.random.default_rng(torch.initial_seed() % (1 << 32))
        self.units = dict(spec.units)
        self.latents = nn.ParameterDict(                                  # the tables, each in its unit
            {k: nn.Parameter(torch.as_tensor(v / self.units[k], dtype=torch.float32))
             for k, v in init_latents(rng, spec, ncls).items()})
        n = spec.anchor.N
        # [choice] tie order (score, source, coordinate) with source = token index, coordinate = raster position
        self._tie_source, self._tie_coord = np.arange(n), np.arange(n)
        self._tie = np.arange(n)                                       # the rank this order gives
        side = int(round(n ** 0.5))
        zero = np.zeros(n, dtype=np.int64)
        self._classes = (dict(classes) if classes is not None
                         else grid_classes(side) if side * side == n else dict(gamma=zero, pi=zero, tau=zero))
        bank = torch.zeros(n, spec.banks)
        bank[torch.arange(n), torch.arange(n) % spec.banks] = 1.0      # [choice] source j in bank j mod banks
        self.register_buffer("bank_onehot", bank)

    def tables(self) -> dict:
        """The latent tables in the units of the contract."""
        return {k: v * self.units[k] for k, v in self.latents.items()}

    def forward(self, H, degrees=None):
        """H: (B, N, D) lattice (integer-valued); degrees: neighbours per destination (B, N), None for the maximum everywhere.
        Returns the dict of ``relation_forward``; ``dz`` is the graph correction (B, ncls) in the units of the base logits."""
        noise = None
        if self.training and self.spec.protect_max > 0:
            # graph-aware quantization: protective masks are drawn per step and per source token
            noise = torch.rand(H.shape[0], self.spec.anchor.N, device=H.device, dtype=torch.float64)
        return relation_forward(TorchOps(H.device), self.tables(), H, self.spec, self._tie,
                                protect_noise=noise, degrees=degrees)

    def representation_errors(self):
        """(w - Q(w)) in step units for the quantized tables, for the representation penalty."""
        ops, a, s = TorchOps(self.bank_onehot.device), self.spec.anchor, self.spec
        out, tables = [], self.tables()
        for name, bits in (("Wq", s.trunk_bits), ("Wk", s.trunk_bits), ("Wp", s.trunk_bits),
                           ("Bmat", a.BASIS_BITS), ("Wg", s.wg_bits)):
            w = tables[name].double()
            out.append(w - quant(ops, w, bits).detach())
        return out

    @torch.no_grad()
    def qparams(self) -> dict:
        """Integer tables of the trained path (accord.export.qparams)."""
        W = {k: v.detach().cpu().double().numpy() for k, v in self.tables().items()}
        return export_qparams(W, self.spec, (self._tie_source, self._tie_coord), self._classes)
