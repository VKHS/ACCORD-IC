#!/usr/bin/env python3
"""Regenerate the repository's figures from the ledger and from this repository's own code.

    python scripts/make_figures.py [--out outputs/figures] [--only fig2 fig4]

fig2_certification.png    low-bit certification, after paper Fig. 2
    (a) bit-product bands and the measured reach probabilities   ledger/paper_reported.json
    (b) a constructed closure example                            accord.certify (synthetic operands)
    (c) global budget 2*Gamma_t and realized widths vs the gap   accord.theory + the same example
    (d) measured stopping-depth tail                             ledger/paper_reported.json
fig4_paired_controls.png  paired CIFAR-100 controls, after paper Fig. 4
    (a) Top-1 vs p99 EDP, (b) energy-latency plane, (c) paired gains, zoom: equivalence
    values from ledger/paper_reported.json; intervals recomputed by accord.stats from n01/n10

The constructed example in fig2 (b, c) is a stand-in: its operands are drawn from a seeded
generator and satisfy the properties the paper describes (open after q6, closed after one plane,
Eq. (8) needing three); the seed of the paper's own example is not recoverable. Every figure is
written next to a CSV holding the plotted numbers.
"""
from __future__ import annotations

import argparse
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


def write_csv(path, header, rows) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


# =============================================================================== Fig. 2
def g(x: float) -> str:
    return f"{x:.3g}"


def fig2(out: pathlib.Path) -> None:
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
    fs.save(fig, out / "fig2_certification.png")

    write_csv(out / "fig2_tail.csv", ["campaign", "pr_ge1", "pr_ge2", "pr_ge3_lo", "pr_ge3_hi", "pr_ge4"],
              [[k, v["ge1"], v["ge2"], v["ge3"][0], v["ge3"][1], v["ge4"]] for k, v in pr.items()])
    rows = []
    for rank, c in enumerate(order, 1):
        rows.append([rank, c, int(s[c]), int(top[c]), int(L0[c]), int(U0[c]), int(L1[c]), int(U1[c])])
    write_csv(out / "fig2_example.csv", ["rank", "candidate", "reference_score", "reference_top_r", "L_q6", "U_q6", "L_plus1",
                                         "U_plus1"], rows)
    write_csv(out / "fig2_example_widths.csv", ["planes", "two_gamma_t", "w_plus_plus_w_minus", "gap"],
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


def fig4(out: pathlib.Path) -> None:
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
    fs.save(fig, out / "fig4_paired_controls.png")

    rows_csv = []
    for p in pts:
        d = p.get("delta")
        rows_csv.append([p["campaign"], p["name"], p["top1"], p["E"], p["p99"], p["edp"], d if d is not None else "",
                         *(p["ci95"] if d is not None else ("", ""))])
    write_csv(out / "fig4_paired.csv", ["campaign", "system", "top1_pct", "energy_mj", "p99_ms", "edp99", "delta_pp",
                                        "ci95_lo_pp", "ci95_hi_pp"], rows_csv)
    zr = []
    for p in near:
        r = tost(p["n01"], p["n10"], n, margin=margin)
        zr.append([p["campaign"], p["name"], round(r.delta * 100, 3), *[round(v * 100, 3) for v in r.ci95],
                   *[round(v * 100, 3) for v in r.ci90], int(r.equivalent)])
    write_csv(out / "fig4_zoom.csv", ["campaign", "system", "delta_pp", "ci95_lo", "ci95_hi", "ci90_lo", "ci90_hi", "equivalent"], zr)
    print("fig4: zoom", zr)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "outputs" / "figures"))
    ap.add_argument("--only", nargs="*", choices=["fig2", "fig4"], default=None)
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    fs.setup()
    for name, fn in (("fig2", fig2), ("fig4", fig4)):
        if a.only is None or name in a.only:
            fn(out)
            print("wrote", name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
