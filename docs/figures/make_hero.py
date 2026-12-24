#!/usr/bin/env python3
"""The animated picture at the top of the README (docs/figures/hero.svg) and the preview image for links
(.github/social_preview.svg).

    python3 docs/figures/make_hero.py [--out DIR]

The score intervals are those of one destination of a synthetic frame, the one ``python -m accord`` shows, computed by
the integer reference when the picture is drawn. The four numbers below come from the ledgers. The animation is CSS
inside the SVG: a reader who prefers reduced motion, and any program that does not animate, sees its last state.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from accord.certify import bounds  # noqa: E402
from accord.demo import hls_test_contract  # noqa: E402
from accord.tour import interesting  # noqa: E402

W = 1200
LOOP = 14.0                                             # seconds of one round
SANS = "Inter, 'Segoe UI', 'Helvetica Neue', Helvetica, Arial, 'DejaVu Sans', sans-serif"
MONO = "'JetBrains Mono', Menlo, Consolas, 'DejaVu Sans Mono', monospace"
INK, MUTED, LINE = "#16181d", "#5b606b", "#d9dce3"
ORANGE, ORANGE_BG = "#c2571a", "#fff4ec"
TEAL, TEAL_BG = "#0b6b5d", "#ecf7f5"
BLUE, RED, GREY = "#2a78d6", "#b3122e", "#b9bec9"


def numbers() -> list[tuple[str, str, str]]:
    """What the picture says in figures, from the ledgers: (number, what it is, where it comes from)."""
    def ledger(name: str) -> dict:
        return json.loads((ROOT / "ledger" / f"{name}.json").read_text(encoding="utf-8"))
    paper, runs, path = ledger("paper_reported")["headline"], ledger("model_campaign")["full"], ledger("ultra96_overlay")["scenarios"]
    honest = [r for r in runs.values() if r["campaign"] == "honest"]
    assert all(r["events"]["identity"] == 0 for r in runs.values())
    neighbours = sum(r["rank_decisions"] for r in honest)
    image = path["burst"]["cycles_per_frame"]
    return [(f"{paper['q6_closure_pct']} %", "of the neighbour selections certified from 6 of 10 bits", "paper, measured"),
            (f"−{paper['edp_reduction_vs_matched_q10_pct']:.0f} %", "energy–delay product against 10-bit service at equal accuracy", "paper, measured"),
            ("0", f"wrong neighbours among {neighbours / 1e6:.0f} million the checker let through", "this repository, C++ model"),
            (f"{image / 1000:.1f}k", "clock cycles per image through the whole Ultra96-V2 overlay as RTL", "this repository, simulated")]


class Picture:
    def __init__(self, w: int, h: int, title: str, desc: str):
        self.w, self.h, self.title, self.desc = w, h, title, desc
        self.body: list[str] = []
        self.css: list[str] = []

    def add(self, s: str) -> None:
        self.body.append(s)

    def rect(self, x, y, w, h, fill, stroke="none", rx=8, sw=1.4, cls="") -> None:
        c = f' class="{cls}"' if cls else ""
        self.add(f'<rect{c} x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def text(self, x, y, s, size=15, color=INK, weight=400, anchor="start", mono=False, cls="") -> None:
        c = f' class="{cls}"' if cls else ""
        self.add(f'<text{c} x="{x:.1f}" y="{y:.1f}" font-family="{MONO if mono else SANS}" font-size="{size}" font-weight="{weight}" '
                 f'text-anchor="{anchor}" fill="{color}">{html.escape(s)}</text>')

    def line(self, x0, y0, x1, y1, color=LINE, sw=1.6, head=False) -> None:
        m = f' marker-end="url(#a{color[1:]})"' if head else ""
        self.add(f'<path d="M{x0:.1f},{y0:.1f} L{x1:.1f},{y1:.1f}" fill="none" stroke="{color}" stroke-width="{sw}"{m}/>')

    def show(self, name: str, *spans) -> str:
        """A class whose elements are visible during the given spans of the loop, in seconds, and fade at their ends."""
        stops = {0.0: 0, LOOP: 0}
        for a, b in spans:
            stops[max(a - 0.25, 0)] = 1 if a <= 0 else 0
            stops[a + 0.0] = 1
            stops[min(b, LOOP)] = 1
            if b < LOOP:
                stops[b + 0.25] = 0
            else:
                stops[LOOP] = 1
        self._keys(name, [(t, f"opacity:{v}") for t, v in sorted(stops.items())])
        return name

    def move(self, name: str, steps) -> str:
        """A class whose elements move: (second, dx, dy, opacity)."""
        self._keys(name, [(t, f"transform:translate({dx:.0f}px,{dy:.0f}px);opacity:{o}") for t, dx, dy, o in steps])
        return name

    def stretch(self, name: str, first: tuple, last: tuple, t0: float, t1: float) -> str:
        """A class that shows a rectangle drawn at ``last`` = (x, width) as if it were at ``first`` until t0."""
        sx = first[1] / last[1]
        m = f"transform:matrix({sx:.4f},0,0,1,{first[0] - sx * last[0]:.2f},0)"
        self._keys(name, [(0, m), (t0, m), (t1, "transform:none"), (LOOP, "transform:none")])
        return name

    def _keys(self, name: str, stops) -> None:
        frames = "".join(f"{100 * t / LOOP:.2f}%{{{css}}}" for t, css in stops)
        self.css.append(f"@keyframes k-{name}{{{frames}}}.{name}{{animation:k-{name} {LOOP:g}s linear infinite}}")

    def save(self, path: Path) -> None:
        heads = "".join(f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
                        f'<path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in (ORANGE, TEAL, MUTED))
        style = ("<style>" + "".join(self.css) + "@media (prefers-reduced-motion:reduce){*{animation:none!important}}</style>") if self.css else ""
        nl = "\n"
        path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
                        f'role="img" aria-labelledby="t d">\n<title id="t">{html.escape(self.title)}</title>\n<desc id="d">{html.escape(self.desc)}</desc>\n'
                        f'<defs>{heads}</defs>\n{style}\n{nl.join(self.body)}\n</svg>\n', encoding="utf-8")


def example() -> dict:
    """The destination of the tour: its candidates with their intervals before and after the extra bit planes."""
    c = hls_test_contract()
    _, _, _, i, p, r = interesting(c, 7)
    a, cand = c.a, c.cand(i)
    L0, U0 = bounds(p.q, p.K, p.bias, 0, np.zeros(a.NCAND, dtype=np.int64), a.DB, c.sigma)
    L1, U1 = bounds(p.q, p.K, p.bias, r.tq, r.tc, a.DB, c.sigma)
    lead = sorted(range(a.NCAND), key=lambda s: -(int(L0[s]) + int(U0[s])))
    members = {int(m) for m in r.members}
    show = lead[:5]
    worst0, worst1 = min(int(L0[m]) for m in lead[:2]), min(int(L1[m]) for m in members)
    rows = [dict(token=int(cand[s]), first=(int(L0[s]), int(U0[s])), last=(int(L1[s]), int(U1[s])), member=s in members,
                 open=s not in lead[:2] and int(U0[s]) >= worst0, open_after=s not in members and int(U1[s]) >= worst1) for s in show]
    assert not any(x["open_after"] for x in rows) and any(x["open"] for x in rows)
    return dict(dest=i, rows=rows, planes=int(r.tq) + int(np.sum(r.tc)), pool=a.NCAND)


def hero() -> Picture:
    ex = example()
    P = Picture(W, 506, "ACCORD-IC: a fast path proposes, a small checker decides",
                "Left, the score intervals of five candidate neighbours. With 6 of 10 bits read two of them could still overtake "
                "the leading two. After a few more bit planes the leading two are certain. Right, the claim travels from the "
                "untrusted fast path to the independent checker, which computes it again and grants it, and to the one atomic "
                "Commit; a forged claim stops at the checker. Below, four numbers.")
    P.rect(1, 1, W - 2, 504, "#ffffff", LINE, rx=16)
    # ---- left: the intervals
    x0, x1 = 176, 556
    lo = min(min(r["first"][0], r["last"][0]) for r in ex["rows"])
    hi = max(max(r["first"][1], r["last"][1]) for r in ex["rows"])
    at = lambda v: x0 + (v - lo) * (x1 - x0) / (hi - lo)
    P.text(36, 48, f"Which 2 of its {ex['pool']} neighbours does token {ex['dest']} need?", size=22, weight=650)
    A, B = (0.0, 4.0), (5.2, LOOP)
    before, after = P.show("before", A), P.show("after", B)
    P.text(36, 77, "6 of 10 bits read: every score is an interval, and two more could still win", size=15, color=MUTED, cls="before", weight=400)
    P.text(36, 77, f"{ex['planes']} more bit planes, where they help most: certain, whatever the unread bits are", size=15, color=TEAL, weight=600, cls="after")
    # without animation both lines would be drawn: the first one is hidden in the resting state
    P.css.insert(0, ".before{opacity:0}")
    for k, r in enumerate(ex["rows"]):
        y = 104 + k * 41
        col = TEAL if r["member"] else GREY
        P.text(36, y + 18, f"token {r['token']}", size=15, color=INK if r["member"] else MUTED, weight=600 if r["member"] else 400)
        P.line(x0 - 8, y + 13, x1 + 8, y + 13, color="#eceef2", sw=1.2)
        f, l = ((at(v[0]), at(v[1]) - at(v[0])) for v in (r["first"], r["last"]))
        P.rect(l[0], y + 4, l[1], 18, col, rx=3, cls=P.stretch(f"bar{k}", f, l, 4.0, 5.2))
        P.text(x1 + 26, y + 18, "leads", size=14, color=TEAL, weight=600) if r["member"] else None
        if not r["member"]:
            P.text(x1 + 26, y + 18, "could still win" if r["open"] else "out", size=14, color=RED if r["open"] else MUTED, weight=600 if r["open"] else 400, cls="before")
            P.text(x1 + 26, y + 18, "out", size=14, color=MUTED, cls="after")
    # ---- right: who decides
    X, w = 742, 422
    boxes = [(28, 78, ORANGE, ORANGE_BG, "Fast path", "untrusted", "reads 6 bits, asks for more only where it must"),
             (146, 78, TEAL, TEAL_BG, "Checker", "trusted, small", "computes every claim again; it alone can grant"),
             (264, 54, TEAL, TEAL_BG, "Commit", "once per frame", "")]
    for y, h, col, bg, name, tag, what in boxes:
        P.rect(X, y, w, h, bg, col, rx=10, sw=1.8)
        P.text(X + 18, y + 31, name, size=18, weight=650, color=col)
        P.text(X + w - 18, y + 31, tag, size=14, color=MUTED, anchor="end")
        if what:
            P.text(X + 18, y + 57, what, size=14.5, color=INK)
    P.text(X + 112, 264 + 32, "correction, or base result", size=14.5, color=INK)
    P.line(X + 60, 106, X + 60, 144, color=ORANGE, sw=2, head=True)
    P.line(X + 60, 224, X + 60, 262, color=TEAL, sw=2, head=True)
    # the honest claim: down to the checker, granted, on to the commit
    P.move("claim", [(0, 0, 0, 0), (5.6, 0, 0, 0), (5.8, 0, 0, 1), (6.8, 0, 38, 1), (7.0, 0, 38, 0), (LOOP, 0, 38, 0)])
    P.move("grant", [(0, 0, 0, 0), (7.6, 0, 0, 0), (7.8, 0, 0, 1), (8.8, 0, 38, 1), (9.0, 0, 38, 0), (LOOP, 0, 38, 0)])
    P.css.insert(0, ".claim,.grant,.lie{opacity:0}")
    P.add(f'<circle class="claim" cx="{X + 60}" cy="106" r="7" fill="{ORANGE}"/>')
    P.add(f'<circle class="grant" cx="{X + 60}" cy="224" r="7" fill="{TEAL}"/>')
    P.text(X + 84, 130, "claim", size=14, color=ORANGE, weight=600)
    P.text(X + 84, 248, "granted", size=14, color=TEAL, weight=600, cls=P.show("ok", (7.6, LOOP)))
    # a forged one stops at the checker
    P.move("lie", [(0, 0, 0, 0), (9.6, 0, 0, 0), (9.8, 0, 0, 1), (10.8, 0, 38, 1), (LOOP - 0.4, 0, 38, 1), (LOOP, 0, 38, 0)])
    P.line(X + 250, 106, X + 250, 144, color="#e8b9c2", sw=2)
    P.add(f'<circle class="lie" cx="{X + 250}" cy="106" r="7" fill="{RED}"/>')
    P.text(X + 272, 130, "forged claim", size=14, color=RED, weight=600)
    P.text(X + 250, 248, "refused", size=14, color=RED, weight=600, anchor="middle", cls=P.show("no", (10.8, LOOP)))
    # ---- numbers
    top = 344
    P.line(28, top, W - 28, top)
    cw = (W - 56) / 4
    for k, (big, what, src) in enumerate(numbers()):
        x = 36 + k * cw
        if k:
            P.line(x - 16, top + 22, x - 16, 480)
        P.text(x, top + 56, big, size=34, weight=700)
        row, y = "", top + 82
        for word in what.split(" ") + [None]:
            if word is None or len(row) + len(word) > 33:
                P.text(x, y, row, size=14.5, color=INK)
                row, y = word or "", y + 19
            else:
                row = f"{row} {word}".strip()
        P.text(x, 480, src, size=13, color=MUTED)
    return P


def social_preview() -> Picture:
    """1280 x 640, the size GitHub asks for. The PNG next to it is the one to upload (repository settings, social preview):
    rsvg-convert .github/social_preview.svg -o .github/social_preview.png"""
    ex = example()
    P = Picture(1280, 640, "ACCORD-IC", "Preview image for links to the repository")
    P.rect(0, 0, 1280, 640, "#ffffff", rx=0)
    P.rect(0, 0, 18, 640, TEAL, rx=0)
    P.text(84, 150, "ACCORD-IC", size=84, weight=750)
    P.text(86, 214, "Low-bit graph inference on an FPGA:", size=34, color=INK, weight=500)
    P.text(86, 260, "a fast path proposes, a small checker decides", size=34, color=TEAL, weight=600)
    lo = min(r["last"][0] for r in ex["rows"])
    hi = max(r["last"][1] for r in ex["rows"])
    for k, r in enumerate(ex["rows"]):
        y = 320 + k * 34
        a, b = (86 + (v - lo) * 520 / (hi - lo) for v in r["last"])
        P.line(86, y + 11, 606, y + 11, color="#eceef2", sw=1.4)
        P.rect(a, y, b - a, 22, TEAL if r["member"] else GREY, rx=4)
    for k, (big, what, _) in enumerate(numbers()):
        x, y = 700 + (k % 2) * 280, 356 + (k // 2) * 116
        P.text(x, y, big, size=44, weight=700)
        row, yy = "", y + 26
        for word in what.split(" ") + [None]:
            if word is None or len(row) + len(word) > 34:
                P.text(x, yy, row, size=15.5, color=MUTED)
                row, yy = word or "", yy + 20
            else:
                row = f"{row} {word}".strip()
    P.line(86, 556, 1194, 556)
    P.text(86, 596, "Python reference · C++ for HLS · RTL for the Ultra96-V2 on your laptop · proofs", size=22, color=INK, weight=500)
    P.text(1194, 596, "ASP-DAC 2027 · MIT", size=22, color=MUTED, anchor="end")
    return P


FIGURES = {"hero": (hero, HERE), "social_preview": (social_preview, ROOT / ".github")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=None, help="write both files into this directory")
    args = ap.parse_args(argv)
    for name, (draw, place) in FIGURES.items():
        place = args.out or place
        place.mkdir(parents=True, exist_ok=True)
        draw().save(place / f"{name}.svg")
        print(f"wrote {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
