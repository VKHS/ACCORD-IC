"""Constructed examples used by the figures and the documentation.

The paper's Fig. 2(b, c) shows a "constructed" destination: seed-drawn q10 operands, exact
bounds of Eqs. (4)-(6), bias 0, unrounded, that is open after q6 and closed after one uniformly
disclosed plane, while Eq. (8) needs three. The paper does not publish that seed, so this module
searches for the lowest seed of its own generator with the same properties. The numbers it
returns are this repository's example, not the paper's.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from . import certify, policy, theory
from .config import ANCHOR, Anchor
from .contract import Contract


def constructed_example(R: int = 2, a: Anchor = ANCHOR, t_cert_target: int = 3, sigma_op: float = 160.0,
                        max_seed: int = 200_000) -> dict:
    """Lowest seed whose synthetic destination is open after q6, closed (Eq. 6) after one uniformly
    disclosed plane with Lemma 3(i) holding there, and whose Eq. (8) depth equals ``t_cert_target``.

    Returns seed, R, s (reference scores), order (candidates by reference score), delta, wsum
    (w_+ + w_- per uniform depth), LU (per-depth (L, U)), open_by0 (max U of the rest minus min L of
    the members after q6) and margin1 (min L of the members minus max U of the rest after +1).
    """
    tie = np.arange(a.NCAND)
    bias = np.zeros(a.NCAND, dtype=np.int64)
    for seed in range(max_seed):
        rng = np.random.default_rng(seed)
        q = np.clip(np.rint(rng.normal(0, sigma_op, a.DS)), -a.XBAR, a.XBAR - 1).astype(np.int64)
        K = np.clip(np.rint(rng.normal(0, sigma_op, (a.NCAND, a.DS))), -a.XBAR, a.XBAR - 1).astype(np.int64)
        s = certify.scores(q, K, bias)
        order = list(certify.reference_order(s, tie))
        P, rest = order[:R], order[R:]
        delta = int(s[order[R - 1]] - s[order[R]])
        if theory.t_cert_eq8(delta, a) != t_cert_target:
            continue
        LU, wsum, closed = [], [], []
        for t in range(a.DB + 1):
            L, U = certify.bounds(q, K, bias, t, np.full(a.NCAND, t), a.DB)
            LU.append((L, U))
            w = U - L
            wsum.append(int(w[P].max() + w[rest].max()))
            closed.append(certify.closes(L, U, tie, P)[0])
        if closed[0] or not closed[1] or not wsum[1] < delta:
            continue
        return dict(seed=seed, R=R, s=s, order=order, delta=delta, wsum=wsum, LU=LU,
                    open_by0=int(LU[0][1][rest].max() - LU[0][0][P].min()),
                    margin1=int(LU[1][0][P].min() - LU[1][1][rest].max()))
    raise RuntimeError("no constructed example found")


def reach(shares) -> dict:
    """Pr(T_stop >= t), t = 1..4, from the shares (percent) of the q6 / q7 / q8-q9 / q10 stop bins.

    Only the q8-q9 bin is merged, so t = 3 is known as the interval [q10 share, q8-q9 + q10]."""
    _, q7, q89, q10 = (x / 100 for x in shares)
    return dict(ge1=round(q7 + q89 + q10, 4), ge2=round(q89 + q10, 4),
                ge3=(round(q10, 4), round(q89 + q10, 4)), ge4=round(q10, 4))


TIE_GROUP = (1, 2, 3, 4)   # tokens whose scores tie exactly in the C-simulation tie frames


def _tie_bias(c: Contract) -> Contract:
    """Make the bias of the tokens in ``TIE_GROUP`` towards every destination equal."""
    bias = c.bias.copy()
    for i in range(c.a.N):
        grp = [j for j in TIE_GROUP if j != i]
        bias[i, grp] = bias[i, grp[0]]
    c.bias = bias
    return c


def hls_test_contract(seed: int = 2027) -> Contract:
    """The contract of the C simulation: random tables, not a trained model.

    Shifts and the output range are chosen so that every outcome of the frame protocol occurs in a
    few hundred random frames (commits, RangeOK failures, rescues, refusals under finite slack).
    The bias of tokens ``TIE_GROUP`` towards every destination is made equal, so that frames whose
    keys of those tokens coincide produce exact score ties at full disclosure.
    """
    c = Contract.random(seed, sigma=4, theta_exit=1_000_000, s_msg=8, s_out=8, out_range=20)
    return _tie_bias(c)


# A second, deliberately different design point: other dimensions (N = 12, d_s = 12, five residual
# planes, 7 classes, 4 destination groups), no score rounding (sigma = 0) and unscaled messages
# (s_msg = 0), so that the 24-bit shadow saturation, the omega cap and the unrounded score path are
# exercised. It shows that no kernel hard-codes the anchor dimensions.
STRESS_ANCHOR = Anchor(N=12, D=64, DC=16, DS=12, DM=16, BR=10, BP=5, SHADOW_BITS=20, H_BITS=8)


def hls_stress_contract(seed: int = 4049) -> Contract:
    c = Contract.random(seed, a=STRESS_ANCHOR, ncls=7, sigma=0, classes=(4, 1, 3), theta_exit=500_000,
                        s_msg=0, s_out=14, out_range=100)
    # a tie order that is not the token order: three source keys, the coordinate decides within each
    rng = np.random.default_rng(seed + 1)
    c.tie_source = rng.permutation(c.a.N) % 3
    c.tie_coord = rng.permutation(c.a.N)
    return _tie_bias(c)


def hls_load_contract(seed: int = 2027) -> Contract:
    """The paper's design point under the paper's load: its dimensions with the 100 classes of CIFAR-100, random tables again,
    but a request rule that asks for 17 % of the destinations of an admitted frame at degree 1 and for 5 % at degree 2 (Fig. 3:
    about 3.5 of 16 per frame), and position biases that keep the scores apart, so that most destinations close with their q6
    prefixes. The load of the paper, not its model: it serves to count cycles and cells where the paper reports its own."""
    c = Contract.random(seed, ncls=100, sigma=4, theta_exit=1_000_000, s_msg=8, s_out=8, out_range=1 << 15, request_shares=(0.78, 0.17, 0.05))
    c.sq = c.sk = 2
    c.bias = np.random.default_rng(seed + 1).integers(-1_200_000, 1_200_001, (c.a.N, c.a.N))
    return c


CONTRACTS = {"test": hls_test_contract, "stress": hls_stress_contract, "load": hls_load_contract}

# The breadth of the paper: its 48 builds are four tasks at these twelve points of N tokens and lattice width D (Sec. 2, Fig. 5).
POINTS = tuple((n, d) for n in (16, 32, 64, 96) for d in (64, 128, 256))
# How far the random position biases spread at a point. More candidates leave smaller gaps between their scores, so that fewer sets close
# on their q6 codes; these spreads bring the share near the one the paper reports for the point (Fig. 5 (d), CIFAR-100).
_SPREAD = {16: 1_200_000, 32: 3_400_000, 64: 4_500_000, 96: 5_000_000}


def hls_point_contract(n: int, d: int, seed: int = 2027) -> Contract:
    """``hls_load_contract`` at another point of the paper's breadth: n tokens, lattice width d, everything else as at the anchor.
    Random tables again: it serves to simulate and to count, and stands for none of the paper's networks."""
    c = Contract.random(seed, a=Anchor(N=n, D=d), ncls=100, sigma=4, theta_exit=1_000_000, s_msg=8, s_out=8, out_range=1 << 15,
                        request_shares=(0.78, 0.17, 0.05))
    c.sq = c.sk = 3 if d > 128 else 2                       # score words of about the same size from a wider lattice
    spread = _SPREAD[n] if (n, d) != (16, 256) else 2_000_000
    c.bias = np.random.default_rng(seed + 1).integers(-spread, spread + 1, (n, n))
    return c


class Network:
    """A network as the hardware takes it, from a folder: ``contract.json`` (accord.export.cli) and ``engine.npz``
    (accord.export.sbe_tables); for the simulations also the Verilog of its two IPs (hls/bambu/build.py), in ``rtl/`` or where
    ``rtl`` says, and, if there are any, ``images.npz`` with images, labels and the logits of the base engine."""

    def __init__(self, where, rtl=None):
        from .sbe import SBETables
        self.where = Path(where)
        self.contract = Contract.from_json((self.where / "contract.json").read_text(encoding="utf-8"))
        self.tables = SBETables.from_npz(self.where / "engine.npz")
        self.images = self.labels = self.logits = None
        if (self.where / "images.npz").is_file():
            with np.load(self.where / "images.npz") as z:
                self.images = z["images"]                                # uint8 (n, 32, 32, 3)
                self.labels, self.logits = z["labels"].astype(np.int64), z["logits"].astype(np.int64)
        self.rtl = Path(rtl) if rtl is not None else self.where / "rtl"

    def board(self, **kw):
        """The complete accelerator without a clock."""
        from .virtual import VirtualBoard
        return VirtualBoard(self.contract, self.tables, **kw)

    def _by_margin(self) -> tuple[list, list]:
        margin = np.array([policy.winner_rival(z)[2] for z in self.logits])
        order = [int(k) for k in np.argsort(margin, kind="stable")]
        return [k for k in order if margin[k] < self.contract.theta_exit], [k for k in order if margin[k] >= self.contract.theta_exit]

    def hard(self, n: int) -> list[int]:
        """The first n test images the base engine is not sure of, the least certain first: they do not exit."""
        return self._by_margin()[0][:n]

    def asking(self, n: int) -> list[int]:
        """The first n of these for which the request rule asks for relations at all."""
        return [k for k in self._by_margin()[0] if policy.requests(self.contract, self.logits[k]).any()][:n]

    def easy(self, n: int) -> list[int]:
        """The first n test images that exit through the base engine, the least certain first."""
        return self._by_margin()[1][:n]


class Digits(Network):
    """The demonstration network of this repository (models/digits): the paper's architecture with ten classes, trained on
    handwritten digits among pieces of other digits, with 297 test images and the Verilog of its two IPs. It shows the whole way
    from an image to the visible logits on real input; it is not a network of the paper, whose data are CIFAR images."""

    where = Path(__file__).resolve().parents[1] / "models" / "digits"

    def __init__(self):
        super().__init__(self.where)
