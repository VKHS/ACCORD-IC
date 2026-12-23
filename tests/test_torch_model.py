"""Torch / Brevitas side. Skipped where those packages are not installed (they were not in the
environment this repository was written in, so none of these tests has been run there)."""
import numpy as np
import pytest

torch = pytest.importorskip("torch")

from accord import graph_int
from accord.export.calibrate import reference_members
from accord.export.qparams import contract_from_qparams, validate
from accord.evidence import trunk
from accord.model.functional import NumpyOps, init_latents, relation_forward
from accord.model.relation import RelationHead, TorchOps
from accord.model.spec import RelationSpec, SBESpec, sbe_spec_from_json, sbe_spec_to_json


def random_inputs(seed=0, n=4):
    spec, rng = RelationSpec(), np.random.default_rng(seed)
    W = init_latents(rng, spec, ncls=20)
    W["bias"] = rng.normal(0, 3000, W["bias"].shape)
    W["gate"] = rng.uniform(-2, 18, W["gate"].shape)
    H = rng.integers(-60, 61, (n, spec.anchor.N, spec.anchor.D))
    return spec, W, H


def test_torch_backend_equals_numpy_backend_exactly():
    spec, W, H = random_inputs()
    tie = np.random.default_rng(1).permutation(spec.anchor.N)
    ref = relation_forward(NumpyOps(), W, H, spec, tie)
    ops = TorchOps(torch.device("cpu"))
    got = relation_forward(ops, {k: torch.as_tensor(v) for k, v in W.items()}, torch.as_tensor(H), spec, tie)
    for key in ("q", "k", "P", "scores", "sel", "msg", "m", "pooled", "dz"):
        np.testing.assert_array_equal(got[key].detach().numpy(), ref[key], err_msg=key)


def test_selection_is_hard_in_the_forward_pass_and_soft_in_the_backward_pass():
    spec, W, H = random_inputs(2)
    lat = {k: torch.as_tensor(v, dtype=torch.float64).requires_grad_(True) for k, v in W.items()}
    out = relation_forward(TorchOps(torch.device("cpu")), lat, torch.as_tensor(H), spec, np.arange(spec.anchor.N))
    assert set(np.unique(out["sel"].detach().numpy())) == {0.0, 1.0}
    (out["dz"].abs().sum() + out["scores"].clamp(-1e6, 1e6).sum() * 1e-9).backward()
    for k, v in lat.items():
        assert v.grad is not None and torch.isfinite(v.grad).all(), k
    for k in ("Wq", "Wk", "Wp", "gate", "kappa", "Bmat", "Wg", "beta_logits", "bias"):
        assert lat[k].grad.abs().sum() > 0, f"no gradient reaches {k}"


def test_relation_head_exports_the_tables_it_trained_with():
    """latents -> qparams -> frozen contract -> integer pipeline equals the module's forward."""
    torch.manual_seed(0)
    head = RelationHead(RelationSpec(), ncls=20)
    qp = head.qparams()
    assert validate(qp) == 20
    c = contract_from_qparams(qp)
    H = np.random.default_rng(3).integers(-60, 61, (3, 16, 128))
    head.eval()                                   # inference: no protective masks, the contract's integer path
    with torch.no_grad():
        out = head(torch.as_tensor(H))
    assert out["protect"] is None
    dz = out["dz"].numpy()
    for b in range(len(H)):
        ev = trunk(c, H[b])
        committed = {i: reference_members(c, ev, i, c.a.RMAX) for i in range(c.a.N)}
        np.testing.assert_array_equal(dz[b], graph_int.correction(c, graph_int.messages(c, committed, ev.P)))


def test_training_mode_draws_protective_masks_by_selection_count():
    """Graph-aware quantization in the torch head: masks only while training, more often for sources that
    more destinations select, and gradients still reach every table."""
    torch.manual_seed(1)
    spec = RelationSpec(protect_min=0.0, protect_max=0.9)
    head = RelationHead(spec, ncls=20)
    H = torch.as_tensor(np.random.default_rng(4).integers(-60, 61, (64, 16, 128)))
    head.train()
    out = head(H)
    prot, deg = out["protect"].numpy(), out["degree"].numpy()
    assert prot.shape == (64, 16) and set(np.unique(prot)) <= {0.0, 1.0}
    assert prot[deg == 0].sum() == 0                                 # protect_min = 0: an unselected source is never protected
    hubs, rest = prot[deg >= 4], prot[(deg > 0) & (deg < 4)]
    assert hubs.size > 20 and rest.size > 20 and hubs.mean() > rest.mean() > 0
    out["dz"].sum().backward()
    for k in ("Wp", "Bmat", "Wg", "gate"):
        assert head.latents[k].grad.abs().sum() > 0, k
    head.eval()
    with torch.no_grad():
        assert head(H)["protect"] is None
    off = RelationHead(RelationSpec(protect_max=0.0), ncls=20)       # switched off by the specification
    off.train()
    assert off(H[:2])["protect"] is None


def test_sbe_spec_json_round_trip():
    spec = SBESpec()
    assert sbe_spec_from_json(sbe_spec_to_json(spec)) == spec


brevitas = pytest.importorskip("brevitas")


def test_network_shapes_and_integer_lattice():
    from accord.model.network import AccordNet
    net = AccordNet().eval()
    out = net(torch.randn(2, 3, 32, 32))
    assert out["H"].shape == (2, 16, 128) and out["zB"].shape == out["z"].shape == (2, 100)
    h = out["H"].detach()
    assert torch.equal(h, torch.round(h)) and h.min() >= -128 and h.max() <= 127
    assert torch.equal(out["zB"].detach(), torch.round(out["zB"].detach()))


def test_sbe_weight_count_matches_the_spec():
    from accord.model.sbe import SBE
    spec = SBESpec()
    sbe = SBE(spec)
    n = sum(p.numel() for n_, p in sbe.named_parameters() if n_.endswith("weight") and p.dim() > 1)
    assert n == spec.param_count()


def test_one_training_step_is_finite():
    from accord.model.network import AccordNet
    from accord.model.spec import PAPER_TRAINING
    from accord.train import loop
    net = AccordNet().train()
    x, y = torch.randn(4, 3, 32, 32), torch.randint(0, 100, (4,))
    loss, parts = loop.objective(net, net(x), y, PAPER_TRAINING.weights(), with_parts=True)
    loss.backward()
    assert torch.isfinite(loss) and set(parts) >= set(PAPER_TRAINING.weights())
    grads = [p.grad for p in net.parameters() if p.grad is not None]
    assert grads and all(torch.isfinite(g).all() for g in grads)
