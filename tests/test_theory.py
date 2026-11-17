"""Closed forms of Sec. 5 against the numbers the paper states (Lemmas 2-3, Prop. 1, Cor. 1)."""
import math

import numpy as np
import pytest

from accord import theory
from accord.config import ANCHOR

A = ANCHOR


def test_anchor_constants():
    assert (A.BR, A.BP, A.DB, A.DS, A.XBAR, A.NCAND) == (10, 6, 4, 16, 512, 15)
    assert (A.N, A.D, A.DC, A.DM, A.RMAX, A.NBASIS) == (16, 128, 24, 24, 2, 2)
    assert A.T_MAX == 80_000


def test_lemma2_term_budget():
    t = theory.term_budget(A)
    assert round(100 * t["q6q6"], 1) == 94.4
    assert round(100 * t["cross"], 1) == 5.5
    assert round(100 * t["rr"], 2) == 0.08
    assert math.isclose(sum(t.values()), 1.0, rel_tol=1e-12)


def test_lemma2_gamma_contraction():
    assert [theory.e_t(t, A) for t in range(5)] == [15, 7, 3, 1, 0]
    assert [round(100 * theory.gamma_ratio(t, A), 2) for t in range(4)] == [2.93, 1.37, 0.59, 0.2]
    assert [2 * theory.gamma(t, A) for t in range(5)] == [491520, 229376, 98304, 32768, 0]
    for t in range(A.DB):
        # Gamma_{t+1} = (Gamma_t - 2 d_s xbar) / 2 < Gamma_t / 2: each plane more than halves the bound
        g, g1 = theory.gamma(t, A), theory.gamma(t + 1, A)
        assert 2 * g1 == g - 2 * A.DS * A.XBAR and 2 * g1 < g


def test_rounded_width_bound():
    assert theory.gamma_bar(2, A, 0) == theory.gamma(2, A)
    assert theory.gamma_bar(4, A, 5) == 1                    # one rounding unit remains at full depth


def test_corollary1_bands_and_floor():
    nu = [theory.nu(t, A) for t in range(1, A.DB + 1)]
    assert nu == [13, 15, 17, 19]
    assert A.BP ** 2 + sum(nu) == A.BR ** 2
    assert theory.phi_cert_bound(0, 0, 0, A) == pytest.approx(0.36)
    assert theory.floor_drop_per_bit(A) == pytest.approx(0.11)


def test_proposition1_coefficients():
    G0 = theory.gamma(0, A)
    f = 1 / (2 * G0)                                          # makes A = 2 f Gamma_0 equal to 1
    assert round(theory.prop1_expected(0, f, 0, A), 2) == 1.73
    assert round(theory.prop1_expected(0.01, 0, 0, A), 6) == 0.04          # 4 (eta + 4 f u)
    assert round(theory.phi_cert_bound(0, f, 0, A) - 0.36, 3) == 0.247
    assert theory.prop1_tail(0, 0.1, 0, 0, A) == pytest.approx(0.1)
    assert theory.prop1_tail(4, 0.1, f, 0, A) == pytest.approx(0.1)
    assert theory.prop1_tail(0, 0.0, f, 0, A) == pytest.approx(1.0)
    tails = [theory.prop1_tail(t, 0.0, f, 0, A) for t in range(5)]
    assert tails == sorted(tails, reverse=True)


# ---------------------------------------------------------- reported stop-depth histograms
OPT = (0.87, 0.10, 0.025, 0.005)         # Pr(T_stop = 0, 1, {2,3}, 4), optimized
REF = (0.84, 0.12, 0.03, 0.01)           # reference


def test_stop_depth_moments_match_reported_ranges():
    (e_lo, e_hi), _ = theory.stop_depth_moments(*OPT)
    assert (round(e_lo, 3), round(e_hi, 3)) == (0.170, 0.195)
    (e_lo, e_hi), _ = theory.stop_depth_moments(*REF)
    assert (round(e_lo, 3), round(e_hi, 3)) == (0.220, 0.250)


@pytest.mark.parametrize("hist,lo,hi", [(OPT, 38.4, 38.8), (REF, 39.1, 39.6)])
def test_bit_product_fraction_matches_reported_range(hist, lo, hi):
    p0, p1, p89, p10 = hist
    # the merged q8-q9 bin sits wholly at depth 2 or wholly at depth 3
    lo_v = theory.phi_from_tail([p1 + p89 + p10, p89 + p10, p10, p10], A)
    hi_v = theory.phi_from_tail([p1 + p89 + p10, p89 + p10, p89 + p10, p10], A)
    assert math.ceil(100 * lo_v * 10) / 10 == lo and math.ceil(100 * hi_v * 10) / 10 == hi


def test_p0_only_bound():
    assert math.ceil(1000 * theory.phi_p0_bound(0.13, A)) / 10 == 44.4
    assert math.ceil(1000 * theory.phi_p0_bound(0.16, A)) / 10 == 46.3
