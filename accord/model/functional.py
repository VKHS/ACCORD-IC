"""The relation path as one backend-neutral function.

``relation_forward`` computes, from the lattice H and the learnable tables, exactly the integer
arithmetic of the frozen contract:

    q, k, P   = Sat(RNE(H W 2^-s))                       (accord/evidence.py)
    s_ij      = RNE_sigma(q_i . k_j + b_ij)              (accord/certify.py)
    P_i       = reference Top-R of s_i., ties by tie rank (accord/certify.py)
    m_i       = Sat_wa( sum_{j in P_i} Q_msg(g_ij 2^kappa_ij B_beta_ij p_j) )
    dz_G      = Sat_32( Q_out( W_G ReLU( RNE( N^-1 sum_i m_i ) ) ) )   (accord/graph_int.py)

With ``protect_noise`` (training only) the path applies graph-aware quantization: a source token is
protected with a probability that grows with the number of destinations selecting it, and a protected
source sends its payload and its messages without rounding or saturation in that step, so that the tokens
many relations depend on are not always trained through quantization noise. Without it the path is the
contract's integer arithmetic, which is what inference, export and every equality test use.

Every destination is served at the maximum degree, or at the degree ``degrees`` gives it (0, 1, 2), as at run time.
The function is written against a small ``ops`` interface with two backends: ``NumpyOps`` (exact float64, no gradients; with integer tables it
reproduces the contract bit for bit, which tests/test_model_functional.py checks against the Python
reference) and ``TorchOps`` (accord/model/relation.py: the same arithmetic with straight-through
gradients for training). Float64 holds every intermediate exactly (the largest is below 2**53), so the
rounding is the contract's RNE and not an approximation of it.
"""
from __future__ import annotations

import numpy as np

from .spec import RelationSpec


class NumpyOps:
    """Exact float64 NumPy backend. With integer-valued tables every operation is the contract's."""
    differentiable = False

    def cast(self, x):
        return np.asarray(x, dtype=np.float64)

    const = cast

    def round(self, x):
        return np.round(x)                      # half to even: the contract's RNE

    def clamp(self, x, lo, hi):
        return np.clip(x, lo, hi)

    def relu(self, x):
        return np.maximum(x, 0.0)

    def pow2(self, k):
        return np.power(2.0, k)

    def einsum(self, eq, *xs):
        return np.einsum(eq, *xs)

    def topr_selection(self, key, scores, r, temperature):
        idx = np.argsort(-key, axis=-1, kind="stable")[..., :r]
        hard = np.zeros(key.shape, dtype=np.float64)
        np.put_along_axis(hard, idx, 1.0, axis=-1)
        return hard

    def basis_selection(self, logits):
        return np.eye(logits.shape[-1], dtype=np.float64)[logits.argmax(-1)]

    def detach(self, x):
        return x

    def step(self, x):
        return (np.asarray(x) > 0).astype(np.float64)


def quant(ops, w, bits: int):
    """Signed integer quantization with unit step: round(clamp(w))."""
    return ops.round(ops.clamp(w, -(1 << (bits - 1)), (1 << (bits - 1)) - 1))


def dense_rank(tie_rank) -> np.ndarray:
    """Rank 0..N-1 of every token in the contract's tie order (smaller tie_rank first)."""
    return np.argsort(np.argsort(np.asarray(tie_rank), kind="stable"), kind="stable")


def protect_probability(degree, spec: RelationSpec):
    """Probability that a source selected by ``degree`` destinations is protected in a training step:
    linear from ``protect_min`` at degree 0 to ``protect_max`` at degree N - 1."""
    return spec.protect_min + (spec.protect_max - spec.protect_min) * degree / float(spec.anchor.N - 1)


def relation_forward(ops, W: dict, H, spec: RelationSpec, tie_rank, protect_noise=None, degrees=None) -> dict:
    """Integer-faithful relation path for lattices H (B, N, D). ``W`` holds the latent tables Wq, Wk, Wp,
    bias, gate, kappa, beta_logits, Bmat, Wg (arrays or tensors; integer-valued ones are returned
    unchanged by the quantizers). Returns the intermediates and ``dz`` (B, ncls), the graph correction
    in the units of the base logits.

    degrees: None for the maximum degree everywhere, or (B, N) integers: the number of neighbours each destination is served with.

    protect_noise: None for the integer path, or uniform numbers in [0, 1) of shape (B, N): source j of
    frame b is protected when its number is below ``protect_probability`` of its selection count."""
    a, s = spec.anchor, spec
    N = a.N
    H = ops.cast(H)
    T = {k: ops.cast(v) for k, v in W.items()}

    Wq, Wk, Wp = (quant(ops, T[n], s.trunk_bits) for n in ("Wq", "Wk", "Wp"))
    xbar, pay = a.XBAR, 1 << (a.PAY_BITS - 1)
    q_pre = (H @ Wq) / float(1 << s.sq)
    k_pre = (H @ Wk) / float(1 << s.sk)
    p_pre = (H @ Wp) / float(1 << s.sp)
    q = ops.clamp(ops.round(q_pre), -xbar, xbar - 1)
    k = ops.clamp(ops.round(k_pre), -xbar, xbar - 1)
    P = ops.clamp(ops.round(p_pre), -pay, pay - 1)

    acc = ops.einsum("bid,bjd->bij", q, k) + ops.round(T["bias"])
    scores = ops.round(acc / float(1 << s.sigma)) if s.sigma else acc
    scores = scores - s.mask_value * ops.const(np.eye(N))          # a token is not its own candidate

    rank = ops.const((N - 1) - dense_rank(tie_rank))               # larger = earlier in the tie order
    key = scores * N + rank[None, None, :]                          # strictly orders every row
    if degrees is None:
        sel = ops.topr_selection(key, scores, s.topr, s.select_temperature)
    else:
        sel = sum(ops.cast(degrees == r)[..., None] * ops.topr_selection(key, scores, r, s.select_temperature) for r in range(1, s.topr + 1))

    gate = ops.round(ops.clamp(T["gate"], 0, (1 << (a.GATE_BITS - 1)) - 1))
    kappa = ops.round(ops.clamp(T["kappa"], 0, s.kappa_max))
    scale = gate * ops.pow2(kappa)
    Bm = quant(ops, T["Bmat"], a.BASIS_BITS)
    beta = ops.basis_selection(T["beta_logits"])                    # (N, N, NBASIS)
    Bp = ops.einsum("trc,bjc->bjtr", Bm, P)
    raw = ops.einsum("ijt,bjtr->bijr", beta, Bp)
    msg = ops.round(raw * scale[None, :, :, None] / float(1 << s.s_msg))

    degree = protect = None
    if protect_noise is not None:
        degree = ops.detach(sel).sum(1)                              # (B, N): destinations selecting each source
        protect = ops.step(protect_probability(degree, s) - ops.cast(protect_noise))          # 1 = protected
        Bp_full = ops.einsum("trc,bjc->bjtr", Bm, p_pre)             # payload before rounding and saturation
        raw_full = ops.einsum("ijt,bjtr->bijr", beta, Bp_full)
        msg_full = raw_full * scale[None, :, :, None] / float(1 << s.s_msg)                  # no Q_msg rounding
        pj = protect[:, None, :, None]
        msg = pj * msg_full + (1.0 - pj) * msg

    m_pre = ops.einsum("bij,bijr->bir", sel, msg)
    cap = 1 << (a.SHADOW_BITS - 1)
    m = ops.clamp(m_pre, -cap, cap - 1)                             # Sat to the shadow word
    pooled = ops.round(m.sum(1) / float(N))
    act = ops.relu(pooled)
    dz_pre = ops.einsum("bm,cm->bc", act, quant(ops, T["Wg"], s.wg_bits)) / float(1 << s.s_out)
    dz = ops.clamp(ops.round(dz_pre), -(1 << 31), (1 << 31) - 1)
    return dict(q=q, k=k, P=P, q_pre=q_pre, k_pre=k_pre, p_pre=p_pre, scores=scores, sel=sel, msg=msg, m_pre=m_pre, m=m,
                pooled=pooled, dz_pre=dz_pre, dz=dz, degree=degree, protect=protect)


def init_latents(rng: np.random.Generator, spec: RelationSpec, ncls: int) -> dict:
    """[choice] Initial latent tables (float64). Ranges are sized so that, for lattice values of a few tens,
    the trunk words, the scores and the graph correction are all well inside their formats."""
    a = spec.anchor
    u = lambda *shape, r: rng.uniform(-r, r, shape)   # noqa: E731
    return dict(
        Wq=u(a.D, a.DS, r=3.0), Wk=u(a.D, a.DS, r=3.0), Wp=u(a.D, a.DC, r=2.0),
        bias=np.zeros((a.N, a.N)),
        gate=np.full((a.N, a.N), float((1 << (a.GATE_BITS - 1)) // 2)),
        kappa=np.ones((a.N, a.N)),
        beta_logits=0.1 * rng.standard_normal((a.N, a.N, a.NBASIS)),
        Bmat=u(a.NBASIS, a.DM, a.DC, r=8.0),
        Wg=u(ncls, a.DM, r=4.0),
    )


def export_qparams(W: dict, spec: RelationSpec, tie, classes) -> dict:
    """The integer tables of a trained relation path, for accord.export.qparams (the values
    ``relation_forward`` used, taken through the same quantizers).

    tie: the tie order, either (source keys, coordinate keys) or one strict key per token (which becomes the
    source key, with the token index as coordinate). classes: the class tables, either a dict with
    ``gamma``, ``pi`` and ``tau`` or the candidate groups alone (one packet class and one service class)."""
    ops, a, s = NumpyOps(), spec.anchor, spec
    if isinstance(tie, tuple):
        tie_source, tie_coord = (np.asarray(t) for t in tie)
    else:
        tie_source, tie_coord = np.asarray(tie), np.arange(a.N)
    if not isinstance(classes, dict):
        classes = dict(gamma=np.asarray(classes), pi=np.zeros(a.N), tau=np.zeros(a.N))
    T = {k: np.asarray(v, dtype=np.float64) for k, v in W.items()}
    i64 = lambda x: np.asarray(x).astype(np.int64)   # noqa: E731
    return dict(
        Wq=i64(quant(ops, T["Wq"], s.trunk_bits)), Wk=i64(quant(ops, T["Wk"], s.trunk_bits)),
        Wp=i64(quant(ops, T["Wp"], s.trunk_bits)), bias=i64(np.round(T["bias"])),
        gate=i64(np.round(np.clip(T["gate"], 0, (1 << (a.GATE_BITS - 1)) - 1))),
        kappa=i64(np.round(np.clip(T["kappa"], 0, s.kappa_max))),
        beta=i64(T["beta_logits"].argmax(-1)), Bmat=i64(quant(ops, T["Bmat"], a.BASIS_BITS)),
        Wg=i64(quant(ops, T["Wg"], s.wg_bits)), tie_source=i64(tie_source), tie_coord=i64(tie_coord),
        gamma=i64(classes["gamma"]), pi=i64(classes["pi"]), tau=i64(classes["tau"]),
        sq=np.int64(s.sq), sk=np.int64(s.sk), sp=np.int64(s.sp), s_msg=np.int64(s.s_msg),
        s_out=np.int64(s.s_out), sigma=np.int64(s.sigma),
    )
