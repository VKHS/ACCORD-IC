"""Torch / Brevitas side: the model, its integer path and a training step. Skipped where those packages are not installed."""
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
    R = np.random.default_rng(2).integers(0, 3, H.shape[:2])
    ref = relation_forward(NumpyOps(), W, H, spec, tie, degrees=R)
    got = relation_forward(ops, {k: torch.as_tensor(v) for k, v in W.items()}, torch.as_tensor(H), spec, tie, degrees=torch.as_tensor(R))
    np.testing.assert_array_equal(got["sel"].numpy().sum(-1), R)
    np.testing.assert_array_equal(got["dz"].numpy(), ref["dz"])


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
    n = sum(p.numel() for n_, p in sbe.named_parameters() if n_.endswith(("weight", "weight.original")) and p.dim() > 1)
    assert n == spec.param_count()
    # of four neighbouring input channels one weight is kept, in the model as in the tables of the hardware
    convs = [m for m in sbe.features.body if hasattr(m, "weight_quant")]
    assert len(convs) == len(spec.stages)
    for conv, st in zip(convs, spec.stages):
        w = conv.weight.detach()
        kept = (w.unflatten(1, (-1, 4)) != 0).sum(2) if st.sparse else (w != 0)
        assert bool((kept == 1).all()) if st.sparse else float(kept.float().mean()) > 0.99


def test_the_training_sees_the_logits_the_hardware_shows():
    """A frame whose margin passes the exit threshold shows its base logits; the others are corrected, by as many relations as
    at run time."""
    from accord.model.network import AccordNet
    from accord.train import loop
    torch.manual_seed(5)
    net = AccordNet(SBESpec(num_classes=10)).train()               # normalised over the batch, so that the images differ
    R = loop.draw_degrees(4000, 16, (0.17, 0.05), "cpu", torch.Generator().manual_seed(1))
    assert abs(float((R == 1).float().mean()) - 0.17) < 0.01 and abs(float((R == 2).float().mean()) - 0.05) < 0.005
    x = torch.randn(6, 3, 32, 32) * torch.tensor([0.1, 0.3, 0.5, 1.0, 1.5, 2.0])[:, None, None, None]
    with torch.no_grad():
        out = net(x, R[:6])
        margin = loop.base_margin(out)
        object.__setattr__(net.rel.spec, "theta_train", float(margin.sort().values[3]))          # three images exit
        z = loop.visible(net, out)
    leaves = margin >= net.rel.spec.theta_train
    assert int(leaves.sum()) == 3
    assert torch.equal(z[leaves], out["zB"][leaves]) and torch.equal(z[~leaves], out["z"][~leaves])
    assert (out["dz"][R[:6].sum(1) == 0] == 0).all()


def test_certifiability_counts_the_gap_the_image_makes():
    """A graph that is the same for every image of the batch earns nothing, however far its scores lie apart."""
    from accord.model.network import AccordNet
    from accord.model.spec import PAPER_TRAINING
    from accord.train import loop
    torch.manual_seed(6)
    net = AccordNet(SBESpec(num_classes=10)).eval()
    x, y = torch.randn(1, 3, 32, 32).expand(4, -1, -1, -1), torch.zeros(4, dtype=torch.long)
    with torch.no_grad():
        net.rel.latents["bias"].copy_(torch.randn(16, 16) * 100)                  # gaps far beyond every width
        out = net(x)
        static = loop.penalty_terms(net, out, y, PAPER_TRAINING.served_shares)["certifiability"]
        out["scores"] = out["scores"] * torch.tensor([1.0, -1.0, 2.0, -2.0], dtype=torch.float64)[:, None, None]
        dynamic = loop.penalty_terms(net, out, y, PAPER_TRAINING.served_shares)["certifiability"]
    assert float(static) == pytest.approx(1.0) and float(dynamic) < 0.05


def test_the_tables_move_with_the_steps_of_the_optimizer():
    """An entry at the end of its range is about 0.25 for the optimizer, whatever the range is."""
    head = RelationHead(RelationSpec(), ncls=10)
    a, s = head.spec.anchor, head.spec
    tables, top = head.tables(), dict(Wq=8, Wk=8, Wp=8, Bmat=32, Wg=32, gate=16, kappa=3)
    for k, v in head.latents.items():
        assert torch.equal(tables[k], v * dict(s.units)[k])
        if k in top:
            assert top[k] / dict(s.units)[k] == pytest.approx(0.25) and float(v.detach().abs().max()) <= 0.25
    assert a.GATE_BITS == 5 and a.BASIS_BITS == 6 and s.wg_bits == 6 and s.trunk_bits == 4 and s.kappa_max == 3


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
