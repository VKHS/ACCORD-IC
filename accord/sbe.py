"""The Stable Base Engine in integers: image in, lattice H and base logits z_B out (paper Sec. 3, Fig. 1).

This is the reference of the engine in ``hw/sbe``. Everything is exact integer arithmetic on frozen tables:

* A convolution stage sums ``w * x`` over a 3 x 3 window (zero outside the image) and maps the sum of every output
  channel to its next activation with one multiplication, one addition and a shift,

      y = clamp((sum * M_c + B_c) >> S, lo, hi)

  which is what batch normalisation and a quantised activation come to. ``accord.export.sbe_tables`` derives
  ``(M_c, B_c, S)`` from a trained Brevitas model and checks that every reachable sum gives the activation of the model.
* The last stage gives the lattice: 16 tokens of 128 signed bytes. The head adds up the tokens, requantises the 128 sums
  to a byte, and multiplies them with the classifier. Its results, in units of 2**-8, are the base logits.

The weights have the role formats q3 to q6 of the paper. Of four neighbouring input channels one weight is kept, with its
position in two bits; the first stage and the classifier are dense. **[choice]** The layout has 0.84 million
dense-equivalent parameters and stores 1.44 bits for each, the two figures the paper gives; that the paper's engine
comes to them in this way is not stated there.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

import numpy as np

GROUP = 4                       # input channels of which one weight is kept
MULT_BITS, SUM_BITS = 26, 18    # M_c is unsigned, a sum is signed: one 27 x 18 multiplier
LOGIT_BITS = 17                 # the multiplier of the logits is narrower, because the sums of the classifier are wider
PIXEL_ZERO = 128                # a pixel p enters as p - 128: the top bit flipped


@dataclass
class ConvTable:
    """One stage: weights (out, in, 3, 3), the map from sums to activations, and the range of the activations."""
    weight: np.ndarray
    mult: np.ndarray            # (out,), 0 < M < 2**26
    bias: np.ndarray            # (out,)
    shift: int
    lo: int
    hi: int
    stride: int
    w_bits: int
    sparse: bool

    @property
    def shape(self) -> tuple[int, int]:
        return self.weight.shape[0], self.weight.shape[1]


@dataclass
class SBETables:
    stages: list[ConvTable]
    pool: tuple[int, int, int]                  # (M, B, S): sum of the tokens -> signed byte
    head: np.ndarray                            # (classes, D)
    head_mult: int
    head_bias: int
    head_shift: int
    head_bits: int = 6
    side: int = 32
    note: str = ""
    meta: dict = field(default_factory=dict)

    # ------------------------------------------------------------------ figures of the paper
    def dense_parameters(self) -> int:
        return sum(s.weight.size for s in self.stages) + self.head.size

    def stored_bits(self) -> int:
        """Bits of the weight memories: a kept weight with its position, or a dense weight."""
        n = sum(s.weight.size // GROUP * (s.w_bits + 2) if s.sparse else s.weight.size * s.w_bits for s in self.stages)
        return n + self.head.size * self.head_bits

    def bits_per_parameter(self) -> float:
        return self.stored_bits() / self.dense_parameters()

    # ------------------------------------------------------------------ files
    def to_npz(self, path) -> None:
        d = {"pool": np.array(self.pool, dtype=np.int64), "head": self.head.astype(np.int16), 
             "scalars": np.array([self.head_mult, self.head_shift, self.head_bits, self.side, len(self.stages), self.head_bias], dtype=np.int64),
             "note": np.array(self.note), "meta": np.array(json.dumps(self.meta))}
        for i, s in enumerate(self.stages):
            d[f"w{i}"], d[f"m{i}"], d[f"b{i}"] = s.weight.astype(np.int8), s.mult, s.bias
            d[f"p{i}"] = np.array([s.shift, s.lo, s.hi, s.stride, s.w_bits, int(s.sparse)], dtype=np.int64)
        np.savez_compressed(path, **d)

    @classmethod
    def from_npz(cls, path) -> "SBETables":
        with np.load(path) as z:
            hm, hs, hb, side, n, bias = (int(v) for v in z["scalars"])
            stages = []
            for i in range(n):
                sh, lo, hi, st, wb, sp = (int(v) for v in z[f"p{i}"])
                stages.append(ConvTable(z[f"w{i}"].astype(np.int64), z[f"m{i}"].astype(np.int64), z[f"b{i}"].astype(np.int64),
                                        sh, lo, hi, st, wb, bool(sp)))
            return cls(stages, tuple(int(v) for v in z["pool"]), z["head"].astype(np.int64), hm, bias, hs,
                       hb, side, str(z["note"]), json.loads(str(z["meta"])))


# ---------------------------------------------------------------------------------------- the integer model
def requantise(acc, mult, bias, shift: int, lo: int, hi: int):
    """``clamp((acc * M + B) >> S, lo, hi)`` with an arithmetic shift."""
    return np.clip((np.asarray(acc, dtype=np.int64) * mult + bias) >> shift, lo, hi)


def convolve(x: np.ndarray, weight: np.ndarray, stride: int) -> np.ndarray:
    """Sums of a 3 x 3 convolution with one ring of zeros; x is (in, side, side), the result (out, side/s, side/s)."""
    c, h, w = x.shape
    p = np.zeros((c, h + 2, w + 2), dtype=np.int64)
    p[:, 1:-1, 1:-1] = x
    win = np.lib.stride_tricks.sliding_window_view(p, (3, 3), axis=(1, 2))[:, ::stride, ::stride]       # (in, h', w', 3, 3)
    ho, wo = win.shape[1:3]
    flat = win.transpose(1, 2, 0, 3, 4).reshape(ho * wo, -1)
    # float64 is exact here: a sum stays far below 2**53
    acc = flat.astype(np.float64) @ weight.reshape(weight.shape[0], -1).T.astype(np.float64)
    return np.rint(acc).astype(np.int64).T.reshape(-1, ho, wo)


def stage_forward(s: ConvTable, x: np.ndarray) -> np.ndarray:
    acc = convolve(x, s.weight, s.stride)
    return requantise(acc, s.mult[:, None, None], s.bias[:, None, None], s.shift, s.lo, s.hi)


def head_forward(t: SBETables, H: np.ndarray) -> np.ndarray:
    m, b, sh = t.pool
    pooled = requantise(H.sum(axis=0), m, b, sh, -128, 127)
    return (t.head @ pooled * t.head_mult + t.head_bias) >> t.head_shift


def pixels_to_input(image: np.ndarray) -> np.ndarray:
    """A uint8 image (side, side, 3) as the engine sees it: signed bytes, channel first."""
    return np.asarray(image, dtype=np.int64).transpose(2, 0, 1) - PIXEL_ZERO


def forward(t: SBETables, image: np.ndarray, keep: list | None = None) -> tuple[np.ndarray, np.ndarray]:
    """(H, z_B) of a uint8 image. ``keep`` collects the activations of every stage."""
    x = pixels_to_input(image)
    for s in t.stages:
        x = stage_forward(s, x)
        if keep is not None:
            keep.append(x)
    H = x.reshape(x.shape[0], -1).T                     # token by token, row by row of the map
    return H, head_forward(t, H)


def image_packet(frame_id: int, epoch: int, image: np.ndarray) -> np.ndarray:
    """The words of an image packet: header, then the pixels row by row, red, green, blue, four bytes per word."""
    from .config import ANCHOR
    from .stream import head_word
    b = np.ascontiguousarray(np.asarray(image, dtype=np.uint8)).reshape(-1)
    return np.concatenate([[head_word(ANCHOR, frame_id, epoch)], b.view("<u4").astype(np.int64)]).astype(np.int64)


# ---------------------------------------------------------------------------------------- tables
def check(t: SBETables, n_tokens: int = 16, width: int = 128) -> None:
    """Refuse tables the engine cannot hold: formats, the one-of-four pattern, the range of the sums."""
    side, prev, x_max = t.side, 3, 128
    for i, s in enumerate(t.stages):
        out, inp = s.shape
        if inp != prev or s.weight.shape[2:] != (3, 3):
            raise ValueError(f"stage {i}: weights {s.weight.shape} do not follow {prev} channels")
        lim = 1 << (s.w_bits - 1)
        if s.weight.min() < -lim or s.weight.max() >= lim:
            raise ValueError(f"stage {i}: a weight is outside q{s.w_bits}")
        if s.sparse:
            if inp % GROUP:
                raise ValueError(f"stage {i}: {inp} input channels are not a multiple of {GROUP}")
            if ((s.weight.reshape(out, inp // GROUP, GROUP, 3, 3) != 0).sum(axis=2) > 1).any():
                raise ValueError(f"stage {i}: more than one weight in a group of {GROUP}")
        reach = int(np.abs(s.weight).reshape(out, -1).sum(axis=1).max()) * x_max
        if reach >= 1 << (SUM_BITS - 1):
            raise ValueError(f"stage {i}: sums reach {reach}, more than {SUM_BITS} bits hold")
        if (s.mult <= 0).any() or (s.mult >= 1 << MULT_BITS).any():
            raise ValueError(f"stage {i}: a multiplier is outside 1 .. 2**{MULT_BITS} - 1")
        if (np.abs(s.bias) >= 1 << 46).any():
            raise ValueError(f"stage {i}: a bias does not fit 47 bits")
        side //= s.stride
        prev, x_max = out, max(abs(s.lo), abs(s.hi))
    if side * side != n_tokens or prev != width or (t.stages[-1].lo, t.stages[-1].hi) != (-128, 127):
        raise ValueError(f"the last map has {side} x {side} positions and {prev} channels in [{t.stages[-1].lo}, {t.stages[-1].hi}]; "
                         f"the lattice has {n_tokens} tokens of {width} signed bytes")
    if t.head.shape[1] != width or np.abs(t.head).max() >= 1 << (t.head_bits - 1):
        raise ValueError("the classifier does not fit the lattice or its format")
    if not (0 < t.pool[0] < 1 << MULT_BITS and 0 < t.head_mult < 1 << LOGIT_BITS and max(abs(t.pool[1]), abs(t.head_bias)) < 1 << 46):
        raise ValueError("the scale of the pooled lattice or of the logits does not fit its multiplier")


def fit_requant(scale: np.ndarray, offset: np.ndarray, reach: np.ndarray, lo: int, hi: int) -> tuple[np.ndarray, np.ndarray, int]:
    """Integers (M, B, S) with ``clamp((a M + B) >> S) == clamp(round(a * scale + offset))`` for every integer |a| <= reach.

    S is as large as the 26 bits of M allow. For a given M every sum a sets a bound on B from below, that its activation is
    reached, and one from above, that the next one is not. If the bounds of all sums leave room, B is taken from the middle
    of it; if not, the neighbours of M are tried; if none fits, the channel cannot be represented and an error says so."""
    scale, offset = np.asarray(scale, dtype=np.float64), np.asarray(offset, dtype=np.float64)
    shift = int(min(40, np.floor(np.log2(((1 << MULT_BITS) - 1) / scale.max()))))
    mult, bias = np.zeros(len(scale), dtype=np.int64), np.zeros(len(scale), dtype=np.int64)
    for c in range(len(scale)):
        a = np.arange(-int(reach[c]), int(reach[c]) + 1, dtype=np.int64)
        want = np.clip(np.rint(a * scale[c] + offset[c]), lo, hi).astype(np.int64)
        near = max(1, int(np.rint(scale[c] * 2.0 ** shift)))
        for m in sorted({max(1, near + d) for d in range(-3, 4)}, key=lambda v: abs(v - near)):
            low = (want << shift) - a * m
            least = int(low[want > lo].max()) if (want > lo).any() else None
            most = int((low + (1 << shift) - 1)[want < hi].min()) if (want < hi).any() else None
            if least is None or most is None or least <= most:
                mult[c] = m
                bias[c] = (least + most) // 2 if None not in (least, most) else (most if least is None else least)
                break
        else:
            raise ValueError(f"channel {c}: no 26-bit multiplier gives the activations of a step of {scale[c]:.3g}")
    return mult, bias, shift


def logit_scale(scale: float) -> tuple[int, int, int]:
    """Integers (M, B, S) with M / 2**S as close to ``scale`` as 17 bits allow, and B for rounding to the nearest integer. The
    sums of the classifier are too many for an exact fit: a logit can differ by one from the rounded product."""
    shift = int(min(40, np.floor(np.log2(((1 << LOGIT_BITS) - 1) / scale))))
    return int(np.rint(scale * 2.0 ** shift)), 1 << (shift - 1), shift
