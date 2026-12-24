"""The base engine: the integer model (accord/sbe.py), its tables, and the RTL made from them (accord/engine.py, hw/rtl/accord_sbe_*.v).

* the convolution of the model is the one of the textbook loops; the map from sums to activations is exact for every sum that
  can occur; tables the hardware cannot hold are refused;
* the engine has the size the paper gives, and the folding the documents describe;
* the RTL gives the lattice and the logits of the model, word for word, with pauses on both sides; with a defect it does not;
* a Brevitas model and the tables exported from it give the same lattice;
* the test images of models/digits come with the logits this model computes.
"""
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

from accord import engine, rtl, sbe
from accord.demo import Digits
from accord.sbe_random import random_images, random_tables

ROOT = Path(__file__).resolve().parents[1]
FULL = os.environ.get("ACCORD_FULL_MUTATION") == "1"
needs_sim = pytest.mark.skipif(bool(rtl.missing()), reason="needs verilator, g++ and make")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


bench = _load("accord_sbe_run", ROOT / "hw" / "sbe" / "run.py")


# ----------------------------------------------------------------------------------------- arithmetic
@pytest.mark.parametrize("stride", [1, 2])
def test_the_convolution_is_the_one_of_the_loops(stride):
    rng = np.random.default_rng(stride)
    x, w = rng.integers(-128, 128, (4, 8, 8)), rng.integers(-4, 4, (5, 4, 3, 3))
    want = np.zeros((5, 8 // stride, 8 // stride), dtype=np.int64)
    for o in range(5):
        for y in range(0, 8, stride):
            for z in range(0, 8, stride):
                for i in range(4):
                    for ky in range(3):
                        for kx in range(3):
                            a, b = y + ky - 1, z + kx - 1
                            if 0 <= a < 8 and 0 <= b < 8:                       # zeros around the map
                                want[o, y // stride, z // stride] += x[i, a, b] * w[o, i, ky, kx]
    assert (sbe.convolve(x, w, stride) == want).all()


def test_sums_become_the_rounded_and_clipped_activations_for_every_sum():
    rng = np.random.default_rng(3)
    scale, offset = 10.0 ** rng.uniform(-3, -1.5, 60), rng.uniform(-20, 20, 60)
    reach = rng.integers(500, 20000, 60)
    for lo, hi in ((0, 7), (0, 63), (-128, 127)):
        m, b, s = sbe.fit_requant(scale, offset, reach, lo, hi)
        assert (0 < m).all() and (m < 1 << sbe.MULT_BITS).all() and (abs(b) < 1 << 46).all()
        for k in range(60):
            a = np.arange(-reach[k], reach[k] + 1)
            assert (sbe.requantise(a, m[k], b[k], s, lo, hi) == np.clip(np.rint(a * scale[k] + offset[k]), lo, hi)).all()
    with pytest.raises(ValueError, match="no 26-bit multiplier"):               # more levels than a 26-bit slope can hit
        sbe.fit_requant(np.array([0.0477123]), np.zeros(1), np.array([500_000]), -(1 << 31), (1 << 31) - 1)


def test_a_logit_is_off_by_one_unit_at_most():
    rng = np.random.default_rng(4)
    for scale in 10.0 ** rng.uniform(-3, 0, 20):
        m, b, s = sbe.logit_scale(scale)
        assert 1 << 15 <= m < 1 << sbe.LOGIT_BITS
        a = rng.integers(-60_000, 60_000, 4000)
        assert np.abs(((a * m + b) >> s) - a * scale).max() <= 1.0


def test_tables_travel_and_wrong_ones_are_refused(tmp_path):
    t = random_tables(3)
    t.to_npz(tmp_path / "t.npz")
    u = sbe.SBETables.from_npz(tmp_path / "t.npz")
    im = random_images(1, 5)[0]
    for a, b in zip(sbe.forward(t, im), sbe.forward(u, im)):
        assert (a == b).all()
    sbe.check(u)

    def refused(match, change):
        bad = sbe.SBETables.from_npz(tmp_path / "t.npz")
        change(bad)
        with pytest.raises(ValueError, match=match):
            sbe.check(bad)
    refused("more than one weight", lambda b: b.stages[2].weight.__setitem__((0, slice(0, 4), 1, 1), 1))
    refused("outside q5", lambda b: b.stages[1].weight.__setitem__((0, 0, 0, 0), 16))
    refused("multiplier", lambda b: b.stages[4].mult.__setitem__(3, 1 << 26))
    refused("bias", lambda b: b.stages[4].bias.__setitem__(3, 1 << 46))
    refused("does not fit its multiplier", lambda b: setattr(b, "head_mult", 1 << 17))
    refused("classifier", lambda b: b.head.__setitem__((0, 0), 32))


# ----------------------------------------------------------------------------------------- size and folding
def test_the_engine_has_the_size_the_paper_gives():
    t = random_tables(1, classes=100)
    paper = json.loads((ROOT / "ledger" / "paper_reported.json").read_text())
    assert round(t.dense_parameters() / 1e6, 2) == 0.84 and round(t.bits_per_parameter(), 2) == 1.44
    plans = engine.plan(t)
    assert [p.bw for p in plans] == [6, 5, 4, 4, 3, 3, 4] and [p.sparse for p in plans] == [False] + [True] * 6
    assert sum(p.multipliers for p in plans) == 740
    # the slowest stage takes less than the paper's frame interval, and the logits come near its base latency
    latency, interval = engine.latency(plans, 100)
    assert interval == 20_736 < paper["config"]["ii_cycles"]["optimized"]
    assert 0.9 < latency / paper["config"]["base_ready_cycles"]["optimized"] < 1.0
    with pytest.raises(ValueError, match="SIMD does not divide"):
        engine.plan(t, (engine.Fold(3, 12, r=2, bram_lines=False, bram_weights=False), engine.Fold(5, 16), *engine.FOLDING[2:]))


# ----------------------------------------------------------------------------------------- the RTL
@pytest.fixture(scope="module")
def built(tmp_path_factory):
    if rtl.missing():
        pytest.skip("needs verilator, g++ and make")
    gen, t = tmp_path_factory.mktemp("sbe"), random_tables(7)
    engine.write(t, gen, "for a test")
    return bench.compile_model(gen), gen, t


@pytest.mark.parametrize("seed", [0, 11, 12])
def test_the_rtl_gives_the_lattice_and_the_logits_of_the_model(built, seed):
    model, gen, t = built
    r = bench.simulate(model, gen, t, random_images(4, 50 + seed), seed)          # seed 0: no pauses
    assert r["wrong"] == 0 and r["extra"] == 0
    if seed == 0:                                                                 # the cycles the documents name
        rows = r["rows"]
        assert (rows[0]["lattice_begins"] - rows[0]["arrives"], rows[0]["logits"] - rows[0]["arrives"]) == (16_446, 30_199)
        assert max(b["logits"] - a["logits"] for a, b in zip(rows, rows[1:])) <= 21_200


MUTANTS = [
    ("a weight takes the neighbour of its channel", "accord_sbe_stage.v", "four[w[BW +: 2]*BA +: BA]", "four[(w[BW +: 2] ^ 2'd1)*BA +: BA]"),
    ("the window does not end at the edge of the map", "accord_sbe_stage.v", "act <= pad_p[2] ? {(SIMD*BA){1'b0}} : l_q;", "act <= l_q;"),
    ("a line is given away one position too early", "accord_sbe_stage.v", "(y == {YW{1'b0}} ? STRIDE[2:0] - 3'd1 : STRIDE[2:0])", "STRIDE[2:0]"),
    ("activations are not clipped", "accord_sbe_requant.v", "level < lower ? LO[BO-1:0] : level > upper ? UP[BO-1:0] : level[BO-1:0]", "level[BO-1:0]"),
    ("a sum keeps what the fold before has left", "accord_sbe_stage.v", "(first_p[LAT-2] ? {ACC{1'b0}} : acc)", "acc"),
    ("a logit is multiplied by the scale of another one", "accord_sbe_head.v", "clear[LAT] ? {AW{1'b0}} : acc[h_p[LAT]]", "acc[h_p[LAT]]"),
]


@needs_sim
@pytest.mark.parametrize("name,file,old,new", MUTANTS if FULL else MUTANTS[:1], ids=[m[0] for m in (MUTANTS if FULL else MUTANTS[:1])])
def test_an_engine_with_a_defect_is_found_out(tmp_path, monkeypatch, name, file, old, new):
    t = random_tables(7)
    engine.write(t, tmp_path / "gen", "for a test")
    shutil.copytree(ROOT / "hw" / "rtl", tmp_path / "rtl")
    f = tmp_path / "rtl" / file
    assert f.read_text().count(old) == 1, old
    f.write_text(f.read_text().replace(old, new))
    monkeypatch.setattr(bench, "RTL", [tmp_path / "rtl" / p.name for p in bench.RTL])
    try:
        r = bench.simulate(bench.compile_model(tmp_path / "gen"), tmp_path / "gen", t, random_images(2, 50), 0)
    except RuntimeError as stopped:                                               # nothing comes out any more
        assert "ended with code" in str(stopped)
    else:
        assert r["wrong"] > 0 or r["extra"] != 0


def test_every_mutation_site_exists():
    for _, file, old, _ in MUTANTS:
        assert (ROOT / "hw" / "rtl" / file).read_text().count(old) == 1, old


# ----------------------------------------------------------------------------------------- from a trained model, and the digits
def test_a_brevitas_model_and_its_tables_give_the_same_lattice():
    torch = pytest.importorskip("torch")
    pytest.importorskip("brevitas")
    from accord.export import sbe_tables
    from accord.model.sbe import SBE
    from accord.model.spec import SBESpec
    from accord.train.data import to_input
    torch.manual_seed(1)
    net = SBE(SBESpec(num_classes=10)).train()
    images = random_images(16, 9)
    for _ in range(3):                                                            # statistics for the normalisation and the step sizes
        net(to_input(images))
    t = sbe_tables.tables(net)
    r = sbe_tables.compare(net, t, images[:4])
    assert r["lattice_entries"] == 4 * 16 * 128 and r["lattice_differs"] == 0 and r["largest_logit_difference"] <= 1
    assert t.dense_parameters() == SBESpec(num_classes=10).param_count()


def test_the_digits_come_with_the_logits_of_their_engine():
    net = Digits()
    report = json.loads((net.where / "report.json").read_text())
    assert len(net.images) == len(net.labels) == 297 and net.images.shape[1:] == (32, 32, 3)
    for k in range(0, 297, 30):
        assert (sbe.forward(net.tables, net.images[k])[1] == net.logits[k]).all()
    assert round(float((net.logits.argmax(1) == net.labels).mean()), 4) == report["test"]["accuracy_base"]
    same = report["engine"]["model_and_tables"]
    assert same["lattice_differs"] == 0 and same["images"] == 597 and same["largest_logit_difference"] <= 1
    assert net.contract.digest() == report["contract"]["digest"] and net.tables.dense_parameters() == report["engine"]["dense_equivalent_parameters"]
    hard, easy = net.hard(200), net.easy(297)
    assert not set(hard) & set(easy) and len(set(hard) | set(easy)) == 297 or len(hard) == 200
