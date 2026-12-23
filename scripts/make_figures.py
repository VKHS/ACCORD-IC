#!/usr/bin/env python3
"""Regenerate the repository's figures from the ledger and from this repository's own code.

    python scripts/make_figures.py [--out outputs/figures] [--only fig2 fig4 fig5]
    python scripts/make_figures.py --docs [--only breadth ...]     the committed SVGs of docs/figures

fig2_certification.png    low-bit certification, after paper Fig. 2
    (a) bit-product bands and the measured reach probabilities   ledger/paper_reported.json
    (b) a constructed closure example                            accord.certify (synthetic operands)
    (c) global budget 2*Gamma_t and realized widths vs the gap   accord.theory + the same example
    (d) measured stopping-depth tail                             ledger/paper_reported.json
fig4_paired_controls.png  paired CIFAR-100 controls, after paper Fig. 4
    (a) Top-1 vs p99 EDP, (b) energy-latency plane, (c) paired gains, zoom: equivalence
    values from ledger/paper_reported.json; intervals recomputed by accord.stats from n01/n10
fig5_breadth.png          breadth over four tasks, after paper Fig. 5
    (a) composite plane, (b) ClusterViG ÷ optimized, (c) 48 co-designed N–D builds,
    (d) q6 closure, (e) plane-service demand
    values from ledger/paper_reported.json; the scatter coordinates of (a) and (c) were read from
    the paper's vector figure by scripts/read_paper_fig5.py

The constructed example in fig2 (b, c) is a stand-in: its operands are drawn from a seeded
generator and satisfy the properties the paper describes (open after q6, closed after one plane,
Eq. (8) needing three); the seed of the paper's own example is not recoverable. Every figure is
written next to a CSV holding the plotted numbers.
"""
from __future__ import annotations

import argparse
import math
import csv
import json
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import figstyle as fs                                                    # noqa: E402
from accord import theory                                                # noqa: E402
from accord.config import ANCHOR                                         # noqa: E402
from accord.demo import constructed_example, reach                       # noqa: E402
from accord.stats.paired import tost                                     # noqa: E402

plt = fs.plt
Line2D = plt.Line2D
MINUS = "−"


def signed(x: float, nd: int = 1) -> str:
    return f"{x:+.{nd}f}".replace("-", MINUS)


def ledger() -> dict:
    return json.loads((ROOT / "ledger" / "paper_reported.json").read_text(encoding="utf-8"))


CSV_SUBDIR = ""        # "data" when writing the committed figures of docs/figures


def csv_path(out: pathlib.Path, name: str) -> pathlib.Path:
    d = out / CSV_SUBDIR if CSV_SUBDIR else out
    d.mkdir(parents=True, exist_ok=True)
    return d / name


def write_csv(path, header, rows) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


# =============================================================================== Fig. 2
def g(x: float) -> str:
    return f"{x:.3g}"


def fig2(out: pathlib.Path, name: str = "fig2_certification", ext: str = ".png") -> None:
    A = ANCHOR
    L = ledger()
    sd = L["fig3_rates"]["stop_depth_pct_of_requested"]
    tabs = L["stop_depth_tables"]
    pr = {"optimized": reach(sd["optimized"]), "reference": reach(sd["reference"])}
    ex = constructed_example()

    W, H = 10.8, 9.8
    fig = plt.figure(figsize=(W, H))
    ov = fs.overlay(fig)
    fs.title(fig, 0.45, 9.40, "Low-bit certification", size=12.5)

    # ------------------------------------------------------------- (a) bands + reach table
    fs.title(fig, 0.45, 8.90, "(a)  Bit-product bands per plane", size=9.5)
    x0, y0, side = 1.25, 5.85, 2.4
    axa = fs.axes_in(fig, x0, y0, side, side)
    axa.set_xlim(0, A.BR)
    axa.set_ylim(A.BR, 0)
    axa.axis("off")
    step = {0: 600, 1: 500, 2: 400, 3: 300, 4: 250}
    gap = 0.07
    counts = {t: 0 for t in range(A.DB + 1)}
    for i in range(A.BR):
        for j in range(A.BR):
            t = max(0, max(i, j) - (A.BP - 1))
            counts[t] += 1
            axa.add_patch(plt.Rectangle((j + gap / 2, i + gap / 2), 1 - gap, 1 - gap, fc=fs.BLUE_RAMP[step[t]], ec="none"))
    assert counts[0] == A.BP ** 2 and all(counts[t] == theory.nu(t, A) for t in range(1, A.DB + 1))
    axa.text(A.BP / 2, A.BP / 2 - 0.55, "q6 × q6", ha="center", va="center", color="#ffffff", fontsize=9)
    axa.text(A.BP / 2, A.BP / 2 + 0.55, "always", ha="center", va="center", color="#ffffff", fontsize=9)
    for (a_, b_, txt, xx) in ((0, A.BP, r"$k^{(6)}$", A.BP / 2), (A.BP, A.BR, r"$r_k$", (A.BP + A.BR) / 2)):
        axa.plot([a_ + 0.1, b_ - 0.1], [-0.35, -0.35], color=fs.BASE, lw=fs.pt(1), clip_on=False)
        axa.text(xx, -0.7, txt, ha="center", va="bottom", fontsize=9, color=fs.INK2, clip_on=False)
    for (a_, b_, txt, yy) in ((0, A.BP, r"$q^{(6)}$", A.BP / 2), (A.BP, A.BR, r"$r_q$", (A.BP + A.BR) / 2)):
        axa.plot([-0.35, -0.35], [a_ + 0.1, b_ - 0.1], color=fs.BASE, lw=fs.pt(1), clip_on=False)
        axa.text(-0.7, yy, txt, ha="right", va="center", fontsize=9, color=fs.INK2, clip_on=False)

    cols = [x0 + (c + 0.5) * side / 5 for c in range(5)]
    rows = {"band": 5.45, "cells": 5.17, "opt": 4.89, "ref": 4.61}
    for lbl, yy in (("band", rows["band"]), ("cells", rows["cells"]), (r"Pr($T_{stop}\geq t$)", rows["opt"]),
                    ("ref.", rows["ref"])):
        ov.text(x0 - 0.15, yy, lbl, ha="right", va="center", fontsize=8, color=fs.INK2)
    names = ["q6", "t=1", "t=2", "t=3", "t=4"]
    for c, xx in enumerate(cols):
        ov.add_patch(plt.Rectangle((xx - 0.30, rows["band"] - 0.055), 0.11, 0.11, fc=fs.BLUE_RAMP[step[c]], ec="none"))
        ov.text(xx - 0.15, rows["band"], names[c], ha="left", va="center", fontsize=8, color=fs.INK2)
        ov.text(xx, rows["cells"], str(counts[c]), ha="center", va="center", fontsize=8.5, color=fs.INK)
    for key, yy in (("optimized", rows["opt"]), ("reference", rows["ref"])):
        p = pr[key]
        vals = ["1", g(p["ge1"]), g(p["ge2"]), "≤" + g(p["ge3"][1]), g(p["ge4"])]
        for c, xx in enumerate(cols):
            ov.text(xx, yy, vals[c], ha="center", va="center", fontsize=8.5, color=fs.INK if key == "optimized" else fs.INK2)
    phi = tabs["bit_product_fraction_phi_pct"]
    ov.text(4.05, 7.75, "expected bit-products\nper candidate coordinate", ha="left", va="center", fontsize=8.5, color=fs.INK2,
            linespacing=1.35)
    ov.text(4.05, 7.08, f"≤{phi['optimized'][0]:g}–{phi['optimized'][1]:g}", ha="left", va="center", fontsize=13,
            color=fs.INK, fontweight=fs.W_STRONG)
    ov.text(4.05, 6.62, f"(ref. ≤{phi['reference'][0]:g}–{phi['reference'][1]:g})", ha="left", va="center",
            fontsize=8.5, color=fs.INK2)
    ov.text(4.05, 6.28, f"of 100; q6 floor {tabs['q6_floor_pct']}", ha="left", va="center", fontsize=8.5, color=fs.INK2)
    ov.text(0.45, 4.27, "Pr: paper-reported rates; at t=3 only an upper bound (merged q8\u2013q9 bin)", ha="left", va="center",
            fontsize=7.5, color=fs.MUTED)

    # ------------------------------------------------------------- (b) constructed closure
    fs.title(fig, 6.35, 8.90, "(b)  Closure example (constructed)", size=9.5)
    axb = fs.axes_in(fig, 6.35, 5.55, 4.1, 3.0)
    s, order, R = ex["s"], ex["order"], ex["R"]
    (L0, U0), (L1, U1) = ex["LU"][0], ex["LU"][1]
    top = np.zeros(A.NCAND, bool)
    top[order[:R]] = True
    lo = min(L0.min(), L1.min()) / 1e3
    hi = max(U0.max(), U1.max()) / 1e3
    pad = 0.05 * (hi - lo)
    axb.set_xlim(lo - pad, hi + pad)
    axb.set_ylim(A.NCAND - 0.3, -0.7)
    axb.set_yticks([0, 1, 2, A.NCAND - 1], ["1st", "2nd", "3rd", f"{A.NCAND}th"])
    fs.style(axb, grid="x", spines=("bottom",))
    axb.tick_params(axis="y", labelsize=8, colors=fs.INK2)
    axb.set_xlabel(r"score bound $\times10^3$ (tick: reference)", labelpad=6)
    mL1, mU1 = L1[top].min() / 1e3, U1[~top].max() / 1e3
    axb.axvspan(mU1, mL1, color=fs.BLUE, alpha=0.10, lw=0, zorder=1)
    for xx in (mU1, mL1):
        axb.axvline(xx, color=fs.INK2, lw=fs.pt(1), zorder=2)
    for row, c in enumerate(order):
        m = bool(top[c])
        axb.plot([L0[c] / 1e3, U0[c] / 1e3], [row, row], color=fs.BLUE_RAMP[250] if m else fs.LIGHT, lw=fs.pt(8),
                 solid_capstyle="butt", zorder=2)
        axb.plot([L1[c] / 1e3, U1[c] / 1e3], [row, row], color=fs.BLUE if m else fs.MUTED, lw=fs.pt(4),
                 solid_capstyle="butt", zorder=3)
        axb.plot([s[c] / 1e3] * 2, [row - 0.34, row + 0.34], color=fs.INK, lw=fs.pt(2), zorder=4, solid_capstyle="butt")
    axb.text(0.03, 0.97, f"q6: open by {ex['open_by0'] / 1e3:.1f}k\n+1 plane: closed, margin {ex['margin1'] / 1e3:.1f}k\n"
                         f"gap Δ = {ex['delta'] / 1e3:.1f}k", transform=axb.transAxes, ha="left", va="top",
             fontsize=8, color=fs.INK2, linespacing=1.45)
    hb = [Line2D([], [], color=fs.LIGHT, lw=fs.pt(8), label="after q6"),
          Line2D([], [], color=fs.MUTED, lw=fs.pt(4), label="after +1 plane"),
          Line2D([], [], color=fs.BLUE, lw=fs.pt(4), label=f"reference Top-{R}")]
    axb.legend(handles=hb, loc="lower right", fontsize=8, handlelength=1.6, borderaxespad=0.2, labelspacing=0.5)

    # ------------------------------------------------------------- (c) budget vs gap
    fs.title(fig, 1.30, 3.95, "(c)  Width budget versus gap", size=9.5)
    axc = fs.axes_in(fig, 1.30, 0.80, 3.7, 2.70)
    xs = np.arange(A.DB + 1)
    glob = np.array([2 * theory.gamma(int(t), A) for t in xs], float) / 1e3
    real = np.array(ex["wsum"], float) / 1e3
    ymin = 3.0
    axc.set_yscale("log")
    axc.set_xlim(-0.35, A.DB + 0.35)
    axc.set_ylim(ymin, 900)
    axc.set_xticks(xs, ["q6", "+1", "+2", "+3", "+4"])
    axc.set_yticks([3, 10, 30, 100, 300], ["3", "10", "30", "100", "300"])
    fs.style(axc, grid="y", spines=("bottom",))
    axc.minorticks_off()
    axc.set_xlabel("planes disclosed", labelpad=6)
    axc.set_ylabel(r"score width $\times10^3$ (log)", labelpad=4)
    dg = ex["delta"] / 1e3
    axc.axhline(dg, color=fs.INK2, lw=fs.pt(1), zorder=2)
    axc.text(A.DB + 0.3, dg * 1.12, f"gap Δ = {dg:.1f}k", ha="right", va="bottom", fontsize=8, color=fs.INK2)
    for vals, col, mk, nm in ((glob, fs.BLUE, "s", "global"), (real, fs.ORANGE, "o", "real")):
        pos = [t for t in xs if vals[t] > 0]
        fs.line(axc, pos, vals[pos], col)
        for t in pos:
            fs.dot(axc, t, vals[t], col, mk)
        last = pos[-1]
        axc.plot([last, A.DB], [vals[last], ymin], color=col, lw=fs.pt(1.5), ls=":", zorder=2)
        axc.scatter([A.DB], [ymin], marker="v", s=fs.pt(9) ** 2, c=col, edgecolors=fs.SURFACE, linewidths=fs.pt(2),
                    zorder=6, clip_on=False)
        first = next(t for t in xs if vals[t] < dg)
        axc.scatter([first], [vals[first] if vals[first] > 0 else ymin], s=fs.pt(18) ** 2, facecolors="none",
                    edgecolors=fs.INK2, linewidths=fs.pt(1.5), zorder=7, clip_on=False)
    tg = theory.t_cert_eq8(ex["delta"], A)
    tr = next(t for t in xs if real[t] < dg)
    hc = [Line2D([], [], color=fs.BLUE, lw=fs.pt(2), marker="s", markersize=fs.pt(8), label=rf"2$\Gamma_t$ (global): $T_{{cert}}$ = {tg}"),
          Line2D([], [], color=fs.ORANGE, lw=fs.pt(2), marker="o", markersize=fs.pt(8),
                 label=rf"$w_{{+}}+w_{{-}}$ (example): closes at +{tr}")]
    axc.legend(handles=hc, loc="upper right", fontsize=8, handlelength=2.0, borderaxespad=0.1, labelspacing=0.5)

    # ------------------------------------------------------------- (d) measured stopping depth
    fs.title(fig, 6.35, 3.95, "(d)  Measured stopping depth", size=9.5)
    axd = fs.axes_in(fig, 6.35, 0.80, 4.1, 2.70)
    axd.set_yscale("log")
    axd.set_xlim(-0.5, 4.2)
    axd.set_ylim(2e-3, 0.4)
    axd.set_xticks(range(4), ["q6", "+1", "+2", "+3"])
    axd.set_yticks([1e-2, 1e-1], ["$10^{-2}$", "$10^{-1}$"])
    fs.style(axd, grid="y", spines=("bottom",))
    axd.minorticks_off()
    axd.set_xlabel("open after t planes", labelpad=6)
    axd.set_ylabel(r"Pr($T_{stop}$ > t)", labelpad=4)
    p0 = pr["optimized"]["ge1"]
    gx = np.arange(4)
    axd.plot(gx, p0 * 0.5 ** gx, color=fs.BASE, lw=fs.pt(1), zorder=1)
    axd.text(3.4, p0 * 0.5 ** 3.4 * 1.5, r"$\times\frac{1}{2}$ per plane", ha="right", va="bottom", fontsize=8, color=fs.MUTED)
    for key, col, mk, dx in (("optimized", fs.BLUE, "s", -0.06), ("reference", fs.ORANGE, "o", 0.06)):
        p = pr[key]
        lo3, hi3 = p["ge3"]
        axd.plot([2 + dx] * 2, [lo3, hi3], color=col, lw=fs.pt(7), alpha=0.28, solid_capstyle="round", zorder=2)
        axd.plot([1, 3], [p["ge2"], p["ge4"]], color=col, lw=fs.pt(1.5), ls=":", zorder=2)
        fs.line(axd, [0, 1], [p["ge1"], p["ge2"]], col)
        for t, v in ((0, p["ge1"]), (1, p["ge2"]), (3, p["ge4"])):
            fs.dot(axd, t, v, col, mk)
    fs.lab(axd, 0, pr["optimized"]["ge1"], f"{pr['optimized']['ge1'] * 100:g}%", dx=-11, dy=-9, ha="right")
    fs.lab(axd, 0, pr["reference"]["ge1"], f"{pr['reference']['ge1'] * 100:g}%", dx=-11, dy=9, ha="right")
    fs.lab(axd, 3, pr["optimized"]["ge4"], f"{pr['optimized']['ge4'] * 100:g}%  full disclosure", dx=11, dy=-8, ha="left")
    fs.lab(axd, 3, pr["reference"]["ge4"], f"{pr['reference']['ge4'] * 100:g}%", dx=11, dy=8, ha="left")
    et = tabs["E_Tstop_range"]
    en = "\u2013"
    axd.text(0.98, 0.97, "E[$T_{stop}$] " + f"{et['optimized'][0]:.3f}{en}{et['optimized'][1]:.3f}" + "\nref. "
             + f"{et['reference'][0]:.3f}{en}{et['reference'][1]:.3f}", transform=axd.transAxes, ha="right", va="top",
             fontsize=8, color=fs.INK2, linespacing=1.45)
    hd = [Line2D([], [], color=fs.BLUE, lw=fs.pt(2), marker="s", markersize=fs.pt(8), label="optimized"),
          Line2D([], [], color=fs.ORANGE, lw=fs.pt(2), marker="o", markersize=fs.pt(8), label="reference")]
    axd.legend(handles=hd, loc="lower left", fontsize=8, handlelength=2.0, borderaxespad=0.2, labelspacing=0.5)

    fig.text(0.04, 0.012, "(b, c) synthetic operands, not the paper's seed; \u25bc in (c): exactly 0 at full disclosure; faint bars in (d): merged q8\u2013q9 bin",
             fontsize=7.5, color=fs.MUTED, ha="left")
    fs.save(fig, out / f"{name}{ext}")

    write_csv(csv_path(out, "fig2_tail.csv"), ["campaign", "pr_ge1", "pr_ge2", "pr_ge3_lo", "pr_ge3_hi", "pr_ge4"],
              [[k, v["ge1"], v["ge2"], v["ge3"][0], v["ge3"][1], v["ge4"]] for k, v in pr.items()])
    rows = []
    for rank, c in enumerate(order, 1):
        rows.append([rank, c, int(s[c]), int(top[c]), int(L0[c]), int(U0[c]), int(L1[c]), int(U1[c])])
    write_csv(csv_path(out, "fig2_example.csv"), ["rank", "candidate", "reference_score", "reference_top_r", "L_q6", "U_q6", "L_plus1",
                                         "U_plus1"], rows)
    write_csv(csv_path(out, "fig2_example_widths.csv"), ["planes", "two_gamma_t", "w_plus_plus_w_minus", "gap"],
              [[t, int(2 * theory.gamma(int(t), A)), ex["wsum"][t], ex["delta"]] for t in xs])
    print(f"fig2: constructed example seed {ex['seed']}, gap {ex['delta']}, open by {ex['open_by0']}, "
          f"margin {ex['margin1']}, w+ + w- {ex['wsum']}")


# =============================================================================== Fig. 4
SHORT = {"FINN baseline (separate classifier)": "FINN baseline", "SBE only (base path alone)": "SBE only",
         "SBE+A4 (static context)": "SBE+A4", "Equal-resource MLP (capacity, no relations)": "equal-res. MLP",
         "Shuffled relations (arbitrary identity)": "shuffled relations",
         "Unchecked q6 (self-authorizing proposals)": "unchecked q6", "Ungated full-q10": "ungated q10",
         "Matched full-q10": "matched q10"}
ROLE_COLOR = {"accord": fs.BLUE, "q10": fs.ORANGE, "other": fs.MUTED}
MARK = {"reference": "o", "optimized": "s"}


def paired_points(Lg: dict) -> list[dict]:
    t5, pts = Lg["table5"], []
    for camp, key in (("reference", "reference_campaign"), ("optimized", "optimized_campaign")):
        c = t5[key]
        a = c["accord_ic"]
        pts.append(dict(campaign=camp, name="ACCORD-IC", role="accord", top1=a["top1_pct"], E=a["energy_mj"],
                        p99=a["p99_ms"], edp=a["edp99"]))
        for r in c["controls"]:
            nm = SHORT[r["name"]]
            pts.append(dict(campaign=camp, name=nm, role="q10" if "q10" in nm else "other", top1=r["top1_pct"],
                            E=r["energy_mj"], p99=r["p99_ms"], edp=r["edp99"], delta=r["delta_pp"],
                            ci95=tuple(r["ci95_pp"]), n01=r["n01"], n10=r["n10"]))
    return pts


# label offsets in CSS px: (dx, dy, ha, va, leader)
LAB_A = {("reference", "FINN baseline"): (0, -13, "center", "center", False),
         ("reference", "SBE only"): (11, 0, "left", "center", False),
         ("optimized", "SBE only"): (4, -32, "left", "center", True),
         ("reference", "SBE+A4"): (-11, 0, "right", "center", False),
         ("reference", "equal-res. MLP"): (11, 5, "left", "center", False),
         ("reference", "shuffled relations"): (11, -6, "left", "center", False),
         ("reference", "unchecked q6"): (11, 0, "left", "center", False),
         ("reference", "ungated q10"): (11, 0, "left", "center", False),
         ("optimized", "matched q10"): (0, 12, "center", "center", False)}
LAB_B = {("reference", "FINN baseline"): (-11, 0, "right", "center", False),
         ("reference", "SBE only"): (-11, 12, "right", "center", True),
         ("optimized", "SBE only"): (0, -13, "center", "center", False),
         ("reference", "SBE+A4"): (-11, 0, "right", "center", False),
         ("reference", "equal-res. MLP"): (11, 10, "left", "center", False),
         ("reference", "shuffled relations"): (-11, 0, "right", "center", False),
         ("reference", "unchecked q6"): (-11, 0, "right", "center", False),
         ("reference", "ungated q10"): (11, 0, "left", "center", False),
         ("optimized", "matched q10"): (11, 0, "left", "center", False)}


def dup_name(p: dict) -> str:
    """'SBE only' exists in both campaigns; its labels carry the campaign."""
    return f"{p['name']} ({'ref.' if p['campaign'] == 'reference' else 'opt.'})" if p["name"] == "SBE only" else p["name"]


def fig4(out: pathlib.Path, name: str = "fig4_paired_controls", ext: str = ".png") -> None:
    Lg = ledger()
    pts = paired_points(Lg)
    acc = {p["campaign"]: p for p in pts if p["role"] == "accord"}
    ctl = [p for p in pts if p["role"] != "accord"]
    red = Lg["table5"]["reductions_pct"]
    n = Lg["table5"]["n_images"]
    margin = Lg["table5"]["margin_pp"] / 100.0

    W, H = 10.8, 9.2
    fig = plt.figure(figsize=(W, H))
    fs.title(fig, 0.45, 8.85, "Paired CIFAR-100 controls", size=12.5)

    # ------------------------------------------------------------ (a) Top-1 versus p99 EDP
    fs.title(fig, 0.95, 8.28, "(a)  Top-1 versus p99 EDP", size=9.5)
    axa = fs.axes_in(fig, 0.95, 5.30, 4.1, 2.85)
    axa.set_xscale("log")
    axa.set_xlim(0.035, 0.7)
    axa.set_ylim(82.5, 94.5)
    axa.set_xticks([0.05, 0.1, 0.2, 0.5], ["0.05", "0.1", "0.2", "0.5"])
    axa.set_yticks([84, 86, 88, 90, 92, 94])
    fs.style(axa, grid="y", spines=("bottom",))
    axa.minorticks_off()
    axa.set_xlabel(r"p99 EDP per frame (mJ$\cdot$ms, log)", labelpad=6)
    axa.set_ylabel("Top-1 (%)", labelpad=4)
    for p in ctl:
        a = acc[p["campaign"]]
        axa.annotate("", xy=(a["edp"], a["top1"]), xytext=(p["edp"], p["top1"]),
                     arrowprops=dict(arrowstyle="-|>", color=fs.BASE, lw=fs.pt(1), shrinkA=4, shrinkB=7, mutation_scale=7),
                     zorder=2)
    for p in ctl:
        fs.dot(axa, p["edp"], p["top1"], ROLE_COLOR[p["role"]], MARK[p["campaign"]])
        dx, dy, ha, va, ld = LAB_A[(p["campaign"], p["name"])]
        fs.lab(axa, p["edp"], p["top1"], dup_name(p), dx, dy, ha, va, leader=ld)
    for c, a in acc.items():
        fs.dot(axa, a["edp"], a["top1"], fs.BLUE, MARK[c], size=9)

    # ------------------------------------------------------------ (b) energy-latency plane
    fs.title(fig, 6.3, 8.28, "(b)  Energy × p99 latency = EDP", size=9.5)
    axb = fs.axes_in(fig, 6.3, 5.30, 4.1, 2.85)
    axb.set_xscale("log")
    axb.set_yscale("log")
    axb.set_xlim(0.22, 1.5)
    axb.set_ylim(0.135, 0.52)
    axb.set_xticks([0.3, 0.5, 1.0], ["0.3", "0.5", "1"])
    axb.set_yticks([0.15, 0.2, 0.3, 0.4, 0.5], ["0.15", "0.2", "0.3", "0.4", "0.5"])
    fs.style(axb, grid=None, spines=("bottom", "left"))
    axb.minorticks_off()
    axb.set_xlabel("energy per frame (mJ, log)", labelpad=6)
    axb.set_ylabel("p99 latency (ms, log)", labelpad=4)
    xs = np.geomspace(0.22, 1.5, 200)
    for cst in (0.05, 0.1, 0.2, 0.5):
        ys = cst / xs
        m = (ys >= 0.135) & (ys <= 0.52)
        axb.plot(xs[m], ys[m], color=fs.GRID, lw=fs.pt(1), zorder=1)
        k = np.where(m)[0][-1] if cst >= 0.2 else np.where(m)[0][0]
        axb.annotate(f"EDP {cst:g}", (xs[k], ys[k]), xytext=(fs.pt(-3 if cst >= 0.2 else 3), fs.pt(5 if cst >= 0.2 else -9)),
                     textcoords="offset points", ha="right" if cst >= 0.2 else "left", fontsize=7.5, color=fs.MUTED)
    for src, dst, key in (("ungated q10", "reference", "ungated_q10"), ("matched q10", "optimized", "matched_q10")):
        sp = next(p for p in ctl if p["name"] == src)
        a = acc[dst]
        axb.annotate("", xy=(a["E"], a["p99"]), xytext=(sp["E"], sp["p99"]),
                     arrowprops=dict(arrowstyle="-|>", color=fs.INK2, lw=fs.pt(1.5), shrinkA=6, shrinkB=7, mutation_scale=9),
                     zorder=4)
    for p in ctl:
        fs.dot(axb, p["E"], p["p99"], ROLE_COLOR[p["role"]], MARK[p["campaign"]])
        dx, dy, ha, va, ld = LAB_B[(p["campaign"], p["name"])]
        fs.lab(axb, p["E"], p["p99"], dup_name(p), dx, dy, ha, va, leader=ld)
    for c, a in acc.items():
        fs.dot(axb, a["E"], a["p99"], fs.BLUE, MARK[c], size=9)
    ug, mt = red["ungated_q10"], red["matched_q10"]
    fs.lab(axb, 0.64, 0.232, f"E {signed(ug['energy'])}%, p99 {signed(ug['p99'])}%\nEDP {signed(ug['edp99'])}%", 30, -6,
           ha="left", va="center", color=fs.INK, weight=fs.W_STRONG)
    fs.lab(axb, 0.44, 0.176, f"E {signed(mt['energy'])}%, p99 {signed(mt['p99'])}%\nEDP {signed(mt['edp99'])}%", 20, -24,
           ha="left", va="center", color=fs.INK, weight=fs.W_STRONG)

    # ------------------------------------------------------------ (c) paired Top-1 gains
    fs.title(fig, 2.65, 4.62, "(c)  Paired Top-1 gain, 95% CI", size=9.5)
    axc = fs.axes_in(fig, 2.65, 1.00, 3.3, 3.25)
    rows = ctl
    ypos = {}
    y = 0.0
    prev = rows[0]["campaign"]
    for p in rows:
        if p["campaign"] != prev:
            y += 0.9
            prev = p["campaign"]
        ypos[(p["campaign"], p["name"])] = y
        y += 1.0
    ymax = y - 1.0
    axc.set_xlim(-1.0, 10.5)
    axc.set_ylim(ymax + 0.7, -0.7)
    axc.set_yticks([ypos[(p["campaign"], p["name"])] for p in rows],
                   [p["name"] if p["campaign"] == "reference" or p["name"] == "matched q10" else p["name"] for p in rows])
    axc.set_xticks([0, 2.5, 5, 7.5, 10], ["0", "2.5", "5", "7.5", "10"])
    fs.style(axc, grid="x", spines=("left",))
    axc.tick_params(axis="y", labelsize=8.5, colors=fs.INK2, pad=6)
    axc.set_xlabel("ACCORD-IC − control (pp)", labelpad=6)
    axc.axvline(0, color=fs.BASE, lw=fs.pt(1), zorder=2)
    split = [ypos[("reference", rows[0]["name"])]]
    yref_last = max(v for (c, _), v in ypos.items() if c == "reference")
    yopt_first = min(v for (c, _), v in ypos.items() if c == "optimized")
    ydiv = (yref_last + yopt_first) / 2
    axc.axhline(ydiv, color=fs.GRID, lw=fs.pt(1), zorder=1)
    axc.text(10.4, ydiv + 0.12, "optimized campaign", ha="right", va="top", fontsize=7.5, color=fs.MUTED)
    axc.text(10.4, ydiv - 0.12, "reference campaign", ha="right", va="bottom", fontsize=7.5, color=fs.MUTED)
    for p in rows:
        yy = ypos[(p["campaign"], p["name"])]
        col = ROLE_COLOR[p["role"]]
        fs.line(axc, p["ci95"], [yy, yy], col)
        fs.dot(axc, p["delta"], yy, col, MARK[p["campaign"]])

    # ------------------------------------------------------------ zoom: equivalence band
    fs.title(fig, 7.35, 4.62, "Equivalence zoom", size=9.5)
    axz = fs.axes_in(fig, 7.35, 1.00, 2.6, 3.25)
    near = [p for p in rows if p["name"] in ("ungated q10", "matched q10")]
    axz.set_xlim(-0.65, len(near) - 0.35)
    axz.set_ylim(-0.55, 0.55)
    axz.axhspan(-margin * 100, margin * 100, color=fs.BLUE, alpha=0.10, lw=0, zorder=1)
    axz.set_yticks([-0.5, -0.25, 0, 0.25, 0.5], [signed(v, 2).replace("+0.00", "0") for v in (-0.5, -0.25, 0, 0.25, 0.5)])
    fs.style(axz, grid=None, spines=("left",))
    axz.tick_params(axis="y", labelsize=8, colors=fs.MUTED)
    axz.set_ylabel("ACCORD-IC − control (pp)", labelpad=4)
    axz.text(len(near) - 0.38, margin * 100 + 0.015, f"±{margin * 100:g} pp band", ha="right", va="bottom", fontsize=8, color=fs.INK2)
    ticklabels = []
    for i, p in enumerate(near):
        r = tost(p["n01"], p["n10"], n, margin=margin)
        d, c95, c90 = r.delta * 100, tuple(v * 100 for v in r.ci95), tuple(v * 100 for v in r.ci90)
        col = ROLE_COLOR[p["role"]]
        axz.plot([i, i], c95, color=col, lw=fs.pt(2), solid_capstyle="round", zorder=3)
        axz.plot([i, i], c90, color=col, lw=fs.pt(8), solid_capstyle="round", zorder=3)
        fs.dot(axz, i, d, fs.SURFACE, "o", size=8, z=5)
        axz.scatter([i], [d], s=fs.pt(8) ** 2, marker="o", c=fs.INK, edgecolors=fs.SURFACE, linewidths=fs.pt(2), zorder=6)
        ticklabels.append(f"{p['name']}\n({'ref.' if p['campaign'] == 'reference' else 'opt.'})\n{signed(d)} pp\n"
                          f"{'equivalent' if r.equivalent else 'not shown equivalent'}")
    axz.set_xticks(range(len(near)), ticklabels)
    axz.tick_params(axis="x", labelsize=8, colors=fs.INK2, pad=6)
    axz.text(0.03, 0.985, "thick: 90% CI\nthin: 95% CI", transform=axz.transAxes, ha="left", va="top", fontsize=7.5,
             color=fs.MUTED, linespacing=1.4)

    # ------------------------------------------------------------ legend
    hl = [Line2D([], [], ls="", marker="o", color=fs.BLUE, markersize=fs.pt(9), label="ACCORD-IC"),
          Line2D([], [], ls="", marker="o", color=fs.ORANGE, markersize=fs.pt(8), label="full-q10 control"),
          Line2D([], [], ls="", marker="o", color=fs.MUTED, markersize=fs.pt(8), label="other control"),
          Line2D([], [], ls="", marker="o", color=fs.INK2, markerfacecolor="none", markersize=fs.pt(8), label="reference campaign"),
          Line2D([], [], ls="", marker="s", color=fs.INK2, markerfacecolor="none", markersize=fs.pt(8), label="optimized campaign")]
    fig.legend(handles=hl, loc="lower center", ncol=5, bbox_to_anchor=(0.5, 0.0), fontsize=8.5, columnspacing=1.8,
               handletextpad=0.3)
    fs.save(fig, out / f"{name}{ext}")

    rows_csv = []
    for p in pts:
        d = p.get("delta")
        rows_csv.append([p["campaign"], p["name"], p["top1"], p["E"], p["p99"], p["edp"], d if d is not None else "",
                         *(p["ci95"] if d is not None else ("", ""))])
    write_csv(csv_path(out, "fig4_paired.csv"), ["campaign", "system", "top1_pct", "energy_mj", "p99_ms", "edp99", "delta_pp",
                                        "ci95_lo_pp", "ci95_hi_pp"], rows_csv)
    zr = []
    for p in near:
        r = tost(p["n01"], p["n10"], n, margin=margin)
        zr.append([p["campaign"], p["name"], round(r.delta * 100, 3), *[round(v * 100, 3) for v in r.ci95],
                   *[round(v * 100, 3) for v in r.ci90], int(r.equivalent)])
    write_csv(csv_path(out, "fig4_zoom.csv"), ["campaign", "system", "delta_pp", "ci95_lo", "ci95_hi", "ci90_lo", "ci90_hi", "equivalent"], zr)
    print("fig4: zoom", zr)


# =============================================================================== docs figures
# The figures below are drawn for the repository's front page (docs/figures). Each states where its
# numbers come from: the paper's values in ledger/paper_reported.json, or this repository's code.
W7 = 7.2
GREY_L, GREY_M = "#d9d8d1", "#b4b2a8"
TEAL, TEAL_L = "#1b7a6c", "#6fb9ad"
RED = "#c43c3c"                      # alarm hue: fail-closed only
RAMP = ["#b7d2f4", "#6da7ec", "#3987e5", "#184f95"]


def _ink_on(fill: str) -> str:
    r, g, b = (int(fill[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lum = 0.2126 * r ** 2.2 + 0.7152 * g ** 2.2 + 0.0722 * b ** 2.2
    return "#ffffff" if lum < 0.22 else fs.INK


def _seg_bar(ax, y, h, parts, total, x0=0.0, labels=True, size=7.5, callouts=None):
    """Horizontal 100 % bar of (label, value, colour) parts on data x in [0, 1]. Labels inside when they
    fit; otherwise appended to ``callouts`` as (x_centre, text) for the caller to place."""
    x = x0
    renderer = ax.figure.canvas.get_renderer()
    for lab_, v, col in parts:
        w = v / total
        ax.add_patch(plt.Rectangle((x, y), w, h, fc=col, ec=fs.SURFACE, lw=fs.pt(2), zorder=3))
        if labels:
            t = ax.text(x + w / 2, y + h / 2, lab_, ha="center", va="center", fontsize=size, color=_ink_on(col),
                        zorder=4)
            bb = t.get_window_extent(renderer=renderer)
            ax_w = ax.get_window_extent(renderer=renderer).width
            if bb.width + 6 > w * ax_w:
                t.remove()
                if callouts is not None:
                    callouts.append((x + w / 2, lab_))
        x += w


def frame_funnel(out: pathlib.Path, name: str = "frame_funnel", ext: str = ".png") -> None:
    R = ledger()["fig3_rates"]
    dc = R["derived_counts_per_10k_frames_opt"]
    sd = R["stop_depth_pct_of_requested"]
    oc = R["admitted_frames_by_outcome_pct_of_frames_opt"]
    fig = plt.figure(figsize=(W7, 5.0))
    ov = fs.overlay(fig)
    fs.title(fig, 0.3, 4.70, "Where 10,000 frames go: one frame's transaction", size=10.5)
    ov.text(0.3, 4.47, "rates reported in the paper (Fig. 3b); thick bar: optimized build, thin bar: reference build",
            fontsize=7.5, color=fs.INK2, va="center")
    ax = fs.axes_in(fig, 2.05, 0.62, 3.95, 3.62)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 4)
    ax.axis("off")
    rows = [
        ("All frames", "10,000", [(f"exit: z_B retires  {R['base_exit_pct_of_frames']['optimized']}%",
                                   R["base_exit_pct_of_frames"]["optimized"], GREY_L),
                                  (f"admitted  {R['admitted_pct_of_frames']['optimized']}%",
                                   R["admitted_pct_of_frames"]["optimized"], RAMP[3])],
         [R["base_exit_pct_of_frames"]["reference"], R["admitted_pct_of_frames"]["reference"]],
         f"{dc['exit_frames']:,} exit · {dc['admitted_frames']:,} admitted"),
        ("Post-exit destinations", "16 per admitted frame", [
            (f"R_i = 0  {R['post_exit_destinations_R0_pct']['optimized']}%",
             R["post_exit_destinations_R0_pct"]["optimized"], GREY_L),
            (f"R_i = 1  {R['requested_R1_pct_of_post_exit_dest']['optimized']}%",
             R["requested_R1_pct_of_post_exit_dest"]["optimized"], RAMP[1]),
            (f"R_i = 2  {R['requested_R2_pct_of_post_exit_dest']['optimized']}%",
             R["requested_R2_pct_of_post_exit_dest"]["optimized"], RAMP[3])],
         [R["post_exit_destinations_R0_pct"]["reference"], R["requested_R1_pct_of_post_exit_dest"]["reference"],
          R["requested_R2_pct_of_post_exit_dest"]["reference"]],
         f"{dc['post_exit_destinations']:,} destinations · {dc['R0_destinations']:,} with R_i = 0 · "
         f"{dc['requested_destinations']:,} requested"),
        ("Requested destinations", "deepest plane disclosed", [
            (f"q6  {sd['optimized'][0]:g}%", sd["optimized"][0], RAMP[0]),
            (f"q7  {sd['optimized'][1]:g}%", sd["optimized"][1], RAMP[1]),
            (f"q8–q9  {sd['optimized'][2]:g}%", sd["optimized"][2], RAMP[2]),
            (f"q10  {sd['optimized'][3]:g}%", sd["optimized"][3], RAMP[3])],
         sd["reference"],
         f"{dc['q6']:,} · {dc['q7']:,} · {dc['q8_q9']:,} · {dc['q10']:,} destinations per 10,000 frames"),
        ("Admitted frames", "by outcome, % of all frames", [
            (f"native R_frame = 1  {oc['native_R_frame_1']:g}", oc["native_R_frame_1"], RAMP[1]),
            (f"R_frame = 2  {oc['R_frame_2']:g}", oc["R_frame_2"], RAMP[3]),
            (f"rescue {oc['rescue']:g}", oc["rescue"], fs.ORANGE),
            (f"all-zero {oc['all_zero']:g}", oc["all_zero"], GREY_M),
            (f"fail-closed {oc['fail_closed']:g}", oc["fail_closed"], RED)],
         None, f"total {oc['total']:g}% of all frames (optimized); reference R_frame = 2: {R['r_frame_2_pct_reference']:g}%"),
    ]
    assert abs(sum(v for _, v, _ in rows[3][2]) - oc["total"]) < 1e-9
    for k, (title, denom, parts, ref, note) in enumerate(rows):
        y = 3.48 - k * 0.98
        total = sum(v for _, v, _ in parts)
        callouts = []
        _seg_bar(ax, y, 0.30, parts, total, callouts=callouts)
        if ref is not None:
            _seg_bar(ax, y - 0.13, 0.09, [(lab_, v, col) for (lab_, _, col), v in zip(parts, ref)], sum(ref),
                     labels=False)
        nco = len(callouts)
        for j, (cx, txt) in enumerate(sorted(callouts)):
            ty = y + 0.15 + (nco - 1) / 2 * 0.2 - 0.2 * j
            y0 = y + 0.30 if ty > y + 0.2 else (y if ty < y + 0.1 else y + 0.15)
            x0 = cx if y0 != y + 0.15 else 1.0
            ax.plot([x0, x0, 1.035] if y0 != y + 0.15 else [x0, 1.035],
                    [y0, y0 + (0.05 if y0 > y + 0.2 else -0.05), ty] if y0 != y + 0.15 else [y0, ty],
                    color=fs.BASE, lw=fs.pt(1), zorder=2, clip_on=False)
            ax.text(1.045, ty, txt, ha="left", va="center", fontsize=7.5, color=fs.INK2, clip_on=False)
        ax.text(0, y - 0.27, note, ha="left", va="center", fontsize=7, color=fs.MUTED)
        ov.text(0.3, 0.62 + (y + 0.15) / 4 * 3.62, title, fontsize=8.5, color=fs.INK, fontweight=fs.W_STRONG,
                va="bottom")
        ov.text(0.3, 0.62 + (y + 0.15) / 4 * 3.62 - 0.04, denom, fontsize=7.5, color=fs.INK2, va="top")
    ov.text(0.3, 0.26, "Values from ledger/paper_reported.json (Fig. 3b). Counts per 10,000 frames are derived "
            "from the optimized rates.", fontsize=7, color=fs.MUTED, va="center")
    fs.save(fig, out / f"{name}{ext}")
    write_csv(csv_path(out, "frame_funnel.csv"), ["row", "part", "optimized", "reference"],
              [(t, lab_, v, ("" if ref is None else ref[i])) for t, _, parts, ref, _ in rows
               for i, (lab_, v, _) in enumerate(parts)])


def latency_budget(out: pathlib.Path, name: str = "latency_budget", ext: str = ".png") -> None:
    Cf = ledger()["config"]
    lb, ii, tails = Cf["latency_budget_kcycles"], Cf["ii_cycles"], Cf["conditional_tails_kcycles"]
    tmax = Cf["t_max_cycles"] / 1e3
    fig = plt.figure(figsize=(W7, 3.9))
    ov = fs.overlay(fig)
    fs.title(fig, 0.3, 3.62, "Latency budget at 200 MHz against the 80k-cycle deadline", size=10.5)
    ov.text(0.3, 3.40, "values reported in the paper (Fig. 3c, Table 4)", fontsize=7.5, color=fs.INK2, va="center")
    # (a) frame latency
    fs.title(fig, 0.3, 3.05, "(a)  Frame latency, kcycles", size=9)
    ax = fs.axes_in(fig, 1.25, 2.05, 5.6, 0.85)
    fs.style(ax, grid="x")
    ax.set_xlim(0, 84)
    ax.set_ylim(-0.6, 1.6)
    ax.set_yticks([1, 0])
    ax.set_yticklabels(["optimized", "reference"], fontsize=8, color=fs.INK2)
    for y, key, mk in ((1, "optimized", "s"), (0, "reference", "o")):
        v = lb[key]
        ax.add_patch(plt.Rectangle((0, y - 0.13), v["base_ready"], 0.26, fc=GREY_L, ec="none", zorder=2))
        fs.dot(ax, v["p99"], y, fs.BLUE, marker="o", size=8)
        fs.dot(ax, v["p999"], y, RAMP[3], marker="D", size=8)
        ax.plot([ii[key] / 1e3] * 2, [y - 0.3, y + 0.3], color=fs.INK, lw=fs.pt(2), zorder=4)
        ax.text(v["p999"] + 1.6, y, f"p999 {v['p999']:g}k = {v['p999_pct_tmax']:g}% of T_max", fontsize=7.5,
                color=fs.INK2, va="center")
    ax.axvline(tmax, color=fs.INK2, lw=fs.pt(1.5), ls=(0, (5, 3)), zorder=1)
    ax.text(tmax - 0.8, 1.52, "T_max = 80k cycles (0.40 ms)", ha="right", va="center", fontsize=7.5, color=fs.INK2)
    ax.tick_params(axis="x", labelsize=7.5)
    leg = [plt.Rectangle((0, 0), 1, 1, fc=GREY_L, ec="none"),
           Line2D([], [], marker="o", ls="", color=fs.BLUE, ms=fs.pt(8)),
           Line2D([], [], marker="D", ls="", color=RAMP[3], ms=fs.pt(8)),
           Line2D([], [], color=fs.INK, lw=fs.pt(2))]
    fig.legend(leg, ["base ready", "p99", "p999", "initiation interval"], loc="lower left",
               bbox_to_anchor=(1.25 / W7, 1.48 / 3.9), ncol=4, fontsize=7.5, handlelength=1.4, columnspacing=1.6)
    # (b) conditional tails
    fs.title(fig, 0.3, 1.25, "(b)  Conditional tail per stage, kcycles", size=9)
    ov.scatter([4.55], [1.285], s=fs.pt(8) ** 2, marker="s", c=fs.BLUE)
    ov.text(4.65, 1.285, "optimized", fontsize=7.5, color=fs.INK2, va="center")
    ov.scatter([5.45], [1.285], s=fs.pt(8) ** 2, marker="o", c=fs.MUTED)
    ov.text(5.55, 1.285, "reference", fontsize=7.5, color=fs.INK2, va="center")
    axb = fs.axes_in(fig, 1.25, 0.38, 5.6, 0.72)
    fs.style(axb, grid="x")
    order = tails["order"]
    xs = np.arange(len(order))
    axb.set_xlim(0, 1.4)
    axb.set_ylim(-0.6, len(order) - 0.4)
    axb.set_yticks(xs[::-1])
    axb.set_yticklabels(order, fontsize=8, color=fs.INK2)
    for j, st in enumerate(order):
        yy = len(order) - 1 - j
        o, r = tails["optimized"][j], tails["reference"][j]
        axb.plot([o, r], [yy, yy], color=fs.BASE, lw=fs.pt(2), zorder=2)
        fs.dot(axb, o, yy, fs.BLUE, marker="s", size=8)
        fs.dot(axb, r, yy, fs.MUTED, marker="o", size=8)
        axb.text(max(o, r) + 0.04, yy, f"{o:g} (ref. {r:g})", fontsize=7.5, color=fs.INK2, va="center")
    axb.tick_params(axis="x", labelsize=7.5)
    fs.save(fig, out / f"{name}{ext}")
    write_csv(csv_path(out, "latency_budget.csv"), ["build", "base_ready_k", "p99_k", "p999_k", "p999_pct_tmax", "ii_k"],
              [(k, lb[k]["base_ready"], lb[k]["p99"], lb[k]["p999"], lb[k]["p999_pct_tmax"], ii[k] / 1e3)
               for k in ("optimized", "reference")])


def certification_depth(out: pathlib.Path, name: str = "certification_depth", ext: str = ".png") -> None:
    A = ANCHOR
    L = ledger()["stop_depth_tables"]["theory_constants"]
    fig = plt.figure(figsize=(W7, 3.3))
    ov = fs.overlay(fig)
    fs.title(fig, 0.3, 3.04, "Why disclosure terminates: width per plane and certifiable depth per gap", size=10.5)
    ov.text(0.3, 2.82, "closed forms of accord/theory.py for (b_r, b_p) = (10, 6), d_s = 16; unrounded (u = 0)",
            fontsize=7.5, color=fs.INK2, va="center")
    # (a) Gamma_t with the halving guide
    fs.title(fig, 0.3, 2.50, "(a)  Lemma 2: worst-case width Γ_t", size=9)
    ax = fs.axes_in(fig, 0.95, 0.75, 2.35, 1.55)
    fs.style(ax, grid="y", spines=("bottom", "left"))
    ts = np.arange(A.DB)
    g = np.array([theory.gamma(t, A) for t in ts], dtype=float)
    guide = g[0] / 2.0 ** ts
    ax.set_yscale("log")
    ax.plot(ts, guide, color=fs.BASE, lw=fs.pt(1.5), ls=(0, (4, 3)), zorder=2)
    fs.line(ax, ts, g, fs.BLUE)
    for t, v in zip(ts, g):
        fs.dot(ax, t, v, fs.BLUE)
        fs.lab(ax, t, v, f"{v / 1e3:.0f}k", dx=6, dy=9, size=7.5)
    ax.text(3.12, guide[3], "× ½ per plane", fontsize=7, color=fs.MUTED, ha="left", va="center")
    ax.set_xticks(list(ts) + [4])
    ax.set_xticklabels(["q6", "+1", "+2", "+3", "+4"])
    ax.set_xlim(-0.3, 4.3)
    ax.set_ylim(1e4, 6e5)
    ax.set_yticks([1e4, 1e5])
    ax.set_yticklabels(["10k", "100k"])
    ax.text(4.0, 1.25e4, "Γ_4 = 0", ha="center", va="bottom", fontsize=7.5, color=fs.INK2)
    ax.set_xlabel("planes disclosed", fontsize=8)
    ax.set_ylabel("score units", fontsize=8)
    # (b) T_cert vs gap
    fs.title(fig, 3.75, 2.50, "(b)  Eq. (8): planes needed vs boundary gap Δ", size=9)
    axb = fs.axes_in(fig, 4.35, 0.75, 2.6, 1.55)
    fs.style(axb, grid="y", spines=("bottom", "left"))
    d = np.logspace(3.5, 6.2, 800)
    tc = np.array([theory.t_cert_eq8(x, A) for x in d])
    axb.step(d, tc, where="post", color=fs.BLUE, lw=fs.pt(2), zorder=3)
    axb.set_xscale("log")
    for t in range(A.DB):
        axb.axvline(2 * theory.gamma(t, A), color=GREY_L, lw=fs.pt(1), zorder=1)
    ex_d, ex_t = L["fig2_example_gap"], L["fig2_example_T_cert"]
    assert theory.t_cert_eq8(ex_d, A) == ex_t
    fs.dot(axb, ex_d, ex_t, fs.ORANGE, size=9)
    axb.annotate(f"paper's Fig. 2 example\nΔ = {ex_d / 1e3:.1f}k → {ex_t} planes", xy=(ex_d, ex_t), xytext=(1.2e5, 3.9),
                 ha="left", va="center", fontsize=7.5, color=fs.INK2, linespacing=1.3,
                 arrowprops=dict(arrowstyle="-", color=fs.BASE, lw=fs.pt(1), shrinkA=2, shrinkB=5))
    axb.set_ylim(-0.4, 4.6)
    axb.set_yticks(range(5))
    axb.set_xticks([1e4, 1e5, 1e6])
    axb.set_xticklabels(["10k", "100k", "1M"])
    axb.set_xlabel("gap Δ between the R-th and (R+1)-th reference score", fontsize=8)
    axb.set_ylabel("T_cert (planes)", fontsize=8)
    ov.text(0.3, 0.12, "The steps of (b) sit at 2Γ_t, at least a factor of 2 apart: each halving of Δ costs at most "
            "one more plane.", fontsize=7, color=fs.MUTED, va="center")
    fs.save(fig, out / f"{name}{ext}")
    write_csv(csv_path(out, "certification_depth.csv"), ["t", "gamma_t", "two_gamma_t"],
              [(int(t), int(v), int(2 * v)) for t, v in zip(ts, g)])


def tost_power(out: pathlib.Path, name: str = "tost_power", ext: str = ".png") -> None:
    from scipy.stats import norm
    Lg = ledger()
    n, margin = Lg["table5"]["n_images"], Lg["table5"]["margin_pp"] / 100
    z = norm.ppf(0.95)
    npm = np.arange(1, 401)
    s = np.sqrt(npm / n) / np.sqrt(n)
    thr = margin - z * s
    power = np.where(thr > 0, 2 * norm.cdf(thr / s) - 1, 0.0)
    pts = {}
    for key in ("matched", "ungated"):
        e = Lg["prop2_example"][key]
        r = tost(e["n01"], e["n10"], n, margin=margin, alpha=0.05)
        pts[key] = (e["n01"] + e["n10"], r)
        assert abs(r.s * 100 - e["s_pp"]) < 6e-4, (key, r.s)
    fig = plt.figure(figsize=(W7, 3.0))
    ov = fs.overlay(fig)
    fs.title(fig, 0.3, 2.74, "Proposition 2: when a ±0.25 pp equivalence can be declared (n = 10,000 pairs)", size=10.5)
    ov.text(0.3, 2.52, "computed by accord.stats.paired; points: the paper's matched and ungated comparisons",
            fontsize=7.5, color=fs.INK2, va="center")
    fs.title(fig, 0.3, 2.20, "(a)  standard error s of the paired difference", size=9)
    ax = fs.axes_in(fig, 0.95, 0.5, 2.55, 1.5)
    fs.style(ax, grid="y", spines=("bottom", "left"))
    fs.line(ax, npm, s * 100, fs.BLUE)
    smax = margin / z * 100
    ax.axhline(smax, color=fs.INK2, lw=fs.pt(1.5), ls=(0, (5, 3)))
    ax.text(5, smax + 0.006, f"s < δ / z = {smax:.3f} pp needed", fontsize=7, color=fs.INK2, va="bottom")
    for key, mk in (("matched", "s"), ("ungated", "o")):
        nn, r = pts[key]
        fs.dot(ax, nn, r.s * 100, fs.ORANGE, marker=mk, size=9)
        txt = f"{key}: {nn} discordant\ns = {r.s * 100:.3f} pp"
        fs.lab(ax, nn, r.s * 100, txt, dx=7, dy=-17 if key == "ungated" else -14, ha="left", va="center", size=7.5)
    ax.set_xlim(0, 400)
    ax.set_ylim(0, 0.22)
    ax.set_xlabel("discordant pairs n01 + n10", fontsize=8)
    ax.set_ylabel("s (pp)", fontsize=8)
    fs.title(fig, 3.85, 2.20, "(b)  probability of declaring it at a true 0", size=9)
    axb = fs.axes_in(fig, 4.45, 0.5, 2.5, 1.5)
    fs.style(axb, grid="y", spines=("bottom", "left"))
    fs.line(axb, npm, power, fs.BLUE)
    nn, r = pts["matched"]
    fs.dot(axb, nn, r.power_at_zero, fs.ORANGE, marker="s", size=9)
    fs.lab(axb, nn, r.power_at_zero, f"matched: {r.power_at_zero:.2f}", dx=8, dy=6, size=7.5)
    nn, r = pts["ungated"]
    fs.dot(axb, nn, r.power_at_zero, fs.ORANGE, marker="o", size=9)
    fs.lab(axb, nn, r.power_at_zero, "ungated: 0\ns above the limit", dx=2, dy=19, ha="left", size=7.5)
    axb.set_xlim(0, 400)
    axb.set_ylim(-0.04, 1.04)
    axb.set_xlabel("discordant pairs n01 + n10", fontsize=8)
    axb.set_ylabel("power at Δ = 0", fontsize=8)
    fs.save(fig, out / f"{name}{ext}")
    write_csv(csv_path(out, "tost_power.csv"), ["discordant", "s_pp", "threshold_pp", "power_at_zero"],
              [(int(a), f"{b * 100:.5f}", f"{c * 100:.5f}", f"{d_:.5f}") for a, b, c, d_ in
               zip(npm[::10], s[::10], thr[::10], power[::10])])


def zero_event_bounds(out: pathlib.Path, name: str = "zero_event_bounds", ext: str = ".png") -> None:
    from accord.stats.bounds import clopper_pearson_zero_event_ucb as ucb
    T6 = ledger()["table6"]
    alpha = T6["alpha_per_endpoint"]
    fig = plt.figure(figsize=(W7, 3.1))
    ov = fs.overlay(fig)
    fs.title(fig, 0.3, 2.84, "Zero-event upper bounds: what n error-free units certify (Table 6)", size=10.5)
    ov.text(0.3, 2.62, f"one-sided Clopper–Pearson at α = {alpha} per endpoint, computed by accord.stats.bounds; "
            "points: the paper's endpoints", fontsize=7.5, color=fs.INK2, va="center")
    ax = fs.axes_in(fig, 0.95, 0.5, 4.0, 1.9)
    fs.style(ax, grid="y", spines=("bottom", "left"))
    nn = np.logspace(3.5, 9.2, 200)
    ax.plot(nn, [ucb(x, alpha) for x in nn], color=fs.BLUE, lw=fs.pt(2), zorder=3)
    ax.set_xscale("log")
    ax.set_yscale("log")
    names = {"top_r_identity_rank_decisions": "rank decisions", "top_r_identity_board_frames": "board frames",
             "visibility_and_range_traces": "visibility traces", "visible_output_paired_images": "paired images"}
    rows = []
    worst = 0.0
    for key, lab_ in names.items():
        for camp, mk in (("reference", "o"), ("optimized", "s")):
            e = T6["zero_event"][key][camp]
            u = ucb(e["n"], alpha)
            worst = max(worst, abs(u - e["ucb"]) / e["ucb"])
            fs.dot(ax, e["n"], u, fs.ORANGE if camp == "optimized" else fs.MUTED, marker=mk, size=8)
            rows.append((key, camp, e["n"], e["ucb"], f"{u:.4g}"))
    assert worst < 0.01, worst
    place = {"top_r_identity_rank_decisions": dict(dx=8, dy=-11, ha="left"),
             "top_r_identity_board_frames": dict(dx=7, dy=9, ha="left"),
             "visibility_and_range_traces": dict(dx=-9, dy=11, ha="right"),
             "visible_output_paired_images": dict(dx=7, dy=9, ha="left")}
    for key, lab_ in names.items():
        e = T6["zero_event"][key]["optimized"]
        if key == "visible_output_paired_images":
            lab_ += " (both campaigns)"
        fs.lab(ax, e["n"], ucb(e["n"], alpha), lab_, size=7.5, **place[key])
    ax.set_xlim(10 ** 3.5, 10 ** 9.2)
    ax.set_xticks([1e4, 1e5, 1e6, 1e7, 1e8, 1e9])
    ax.set_xticklabels(["10k", "100k", "1M", "10M", "100M", "1B"])
    ax.set_yticks([1e-8, 1e-6, 1e-4, 1e-2])
    ax.set_yticklabels(["10⁻⁸", "10⁻⁶", "10⁻⁴", "10⁻²"])
    ax.set_xlabel("event-free units n", fontsize=8)
    ax.set_ylabel("upper bound on the rate", fontsize=8)
    ov.text(5.25, 2.15, "UCB = 1 − α^(1/n) ≈ 4.38 / n", fontsize=8, color=fs.INK, va="center")
    ov.text(5.25, 1.88, "four endpoints, α = 0.0125 each:", fontsize=7.5, color=fs.INK2, va="center")
    ov.text(5.25, 1.68, "family-wise 0.05", fontsize=7.5, color=fs.INK2, va="center")
    ov.scatter([5.33], [1.30], s=fs.pt(8) ** 2, marker="s", c=fs.ORANGE)
    ov.text(5.45, 1.30, "optimized campaign", fontsize=7.5, color=fs.INK2, va="center")
    ov.scatter([5.33], [1.08], s=fs.pt(8) ** 2, marker="o", c=fs.MUTED)
    ov.text(5.45, 1.08, "reference campaign", fontsize=7.5, color=fs.INK2, va="center")
    ov.text(5.25, 0.70, f"recomputed bounds agree with the", fontsize=7, color=fs.MUTED, va="center")
    ov.text(5.25, 0.53, f"paper's to {100 * worst:.2f}% (rounding)", fontsize=7, color=fs.MUTED, va="center")
    fs.save(fig, out / f"{name}{ext}")
    write_csv(csv_path(out, "zero_event_bounds.csv"), ["endpoint", "campaign", "n", "ucb_paper", "ucb_recomputed"], rows)


def ownership(out: pathlib.Path, name: str = "ownership", ext: str = ".png") -> None:
    T4 = ledger()["table4_ownership"]
    cap = T4["zu3eg_capacity"]
    keys = ["base_sbe_tokenizer_fifo", "speculative_trunk_qk_ca_arcs", "gate_checker_gct_replay",
            "gate_messages_shadow_commit"]
    labs = ["base: SBE, tokenizer, FIFO", "speculative: trunk, q/k, CA-ARCS", "gate: checker, GCT, replay",
            "gate: messages, shadow, Commit"]
    cols = [GREY_M, fs.ORANGE, TEAL, TEAL_L]
    fig = plt.figure(figsize=(W7, 3.8))
    ov = fs.overlay(fig)
    fs.title(fig, 0.3, 3.54, "Post-route ownership by trust layer, and the controls (Table 4)", size=10.5)
    ov.text(0.3, 3.32, "values reported in the paper; ZU3EG capacity: 70,560 LUT, 141,120 FF, 360 DSP, 216 BRAM36",
            fontsize=7.5, color=fs.INK2, va="center")
    fs.title(fig, 0.3, 3.02, "(a)  LUTs (thousands) by owner", size=9)
    ax = fs.axes_in(fig, 1.25, 1.97, 5.65, 0.9)
    fs.style(ax, grid="x")
    ax.set_xlim(0, 36)
    ax.set_ylim(-0.6, 1.6)
    ax.set_yticks([1, 0])
    ax.set_yticklabels(["optimized", "reference"], fontsize=8, color=fs.INK2)
    for y, camp in ((1, "optimized"), (0, "reference")):
        x = 0.0
        for k, c in zip(keys, cols):
            lut, share = T4[camp][k][0], T4[camp][k][4]
            ax.add_patch(plt.Rectangle((x, y - 0.3), lut, 0.6, fc=c, ec=fs.SURFACE, lw=fs.pt(2), zorder=3))
            if lut > 10:
                ax.text(x + lut / 2, y, f"{lut:g}k · {share:g}%", ha="center", va="center", fontsize=7.5,
                        color=_ink_on(c), zorder=4)
            elif lut > 3:
                ax.text(x + lut / 2, y, f"{share:g}%", ha="center", va="center", fontsize=7.5,
                        color=_ink_on(c), zorder=4)
            x += lut
        ax.text(x + 0.4, y, f"{T4[camp]['total'][0]:g}k", va="center", fontsize=7.5, color=fs.INK2)
        gate = T4[camp][keys[2]][4] + T4[camp][keys[3]][4]
        if camp == "optimized":
            ax.annotate(f"gate {gate:.1f}% of LUTs", xy=(x - 2, y + 0.3), xytext=(x - 2, y + 0.55), ha="center",
                        fontsize=7.5, color=fs.INK, arrowprops=dict(arrowstyle="-", color=fs.BASE, lw=fs.pt(1)))
    ax.tick_params(axis="x", labelsize=7.5)
    hs = [plt.Rectangle((0, 0), 1, 1, fc=c, ec="none") for c in cols]
    fig.legend(hs, labs, loc="upper left", bbox_to_anchor=(1.2 / W7, 1.88 / 3.8), ncol=2, fontsize=7.5,
               handlelength=1.2, columnspacing=1.6)
    fs.title(fig, 0.3, 1.22, "(b)  totals, % of the ZU3EG", size=9)
    builds = [("ACCORD-IC opt.", T4["optimized"]["total"], fs.BLUE, "s"),
              ("ACCORD-IC ref.", T4["reference"]["total"], fs.BLUE, "o"),
              ("matched q10", T4["controls_lut_ff_dsp_bram"]["matched"], fs.ORANGE, "s"),
              ("ungated q10", T4["controls_lut_ff_dsp_bram"]["ungated"], fs.ORANGE, "o"),
              ("MLP control", T4["controls_lut_ff_dsp_bram"]["mlp"], fs.MUTED, "o")]
    res = [("LUT", 0, 1000, cap["lut"]), ("FF", 1, 1000, cap["ff"]), ("DSP", 2, 1, cap["dsp"]),
           ("BRAM36", 3, 1, cap["bram36"])]
    pw, gap = 1.22, 0.16
    for j, (rn, i, mult, c_) in enumerate(res):
        axr = fs.axes_in(fig, 1.25 + j * (pw + gap), 0.32, pw, 0.72)
        fs.style(axr, grid="x")
        axr.set_xlim(0, 60)
        axr.set_ylim(-0.7, len(builds) - 0.3)
        axr.set_yticks(range(len(builds))[::-1])
        axr.set_yticklabels([b[0] for b in builds] if j == 0 else [], fontsize=7, color=fs.INK2)
        axr.set_xticks([0, 30, 60])
        axr.tick_params(axis="x", labelsize=7)
        axr.text(0, len(builds) - 0.1, f"{rn}, %", fontsize=7.5, color=fs.INK, fontweight=fs.W_STRONG)
        for k, (bn, tot, col, mk) in enumerate(builds):
            v = 100 * tot[i] * mult / c_
            fs.dot(axr, v, len(builds) - 1 - k, col, marker=mk, size=7)
    fs.save(fig, out / f"{name}{ext}")
    write_csv(csv_path(out, "ownership.csv"), ["build", "owner", "LUT_k", "FF_k", "DSP", "BRAM36", "LUT_share_pct"],
              [(camp, k, *T4[camp][k]) for camp in ("reference", "optimized") for k in keys])


TASK_COL = {"CIFAR-10": "#2a78d6", "CIFAR-100": "#eb6834", "Imagenette-10": "#1baf7a", "Tiny-ImageNet": "#4a3aa7"}
TASK_SHORT = {"CIFAR-10": "C10", "CIFAR-100": "C100", "Imagenette-10": "Img", "Tiny-ImageNet": "Tiny"}
PEER_MARK = {"ViG": "o", "MobileViG": "s", "GreedyViG": "^", "ClusterViG": "D"}


def _heat_table(ax, rows, cols, values, colour, fmt, split):
    """Value table with one tinted cell per entry; ``split`` is the column index where the D block starts."""
    ax.set_xlim(-0.5, len(cols) + 0.1)
    ax.set_ylim(len(rows) - 0.5, -0.5)
    ax.axis("off")
    for r, row in enumerate(values):
        for c, v in enumerate(row):
            x = c + (0.3 if c >= split else 0.0)
            fc = colour(v)
            ax.add_patch(plt.Rectangle((x - 0.46, r - 0.42), 0.92, 0.84, fc=fc, ec="none"))
            ax.text(x, r, fmt(v), ha="center", va="center", fontsize=7.5, color=_ink_on(fc))
    for r, name in enumerate(rows):
        ax.text(-0.62, r, name, ha="right", va="center", fontsize=7.5, color=fs.INK2)
    for c, name in enumerate(cols):
        ax.text(c + (0.3 if c >= split else 0.0), len(rows) - 0.38, name, ha="center", va="top", fontsize=7.5,
                color=fs.INK2)


def _mix(c0: str, c1: str, w: float) -> str:
    a = [int(c0[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * w)) for x, y in zip(a, b))


def breadth(out: pathlib.Path, name: str = "breadth", ext: str = ".png") -> None:
    """After the paper's Fig. 5: breadth over four tasks (all five panels)."""
    B = ledger()["breadth"]
    F = B["fig5"]
    tasks = F["tasks"]
    fig = plt.figure(figsize=(W7, 5.15))
    ov = fs.overlay(fig)
    fs.title(fig, 0.3, 4.89, "Breadth over four tasks (after the paper's Fig. 5)", size=10.5)
    ov.text(0.3, 4.67, "values reported in the paper; panels (a) and (c) read from the figure's vector coordinates "
            "(ledger: breadth → fig5)", fontsize=7.5, color=fs.INK2, va="center")
    # keys: colour = task in (a)-(c); marker = design in (a)
    x = 0.3
    for t in tasks:
        ov.scatter([x + 0.05], [4.45], s=fs.pt(8) ** 2, marker="o", c=TASK_COL[t])
        ov.text(x + 0.16, 4.45, t, fontsize=7.5, color=fs.INK2, va="center")
        x += 0.33 + 0.063 * len(t)
    x = 0.3
    for lab_, mk, size in [("ViG", "o", 7), ("MobileViG", "s", 7), ("GreedyViG", "^", 7), ("ClusterViG", "D", 6.2),
                           ("ACCORD-IC reference build", "P", 7.5), ("optimized build; anchor in (c)", "*", 11)]:
        ov.scatter([x + 0.05], [4.27], s=fs.pt(size) ** 2, marker=mk, c=fs.INK if mk == "*" else fs.MUTED, linewidths=0)
        ov.text(x + 0.16, 4.27, lab_, fontsize=7.5, color=fs.INK2, va="center")
        x += 0.33 + 0.058 * len(lab_)

    # ---------------------------------------------------------------- (a) composite plane
    fs.title(fig, 0.3, 3.98, "(a)  Composites ÷ optimized ACCORD-IC", size=9)
    ax = fs.axes_in(fig, 0.72, 2.42, 2.1, 1.38)
    fs.style(ax, grid=None, spines=("bottom", "left"))
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(0.8, 17)
    ax.set_ylim(0.37, 1.13)
    for k in (1, 2, 3, 5):
        xs = np.array([max(0.8, k / 1.13), min(17.0, k / 0.37)])
        ax.plot(xs, k / xs, color=fs.GRID, lw=fs.pt(1.5), zorder=1)
        ax.text(k / 1.07 * 1.05, 1.07, f"{k}×", fontsize=7, color=fs.MUTED, ha="left", va="center")
    A = F["a_composite_plane"]
    ax.scatter([1], [1], marker="*", s=fs.pt(13) ** 2, c=fs.INK, zorder=5, linewidths=0)
    for t in tasks:
        px, py = A["reference_build"][t]
        ax.scatter([px], [py], marker="P", s=fs.pt(7.5) ** 2, c=TASK_COL[t], edgecolors=fs.SURFACE,
                   linewidths=fs.pt(0.8), zorder=4)
        for peer, mk in PEER_MARK.items():
            px, py = A["peers"][peer][t]
            ax.scatter([px], [py], marker=mk, s=fs.pt(7 if mk != "D" else 6.2) ** 2, c=TASK_COL[t],
                       edgecolors=fs.SURFACE, linewidths=fs.pt(0.8), zorder=3)
    ax.set_xticks([1, 2, 5, 10])
    ax.set_xticklabels(["1", "2", "5", "10"])
    ax.set_yticks([0.4, 0.6, 0.8, 1.0])
    ax.set_yticklabels(["0.4", "0.6", "0.8", "1"])
    ax.minorticks_off()
    ax.tick_params(labelsize=7.5)
    ax.set_xlabel("AEDP ÷ optimized (log)", fontsize=8)
    ax.set_ylabel("$A_R$ ÷ optimized (log)", fontsize=8)

    # ---------------------------------------------------------------- (b) ClusterViG ÷ optimized
    fs.title(fig, 3.12, 3.98, "(b)  ClusterViG ÷ optimized", size=9)
    axb = fs.axes_in(fig, 3.42, 2.62, 1.42, 1.18)
    fs.style(axb, grid="y", spines=("bottom",))
    axb.set_yscale("log")
    Cb = F["b_clustervig_over_optimized"]
    for i, t in enumerate(tasks):
        e, u, tot = Cb["edp99"][i], Cb["u_sigma"][i], Cb["aedp"][i]
        col = TASK_COL[t]
        axb.add_patch(plt.Rectangle((i - 0.36, 1), 0.72, e - 1, fc=col, ec=fs.SURFACE, lw=fs.pt(2), zorder=3))
        axb.add_patch(plt.Rectangle((i - 0.36, e), 0.72, tot - e, fc=_mix(col, fs.SURFACE, 0.55), ec=fs.SURFACE,
                                    lw=fs.pt(2), zorder=3))
        axb.text(i, math.sqrt(e), f"{e:g}", ha="center", va="center", fontsize=7.5, color="#ffffff", zorder=4)
        axb.text(i, math.sqrt(e * tot), f"{u:g}", ha="center", va="center", fontsize=7.5, color=fs.INK, zorder=4)
        axb.text(i, tot * 1.07, f"×{tot:g}", ha="center", va="bottom", fontsize=7.5, color=fs.INK)
        axb.text(i, 0.80, f"{TASK_SHORT[t]}\n{Cb['edp99_log_share_pct'][i]}%", ha="center", va="top", fontsize=7.5,
                 color=fs.INK2, linespacing=1.3)
    axb.set_xlim(-0.6, 3.6)
    axb.set_ylim(1, 9.5)
    axb.set_xticks([])
    axb.set_yticks([1, 2, 5])
    axb.set_yticklabels(["1", "2", "5"])
    axb.minorticks_off()
    axb.tick_params(labelsize=7.5)
    axb.set_ylabel("ratio (log)", fontsize=8)
    ov.text(3.12, 2.05, "dark: EDP99 ratio · light: $U_Σ$ ratio", fontsize=7, color=fs.MUTED, va="center")
    ov.text(3.12, 1.92, "%: EDP99 share of the log ratio", fontsize=7, color=fs.MUTED, va="center")

    # ---------------------------------------------------------------- (c) co-designed N-D
    fs.title(fig, 5.12, 3.98, "(c)  Co-designed N–D", size=9)
    axc = fs.axes_in(fig, 5.52, 2.42, 1.48, 1.38)
    fs.style(axc, grid="y", spines=("bottom", "left"))
    axc.set_xscale("log")
    Cc = F["c_codesigned"]
    for pt_ in Cc["all_48_points"]:
        axc.scatter([pt_["aedp_over_anchor"]] * 4, pt_["top1_minus_anchor_pp"], s=fs.pt(3.2) ** 2, c=fs.LIGHT,
                    zorder=2, linewidths=0)
    fN = [Cc["aedp_over_anchor_N"][str(n)] for n in B["N"]]
    fD = [Cc["aedp_over_anchor_D"][str(d)] for d in B["D"]]
    for t in tasks:
        axc.plot(fN, Cc["top1_minus_anchor_pp_N_slice_D128"][t], color=TASK_COL[t], lw=fs.pt(1.6), marker="o",
                 ms=fs.pt(4.2), mec=fs.SURFACE, mew=fs.pt(0.6), zorder=4)
        axc.plot(fD, Cc["top1_minus_anchor_pp_D_slice_N16"][t], color=TASK_COL[t], lw=fs.pt(1.3), ls=(0, (3, 1.6)),
                 marker="s", ms=fs.pt(3.8), mec=fs.SURFACE, mew=fs.pt(0.6), zorder=3)
    axc.scatter([1], [0], marker="*", s=fs.pt(11) ** 2, c=fs.INK, zorder=6, linewidths=0)
    axc.set_xlim(0.7, 3.4)
    axc.set_ylim(-0.75, 1.15)
    axc.set_xticks([0.8, 1, 1.5, 2, 3])
    axc.set_xticklabels(["0.8", "1", "1.5", "2", "3"])
    axc.minorticks_off()
    axc.set_yticks([-0.5, 0, 0.5, 1])
    axc.tick_params(labelsize=7.5)
    axc.set_xlabel("AEDP ÷ anchor (log)", fontsize=8)
    axc.set_ylabel("Top-1 − anchor (pp)", fontsize=8)
    hc = [Line2D([], [], color=fs.MUTED, lw=fs.pt(1.6), marker="o", ms=fs.pt(4.2)),
          Line2D([], [], color=fs.MUTED, lw=fs.pt(1.3), ls=(0, (3, 1.6)), marker="s", ms=fs.pt(3.8)),
          Line2D([], [], color=fs.LIGHT, ls="", marker="o", ms=fs.pt(3.2))]
    fig.legend(hc, ["N slice, D = 128", "D slice, N = 16", "all 48 builds"], loc="lower right",
               bbox_to_anchor=(7.02 / W7, 2.44 / 5.15), fontsize=7, handlelength=1.8, labelspacing=0.25, borderpad=0.2)

    # ---------------------------------------------------------------- (d), (e) tables
    cols = ["16★", "32", "64", "96", "64", "256"]
    Dq, De = F["d_q6_closure_pct"], F["e_demand_over_anchor"]
    fs.title(fig, 0.3, 1.70, "(d)  q6 closure of requested destinations, %", size=9)
    axd = fs.axes_in(fig, 1.22, 0.52, 2.18, 1.04)
    vals = [Dq["N_at_D128"][t] + Dq["D_at_N16"][t] for t in tasks]
    _heat_table(axd, tasks, cols, vals, lambda v: _mix("#dbe9fb", RAMP[3], (v - 55) / 42), lambda v: f"{v:g}", 4)
    fs.title(fig, 3.82, 1.70, "(e)  Plane-service demand W ÷ anchor", size=9)
    axe = fs.axes_in(fig, 4.74, 0.52, 2.18, 1.04)
    vals = [De["N_at_D128"][t] + De["D_at_N16"][t] for t in tasks]

    def demand_colour(v):
        return _mix("#f1f0ec", "#c8502a", min(1.0, (v - 1) / 1.9)) if v >= 1 else _mix("#f1f0ec", RAMP[2], (1 - v) / 0.3)

    _heat_table(axe, tasks, cols, vals, demand_colour, lambda v: f"{v:.2f}", 4)
    for x0 in (1.22, 4.74):
        ov.text(x0 + 2.18 * (2.0 / 6.4), 0.27, "N (D = 128)", fontsize=7.5, color=fs.INK2, ha="center", va="center")
        ov.text(x0 + 2.18 * (5.3 / 6.4), 0.27, "D (N = 16)", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    ov.text(0.3, 0.08, "★ anchor (N = 16, D = 128). AEDP = EDP99 · $U_Σ$, $A_R$ = Top-1 / $U_Σ$; gray lines in (a): "
            "constant $A_R$ · AEDP = Top-1 · EDP99.", fontsize=7, color=fs.MUTED, va="center")
    fs.save(fig, out / f"{name}{ext}")
    stem = "fig5" if name.startswith("fig5") else "breadth"
    write_csv(csv_path(out, f"{stem}_composites.csv"), ["design", "task", "AEDP_over_optimized", "AR_over_optimized"],
              [("ACCORD-IC reference", t, *A["reference_build"][t]) for t in tasks]
              + [(peer, t, *A["peers"][peer][t]) for peer in PEER_MARK for t in tasks])
    write_csv(csv_path(out, f"{stem}_codesigned.csv"), ["N", "D", "AEDP_over_anchor", "top1_minus_anchor_pp_sorted"],
              [(q["N"], q["D"], q["aedp_over_anchor"], " ".join(f"{v:g}" for v in q["top1_minus_anchor_pp"]))
               for q in Cc["all_48_points"]])
    write_csv(csv_path(out, f"{stem}_tables.csv" if stem == "fig5" else "breadth.csv"),
              ["task", "top1_clustervig_pct", "top1_opt_pct"] + [f"q6_closure_{c}" for c in ("N16", "N32", "N64", "N96", "D64", "D256")]
              + [f"demand_{c}" for c in ("N16", "N32", "N64", "N96", "D64", "D256")],
              [(t, B["top1_clustervig_pct"][i], B["top1_opt_pct"][i], *(Dq["N_at_D128"][t] + Dq["D_at_N16"][t]),
                *(De["N_at_D128"][t] + De["D_at_N16"][t])) for i, t in enumerate(tasks)])


DOCS_FIGURES = {
    "certification": fig2, "paired_controls": fig4, "frame_funnel": frame_funnel, "latency_budget": latency_budget,
    "certification_depth": certification_depth, "tost_power": tost_power, "zero_event_bounds": zero_event_bounds,
    "ownership": ownership, "breadth": breadth,
}


def main() -> int:
    global CSV_SUBDIR
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=None, help="output directory (default outputs/figures, or docs/figures with --docs)")
    ap.add_argument("--only", nargs="*", default=None,
                    help="fig2 fig4 fig5 for the paper figures; with --docs, names from DOCS_FIGURES")
    ap.add_argument("--docs", action="store_true",
                    help="write the committed SVG figures of docs/figures (CSV data in docs/figures/data)")
    a = ap.parse_args()
    fs.setup()
    if a.docs:
        out = pathlib.Path(a.out) if a.out else ROOT / "docs" / "figures"
        out.mkdir(parents=True, exist_ok=True)
        CSV_SUBDIR = "data"
        for name, fn in DOCS_FIGURES.items():
            if a.only is None or name in a.only:
                fn(out, name=name, ext=".svg")
                print("wrote", name)
        return 0
    out = pathlib.Path(a.out) if a.out else ROOT / "outputs" / "figures"
    out.mkdir(parents=True, exist_ok=True)
    for name, fn in (("fig2", fig2), ("fig4", fig4), ("fig5", lambda o: breadth(o, name="fig5_breadth"))):
        if a.only is None or name in a.only:
            fn(out)
            print("wrote", name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
