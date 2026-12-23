"""Figures of the complete relation path as RTL (hw/path): cycles of the generated Verilog, not of a model.

Drawn by scripts/make_figures.py --docs from ledger/rtl_path.json, ledger/rtl_synth.json and
docs/figures/data/path_*.csv, which hw/path/run.py --write and hw/synth/run.py --path --write record. The cycles are
those of the Verilog the open HLS flow generates (hls/bambu); they are no measurement on a device. What the paper
reports is drawn as a line and labelled as such. Colours as in the co-simulation figures: orange for the producer IP,
blue for the checker IP, greys for the shell and the PS.
"""
from __future__ import annotations

import csv
import json
import pathlib

import numpy as np

import figstyle as fs

plt = fs.plt
ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "figures" / "data"
W7 = 7.2
GREY_L, GREY_M = "#d9d8d1", "#b4b2a8"
ORANGE_L, ORANGE_D, ORANGE_P = "#f4a783", "#b8481c", "#f9d6c3"
BLUE_L, BLUE_D = "#86b6ef", "#184f95"
NOTE = ("Generated Verilog of both IPs (hls/bambu) in the shell, simulated cycle by cycle with Verilator (hw/path).\n"
        "Cycles of this RTL: no measurement on a device and no timing report.")


def _path(contract: str = "test") -> dict:
    return json.loads((ROOT / "ledger" / "rtl_path.json").read_text(encoding="utf-8"))["contracts"][contract]


def _csv(name: str) -> list[dict]:
    with open(DATA / name, newline="") as f:
        return list(csv.DictReader(f))


def _head(fig, height: float, title: str, sub: str | None = None, note: str = NOTE):
    ov = fs.overlay(fig)
    fs.title(fig, 0.3, height - 0.30, title, size=10.5)
    if sub:
        ov.text(0.3, height - 0.52, sub, fontsize=7.5, color=fs.INK2, va="center")
    ov.text(0.3, 0.19, note, fontsize=7, color=fs.MUTED, va="center", linespacing=1.3)
    return ov


def _k(ax, ticks, label: bool = True) -> None:
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{t / 1000:g}k" if t else "0" for t in ticks] if label else [], fontsize=7.5)


# ------------------------------------------------------------------------------------------------- one frame
def frame(out: pathlib.Path, name: str = "path_frame", ext: str = ".png") -> list[str]:
    """One frame of the smoke run: what each stage of the generated RTL does in which cycle, and one destination of it
    at a scale at which the words show."""
    ev = [(r["stage"], int(r["first_cycle"]), int(r["last_cycle"])) for r in _csv("path_frame_events.csv")]
    of = {}
    for what, a, b in ev:
        of.setdefault(what, []).append((a, b))
    end, H = of["output packet"][0][1], 5.35
    n_rec = len(of["record"]) - 1                                               # without the end record
    fig = plt.figure(figsize=(W7, H))
    _head(fig, H, "One frame on the generated RTL of the whole relation path",
          f"{n_rec} requested destinations, {len(of['row read'])} granted payload rows, {end:,} cycles from the first word of its base packet to the last word out")
    w, h = fig.get_size_inches()
    left, wid = 2.42, W7 - 2.42 - 0.3
    lanes = [("frame packet", "P", "frame packet from the PS"), ("trunk", "P", "integer trunk"), ("payload rows", "P", "payload rows to port A"),
             ("evidence", "P", "evidence packet"), ("certification", "P", "certification (CA-ARCS)"), ("record", "P", "witness records"),
             ("base packet", "C", "base packet"), ("evidence taken", "C", "evidence taken"), ("checks", "C", "record checked, grant"),
             ("row read", "C", "granted rows from port B"), ("output packet", "C", "Commit, output packet")]
    y = {k: i + (0.75 if who == "C" else 0) for i, (k, who, _) in enumerate(lanes)}
    checks = [(b, next((r[0] for r in of["row read"] if b < r[0] < b + 900), b + 380)) for a, b in of["record checked"][:-1]]
    bottom, tall = 2.05, 2.55
    ax = fs.axes_in(fig, left, bottom, wid, tall)
    fs.style(ax, grid="x")

    def bar(axis, key, a, b, col, least):
        if b - a < least:
            axis.plot([a, a], [y[key] - 0.33, y[key] + 0.33], color=col, lw=fs.pt(2), solid_capstyle="butt", zorder=4)
        else:
            axis.barh(y[key], b - a, left=a, height=0.62, color=col, edgecolor=fs.SURFACE, linewidth=fs.pt(1), zorder=3)
    for k in ("frame packet", "trunk", "payload rows", "evidence"):
        bar(ax, k, *of[k][0], fs.ORANGE, 220)
    cuts = [of["certification"][0][0]] + [b for _, b in of["record"][:-1]]      # one piece per requested destination
    for i, (a, b) in enumerate(zip(cuts, cuts[1:])):
        ax.barh(y["certification"], b - a, left=a, height=0.62, color=fs.ORANGE if i % 2 == 0 else ORANGE_L, linewidth=0, zorder=3)
    for a, b in of["record"]:
        bar(ax, "record", a, b, fs.ORANGE, 220)
    for k in ("base packet", "evidence taken"):
        bar(ax, k, *of[k][0], fs.BLUE, 220)
    for a, b in checks:
        bar(ax, "checks", a, b, fs.BLUE, 220)
    for a, b in of["row read"]:
        bar(ax, "row read", a, b, fs.BLUE, 220)
    settle = of["record checked"][-1][1]
    ax.barh(y["output packet"], end - settle, left=settle, height=0.62, color=BLUE_D, zorder=3)
    ax.set_ylim(len(lanes) + 0.25, -0.9)
    ax.set_xlim(0, 35500)
    ax.set_yticks([y[k] for k, _, _ in lanes])
    ax.set_yticklabels([t for _, _, t in lanes], fontsize=7.5, color=fs.INK2)
    _k(ax, range(0, 35001, 5000))
    span = len(lanes) + 0.25 + 0.9
    for at, txt in ((y["frame packet"], "producer IP"), (y["base packet"], "checker IP")):
        fig.text(0.3 / w, (bottom + tall * (len(lanes) + 0.25 - at) / span) / h, txt, fontsize=7.5, color=fs.INK, fontweight=fs.W_STRONG, va="center")
    a, b = of["trunk"][0]
    ax.text((a + b) / 2, y["trunk"], f"{b - a + 1:,} cycles", fontsize=7.5, color=fs.INK, ha="center", va="center", zorder=5)
    # the zoom: the first record, its checks and the rows it was granted
    r0, r1 = of["record"][0]
    c1 = checks[0][1]
    rows = [r for r in of["row read"] if r1 < r[0] < r1 + 900][:2]
    lo, hi = r0 - 30, rows[-1][1] + 190
    b0, t0 = 0.93, 0.52
    axz = fs.axes_in(fig, left, b0, wid, t0)
    fs.style(axz, grid="x")
    axz.barh(0, r1 - r0 + 1, left=r0, height=0.62, color=fs.ORANGE, zorder=3)
    axz.barh(1, c1 - r1 - 1, left=r1 + 1, height=0.62, color=fs.BLUE, zorder=3)
    for a, b in rows:
        axz.barh(1, b - a + 1, left=a, height=0.62, color=BLUE_D, zorder=4)
    axz.text(r1 + 6, 0, "8 words", fontsize=7.5, color=fs.INK2, va="center")
    axz.text((r1 + c1) / 2, 1, f"masks, bounds, closure, grant: {c1 - r1 - 1} cycles", fontsize=7.5, color="white", ha="center", va="center", zorder=5)
    axz.text(rows[-1][1] + 8, 1, "two rows of 8 words,\nthen their message", fontsize=7.5, color=fs.INK2, va="center", linespacing=1.2)
    axz.set_xlim(lo, hi)
    axz.set_ylim(1.6, -0.6)
    axz.set_yticks([0, 1])
    axz.set_yticklabels(["its first witness record", "the checker's answer"], fontsize=7.5, color=fs.INK2)
    ticks = list(range((lo // 100 + 1) * 100, hi, 100))
    axz.set_xticks(ticks)
    axz.set_xticklabels([f"{t:,}" for t in ticks], fontsize=7.5)
    fig.text((left + wid / 2) / w, 1.68 / h, "cycle after the first word of the base packet", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    ax.axvspan(lo, hi, color="#f1f0ea", zorder=0)
    fig.text(0.3 / w, 1.55 / h, "the shaded part", fontsize=7.5, color=fs.INK, fontweight=fs.W_STRONG, va="center")
    fig.text((left + wid / 2) / w, 0.55 / h, "the same axis, enlarged", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    fs.save(fig, out / f"{name}{ext}")
    return ["path_frame_events.csv"]


# ---------------------------------------------------------------------------------------------- cycle budget
def budget(out: pathlib.Path, name: str = "path_budget", ext: str = ".png") -> list[str]:
    """(a) Where the cycles of a frame go under two loads, against the frame interval of the paper; (b) what one
    requested destination costs, by the planes it discloses."""
    test, load = _path("test"), _path("load")["load"]
    paper = load["paper"]
    H = 5.35
    fig = plt.figure(figsize=(W7, H))
    ov = _head(fig, H, "Where the cycles go, and what a requested destination costs",
               "the paper's design starts a frame every 31.0k cycles: at the paper's load this RTL keeps that pace")
    w, h = fig.get_size_inches()
    fs.title(fig, 0.3, 4.52, "(a)  Cycles per stage of a frame (medians)", size=9)
    left, wid = 2.05, W7 - 2.05 - 0.3
    ax = fs.axes_in(fig, left, 3.17, wid, 0.98)
    fs.style(ax, grid="x")
    parts = [("frame packet", ORANGE_P), ("trunk", ORANGE_L), ("payload rows", ORANGE_P), ("evidence", ORANGE_D), ("certification", fs.ORANGE),
             ("after the end record", fs.BLUE)]
    d_test = test["smoke"]["requested_destinations"] / test["smoke"]["stages"]["trunk"]["n"]
    rows = [(load["stages"], f"the paper's load\n{load['requested_per_frame']:.1f} destinations, {load['closed_at']['q6']:.1f} % at q6"),
            (test["smoke"]["stages"], f"the test contract\n{d_test:.1f} destinations, few at q6")]
    for i, (st, _) in enumerate(rows):
        x = 0.0
        for key, col in parts:
            v = st[key]["median"]
            ax.barh(i, v, left=x, height=0.56, color=col, edgecolor=fs.SURFACE, linewidth=fs.pt(1.2), zorder=3)
            if v > 2500:
                ax.text(x + v / 2, i, f"{'trunk' if key == 'trunk' else 'certification'} {v:,.0f}", fontsize=7.5, color=fs.INK, ha="center", va="center", zorder=5)
            x += v
        ax.text(x + 350, i, f"{x:,.0f}", fontsize=7.5, color=fs.INK, va="center", fontweight=fs.W_STRONG)
    ax.axvline(paper["interval"], color=fs.INK, lw=fs.pt(1.4), ls=(0, (5, 3)), zorder=4)
    ax.text(paper["interval"] - 250, -0.62, f"frame interval the paper reports: {paper['interval']:,}", fontsize=7.5, color=fs.INK, ha="right", va="center")
    ax.set_xlim(0, 37500)
    ax.set_ylim(1.45, -0.85)
    ax.set_yticks([0, 1])
    ax.set_yticklabels([t for _, t in rows], fontsize=7.5, color=fs.INK2, linespacing=1.25)
    _k(ax, range(0, 35001, 5000))
    yk, x = 2.72, 0.3
    for lab, col, dx in (("frame packet, payload rows", ORANGE_P, 1.78), ("trunk", ORANGE_L, 0.67), ("evidence", ORANGE_D, 0.86),
                         ("certification", fs.ORANGE, 1.05), ("checker, after the end record", fs.BLUE, 1.9)):
        ov.add_patch(plt.Rectangle((x, yk - 0.05), 0.16, 0.1, fc=col, ec="none"))
        ov.text(x + 0.22, yk, lab, fontsize=7.5, color=fs.INK2, va="center")
        x += dx
    # (b)
    fs.title(fig, 0.3, 2.33, "(b)  Cycles per requested destination", size=9)
    rec = _csv("path_records.csv")
    wq, wc, cyc = (np.array([int(r[k]) for r in rec]) for k in ("query_planes", "candidate_transactions", "cycles"))
    A = np.stack([np.ones(len(cyc)), wq, wc], 1)
    coef, *_ = np.linalg.lstsq(A, cyc, rcond=None)
    fit = A @ coef
    axb = fs.axes_in(fig, 0.78, 0.86, 3.1, 1.27)
    fs.style(axb, grid="both", spines=("bottom", "left"))
    axb.scatter(wq + wc, cyc, s=fs.pt(5.5) ** 2, c=fs.ORANGE, edgecolors=fs.SURFACE, linewidths=fs.pt(0.8), alpha=0.75, zorder=3)
    axb.set_xlabel("planes disclosed for it (query and candidates)", fontsize=7.5, color=fs.INK2, labelpad=3)
    axb.set_ylabel("cycles", fontsize=7.5, color=fs.INK2, labelpad=2)
    axb.set_xlim(-0.8, max(wq + wc) + 1.5)
    axb.set_ylim(0, 3200)
    axb.set_xticks([0, 5, 10, 15])
    axb.set_yticks([0, 1000, 2000, 3000])
    axb.set_yticklabels(["0", "1k", "2k", "3k"], fontsize=7.5)
    axb.tick_params(axis="x", labelsize=7.5)
    r2 = 1 - ((cyc - fit) ** 2).sum() / ((cyc - cyc.mean()) ** 2).sum()
    q6 = cyc[(wq + wc) == 0]
    say = [f"{len(cyc)} destinations of the smoke run",
           f"fit: {coef[0]:,.0f} + {coef[1]:,.0f} per query plane + {coef[2]:,.0f} per candidate\nplane that is fetched (R² = {r2:.2f})",
           f"closed with the q6 prefixes alone: {np.median(q6):,.0f} cycles" if len(q6) else "",
           f"back to back at the paper's load a frame leaves\nevery {load['back_to_back']['mean']:,.0f} cycles on average"]
    yy = 1.98
    for t in say:
        if t:
            ov.text(4.2, yy, t, fontsize=7.5, color=fs.INK2, va="top", linespacing=1.3)
            yy -= 0.17 + 0.145 * (t.count("\n") + 1)
    fs.save(fig, out / f"{name}{ext}")
    return ["path_records.csv"]


# ------------------------------------------------------------------------------------------------- deadline
def deadline(out: pathlib.Path, name: str = "path_deadline", ext: str = ".png") -> list[str]:
    """The guard band on the generated checker IP: from the cycle the timer expires to the last output word, for
    deadlines that fall into every phase of the service."""
    d = _path("test")["deadline"]
    rows = _csv("path_deadline.csv")
    phase, after, late = (np.array([int(r[k]) for r in rows]) for k in ("deadline_phase", "cycles_from_expired_to_left", "late"))
    H = 3.85
    fig = plt.figure(figsize=(W7, H))
    _head(fig, H, "A deadline in every phase of the service, and when the frame has left",
          f"one frame, {len(rows):,} times, its deadline moved by {d['step']} cycles each time; the generated checker IP")
    w, h = fig.get_size_inches()
    left, wid = 0.92, W7 - 0.92 - 0.3
    ax = fs.axes_in(fig, left, 1.0, wid, 2.2)
    fs.style(ax, grid="y")
    order = np.argsort(phase)
    x, y, isl = phase[order], after[order], late[order].astype(bool)
    ax.scatter(x[isl], y[isl], s=fs.pt(3.6) ** 2, c=fs.BLUE, linewidths=0, zorder=3)
    ax.scatter(x[~isl], y[~isl], s=fs.pt(5) ** 2, c=fs.ORANGE, linewidths=0, zorder=4)
    ax.axhline(d["guard"], color=fs.INK2, lw=fs.pt(1.4), ls=(0, (5, 3)), zorder=2)
    ax.text(60, d["guard"] - 40, f"guard band: the timer expires {d['guard']:,} cycles before T_max", fontsize=7.5, color=fs.INK, va="top")
    k = int(np.argmax(np.where(isl, y, -1)))
    ax.annotate(f"longest: {y[k]:,} cycles", (x[k], y[k]), xytext=(x[k] + (700 if x[k] < 9000 else -700), y[k] + 170), fontsize=7.5, color=fs.INK,
                ha="left" if x[k] < 9000 else "right", va="center", arrowprops=dict(arrowstyle="-", color=fs.BASE, lw=fs.pt(1), shrinkA=0, shrinkB=fs.pt(3)), zorder=6)
    ax.text(d["service_cycles"] - 20, 1480, "after the last look at the timer,\nthe one of the Commit", fontsize=7.5, color=fs.INK2, ha="right", va="center", linespacing=1.25)
    first = int(x[~isl].min())
    ax.plot([first + 90, first + 90], [1290, int(y[~isl].max()) + 90], color=fs.BASE, lw=fs.pt(1), zorder=2)
    ax.set_xlim(0, d["service_cycles"] + 150)
    ax.set_ylim(-260, 2250)
    ax.set_yticks([0, 500, 1000, 1500, 2000])
    ax.set_yticklabels(["0", "500", "1,000", "1,500", "2,000"], fontsize=7.5)
    _k(ax, range(0, 13000, 2000))
    fig.text((left - 0.62) / w, (1.0 + 1.02) / h, "cycles from expired\nto the last output word", fontsize=7.5, color=fs.INK2, ha="center", va="center", rotation=90, linespacing=1.25)
    fig.text((left + wid / 2) / w, 0.7 / h, "phase of the service in which the timer expires, cycles after the producer's first word", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    ov = fs.overlay(fig)
    ov.scatter([0.97], [0.47], s=fs.pt(6) ** 2, c=fs.BLUE, linewidths=0)
    ov.text(1.07, 0.47, "retires its base logits", fontsize=7.5, color=fs.INK2, va="center")
    ov.scatter([2.5], [0.47], s=fs.pt(6) ** 2, c=fs.ORANGE, linewidths=0)
    ov.text(2.6, 0.47, "commits its correction", fontsize=7.5, color=fs.INK2, va="center")
    fs.save(fig, out / f"{name}{ext}")
    return ["path_deadline.csv"]


# ----------------------------------------------------------------------------------------------------- area
def area(out: pathlib.Path, name: str = "path_area", ext: str = ".png") -> list[str]:
    """Cells of the complete path by block, as Yosys maps the Verilog, in shares of the device."""
    syn = json.loads((ROOT / "ledger" / "rtl_synth.json").read_text(encoding="utf-8"))
    blocks, dev, shell = syn["path"]["blocks"], syn["path"]["device"], syn["total"]
    H = 2.95
    fig = plt.figure(figsize=(W7, H))
    ov = _head(fig, H, "The complete relation path in cells of the ZU3EG",
               "both IPs as the open HLS flow generates them, and the shell; share of the device each resource takes",
               note="Yosys estimate for UltraScale+: no placement, no routing, no timing, and not a Vivado result. The paper's design comes from Vitis HLS\n"
                    "and Vivado and is smaller; what it reports after routing is a different measure.")
    left, wid = 1.0, W7 - 1.0 - 1.75
    ax = fs.axes_in(fig, left, 0.72, wid, 1.35)
    fs.style(ax, grid="x")
    res = [("lut", "LUTs"), ("ff", "flip-flops"), ("bram36", "block RAM"), ("dsp", "DSP blocks")]

    def count(b, k):
        return b.get(k, 0) + (b.get("bram18", 0) / 2 if k == "bram36" else 0)
    for i, (k, lab) in enumerate(res):
        x = 0.0
        for b, col in ((blocks["producer"], fs.ORANGE), (blocks["checker"], fs.BLUE), (shell, GREY_M)):
            v = 100 * count(b, k) / dev[k]
            ax.barh(i, v, left=x, height=0.58, color=col, edgecolor=fs.SURFACE, linewidth=fs.pt(1.2), zorder=3)
            x += v
        n = sum(count(b, k) for b in (blocks["producer"], blocks["checker"], shell))
        ax.text(x + 0.8, i, f"{x:.0f} %   {n:,.0f} of {dev[k]:,}", fontsize=7.5, color=fs.INK, va="center", path_effects=fs.HALO, zorder=6)
    ax.set_xlim(0, 62)
    ax.set_ylim(3.5, -0.5)
    ax.set_yticks(range(4))
    ax.set_yticklabels([lab for _, lab in res], fontsize=7.5, color=fs.INK2)
    ax.set_xticks(range(0, 61, 20))
    ax.set_xticklabels([f"{t} %" for t in range(0, 61, 20)], fontsize=7.5)
    x, yk = W7 - 1.62, 1.9
    for lab, col in (("producer IP", fs.ORANGE), ("checker IP", fs.BLUE), ("shell", GREY_M)):
        ov.add_patch(plt.Rectangle((x, yk - 0.05), 0.16, 0.1, fc=col, ec="none"))
        ov.text(x + 0.22, yk, lab, fontsize=7.5, color=fs.INK2, va="center")
        yk -= 0.2
    fs.save(fig, out / f"{name}{ext}")
    return []


FIGURES = {"path_frame": frame, "path_budget": budget, "path_deadline": deadline, "path_area": area}
