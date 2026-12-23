#!/usr/bin/env python3
"""Read the scatter points of the paper's Fig. 5(a) and 5(c) from the vector graphics of its PDF.

    python scripts/read_paper_fig5.py paper.pdf              # prints the values as JSON
    python scripts/read_paper_fig5.py paper.pdf --check      # compares them with the ledger

The paper prints the numbers of Fig. 5(b), (d) and (e) inside the figure, but panels (a) and (c) are
scatter plots. Their markers are vector shapes, so their positions can be read exactly: the script
finds the two axes boxes, calibrates each axis on its major ticks (the tick values are the labels
printed in the figure and are listed below), and converts the centre of every marker to data
coordinates. Marker shape gives the peer (circle ViG, square MobileViG, triangle GreedyViG, diamond
ClusterViG, plus: the reference build, star: the optimized build or the anchor) and fill colour the
task. The 48 co-designed points of panel (c) are drawn in grey without a task colour; they are
returned per (N, D) design point, which follows from the exact factorisation of their abscissas
into an N factor and a D factor. The values in ledger/paper_reported.json ("breadth" -> "fig5")
are this script's output, rounded.

Needs PyMuPDF (pip install pymupdf) and the paper's PDF (open access, doi:10.1145/3840404.3848358).
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

TASK_BY_COLOUR = {"#2a78d6": "CIFAR-10", "#eb6834": "CIFAR-100", "#1baf7a": "Imagenette-10", "#4a3aa7": "Tiny-ImageNet"}
TASKS = ["CIFAR-10", "CIFAR-100", "Imagenette-10", "Tiny-ImageNet"]
GREY_POINT = "#c7cacf"
# Major tick labels as printed in the figure, in increasing pixel order (x: left to right, y: top to bottom).
TICKS = {"a": {"x": [1, 2, 5, 10], "y": [1, 0.8, 0.6, 0.4], "xlog": True, "ylog": True},
         "c": {"x": [0.8, 1, 1.5, 2, 3], "y": [1, 0, -1], "xlog": True, "ylog": False}}
N_VALUES, D_VALUES = [16, 32, 64, 96], [64, 128, 256]


def _hex(c):
    return None if c is None else "#%02x%02x%02x" % tuple(int(round(255 * v)) for v in c)


def _fit(pix, val, log):
    """Least-squares line value = a + b * pixel (value in log10 for a log axis); returns (f, residual)."""
    v = [math.log10(x) for x in val] if log else list(val)
    n = len(pix)
    mp, mv = sum(pix) / n, sum(v) / n
    b = sum((p - mp) * (x - mv) for p, x in zip(pix, v)) / sum((p - mp) ** 2 for p in pix)
    a = mv - b * mp
    res = max(abs(a + b * p - x) for p, x in zip(pix, v))
    return (lambda p: 10 ** (a + b * p)) if log else (lambda p: a + b * p), res


def _shape(d):
    kinds = "".join(it[0] for it in d["items"])
    return {"cccccccc": "circle", "re": "square", "lll": "triangle", "llll": "diamond",
            "llllllllll": "star", "llllllllllll": "plus"}.get(kinds)


def _centre(d):
    r = d["rect"]
    if _shape(d) == "star":                       # centre of the five outer vertices
        pts = [it[1] for it in d["items"]][0::2]
        return sum(p.x for p in pts) / 5, sum(p.y for p in pts) / 5
    return r.x0 + r.width / 2, r.y0 + r.height / 2


def read(pdf: str) -> dict:
    import pymupdf
    doc = pymupdf.open(pdf)
    page = next(p for p in doc if p.search_for("(a) Composite plane") and p.search_for("Figure 5:"))
    top = page.search_for("(a) Composite plane")[0].y1
    bottom = page.search_for("Figure 5:")[0].y0
    dr = [d for d in page.get_drawings() if d["rect"].y0 > top and d["rect"].y1 < bottom]
    boxes = sorted((d["rect"] for d in dr if _shape(d) == "square" and _hex(d.get("fill")) == "#ffffff"
                    and d["rect"].width > 40 and d["rect"].height > 40), key=lambda r: r.x0)
    if len(boxes) != 5:
        raise SystemExit(f"expected the five axes boxes of panels (a)-(e), found {len(boxes)}")
    out = {}
    for name, box in (("a", boxes[0]), ("c", boxes[2])):
        spec = TICKS[name]
        ticks = [d["rect"] for d in dr if len(d["items"]) == 1 and d["items"][0][0] == "l"]
        xt = sorted(r.x0 for r in ticks if abs(r.y0 - box.y1) < 0.05 and abs(r.height - 2.2) < 0.05
                    and box.x0 - 0.5 < r.x0 < box.x1 + 0.5)
        yt = sorted(r.y0 for r in ticks if abs(r.x1 - box.x0) < 0.05 and abs(r.width - 2.2) < 0.05
                    and box.y0 - 0.5 < r.y0 < box.y1 + 0.5)
        if len(xt) != len(spec["x"]) or len(yt) != len(spec["y"]):
            raise SystemExit(f"panel ({name}): {len(xt)} x and {len(yt)} y major ticks, expected "
                             f"{len(spec['x'])} and {len(spec['y'])}")
        fx, rx = _fit(xt, spec["x"], spec["xlog"])
        fy, ry = _fit(yt, spec["y"], spec["ylog"])
        if max(rx, ry) > 2e-3:
            raise SystemExit(f"panel ({name}): tick positions do not fit the printed labels ({rx:.4f}, {ry:.4f})")
        marks = []
        for d in dr:
            r, shape, colour = d["rect"], _shape(d), _hex(d.get("fill"))
            if shape is None or colour in (None, "#ffffff") or r.width > 8:
                continue
            cx, cy = _centre(d)
            if box.x0 <= cx <= box.x1 and box.y0 <= cy <= box.y1:
                marks.append((shape, colour, fx(cx), fy(cy), cx))
        out[name] = marks
    doc.close()

    # ---------------------------------------------------------------- panel (a)
    peers = {"circle": "ViG", "square": "MobileViG", "triangle": "GreedyViG", "diamond": "ClusterViG"}
    a = {"reference_build": {}, "peers": {p: {} for p in peers.values()}}
    for shape, colour, x, y, _ in out["a"]:
        task = TASK_BY_COLOUR.get(colour)
        if task is None:                                   # legend markers (grey) and the optimized star
            continue
        if shape == "plus":
            a["reference_build"][task] = [round(x, 3), round(y, 3)]
        elif shape in peers:
            a["peers"][peers[shape]][task] = [round(x, 3), round(y, 3)]
    assert all(len(v) == 4 for v in a["peers"].values()) and len(a["reference_build"]) == 4, a

    # ---------------------------------------------------------------- panel (c)
    n_slice = {t: [] for t in TASKS}
    d_slice = {t: [] for t in TASKS}
    grey = []
    for shape, colour, x, y, cx in out["c"]:
        task = TASK_BY_COLOUR.get(colour)
        if colour == GREY_POINT and shape == "circle":
            grey.append((cx, x, y))
        elif task and shape == "circle":
            n_slice[task].append((x, y))
        elif task and shape == "square":
            d_slice[task].append((x, y))
    grey = [g for g in grey if g[2] > -0.9]              # the legend's grey dot sits below the data
    assert len(grey) == 48 and all(len(v) == 4 for v in n_slice.values()) and all(len(v) == 3 for v in d_slice.values())
    fN = [sum(sorted(n_slice[t])[i][0] for t in TASKS) / 4 for i in range(4)]       # AEDP / anchor along N
    fD = [sum(sorted(d_slice[t])[i][0] for t in TASKS) / 4 for i in range(3)]       # ... and along D
    points = []
    for ni, n in enumerate(N_VALUES):
        for di, dv in enumerate(D_VALUES):
            target = fN[ni] * fD[di]
            near = sorted(g for g in grey if abs(g[1] / target - 1) < 4e-3)
            if n == 32 and dv == 64:                      # shares its abscissa with the anchor: off the zero line
                near = [g for g in near if abs(g[2]) > 0.02]
            if n == 16 and dv == 128:
                near = [g for g in near if abs(g[2]) < 0.02]
            assert len(near) == 4, (n, dv, len(near))
            points.append({"N": n, "D": dv, "aedp_over_anchor": round(target, 3),
                           "top1_minus_anchor_pp": sorted(round(g[2], 3) + 0.0 for g in near)})
    c = {"aedp_over_anchor_N": dict(zip(map(str, N_VALUES), (round(v, 3) for v in fN))),
         "aedp_over_anchor_D": dict(zip(map(str, D_VALUES), (round(v, 3) for v in fD))),
         "top1_minus_anchor_pp_N_slice_D128": {t: [round(y, 3) + 0.0 for _, y in sorted(n_slice[t])] for t in TASKS},
         "top1_minus_anchor_pp_D_slice_N16": {t: [round(y, 3) + 0.0 for _, y in sorted(d_slice[t])] for t in TASKS},
         "all_48_points": points}
    return {"a_composite_plane": a, "c_codesigned": c}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf")
    ap.add_argument("--check", action="store_true", help="compare with ledger/paper_reported.json; exit 1 on a difference")
    a = ap.parse_args(argv)
    got = read(a.pdf)
    if not a.check:
        print(json.dumps(got, indent=1, ensure_ascii=False))
        return 0
    led = json.loads((ROOT / "ledger" / "paper_reported.json").read_text(encoding="utf-8"))["breadth"]["fig5"]
    bad = [k for k in got if json.dumps(got[k], sort_keys=True) != json.dumps(led[k], sort_keys=True)]
    print("ledger matches the PDF" if not bad else f"ledger differs from the PDF in: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
