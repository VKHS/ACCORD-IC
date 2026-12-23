"""The constructed example and the figure generators (rendering is skipped without matplotlib)."""
import importlib.util
import json
import pathlib

import numpy as np
import pytest

from accord import certify, theory
from accord.config import ANCHOR as A
from accord.demo import constructed_example, reach

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_constructed_example_has_the_properties_the_paper_describes():
    ex = constructed_example()
    s, order, R = ex["s"], ex["order"], ex["R"]
    P, rest = order[:R], order[R:]
    tie = np.arange(A.NCAND)
    (L0, U0), (L1, U1) = ex["LU"][0], ex["LU"][1]
    # open after q6, closed after one uniformly disclosed plane
    assert not certify.closes(L0, U0, tie, P)[0] and ex["open_by0"] > 0
    assert certify.closes(L1, U1, tie, P)[0] and ex["margin1"] > 0
    # Lemma 3(i) at one plane, Eq. (8) needing three planes, exact at full disclosure
    assert ex["wsum"][1] < ex["delta"] and theory.t_cert_eq8(ex["delta"], A) == 3
    assert ex["wsum"][A.DB] == 0
    # every interval contains its reference score (Lemma 1) and the example's gap is the true Top-R boundary
    for L, U in ex["LU"]:
        assert (L <= s).all() and (s <= U).all()
    assert ex["delta"] == int(s[order[R - 1]] - s[order[R]])
    # the global budget dominates the realized widths at every depth (Lemma 2)
    assert all(ex["wsum"][t] <= 2 * theory.gamma(t, A) for t in range(A.DB + 1))
    assert rest and len(order) == A.NCAND


def test_reach_rows_match_paper_figure_2a():
    sd = json.loads((ROOT / "ledger" / "paper_reported.json").read_text())["fig3_rates"]["stop_depth_pct_of_requested"]
    o, r = reach(sd["optimized"]), reach(sd["reference"])
    assert (o["ge1"], o["ge2"], o["ge3"], o["ge4"]) == (0.13, 0.03, (0.005, 0.03), 0.005)
    assert (r["ge1"], r["ge2"], r["ge3"], r["ge4"]) == (0.16, 0.04, (0.01, 0.04), 0.01)


def test_figure_scripts_render(tmp_path):
    pytest.importorskip("matplotlib")
    spec = importlib.util.spec_from_file_location("make_figures", ROOT / "scripts" / "make_figures.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.fs.setup()
    mod.fig2(tmp_path)
    mod.fig4(tmp_path)
    mod.breadth(tmp_path, name="fig5_breadth")
    for name in ("fig2_certification.png", "fig4_paired_controls.png", "fig5_breadth.png"):
        assert (tmp_path / name).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    codesigned = (tmp_path / "fig5_codesigned.csv").read_text().splitlines()
    assert len(codesigned) == 1 + 12 and codesigned[0].startswith("N,D,")           # 12 (N, D) pairs, four tasks each
    assert len((tmp_path / "fig5_composites.csv").read_text().splitlines()) == 1 + 5 * 4
    zoom = (tmp_path / "fig4_zoom.csv").read_text().splitlines()
    assert zoom[1].split(",")[-1] == "0" and zoom[2].split(",")[-1] == "1"      # ungated: no; matched: equivalent
