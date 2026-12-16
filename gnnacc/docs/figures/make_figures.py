#!/usr/bin/env python3
"""Draw the GNNACC documentation figures.

  python3 make_figures.py            writes every figure next to this script
  python3 make_figures.py --only soc_overlay ip_datapath

Block diagrams are written as SVG by hand (text stays text); text widths are measured with
matplotlib's DejaVu Sans metrics and every box checks that its text fits, so a label that does
not fit stops the script instead of spilling over. The figure of the recorded PL-18 run is
drawn with matplotlib from ../../notebooks/runs/pl18_v3_recorded_log.csv. Numbers shown in the
figures come from the source (sizes, offsets, codes), from tools/gnnacc_resources.py (labelled
"model" or "estimate") or from that log; none is a hardware measurement.

Canvas 960 px wide; text 16.5 / 14.5 / 13 px (at a 7.2 in page width: 8.9 / 7.8 / 7.0 pt).
Colours keep one meaning in every figure: blue = PS and software, orange = PL / the IP,
purple = DDR and AXI4 data traffic, grey = interconnect, red = error exits only.
"""
from __future__ import annotations

import argparse
import csv
import html
import math
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from matplotlib.font_manager import FontProperties
from matplotlib.textpath import TextToPath

HERE = Path(__file__).resolve().parent
REPO_GNNACC = HERE.parents[1]
sys.path.insert(0, str(REPO_GNNACC / "tools"))
import gnnacc_resources as res  # noqa: E402

W = 960
F_TITLE, F_BODY, F_SMALL = 16.5, 14.5, 13.0
SANS = "DejaVu Sans, Verdana, Geneva, sans-serif"
MONO = "DejaVu Sans Mono, Menlo, Consolas, monospace"
INK, MUTED = "#1A1A1A", "#4D4D4D"
C = {  # fill, stroke
    "ps": ("#DCEAF7", "#1F5A96"), "ps_bg": ("#F3F8FD", "#1F5A96"),
    "pl": ("#FCE6CC", "#8F4A00"), "pl_bg": ("#FFF8F0", "#8F4A00"), "bram": ("#FFFDF8", "#8F4A00"),
    "ddr": ("#ECE4F4", "#5B3A8E"), "ddr_bg": ("#F8F5FB", "#5B3A8E"),
    "ic": ("#EDEDED", "#4D4D4D"), "err": ("#FBE6EA", "#B3122E"), "ok": ("#FFFFFF", "#1A1A1A"),
    "white": ("#FFFFFF", "#4D4D4D"), "note": ("#FFFFFF", "#9A9A9A"),
}
ARROW = {"ctrl": "#1F5A96", "data": "#5B3A8E", "pl": "#8F4A00", "ink": "#1A1A1A", "err": "#B3122E",
         "muted": "#6B6B6B"}

_t2p = TextToPath()
_props = {}


def text_width(s: str, size: float, mono: bool = False, bold: bool = False) -> float:
    key = (size, mono, bold)
    if key not in _props:
        _props[key] = FontProperties(family="DejaVu Sans Mono" if mono else "DejaVu Sans", size=size,
                                     weight="bold" if bold else "normal")
    w, _, _ = _t2p.get_text_width_height_descent(s, _props[key], ismath=False)
    return w


class Overflow(ValueError):
    pass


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
        if within is not None:
            w = text_width(s, size, mono, bold)
            x0 = {"start": x, "middle": x - w / 2, "end": x - w}[anchor]
            if x0 < within[0] - 0.5 or x0 + w > within[1] + 0.5:
                raise Overflow(f"text '{s}' ({x0:.0f}..{x0 + w:.0f}) leaves {within}")
        st = (' font-weight="bold"' if bold else "") + (' font-style="italic"' if italic else "")
        self.items.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{fam}" font-size="{size}" '
                          f'text-anchor="{anchor}" fill="{color}" xml:space="preserve" '
                          f'style="white-space:pre"{st}>{html.escape(s)}</text>')

    def line(self, pts, color=INK, sw=1.4, dash=None, head=True, tail=False):
        d = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(pts))
        cid = color.strip("#")
        self.colors_used.add(color)
        mk = (f' marker-end="url(#ah{cid})"' if head else "") + (f' marker-start="url(#at{cid})"' if tail else "")
        ds = f' stroke-dasharray="{dash}"' if dash else ""
        self.items.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{ds}{mk}/>')

    def vline_hop(self, x, y0, y1, hops, color=INK, sw=1.4, r=6, head=True):
        """Vertical line from y0 down to y1 that hops (semicircle to the right) over the y in hops."""
        d = f"M{x:.1f},{y0:.1f}"
        for hy in sorted(hops):
            d += f" L{x:.1f},{hy - r:.1f} A{r},{r} 0 0 1 {x:.1f},{hy + r:.1f}"
        d += f" L{x:.1f},{y1:.1f}"
        cid = color.strip("#")
        self.colors_used.add(color)
        mk = f' marker-end="url(#ah{cid})"' if head else ""
        self.items.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{mk}/>')

    def polygon(self, pts, fill, stroke, sw=1.4):
        p = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        self.items.append(f'<polygon points="{p}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def raw(self, s: str):
        self.items.append(s)

    # -------------------------------------------------------------- composites
    def box(self, x, y, w, h, title=None, lines: Sequence = (), kind="white", align="center", size=F_BODY,
            title_size=None, mono_lines=False, dash=None, pad=10, valign="middle", rx=6, sw=1.4,
            title_bold=True, leading=1.32, color=INK):
        """A rectangle with an optional bold title and body lines. Lines may be (text, dict(opts)).
        Raises Overflow if any text is wider than the box."""
        self.rect(x, y, w, h, kind=kind, dash=dash, rx=rx, sw=sw)
        ts = title_size or size
        rows = []
        if title:
            rows.append((title, dict(size=ts, bold=title_bold)))
        for ln in lines:
            if isinstance(ln, tuple):
                rows.append((ln[0], dict(dict(size=size, mono=mono_lines), **ln[1])))
            else:
                rows.append((ln, dict(size=size, mono=mono_lines)))
        heights = [r[1]["size"] * leading for r in rows]
        total = sum(heights)
        if total > h - 4 + 1e-6:
            raise Overflow(f"box '{title or lines[:1]}' too short: {total:.0f} > {h}")
        cy = y + (h - total) / 2 if valign == "middle" else y + pad * 0.6
        for (s, o), hh in zip(rows, heights):
            width = text_width(s, o["size"], o.get("mono", False), o.get("bold", False))
            if width > w - 2 * pad + 0.5:
                raise Overflow(f"text '{s}' ({width:.0f}px) wider than box ({w - 2 * pad:.0f}px)")
            base = cy + hh * 0.5 + o["size"] * 0.36
            tx = {"center": x + w / 2, "left": x + pad, "right": x + w - pad}[align]
            anc = {"center": "middle", "left": "start", "right": "end"}[align]
            self.text(tx, base, s, size=o["size"], anchor=anc, bold=o.get("bold", False),
                      color=o.get("color", color), mono=o.get("mono", False), italic=o.get("italic", False))
            cy += hh
        return dict(x=x, y=y, w=w, h=h, l=(x, y + h / 2), r=(x + w, y + h / 2), t=(x + w / 2, y),
                    b=(x + w / 2, y + h), cx=x + w / 2, cy=y + h / 2)

    def label(self, x, y, s, size=F_SMALL, anchor="middle", color=MUTED, bg=True, mono=False, bold=False,
              italic=False):
        """Text with a white backing (for labels on lines)."""
        w = text_width(s, size, mono, bold)
        x0 = {"middle": x - w / 2, "start": x, "end": x - w}[anchor]
        if bg:
            self.raw(f'<rect x="{x0 - 3:.1f}" y="{y - size * 0.95:.1f}" width="{w + 6:.1f}" '
                     f'height="{size * 1.25:.1f}" fill="#FFFFFF" fill-opacity="0.92" stroke="none"/>')
        self.text(x, y, s, size=size, anchor=anchor, color=color, mono=mono, bold=bold, italic=italic)
        return w

    def region(self, x, y, w, h, kind, title, size=F_TITLE, note=None):
        self.rect(x, y, w, h, kind=kind, rx=10, sw=1.8)
        self.text(x + 12, y + size + 6, title, size=size, bold=True, color=C[kind][1])
        if note:
            self.text(x + w - 12, y + size + 6, note, size=F_SMALL, anchor="end", color=MUTED)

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


def legend(s: "SVG", x, y, entries, size=F_SMALL, gap=28):
    """One row of line samples with labels: entries = (label, color, dash, width)."""
    for lab, col, dash, sw in entries:
        s.line([(x, y - 4), (x + 34, y - 4)], color=col, sw=sw, dash=dash, head=False)
        s.text(x + 42, y, lab, size=size, color=INK)
        x += 42 + text_width(lab, size) + gap
    if x - gap > W - 10:
        raise Overflow(f"legend too wide ({x - gap:.0f}px)")


# ======================================================================================= figures
def fig_soc_overlay() -> SVG:
    s = SVG(W, 820, "GNNACC overlay on the Ultra96-V2",
            "Block design built by ultra96_overlay/create_overlay.tcl: the processing system with the software "
            "stack, the GNNACC IP in the programmable logic, the AXI4-Lite control path, the six AXI4 masters "
            "merged onto one PS DDR port, clock and reset, and the CMA buffers in DDR.")
    s.region(14, 14, 424, 612, "ps_bg", "Processing system (PS)", note="Zynq UltraScale+ ZU3EG")
    s.region(456, 14, 490, 612, "pl_bg", "Programmable logic (PL)")
    # software stack
    stack = [("Notebook: cifar100_gat_gnnacc_pl.ipynb", "training, evaluation, logging"),
             ("gat_cifar.py (PyTorch)", "kNN graph, Wh = xq W, attention α, MLP"),
             ("gat_pl.GATAggregatorPL", "Q(Wh), Q(α) → one IP call per head"),
             ("gnnacc_pynq_driver.GNNACCDriver", "registers, size checks, flush, status"),
             ("PYNQ: Overlay, MMIO, allocate", "Linux on 4× Cortex-A53")]
    y = 50
    for i, (a_, b_) in enumerate(stack):
        s.box(30, y, 392, 48, title=a_, lines=[(b_, dict(size=F_SMALL, color=MUTED))], kind="ps", size=F_BODY)
        if i < len(stack) - 1:
            s.line([(226, y + 48), (226, y + 57)], color=ARROW["ctrl"], sw=1.4)
        y += 57
    s.text(30, 352, "pynq.allocate: physically contiguous (CMA) DDR;", size=F_SMALL, color=MUTED)
    s.text(30, 369, "the driver writes the physical addresses into", size=F_SMALL, color=MUTED)
    s.text(30, 386, "the IP's pointer registers", size=F_SMALL, color=MUTED)
    # PS ports (right edge) and DDR controller
    pclk = s.box(296, 400, 126, 56, title="pl_clk0,", lines=["pl_resetn0"], kind="ps", size=F_SMALL,
                 title_size=F_SMALL, title_bold=False)
    hpm = s.box(296, 472, 126, 56, title="M_AXI_HPM0", lines=["_FPD (master)"], kind="ps", size=F_SMALL,
                title_size=F_SMALL)
    hpc = s.box(296, 552, 126, 56, title="S_AXI_HPC0", lines=["_FPD (slave)"], kind="ps", size=F_SMALL,
                title_size=F_SMALL)
    ddrc = s.box(30, 552, 200, 56, title="DDR controller", lines=["(PS DDR subsystem)"], kind="ps",
                 size=F_SMALL, title_size=F_BODY)
    s.box(30, 400, 200, 128, title="Cache coherence", lines=[
        "not relied on: the driver", "flushes every buffer before", "ap_start, invalidates out",
        "and status after ap_done"], kind="note", size=F_SMALL, title_size=F_SMALL, align="left")
    s.line([hpc["l"], ddrc["r"]], color=ARROW["data"], sw=2.2)
    # PL: notes, reset, interconnect
    s.box(470, 50, 176, 150, title="Clock and reset", lines=[
        "pl_clk0 100 MHz →", "ap_clk, all aclk", "(HLS clock 10 ns)", "interconnect_aresetn →", "sc_ctrl, sc_ddr",
        "peripheral_aresetn →", "gnnacc_0 ap_rst_n"][:7], kind="note", size=F_SMALL, title_size=F_SMALL,
        align="left", leading=1.18)
    s.box(470, 214, 176, 150, title="Address map", lines=[
        "gnnacc_0 registers at", "0xA000_0000 (base in", "the board run's ip_dict)", "masters: PS DDR,",
        "assign_bd_address"], kind="note", size=F_SMALL, title_size=F_SMALL, align="left", leading=1.2)
    rst = s.box(470, 400, 150, 56, title="NOT → rst_ps", lines=["ext reset high"], kind="ic", size=F_SMALL,
                title_size=F_SMALL)
    scc = s.box(470, 472, 150, 56, title="sc_ctrl", lines=["SmartConnect 1×1"], kind="ic", size=F_SMALL,
                title_size=F_SMALL)
    scd = s.box(470, 552, 150, 56, title="sc_ddr", lines=["SmartConnect 6×1"], kind="ic", size=F_SMALL,
                title_size=F_SMALL)
    s.line([pclk["r"], rst["l"]], color=ARROW["muted"], sw=1.3, dash="2,3")
    # the IP
    ip_x, ip_y, ip_w, ip_h = 662, 50, 272, 562
    s.rect(ip_x, ip_y, ip_w, ip_h, kind="pl", rx=8, sw=1.8)
    s.text(ip_x + 12, ip_y + 24, "gnnacc_0 (Vitis HLS IP)", size=F_BODY, bold=True)
    s.text(ip_x + 12, ip_y + 44, "Y = sat32(Q(A) · (Q(X) · Q(W)ᵀ))", size=F_SMALL)
    sax = s.box(ip_x + 12, ip_y + 58, ip_w - 24, 96, title="s_axi_control (AXI4-Lite)",
                lines=["ap_start / ap_done / ap_idle", "15 scalars, 10 pointers"],
                kind="white", size=F_SMALL, title_size=F_SMALL)
    s.box(ip_x + 12, ip_y + 166, ip_w - 24, 124, title="on-chip state (BRAM)",
          lines=["W cache 256 × 256, Q bit", "row_ptr 1025, col_idx 16k", "values 16k, h_tile 1024 × 16",
                 "valid flags, cached shapes"],
          kind="bram", size=F_SMALL, title_size=F_SMALL, dash="5,3")
    s.text(ip_x + 12, ip_y + 314, "AXI4 masters (m_axi)", size=F_SMALL, bold=True)
    s.text(ip_x + 12, ip_y + 331, "burst 64, 16 outstanding", size=F_SMALL, color=MUTED)
    gm = [("gmem0", "row_ptr, x_row_ptr"), ("gmem1", "col_idx, x_col_idx"), ("gmem2", "adj_val, x_val"),
          ("gmem3", "x_dense"), ("gmem4", "W"), ("gmem5", "out, status_out")]
    bus_x = 648
    ys = []
    for i, (g, arr) in enumerate(gm):
        yy = ip_y + 342 + i * 34
        s.box(ip_x + 12, yy, 72, 28, title=g, kind="white", size=F_SMALL, title_size=F_SMALL, pad=5)
        s.text(ip_x + 92, yy + 19, arr, size=F_SMALL, mono=True)
        s.line([(ip_x + 12, yy + 14), (bus_x, yy + 14)], color=ARROW["data"], sw=1.3, head=False)
        ys.append(yy + 14)
    s.line([(bus_x, ys[0]), (bus_x, scd["cy"])], color=ARROW["data"], sw=2.2, head=False)
    s.line([(bus_x, scd["cy"]), scd["r"]], color=ARROW["data"], sw=2.2)
    s.line([scd["l"], hpc["r"]], color=ARROW["data"], sw=2.2)
    # control path
    s.line([hpm["r"], scc["l"]], color=ARROW["ctrl"], sw=2.0, dash="7,4")
    s.line([scc["r"], (634, scc["cy"]), (634, sax["cy"]), (sax["x"], sax["cy"])], color=ARROW["ctrl"],
           sw=2.0, dash="7,4")
    # DDR
    s.region(14, 642, 932, 136, "ddr_bg", "LPDDR4 2 GB (PS DDR): buffers from pynq.allocate, read and written by gnnacc_0")
    bufs = [("row_ptr", "int32 N+1"), ("col_idx", "int32 E"), ("adj_val", "int8 E"), ("x_dense", "int8 N·xs"),
            ("x CSR", "rp, ci, val"), ("W", "int8 fo·ws"), ("out", "int32 N·os"), ("status", "int32 8")]
    bx = 26
    for name, desc in bufs:
        s.box(bx, 680, 106, 64, title=name, lines=[(desc, dict(size=F_SMALL, color=MUTED))], kind="ddr",
              size=F_SMALL, title_size=F_SMALL, pad=5)
        bx += 115.5
    s.line([ddrc["b"], (ddrc["b"][0], 642)], color=ARROW["data"], sw=2.2, tail=True)
    s.text(30, 770, "N nodes, E edges; xs, ws, os: row strides of X, W and out in elements", size=F_SMALL,
           color=MUTED)
    legend(s, 14, 804, [("AXI4-Lite control (PS master)", ARROW["ctrl"], "7,4", 2.0),
                        ("AXI4 data, IP masters to PS DDR", ARROW["data"], None, 2.2),
                        ("clock and reset", ARROW["muted"], "2,3", 1.3)])
    return s


def banks(s: SVG, x, y, w, h, n=16, label=None, kind="bram"):
    """n equal cells in a row (BRAM banks or lanes)."""
    cw = w / n
    for i in range(n):
        s.rect(x + i * cw + 1, y, cw - 2, h, kind=kind, rx=1.5, sw=1.0)
    if label:
        s.text(x + w / 2, y + h + F_SMALL + 3, label, size=F_SMALL, anchor="middle", color=MUTED)


def fig_ip_datapath() -> SVG:
    H = 960
    s = SVG(W, H, "GNNACC IP: storage, loaders and compute engines",
            "Inside gnnacc_0: the argument registers and control, the two cache loaders, the on-chip "
            "W cache, adjacency cache and h_tile, the projection and aggregation engines run once per "
            "16-column output tile, and the status writer; the DDR arrays on the left with their m_axi ports.")
    s.region(14, 14, 190, H - 58, "ddr_bg", "DDR (m_axi)")

    def dbox(y, h, title, lines):
        return s.box(24, y, 170, h, title=title, lines=[(l, dict(size=F_SMALL, color=MUTED)) for l in lines],
                     kind="ddr", size=F_SMALL, title_size=F_SMALL, pad=6)
    d_w = dbox(132, 70, "W", ["int8 [f_out][ws]", "gmem4"])
    d_a = dbox(246, 104, "row_ptr, col_idx,", ["adj_val", "int32, int32, int8", "gmem0, 1, 2"])
    d_x = dbox(420, 70, "x_dense", ["int8 [N][xs]", "gmem3"])
    d_xs = dbox(504, 90, "x_row_ptr, x_col_idx,", ["x_val (CSR X)", "gmem0, 1, 2"])
    d_o = dbox(700, 70, "out", ["int32 [N][os]", "gmem5 (write)"])
    d_s = dbox(818, 70, "status_out", ["int32 [8]", "gmem5 (write)"])
    s.region(220, 14, 726, H - 58, "pl_bg", "gnnacc_0", note="one call = one layer")
    R0, R1 = 552, 932                                  # right (storage) column
    s.box(234, 50, 698, 62, title="s_axi_control → control (top function)", lines=[
        "clear / abort / argument and pointer checks → cache loads → cache checks → tiles → status words"],
        kind="pl", size=F_SMALL, title_size=F_BODY)
    lw = s.box(234, 128, 300, 92, title="load_W_cache   (load_w = 1)", lines=[
        "o < f_out, k < f_in, II = 1:", "W_cache[o][k] = Q(W[o·ws + k])", "f_out·f_in iterations"],
        kind="pl", size=F_SMALL, title_size=F_SMALL, align="left")
    la = s.box(234, 236, 300, 122, title="load_adj_cache   (load_adj = 1)", lines=[
        "i ≤ N: rowptr[i] = row_ptr[i]", "e < E: colidx[e], val[e] (II = 1)",
        "checked on the fly: row_ptr[0] = 0,", "non-decreasing, row_ptr[N] = E,", "0 ≤ col_idx < N"],
        kind="pl", size=F_SMALL, title_size=F_SMALL, align="left", leading=1.22)
    span = (R0 + 8, R1 - 8)
    s.rect(R0, 128, R1 - R0, 92, kind="bram", dash="5,3")
    s.text(R0 + 10, 147, "W_cache[256][256] of Q-bit words (q_t)", size=F_SMALL, bold=True, within=span)
    banks(s, R0 + 10, 156, 360, 22, 16)
    s.text(R0 + 10, 196, "16 banks, cyclic: bank b holds rows o ≡ b mod 16", size=F_SMALL, color=MUTED,
           within=span)
    s.text(R0 + 10, 212, "estimate: 32 BRAM18 at Q = 8, 16 at Q = 4", size=F_SMALL, color=MUTED, within=span)
    s.rect(R0, 236, R1 - R0, 122, kind="bram", dash="5,3")
    s.text(R0 + 10, 255, "adjacency cache", size=F_SMALL, bold=True)
    s.text(R1 - 10, 255, "BRAM18 (est.)", size=F_SMALL, anchor="end", color=MUTED)
    for k, (nm, cells, est) in enumerate((("rowptr[1025] int32", 6, "3"), ("colidx[16384] int32", 16, "32"),
                                          ("val[16384] int8", 16, "8"))):
        yy = 264 + k * 30
        s.text(R0 + 10, yy + 17, nm, size=F_SMALL, mono=True, within=(R0, 742))
        banks(s, 752, yy + 4, 108 if cells == 6 else 136, 18, cells, kind="bram")
        s.text(R1 - 10, yy + 17, est, size=F_SMALL, anchor="end", color=MUTED)
    # tile loop
    ty0 = 378
    s.rect(234, ty0, 698, 440, kind="white", rx=8, sw=1.4, dash="6,4", stroke=C["pl"][1])
    s.text(246, ty0 + 22, "for each output tile t < ⌈f_out / 16⌉:  base = 16t,  len = min(16, f_out − base)",
           size=F_SMALL, bold=True, within=(246, 922))
    s.text(246, ty0 + 40, "projection fills h_tile for all N nodes, then aggregation reads it (stages do not overlap)",
           size=F_SMALL, color=MUTED, within=(246, 922))
    pj = s.box(246, ty0 + 52, 284, 150, title="projection engine", lines=[
        "dense: i < N, k < f_in, II = 1", "  xk = Q(x_dense[i·xs + k])", "  acc[l] += xk · W_cache[base+l][k]",
        "sparse: p in x_row_ptr[i] .. [i+1]", "  k = x_col_idx[p], xv = Q(x_val[p])",
        "  bad range or k ∉ [0, f_in) → CSR_X", "acc: 16 lanes, ap_int<32> (wraps)"],
        kind="pl", size=F_SMALL, title_size=F_SMALL, align="left", leading=1.2)
    lane_x, lane_w = R0 + 14, 352
    banks(s, lane_x, ty0 + 60, lane_w, 22, 16, kind="pl")
    s.text(lane_x, ty0 + 100, "16 MAC lanes: X element × 16 W per clock", size=F_SMALL, color=MUTED,
           within=(R0, 880))
    s.rect(R0, ty0 + 126, R1 - R0, 96, kind="bram", dash="5,3")
    s.text(R0 + 10, ty0 + 145, "h_tile[1024][16] int32", size=F_SMALL, bold=True, mono=True)
    s.text(R1 - 10, ty0 + 145, "est. 32 BRAM18", size=F_SMALL, anchor="end", color=MUTED)
    banks(s, lane_x, ty0 + 154, lane_w, 40, 16)
    s.text(lane_x, ty0 + 212, "one bank per lane, rows = nodes 0 .. N−1", size=F_SMALL, color=MUTED,
           within=(R0, 880))
    ag = s.box(246, ty0 + 222, 284, 196, title="aggregation engine", lines=[
        "i < N: e from rowptr[i] to rowptr[i+1]", "  (SAFE_MODE clamps to [0, E))",
        "  j = colidx[e], skipped if ∉ [0, N)", "  a = Q(val[e]), II = 1",
        "  acc[l] += a · h_tile[j][l]", "acc: 16 lanes, ap_int<64>",
        "out[i·os + base + l] = sat32(acc[l])", "  for l < len"],
        kind="pl", size=F_SMALL, title_size=F_SMALL, align="left", leading=1.2)
    banks(s, lane_x, ty0 + 246, lane_w, 22, 16, kind="pl")
    s.text(lane_x, ty0 + 286, "16 MAC lanes: one edge per clock", size=F_SMALL, color=MUTED,
           within=(R0, 790))
    s.text(lane_x, ty0 + 303, "(a = Q(val[e]), h_tile row j)", size=F_SMALL, color=MUTED, within=(R0, 790))
    sat = s.box(800, ty0 + 300, 122, 56, title="sat32", lines=["per lane"], kind="pl",
                size=F_SMALL, title_size=F_SMALL)
    st = s.box(234, 834, 698, 64, title="status writer (always, unless status_out is NULL)", lines=[
        "[0] code  [1] flags | Q << 16 | revision << 24  [2] N  [3] E",
        "[4..7] with profile_enable: tiles, projection, aggregation, loader iterations"],
        kind="pl", size=F_SMALL, title_size=F_SMALL, align="left")
    # DDR -> loaders / engines (AXI4 reads)
    s.line([d_w["r"], lw["l"]], color=ARROW["data"], sw=1.8)
    s.line([d_a["r"], la["l"]], color=ARROW["data"], sw=1.8)
    s.line([d_x["r"], (240, d_x["cy"]), (240, ty0 + 96), (pj["x"], ty0 + 96)], color=ARROW["data"], sw=1.8)
    s.line([d_xs["r"], (228, d_xs["cy"]), (228, ty0 + 158), (pj["x"], ty0 + 158)], color=ARROW["data"], sw=1.8)
    # loaders -> caches, caches -> engines (on chip)
    s.line([lw["r"], (R0, lw["cy"])], color=ARROW["pl"], sw=1.8)
    s.line([la["r"], (R0, la["cy"])], color=ARROW["pl"], sw=1.8)
    s.line([(R1, 167), (940, 167), (940, ty0 + 71), (lane_x + lane_w, ty0 + 71)], color=ARROW["pl"], sw=1.8)
    s.line([(pj["r"][0], ty0 + 71), (lane_x, ty0 + 71)], color=ARROW["pl"], sw=1.8)
    xa = lane_x + lane_w - 25
    s.line([(xa, ty0 + 82), (xa, ty0 + 126)], color=ARROW["pl"], sw=1.8)
    s.line([(xa, ty0 + 222), (xa, ty0 + 246)], color=ARROW["pl"], sw=1.8)
    s.line([(xa - 40, ty0 + 268), (xa - 40, ty0 + 300)], color=ARROW["pl"], sw=1.8)
    # adjacency cache -> aggregation engine (edge stream j, a), hopping over the projection link
    s.line([(R0, 345), (541, 345)], color=ARROW["pl"], sw=1.8, head=False)
    s.vline_hop(541, 345, ty0 + 236, [ty0 + 71], color=ARROW["pl"], sw=1.8, head=False)
    s.line([(541, ty0 + 236), (ag["r"][0], ty0 + 236)], color=ARROW["pl"], sw=1.8)
    s.line([(ag["r"][0], ty0 + 257), (lane_x, ty0 + 257)], color=ARROW["pl"], sw=1.8)
    s.line([sat["b"], (sat["b"][0], ty0 + 430), (210, ty0 + 430), (210, d_o["cy"]), d_o["r"]], color=ARROW["data"],
           sw=1.8)
    s.line([st["l"], d_s["r"]], color=ARROW["data"], sw=1.8)
    legend(s, 14, H - 16, [("AXI4 traffic to and from DDR", ARROW["data"], None, 1.8),
                           ("on-chip data", ARROW["pl"], None, 1.8)])
    s.rect(560, H - 30, 34, 18, kind="bram", dash="5,3", rx=2)
    s.text(602, H - 16, "block RAM (BIND_STORAGE ram_2p, BRAM)", size=F_SMALL)
    return s


def decision(s: SVG, x, y, w, h, title, lines=(), size=F_SMALL):
    """Hexagonal decision node; returns anchors like SVG.box."""
    k = 14
    pts = [(x + k, y), (x + w - k, y), (x + w, y + h / 2), (x + w - k, y + h), (x + k, y + h), (x, y + h / 2)]
    s.polygon(pts, fill="#FFFFFF", stroke=INK, sw=1.4)
    rows = [(title, True)] + [(l, False) for l in lines]
    lh = size * 1.25
    y0 = y + h / 2 - lh * len(rows) / 2
    for i, (t, b) in enumerate(rows):
        tw = text_width(t, size, bold=b)
        if tw > w - 2 * k - 4:
            raise Overflow(f"decision text '{t}' too wide ({tw:.0f} > {w - 2 * k - 4:.0f})")
        s.text(x + w / 2, y0 + lh * (i + 0.5) + size * 0.36, t, size=size, anchor="middle", bold=b)
    return dict(x=x, y=y, w=w, h=h, l=(x, y + h / 2), r=(x + w, y + h / 2), t=(x + w / 2, y),
                b=(x + w / 2, y + h), cx=x + w / 2, cy=y + h / 2)


def fig_call_flow() -> SVG:
    H = 1190
    s = SVG(W, H, "GNNACC: what one call does, in order",
            "Control flow of the gnnacc top function: clear and abort, argument and pointer checks, the "
            "optional validation passes, the cache loads with the fused adjacency check, the cache-state and "
            "shape checks, the compute, and the status words. Error exits on the right with their codes.")
    X, Wm = 40, 380                       # main column
    EX, EW = 548, 392                     # exit column
    cx = X + Wm / 2
    GAP = 24

    def err(y, h, lines):
        return s.box(EX, y, EW, h, lines=lines, kind="err", size=F_SMALL, align="left", color="#5C0716")

    start = s.box(X + 90, 14, Wm - 180, 40, title="ap_start", kind="ok", size=F_SMALL, title_size=F_BODY, rx=20)
    y = 54 + GAP
    nodes, exits = [start], []

    def step(kind, h, title, lines=(), exit_lines=None, exit_label="fail", exit_h=None, exit_kind="err"):
        nonlocal y
        if kind == "d":
            n = decision(s, X, y, Wm, h, title, lines)
        else:
            n = s.box(X, y, Wm, h, title=title, lines=lines, kind=kind, size=F_SMALL, title_size=F_SMALL)
        e = None
        if exit_lines:
            eh = exit_h or h
            if exit_kind == "err":
                e = err(y + (h - eh) / 2, eh, exit_lines)
            else:
                e = s.box(EX, y + (h - eh) / 2, EW, eh, lines=exit_lines, kind="white", size=F_SMALL, align="left")
            col = ARROW["err"] if exit_kind == "err" else INK
            s.line([n["r"], (EX, n["cy"])], color=col, sw=1.6)
            s.label((n["r"][0] + EX) / 2, n["cy"] - 6, exit_label, color=col)
            exits.append(e)
        s.line([nodes[-1]["b"], n["t"]], color=INK, sw=1.6)
        nodes.append(n)
        y += h + GAP
        return n

    step("d", 50, "clear_state = 1 ?", exit_label="yes", exit_kind="ok",
         exit_lines=["invalidate W and A caches (contents kept),", "flag CLEARED, code 0"])
    step("d", 56, "abort_flag = 1 ?", ["(read once, at the start)"], exit_label="yes",
         exit_lines=["11 ABORTED, flag ABORTED"], exit_h=40)
    step("d", 126, "argument checks, in this order",
         ["a count < 0", "N, E, f_in, f_out above MAX_*", "f_in, f_out outside the channel set",
          "xs, ws < f_in or os < f_out", "a stride above MAX_F_IN / MAX_F_OUT", "x_format not 0 or 1"],
         exit_lines=["1 INVALID_ARGS", "2 OUT_OF_BOUNDS", "7 UNSUPPORTED (only if ENFORCE_CHANNEL_SET)",
                     "3 STRIDE", "4 STRIDE_TOO_LARGE", "1 INVALID_ARGS"], exit_h=118)
    step("d", 126, "pointer checks", ["out or status_out NULL", "x_dense NULL with dense X",
                                      "A array NULL with load_adj = 1", "W NULL with load_w = 1",
                                      "sparse X: CSR pointer NULL", "sparse X: x_nnz > MAX_X_NNZ"],
         exit_lines=["8 NULLPTR (NULL status_out: nothing written)", "8 NULLPTR", "8 NULLPTR", "8 NULLPTR",
                     "8 NULLPTR (7 UNSUPPORTED: no sparse path)", "2 OUT_OF_BOUNDS"], exit_h=118)
    step("d", 70, "debug_level > 0 ?", ["validation passes over DDR", "(compiled in for C simulation)"],
         exit_lines=["5 CSR_A_INVALID, 6 CSR_X_INVALID,", "8 NULLPTR (GNNACC_ENABLE_VALIDATION = 1)"],
         exit_h=50)
    step("pl", 50, "load_w = 1: load_W_cache", ["W_valid = 1; cache ws, f_in, f_out"])
    step("d", 70, "load_adj = 1: load_adj_cache", ["fused CSR check failed ?"],
         exit_lines=["5 CSR_A_INVALID; adjacency cache invalid", "(cached N, E set to −1)"], exit_h=50)
    step("d", 70, "W and A caches both valid ?", ["if not: was a load requested ?"], exit_label="no",
         exit_lines=[("no load: 9 W_NOT_LOADED (checked first)", dict(color="#5C0716")),
                     ("    or 12 ADJ_NOT_LOADED, MISSING_* flags", dict(color="#5C0716")),
                     "a load: code 0, COMPUTE_SKIPPED", "    (a load-only call is a success)"], exit_h=86,
         exit_kind="ok")
    step("d", 70, "cached shape = this call's ?", ["for a cache not loaded in this call"], exit_label="no",
         exit_lines=["10 W_SHAPE_MISMATCH (ws, f_in, f_out)", "13 ADJ_SHAPE_MISMATCH (N, E)"], exit_h=50)
    step("pl", 56, "flag COMPUTED: ⌈f_out / 16⌉ tiles", ["projection, then aggregation, per tile"],
         exit_label="bad sparse X", exit_lines=["6 CSR_X_INVALID (output still written,", "    SAFE_MODE clamps)"],
         exit_h=50)
    st = step("ok", 56, "status words, unless status_out is NULL",
              ["code, flags | Q << 16 | rev << 24, N, E, profile"])
    done = s.box(X + 90, y, Wm - 180, 34, title="ap_done", kind="ok", size=F_SMALL, title_size=F_SMALL, rx=17)
    s.line([st["b"], done["t"]], color=INK, sw=1.6)
    # every exit continues to the status words
    xr = EX + EW + 10
    for e in exits:
        s.line([e["r"], (xr, e["cy"])], color=MUTED, sw=1.2, dash="4,3", head=False)
    s.line([(xr, exits[0]["cy"]), (xr, st["cy"]), (st["r"][0], st["cy"])], color=MUTED, sw=1.2, dash="4,3")
    s.label(xr - 6, st["cy"] - 8, "every exit writes the status words", color=MUTED, anchor="end")
    s.raw(f'<!-- height used: {y + 34} -->')
    if y + 34 > H:
        raise Overflow(f"call_flow needs {y + 34}px")
    return s


def fig_tiling() -> SVG:
    H = 860
    s = SVG(W, H, "GNNACC: output tiling and the work of one call",
            "Top: Y = A (X Wᵀ) computed in tiles of 16 output columns; X is read from DDR once per tile, "
            "the projection fills h_tile, the aggregation turns it into the tile's output columns. Bottom: "
            "loop iterations of one call of the CIFAR-100 notebook (N = 1024, E = 4096, f = 16) for the earlier "
            "and the revised kernel, from tools/gnnacc_resources.py: a lower bound at one iteration per clock.")
    s.text(14, 30, "a   Tiling of one call (example f_in = 24, f_out = 40: tiles of 16, 16 and 8 columns)",
           size=F_TITLE, bold=True)
    my, mh = 92, 200

    def mlabel(x, w, name, dims, dims2=None):
        s.text(x + w / 2, my - 10, name, size=F_BODY, anchor="middle", bold=True)
        s.text(x + w / 2, my + mh + 20, dims, size=F_SMALL, anchor="middle", color=MUTED)
        if dims2:
            s.text(x + w / 2, my + mh + 37, dims2, size=F_SMALL, anchor="middle", color=MUTED)

    def htile(x):
        s.rect(x, my, 56, mh, kind="bram", dash="5,3", rx=2)
        mlabel(x, 56, "h_tile", "N × 16", "int32")

    # equation 1: projection
    s.rect(20, my, 72, mh, kind="ddr", rx=2)
    mlabel(20, 72, "X", "N × f_in", "DDR")
    s.text(104, my + mh / 2 + 8, "·", size=26, anchor="middle")
    wx = 118
    for i, (w_, lab) in enumerate(((70, "t0"), (70, "t1"), (36, "t2"))):
        xx = wx + sum((70, 70, 36)[:i])
        s.rect(xx, my, w_, 64, kind="pl", rx=1, fill=("#FCE6CC" if i != 1 else "#F2B36B"))
        s.text(xx + w_ / 2, my + 38, lab, size=F_SMALL, anchor="middle")
    mlabel(wx, 176, "Wᵀ (W_cache)", "")
    s.text(wx + 88, my + 84, "f_in × f_out, on chip", size=F_SMALL, anchor="middle", color=MUTED)
    s.text(wx + 88, my + 101, "t1 = columns 16 .. 31", size=F_SMALL, anchor="middle", color=MUTED)
    s.text(306, my + mh / 2 + 8, "=", size=22, anchor="middle")
    htile(322)
    s.text(20, my + mh + 64, "projection: per node, f_in steps × 16 lanes", size=F_SMALL, color=ARROW["pl"],
           within=(14, 470))
    # equation 2: aggregation
    ax_ = 498
    s.rect(ax_, my, 200, mh, kind="white", rx=2)
    import random
    rnd = random.Random(3)
    for _ in range(120):
        px, py = rnd.random() * 190 + 4, rnd.random() * 190 + 4
        s.rect(ax_ + px, my + py, 4, 4, kind="pl", rx=0.5, sw=0.6)
    mlabel(ax_, 200, "A (adjacency cache)", "N × N, E non-zeros", "CSR, on chip")
    s.text(ax_ + 212, my + mh / 2 + 8, "·", size=26, anchor="middle")
    htile(ax_ + 226)
    s.text(ax_ + 296, my + mh / 2 + 8, "=", size=22, anchor="middle")
    yx = ax_ + 312
    for i, w_ in enumerate((52, 52, 26)):
        xx = yx + sum((52, 52, 26)[:i])
        s.rect(xx, my, w_, mh, kind="ddr", rx=1, fill=("#ECE4F4" if i != 1 else "#C9B3E3"))
        s.text(xx + w_ / 2, my + mh / 2 + 5, f"t{i}", size=F_SMALL, anchor="middle")
    mlabel(yx, 130, "Y (out)", "N × f_out", "DDR")
    s.text(ax_, my + mh + 64, "aggregation: E edge steps × 16 lanes, then sat32", size=F_SMALL,
           color=ARROW["pl"], within=(ax_ - 4, 946))
    # notes
    ny = 402
    notes = [
        "Per tile, in order: the projection reads every row of X from DDR (dense: N·f_in bytes; sparse: the stored",
        "entries) and writes h_tile; then the aggregation walks all E edges and writes 16 output columns per node.",
        "So X is read ⌈f_out/16⌉ times per call, the stages never overlap (no DATAFLOW), and a partial last tile",
        "(len < 16) leaves lanes idle. Columns f_out .. out_stride − 1 of out are never written.",
    ]
    for i, t in enumerate(notes):
        s.text(20, ny + i * 19, t, size=F_SMALL, within=(14, 946))
    # schedule (iteration model)
    s.text(14, 500, "b   Loop iterations of one call in the notebook (N = 1024, E = 4096, f_in = f_out = 16)",
           size=F_TITLE, bold=True)
    s.text(14, 522, "tools/gnnacc_resources.py model: one iteration per clock is a lower bound (100 MHz: 1 µs "
           "per 100 iterations); not measured", size=F_SMALL, color=MUTED)
    rows = [("earlier kernel (W and A loaded)", res.iterations(nodes=1024, edges=4096, f_in=16, f_out=16, original=True)),
            ("revised kernel, first head", res.iterations(nodes=1024, edges=4096, f_in=16, f_out=16)),
            ("revised kernel, later heads (W cached)", res.iterations(nodes=1024, edges=4096, f_in=16, f_out=16,
                                                                     load_w=False))]
    x0, scale = 300, 420 / 103425
    seg = [("load_w", "load W", "#B07CC6"), ("load_adj", "load A", "#7E57B8"),
           ("projection", "projection", "#E39B4C"), ("aggregation", "aggregation", "#8F4A00")]
    by = 548
    for i, (lab, it) in enumerate(rows):
        yy = by + i * 62
        s.text(x0 - 10, yy + 20, lab, size=F_SMALL, anchor="end", within=(14, x0))
        xx = x0
        for key, _, col in seg:
            wv = it[key] * scale
            if wv > 0:
                s.rect(xx, yy + 4, max(wv, 1.5), 24, kind="white", rx=1, sw=0.8, fill=col, stroke="#FFFFFF")
            xx += wv
        s.text(xx + 8, yy + 21, f"{it['total']:,} iterations  ≥ {it['total'] / 100:,.0f} µs".replace(",", " "),
               size=F_SMALL, within=(x0, 950))
        s.text(x0, yy + 46, "  ".join(f"{n} {it[k]:,}".replace(",", " ") for k, n, _ in seg if it[k]), size=F_SMALL,
               color=MUTED, within=(x0, 950))
    ly = by + 3 * 62 + 6
    lx = x0
    for key, name, col in seg:
        s.rect(lx, ly - 12, 16, 14, kind="white", rx=1, sw=0.8, fill=col, stroke="#FFFFFF")
        s.text(lx + 22, ly, name, size=F_SMALL)
        lx += 22 + text_width(name, F_SMALL) + 26
    per_batch = [32 * rows[0][1]["total"], rows[1][1]["total"] + 31 * rows[2][1]["total"]]
    s.text(14, ly + 40, f"One batch = 32 heads: earlier kernel {per_batch[0]:,} iterations (≥ {per_batch[0] / 1e5:.1f} ms), "
           f"revised {per_batch[1]:,} (≥ {per_batch[1] / 1e5:.1f} ms).".replace(",", " "), size=F_BODY,
           within=(14, 946))
    s.text(14, ly + 62, "The earlier loaders iterated over the MAX_* bounds whatever the shape (65 536 + 17 409); the "
           "revised ones over f_out·f_in", size=F_SMALL, color=MUTED, within=(14, 946))
    s.text(14, ly + 80, "and N + 1 + E, and the notebook now loads the identity W once instead of once per head. "
           "Projection and aggregation are unchanged.", size=F_SMALL, color=MUTED, within=(14, 946))
    return s


def cells(s: SVG, x, y, values, cw=40, ch=26, kind="ddr", hi=None, label=None, idx=True, mono=True):
    """A row of array cells with values (and indices above)."""
    for i, v in enumerate(values):
        k = kind if not (hi and i in hi) else "pl"
        s.rect(x + i * cw, y, cw, ch, kind=k, rx=1, sw=1.0)
        t = str(v)
        if text_width(t, F_SMALL, mono=mono) > cw - 4:
            raise Overflow(f"cell value '{t}' too wide")
        s.text(x + i * cw + cw / 2, y + ch / 2 + 5, t, size=F_SMALL, anchor="middle", mono=mono)
        if idx:
            s.text(x + i * cw + cw / 2, y - 5, str(i), size=F_SMALL, anchor="middle", color=MUTED)
    if label:
        s.text(x - 10, y + ch / 2 + 5, label, size=F_SMALL, anchor="end", mono=True)


def fig_memory_layout() -> SVG:
    H = 850
    s = SVG(W, H, "GNNACC buffer layouts and status words",
            "a: a five-node graph and its CSR arrays as GNNACC reads them (rows = destination nodes i, "
            "columns = neighbours j). b: dense X, W and out with their strides. c: the eight status words "
            "and the bit fields of word 1.")
    s.text(14, 30, "a   Adjacency as CSR: row i lists the neighbours j that node i aggregates from",
           size=F_TITLE, bold=True)
    # graph drawing
    pos = {0: (70, 110), 1: (190, 80), 2: (250, 170), 3: (60, 220), 4: (170, 240)}
    edges = [(0, 1), (0, 3), (1, 0), (1, 2), (1, 4), (2, 2), (4, 0), (4, 3)]
    for i, j in edges:
        (x1, y1), (x2, y2) = pos[i], pos[j]
        if i == j:
            s.raw(f'<path d="M{x1 + 14:.0f},{y1 - 8:.0f} C{x1 + 50:.0f},{y1 - 40:.0f} {x1 + 50:.0f},{y1 + 30:.0f} '
                  f'{x1 + 16:.0f},{y1 + 6:.0f}" fill="none" stroke="{ARROW["muted"]}" stroke-width="1.3" '
                  f'marker-end="url(#ah{ARROW["muted"].strip("#")})"/>')
            s.colors_used.add(ARROW["muted"])
            continue
        d = math.hypot(x2 - x1, y2 - y1)
        ux, uy = (x2 - x1) / d, (y2 - y1) / d
        off = 5 if (j, i) in edges else 0
        nx, ny = -uy * off, ux * off
        s.line([(x1 + ux * 18 + nx, y1 + uy * 18 + ny), (x2 - ux * 20 + nx, y2 - uy * 20 + ny)],
               color=ARROW["muted"], sw=1.3)
    for n, (x, y) in pos.items():
        s.raw(f'<circle cx="{x}" cy="{y}" r="17" fill="#FFFFFF" stroke="{INK}" stroke-width="1.4"/>')
        s.text(x, y + 5, str(n), size=F_BODY, anchor="middle", bold=True)
    s.text(30, 296, "edge i → j: node i adds a_ij · h_j", size=F_SMALL, color=MUTED)
    s.text(30, 313, "node 3 has no edges (empty row)", size=F_SMALL, color=MUTED)
    rp = [0, 2, 5, 6, 6, 8]
    ci = [1, 3, 0, 2, 4, 2, 0, 3]
    av = [64, 32, 127, -5, 10, 100, 7, -127]
    X0 = 440
    cells(s, X0, 82, rp, label="row_ptr", hi={1, 2})
    s.text(X0 + 6 * 40 + 10, 100, "int32 [N + 1]", size=F_SMALL, color=MUTED)
    cells(s, X0, 162, ci, label="col_idx", hi={2, 3, 4})
    s.text(X0 + 8 * 40 + 10, 180, "int32 [E]", size=F_SMALL, color=MUTED)
    cells(s, X0, 214, av, label="adj_val", hi={2, 3, 4}, idx=False)
    s.text(X0 + 8 * 40 + 10, 232, "int8 [E]", size=F_SMALL, color=MUTED)
    s.text(X0, 128, "row 1: row_ptr[1] = 2 to row_ptr[2] = 5 → edges 2, 3, 4 → neighbours 0, 2, 4",
           size=F_SMALL, color=ARROW["pl"], within=(X0 - 10, 946))
    rules = ["Checked while loading: row_ptr[0] = 0, non-decreasing, row_ptr[N] = E,",
             "0 ≤ col_idx < N (else 5 CSR_A_INVALID). Values are saturated to Q",
             "bits; at Q = 1 every value, 0 included, becomes ±1. Sparse X has the",
             "same layout: x_row_ptr [N+1], x_col_idx (k < f_in), x_val [x_nnz]."]
    for i, t in enumerate(rules):
        s.text(X0 - 60, 272 + i * 17, t, size=F_SMALL, color=INK, within=(300, 946))
    # dense layouts
    s.text(14, 362, "b   Dense arrays: row-major, row stride ≥ row length; padding is never read or written",
           size=F_TITLE, bold=True)

    def grid(x, y, rows, cols, used, kind, name, desc, cw=26, ch=22):
        for r in range(rows):
            for c in range(cols):
                k = kind if c < used else "white"
                s.rect(x + c * cw, y + r * ch, cw, ch, kind=k, rx=0, sw=0.8,
                       dash=None if c < used else "3,2")
        s.text(x, y - 8, name, size=F_BODY, bold=True)
        for i, t in enumerate(desc):
            s.text(x, y + rows * ch + 18 + i * 17, t, size=F_SMALL, color=MUTED, within=(x - 2, x + 300))
    grid(20, 396, 4, 8, 6, "ddr", "x_dense", ["int8, element [i][k] at i·xs + k", "k < f_in (6), xs = 8: 2 unused",
                                               "read once per output tile"])
    grid(330, 396, 4, 8, 6, "ddr", "W", ["int8, W[o][k] at o·ws + k (row = output", "feature o), ws ≥ f_in;",
                                          "read only by load_w = 1"])
    grid(640, 396, 4, 10, 7, "ddr", "out", ["int32, Y[i][o] at i·os + o", "o < f_out written (7), os = 10:",
                                             "columns 7 .. 9 left untouched"])
    # status words
    s.text(14, 610, "c   status_out: eight int32 words written at the end of every call (unless status_out is NULL)",
           size=F_TITLE, bold=True, within=(10, 950))
    words = [("[0]", "code"), ("[1]", "flags"), ("[2]", "N"), ("[3]", "E"), ("[4]", "tiles"),
             ("[5]", "proj. iter."), ("[6]", "agg. iter."), ("[7]", "load iter.")]
    for i, (a_, b_) in enumerate(words):
        s.box(20 + i * 114, 630, 108, 50, title=a_, lines=[b_], kind="pl" if i == 1 else "white", size=F_SMALL,
              title_size=F_SMALL, pad=4)
    s.text(20 + 4 * 114, 700, "[4..7]: loop iterations, only with profile_enable = 1 (else 0)", size=F_SMALL,
           color=MUTED, within=(14, 946))
    # bit fields of word 1
    fields = [("31..24", "revision", 150, "ic"), ("23..20", "0", 60, "white"), ("19..16", "Q bits", 90, "ic"),
              ("15..9", "0", 90, "white")] + [(str(b_), n, 50, "pl") for b_, n in
                                               ((8, "PRF"), (7, "ABT"), (6, "CMP"), (5, "SKP"), (4, "MA"),
                                                (3, "MW"), (2, "LA"), (1, "LW"), (0, "CLR"))]
    bx, by = 20, 742
    s.text(bx, by - 26, "word [1], bit fields:", size=F_SMALL, bold=True)
    for bits, name, w_, k in fields:
        s.box(bx, by, w_, 32, title=name, kind=k, size=F_SMALL, title_size=F_SMALL, title_bold=False, pad=3, rx=0,
              sw=0.9)
        s.text(bx + w_ / 2, by - 6, bits, size=F_SMALL, anchor="middle", color=MUTED)
        bx += w_
    key = ["CLR cleared, LW / LA loaded W / A, MW / MA missing W / A, SKP compute skipped (load-only call),",
           "CMP computed, ABT aborted, PRF profile words valid. Bits 19..16: GNNACC_Q_BITS; bits 31..24: status-",
           "layout revision (0 in bitstreams built from the earlier kernel, which leave bits 8..31 at 0)."]
    for i, t in enumerate(key):
        s.text(20, by + 56 + i * 18, t, size=F_SMALL, within=(14, 946))
    return s


def fig_quantization() -> SVG:
    H = 860
    s = SVG(W, H, "GNNACC quantisation and arithmetic widths",
            "a: how an int8 container value becomes a Q-bit operand for Q = 8, 4, 2, 1. b: the arithmetic of "
            "one output value with its widths and the bounds that follow from them. c: how the notebook maps "
            "one GAT head onto one call.")
    s.text(14, 30, "a   Q(): int8 container value (DDR) → Q-bit operand; saturating, symmetric, Q = 1 bipolar",
           size=F_TITLE, bold=True, within=(10, 950))
    pw, ph, gap, x0, y0 = 200, 150, 34, 40, 64
    for i, q in enumerate((8, 4, 2, 1)):
        px = x0 + i * (pw + gap)
        qm = 1 if q == 1 else (1 << (q - 1)) - 1
        # axes: x in [-128, 127], y in [-qm*1.15, qm*1.15]
        def X(v):
            return px + (v + 128) / 255 * pw
        def Y(v):
            return y0 + ph / 2 - v / (qm * 1.25) * (ph / 2)
        s.line([(px, Y(0)), (px + pw, Y(0))], color="#9A9A9A", sw=1.0, head=False)
        s.line([(X(0), y0), (X(0), y0 + ph)], color="#9A9A9A", sw=1.0, head=False)
        if q == 1:
            pts = [(X(-128), Y(-1)), (X(-1), Y(-1))]
            s.line(pts, color=ARROW["pl"], sw=2.4, head=False)
            s.line([(X(0), Y(1)), (X(127), Y(1))], color=ARROW["pl"], sw=2.4, head=False)
            s.raw(f'<circle cx="{X(0):.1f}" cy="{Y(1):.1f}" r="4.5" fill="{ARROW["pl"]}"/>')
            s.text(X(0) + 8, Y(1) - 10, "0 → +1", size=F_SMALL, color=INK)
        else:
            pts = [(X(-128), Y(-qm)), (X(-qm), Y(-qm)), (X(qm), Y(qm)), (X(127), Y(qm))]
            s.line(pts, color=ARROW["pl"], sw=2.4, head=False)
        s.text(px + pw, Y(qm) - 8 if q != 1 else Y(1) + 22, f"+{qm}", size=F_SMALL, anchor="end", color=INK)
        s.text(px, Y(-qm) + 18 if q != 1 else Y(-1) - 8, f"−{qm}", size=F_SMALL, anchor="start", color=INK)
        s.text(px, y0 + ph + 20, "−128", size=F_SMALL, color=MUTED)
        s.text(px + pw, y0 + ph + 20, "127", size=F_SMALL, anchor="end", color=MUTED)
        s.text(px + pw / 2, y0 - 6, f"Q = {q}", size=F_BODY, anchor="middle", bold=True)
        sub = {8: "[−127, 127]: −128 → −127", 4: "[−7, 7], ap_int<4>", 2: "[−1, 1], ap_int<2>",
               1: "{−1, +1}, ap_int<2>"}[q]
        s.text(px + pw / 2, y0 + ph + 40, sub, size=F_SMALL, anchor="middle", within=(px - 16, px + pw + 16))
    s.text(40, 280, "Horizontal: int8 value in DDR (−128 .. 127); vertical: the operand used by the multipliers.",
           size=F_SMALL, color=MUTED, within=(14, 946))
    s.text(40, 298, "Every operand passes through Q: X when it is read, W when it is cached, adjacency values when "
           "they are used. DDR always", size=F_SMALL, within=(14, 946))
    s.text(40, 315, "holds int8. At Q = 1 dense X turns every 0 into +1 while sparse X skips absent entries, so "
           "the two X formats differ there.", size=F_SMALL, within=(14, 946))
    # arithmetic chain
    s.text(14, 356, "b   One output value: widths, and the bounds they imply (from the types; Q = 8, MAX_F_IN = 256)",
           size=F_TITLE, bold=True, within=(10, 950))
    yb = 380
    chain = [("Q(x), Q(w)", ["Q-bit operands", "|·| ≤ 127"], "pl"),
             ("product", ["|x·w| ≤ 127²", "= 16 129"], "pl"),
             ("projection sum", ["ap_int<32>", "over f_in terms", "|h| ≤ 4 129 024"], "pl"),
             ("h_tile", ["int32, on chip"], "bram"),
             ("aggregation sum", ["ap_int<64>", "over deg terms", "no overflow"], "pl"),
             ("sat32 → out", ["int32 in DDR", "clips at 2³¹ − 1"], "ddr")]
    bw, bh, bx = 138, 96, 14
    prev = None
    for i, (t, ls, k) in enumerate(chain):
        b = s.box(bx + i * (bw + 20), yb, bw, bh, title=t, lines=ls, kind=k, size=F_SMALL, title_size=F_SMALL, pad=6,
                  dash="5,3" if k == "bram" else None)
        if prev:
            s.line([prev["r"], b["l"]], color=ARROW["pl"], sw=1.8)
        prev = b
    notes = [
        "With f_in ≤ 256: |h| ≤ 256 · 16 129 = 4 129 024 < 2²³. The 32-bit projection sum cannot wrap while",
        "f_in · QMAX² < 2³¹ (f_in ≤ 133 144 at Q = 8), so never at the supported sizes; the 64-bit aggregation sum cannot",
        "overflow either. The int32 output can saturate: at Q = 8, f_in = 256 and extreme values a node needs 5 or more",
        "edges to pass 2³¹ − 1 (4 · 127 · 4 129 024 < 2³¹ − 1 < 5 · 127 · 4 129 024). tb_gnnacc.cpp tests saturation.",
    ]
    for i, t in enumerate(notes):
        s.text(14, yb + bh + 26 + i * 18, t, size=F_SMALL, within=(10, 950))
    # GAT mapping
    s.text(14, 600, "c   One GAT head as one GNNACC call (notebook, gat_pl.GATAggregatorPL), Q ≥ 2",
           size=F_TITLE, bold=True)
    yc = 622
    left = [("Wh = xq W  (float, N × 16)", "s = max|Wh| / QMAX per head"),
            ("α (float, E): softmax per node", "over its k = 4 neighbours")]
    lb1 = s.box(14, yc, 270, 60, title=left[0][0], lines=[left[0][1]], kind="ps", size=F_SMALL, title_size=F_SMALL)
    lb2 = s.box(14, yc + 84, 270, 60, title=left[1][0], lines=[left[1][1]], kind="ps", size=F_SMALL,
                title_size=F_SMALL)
    q1 = s.box(318, yc, 190, 60, title="x = round(Wh / s)", lines=["int8, |x| ≤ QMAX"], kind="ps", size=F_SMALL,
               title_size=F_SMALL)
    q2 = s.box(318, yc + 84, 190, 60, title="a = round(α · QMAX)", lines=["int8 in [0, QMAX]"], kind="ps",
               size=F_SMALL, title_size=F_SMALL)
    ip = s.box(536, yc + 20, 180, 104, title="gnnacc_0", lines=["W = identity (16 × 16)", "loaded once per batch",
                                                                "y = Σ_j a_ij · x_j"], kind="pl", size=F_SMALL,
               title_size=F_SMALL)
    out = s.box(746, yc + 34, 200, 76, title="h ≈ y · s / QMAX", lines=["then + bias, ELU", "(float, N × 16)"],
                kind="ps", size=F_SMALL, title_size=F_SMALL)
    s.line([lb1["r"], q1["l"]], color=ARROW["ctrl"], sw=1.6)
    s.line([lb2["r"], q2["l"]], color=ARROW["ctrl"], sw=1.6)
    s.line([q1["r"], (524, q1["cy"]), (524, ip["y"] + 30), (ip["x"], ip["y"] + 30)], color=ARROW["data"], sw=1.6)
    s.line([q2["r"], (524, q2["cy"]), (524, ip["y"] + 74), (ip["x"], ip["y"] + 74)], color=ARROW["data"], sw=1.6)
    s.line([ip["r"], out["l"]], color=ARROW["data"], sw=1.6)
    s.label(524, q1["cy"] - 8, "X", color=ARROW["data"])
    s.label(524, q2["cy"] + 20, "A values", color=ARROW["data"])
    notes = [
        "Rounding bound (when each node's α sums to 1): |h − Σ α_ij Wh_j| ≤ s · (1/2 + deg/2 + deg/(2·QMAX)) per value.",
        "At Q = 1 the identity W becomes all +1 and every α becomes +1, so this mapping is refused for Q = 1. The",
        "earlier notebook used 127 for QMAX whatever the bitstream: correct only for Q = 8.",
    ]
    for i, t in enumerate(notes):
        s.text(14, yc + 176 + i * 18, t, size=F_SMALL, within=(10, 950))
    return s


def fig_notebook_dataflow() -> SVG:
    H = 840
    s = SVG(W, H, "CIFAR-100 notebook: data flow and where GNNACC sits",
            "Top: the feature cache built once. Middle: one batch through the model, with the neighbour "
            "aggregation of each of the 32 heads done on the PS (training) or on GNNACC (PL evaluation). Bottom: "
            "what happens after every epoch.")

    def row_title(y, t):
        s.text(14, y, t, size=F_TITLE, bold=True)

    def chain(y, items, h=74, x0=14, gap=22, total=932):
        n = len(items)
        w_ = (total - gap * (n - 1)) / n
        out = []
        for i, (t, ls, k) in enumerate(items):
            b = s.box(x0 + i * (w_ + gap), y, w_, h, title=t, lines=ls, kind=k, size=F_SMALL, title_size=F_SMALL,
                      pad=6)
            if out:
                s.line([out[-1]["r"], b["l"]], color=ARROW["ctrl"], sw=1.6)
            out.append(b)
        return out
    row_title(30, "a   Once: feature cache (PS, hours on the Ultra96's CPU)")
    chain(46, [("CIFAR-100 image", ["3 × 128 × 128", "(resized 32 → 128)"], "ps"),
               ("MobileNetV2", ["ImageNet weights,", "frozen; features"], "ps"),
               ("4 × 4 patches", ["16 nodes ×", "1280 channels"], "ps"),
               ("PCA to 16", ["fitted on 400", "training images"], "ps"),
               ("cache file", ["[N, 16, 16] float32", "train 51 MB"], "ddr")])
    s.text(14, 144, "CACHE_VARIANT \"clean\" (default): training features of un-augmented images; \"pl18\": one "
           "frozen random augmentation", size=F_SMALL, color=MUTED, within=(10, 950))
    s.text(14, 161, "per training image, as in the PL-18 notebook.", size=F_SMALL, color=MUTED, within=(10, 950))
    row_title(196, "b   One batch: 64 images = 1024 nodes; the model (gat_cifar.CachedGAT16Wide)")
    r1 = chain(212, [("cached features", ["64 × 16 × 16"], "ddr"),
                     ("LSQ, 8 bit", ["learned step per", "channel, xq"], "ps"),
                     ("kNN graph", ["cosine, k = 4 per", "image, no self loop"], "ps"),
                     ("4096 edges", ["block-diagonal:", "edges stay in images"], "ps")])
    # head block
    hy = 320
    s.rect(14, hy, 932, 236, kind="ps_bg", rx=10, sw=1.4, dash="6,4")
    s.text(26, hy + 22, "× 32 heads (time-multiplexed, each 16 → 16)", size=F_SMALL, bold=True)
    hb1 = s.box(26, hy + 36, 186, 82, title="Wh = xq W", lines=["W: 16 × 16 per head", "N × 16 float"], kind="ps",
                size=F_SMALL, title_size=F_SMALL)
    hb2 = s.box(230, hy + 36, 276, 82, title="attention α", lines=["e = LeakyReLU(a_l·Wh_i + a_r·Wh_j)",
                                                                 "softmax over each node's 4 edges"], kind="ps",
                size=F_SMALL, title_size=F_SMALL)
    agg_ps = s.box(546, hy + 36, 230, 72, title="aggregation on the PS", lines=["h_i = Σ_j α_ij Wh_j", "training, CPU evaluation"],
                   kind="ps", size=F_SMALL, title_size=F_SMALL)
    agg_pl = s.box(546, hy + 124, 230, 98, title="aggregation on GNNACC", lines=["X = Q(Wh), A values = Q(α)",
                                                                              "W = identity, one call per head",
                                                                              "PL evaluation; verify = bit-exact"],
                   kind="pl", size=F_SMALL, title_size=F_SMALL)
    elu = s.box(806, hy + 86, 128, 72, title="+ bias, ELU", lines=["N × 16"], kind="ps", size=F_SMALL,
                title_size=F_SMALL)
    s.line([hb1["r"], hb2["l"]], color=ARROW["ctrl"], sw=1.6)
    s.line([hb2["r"], (526, hb2["cy"]), (526, agg_ps["cy"]), agg_ps["l"]], color=ARROW["ctrl"], sw=1.6)
    s.line([(526, agg_ps["cy"]), (526, agg_pl["cy"]), agg_pl["l"]], color=ARROW["ctrl"], sw=1.6)
    s.line([agg_ps["r"], (792, agg_ps["cy"]), (792, elu["cy"]), elu["l"]], color=ARROW["ctrl"], sw=1.6)
    s.line([agg_pl["r"], (792, agg_pl["cy"]), (792, elu["cy"])], color=ARROW["data"], sw=1.6, head=False)
    s.text(26, hy + 150, "The two aggregations share every other line of code:", size=F_SMALL, color=MUTED)
    s.text(26, hy + 167, "they differ only in Q(Wh), Q(α) and the integer sum.", size=F_SMALL, color=MUTED)
    s.text(26, hy + 192, "GNNACC call per head: N = 1024, E = 4096, f_in = f_out = 16;", size=F_SMALL, color=MUTED)
    s.text(26, hy + 209, "the CSR structure is written once per batch, the values per head.", size=F_SMALL,
           color=MUTED)
    s.line([r1[-1]["b"], (r1[-1]["cx"], hy)], color=ARROW["ctrl"], sw=1.6)
    r2y = hy + 256
    r2 = chain(r2y, [("concat", ["1024 × 512"], "ps"), ("mean per image", ["64 × 512, + mean", "of xq (64 × 16)"], "ps"),
                     ("MLP", ["528 → 512 → 256", "ReLU, dropout 0.3"], "ps"),
                     ("cosine classifier", ["scale 20 (learned),", "100 classes"], "ps"),
                     ("logits", ["64 × 100"], "ps")])
    s.line([(elu["cx"], elu["b"][1]), (elu["cx"], hy + 236 + 6), (r2[0]["cx"], hy + 236 + 6), (r2[0]["cx"], r2y)],
           color=ARROW["ctrl"], sw=1.6)
    row_title(r2y + 112, "c   After every epoch (training on the PS: AdamW, cosine schedule, label smoothing 0.05)")
    r3 = chain(r2y + 128, [("validation, CPU", ["5 000 images held", "out of training"], "ps"),
                           ("PL probe", ["1 batch, 32 heads,", "word by word"], "pl"),
                           ("validation, PL", ["same images,", "every head on PL"], "pl"),
                           ("board health", ["temperature, CPU", "clock, memory"], "ps"),
                           ("log + checkpoint", ["log.csv / .jsonl,", "last.pt, best.pt"], "ddr")], h=74)
    s.text(14, r2y + 228, "Model selection on the validation accuracy (CPU path by default); the CIFAR-100 test set "
           "is evaluated once, with best.pt, at the end.", size=F_SMALL, color=MUTED, within=(10, 950))
    s.text(14, r2y + 246, "An IP error stops that epoch's PL evaluation and is logged; probe mismatches with status 0 "
           "flag a hardware fault.", size=F_SMALL, color=MUTED, within=(10, 950))
    if r2y + 260 > H:
        raise Overflow("notebook_dataflow too tall")
    return s


def fig_sequence() -> SVG:
    H = 1040
    s = SVG(W, H, "One batch on GNNACC: PS and PL step by step",
            "Sequence of one evaluation batch with the PL path: setup once per session, the CSR structure once "
            "per batch, and for each of the 32 heads the quantised inputs, one IP call and the dequantised "
            "result. Arrows into and out of DDR are AXI or CPU memory traffic.")
    cols = {"nb": (88, "notebook,", "gat_cifar (PS)", "ps"), "agg": (276, "GATAggregatorPL", "(PS)", "ps"),
            "drv": (464, "GNNACCDriver", "(PS)", "ps"), "ddr": (652, "DDR buffers", "(CMA)", "ddr"),
            "ip": (858, "gnnacc_0", "(PL)", "pl")}
    for k, (x, a_, b_, kind) in cols.items():
        s.box(x - 82, 14, 164, 50, title=a_, lines=[b_], kind=kind, size=F_SMALL, title_size=F_SMALL)
        s.line([(x, 64), (x, H - 16)], color="#B5B5B5", sw=1.2, dash="4,4", head=False)

    def msg(y, a, b, label, color=ARROW["ctrl"], dash=None, label_side="above"):
        xa, xb = cols[a][0], cols[b][0]
        if a == b:
            s.line([(xa, y - 8), (xa + 36, y - 8), (xa + 36, y + 8), (xa + 4, y + 8)], color=color, sw=1.5)
            s.label(xa + 44, y + 5, label, color=INK, anchor="start", bg=True)
            return
        s.line([(xa, y), (xb + (-4 if xb > xa else 4), y)], color=color, sw=1.5, dash=dash)
        mid = (xa + xb) / 2
        s.label(mid, y - 6, label, color=INK)

    def section(y, t):
        s.raw(f'<rect x="14" y="{y - 15:.0f}" width="932" height="22" fill="#F2F2F2" stroke="none"/>')
        s.text(22, y + 1, t, size=F_SMALL, bold=True)
    y = 94
    section(y, "once per session: load_gnnacc()")
    y += 34
    msg(y, "nb", "drv", "Overlay(gnnacc_q8.bit + .hwh), checks")
    y += 32
    msg(y, "drv", "ip", "clear_state = 1, ap_start  (AXI4-Lite)")
    y += 32
    msg(y, "ip", "ddr", "status words", color=ARROW["data"])
    y += 32
    msg(y, "ip", "drv", "ap_done", dash="6,3")
    y += 32
    msg(y, "ddr", "drv", "status: code 0, Q bits, revision", color=ARROW["data"])
    y += 44
    section(y, "once per batch: set_graph(src, dst, n)")
    y += 34
    msg(y, "nb", "agg", "edges of the kNN graph")
    y += 32
    msg(y, "agg", "ddr", "row_ptr, col_idx (sorted by source)", color=ARROW["data"])
    y += 44
    section(y, "for each of the 32 heads: aggregate(Wh, α)")
    y += 34
    msg(y, "nb", "nb", "Wh = xq W, α (PyTorch)")
    y += 34
    msg(y, "nb", "agg", "Wh [N, 16], α [E]")
    y += 32
    msg(y, "agg", "ddr", "x = Q(Wh / s), adj_val = Q(α · QMAX)", color=ARROW["data"])
    y += 32
    msg(y, "agg", "drv", "run_dense(load_w: first head, load_adj: 1)")
    y += 32
    msg(y, "drv", "drv", "buffer size and width checks")
    y += 34
    msg(y, "drv", "ip", "15 scalars, 10 pointers; flush; ap_start")
    y += 32
    msg(y, "ddr", "ip", "first head only: W (gmem4) → W_cache", color=ARROW["data"])
    y += 32
    msg(y, "ddr", "ip", "row_ptr, col_idx, adj_val → caches + check", color=ARROW["data"])
    y += 32
    msg(y, "ddr", "ip", "x rows (gmem3) → projection → h_tile", color=ARROW["data"])
    y += 32
    msg(y, "ip", "ddr", "aggregation → out (gmem5)", color=ARROW["data"])
    y += 32
    msg(y, "ip", "ddr", "status words (gmem5)", color=ARROW["data"])
    y += 32
    msg(y, "ip", "drv", "ap_done (polled, 10 s timeout)", dash="6,3")
    y += 32
    msg(y, "ddr", "drv", "invalidate; status ≠ 0 → GNNACCError", color=ARROW["data"])
    y += 32
    msg(y, "drv", "agg", "RunResult (status, flags, profile)")
    y += 32
    msg(y, "ddr", "agg", "out → y (int32)", color=ARROW["data"])
    y += 32
    msg(y, "agg", "agg", "verify: same call in the model")
    y += 34
    msg(y, "agg", "nb", "h = y · s / QMAX")
    y += 44
    section(y, "after 32 heads: ELU, concat, pooling, MLP and classifier on the PS")
    s.raw(f"<!-- used {y + 24} -->")
    if y + 24 > H:
        raise Overflow(f"sequence needs {y + 24}")
    return s


def fig_pl18_run():
    """The recorded PL-18 run (matplotlib, saved as SVG with text as paths)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator

    rows = list(csv.DictReader((REPO_GNNACC / "notebooks" / "runs" / "pl18_v3_recorded_log.csv").open()))
    ep = [int(r["epoch"]) for r in rows]
    tr = [float(r["train_acc"]) for r in rows]
    mins = [float(r["train_min"]) for r in rows]
    loss = [float(r["loss"]) for r in rows]
    ve = [int(r["epoch"]) for r in rows if r["val_acc"]]
    va = [float(r["val_acc"]) for r in rows if r["val_acc"]]
    best = max(range(len(va)), key=lambda i: va[i])
    chance = [e for e, v in zip(ve, va) if v == 0.01]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.titlesize": 9, "axes.labelsize": 9,
                         "legend.fontsize": 8, "xtick.labelsize": 7, "ytick.labelsize": 7, "axes.spines.top": False,
                         "axes.spines.right": False, "legend.frameon": False, "axes.titlelocation": "left",
                         "svg.fonttype": "path", "svg.hashsalt": "gnnacc", "savefig.bbox": "tight"})
    fig, axes = plt.subplots(3, 1, sharex=True, figsize=(7.2, 5.6),
                             gridspec_kw=dict(height_ratios=[2.2, 1.2, 1.2], hspace=0.62))
    GREY, BLUE, BLACK, ALARM = "#7A7A7A", "#0072B2", "#000000", "#C0143C"
    a, b, c = axes
    a.plot(ep, tr, color=GREY, lw=1.1, label="training accuracy (CPU path, running)")
    a.plot(ve, va, color=BLUE, lw=1.1, ls="--", marker="s", ms=2.2,
           label="printed \"val acc\": PL path on the CIFAR-100 test split (n = 10k)")
    a.annotate(f"peak {va[best]:.4f} at epoch {ve[best]}", xy=(ve[best], va[best]), xytext=(4, 0.585),
               fontsize=8, arrowprops=dict(arrowstyle="-", color=BLUE, lw=0.8, shrinkA=0, shrinkB=2), color=BLACK)
    a.annotate("epoch 110: 0.1469", xy=(110, 0.1469), xytext=(66, 0.165), fontsize=8, color=BLACK,
               arrowprops=dict(arrowstyle="-", color=BLUE, lw=0.8, shrinkA=0, shrinkB=2))
    a.annotate(f"epochs {chance[0]}–{chance[-1]}: 0.0100 each", xy=(chance[0], 0.01), xytext=(56, 0.055),
               fontsize=8, color=BLACK, arrowprops=dict(arrowstyle="-", color=BLUE, lw=0.8, shrinkA=0, shrinkB=2))
    a.set_ylim(-0.02, 1.02)
    a.set_ylabel("Accuracy")
    a.legend(loc="upper left", handlelength=2.2, borderaxespad=0.2)
    a.text(109.5, 0.93, "dotted: between epochs 110 and 111", ha="right", fontsize=8, color=ALARM)
    a.set_title(f"PL-evaluated accuracy peaks at {va[best]:.3f} (epoch {ve[best]}), is 1/100 from epoch {chance[0]}")
    b.plot(ep, mins, color=BLACK, lw=1.0, marker="o", ms=1.8)
    b.set_ylabel("Minutes")
    b.set_title(f"Training epoch time: {min(mins[:110]):.1f}–{max(mins[:110]):.1f} min to epoch 109, "
                f"{mins[110]:.1f} at 110, {min(mins[111:]):.1f}–{max(mins[111:]):.1f} after")
    c.plot(ep, loss, color=BLACK, lw=1.0)
    c.set_ylabel("Training loss")
    c.set_title(f"Training loss keeps falling ({loss[109]:.2f} at epoch 109, {loss[-1]:.2f} at epoch {ep[-1]})")
    for ax_, letter in zip(axes, "abc"):
        ax_.axvline(110.5, color=ALARM, lw=1.0, ls=":")
        ax_.text(-0.07, 1.06, letter, transform=ax_.transAxes, fontweight="bold", fontsize=10, va="bottom")
        ax_.margins(x=0.01)
    b.margins(y=0.15)
    c.margins(y=0.12)
    c.set_xlabel("Epoch")
    c.xaxis.set_major_locator(MaxNLocator(integer=True))
    fig.subplots_adjust(left=0.085, right=0.995, top=0.95, bottom=0.08)
    return fig


def fig_verification() -> SVG:
    H = 780
    s = SVG(W, H, "How GNNACC is checked, and what has not been run",
            "Each layer of the design with the checks that compare it against something independent: the C++ "
            "kernel against its testbenches and mutants, the Python model against the kernel, the host code "
            "against the model through an emulated IP, the build scripts against stand-in tools; and the checks "
            "that need Vitis, Vivado or the board, which were not run here.")
    layers = [
        ("HLS kernel (C++)", "pl", [
            ("3 testbenches × Q 1, 2, 4, 8 × csim / synth mode", "status paths, tails, dense = sparse, saturation", "run: all pass"),
            ("sanitisers and valgrind on the testbenches", "memory errors, undefined behaviour", "run: 0 reports"),
            ("35 mutants of the kernel (2 equivalent)", "do the testbenches notice a wrong kernel?", "run: 33 of 33"),
        ]),
        ("Python model (gnnacc_ref.py)", "ps", [
            ("model vs kernel: 6 random sequences per Q and mode", "every output word and status word", "run: equal"),
            ("legacy model vs the uploaded kernel", "2 592 calls, all Q and modes", "run: 0 diffs"),
        ]),
        ("Host code (pynq/, notebooks/)", "ps", [
            ("driver, GAT helper, sanity script vs emulated IP", "registers, errors, sizes, flush order, faults", "run: pass"),
            ("notebook end to end, synthetic data, emulated IP", "training, PL probe, resume, summary", "run: pass"),
        ]),
        ("Build flow (ultra96_overlay/, tools/)", "ic", [
            ("scripts and Tcl under stand-in vivado / v++", "timing gate, .hwh choice, reset, exits", "run: pass"),
            ("report, handoff and log parsers", "constructed fixtures, the recorded log", "run: pass"),
        ]),
        ("Needs AMD tools or the board", "white", [
            ("C synthesis, C/RTL co-simulation", "II, latency, resources; RTL = C++", "not run"),
            ("Vivado implementation, timing summary", "WNS / WHS ≥ 0 (now a build gate)", "not run"),
            ("board: sanity notebook, per-epoch probe", "PL = model word by word, in place", "not run"),
        ]),
    ]
    y = 20
    for name, kind, rows in layers:
        h = 30 + 42 * len(rows)
        s.rect(14, y, 932, h, kind=kind if kind != "white" else "note", rx=8, sw=1.4,
               fill=C[kind][0] if kind not in ("white",) else "#FFFFFF", dash="6,4" if kind == "white" else None)
        s.text(26, y + 21, name, size=F_BODY, bold=True)
        for i, (check, what, res_) in enumerate(rows):
            yy = y + 30 + i * 42
            s.rect(26, yy, 908, 36, kind="white", rx=4, sw=0.8)
            s.text(36, yy + 16, check, size=F_SMALL, within=(30, 700))
            s.text(36, yy + 31, what, size=F_SMALL, color=MUTED, within=(30, 700))
            done = res_.startswith("run")
            s.text(922, yy + 23, res_, size=F_BODY if done else F_SMALL, anchor="end", bold=done,
                   color=INK if done else MUTED, within=(720, 930))
        y += h + 14
    s.text(14, y + 10, "\"run\" = run in this repository's tests (pytest, make); every \"not run\" check needs "
           "Vitis HLS, Vivado or the Ultra96.", size=F_SMALL, color=MUTED, within=(10, 950))
    s.raw(f"<!-- used {y + 20} -->")
    if y + 20 > H:
        raise Overflow(f"verification needs {y + 20}")
    return s


# ======================================================================================= added figures
def _kernel_bundles() -> Dict[str, str]:
    """m_axi bundle of every pointer argument, read from the kernel's INTERFACE pragmas."""
    import re
    src = (REPO_GNNACC / "hls" / "gnnacc_gcn_qbits_channels.cpp").read_text(encoding="utf-8")
    return {m.group(1): m.group(2) for m in re.finditer(r"m_axi[^\n]*?port=(\w+)[^\n]*?bundle=(gmem\d)", src)}


def _hpp_int(name: str) -> int:
    import re
    src = (REPO_GNNACC / "hls" / "gnnacc.hpp").read_text(encoding="utf-8")
    m = re.search(rf"\b{name}\s*=\s*(\d+)", src) or re.search(rf"#define\s+{name}\s+(\d+)", src)
    if not m:
        raise ValueError(f"{name} not found in gnnacc.hpp")
    return int(m.group(1))


def fig_register_map() -> SVG:
    sys.path.insert(0, str(REPO_GNNACC / "pynq"))
    import gnnacc_emulated as emu
    bund = _kernel_bundles()
    desc = {"x_format": "0: dense X, 1: CSR X", "load_w": "1: load W into the cache",
            "load_adj": "1: load A into the cache", "clear_state": "1: invalidate both caches",
            "debug_level": "> 0: validation passes (C sim)", "profile_enable": "1: write status words 4–7",
            "abort_flag": "1: stop at the start", "num_nodes": "N ≤ MAX_NODES", "num_edges": "E ≤ MAX_EDGES",
            "x_nnz": "nonzeros of a CSR X", "f_in": "input features", "f_out": "output features",
            "x_stride": "row stride of X, ≥ f_in", "w_stride": "row stride of W, ≥ f_in",
            "out_stride": "row stride of out, ≥ f_out"}
    pdesc = {"row_ptr": "A: CSR row pointers", "col_idx": "A: column indices", "adj_val": "A: values",
             "x_dense": "X, dense", "x_row_ptr": "X: CSR row pointers", "x_col_idx": "X: column indices",
             "x_val": "X: values", "W": "weights, f_out × w_stride", "out": "Y, N × out_stride",
             "status_out": "8 status words"}
    rows_l = [(0x00, "AP_CTRL", "start, done, idle, ready", "ic"), (0x04, "GIE", "global interrupt enable", "ic"),
              (0x08, "IER", "IP interrupt enable", "ic"), (0x0C, "ISR", "IP interrupt status", "ic")]
    off = 0x10
    for name in emu.SCALARS:
        kind = "ps" if name in ("num_nodes", "num_edges", "x_nnz", "f_in", "f_out") else (
            "white" if name.endswith("stride") else "pl")
        rows_l.append((off, name, desc[name], kind))
        off += 8
    rows_r = []
    for name, dt in emu.POINTERS:
        rows_r.append((off, name, f"{np.dtype(dt).name} · {bund[name]}", pdesc[name]))
        off += 12
    rh = 29
    s = SVG(W, 70 + rh * len(rows_l) + 60, "GNNACC AXI4-Lite register map (s_axi_control)",
            "Control words at 0x00-0x0C, the fifteen scalar arguments every 8 bytes from 0x10, and the ten pointer "
            "arguments every 12 bytes from 0x88, each a 64-bit address in two words, with its element type and "
            "m_axi bundle. The layout is the one the emulated IP uses (pynq/gnnacc_emulated.py) and the Vitis HLS "
            "convention; the generated xgnnacc_hw.h is the authority on a board.")
    s.text(24, 28, "Scalars and control (32-bit; every 8 bytes from 0x10)", size=F_BODY, bold=True)
    s.text(492, 28, "Pointers (64-bit: low word, high word at +4)", size=F_BODY, bold=True)
    for k, (o, n, d, kind) in enumerate(rows_l):
        y = 42 + k * rh
        s.rect(24, y, 62, rh - 4, kind=kind, rx=3)
        s.text(55, y + 17, f"0x{o:02X}", size=F_SMALL, anchor="middle", mono=True)
        s.rect(90, y, 378, rh - 4, kind=kind, rx=3)
        s.text(100, y + 17, n, size=F_SMALL, mono=True, bold=True)
        s.text(458, y + 17, d, size=12, anchor="end", color=MUTED, within=(250, 466))
    for k, (o, n, t, d) in enumerate(rows_r):
        y = 42 + k * (rh * len(rows_l) / len(rows_r))
        hh = rh * len(rows_l) / len(rows_r) - 6
        s.rect(492, y, 92, hh, kind="ddr", rx=3)
        s.text(538, y + hh / 2 - 2, f"0x{o:02X}", size=F_SMALL, anchor="middle", mono=True)
        s.text(538, y + hh / 2 + 14, f"0x{o + 4:02X}", size=11.5, anchor="middle", mono=True, color=MUTED)
        s.rect(588, y, 348, hh, kind="ddr", rx=3)
        s.text(598, y + hh / 2 - 2, n, size=F_SMALL, mono=True, bold=True)
        s.text(926, y + hh / 2 - 2, t, size=12, anchor="end", mono=True, color=MUTED)
        s.text(598, y + hh / 2 + 15, d, size=12, color=MUTED)
    yb = 42 + rh * len(rows_l) + 14
    legend(s, 24, yb + 12, [("control", "#4D4D4D", None, 6), ("call flags", "#8F4A00", None, 6),
                            ("sizes", "#1F5A96", None, 6), ("strides", "#9A9A9A", None, 6),
                            ("pointers (DDR buffers)", "#5B3A8E", None, 6)])
    s.text(24, yb + 40, "PYNQ may name a pointer <name>_1/_2, <name>_0/_1 or one 64-bit <name>, and out as out_r; "
           "the driver finds registers by name.", size=12, color=MUTED)
    return s


def fig_status_words() -> SVG:
    sys.path.insert(0, str(REPO_GNNACC / "pynq"))
    import gnnacc_ref as ref
    qsh, rsh = _hpp_int("SF_QBITS_SHIFT"), _hpp_int("SF_REV_SHIFT")
    rev = _hpp_int("GNNACC_IP_REVISION")
    s = SVG(W, 624, "GNNACC status words (status_out[0..7])",
            "Every call writes eight 32-bit status words unless status_out is NULL: the status code, a word of flags "
            "with the build's Q bits and the IP revision, the echoed N and E, and, with profile_enable, four loop "
            "iteration counters. Codes and flag bits as gnnacc.hpp defines them.")
    words = [("0", "status code", "0 = success"), ("1", "flags | Q | rev", "bitfield below"),
             ("2", "N", "echo"), ("3", "E", "echo"), ("4", "tiles", "profile"),
             ("5", "projection", "iterations"), ("6", "aggregation", "iterations"), ("7", "loads", "iterations")]
    for k, (i, t, sub) in enumerate(words):
        kind = "pl" if k < 2 else ("white" if k < 4 else "note")
        s.box(24 + k * 115, 14, 107, 70, f"word {i}", [(t, dict(size=12)), (sub, dict(size=12, color=MUTED))],
              kind=kind, size=12, title_size=12.5, pad=5, dash="5 3" if k >= 4 else None)
    s.text(24, 104, "Words 4–7 count pipelined loop iterations (II = 1 steps), not clock cycles; they are 0 unless "
           "profile_enable = 1.", size=12, color=MUTED)
    # ------------------------------------------------------------------ bitfield of word 1
    s.text(24, 142, f"Word 1: flags in bits 8..0, Q bits in {qsh + 3}..{qsh}, IP revision in 31..{rsh} "
           f"(this source: revision {rev})", size=F_BODY, bold=True)
    cw, x0, y0 = 28, 24, 156
    names = {b: n for b, n in ((int(v).bit_length() - 1, n) for v, n in ref.FLAG_NAMES.items())}
    for k in range(32):
        bit = 31 - k
        if bit >= rsh:
            kind = "ddr"
        elif qsh <= bit < qsh + 4:
            kind = "ps"
        elif bit in names:
            kind = "pl"
        else:
            kind = "white"
        s.rect(x0 + k * cw, y0, cw - 2, 30, kind=kind, rx=2, sw=1.0)
        s.text(x0 + k * cw + (cw - 2) / 2, y0 + 20, str(bit), size=11, anchor="middle",
               color=INK if kind != "white" else "#9A9A9A")
    s.text(x0 + 4 * cw - 1, y0 + 50, "IP revision (8 bits)", size=12.5, anchor="middle")
    s.text(x0 + 14 * cw - 1, y0 + 50, "Q bits", size=12.5, anchor="middle")
    for k, bit in enumerate(sorted(names, reverse=True)):
        cx = x0 + (31 - bit) * cw + (cw - 2) / 2
        ly = y0 + 52 + 17 * k
        s.line([(cx, y0 + 30), (cx, ly - 4)], color="#6B6B6B", sw=0.9, head=False)
        s.text(cx - 6, ly, names[bit], size=12, anchor="end")
    # ------------------------------------------------------------------ status codes
    s.text(24, 392, "Word 0: status codes", size=F_BODY, bold=True)
    codes = sorted(ref.STATUS_NAMES.items())
    for k, (c, n) in enumerate(codes):
        col, row = divmod(k, 7)
        x, y = 24 + col * 460, 404 + row * 26
        kind = "white" if c == 0 else "err"
        s.rect(x, y, 448, 22, kind=kind, rx=3, sw=1.0)
        s.text(x + 26, y + 16, str(c), size=12.5, anchor="end", mono=True, bold=True)
        s.text(x + 40, y + 16, n.replace("ST_", ""), size=12.5, mono=True)
    s.text(24, 614, "With check=True (the default) the driver raises GNNACCError for a nonzero code, with the decoded "
           "flags (pynq/gnnacc_pynq_driver.py).", size=12, color=MUTED)
    return s


def fig_build_flow() -> SVG:
    s = SVG(W, 700, "Ultra96-V2 overlay build with the timing gate (ultra96_overlay/)",
            "build_overlay_all.sh runs build_overlay.sh once per Q. Each run synthesises the HLS IP if it is "
            "missing, builds the block design and implements it with create_overlay.tcl, writes the timing and "
            "utilisation reports and timing.json, and stops before the bitstream when WNS or WHS is negative. The "
            ".bit and its .hwh are checked with inspect_hwh.py and copied to the board with the driver files.")
    s.box(24, 14, 912, 50, "RUN_ULTRA96_BUILD_ALL_Q.sh → build_overlay_all.sh", [
        ("QS=\"1 2 4 8\" by default; KEEP_GOING=1 continues after a failed Q; a summary table at the end", SUB2)],
        kind="ic", size=F_SMALL)
    s.region(10, 80, 940, 150, "pl_bg", "1  HLS IP  (build_overlay.sh)", note="skipped when the IP exists, unless REBUILD_HLS=1")
    h1 = s.box(24, 116, 280, 100, "v++ -c --mode hls", [("--config hls_config_sweep_q<Q>.cfg", dict(size=12, mono=True)),
                                                         ("part xczu3eg-sbva484-1-i", SUB2), ("clock 10 ns", SUB2)],
               kind="pl", size=F_SMALL)
    h2 = s.box(330, 116, 280, 100, "IP catalog output", [("gnnacc_q<Q>/…/component.xml", dict(size=12, mono=True)),
                                                        ("checked before Vivado runs", SUB2)], kind="pl", size=F_SMALL)
    h3 = s.box(636, 116, 300, 100, "Environment", [("VIVADO, VPP, PART override the tools", SUB2),
                                                   ("GNNACC_PL_MHZ (100), GNNACC_JOBS", SUB2),
                                                   ("GNNACC_ALLOW_TIMING_FAIL", SUB2)], kind="white", size=F_SMALL)
    s.line([h1["r"], h2["l"]], color=ARROW["pl"])
    s.region(10, 246, 940, 196, "ps_bg", "2  Block design and implementation  (create_overlay.tcl, Vivado batch)")
    b1 = s.box(24, 282, 290, 146, "Block design", [("Ultra96-V2 board preset", SUB2), ("(ensure_board_files.sh)", SUB2),
                                                   ("HPM0_FPD → sc_ctrl → s_axi_control", SUB2),
                                                   ("6 m_axi → sc_ddr → HPC0_FPD, 128 bit", SUB2)],
               kind="ps", size=F_SMALL)
    b2 = s.box(336, 282, 290, 146, "Clock and reset", [("pl_clk0 = GNNACC_PL_MHZ, logged", SUB2),
                                                       ("pl_resetn0 → NOT → proc_sys_reset", SUB2),
                                                       ("C_EXT_RESET_HIGH = 1, read back", SUB2),
                                                       ("old outputs deleted first", SUB2)], kind="ps", size=F_SMALL)
    b3 = s.box(648, 282, 288, 146, "Implement and report", [("synth_1, impl_1 (GNNACC_JOBS)", SUB2),
                                                            ("report_timing_summary", dict(size=12, mono=True)),
                                                            ("report_utilization", dict(size=12, mono=True)),
                                                            ("timing.json: WNS, WHS, TNS", SUB2)],
               kind="ps", size=F_SMALL)
    s.line([b1["r"], b2["l"]], color=ARROW["ctrl"])
    s.line([b2["r"], b3["l"]], color=ARROW["ctrl"])
    s.line([(480, 216), (480, 246)], color=ARROW["pl"])
    d = decision(s, 300, 462, 360, 64, "WNS ≥ 0 and WHS ≥ 0 ?", ["or GNNACC_ALLOW_TIMING_FAIL = 1"])
    s.line([(792, 428), (792, 446), (480, 446), (480, 462)], color=ARROW["ctrl"])
    e = s.box(700, 470, 236, 48, "stop: no bitstream", [("exit 1, timing reports kept", SUB2)], kind="err",
              size=F_SMALL)
    s.line([d["r"], e["l"]], color=ARROW["err"])
    s.label(680, 486, "no", color=ARROW["err"])
    s.rect(10, 546, 940, 140, kind="ddr_bg", rx=10, sw=1.8)
    s.text(936, 568, "3  Handoff and the board", size=F_TITLE, bold=True, color=C["ddr_bg"][1], anchor="end")
    o1 = s.box(24, 582, 210, 90, "write_bitstream", [(".bit, .hwh, .xsa", dict(size=12, mono=True)),
                                                     (".hwh from the .xsa", SUB2), ("if missing", SUB2)],
               kind="ddr", size=F_SMALL)
    o2 = s.box(254, 582, 220, 90, "tools/inspect_hwh.py", [("a processing system and", SUB2),
                                                           ("an address range for", SUB2),
                                                           ("gnnacc_0; exit 0 / 1 / 2", SUB2)], kind="ddr", size=F_SMALL)
    o3 = s.box(494, 582, 220, 90, "scp_overlay_and_…", [("matching .bit/.hwh pairs,", SUB2), ("timing files and", SUB2),
                                                        ("pynq/ to the board", SUB2)], kind="ddr", size=F_SMALL)
    o4 = s.box(734, 582, 202, 90, "Ultra96-V2", [("gnnacc_ultra96_sanity", dict(size=12, mono=True)),
                                                ("notebook, then the", SUB2), ("GAT notebook", SUB2)],
               kind="white", size=F_SMALL)
    s.line([d["b"], (480, 560), (129, 560), (129, 582)], color=ARROW["ctrl"])
    s.label(500, 540, "yes", color=INK)
    s.line([o1["r"], o2["l"]], color=ARROW["data"])
    s.line([o2["r"], o3["l"]], color=ARROW["data"])
    s.line([o3["r"], o4["l"]], color=ARROW["data"])
    return s


SUB2 = dict(size=12, color=MUTED)


def fig_host_stack() -> SVG:
    s = SVG(W, 640, "GNNACC host software, from the notebook to the IP (pynq/, notebooks/)",
            "The notebook's GAT model calls GATAggregatorPL for the neighbour sum of each head; it uses the session "
            "that load_gnnacc returns, whose GNNACCDriver drives either the PYNQ overlay on the board or the emulated "
            "IP, which wraps the bit-exact model gnnacc_ref.py. The same model checks the PL output when verify is "
            "on. Health and sanity tools sit beside the stack.")
    layers = [
        ("Notebook", ["cifar100_gat_gnnacc_pl.ipynb with gat_cifar.py", "CachedGAT16Wide.forward(..., pl=agg, verify)"],
         "white", "notebooks/"),
        ("GATAggregatorPL", ["identity W loaded once; per head: Q(Wh) as X, Q(α) as the adjacency values",
                             "aggregate(Wh, α, verify=False): verify compares every word with the model"],
         "ps", "pynq/gat_pl.py"),
        ("load_gnnacc → GNNACCSession", ["backend 'board' or 'emulated'; .hwh check, IP name, Q from the status",
                                         "word; passes its allocate to the driver"], "ps", "pynq/block7_gnnacc.py"),
        ("GNNACCDriver", ["call, run_dense, run_sparse, load, clear_state; buffer-size checks;",
                          "status decoding into GNNACCError; 10 s timeout; revision-0 shim"],
         "ps", "pynq/gnnacc_pynq_driver.py"),
    ]
    y = 14
    for t, ls, kind, mod in layers:
        b = s.box(24, y, 660, 74, t, [(l, SUB2) for l in ls], kind=kind, size=F_SMALL, align="left")
        s.text(674, y + 22, mod, size=12, anchor="end", mono=True, color=MUTED)
        if y > 14:
            s.line([(354, y - 14), (354, y)], color=ARROW["ctrl"])
        y += 88
    s.line([(354, y - 14), (354, y)], color=ARROW["ctrl"], head=False)
    s.line([(354, y), (190, y), (190, y + 14)], color=ARROW["ctrl"])
    s.line([(354, y), (520, y), (520, y + 14)], color=ARROW["ctrl"])
    s.box(24, y + 14, 330, 112, "Board: PYNQ Overlay", [("pynq.Overlay(.bit + .hwh), allocate", SUB2),
                                                        ("MMIO at the IP base (0xA000_0000 in", SUB2),
                                                        ("the recorded run), CMA buffers", SUB2)],
          kind="ps", size=F_SMALL, align="left")
    s.box(374, y + 14, 310, 112, "Tests: EmulatedOverlay", [("register file, ap_ctrl_hs, the three", SUB2),
                                                            ("pointer namings; fault hook;", SUB2),
                                                            ("pynq/gnnacc_emulated.py", dict(size=12, mono=True, color=MUTED))],
          kind="white", size=F_SMALL, align="left")
    s.box(24, y + 146, 330, 66, "GNNACC IP in the PL", [("ultra96_overlay/ build, hls/ kernel", SUB2)], kind="pl",
          size=F_SMALL)
    s.box(374, y + 146, 310, 66, "Bit-exact model", [("pynq/gnnacc_ref.py: same words", SUB2)], kind="white",
          size=F_SMALL)
    s.line([(190, y + 126), (190, y + 146)], color=ARROW["pl"])
    s.line([(530, y + 126), (530, y + 146)], color=ARROW["ctrl"])
    s.region(708, 14, 242, 612, "ic", "Beside the stack")
    side = [("gnnacc_health.py", ["board_health(): temperature,", "CPU clock, memory, load"]),
            ("gnnacc_ultra96_sanity", [".py and .ipynb: IP vs the", "model on random graphs"]),
            ("verify=True", ["PL output vs the model,", "mismatches counted"]),
            ("notebook log", ["RunLog: per-epoch rows,", "health and PL probe"])]
    for k, (t, ls) in enumerate(side):
        s.box(722, 52 + k * 140, 214, 120, t, [(l, SUB2) for l in ls], kind="white", size=F_SMALL)
    return s


def _mpl():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.titlesize": 9, "axes.labelsize": 9,
                         "legend.fontsize": 8, "xtick.labelsize": 8, "ytick.labelsize": 8, "axes.spines.top": False,
                         "axes.spines.right": False, "legend.frameon": False, "axes.titlelocation": "left",
                         "svg.fonttype": "path", "svg.hashsalt": "gnnacc", "savefig.bbox": "tight",
                         "figure.facecolor": "#FFFFFF", "savefig.facecolor": "#FFFFFF"})
    return plt


OK_BLUE, OK_SKY, OK_ORANGE, OK_GREEN, OK_VERM, OK_PURPLE, OK_GREY = (
    "#0072B2", "#56B4E9", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#7A7A7A")


def _builds():
    """The build configurations of hls/gen_hls_configs.py that change the on-chip arrays."""
    B = res.BuildParams
    return [("default, Q = 8", B(qbits=8)), ("default, Q = 4", B(qbits=4)), ("default, Q = 2", B(qbits=2)),
            ("default, Q = 1", B(qbits=1)), ("3layer_cora (N 4096)", B(qbits=8, max_nodes=4096)),
            ("sweep_cora (N 4096, E 32768)", B(qbits=8, max_nodes=4096, max_edges=32768)),
            ("cora (N 4096, E 65536, f_in 1536)", B(qbits=8, max_nodes=4096, max_edges=65536, max_f_in=1536))]


def fig_bram_estimates():
    plt = _mpl()
    rows = [(n, res.bram_estimate(p)) for n, p in _builds()]
    arrays = [a["array"] for a in rows[0][1]["arrays"]]
    cols = [OK_ORANGE, OK_BLUE, OK_GREY, OK_SKY, OK_PURPLE]
    dev = rows[0][1]["device_bram18"]
    fig, ax = plt.subplots(figsize=(7.2, 3.3))
    for i, (name, e) in enumerate(rows):
        y = len(rows) - 1 - i
        x = 0
        for a, c in zip(e["arrays"], cols):
            ax.barh(y, a["bram18"], left=x, color=c, height=0.62, edgecolor="#FFFFFF", linewidth=0.8)
            x += a["bram18"]
        ax.text(x + 6, y, f"{e['bram18_total']}" + ("" if e["fits_zu3eg"] else ": exceeds"), va="center",
                fontsize=8, color="#000000" if e["fits_zu3eg"] else "#C0143C")
    ax.axvline(dev, color="#000000", lw=1.0, ls=(0, (5, 3)))
    ax.text(dev + 6, len(rows) - 1, f"ZU3EG\n{dev} BRAM18", ha="left", va="center", fontsize=8)
    ax.set_yticks(range(len(rows))[::-1])
    ax.set_yticklabels([n for n, _ in rows])
    ax.set_xlim(0, 600)
    ax.set_xlabel("BRAM18 blocks (array-size estimate)")
    ax.legend([plt.Rectangle((0, 0), 1, 1, color=c) for c in cols], arrays, ncol=1, loc="center right",
              bbox_to_anchor=(0.97, 0.62), fontsize=7.5, handlelength=1.2)
    fig.text(0.01, 0.97, "On-chip memory per build (estimate): only the Cora-sized build exceeds the ZU3EG",
             fontsize=9, ha="left", va="top")
    ax.grid(axis="x", color="#E3E3E3", lw=0.6)
    ax.set_axisbelow(True)
    fig.subplots_adjust(left=0.33, right=0.97, top=0.88)
    return fig


def fig_iteration_model():
    plt = _mpl()
    shape = dict(nodes=1024, edges=4096, f_in=16, f_out=16)
    first_o = res.iterations(**shape, original=True)
    first_r = res.iterations(**shape, original=False)
    next_r = res.iterations(**shape, load_w=False, original=False)
    parts = ["load_w", "load_adj", "projection", "aggregation"]
    cols = [OK_ORANGE, OK_PURPLE, OK_BLUE, OK_SKY]
    bars = [("uploaded kernel, every head", first_o), ("revised, first head", first_r),
            ("revised, W cached", next_r)]
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 2.9), gridspec_kw=dict(width_ratios=[1.7, 1], wspace=0.55))
    for i, (n, it) in enumerate(bars):
        y = len(bars) - 1 - i
        x = 0
        for p, c in zip(parts, cols):
            a.barh(y, it[p], left=x, color=c, height=0.6, edgecolor="#FFFFFF", linewidth=0.8)
            x += it[p]
        a.text(x + 1500, y, f"{it['total']:,}", va="center", fontsize=8)
    a.set_yticks(range(len(bars))[::-1])
    a.set_yticklabels([n for n, _ in bars])
    a.set_xlim(0, 125000)
    a.set_xticks([0, 50000, 100000])
    a.set_xticklabels(["0", "50k", "100k"])
    a.set_xlabel("loop iterations per call (II = 1)")
    a.set_title("(a)  one GAT head: N 1024, E 4096, f 16")
    a.legend([plt.Rectangle((0, 0), 1, 1, color=c) for c in cols], ["W loader", "A loader", "projection",
             "aggregation"], ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.2), fontsize=7.5,
             handlelength=1.2, columnspacing=1.0)
    heads, mhz = 32, 100
    t_o = heads * first_o["total"] / (mhz * 1e3)
    t_r = (first_r["total"] + (heads - 1) * next_r["total"]) / (mhz * 1e3)
    b.bar([0, 1], [t_o, t_r], color=[OK_GREY, OK_BLUE], width=0.55)
    for x, v in zip([0, 1], [t_o, t_r]):
        b.text(x, v + 0.6, f"≥ {v:.1f} ms", ha="center", fontsize=8)
    b.set_xticks([0, 1])
    b.set_xticklabels(["uploaded", "revised"])
    b.set_ylim(0, 38)
    b.set_ylabel("ms per batch, lower bound")
    b.set_title(f"(b)  {heads} heads at {mhz} MHz")
    fig.subplots_adjust(left=0.24, right=0.98)
    return fig


def fig_accumulator_bounds():
    plt = _mpl()
    qmax = {8: 127, 4: 7, 2: 1}
    lim = 2 ** 31 - 1
    fig, (a, b) = plt.subplots(1, 2, figsize=(7.2, 3.1), gridspec_kw=dict(wspace=0.5))
    f = np.logspace(0, 6, 300)
    cols = {8: OK_BLUE, 4: OK_GREEN, 2: OK_ORANGE}
    for q, c in cols.items():
        a.plot(f, f * qmax[q] ** 2, color=c, lw=1.4)
        a.text(3, 3 * qmax[q] ** 2 * 12, f"Q = {q}", color=c, fontsize=7.5, ha="left", va="bottom")
    a.axhline(lim, color="#000000", lw=1.0, ls=(0, (5, 3)))
    a.text(1.3, lim * 2.0, "int32 accumulator: 2³¹ − 1", fontsize=7.5)
    fw = math.ceil(lim / qmax[8] ** 2 + 1e-9)
    a.plot([fw], [fw * qmax[8] ** 2], marker="o", color=OK_BLUE, ms=4)
    a.annotate(f"wraps first at\nf_in = {fw:,} (Q = 8)", xy=(fw, fw * qmax[8] ** 2), xytext=(2.5e3, 4e10), fontsize=7.5,
               arrowprops=dict(arrowstyle="-", color="#7A7A7A", lw=0.8))
    for fx in (256, 1536):
        a.axvline(fx, color="#C8C8C8", lw=0.8)
    a.text(256 * 0.8, 4, "256", fontsize=7.5, ha="right", va="center", color="#4D4D4D")
    a.text(1536 * 1.2, 4, "1536", fontsize=7.5, ha="left", va="center", color="#4D4D4D")
    a.text(620, 12, "MAX_F_IN", fontsize=7, ha="center", va="bottom", color="#4D4D4D")
    a.set_xscale("log")
    a.set_yscale("log")
    a.set_ylim(1, 1e12)
    a.set_xlabel("f_in")
    a.set_ylabel("worst-case |h| = f_in · QMAX²")
    a.set_title("(a)  projection never wraps in any build")

    hmax = 256 * qmax[8] ** 2
    deg = np.arange(1, 17)
    for q, c in cols.items():
        hq = 256 * qmax[q] ** 2
        b.plot(deg, deg * qmax[q] * hq, color=c, lw=1.4, marker="o", ms=2.5)
        b.text(16.6, 16 * qmax[q] * hq, f"Q = {q}", color=c, fontsize=7.5, va="center")
    b.axhline(lim, color="#000000", lw=1.0, ls=(0, (5, 3)))
    d5 = int(math.floor(lim / (qmax[8] * hmax))) + 1
    b.annotate(f"sat32 reachable from\n{d5} edges (Q = 8)", xy=(d5, d5 * qmax[8] * hmax), xytext=(6.5, 2e7),
               fontsize=7.5, arrowprops=dict(arrowstyle="-", color="#7A7A7A", lw=0.8))
    b.text(1, lim * 2.2, "int32 range", fontsize=7.5, ha="left")
    b.set_yscale("log")
    b.set_ylim(1e2, 1e11)
    b.set_xlim(0.5, 19.5)
    b.set_xlabel("edges into a node (degree)")
    b.set_ylabel("worst-case |Σ a·h|, f_in = 256")
    b.set_title("(b)  aggregation: 64-bit sum, then sat32")
    return fig


def fig_gat_error():
    plt = _mpl()
    sys.path.insert(0, str(REPO_GNNACC / "pynq"))
    import gat_pl
    import gnnacc_ref as ref
    rng = np.random.default_rng(20261216)
    degs = [1, 2, 4, 8, 16, 32]
    qs = [8, 4, 2]
    n, f, trials = 512, 16, 4
    worst = {q: [] for q in qs}
    p99 = {q: [] for q in qs}
    for d in degs:
        errs = {q: [] for q in qs}
        for _ in range(trials):
            src = np.repeat(np.arange(n), d)
            dst = np.concatenate([rng.choice(np.delete(np.arange(n), i), d, replace=False) for i in range(n)])
            logits = rng.normal(size=src.size)
            alpha = np.exp(logits - logits.max())
            den = np.zeros(n)
            np.add.at(den, src, alpha)
            alpha = alpha / den[src]
            Wh = rng.normal(size=(n, f))
            exact = np.zeros_like(Wh)
            np.add.at(exact, src, alpha[:, None] * Wh[dst])
            indptr, indices, order = gat_pl.csr_from_edges(src, dst, n)
            for q in qs:
                h = gat_pl.aggregate_reference(indptr, indices, alpha[order], Wh, q)
                s_ = np.abs(Wh).max() / ref.qmax(q)
                errs[q].append(np.abs(h - exact).max(axis=1) / s_)
        for q in qs:
            e = np.concatenate(errs[q])
            worst[q].append(e.max())
            p99[q].append(np.percentile(e, 99))
    cols = {8: OK_BLUE, 4: OK_GREEN, 2: OK_ORANGE}
    fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.7), sharey=False, gridspec_kw=dict(wspace=0.42))
    dd = np.array(degs, dtype=float)
    for ax, q in zip(axes, qs):
        qm = ref.qmax(q)
        bound = 0.5 + dd / 2 + dd / (2 * qm)
        ax.plot(dd, bound, color="#000000", lw=1.0, ls=(0, (5, 3)), label="bound")
        ax.plot(dd, worst[q], color=cols[q], lw=1.4, marker="o", ms=3, label="largest seen")
        ax.plot(dd, p99[q], color=cols[q], lw=0.9, marker="o", ms=2, alpha=0.55, label="99th percentile")
        assert all(w <= b + 1e-9 for w, b in zip(worst[q], bound))
        ax.set_xscale("log", base=2)
        ax.set_yscale("log")
        ax.set_xticks(degs)
        ax.set_xticklabels([str(x) for x in degs])
        ax.set_xlabel("node degree")
        ax.set_title(f"Q = {q} (QMAX {qm})")
    axes[0].set_ylabel("max |h − h_float| / s, per node")
    axes[0].legend(loc="upper left", fontsize=7, borderaxespad=0.1)
    fig.suptitle("GAT aggregation on the IP: error per node within the bound s·(½ + d/2 + d/(2·QMAX))",
                 x=0.06, ha="left", fontsize=9, y=1.05)
    return fig


def fig_mutation_results() -> SVG:
    import json
    data = json.loads((HERE / "data" / "mutation_results.json").read_text(encoding="utf-8"))
    sys.path.insert(0, str(REPO_GNNACC / "hls"))
    import mutation_test as mt
    order = [m.name for m in mt.MUTANTS]
    by = {r["name"]: r for r in data["mutants"]}
    assert sorted(by) == sorted(order), "recorded results do not match the mutant list"
    groups = [
        ("Quantiser and saturation", ["q1_zero_maps_to_minus_one", "asymmetric_qmin", "no_upper_saturation",
                                      "no_lower_saturation", "adjacency_value_unclamped"]),
        ("Accumulator widths", ["projection_acc_20_bits", "aggregation_acc_32_bits"]),
        ("Loaders, strides, tiles", ["w_loader_drops_last_column", "w_loader_ignores_w_stride", "x_stride_ignored",
                                     "out_stride_ignored", "projection_drops_last_k", "aggregation_reads_own_row",
                                     "last_partial_tile_dropped"]),
        ("CSR checks", ["csr_check_no_monotone", "csr_check_no_last_row", "csr_check_no_first_row",
                        "csr_check_no_column", "bad_csr_keeps_cache", "sparse_column_check_silent",
                        "sparse_row_check_off"]),
        ("Caches and shape guards", ["clear_keeps_w", "no_w_shape_guard", "no_adj_shape_guard",
                                     "w_cache_not_rewritten", "missing_w_reported_as_missing_adj"]),
        ("Pointers, abort, status words", ["abort_ignored", "x_dense_required_for_sparse",
                                           "w_pointer_always_required", "status_written_through_null",
                                           "qbits_not_reported", "profile_counts_rows_not_edges",
                                           "profile_words_always_written"]),
        ("Equivalent by design (not counted)", ["full_width_last_tile", "no_safe_range_in_aggregation"]),
    ]
    listed = [m for _, ms in groups for m in ms]
    assert sorted(listed) == sorted(order), sorted(set(order) ^ set(listed))
    tb_col = {"tb_gnnacc": "pl", "tb_gnnacc_3layer": "ps", "tb_gnnacc_sweep": "ddr"}
    cw, ch, gx, gy = 294, 40, 9, 8
    y = 54
    s = SVG(W, 1100, "GNNACC mutation testing: each mutant and the testbench that caught it",
            "Every mutant is a one-line change of the kernel source; the testbenches must fail for each counted mutant. "
            "Colour: the first testbench that failed. Recorded by hls/mutation_test.py --json.")
    s.text(24, 30, f"{data['detected']} of {data['counted']} counted mutants detected "
           f"({len(order) - data['counted']} equivalent by design)", size=F_TITLE, bold=True)
    for title, ms in groups:
        s.text(24, y + 14, title, size=F_SMALL, bold=True, color=MUTED)
        y += 22
        for k, m in enumerate(ms):
            col, row = k % 3, k // 3
            x, yy = 24 + col * (cw + gx), y + row * (ch + gy)
            r = by[m]
            if r["equivalent"]:
                kind, tag = "note", "survives: " + ("equivalent" if r["outcome"] == "survived" else r["outcome"])
            else:
                tbname = r["detail"].split(" ")[0] if r["outcome"] == "detected" else "?"
                kind = tb_col.get(tbname, "err")
                tag = r["detail"].split(":")[0] if r["outcome"] == "detected" else r["outcome"]
            s.box(x, yy, cw, ch, None, [(m, dict(size=12, mono=True)), (tag, dict(size=11, color=MUTED))],
                  kind=kind, align="left", size=12, pad=8, leading=1.25, dash="5 3" if r["equivalent"] else None)
        y += ((len(ms) + 2) // 3) * (ch + gy) + 6
    seen = {r["detail"].split(" ")[0] for r in data["mutants"] if r["outcome"] == "detected" and not r["equivalent"]}
    stroke = {"tb_gnnacc": "#8F4A00", "tb_gnnacc_3layer": "#1F5A96", "tb_gnnacc_sweep": "#5B3A8E"}
    legend(s, 24, y + 18, [(tb, stroke[tb], None, 6) for tb in sorted(seen)] + [("equivalent", "#9A9A9A", "5 3", 1.6)])
    s.h = int(y + 34)
    return s


FIGURES = {"soc_overlay": fig_soc_overlay, "ip_datapath": fig_ip_datapath, "call_flow": fig_call_flow, "tiling_schedule": fig_tiling, "memory_layout": fig_memory_layout, "quantization": fig_quantization, "notebook_dataflow": fig_notebook_dataflow, "ps_pl_sequence": fig_sequence, "pl18_recorded_run": fig_pl18_run, "verification": fig_verification,
           "register_map": fig_register_map, "status_words": fig_status_words, "build_flow": fig_build_flow,
           "host_stack": fig_host_stack, "bram_estimates": fig_bram_estimates, "iteration_model": fig_iteration_model,
           "accumulator_bounds": fig_accumulator_bounds, "gat_error": fig_gat_error,
           "mutation_results": fig_mutation_results}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--out", type=Path, default=HERE)
    args = ap.parse_args(argv)
    for name, fn in FIGURES.items():
        if args.only and name not in args.only:
            continue
        fig = fn()
        if isinstance(fig, SVG):
            fig.save(args.out / f"{name}.svg")
        else:
            fig.savefig(args.out / f"{name}.svg", metadata={"Date": None})   # reproducible file
        print(f"wrote {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
