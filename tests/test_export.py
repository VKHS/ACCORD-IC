"""qparams -> contract export and policy calibration (NumPy only)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from accord.config import ANCHOR
from accord.contract import Contract
from accord.evidence import trunk
from accord.export import calibrate
from accord.export.qparams import contract_from_qparams, grid_classes, grid_dest_groups, load_qparams, save_qparams, validate
from accord.pipeline import run_frame

ROOT = Path(__file__).resolve().parents[1]


def qp_of(c: Contract, *, tables=True) -> dict:
    qp = dict(Wq=c.Wq, Wk=c.Wk, Wp=c.Wp, bias=c.bias, gate=c.gate, kappa=c.kappa, beta=c.beta, Bmat=c.Bmat,
              Wg=c.Wg, tie_source=c.tie_source, tie_coord=c.tie_coord, gamma=c.gamma, pi=c.pi, tau=c.tau, sq=c.sq, sk=c.sk, sp=c.sp,
              s_msg=c.s_msg, s_out=c.s_out, sigma=c.sigma)
    if tables:
        qp.update(lut=c.lut, out_range=c.out_range, theta_exit=c.theta_exit)
    return qp


def test_contract_roundtrips_through_qparams(tmp_path):
    c = Contract.random(1, sigma=3, theta_exit=777, out_range=999)
    save_qparams(tmp_path / "qp.npz", qp_of(c))
    c2 = contract_from_qparams(load_qparams(tmp_path / "qp.npz"))
    assert c2.digest() == c.digest()


def test_defaults_serve_everything_and_never_exit():
    c = contract_from_qparams(qp_of(Contract.random(2), tables=False))
    assert (c.lut == ANCHOR.RMAX).all() and c.theta_exit > (1 << 40)


@pytest.mark.parametrize("edit,msg", [
    (lambda q: q.pop("Wq"), "missing"),
    (lambda q: q.update(Wq=q["Wq"][:, :4]), "Wq: shape"),
    (lambda q: q.update(gate=q["gate"] + 16), "gate"),
    (lambda q: q.update(kappa=q["kappa"] - 1), "kappa"),
    (lambda q: q.update(beta=q["beta"] + 5), "beta"),
    (lambda q: q.update(Wq=q["Wq"] * 5), "Wq"),
    (lambda q: q.update(Wg=q["Wg"] * 9), "Wg"),
    (lambda q: q.update(Bmat=q["Bmat"] * 9), "Bmat"),
    (lambda q: q.update(bias=q["bias"].astype(float)), "integer"),
    (lambda q: q.update(tie_source=np.zeros_like(q["tie_source"]), tie_coord=np.zeros_like(q["tie_coord"])), "tie_source"),
    (lambda q: q.update(s_out=77), "s_out"),
])
def test_validation_rejects(edit, msg):
    qp = qp_of(Contract.random(3), tables=False)
    edit(qp)
    with pytest.raises(ValueError, match=msg):
        validate(qp)


def test_grid_groups():
    g = grid_dest_groups(4)
    assert [int((g == k).sum()) for k in (0, 1, 2)] == [4, 8, 4]
    assert g[0] == 0 and g[1] == 1 and g[5] == 2
    cls = grid_classes(4)
    assert set(cls) == {"gamma", "pi", "tau"} and (cls["gamma"] == g).all() and not cls["pi"].any() and not cls["tau"].any()


def test_fit_exit_threshold():
    f = calibrate.fit_exit_threshold
    assert f([5, 5, 3, 1], [1, 1, 0, 1], 0.99) == 5          # the two best-margin frames, both right
    assert f([5, 5, 3], [1, 0, 1], 0.99) == 6                # a tie cannot be split: nothing exits
    assert f([9, 7, 3], [0, 0, 0], 0.5) == 10                # never right: nothing exits
    assert f([9, 7, 3], [1, 1, 1], 1.0) == 3                 # always right: everything exits
    assert f([9, 7, 5, 3], [1, 1, 0, 1], 0.7) == 3           # 3 of 4 right is enough at 0.7


def test_fit_out_range():
    assert calibrate.fit_out_range([1, 5, 9]) == 9
    assert calibrate.fit_out_range([1, 5, 9], 0.5) == 5
    assert calibrate.fit_out_range([]) == 1 and calibrate.fit_out_range([0]) == 1


def synthetic(n=20, seed=0):
    rng = np.random.default_rng(seed)
    c = Contract.random(seed, sigma=3, theta_exit=1 << 40, out_range=1 << 30, s_out=3)
    H = rng.integers(-100, 100, (n, c.a.N, c.a.D))
    zB = rng.integers(-300, 300, (n, c.ncls))
    y = rng.integers(0, c.ncls, n)
    return c, H, zB, y


def test_final_logits_equal_the_protocol_when_every_request_is_granted():
    c, H, zB, y = synthetic(8, seed=4)
    spread = [int(np.abs(calibrate.final_logits(c, trunk(c, h), z)[1]).max()) for h, z in zip(H, zB)]
    c.out_range = int(np.median(spread))                      # about half of the frames fail RangeOK
    seen_commit = seen_range_fail = 0
    for h, z in zip(H, zB):
        ev = trunk(c, h)
        zf, dz, ok = calibrate.final_logits(c, ev, z)
        res = run_frame(c, z, ev, slack=-1)
        np.testing.assert_array_equal(res.z, zf)
        seen_commit += int(res.c_commit == 1)
        seen_range_fail += int(not ok)
    assert seen_commit > 0 and seen_range_fail > 0           # both branches are exercised


def test_lut_gains_shapes_and_values():
    c, H, zB, y = synthetic(6, seed=5)
    g = calibrate.lut_gains(c, H, zB, y)
    assert len(g["winner"]) == 6 * c.a.N
    assert set(np.unique(g["gain1"])) <= {-1, 0, 1} and set(np.unique(g["gain2"])) <= {-1, 0, 1}
    assert g["gamma"].max() < 3 and g["pi"].max() < 2 and g["tau"].max() < 2


def test_build_contract_fits_tables_and_reports_the_calibration_split():
    c0, H, zB, y = synthetic(24, seed=6)
    zB = zB * 1000                                             # wide margins so that some frames exit
    c, rep = calibrate.build_contract(qp_of(c0, tables=False), H, zB, y, target_precision=0.0)
    assert rep["split"] == "calibration" and rep["frames"] == 24
    assert 0.0 <= rep["exit_rate"] <= 1.0
    assert sum(rep["lut_degree_counts"].values()) == c.ncls * c.ncls * int(np.prod(c.class_shape()))
    assert rep["contract_digest"] == c.digest()
    assert c.theta_exit < (1 << 40) and c.out_range >= 1
    sys.path.insert(0, str(ROOT))
    from contract.gen_contract import render, validate as gen_validate
    gen_validate(c)
    assert "constexpr" in render(c, "test")
    # nothing may exit when no exit set can be precise enough
    _, rep2 = calibrate.build_contract(qp_of(c0, tables=False), H, zB, (zB.argmax(1) + 1) % c.ncls,
                                       target_precision=1.0)
    assert rep2["exit_rate"] == 0.0 and rep2["base_accuracy"] == 0.0


def test_cli_roundtrip(tmp_path):
    from accord.export.cli import main
    c0, H, zB, y = synthetic(10, seed=7)
    save_qparams(tmp_path / "qp.npz", qp_of(c0, tables=False))
    np.savez(tmp_path / "calib.npz", H=H, zB=zB * 100, y=y)
    assert main(["--qparams", str(tmp_path / "qp.npz"), "--calib", str(tmp_path / "calib.npz"),
                 "--out", str(tmp_path / "contract.json")]) == 0
    c = Contract.from_json((tmp_path / "contract.json").read_text())
    rep = json.loads((tmp_path / "contract.report.json").read_text())
    assert rep["contract_digest"] == c.digest()
