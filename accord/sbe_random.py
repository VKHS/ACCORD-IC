"""Random tables for the base engine, for tests: the layout of ``accord.model.spec.SBESpec`` with random weights, and
activation maps that a few random images have calibrated the way batch normalisation does, so that every activation level
and every rounding occurs. Nothing in them is learned."""
from __future__ import annotations

import numpy as np

from .model.spec import SBESpec
from .sbe import GROUP, ConvTable, SBETables, convolve, fit_requant, pixels_to_input, requantise


def random_images(n: int, seed: int, side: int = 32) -> np.ndarray:
    """Smooth random images with some noise: (n, side, side, 3) uint8."""
    rng = np.random.default_rng([seed, 77])
    yy, xx = np.meshgrid(np.arange(side), np.arange(side), indexing="ij")
    out = np.zeros((n, side, side, 3))
    for k in range(4):
        fx, fy, ph, am = rng.uniform(-2.5, 2.5, (n, 1, 1, 3)), rng.uniform(-2.5, 2.5, (n, 1, 1, 3)), rng.uniform(0, 6.3, (n, 1, 1, 3)), rng.uniform(10, 45, (n, 1, 1, 3))
        out += am * np.sin(2 * np.pi * (fx * xx[None, :, :, None] + fy * yy[None, :, :, None]) / side + ph)
    out += rng.normal(0, 12, out.shape) + rng.uniform(60, 190, (n, 1, 1, 3))
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def random_tables(seed: int = 0, classes: int = 10, spec: SBESpec | None = None, images: int = 6) -> SBETables:
    spec = spec or SBESpec(num_classes=classes)
    rng = np.random.default_rng([seed, classes, 1])
    xs = [pixels_to_input(im) for im in random_images(images, seed)]
    stages, cin = [], spec.in_ch
    for st in spec.stages:
        lim = (1 << (st.w_bits - 1)) - 1
        w = np.clip(np.rint(rng.normal(0, lim / 2, (st.out_ch, cin, 3, 3))), -lim, lim).astype(np.int64)
        if st.sparse:                                                   # the largest of four stays
            g = w.reshape(st.out_ch, cin // GROUP, GROUP, 3, 3)
            g = np.where(g == 0, rng.choice([-1, 1], g.shape), g)
            keep = np.argmax(np.abs(g) + rng.random(g.shape) * 0.5, axis=2)
            m = np.zeros_like(g)
            np.put_along_axis(m, keep[:, :, None], np.take_along_axis(g, keep[:, :, None], axis=2), axis=2)
            w = m.reshape(w.shape)
        acc = np.stack([convolve(x, w, st.stride) for x in xs])         # (images, out, h, w)
        mu, sd = acc.mean(axis=(0, 2, 3)), acc.std(axis=(0, 2, 3)) + 1.0
        if st.relu:
            lo, hi = 0, (1 << st.a_bits) - 1
            scale = hi / (rng.uniform(1.6, 2.6, st.out_ch) * sd)        # most of the positive half fits the range
            offset = -mu * scale + rng.uniform(-0.05, 0.35, st.out_ch) * hi
        else:
            lo, hi = -(1 << (st.a_bits - 1)), (1 << (st.a_bits - 1)) - 1
            scale = hi / (rng.uniform(2.2, 3.4, st.out_ch) * sd)
            offset = -mu * scale + rng.uniform(-0.1, 0.1, st.out_ch) * hi
        x_max = max(int(np.abs(x).max()) for x in xs) if not stages else max(abs(stages[-1].lo), stages[-1].hi)
        x_max = 128 if not stages else x_max
        reach = np.abs(w).reshape(st.out_ch, -1).sum(axis=1) * x_max
        mult, bias, shift = fit_requant(scale, offset, reach, lo, hi)
        t = ConvTable(w, mult, bias, shift, lo, hi, st.stride, st.w_bits, st.sparse)
        stages.append(t)
        xs = [requantise(a, mult[:, None, None], bias[:, None, None], shift, lo, hi) for a in acc]
        cin = st.out_ch
    n = xs[0].shape[1] * xs[0].shape[2]
    sums = np.stack([x.reshape(cin, -1).sum(axis=1) for x in xs])
    ps = 127 / max(1.0, 1.2 * np.abs(sums).max())
    pm, pb, sh = fit_requant(np.array([ps]), np.array([0.0]), np.array([128 * n]), -128, 127)
    lim = (1 << (spec.head_w_bits - 1)) - 1
    head = rng.integers(-lim, lim + 1, (classes, cin)).astype(np.int64)
    zs = 14
    zm = int(rng.integers(3000, 9000))
    return SBETables(stages, (int(pm[0]), int(pb[0]), sh), head, zm, 1 << (zs - 1), zs, spec.head_w_bits, note=f"random, seed {seed}")
