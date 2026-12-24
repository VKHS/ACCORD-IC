"""Model and training specification.

Values marked [paper] are stated in the paper (Sec. 3 and Sec. 7); values marked [choice] are
implementation choices for details the paper leaves open (docs/ASSUMPTIONS.md lists them).
"""
from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass

from ..config import ANCHOR, Anchor


@dataclass(frozen=True)
class Stage:
    """One 3x3 convolution of the SBE with its role-dependent precision (q3-q6). A sparse stage keeps one weight of four
    neighbouring input channels."""
    out_ch: int
    stride: int
    w_bits: int
    a_bits: int
    relu: bool = True
    sparse: bool = True


@dataclass(frozen=True)
class SBESpec:
    """Stable Base Engine: a complete FINN/Brevitas classifier whose last feature map is the 4 x 4 x 128
    lattice H (16 tokens of width 128, paper Sec. 3). [paper] 0.84M dense-equivalent parameters at 1.44 storage-equivalent
    bits, role-dependent q3-q6 arithmetic; [choice] the layer layout below and the way it comes to these two figures: one
    weight of four neighbouring input channels is kept and stored with its position in two bits."""
    in_ch: int = 3
    num_classes: int = 100
    stages: tuple = (
        Stage(24, 1, 6, 6, sparse=False),  # stem: dense, at the highest precision of the range
        Stage(48, 2, 5, 5),        # 32 -> 16
        Stage(96, 1, 4, 4),
        Stage(120, 2, 4, 4),       # 16 -> 8
        Stage(160, 1, 3, 3),
        Stage(192, 2, 3, 3),       # 8 -> 4: 16 tokens
        Stage(128, 1, 4, 8, relu=False),   # lattice: signed, a_bits = H_BITS
    )
    head_w_bits: int = 6
    anchor: Anchor = ANCHOR

    def conv_params(self) -> list[int]:
        ins = [self.in_ch] + [s.out_ch for s in self.stages[:-1]]
        return [i * s.out_ch * 9 for i, s in zip(ins, self.stages)]

    def head_params(self) -> int:
        return self.stages[-1].out_ch * self.num_classes

    def param_count(self) -> int:
        """Dense-equivalent parameters (convolutions and classifier; batch-norm excluded)."""
        return sum(self.conv_params()) + self.head_params()

    def stored_bits(self) -> int:
        """Bits the weights take: a kept weight and its position, or a dense weight."""
        return sum(c // 4 * (s.w_bits + 2) if s.sparse else c * s.w_bits for c, s in zip(self.conv_params(), self.stages)) \
            + self.head_params() * self.head_w_bits

    def bits_per_param(self) -> float:
        """Storage-equivalent bits per dense-equivalent parameter (paper: 1.44)."""
        return self.stored_bits() / self.param_count()

    def tokens(self) -> tuple[int, int]:
        """(tokens, width) of the lattice for a 32 x 32 input."""
        side = 32
        for s in self.stages:
            side //= s.stride
        return side * side, self.stages[-1].out_ch


def sbe_spec_to_json(spec: SBESpec) -> str:
    """Serialize a layer layout (e.g. the output of sensitivity-aware bit allocation)."""
    return json.dumps(dataclasses.asdict(spec), indent=1, sort_keys=True)


def sbe_spec_from_json(text: str) -> SBESpec:
    d = json.loads(text)
    d["stages"] = tuple(Stage(**s) for s in d["stages"])
    d["anchor"] = Anchor(**d["anchor"])
    return SBESpec(**d)


@dataclass(frozen=True)
class RelationSpec:
    """Relation path: integer trunk, learned pair tables, message bases and the graph head."""
    anchor: Anchor = ANCHOR
    trunk_bits: int = 4            # [choice] signed width of W_q, W_k, W_p entries
    wg_bits: int = 6               # [choice] signed width of W_G entries
    s_msg: int = 4                 # [choice] Q_msg shift (sized so that the graph path is not negligible at init)
    s_out: int = 2                 # [choice] Q_out shift
    sigma: int = 0                 # [choice] score rounding shift (0: scores are raw accumulators)
    sq: int = 3                    # [choice] trunk RNE shifts
    sk: int = 3
    sp: int = 5
    topr: int = 2                  # [paper] R_max
    kappa_max: int = 3             # [choice] largest learned shift exponent (the q4 format allows 15)
    z_frac_bits: int = 8           # [choice] base logits are integers in units of 2**-8
    select_temperature: float = 32768.0   # [choice] softmax temperature of the straight-through selection
    banks: int = 4                 # [choice] payload banks of the bank/replay penalty
    mask_value: float = 1e9        # the diagonal of the score matrix is pushed this far down (not a candidate)
    theta_train: float = 1024.0    # [choice] exit threshold used by the mode / calibration penalties
    exit_temperature: float = 256.0   # [choice] softness of the exit decision in those penalties
    dz_lim: float = 4096.0         # [choice] envelope limit of the graph correction in training
    # Graph-aware quantization [paper Sec. 7, cited: degree-aware protective masking]. In a training step a
    # source token is protected with a probability that grows linearly with the number of destinations
    # selecting it, from protect_min (selected by none) to protect_max (selected by every other token); a
    # protected source sends its payload and its messages at full precision in that step. [choice] both ends.
    protect_min: float = 0.0
    protect_max: float = 0.2
    # [choice] What the optimizer holds is a table divided by its unit, so that an entry at the end of its range is about 0.25, the size
    # of an ordinary weight. The tables are integers of up to several thousand; the paper's steps of 1e-3 would not move them.
    units: tuple = (("Wq", 32.0), ("Wk", 32.0), ("Wp", 32.0), ("bias", 32768.0), ("gate", 64.0), ("kappa", 12.0), ("beta_logits", 1.0),
                    ("Bmat", 128.0), ("Wg", 128.0))


@dataclass(frozen=True)
class TrainSpec:
    """[paper] 360 epochs of AdamW, cosine decay, 18-epoch warm-up, batch 128, learning rate
    1e-3 -> 1e-5, weight decay 1e-4, five predeclared seeds, penalty weights below."""
    epochs: int = 360
    warmup_epochs: int = 18
    batch_size: int = 128
    lr_start: float = 1e-3
    lr_end: float = 1e-5
    weight_decay: float = 1e-4
    n_seeds: int = 5
    # The load the network is trained for is the one it is served with: [paper, Fig. 3] 17 % of the destinations of a frame that does
    # not exit get one neighbour and 5 % two. [choice] In training they are drawn at random, since the request rule is fitted afterwards.
    served_shares: tuple = (0.17, 0.05)
    penalty_weights: tuple = (
        ("certifiability", 0.4), ("mode", 0.2), ("envelope", 0.3),
        ("bank_replay", 0.1), ("representation", 0.1), ("calibration", 0.2),
    )

    def weights(self) -> dict:
        return dict(self.penalty_weights)


PAPER_TRAINING = TrainSpec()
