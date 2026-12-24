"""The training forward (NumPy backend) against the integer reference of the contract."""
import numpy as np
import pytest

from accord import certify, graph_int
from accord.config import Anchor
from accord.contract import Contract
from accord.evidence import trunk
from accord.export.calibrate import reference_members
from accord.export.qparams import contract_from_qparams, validate
from accord.model.functional import NumpyOps, dense_rank, export_qparams, init_latents, relation_forward
from accord.model.spec import RelationSpec

OPS = NumpyOps()
STRESS = Anchor(N=12, D=64, DC=16, DS=12, DM=16, BR=10, BP=5, SHADOW_BITS=20, H_BITS=8)


def latents_of(c: Contract) -> dict:
    """Latent tables that quantize to the contract's integers (integers are their own latents)."""
    return dict(Wq=c.Wq, Wk=c.Wk, Wp=c.Wp, bias=c.bias, gate=c.gate, kappa=c.kappa,
                beta_logits=10.0 * np.eye(c.a.NBASIS)[c.beta], Bmat=c.Bmat, Wg=c.Wg)


def spec_of(c: Contract) -> RelationSpec:
    return RelationSpec(anchor=c.a, sq=c.sq, sk=c.sk, sp=c.sp, s_msg=c.s_msg, s_out=c.s_out, sigma=c.sigma,
                        topr=c.a.RMAX, kappa_max=15, trunk_bits=4, wg_bits=6)


def oracle(c: Contract, h):
    ev = trunk(c, h)
    committed = {i: reference_members(c, ev, i, c.a.RMAX) for i in range(c.a.N)}
    return ev, graph_int.correction(c, graph_int.messages(c, committed, ev.P))


def contracts():
    out = []
    for seed, kw in [(0, {}), (1, dict(sigma=3)), (2, dict(sigma=0, s_msg=0, s_out=2)), (3, dict(sigma=5, s_out=3))]:
        c = Contract.random(seed, **kw)
        c.tie_rank = np.random.default_rng(seed).permutation(c.a.N) * 3 + 7        # a non-dense strict order
        out.append(c)
    c = Contract.random(4, a=STRESS, ncls=7, sigma=0, s_msg=0, s_out=5, classes=(4, 2, 1))
    c.tie_rank = np.random.default_rng(4).permutation(c.a.N)
    out.append(c)
    return out


@pytest.mark.parametrize("c", contracts(), ids=lambda c: f"N{c.a.N}-sigma{c.sigma}")
def test_forward_is_the_integer_reference(c):
    rng = np.random.default_rng(11)
    H = rng.integers(-60, 61, (6, c.a.N, c.a.D))
    out = relation_forward(OPS, latents_of(c), H, spec_of(c), c.tie_rank)
    for b in range(len(H)):
        ev, dz = oracle(c, H[b])
        np.testing.assert_array_equal(out["q"][b], ev.q)
        np.testing.assert_array_equal(out["k"][b], ev.k)
        np.testing.assert_array_equal(out["P"][b], ev.P)
        np.testing.assert_array_equal(out["dz"][b], dz)
        assert out["dz"][b].dtype == np.float64 and np.all(out["dz"][b] == np.round(out["dz"][b]))
        for i in range(c.a.N):                                  # the reference scores themselves
            cand = c.cand(i)
            want = certify.scores(ev.q[i], ev.k[cand], c.bias[i, cand], c.sigma)
            np.testing.assert_array_equal(out["scores"][b, i, cand], want)
        sel_ref = np.zeros((c.a.N, c.a.N))
        for i in range(c.a.N):
            sel_ref[i, list(reference_members(c, ev, i, c.a.RMAX))] = 1
        np.testing.assert_array_equal(out["sel"][b], sel_ref)


@pytest.mark.parametrize("c", contracts()[1::3], ids=lambda c: f"N{c.a.N}-sigma{c.sigma}")
def test_forward_with_a_degree_per_destination_is_what_the_hardware_serves(c):
    """0, 1 or 2 neighbours per destination, as the request rule asks for them: the same sets and the same correction as the
    integer reference with these destinations granted."""
    rng = np.random.default_rng(12)
    H = rng.integers(-60, 61, (5, c.a.N, c.a.D))
    R = rng.choice(3, (5, c.a.N), p=(0.6, 0.25, 0.15))
    R[0] = 0
    out = relation_forward(OPS, latents_of(c), H, spec_of(c), c.tie_rank, degrees=R)
    for b in range(len(H)):
        ev = trunk(c, H[b])
        committed = {i: reference_members(c, ev, i, int(R[b, i])) for i in range(c.a.N) if R[b, i]}
        for i in range(c.a.N):
            assert sorted(np.nonzero(out["sel"][b, i])[0]) == sorted(committed.get(i, ()))
        np.testing.assert_array_equal(out["dz"][b], graph_int.correction(c, graph_int.messages(c, committed, ev.P)))
    assert not out["dz"][0].any() and out["dz"][1:].any()
    full = relation_forward(OPS, latents_of(c), H, spec_of(c), c.tie_rank)
    np.testing.assert_array_equal(relation_forward(OPS, latents_of(c), H, spec_of(c), c.tie_rank, degrees=np.full_like(R, c.a.RMAX))["dz"], full["dz"])


def test_ties_follow_the_contract_order():
    """Constant scores: every candidate ties, so the tie order alone decides the Top-R set."""
    c = Contract.random(5, sigma=0)
    c.Wq[:] = 0
    c.bias[:] = 7
    c.tie_rank = np.random.default_rng(5).permutation(c.a.N)
    H = np.random.default_rng(6).integers(-50, 51, (2, c.a.N, c.a.D))
    out = relation_forward(OPS, latents_of(c), H, spec_of(c), c.tie_rank)
    first = np.argsort(c.tie_rank)
    for i in range(c.a.N):
        want = [j for j in first if j != i][:c.a.RMAX]
        assert sorted(np.nonzero(out["sel"][0, i])[0]) == sorted(want)
    for b in range(2):
        np.testing.assert_array_equal(out["dz"][b], oracle(c, H[b])[1])


def test_dense_rank():
    assert list(dense_rank([30, 10, 20])) == [2, 0, 1]
    assert list(dense_rank(np.arange(5))) == list(range(5))


def test_untrained_latents_stay_inside_the_formats():
    spec, rng = RelationSpec(), np.random.default_rng(0)
    W = init_latents(rng, spec, ncls=100)
    H = rng.integers(-40, 41, (8, 16, 128))
    out = relation_forward(OPS, W, H, spec, np.arange(16))
    assert np.abs(out["q_pre"]).max() < spec.anchor.XBAR and np.abs(out["P"]).max() <= 128
    assert np.abs(out["m_pre"]).max() < 1 << (spec.anchor.SHADOW_BITS - 1)
    assert 0 < np.abs(out["dz"]).max() < 1 << 20          # a graph correction exists and is moderate
    assert out["sel"].sum(-1).min() == out["sel"].sum(-1).max() == spec.topr and (np.diagonal(out["sel"], axis1=1, axis2=2) == 0).all()


def test_export_qparams_round_trip_gives_the_same_correction():
    """latents -> integer tables -> frozen contract -> integer pipeline == the training forward."""
    spec, rng = RelationSpec(), np.random.default_rng(1)
    W = init_latents(rng, spec, ncls=20)
    W["gate"] = rng.uniform(-2, 18, W["gate"].shape)         # exercises both clamps
    W["kappa"] = rng.uniform(-1, 5, W["kappa"].shape)
    W["bias"] = rng.normal(0, 3000, W["bias"].shape)
    tie = np.random.default_rng(2).permutation(16)
    from accord.export.qparams import grid_dest_groups
    qp = export_qparams(W, spec, tie, grid_dest_groups())
    assert validate(qp) == 20
    c = contract_from_qparams(qp)
    H = rng.integers(-40, 41, (5, 16, 128))
    out = relation_forward(OPS, W, H, spec, tie)
    for b in range(len(H)):
        np.testing.assert_array_equal(out["dz"][b], oracle(c, H[b])[1])
    assert c.kappa.max() <= spec.kappa_max and c.gate.max() <= 15


def test_saturating_regime_matches_the_reference():
    """Large lattices and weights drive q, k, the payloads and the shadow sum into their saturation limits."""
    a = Anchor(SHADOW_BITS=12)
    c = Contract.random(8, a=a, sigma=2, s_msg=1, s_out=3)
    rng = np.random.default_rng(9)
    c.Wq, c.Wk, c.Wp = (rng.integers(-7, 8, w.shape) for w in (c.Wq, c.Wk, c.Wp))
    c.tie_rank = rng.permutation(a.N)
    c.derive_bounds()
    H = rng.integers(-127, 128, (5, a.N, a.D))
    out = relation_forward(OPS, latents_of(c), H, spec_of(c), c.tie_rank)
    assert (np.abs(out["q_pre"]) >= a.XBAR).mean() > 0.2                       # q saturates
    assert (np.abs(out["P"]) == 128).mean() > 0.1 or (out["P"] == 127).mean() > 0.05   # payloads saturate
    assert (np.abs(out["m_pre"]) >= 1 << (a.SHADOW_BITS - 1)).mean() > 0.05    # the shadow word saturates
    for b in range(len(H)):
        ev, dz = oracle(c, H[b])
        np.testing.assert_array_equal(out["q"][b], ev.q)
        np.testing.assert_array_equal(out["k"][b], ev.k)
        np.testing.assert_array_equal(out["P"][b], ev.P)
        np.testing.assert_array_equal(out["dz"][b], dz)


def test_protective_masking_is_off_in_the_integer_path_and_follows_the_selection_count():
    """Graph-aware quantization: without noise the path is the contract's; with noise a source is protected
    with a probability that is linear in the number of destinations selecting it, and a protected source
    sends its payload and messages at full precision."""
    from accord.model.functional import protect_probability
    spec, rng = RelationSpec(protect_min=0.1, protect_max=0.9), np.random.default_rng(3)
    W = init_latents(rng, spec, ncls=12)
    H = rng.integers(-40, 41, (6, 16, 128))
    tie = np.arange(16)
    ref = relation_forward(OPS, W, H, spec, tie)
    assert ref["protect"] is None and ref["degree"] is None
    # noise of one: nobody is protected, the result is the integer path
    none = relation_forward(OPS, W, H, spec, tie, protect_noise=np.ones((6, 16)))
    assert not none["protect"].any()
    for key in ("msg", "m", "pooled", "dz"):
        np.testing.assert_array_equal(none[key], ref[key], err_msg=key)
    # the selection count of a source is the number of destinations whose Top-R holds it
    np.testing.assert_array_equal(none["degree"], ref["sel"].sum(1))
    assert none["degree"].sum() == 6 * 16 * spec.topr
    # noise of zero: everybody is protected; messages come from the payload before rounding, unrounded
    full = relation_forward(OPS, W, H, spec, tie, protect_noise=np.zeros((6, 16)))
    assert full["protect"].all()
    Bm = np.round(np.clip(W["Bmat"], -32, 31))
    beta = np.eye(spec.anchor.NBASIS)[W["beta_logits"].argmax(-1)]
    scale = np.round(np.clip(W["gate"], 0, 15)) * 2.0 ** np.round(np.clip(W["kappa"], 0, spec.kappa_max))
    raw = np.einsum("ijt,bjtr->bijr", beta, np.einsum("trc,bjc->bjtr", Bm, ref["p_pre"]))
    np.testing.assert_allclose(full["msg"], raw * scale[None, :, :, None] / (1 << spec.s_msg), rtol=0, atol=1e-9)
    assert np.abs(full["msg"] - ref["msg"]).max() > 0                      # and that differs from the rounded path
    # a threshold between the two ends protects exactly the sources whose probability exceeds it
    u = np.full((6, 16), 0.3)
    part = relation_forward(OPS, W, H, spec, tie, protect_noise=u)
    np.testing.assert_array_equal(part["protect"], (protect_probability(ref["sel"].sum(1), spec) > 0.3).astype(float))
    assert 0 < part["protect"].mean() < 1
    assert protect_probability(0, spec) == pytest.approx(0.1) and protect_probability(15, spec) == pytest.approx(0.9)
