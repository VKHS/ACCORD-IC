"""Brevitas -> QONNX export of the Stable Base Engine (accord/export/to_qonnx.py), run end to end.

An untrained network is exported, the two graphs are parsed with onnx and executed by the small interpreter
below (QONNX ``Quant`` written out from its definition; convolution, batch normalisation and the linear layer
through torch.nn.functional), and the results are compared with the Brevitas modules: the lattice feature map,
the integer lattice the relation sidecar reads, and the base logits.

Needs torch, brevitas, onnx and onnxoptimizer; skipped where one of them is missing. No FINN build is run.
"""
import contextlib
import io
import json

import numpy as np
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("brevitas")
onnx = pytest.importorskip("onnx")
pytest.importorskip("onnxoptimizer")

import torch.nn.functional as F                       # noqa: E402
from onnx import numpy_helper                         # noqa: E402

from accord.export import to_qonnx                    # noqa: E402
from accord.model.network import AccordNet            # noqa: E402
from accord.model.spec import RelationSpec, SBESpec   # noqa: E402


def _attrs(node):
    return {a.name: onnx.helper.get_attribute_value(a) for a in node.attribute}


def run_graph(path, x: np.ndarray) -> np.ndarray:
    """Execute an exported graph. Only the operators the SBE graphs contain are implemented; any other
    operator fails the test, so a change of the exported structure is noticed."""
    model = onnx.load(str(path))
    g = model.graph
    val = {i.name: torch.from_numpy(numpy_helper.to_array(i).copy()) for i in g.initializer}
    data_inputs = [i.name for i in g.input if i.name not in val]
    assert len(data_inputs) == 1, data_inputs
    val[data_inputs[0]] = torch.from_numpy(x)
    for n in g.node:
        a = _attrs(n)
        i = [val[k] if k else None for k in n.input]
        if n.op_type == "Quant":
            v, scale, zero, bits = i
            signed, narrow = int(a["signed"]), int(a["narrow"])
            assert a["rounding_mode"] in (b"ROUND", "ROUND")
            b = float(bits)
            lo = -(2 ** (b - 1)) + narrow if signed else 0.0
            hi = 2 ** (b - 1) - 1 if signed else 2 ** b - 1 - narrow
            out = (torch.clamp(torch.round(v / scale + zero), lo, hi) - zero) * scale       # round half to even
        elif n.op_type == "Conv":
            assert a.get("group", 1) == 1 and list(a.get("dilations", [1, 1])) == [1, 1]
            pads = list(a.get("pads", [0, 0, 0, 0]))
            assert pads[:2] == pads[2:]
            out = F.conv2d(i[0], i[1], i[2] if len(i) > 2 else None, stride=tuple(a.get("strides", [1, 1])), padding=tuple(pads[:2]))
        elif n.op_type == "BatchNormalization":
            out = F.batch_norm(i[0], i[3], i[4], i[1], i[2], training=False, eps=float(a.get("epsilon", 1e-5)))
        elif n.op_type == "Relu":
            out = torch.relu(i[0])
        elif n.op_type == "ReduceMean":
            axes = a["axes"] if "axes" in a else i[1].tolist()
            out = i[0].mean(dim=tuple(int(k) for k in axes), keepdim=bool(a.get("keepdims", 1)))
        elif n.op_type == "Reshape":
            out = i[0].reshape(tuple(int(k) for k in i[1].tolist()))
        elif n.op_type == "Gemm":
            w = i[1].T if a.get("transB", 0) else i[1]
            out = float(a.get("alpha", 1.0)) * (i[0] @ w)
            if len(i) > 2 and i[2] is not None:
                out = out + float(a.get("beta", 1.0)) * i[2]
        else:
            pytest.fail(f"operator {n.op_type} is not expected in the exported SBE graphs")
        val[n.output[0]] = out
    assert len(g.output) == 1
    return val[g.output[0].name].numpy()


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    torch.manual_seed(0)
    sbe, rel = SBESpec(), RelationSpec()
    net = AccordNet(sbe, rel)
    net.train()
    with torch.no_grad():                                 # the activation scales leave their statistics phase
        for _ in range(3):
            net.sbe(torch.randn(8, sbe.in_ch, 32, 32))
    net.eval()
    d = tmp_path_factory.mktemp("qonnx")
    torch.save({"sbe_spec": sbe, "rel_spec": rel, "model": net.state_dict(), "seed": 3, "epoch": 0}, d / "ck.pt")
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        info = to_qonnx.export(d / "ck.pt", d / "graphs")
    return net, sbe, info, d / "graphs"


def test_export_writes_both_graphs_and_the_lattice_description(exported):
    net, sbe, info, out = exported
    assert (out / "sbe_features.onnx").is_file() and (out / "sbe_head.onnx").is_file()
    assert json.loads((out / "sbe_export.json").read_text()) == info
    assert info["tokens"] == 16 and info["lattice_side"] == 4 and info["width"] == 128 and info["seed"] == 3
    assert info["classes"] == sbe.num_classes and info["lattice_step"] > 0


def test_exported_graphs_keep_every_quantizer(exported):
    net, sbe, info, out = exported
    feats = onnx.load(str(out / "sbe_features.onnx"))
    head = onnx.load(str(out / "sbe_head.onnx"))
    ops = [n.op_type for n in feats.graph.node]
    convs, relus = ops.count("Conv"), ops.count("Relu")
    assert convs == len(sbe.stages) and relus == sum(st.relu for st in sbe.stages)
    # one weight quantizer per convolution, one activation quantizer per ReLU, the input and the lattice quantizers
    assert ops.count("Quant") == convs + relus + 2
    assert [n.op_type for n in head.graph.node].count("Quant") == 2          # pooled activation and classifier weights
    for model in (feats, head):
        domains = {n.domain for n in model.graph.node if n.op_type == "Quant"}
        assert domains == {"qonnx.custom_op.general"}


def test_exported_graphs_compute_what_the_brevitas_modules_compute(exported):
    net, sbe, info, out = exported
    x = torch.randn(2, sbe.in_ch, 32, 32, generator=torch.Generator().manual_seed(5))
    with torch.no_grad():
        tokens, logits = net.sbe(x)
        f = net.sbe.features
        feat = f.lattice_q(f.body(f.input_q(x))).value
    for b in range(x.shape[0]):
        got = run_graph(out / "sbe_features.onnx", x[b:b + 1].numpy())
        np.testing.assert_allclose(got, feat[b:b + 1].numpy(), rtol=0, atol=2e-5)
        ints = got / info["lattice_step"]
        assert np.abs(ints - np.rint(ints)).max() < 1e-3                       # the lattice is integer in units of its step
        H = np.rint(ints).reshape(info["width"], info["tokens"]).T             # (tokens, width), as the sidecar reads it
        np.testing.assert_array_equal(H, tokens[b].numpy())
        assert np.abs(H).max() < 2 ** (sbe.stages[-1].a_bits - 1)
        z = run_graph(out / "sbe_head.onnx", got)
        np.testing.assert_allclose(z, logits[b:b + 1].numpy(), rtol=0, atol=2e-4)


def test_a_checkpoint_saved_before_the_scales_settle_still_loads(tmp_path):
    sbe, rel = SBESpec(), RelationSpec()
    net = AccordNet(sbe, rel)                             # never run: its scale parameters are not in the state dict yet
    torch.save({"sbe_spec": sbe, "rel_spec": rel, "model": net.state_dict(), "seed": 0, "epoch": 0}, tmp_path / "ck.pt")
    import brevitas.config as cfg
    before = cfg.IGNORE_MISSING_KEYS
    ck = torch.load(tmp_path / "ck.pt", map_location="cpu", weights_only=False)
    fresh = AccordNet(ck["sbe_spec"], ck["rel_spec"])
    cfg.IGNORE_MISSING_KEYS = True
    try:
        fresh.load_state_dict(ck["model"])
    finally:
        cfg.IGNORE_MISSING_KEYS = before
    assert cfg.IGNORE_MISSING_KEYS == before
