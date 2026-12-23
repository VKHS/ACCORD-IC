"""Word lengths of the relation path, derived from the contract (accord/widths.py).

* every derived bound holds for the reference arithmetic on extreme and random inputs, and the bounds that an
  input can reach are reached to within one bit, so the widths are not padded;
* the kernel header carries exactly the derived widths and the role formats the paper names;
* a contract whose tables leave their role format is refused by the header generator.

The C simulation side (every narrowed signal checked while the kernels run, and the same run with ap_int
storage and datapaths) is in tests/test_hls_csim.py.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from accord.arith import rne_div, rne_shift, sat
from accord.checker import interval_bounds
from accord.config import ANCHOR
from accord.demo import hls_stress_contract, hls_test_contract
from accord.widths import role_formats, signal_widths, signed_bits

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "contract" / "gen_contract.py"
CONTRACTS = {"test": hls_test_contract, "stress": hls_stress_contract}


def aligned(W, lo, hi):
    """Rows x in {lo, hi}^n that maximise and minimise x @ W for every column of W."""
    up = np.where(W > 0, hi, lo).T
    down = np.where(W > 0, lo, hi).T
    return np.concatenate([up, down])


def observed(c, rng, rounds=40):
    """Largest magnitude every signal takes on extreme and random inputs, computed with the reference arithmetic."""
    a = c.a
    seen = {}

    def see(name, x):
        seen[name] = max(seen.get(name, 0), int(np.abs(np.asarray(x, dtype=np.int64)).max()))

    lat = (-(1 << (a.H_BITS - 1)), (1 << (a.H_BITS - 1)) - 1)
    word = (-a.XBAR, a.XBAR - 1)
    pay = (-(1 << (a.PAY_BITS - 1)), (1 << (a.PAY_BITS - 1)) - 1)
    cap = a.SHADOW_BITS
    # trunk accumulators
    for W in (c.Wq, c.Wk, c.Wp):
        see("TRUNK_ACC", aligned(W, *lat) @ W)
        see("TRUNK_ACC", rng.integers(lat[0], lat[1] + 1, (rounds, a.D)) @ W)
    # scores and interval corners: all words at the ends of the format, then random words at every disclosure depth
    full = (1 << a.DB) - 1
    for r in range(rounds):
        if r < 4:
            q = np.full((a.N, a.DS), word[r % 2])
            k = np.full((a.N, a.DS), word[(r // 2) % 2])
        else:
            q = rng.integers(word[0], word[1] + 1, (a.N, a.DS))
            k = rng.integers(word[0], word[1] + 1, (a.N, a.DS))
        acc = q @ k.T + c.bias
        see("SCORE_ACC", acc)
        see("SCORE", rne_shift(acc, c.sigma))
        for i in range(0, a.N, 5):
            cand = c.cand(i)
            for qmask in (0, full):
                L, U = interval_bounds(q[i], k[cand], c.bias[i, cand], qmask, [qmask] * len(cand), a.DB, c.sigma)
                see("SCORE", L)
                see("SCORE", U)
    # messages: payload rows at the ends of the format aligned with every basis row, then random rows
    rows = [aligned(c.Bmat[b].T, *pay) for b in range(a.NBASIS)] + [rng.integers(pay[0], pay[1] + 1, (rounds, a.DC))]
    P = np.concatenate(rows)
    mult = np.asarray(c.gate) * (1 << np.asarray(c.kappa))
    worst = np.zeros((a.N, a.DM), dtype=np.int64)
    for b in range(a.NBASIS):
        v = P @ c.Bmat[b].T                                     # (rows, DM)
        see("MSG_ACC", v)
        for i in range(a.N):
            for j in c.cand(i):
                if int(c.beta[i, j]) != b:
                    continue
                scaled = v * int(mult[i, j])
                see("MSG_SCALED", scaled)
                msg = rne_shift(scaled, c.s_msg)
                see("MSG", msg)
                assert int(np.abs(msg).max()) <= int(c.omega[i])          # the contract's own bound of one message
                worst[i] = np.maximum(worst[i], np.abs(msg).max(axis=0))
    dest = a.RMAX * worst                                        # R_max members with the worst message each
    see("DEST_SUM", dest)
    M = sat(dest, cap)
    for sign in (1, -1):
        pool = (sign * M).sum(axis=0)
        see("POOL_SUM", pool)
        pooled = rne_div(pool, a.N)
        see("POOLED", pooled)
        act = np.maximum(pooled, 0)
        see("HEAD_ACC", c.Wg @ act)
        see("DZ", rne_shift(c.Wg @ act, c.s_out))
    full_act = np.full(a.DM, int(np.abs(M).max()))               # every pooled coordinate at the largest shadow value
    see("HEAD_ACC", aligned(c.Wg.T, 0, int(full_act[0])) @ c.Wg.T)
    return seen


@pytest.mark.parametrize("kind", sorted(CONTRACTS))
def test_every_signal_stays_inside_its_derived_bound(kind):
    c = CONTRACTS[kind]()
    widths = signal_widths(c)
    seen = observed(c, np.random.default_rng(5))
    assert set(seen) == set(widths)
    for name, w in widths.items():
        assert seen[name] <= w["bound"], (name, seen[name], w["bound"])
        assert w["bits"] == signed_bits(w["bound"]) and -(1 << (w["bits"] - 1)) <= -w["bound"]
    # bounds an input can reach are reached to within one bit: the widths carry no padding there
    for name in ("TRUNK_ACC", "SCORE_ACC", "SCORE", "MSG_ACC", "MSG_SCALED", "MSG"):
        assert signed_bits(seen[name]) >= widths[name]["bits"] - 1, (name, seen[name], widths[name])
    assert signed_bits(seen["TRUNK_ACC"]) == widths["TRUNK_ACC"]["bits"]
    assert signed_bits(seen["SCORE_ACC"]) == widths["SCORE_ACC"]["bits"]


def test_signed_bits():
    assert [signed_bits(b) for b in (0, 1, 127, 128, 511, 512)] == [1, 2, 8, 9, 10, 11]
    for bound in (1, 5, 127, 128, 4196272):
        bits = signed_bits(bound)
        assert -(1 << (bits - 1)) <= -bound and bound <= (1 << (bits - 1)) - 1 and bound > (1 << (bits - 2)) - 1


def test_role_formats_are_the_papers():
    c = hls_test_contract()
    assert c.a == ANCHOR
    assert role_formats(c) == {"score word (q, k)": 10, "proposal code": 6, "residual planes": 4, "payload": 8,
                               "gate": 5, "shift exponent": 4, "shadow state": 24, "frame ID": 12}
    w = signal_widths(c)
    assert w["SCORE_ACC"]["bound"] == c.a.DS * 512 * 512 + int(np.abs(c.bias).max())     # d_s products of two q10 words
    assert w["DEST_SUM"]["bound"] == c.a.RMAX * int(c.omega.max())


@pytest.mark.parametrize("kind", sorted(CONTRACTS))
def test_the_kernel_header_carries_the_derived_widths(kind, tmp_path):
    c = CONTRACTS[kind]()
    out = tmp_path / "accord_contract.h"
    r = subprocess.run([sys.executable, str(GEN), f"--{kind}-contract", "--out", str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    consts = {m.group(1): int(m.group(2)) for m in re.finditer(r"constexpr int (\w+) = (-?\d+);", out.read_text())}
    for name, w in signal_widths(c).items():
        assert consts[f"W_{name}"] == w["bits"]
    a = c.a
    assert (consts["BR"], consts["BP"], consts["DB"], consts["PAY_BITS"], consts["GATE_BITS"], consts["SHIFT_BITS"],
            consts["SHADOW_BITS"], consts["H_BITS"], consts["BASIS_BITS"], consts["ID_BITS"]) == \
           (a.BR, a.BP, a.DB, a.PAY_BITS, a.GATE_BITS, a.SHIFT_BITS, a.SHADOW_BITS, a.H_BITS, a.BASIS_BITS, a.ID_BITS)


@pytest.mark.parametrize("field,value,word", [("gate", 1 << (ANCHOR.GATE_BITS - 1), "gate"), ("gate", -1, "gate"),
                                              ("kappa", 1 << ANCHOR.SHIFT_BITS, "kappa"),
                                              ("Bmat", 1 << (ANCHOR.BASIS_BITS - 1), "Bmat")])
def test_a_table_outside_its_role_format_is_refused(field, value, word, tmp_path):
    d = hls_test_contract().to_dict()
    cell = d[field]
    while isinstance(cell[0], list):
        cell = cell[0]
    cell[0] = value
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(d))
    r = subprocess.run([sys.executable, str(GEN), "--manifest", str(p), "--out", str(tmp_path / "x.h")], capture_output=True, text=True)
    assert r.returncode != 0 and word in r.stderr


@pytest.mark.parametrize("anchor_field,value", [("H_BITS", 6), ("PAY_BITS", 6)])
def test_a_format_the_streams_cannot_carry_is_refused(anchor_field, value, tmp_path):
    d = hls_test_contract().to_dict()
    d["anchor"][anchor_field] = value
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(d))
    r = subprocess.run([sys.executable, str(GEN), "--manifest", str(p), "--out", str(tmp_path / "x.h")], capture_output=True, text=True)
    assert r.returncode != 0 and "bytes" in r.stderr
