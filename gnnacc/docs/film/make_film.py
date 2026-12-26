#!/usr/bin/env python3
"""The film of GNNACC: one call of the kernel on a small graph, step by step.

    python3 gnnacc/docs/film/make_film.py [--out DIR]

A step is one turn of a loop the kernel pipelines with II = 1: a clock at best. The steps and their order are those of
gnnacc/hls/gnnacc_gcn_qbits_channels.cpp (project_tile_dense, then aggregate_tile), the numbers those of the bit-exact model
gnnacc/pynq/gnnacc_ref.py, and the script stops if its running sums do not end in the output of the model. It is not a recording of
hardware, as the films of docs/clock are.

The example: the 16 tokens of the digit that goes through docs/clock, each with the first 16 of its 128 numbers; the two neighbours
ACCORD-IC grants each token; weights from its trunk; and as the weight of an edge the softmax of the two scores, in 1/127.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for place in (ROOT, ROOT / "docs" / "clock", ROOT / "gnnacc" / "pynq"):
    sys.path.insert(0, str(place))

import gnnacc_ref as model  # noqa: E402
from film import BASE, BASE_BG, BG, FAST, FAST_BG, INK, LINE, MARK, PANEL, PEN, SOFT, TRUST, TRUST_BG, Film, group, mix, png, signs  # noqa: E402

N = LANES = 16


def example() -> dict:
    """X, W and the graph of the film, and everything the two loops of the kernel go through."""
    import record
    from accord.certify import scores
    from accord.demo import Digits
    net = Digits()
    ref = record.Reference(net, record.IMAGE)
    X = np.asarray(ref.lattice).reshape(N, -1)[:, :LANES].astype(np.int64)
    W = np.asarray(ref.c.Wq)[:LANES, :LANES].T.astype(np.int64)
    rows, cols, vals = [0], [], []
    for i in range(N):
        pool = ref.pool[i]
        s = scores(ref.ev.q[i], ref.ev.k[pool], ref.c.bias[i, pool], 0)
        near = sorted(ref.members[i])
        a, b = (int(s[pool.index(j)]) for j in near)
        first = round(127 / (1 + math.exp((b - a) / 2 ** 17)))
        cols += near
        vals += [first, 127 - first]
        rows.append(len(cols))
    x, w, a = model.clamp_q(X, 8), model.clamp_q(W, 8), model.clamp_q(np.array(vals), 8)
    project = (x[:, None, :] * w[None]).cumsum(axis=2)                        # [node, lane, step]
    H = project[:, :, -1]
    gather = []                                                               # after every edge: the sums of the 16 lanes
    for i in range(N):
        acc = np.zeros(LANES, dtype=np.int64)
        for e in range(rows[i], rows[i + 1]):
            acc = acc + a[e] * H[cols[e]]
            gather.append(acc)
    Y = np.array([gather[rows[i + 1] - 1] for i in range(N)])
    # ---- the same through the model of the whole kernel, with its status words
    out = np.zeros(N * LANES, dtype=np.int32)
    status = model.GNNACCModel(model.Build(qbits=8)).call(
        load_w=1, load_adj=1, profile_enable=1, num_nodes=N, num_edges=len(cols), f_in=LANES, f_out=LANES, x_stride=LANES, w_stride=LANES, out_stride=LANES,
        row_ptr=np.array(rows, dtype=np.int32), col_idx=np.array(cols, dtype=np.int32), adj_val=np.array(vals, dtype=np.int8),
        x_dense=X.astype(np.int8).reshape(-1), W=W.astype(np.int8).reshape(-1), out=out)
    assert status[0] == model.ST_SUCCESS and np.array_equal(out.reshape(N, LANES), Y), "the sums of the film are not the output of the kernel's model"
    assert list(status[4:7]) == [1, N * LANES, len(cols)], "the steps of the film are not those the kernel counts"
    picture = [[tuple(int(v) for v in p) for p in row] for row in net.images[record.IMAGE]]
    return {"X": X.tolist(), "W": W.tolist(), "rows": rows, "cols": cols, "vals": vals, "project": project.tolist(), "H": H.tolist(),
            "gather": [g.tolist() for g in gather], "Y": Y.tolist(), "picture": picture, "steps": [int(v) for v in status[4:7]]}


def tile() -> Film:
    d = example()
    edges = len(d["cols"])
    # ---- what each picture shows: node 0 step by step, then a node per picture, then an edge per picture
    slow = [("one", 0, k) for k in range(LANES)]
    plan = [slow[0]] + slow + [("node", i, LANES - 1) for i in range(1, N)] + [("edge", next(i for i in range(N) if e < d["rows"][i + 1]), e) for e in range(edges)] + [("end", N - 1, edges - 1)] * 7
    n = len(plan)
    done = {"one": lambda i, k: k + 1, "node": lambda i, k: (i + 1) * LANES, "edge": lambda i, e: N * LANES + e + 1, "end": lambda i, e: N * LANES + edges}
    steps = [0] + [done[w](i, k) for w, i, k in plan[1:]]
    F = Film("tile", 884, n, 0.45, "One tile of GNNACC, step by step",
             "Sixteen lanes multiply one number of X with sixteen weights in every step and fill a memory, a column per node. Then a second engine walks along the edges of a graph, "
             "multiplies the column of each neighbour by the weight of the edge, adds, and writes a column of the result.", rest=n - 1, enter=3)
    F.frame("GNNACC: one tile, two engines", "Y = A · (X · Wᵀ) on a small graph: the 16 tokens of the 2, and the two neighbours of each", steps, what="step")
    first = lambda test: next(f for f, p in enumerate(plan) if test(*p))                                  # noqa: E731
    ready = [first(lambda w, i, k, t=t: (w == "one" and t == 0 and k == LANES - 1) or (w == "node" and i == t)) for t in range(N)]     # column t of h_tile is written
    begin = first(lambda w, i, k: w == "edge")
    wrote = [first(lambda w, i, e, t=t: w == "edge" and e == d["rows"][t + 1] - 1) for t in range(N)]
    c, m = 17, 17 * 16
    top, low = 100, 446
    lane = lambda y0, j: y0 + 46 + j * c                                                                  # noqa: E731

    def matrix(x, y, values, reach, plus, minus, cls=None):
        """16 x 16 cells; ``cls(row, column)`` says when a cell is there."""
        F.rect(x - 1, y - 1, m + 2, m + 2, BG, LINE, rx=3, sw=1)
        for r in range(16):
            for q in range(16):
                F.rect(x + q * c + .5, y + r * c + .5, c - 1, c - 1, signs(values[r][q], reach, plus, minus), rx=1.5, cls=cls(r, q) if cls else "")
    # ---------------------------------------------------------------- X
    F.rect(24, top, 304, 334, PANEL, LINE, rx=12)
    F.head(40, top + 29, "X", "from memory, a number per step")
    reach = max(abs(v) for r in d["X"] for v in r)
    matrix(40, top + 46, d["X"], reach, BASE, FAST)
    F.open(F.move([(0, (i if w in ("one", "node") else N - 1) * c) for w, i, _ in plan], ease=.4, opacity=[1 if f < begin else 0 for f in range(n)]), at=(40, top + 46))
    F.rect(-1.5, -1.5, m + 3, c + 3, "none", PEN, rx=3, sw=2.4)
    F.close()
    F.open(F.move([(k * c if w == "one" else 0, 0) for w, i, k in plan], ease=.4, opacity=[1 if w == "one" else 0 for w, *_ in plan]), at=(40, top + 46))
    F.rect(-1, -1, c + 2, c + 2, "none", INK, rx=2, sw=2.6)
    F.close()
    # ---------------------------------------------------------------- the weights
    F.rect(340, top, 304, 334, PANEL, LINE, rx=12)
    F.head(356, top + 29, "W", "on the chip: a bank per row")
    matrix(356, top + 46, d["W"], 7, BASE, FAST)
    F.open(F.move([(k * c if w == "one" else 0, 0) for w, i, k in plan], ease=.4, opacity=[1 if w == "one" else 0 for w, *_ in plan]), at=(356, top + 46))
    F.rect(-1.5, -1.5, c + 3, m + 3, "none", INK, rx=3, sw=2.6)
    F.close()
    # ---------------------------------------------------------------- the first engine
    F.rect(656, top, 208, 334, BASE_BG, mix(BASE_BG, BASE, .4), rx=12)
    F.head(672, top + 29, "16 lanes", "", BASE)
    F.roll(848, top + 30, [(f"x = {group(d['X'][i][k])}", INK) if w == "one" else ("16 steps", SOFT) if w == "node" else "" for w, i, k in plan], size=16, weight=650, anchor="end")
    span = max(abs(v) for node in d["project"][:1] for ln in node for v in ln)
    span = max(span, max(abs(v) for r in d["H"] for v in r))
    for j in range(LANES):
        y = lane(top, j)
        F.roll(690, y + 13.5, [group(d["W"][j][k]) if w == "one" else "" for w, i, k in plan], size=13.5, color=SOFT, anchor="end")
        F.path(f"M745,{y + 1} v{c - 2}", color=mix(BASE_BG, BASE, .45), sw=1)
        sums = [0 if f == 0 else d["project"][i][j][k] if w in ("one", "node") else 0 for f, (w, i, k) in enumerate(plan)]
        F.open(at=(745, y + 3))
        F.rect(0, 0, 44, c - 6, BASE, rx=1.5, cls=F.bar([v / span for v in sums], ease=.4))
        F.close()
        F.roll(852, y + 13.5, [group(v) if f and w in ("one", "node") else "" for f, (v, (w, *_)) in enumerate(zip(sums, plan))], size=13.5, weight=600, anchor="end")
    # ---------------------------------------------------------------- the memory between the engines
    F.rect(876, top, 300, 334, PANEL, LINE, rx=12)
    F.head(890, top + 29, "H", "on the chip: a column per node")
    far = max(abs(v) for r in d["H"] for v in r)
    turned = [[d["H"][q][r] for q in range(N)] for r in range(LANES)]
    shown = [F.show((ready[q] + (1 if q == 0 else 0), n), fade=.6) for q in range(N)]
    matrix(890, top + 46, turned, far, BASE, FAST, lambda r, q: shown[q])
    F.open(F.move([((d["cols"][k] if w == "edge" else 0) * c, 0) for w, i, k in plan], ease=.35, opacity=[1 if w == "edge" else 0 for w, *_ in plan]), at=(890, top + 46))
    F.rect(-1.5, -1.5, c + 3, m + 3, "none", PEN, rx=3, sw=2.8)
    F.close()
    # ---------------------------------------------------------------- the graph
    F.rect(24, low, 304, 334, TRUST_BG, mix(TRUST_BG, TRUST, .4), rx=12)
    F.head(40, low + 29, "A", "on the chip: who listens to whom", TRUST)
    pale = [[tuple(255 - (255 - v) * 30 // 100 for v in p) for p in r] for r in d["picture"]]
    F.rect(39, low + 45, m + 2, m + 2, BG, LINE, rx=3, sw=1)
    F.picture(40, low + 46, m, png(pale))
    at = lambda t: (40 + (t % 4 + .5) * m / 4, low + 46 + (t // 4 + .5) * m / 4)                         # noqa: E731
    for e, j in enumerate(d["cols"]):
        i = next(i for i in range(N) if e < d["rows"][i + 1])
        (xa, ya), (xb, yb) = at(j), at(i)
        F.path(f"M{xa:.1f},{ya:.1f} L{xb:.1f},{yb:.1f}", color=mix(TRUST_BG, TRUST, .45), sw=1.6)
        F.path(f"M{xa:.1f},{ya:.1f} L{xb:.1f},{yb:.1f}", color=PEN, sw=4.5, cls=F.show(*[(f, f + 1) for f, p in enumerate(plan) if p[0] == "edge" and p[2] == e]))
    for t in range(N):
        x, y = at(t)
        F.circle(x, y, 13, BG, stroke=TRUST, sw=1.8)
        spans = [(f, f + 1) for f, (w, i, e) in enumerate(plan) if w == "edge" and i == t]
        F.circle(x, y, 13, TRUST, cls=F.show(*spans))
        near = [(f, f + 1) for f, (w, i, e) in enumerate(plan) if w == "edge" and d["cols"][e] == t]
        if near:
            F.circle(x, y, 13, MARK, stroke=PEN, sw=2, cls=F.show(*near))
        F.text(x, y + 5, t, size=14, weight=600, anchor="middle")
        F.text(x, y + 5, t, size=14, weight=600, anchor="middle", color=BG, cls=F.show(*spans))
    # ---------------------------------------------------------------- the second engine, from right to left
    F.rect(656, low, 520, 334, FAST_BG, mix(FAST_BG, FAST, .4), rx=12)
    F.head(672, low + 29, "16 lanes", "", FAST)
    say = [f"node {i} listens to {d['cols'][k]}, weight {d['vals'][k]}" if w == "edge" else "" for w, i, k in plan]
    F.roll(1160, low + 30, say, size=16, weight=650, anchor="end", mono=False)
    for f0, f1, words in ((0, begin, "waits for H"), (n - 7, n, "done")):
        F.text(1160, low + 29, words, size=16, color=SOFT, anchor="end", cls=F.show((f0, f1)))
    wide = max(abs(v) for g in d["gather"] for v in g)
    for j in range(LANES):
        y = lane(low, j)
        F.roll(1138, y + 13.5, [group(d["H"][d["cols"][k]][j]) if w == "edge" else "" for w, i, k in plan], size=13.5, color=SOFT, anchor="end")
        F.path(f"M880,{y + 1} v{c - 2}", color=mix(FAST_BG, FAST, .45), sw=1)
        sums = [d["gather"][k][j] if w == "edge" else 0 for w, i, k in plan]
        F.open(at=(880, y + 3))
        F.rect(0, 0, 104, c - 6, FAST, rx=1.5, cls=F.bar([v / wide for v in sums], ease=.4))
        F.close()
        F.roll(756, y + 13.5, [group(v) if w == "edge" else "" for v, (w, *_) in zip(sums, plan)], size=13.5, weight=600, anchor="end")
    F.roll(1066, low + 46 + m / 2 + 9, [f"× {d['vals'][k]}" if w == "edge" else "" for w, i, k in plan], size=25, weight=700, anchor="end", color=FAST)
    # a column on its way from the memory into the engine
    way = [f for f, p in enumerate(plan) if p[0] == "edge"]
    F.open(F.show((way[0], way[-1] + 1)), at=(1144, low + 46))
    for j in range(LANES):
        tint = [signs(d["H"][d["cols"][k]][j], far, BASE, FAST) if w == "edge" else "#ffffff" for w, i, k in plan]
        F.rect(.5, j * c + .5, c - 1, c - 1, "#ffffff", rx=1.5, cls=F.keys([f"fill:{v}" for v in tint]))
    F.rect(-1.5, -1.5, c + 3, m + 3, "none", PEN, rx=3, sw=2.8)
    F.close()
    # ---------------------------------------------------------------- Y
    F.rect(340, low, 304, 334, PANEL, LINE, rx=12)
    F.head(356, low + 29, "Y", "to memory, a column per node")
    wideY = max(abs(v) for r in d["Y"] for v in r)
    result = [F.show((min(wrote[q] + 1, n - 1), n), fade=.6) for q in range(N)]
    matrix(356, low + 46, [[d["Y"][q][r] for q in range(N)] for r in range(LANES)], wideY, BASE, FAST, lambda r, q: result[q])
    # ---------------------------------------------------------------- the words on the wires between the panels
    for f0, f1, x, y, dx, dy in ((1, begin, 330, top + 182, 8, 0), (1, begin, 646, top + 182, 8, 0), (1, begin, 866, top + 182, 8, 0), (begin, begin + edges, 1152, top + 336, 0, 8),
                                 (begin, begin + edges, 654, low + 182, -8, 0)):
        F.open(F.show((f0, f1)), at=(x, y))
        F.circle(0, 0, 4, INK, cls=F.beat(dx, dy))
        F.close()
    F.captions([(0, "Weights and graph are on the chip, X comes from memory. In every step one number of X meets the 16 weights of its column: 16 products, one per lane."),
                (8, "Each lane adds up its own products. The bars are the running sums of node 0: how strongly it answers to each of 16 patterns."),
                (ready[0] + 1, "After 16 steps node 0 is done, and its 16 sums go into the memory H as one column. The film shows a node per picture now, 16 steps each."),
                (begin, "The second engine walks along the edges, one per step. Node 0 listens to nodes 6 and 9: it takes their columns of H, times the weight of the edge."),
                (begin + 10, "Two edges, two steps, and a column of Y is complete. It is clipped to 32 bits and written. A node with more neighbours takes more steps."),
                (n - 7, f"{d['steps'][1]} steps for the nodes, {d['steps'][2]} for the edges: the kernel counts them in its status words. A layer with more than 16 outputs begins the next tile here.")])
    return F


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=HERE)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    F = tile()
    path = F.save(a.out)
    print(f"wrote {path.name}, {F.n} pictures, {F.n * F.dt:.0f} s, {path.stat().st_size / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
