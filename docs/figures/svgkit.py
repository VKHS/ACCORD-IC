"""Small SVG toolkit for the block diagrams in docs/figures (make_diagrams.py).

Diagrams are written as SVG by hand so that text stays text and the files are reproducible byte for
byte. Text widths are measured with matplotlib's DejaVu Sans metrics, and every box checks that its
text fits: a label that does not fit raises ``Overflow`` instead of spilling over.

Canvas 960 px wide; text 16.5 / 14.5 / 13 px (at a 7.2 in page width: 8.9 / 7.8 / 7.0 pt).
Colours keep one meaning in every diagram:

    blue    PS, software, the host driver
    grey    the Stable Base Engine path (the ordinary classifier)
    orange  speculative, untrusted work (the sidecar: trunk, proposal, CA-ARCS)
    teal    the trusted side (checker, GCT, replay, shadow state, Commit)
    purple  the frozen contract and the data generated from it
    red     refusals, rejections and fail-closed exits only
    yellow  power and energy on a supply rail (one figure)

Every diagram has an opaque white background so it reads the same on a light or a dark page.
"""
from __future__ import annotations

import html
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from matplotlib.font_manager import FontProperties
from matplotlib.textpath import TextToPath

W = 960
F_TITLE, F_BODY, F_SMALL = 16.5, 14.5, 13.0
SANS = "DejaVu Sans, Verdana, Geneva, sans-serif"
MONO = "DejaVu Sans Mono, Menlo, Consolas, monospace"
INK, MUTED = "#1A1A1A", "#4D4D4D"
C = {  # fill, stroke
    "ps": ("#DCEAF7", "#1F5A96"), "ps_bg": ("#F3F8FD", "#1F5A96"),
    "base": ("#EDEDED", "#4D4D4D"), "base_bg": ("#F7F7F7", "#4D4D4D"),
    "spec": ("#FCE6CC", "#8F4A00"), "spec_bg": ("#FFF8F0", "#8F4A00"),
    "trust": ("#D8EFEA", "#0B6155"), "trust_bg": ("#F1FAF8", "#0B6155"),
    "con": ("#ECE4F4", "#5B3A8E"), "con_bg": ("#F8F5FB", "#5B3A8E"),
    "err": ("#FBE6EA", "#B3122E"), "ok": ("#FFFFFF", "#1A1A1A"),
    "white": ("#FFFFFF", "#4D4D4D"), "note": ("#FFFFFF", "#9A9A9A"),
}
ARROW = {"ps": "#1F5A96", "base": "#4D4D4D", "spec": "#8F4A00", "trust": "#0B6155", "con": "#5B3A8E",
         "ink": "#1A1A1A", "err": "#B3122E", "muted": "#6B6B6B"}

_t2p = TextToPath()
_props: dict = {}


def text_width(s: str, size: float, mono: bool = False, bold: bool = False) -> float:
    key = (size, mono, bold)
    if key not in _props:
        _props[key] = FontProperties(family="DejaVu Sans Mono" if mono else "DejaVu Sans", size=size,
                                     weight="bold" if bold else "normal")
    w, _, _ = _t2p.get_text_width_height_descent(s, _props[key], ismath=False)
    return w


class Overflow(ValueError):
    pass


LAX = False                                      # print what does not fit instead of stopping there, while drawing


def _overflow(what: str) -> None:
    if not LAX:
        raise Overflow(what)
    print("does not fit:", what)


class SVG:
    def __init__(self, width: int, height: int, title: str, desc: str):
        self.w, self.h = width, height
        self.items: List[str] = []
        self.title, self.desc = title, desc
        self.colors_used = set()

    # -------------------------------------------------------------- primitives
    def rect(self, x, y, w, h, kind="white", rx=6, sw=1.4, dash=None, fill=None, stroke=None):
        f, s = C[kind]
        f, s = fill or f, stroke or s
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.items.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" '
                          f'fill="{f}" stroke="{s}" stroke-width="{sw}"{d}/>')

    def text(self, x, y, s, size=F_BODY, anchor="start", bold=False, color=INK, mono=False, italic=False,
             within: Optional[Tuple[float, float]] = None):
        """Text at baseline y. within=(x0, x1) raises Overflow if the text leaves that span."""
        fam = MONO if mono else SANS
        w = text_width(s, size, mono, bold)
        x0 = {"start": x, "middle": x - w / 2, "end": x - w}[anchor]
        if within is not None and (x0 < within[0] - 0.5 or x0 + w > within[1] + 0.5):
            _overflow(f"text '{s}' ({x0:.0f}..{x0 + w:.0f}) leaves {within}")
        if x0 < -0.5 or x0 + w > self.w + 0.5:
            _overflow(f"text '{s}' ({x0:.0f}..{x0 + w:.0f}) leaves the canvas")
        st = (' font-weight="bold"' if bold else "") + (' font-style="italic"' if italic else "")
        self.items.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{fam}" font-size="{size}" '
                          f'text-anchor="{anchor}" fill="{color}" xml:space="preserve" '
                          f'style="white-space:pre"{st}>{html.escape(s)}</text>')
        return w

    def line(self, pts, color=INK, sw=1.4, dash=None, head=True, tail=False):
        d = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(pts))
        cid = color.strip("#")
        self.colors_used.add(color)
        mk = (f' marker-end="url(#ah{cid})"' if head else "") + (f' marker-start="url(#at{cid})"' if tail else "")
        ds = f' stroke-dasharray="{dash}"' if dash else ""
        self.items.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{ds}{mk}/>')

    def polygon(self, pts, fill, stroke, sw=1.4, dash=None):
        p = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        ds = f' stroke-dasharray="{dash}"' if dash else ""
        self.items.append(f'<polygon points="{p}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{ds}/>')

    def circle(self, cx, cy, r, fill, stroke, sw=1.4):
        self.items.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{fill}" stroke="{stroke}" '
                          f'stroke-width="{sw}"/>')

    def raw(self, s: str):
        self.items.append(s)

    # -------------------------------------------------------------- composites
    def box(self, x, y, w, h, title=None, lines: Sequence = (), kind="white", align="center", size=F_BODY,
            title_size=None, mono_lines=False, dash=None, pad=10, valign="middle", rx=6, sw=1.4,
            title_bold=True, leading=1.32, color=INK, title_color=None):
        """A rectangle with an optional bold title and body lines. Lines may be (text, dict(opts)).
        Raises Overflow if any text is wider than the box or the rows are taller than it."""
        self.rect(x, y, w, h, kind=kind, dash=dash, rx=rx, sw=sw)
        ts = title_size or size
        rows = []
        if title:
            rows.append((title, dict(size=ts, bold=title_bold, color=title_color or color)))
        for ln in lines:
            if isinstance(ln, tuple):
                rows.append((ln[0], dict(dict(size=size, mono=mono_lines), **ln[1])))
            else:
                rows.append((ln, dict(size=size, mono=mono_lines)))
        heights = [r[1]["size"] * leading for r in rows]
        total = sum(heights)
        if total > h - 4 + 1e-6:
            _overflow(f"box '{title or lines[:1]}' too short: {total:.0f} > {h}")
        cy = y + (h - total) / 2 if valign == "middle" else y + pad * 0.6
        for (s, o), hh in zip(rows, heights):
            width = text_width(s, o["size"], o.get("mono", False), o.get("bold", False))
            if width > w - 2 * pad + 0.5:
                _overflow(f"text '{s}' ({width:.0f}px) wider than box ({w - 2 * pad:.0f}px)")
            base = cy + hh * 0.5 + o["size"] * 0.36
            tx = {"center": x + w / 2, "left": x + pad, "right": x + w - pad}[align]
            anc = {"center": "middle", "left": "start", "right": "end"}[align]
            self.text(tx, base, s, size=o["size"], anchor=anc, bold=o.get("bold", False),
                      color=o.get("color", color), mono=o.get("mono", False), italic=o.get("italic", False))
            cy += hh
        return dict(x=x, y=y, w=w, h=h, l=(x, y + h / 2), r=(x + w, y + h / 2), t=(x + w / 2, y),
                    b=(x + w / 2, y + h), cx=x + w / 2, cy=y + h / 2)

    def label(self, x, y, s, size=F_SMALL, anchor="middle", color=MUTED, bg=True, mono=False, bold=False,
              italic=False, bg_fill="#FFFFFF"):
        """Text with an opaque backing (for labels on lines)."""
        w = text_width(s, size, mono, bold)
        x0 = {"middle": x - w / 2, "start": x, "end": x - w}[anchor]
        if bg:
            self.raw(f'<rect x="{x0 - 3:.1f}" y="{y - size * 0.95:.1f}" width="{w + 6:.1f}" '
                     f'height="{size * 1.25:.1f}" fill="{bg_fill}" fill-opacity="0.94" stroke="none"/>')
        self.text(x, y, s, size=size, anchor=anchor, color=color, mono=mono, bold=bold, italic=italic)
        return w

    def region(self, x, y, w, h, kind, title, size=F_TITLE, note=None, dash=None, title_right=False):
        """A titled background region. The title sits top-left (or top-right with title_right, in
        which case a note goes top-left)."""
        self.rect(x, y, w, h, kind=kind, rx=10, sw=1.8, dash=dash)
        tx, ta = (x + w - 12, "end") if title_right else (x + 12, "start")
        self.text(tx, y + size + 6, title, size=size, bold=True, color=C[kind][1], anchor=ta,
                  within=(x, x + w))
        if note:
            nx, na = (x + 12, "start") if title_right else (x + w - 12, "end")
            self.text(nx, y + size + 6, note, size=F_SMALL, anchor=na, color=MUTED, within=(x, x + w))

    def badge(self, cx, cy, n, color=ARROW["ink"], r=11, size=F_SMALL):
        """A numbered step marker: white disc, coloured ring and number."""
        self.circle(cx, cy, r, "#FFFFFF", color, sw=1.8)
        self.text(cx, cy + size * 0.36, str(n), size=size, anchor="middle", bold=True, color=color)

    def decision(self, x, y, w, h, title, lines=(), size=F_SMALL, kind="white", title_size=None):
        """A hexagonal decision box with centred text."""
        f, st = C[kind]
        k = min(18, h / 2.5)
        self.polygon([(x + k, y), (x + w - k, y), (x + w, y + h / 2), (x + w - k, y + h), (x + k, y + h),
                      (x, y + h / 2)], f, st)
        rows = [(title, dict(size=title_size or size + 1, bold=True))] + [(ln, dict(size=size)) for ln in lines]
        hh = [o["size"] * 1.32 for _, o in rows]
        cy = y + (h - sum(hh)) / 2
        for (s, o), hgt in zip(rows, hh):
            if text_width(s, o["size"], bold=o["bold"] if "bold" in o else False) > w - 2 * k + 4:
                _overflow(f"decision text '{s}' wider than {w - 2 * k:.0f}px")
            self.text(x + w / 2, cy + hgt * 0.5 + o["size"] * 0.36, s, size=o["size"], anchor="middle",
                      bold=o.get("bold", False))
            cy += hgt
        return dict(x=x, y=y, w=w, h=h, l=(x, y + h / 2), r=(x + w, y + h / 2), t=(x + w / 2, y),
                    b=(x + w / 2, y + h), cx=x + w / 2, cy=y + h / 2)

    def save(self, path: Path):
        defs = []
        for col in sorted(self.colors_used):
            cid = col.strip("#")
            defs.append(f'<marker id="ah{cid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
                        f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
                        f'fill="{col}"/></marker>')
            defs.append(f'<marker id="at{cid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
                        f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
                        f'fill="{col}"/></marker>')
        body = "\n".join(self.items)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
               f'viewBox="0 0 {self.w} {self.h}" role="img" aria-labelledby="t d">\n'
               f'<title id="t">{html.escape(self.title)}</title>\n<desc id="d">{html.escape(self.desc)}</desc>\n'
               f'<defs>{"".join(defs)}</defs>\n'
               f'<rect width="{self.w}" height="{self.h}" fill="#FFFFFF"/>\n{body}\n</svg>\n')
        path.write_text(svg, encoding="utf-8")


def legend(s: SVG, x, y, entries, size=F_SMALL, gap=26, right=None):
    """One row of swatches with labels: entries = (label, kind) for boxes or (label, color, dash) for lines."""
    right = right if right is not None else s.w - 10
    for e in entries:
        if len(e) == 2:
            lab, kind = e
            s.rect(x, y - 11, 22, 14, kind=kind, rx=3)
            x += 30
        else:
            lab, col, dash = e
            s.line([(x, y - 4), (x + 30, y - 4)], color=col, sw=1.6, dash=dash, head=False)
            x += 38
        s.text(x, y, lab, size=size, color=INK)
        x += text_width(lab, size) + gap
    if x - gap > right + 0.5:
        _overflow(f"legend too wide ({x - gap:.0f}px > {right})")
