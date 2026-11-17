"""Integer helpers shared by the reference model, the contract generator and the C++ kernels.

Everything here is exact integer arithmetic: the Python model and the C++ kernels
(hls/include/accord_arith.h) implement the same functions and are compared bit for bit.
"""
from __future__ import annotations

import numpy as np


def rne_shift(x, s: int):
    """Round-to-nearest-even of x / 2**s for integer x (s >= 0).

    The map is monotone non-decreasing, which is what lets an interval [L, U] be mapped
    through it endpoint by endpoint (the Hull of Eq. 5) without losing soundness.
    """
    x = np.asarray(x, dtype=np.int64)
    if s == 0:
        return x
    q = x >> s
    rem = x & ((1 << s) - 1)
    half = 1 << (s - 1)
    up = (rem > half) | ((rem == half) & ((q & 1) == 1))
    return q + up.astype(np.int64)


def rne_div(x, n: int):
    """Round-to-nearest-even of x / n for integer x and positive integer n."""
    x = np.asarray(x, dtype=np.int64)
    q = np.floor_divide(x, n)
    rem = x - q * n
    twice = 2 * rem
    up = (twice > n) | ((twice == n) & ((q & 1) == 1))
    return q + up.astype(np.int64)


def sat(x, bits: int):
    """Saturate to the signed range of the given width."""
    lo = -(1 << (bits - 1))
    hi = (1 << (bits - 1)) - 1
    return np.clip(np.asarray(x, dtype=np.int64), lo, hi)


def ceil_div(a: int, b: int) -> int:
    """Ceiling division for Python ints (b > 0)."""
    return -((-int(a)) // int(b))


def crc16(data: bytes, init: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, no reflection, no final xor).

    The paper does not name the CRC used by the replay stage; this one is an
    implementation choice (see docs/ASSUMPTIONS.md).
    """
    crc = init & 0xFFFF
    for byte in data:
        crc ^= (byte & 0xFF) << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def int8_bytes(row) -> bytes:
    """Two's-complement bytes of a vector of signed 8-bit values."""
    return bytes(int(v) & 0xFF for v in np.asarray(row).reshape(-1))
