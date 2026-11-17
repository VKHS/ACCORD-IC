import numpy as np
import pytest

from accord.arith import ceil_div, crc16, int8_bytes, rne_div, rne_shift, sat


def _rne_ref(x: int, s: int) -> int:
    """Round-half-even of x / 2**s with Python's exact rounding."""
    from fractions import Fraction
    return round(Fraction(x, 1 << s))          # Fraction.__round__ is half-even


@pytest.mark.parametrize("s", [0, 1, 2, 3, 4, 7, 12])
def test_rne_shift_matches_exact_rounding(s):
    rng = np.random.default_rng(s)
    x = np.concatenate([rng.integers(-(1 << 40), 1 << 40, 4000),
                        np.arange(-300, 300), np.arange(-300, 300) * (1 << s) + (1 << s) // 2])
    got = rne_shift(x, s)
    assert [int(g) for g in got] == [_rne_ref(int(v), s) for v in x]


@pytest.mark.parametrize("n", [1, 2, 3, 7, 16, 100])
def test_rne_div_matches_exact_rounding(n):
    from fractions import Fraction
    rng = np.random.default_rng(n)
    x = np.concatenate([rng.integers(-(1 << 30), 1 << 30, 3000), np.arange(-200, 200)])
    got = rne_div(x, n)
    assert [int(g) for g in got] == [round(Fraction(int(v), n)) for v in x]


def test_rne_shift_is_monotone():
    x = np.arange(-5000, 5000)
    for s in (1, 3, 6):
        y = rne_shift(x, s)
        assert np.all(np.diff(y) >= 0)


def test_rne_div_by_power_of_two_equals_shift():
    x = np.random.default_rng(0).integers(-(1 << 20), 1 << 20, 5000)
    assert np.array_equal(rne_div(x, 16), rne_shift(x, 4))


def test_sat():
    assert list(sat([-1000, -128, -127, 0, 127, 128, 1000], 8)) == [-128, -128, -127, 0, 127, 127, 127]


def test_ceil_div():
    assert [ceil_div(a, b) for a, b in [(7, 2), (-7, 2), (8, 2), (0, 5), (1, 5)]] == [4, -3, 4, 0, 1]


def test_crc16_ccitt_false_check_value():
    assert crc16(b"123456789") == 0x29B1
    assert crc16(b"") == 0xFFFF


def test_int8_bytes_twos_complement():
    assert int8_bytes([-1, 0, 127, -128]) == bytes([0xFF, 0x00, 0x7F, 0x80])
