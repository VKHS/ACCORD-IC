"""Figures of the accelerator as RTL (hw/path, hw/synth): cycles and cells of the Verilog in this repository, not of a model.

Drawn by scripts/make_figures.py --docs from ledger/rtl_path.json, ledger/rtl_synth.json, models/digits and
docs/figures/data/{system,path}_*.csv, which hw/path/run.py --write and hw/synth/run.py --all --write record. The IPs are what
the open HLS flow generates (hls/bambu), the base engine is hw/rtl/accord_sbe_*.v. The cycles are no measurement on a device, the
cells no Vivado result. What the paper reports, measured on the board or after routing, is drawn beside them and labelled as such.
Colours: grey for the base path, orange for the producer IP, blue for the checker IP.
"""
from __future__ import annotations

import csv
import json
import pathlib
import sys

import numpy as np

import figstyle as fs

plt = fs.plt
ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "docs" / "figures" / "data"
W7 = 7.2
GREY_L, GREY_M, GREY_D = "#d9d8d1", "#b4b2a8", "#77756d"
ORANGE_L, ORANGE_D, ORANGE_P = "#f4a783", "#b8481c", "#f9d6c3"
BLUE_L, BLUE_D = "#86b6ef", "#184f95"
NOTE = ("Hand-written base engine and shell, IPs from the open HLS flow, simulated cycle by cycle with Verilator (hw/path).\n"
        "Cycles of this RTL: no measurement on a device and no timing report.")


def _book(name: str = "rtl_path") -> dict:
    return json.loads((ROOT / "ledger" / f"{name}.json").read_text(encoding="utf-8"))


def _path(contract: str = "test") -> dict:
    return _book()["contracts"][contract]


def _csv(name: str) -> list[dict]:
    with open(DATA / name, newline="") as f:
        return list(csv.DictReader(f))


def _digits():
    sys.path.insert(0, str(ROOT))
    from accord.demo import Digits
    return Digits()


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


def _swatches(ov, x, y, entries):
    for lab, col, dx in entries:
        ov.add_patch(plt.Rectangle((x, y - 0.05), 0.16, 0.1, fc=col, ec="none"))
        ov.text(x + 0.22, y, lab, fontsize=7.5, color=fs.INK2, va="center")
        x += dx


def _thumb(fig, image, left, bottom, side):
    ax = fs.axes_in(fig, left, bottom, side, side)
    ax.imshow(image, interpolation="nearest")
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_visible(True)
        s.set_color(fs.BASE)
        s.set_linewidth(fs.pt(1))
    return ax


# ------------------------------------------------------------------------------------------- one image, whole way
def system_frame(out: pathlib.Path, name: str = "system_frame", ext: str = ".png") -> list[str]:
    """One digit through the complete accelerator: what works in which cycle, and the part after the base logits at a scale at which
    the records show."""
    of = {}
    for r in _csv("system_frame_events.csv"):
        of.setdefault(r["stage"], []).append((int(r["first_cycle"]), int(r["last_cycle"])))
    end, ready = of["output packet"][0][1], of["base packet"][0][1]
    n_rec, n_row, H = len(of["record"]) - 1, len(of["row read"]), 5.75
    net = _digits()
    k = net.asking(1)[0]
    fig = plt.figure(figsize=(W7, H))
    _head(fig, H, "One image through the accelerator, cycle by cycle",
          f"test image {k}: {n_rec} requested destinations, {n_row} granted payload rows; {end:,} cycles from the first word of the image to the last word out")
    w, h = fig.get_size_inches()
    left, wid = 1.95, W7 - 1.95 - 0.3
    lanes = [("image", "B", "image comes in"), ("engine", "B", "base engine"), ("lattice", "B", "lattice leaves it"), ("trunk", "P", "integer trunk"),
             ("certification", "P", "certification (CA-ARCS)"), ("record", "P", "claims go out"), ("record checked", "C", "the checker takes them up"),
             ("row read", "C", "granted rows read"), ("output packet", "C", "result goes out")]
    of["engine"] = [(0, ready)]
    colour = {"B": GREY_M, "P": fs.ORANGE, "C": fs.BLUE}
    y = {key: i + {"B": 0, "P": 0.45, "C": 0.9}[who] for i, (key, who, _) in enumerate(lanes)}

    def draw(ax, lo, hi, least):
        fs.style(ax, grid="x")
        for key, who, _ in lanes:
            for a, b in of[key]:
                if b < lo or a > hi:
                    continue
                if b - a < least:
                    ax.plot([a, a], [y[key] - 0.32, y[key] + 0.32], color=colour[who], lw=fs.pt(2), solid_capstyle="butt", zorder=4)
                else:
                    ax.barh(y[key], min(b, hi) - max(a, lo), left=max(a, lo), height=0.62, color=colour[who], linewidth=0, zorder=3)
        ax.set_xlim(lo, hi)
        ax.set_ylim(len(lanes) + 0.45, -0.7)
        ax.set_yticks([y[key] for key, _, _ in lanes])
        ax.set_yticklabels([t for _, _, t in lanes], fontsize=7.5, color=fs.INK2)
    ax = fs.axes_in(fig, left, 2.95, wid, 2.05)
    draw(ax, 0, 37500, 230)
    _k(ax, range(0, 35001, 5000))
    ax.axvline(ready, color=fs.INK, lw=fs.pt(1.2), ls=(0, (4, 3)), zorder=5)
    ax.text(ready - 350, y["record"] + 0.1, f"base logits ready: {ready:,}", fontsize=7.5, color=fs.INK, ha="right", va="center")
    ax.text(ready / 2, y["engine"], "seven convolutions at once", fontsize=7.5, color=fs.INK, ha="center", va="center", zorder=6)
    ax.text((of["trunk"][0][0] + of["trunk"][0][1]) / 2, y["trunk"], "works along with the engine", fontsize=7.5, color=fs.INK, ha="center", va="center", zorder=6)
    lo, hi = ready - 250, end + 120
    ax.axvspan(lo, hi, color="#f1f0ea", zorder=0)
    _thumb(fig, net.images[k], left + 0.14, 3.04, 0.86)
    fig.text((left + 1.09) / w, 3.47 / h, f"a {net.labels[k]}; the engine\nis not sure of it", fontsize=7.5, color=fs.INK2, va="center", linespacing=1.3,
             bbox=dict(fc=fs.SURFACE, ec="none", pad=1.5), zorder=30)
    bx = fs.axes_in(fig, left, 0.86, wid, 1.45)
    keep = [q for q in lanes if q[0] not in ("image", "engine", "lattice")]
    draw(bx, lo, hi, 26)
    bx.set_ylim(y["output packet"] + 0.55, y["trunk"] - 0.55)
    bx.set_yticks([y[key] for key, _, _ in keep])
    bx.set_yticklabels([t for _, _, t in keep], fontsize=7.5, color=fs.INK2)
    ticks = list(range((lo // 1000 + 1) * 1000, hi, 1000))
    bx.set_xticks(ticks)
    bx.set_xticklabels([f"{t:,}" for t in ticks], fontsize=7.5)
    bx.axvline(ready, color=fs.INK, lw=fs.pt(1.2), ls=(0, (4, 3)), zorder=5)
    fig.text((left + wid / 2) / w, 0.58 / h, "cycle after the first word of the image", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    fig.text(left / w, 2.44 / h, "the shaded part, enlarged", fontsize=7.5, color=fs.INK, fontweight=fs.W_STRONG, va="center")
    fs.save(fig, out / f"{name}{ext}")
    return ["system_frame_events.csv"]


# --------------------------------------------------------------------------------------------------- back to back
def system_stream(out: pathlib.Path, name: str = "system_stream", ext: str = ".png") -> list[str]:
    """Images back to back: each one's time in the accelerator, two of them in it at once."""
    s, H = _book()["complete_accelerator"]["stream"], 4.2
    rows = {}
    for r in _csv("system_stream_events.csv"):
        rows.setdefault(int(r["frame"]), {}).setdefault(r["stage"], []).append((int(r["first_cycle"]), int(r["last_cycle"])))
    n = 10
    fig = plt.figure(figsize=(W7, H))
    ov = _head(fig, H, "Images back to back: the next one enters while the last one is still being worked on",
               f"the first {n} of {s['frames']} digits of one call; a result leaves every {s['mean_interval']:,.0f} cycles on average, an exit {s['in_system']['min']:,} cycles after its image began")
    w, h = fig.get_size_inches()
    left, wid = 0.72, W7 - 0.72 - 0.3
    ax = fs.axes_in(fig, left, 0.95, wid, 2.45)
    fs.style(ax, grid="x")
    zero = rows[0]["image"][0][0]
    for f in range(n):
        r = rows[f]
        a, ready, end = r["image"][0][0] - zero, r["base packet"][0][1] - zero, r["output packet"][0][1] - zero
        ax.barh(f, r["image"][0][1] - zero - a, left=a, height=0.62, color=GREY_M, linewidth=0, zorder=3)
        ax.barh(f, ready - (r["image"][0][1] - zero), left=r["image"][0][1] - zero, height=0.62, color=GREY_L, linewidth=0, zorder=3)
        if "certification" in r:
            ax.barh(f, end - ready, left=ready, height=0.62, color=fs.ORANGE, linewidth=0, zorder=4)
        ax.plot([end, end], [f - 0.36, f + 0.36], color=BLUE_D, lw=fs.pt(2.4), solid_capstyle="butt", zorder=5)
    ax.set_xlim(0, max(r["output packet"][0][1] for f, r in rows.items() if f < n) - zero + 3000)
    ax.set_ylim(n - 0.4, -0.6)
    ax.set_yticks(range(n))
    ax.set_yticklabels([str(f + 1) for f in range(n)], fontsize=7.5, color=fs.INK2)
    _k(ax, range(0, 220001, 20000))
    fig.text((left + wid / 2) / w, 0.66 / h, "cycle", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    fig.text(0.38 / w, (0.95 + 1.22) / h, "image", fontsize=7.5, color=fs.INK2, ha="center", va="center", rotation=90)
    _swatches(ov, 0.72, 0.45, [("the image comes in, and the engine works on it", GREY_M, 2.75), ("the engine finishes it", GREY_L, 1.45), ("relation work", fs.ORANGE, 1.0), ("result", BLUE_D, 0.6)])
    fs.save(fig, out / f"{name}{ext}")
    return ["system_stream_events.csv"]


# ------------------------------------------------------------------------------------------------ beside the paper
def cycles_and_paper(out: pathlib.Path, name: str = "cycles_and_paper", ext: str = ".png") -> list[str]:
    """Simulated cycles of this RTL beside the cycles the paper reports from the board: base logits, results, frame interval."""
    B, U = _book(), _book("ultra96_overlay")["scenarios"]
    im, st, full = B["complete_accelerator"]["images"], B["complete_accelerator"]["stream"], B["contracts"]["load"]["full_size"]
    cfg = _book("paper_reported")["config"]
    lat, ii = cfg["latency_budget_kcycles"]["optimized"], cfg["ii_cycles"]["optimized"]
    H = 4.2
    fig = plt.figure(figsize=(W7, H))
    ov = _head(fig, H, "Cycles of this RTL beside those the paper reports",
               "the paper: optimized build, CIFAR-100, measured on Ultra96-V2 boards. RTL: simulated, 100 classes with random tables, or the digits",
               note="Two different designs of the same architecture, built with different HLS tools, and two kinds of numbers: board measurements on\n"
                    "the one side, cycles of simulated RTL on the other. A clock of 200 MHz has not been confirmed for this RTL by place and route.")
    w, h = fig.get_size_inches()
    left, wid = 2.62, W7 - 2.62 - 0.35
    tall = 2.45
    ax = fs.axes_in(fig, left, 0.98, wid, tall)
    fs.style(ax, grid="x")
    rows = []
    sys_ = full["one_at_a_time"]["in_system"]
    rows.append(("base logits ready", "paper", (lat["base_ready"] * 1000,) * 2, None, None))
    rows.append(("", "RTL, 100 classes", (full["one_at_a_time"]["base_logits_ready"],) * 2, None, None))
    rows.append(("", "RTL, digits", (im["base_logits_ready"]["median"],) * 2, None, None))
    rows.append(("result, relation work included", "paper", (lat["p99"] * 1000, lat["p999"] * 1000), None, "p99 to p99.9 of all frames"))
    rows.append(("", "RTL, 100 classes", (sys_["min"], sys_["max"]), sys_["median"], "images that do not exit"))
    rows.append(("", "RTL, digits", (im["relation_frames"]["min"], im["relation_frames"]["max"]), im["relation_frames"]["median"], "digits that ask for relations"))
    rows.append(("frame interval", "paper", (ii, ii), None, None))
    rows.append(("", "RTL, 100 classes", (full["back_to_back"]["mean_interval"],) * 2, None, None))
    rows.append(("", "RTL, digits", (st["mean_interval"], U["burst"]["cycles_per_frame"]), None, "accelerator; overlay with its DMA"))
    y = 0.0
    ys = []
    for k, (head, who, (a, b), mid, what) in enumerate(rows):
        if head and k:
            y += 0.55
        ys.append(y)
        col = fs.INK if who == "paper" else fs.BLUE
        if b - a > 60:
            ax.plot([a, b], [y, y], color=col, lw=fs.pt(8), solid_capstyle="butt", alpha=0.35 if mid else 0.6, zorder=3)
        else:
            fs.dot(ax, a, y, col, size=9)
        if mid:
            fs.dot(ax, mid, y, col, marker="D", size=8, z=6)
        text = f"{a:,.0f}" + (f" to {b:,.0f}" if b - a > 60 else "")
        ax.text(max(a, b) + 900, y, text + (f"   {what}" if what else ""), fontsize=7.5, color=fs.INK2, va="center")
        y += 1.0
    ax.set_ylim(y - 0.4, -0.6)
    ax.set_xlim(15000, 62000)
    _k(ax, range(20000, 60001, 10000))
    ax.set_yticks(ys)
    ax.set_yticklabels([r[1] for r in rows], fontsize=7.5, color=fs.INK2)
    for yy, r in zip(ys, rows):
        if r[0]:
            fig.text(0.3 / w, (0.98 + tall * (y - 0.4 - yy) / (y + 0.2)) / h, r[0].replace(", ", ",\n"), fontsize=7.5, color=fs.INK, fontweight=fs.W_STRONG, va="center", linespacing=1.2)
    fig.text((left + wid / 2) / w, 0.70 / h, "cycles, counted from the first word of the image; the deadline lies at 80k", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    ov.scatter([0.36], [0.70], s=fs.pt(7) ** 2, marker="D", c=fs.BLUE, linewidths=0)
    ov.text(0.46, 0.70, "median", fontsize=7.5, color=fs.INK2, va="center")
    fs.save(fig, out / f"{name}{ext}")
    return []


# --------------------------------------------------------------------------------------------- the path on its own
def frame(out: pathlib.Path, name: str = "path_frame", ext: str = ".png") -> list[str]:
    """One frame of the smoke run on the test contract, which asks for much: what each stage of the generated RTL does in which
    cycle, and one destination of it at a scale at which the words show."""
    of = {}
    for r in _csv("path_frame_events.csv"):
        of.setdefault(r["stage"], []).append((int(r["first_cycle"]), int(r["last_cycle"])))
    end, H = of["output packet"][0][1], 5.0
    n_rec = len(of["record"]) - 1                                               # without the end record
    fig = plt.figure(figsize=(W7, H))
    _head(fig, H, "One frame of the relation path on its own, the PS in the place of the base engine",
          f"the test contract asks for much: {n_rec} requested destinations, {len(of['row read'])} granted payload rows; {end:,} cycles from the first word to the last")
    w, h = fig.get_size_inches()
    left, wid = 2.42, W7 - 2.42 - 0.3
    lanes = [("lattice", "P", "frame packet"), ("trunk", "P", "integer trunk"), ("payload rows", "P", "payload rows to port A"),
             ("certification", "P", "certification (CA-ARCS)"), ("record", "P", "witness records"), ("base packet", "C", "base packet"),
             ("evidence taken", "C", "evidence taken as it comes"), ("record checked", "C", "records taken up"), ("row read", "C", "granted rows from port B"),
             ("output packet", "C", "Commit, output packet")]
    y = {k: i + (0.75 if who == "C" else 0) for i, (k, who, _) in enumerate(lanes)}
    bottom, tall = 2.0, 2.3
    ax = fs.axes_in(fig, left, bottom, wid, tall)
    fs.style(ax, grid="x")

    def bar(axis, key, a, b, col, least=110):
        if b - a < least:
            axis.plot([a, a], [y[key] - 0.33, y[key] + 0.33], color=col, lw=fs.pt(2), solid_capstyle="butt", zorder=4)
        else:
            axis.barh(y[key], b - a, left=a, height=0.62, color=col, edgecolor=fs.SURFACE, linewidth=fs.pt(1), zorder=3)
    for k in ("lattice", "trunk", "payload rows"):
        bar(ax, k, *of[k][0], fs.ORANGE)
    cuts = [of["certification"][0][0]] + [b for _, b in of["record"][:-1]]      # one piece per requested destination
    for i, (a, b) in enumerate(zip(cuts, cuts[1:])):
        ax.barh(y["certification"], b - a, left=a, height=0.62, color=fs.ORANGE if i % 2 == 0 else ORANGE_L, linewidth=0, zorder=3)
    for a, b in of["record"]:
        bar(ax, "record", a, b, fs.ORANGE)
    for k in ("base packet", "evidence taken"):
        bar(ax, k, *of[k][0], fs.BLUE)
    for a, b in of["record checked"]:
        bar(ax, "record checked", a, b, fs.BLUE)
    for a, b in of["row read"]:
        bar(ax, "row read", a, b, fs.BLUE)
    settle = of["record checked"][-1][1]
    ax.barh(y["output packet"], end - settle, left=settle, height=0.62, color=BLUE_D, zorder=3)
    ax.set_ylim(len(lanes) + 0.25, -0.9)
    ax.set_xlim(0, end * 1.02)
    ax.set_yticks([y[k] for k, _, _ in lanes])
    ax.set_yticklabels([t for _, _, t in lanes], fontsize=7.5, color=fs.INK2)
    _k(ax, range(0, end, 2000))
    span = len(lanes) + 0.25 + 0.9
    for at, txt in ((y["lattice"], "producer IP"), (y["base packet"], "checker IP")):
        fig.text(0.3 / w, (bottom + tall * (len(lanes) + 0.25 - at) / span) / h, txt, fontsize=7.5, color=fs.INK, fontweight=fs.W_STRONG, va="center")
    a, b = of["trunk"][0]
    ax.text((a + b) / 2, y["trunk"], f"{b - a + 1:,} cycles", fontsize=7.5, color=fs.INK, ha="center", va="center", zorder=5)
    # the zoom: the first record, its checks and the rows it was granted
    r0, r1 = of["record"][0]
    rows = [r for r in of["row read"] if r1 < r[0] < r1 + 900][:2]
    c1 = rows[0][0]
    lo, hi = r0 - 20, rows[-1][1] + 130
    axz = fs.axes_in(fig, left, 0.93, wid, 0.52)
    fs.style(axz, grid="x")
    axz.barh(0, r1 - r0 + 1, left=r0, height=0.62, color=fs.ORANGE, zorder=3)
    axz.barh(1, c1 - r1 - 1, left=r1 + 1, height=0.62, color=fs.BLUE, zorder=3)
    for a, b in rows:
        axz.barh(1, b - a + 1, left=a, height=0.62, color=BLUE_D, zorder=4)
    axz.text(r1 + 5, 0, "8 words", fontsize=7.5, color=fs.INK2, va="center")
    axz.text((r1 + c1) / 2, 1, f"checks, grant: {c1 - r1 - 1} cycles", fontsize=7.5, color="white", ha="center", va="center", zorder=5)
    axz.text(rows[-1][1] + 6, 1, f"{len(rows)} rows of 8 words,\nthen their message", fontsize=7.5, color=fs.INK2, va="center", linespacing=1.2)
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


def budget(out: pathlib.Path, name: str = "path_budget", ext: str = ".png") -> list[str]:
    """(a) What the relation path adds after the base logits, for the paper's load and for the digits; (b) what one requested
    destination costs, by the planes it discloses."""
    B = _book()
    im, load = B["complete_accelerator"]["images"], _path("load")["load"]
    H = 4.6
    fig = plt.figure(figsize=(W7, H))
    ov = _head(fig, H, "What the relation path adds, and what a requested destination costs",
               "the integer trunk works while the base engine still computes; only its end is left when the base logits are there")
    fs.title(fig, 0.3, 3.77, "(a)  Cycles after the base logits, by stage (means over frames that do not exit)", size=9)
    left, wid = 2.35, W7 - 2.35 - 0.3
    ax = fs.axes_in(fig, left, 2.6, wid, 0.95)
    fs.style(ax, grid="x")
    per = lambda n, d: n / d                                                                  # noqa: E731
    rows = [(load["stages"], f"the paper's load, 100 classes\n{load['requested_per_frame']:.1f} destinations, {load['closed_at']['q6']:.1f} % at q6"),
            (im["stages"], f"digits that ask for relations\n{per(im['requested_destinations'], im['outcomes']['commit']):.1f} destinations, {100 * im['stop_depth'][0] / im['requested_destinations']:.0f} % at q6")]
    for i, (st, _) in enumerate(rows):
        x = 0.0
        for key, col, ink in (("trunk", ORANGE_L, None), ("certification", fs.ORANGE, fs.INK), ("after the end record", fs.BLUE, "white")):
            v = st[key]["mean"]
            ax.barh(i, v, left=x, height=0.56, color=col, edgecolor=fs.SURFACE, linewidth=fs.pt(1.2), zorder=3)
            if ink:
                ax.text(x + v / 2, i, f"{v:,.0f}", fontsize=7.5, color=ink, ha="center", va="center", zorder=5)
            x += v
        ax.text(x + 60, i, f"{x:,.0f}", fontsize=7.5, color=fs.INK, va="center", fontweight=fs.W_STRONG)
    ax.set_xlim(0, 6200)
    ax.set_ylim(1.55, -0.5)
    ax.set_yticks([0, 1])
    ax.set_yticklabels([t for _, t in rows], fontsize=7.5, color=fs.INK2, linespacing=1.25)
    _k(ax, range(0, 6001, 1000))
    _swatches(ov, 0.3, 2.24, [("the trunk ends", ORANGE_L, 1.1), ("certification, claim by claim; the checker takes each as it comes", fs.ORANGE, 3.62), ("after the last claim", fs.BLUE, 1.5)])
    fs.title(fig, 0.3, 1.93, "(b)  Cycles per requested destination, test contract", size=9)
    rec = _csv("path_records.csv")
    wq, wc, cyc = (np.array([int(r[k]) for r in rec]) for k in ("query_planes", "candidate_transactions", "cycles"))
    A = np.stack([np.ones(len(cyc)), wq, wc], 1)
    coef, *_ = np.linalg.lstsq(A, cyc, rcond=None)
    fit = A @ coef
    axb = fs.axes_in(fig, 0.78, 0.72, 3.1, 1.05)
    fs.style(axb, grid="both", spines=("bottom", "left"))
    axb.scatter(wq + wc, cyc, s=fs.pt(5.5) ** 2, c=fs.ORANGE, edgecolors=fs.SURFACE, linewidths=fs.pt(0.8), alpha=0.75, zorder=3)
    axb.set_xlabel("planes disclosed for it (query and candidates)", fontsize=7.5, color=fs.INK2, labelpad=2)
    axb.set_ylabel("cycles", fontsize=7.5, color=fs.INK2, labelpad=2)
    axb.set_xlim(-0.8, max(wq + wc) + 1.5)
    axb.set_ylim(0, 1600)
    axb.set_xticks(range(0, int(max(wq + wc)) + 2, 5))
    axb.set_yticks([0, 500, 1000, 1500])
    axb.set_yticklabels(["0", "500", "1,000", "1,500"], fontsize=7.5)
    axb.tick_params(axis="x", labelsize=7.5)
    r2 = 1 - ((cyc - fit) ** 2).sum() / ((cyc - cyc.mean()) ** 2).sum()
    q6 = cyc[(wq + wc) == 0]
    say = [f"{len(cyc)} destinations of the smoke run",
           f"fit: {coef[0]:,.0f} + {coef[1]:,.0f} per query plane + {coef[2]:,.0f} per candidate\nplane that is fetched (R² = {r2:.2f})",
           f"closed with the q6 prefixes alone: {np.median(q6):,.0f} cycles" if len(q6) else "",
           f"back to back at the paper's load a frame leaves\nevery {load['back_to_back']['mean']:,.0f} cycles, its trunk included"]
    yy = 1.72
    for t in say:
        if t:
            ov.text(4.2, yy, t, fontsize=7.5, color=fs.INK2, va="top", linespacing=1.3)
            yy -= 0.1 + 0.135 * (t.count("\n") + 1)
    fs.save(fig, out / f"{name}{ext}")
    return ["path_records.csv"]


def deadline(out: pathlib.Path, name: str = "path_deadline", ext: str = ".png") -> list[str]:
    """The guard band on the generated checker IP: from the cycle the timer expires to the last output word, for
    deadlines that fall into every phase of the service."""
    d = _path("test")["deadline"]
    rows = _csv("path_deadline.csv")
    phase, after, late = (np.array([int(r[k]) for r in rows]) for k in ("deadline_phase", "cycles_from_expired_to_left", "late"))
    H = 3.75
    fig = plt.figure(figsize=(W7, H))
    ov = _head(fig, H, "A deadline in every phase of the service, and when the frame has left",
               f"one frame, {len(rows):,} times, its deadline moved by {d['step']} cycles each time; the generated checker IP")
    w, h = fig.get_size_inches()
    left, wid = 0.92, W7 - 0.92 - 0.3
    ax = fs.axes_in(fig, left, 1.0, wid, 2.1)
    fs.style(ax, grid="y")
    order = np.argsort(phase)
    x, y, isl = phase[order], after[order], late[order].astype(bool)
    ax.scatter(x[isl], y[isl], s=fs.pt(3.6) ** 2, c=fs.BLUE, linewidths=0, zorder=3)
    ax.scatter(x[~isl], y[~isl], s=fs.pt(5) ** 2, c=fs.ORANGE, linewidths=0, zorder=4)
    ax.axhline(d["guard"], color=fs.INK2, lw=fs.pt(1.4), ls=(0, (5, 3)), zorder=2)
    ax.text(30, d["guard"] - 45, f"guard band: the timer expires {d['guard']:,} cycles before T_max", fontsize=7.5, color=fs.INK, va="top")
    k = int(np.argmax(np.where(isl, y, -1)))
    side, between = 1 if x[k] < d["service_cycles"] * 0.7 else -1, 500 * (y[k] // 500) + 250          # the text stands between two grid lines
    ax.annotate(f"longest: {y[k]:,} cycles", (x[k], y[k]), xytext=(x[k] + side * 260, between if between > y[k] + 100 else between + 500), fontsize=7.5, color=fs.INK,
                ha="left" if side > 0 else "right", va="center", arrowprops=dict(arrowstyle="-", color=fs.BASE, lw=fs.pt(1), shrinkA=0, shrinkB=fs.pt(3)), zorder=6)
    first = int(x[~isl].min())
    ax.text(first - 60, 1330, "after the last look at the timer,\nthe one of the Commit", fontsize=7.5, color=fs.INK2, ha="right", va="center", linespacing=1.25)
    ax.plot([first, first], [1180, int(y[~isl].max()) + 90], color=fs.BASE, lw=fs.pt(1), zorder=2)
    ax.set_xlim(0, d["service_cycles"] + 80)
    ax.set_ylim(-160, 2250)
    ax.set_yticks([0, 500, 1000, 1500, 2000])
    ax.set_yticklabels(["0", "500", "1,000", "1,500", "2,000"], fontsize=7.5)
    _k(ax, range(0, int(d["service_cycles"]) + 1, 1000))
    fig.text((left - 0.62) / w, (1.0 + 1.0) / h, "cycles from expired\nto the last output word", fontsize=7.5, color=fs.INK2, ha="center", va="center", rotation=90, linespacing=1.25)
    fig.text((left + wid / 2) / w, 0.7 / h, "phase of the service in which the timer expires, cycles after the producer's first word", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    ov.scatter([0.97], [0.47], s=fs.pt(6) ** 2, c=fs.BLUE, linewidths=0)
    ov.text(1.07, 0.47, "retires its base logits", fontsize=7.5, color=fs.INK2, va="center")
    ov.scatter([2.5], [0.47], s=fs.pt(6) ** 2, c=fs.ORANGE, linewidths=0)
    ov.text(2.6, 0.47, "commits its correction", fontsize=7.5, color=fs.INK2, va="center")
    fs.save(fig, out / f"{name}{ext}")
    return ["path_deadline.csv"]


# ----------------------------------------------------------------------------------------------------- area
def area(out: pathlib.Path, name: str = "path_area", ext: str = ".png") -> list[str]:
    """Cells of the whole accelerator at the paper's sizes by trust layer, as Yosys maps the Verilog, beside the paper's Table 4."""
    sys.path.insert(0, str(ROOT / "hw" / "synth"))
    import run as synth
    syn, own = _book("rtl_synth"), _book("paper_reported")["table4_ownership"]["optimized"]
    ours, dev = synth.by_layer(syn, "load"), syn["pl"]["load"]["device"]
    count = lambda b, k: b[k] + (b["bram18"] / 2 if k == "bram36" else 0)                      # noqa: E731
    paper = {"base": own["base_sbe_tokenizer_fifo"], "speculative": own["speculative_trunk_qk_ca_arcs"],
             "gate": [a + b for a, b in zip(own["gate_checker_gct_replay"], own["gate_messages_shadow_commit"])]}
    H = 4.1
    fig = plt.figure(figsize=(W7, H))
    ov = _head(fig, H, "The accelerator in cells of the ZU3EG, by trust layer, beside the paper's",
               "the sizes of the paper's design: N = 16, D = 128, 100 classes. Upper bar: this repository, estimated. Lower bar: the paper, after routing",
               note="Yosys estimate for UltraScale+: no placement, no routing, no timing, and not a Vivado result. The IPs come from an open HLS tool, the\n"
                    "paper's from Vitis HLS; its base engine is built with FINN. Registers, DMA and probe, which Table 4 does not list, are drawn in light grey.")
    left, wid = 1.05, W7 - 1.05 - 0.3
    ax = fs.axes_in(fig, left, 0.98, wid, 2.3)
    fs.style(ax, grid="x")
    res = [("lut", "LUTs", 1000), ("ff", "flip-flops", 1000), ("dsp", "DSP blocks", 1), ("bram36", "block RAM", 1)]
    col = {"base": GREY_M, "speculative": fs.ORANGE, "gate": fs.BLUE, "around": GREY_L}
    for i, (k, lab, unit) in enumerate(res):
        for j, (who, parts) in enumerate((("RTL", {q: count(ours[q], k) for q in ("base", "speculative", "gate", "around")}),
                                          ("paper", {q: paper[q][i] * unit for q in ("base", "speculative", "gate")}))):
            x, yy = 0.0, i + (j - 0.5) * 0.36
            for q, n in parts.items():
                v = 100 * n / dev[k]
                ax.barh(yy, v, left=x, height=0.32, color=col[q], edgecolor=fs.SURFACE, linewidth=fs.pt(1.2), zorder=3, alpha=1.0 if who == "RTL" else 0.55)
                if v > 7:
                    ax.text(x + v / 2, yy, f"{n / 1000:.1f}k" if unit > 1 else f"{n:g}", fontsize=7, color="white" if q == "gate" and who == "RTL" else fs.INK, ha="center", va="center", zorder=5)
                x += v
            n = sum(parts.values())
            ax.text(x + 0.8, yy, f"{n / 1000:.1f}k" * (unit > 1) + f"{n:g}" * (unit == 1) + (f", {x:.0f} %" if who == "RTL" else f", {x:.0f} %, paper"),
                    fontsize=7.5, color=fs.INK if who == "RTL" else fs.INK2, va="center", path_effects=fs.HALO, zorder=6)
    ax.set_xlim(0, 100)
    ax.set_ylim(3.55, -0.55)
    ax.set_yticks(range(4))
    ax.set_yticklabels([f"{lab}\nof {dev[k]:,}" for k, lab, _ in res], fontsize=7.5, color=fs.INK2, linespacing=1.25)
    ax.set_xticks(range(0, 101, 20))
    ax.set_xticklabels([f"{t} %" for t in range(0, 101, 20)], fontsize=7.5)
    _swatches(ov, left, 0.58, [("base path", GREY_M, 0.95), ("speculative layer", fs.ORANGE, 1.3), ("trusted gate", fs.BLUE, 1.05), ("control, DMA, probe", GREY_L, 1.3)])
    fs.save(fig, out / f"{name}{ext}")
    return []


# --------------------------------------------------------------------------------------------------- other sizes
def points(out: pathlib.Path, name: str = "points", ext: str = ".png") -> list[str]:
    """The relation path at the two slices of the paper's breadth: cycles per stage and the interval of a stream, the load it was
    given beside the one the paper reports, and the cells."""
    book = _book("rtl_points")["points"]
    ii = _book("paper_reported")["config"]["ii_cycles"]["optimized"]
    H = 4.4
    fig = plt.figure(figsize=(W7, H))
    ov = _head(fig, H, "The relation path with other numbers of tokens N and lattice widths D",
               "two slices through the anchor, each point with the load the paper reports for it (CIFAR-100, Fig. 3 and Fig. 5 (d, e)); random tables",
               note="IPs from the open HLS flow, simulated cycle by cycle (hw/path/points.py); cells: Yosys estimate of both IPs and the shell, without a base\n"
                    "engine, in per cent of the ZU3EG. No measurement on a device, no timing report, and not the paper's builds.")
    left, wid, top = 1.18, 3.42, 3.48
    rows = [("16x64", 0.0), ("16x128", 1.0), ("16x256", 2.0), ("32x128", 3.45), ("64x128", 4.45), ("96x128", 5.45)]
    ax = fs.axes_in(fig, left, 0.98, wid, top - 0.98)
    fs.style(ax, grid="x")
    for k, y in rows:
        r, x = book[k], 0.0
        for stage, col, ink in (("trunk", ORANGE_L, fs.INK), ("certification", fs.ORANGE, fs.INK), ("after the end record", fs.BLUE, None)):
            v = r["stages"][stage]["mean"]
            ax.barh(y, v, left=x, height=0.58, color=col, edgecolor=fs.SURFACE, linewidth=fs.pt(1.2), zorder=3)
            if ink and v > 4500:
                ax.text(x + v / 2, y, f"{v / 1000:.1f}k", fontsize=7.5, color=ink, ha="center", va="center", zorder=5)
            x += v
        ax.text(x + 700, y, f"{x / 1000:.1f}k", fontsize=7.5, color=fs.INK, va="center", fontweight=fs.W_STRONG, path_effects=fs.HALO, zorder=6)
        ax.scatter([r["interval"]["with_the_papers_exits"]], [y + 0.42], marker="^", s=fs.pt(7) ** 2, color=fs.INK, linewidths=0, zorder=6)
    ax.axvline(ii, color=fs.INK2, lw=fs.pt(1.2), ls=(0, (5, 3)), zorder=2)
    ax.text(ii + 500, -0.62, "a frame every 31.0k:\nthe paper's anchor", fontsize=7, color=fs.INK2, va="center", linespacing=1.2)
    ax.set_xlim(0, 61000)
    ax.set_ylim(6.05, -1.0)
    ax.set_yticks([y for _, y in rows])
    ax.set_yticklabels([f"N = {k.split('x')[0]}, D = {k.split('x')[1]}" + ("\nthe anchor" if k == "16x128" else "\ntwo trunk units" if book[k]["trunk_units"] == 2 else "") for k, _ in rows],
                       fontsize=7.5, color=fs.INK2, linespacing=1.15)
    _k(ax, range(0, 60001, 10000))
    # the load and the cells, in columns beside the bars
    x0 = left + wid + 0.12
    cols = [(0.36, "sets per\nframe", lambda r: f"{r['load']['requested_per_frame']:.2f}"),
            (0.98, "closed at q6\n(paper), %", lambda r: f"{r['load']['closed_at_q6_pct']:.0f} ({r['paper']['closed_at_q6_pct']})"),
            (1.55, "LUT\n%", lambda r: f"{r['cells']['share_pct']['lut']:.0f}"), (1.88, "DSP\n%", lambda r: f"{r['cells']['share_pct']['dsp']:.0f}"),
            (2.21, "BRAM\n%", lambda r: f"{r['cells']['share_pct']['bram']:.0f}")]
    lo, hi = ax.get_ylim()
    for dx, head, of in cols:
        ov.text(x0 + dx, top + 0.02, head, fontsize=7, color=fs.INK2, ha="center", va="center", linespacing=1.2)
        for k, y in rows:
            ov.text(x0 + dx, 0.98 + (top - 0.98) * (y - lo) / (hi - lo), of(book[k]), fontsize=7.5, color=fs.INK, ha="center", va="center")
    _swatches(ov, 0.3, 0.58, [("trunk", ORANGE_L, 0.72), ("certification", fs.ORANGE, 1.08), ("gate, after the last claim", fs.BLUE, 1.78)])
    ov.scatter([3.98], [0.58], marker="^", s=fs.pt(7) ** 2, color=fs.INK, linewidths=0)
    ov.text(4.08, 0.58, "a frame leaves every ... cycles when 74 % of them exit", fontsize=7.5, color=fs.INK2, va="center")
    fs.save(fig, out / f"{name}{ext}")
    return []


# --------------------------------------------------------------------------------------------------- the digits
def digits(out: pathlib.Path, name: str = "digits", ext: str = ".png") -> list[str]:
    """The demonstration network on its test images: a few of them with what the accelerator does, and how its work divides,
    beside the rates the paper reports."""
    from accord import policy
    net = _digits()
    c, rep = net.contract, json.loads((net.where / "report.json").read_text(encoding="utf-8"))
    test, F = rep["test"], _book("paper_reported")["fig3_rates"]
    board = net.board()
    drv = board.driver()
    drv.start()
    ask, exits = net.asking(400), net.easy(400)
    good = [k for k in exits if int(np.argmax(net.logits[k])) == net.labels[k]]
    sure = [good[int(q)] for q in np.linspace(len(good) * 0.3, len(good) - 1, 6)]
    some = [ask[int(q)] for q in np.linspace(0, len(ask) - 1, 7)]
    assert test["decisions_changed"] == 0 and test["accuracy"] == test["accuracy_base"]       # what the note below says
    H = 4.95
    fig = plt.figure(figsize=(W7, H))
    ov = _head(fig, H, "The demonstration network: handwritten digits among pieces of other digits",
               f"trained and evaluated by this repository, to have real images for the hardware; {test['frames']} test images, "
               f"{100 * test['accuracy_base']:.1f} % right",
               note=f"On this small set the relations change no decision: {100 * test['accuracy_base']:.1f} % of the test images are right with them and without. The gain the paper reports,\n"
                    "6.4 points, is on CIFAR-100, and this network does not reproduce it. Rates of the paper: optimized build, measured on the board.")
    w, h = fig.get_size_inches()

    def strip(ks, y0, title, colour):
        fs.title(fig, 0.3, y0 + 0.93, title, size=8.5)
        res = drv.classify(net.images[ks])
        for i, (k, r) in enumerate(zip(ks, res)):
            x = 0.3 + i * 0.97
            ax = _thumb(fig, net.images[k], x, y0, 0.78)
            for s in ax.spines.values():
                s.set_color(colour)
                s.set_linewidth(fs.pt(2))
            R = policy.requests(c, net.logits[k])
            z = int(np.argmax(r["z"]))
            ov.text(x + 0.39, y0 - 0.09, f"says {z}" + ("" if z == net.labels[k] else f", is {net.labels[k]}"), fontsize=7.5, color=fs.INK, ha="center", va="center")
            ov.text(x + 0.39, y0 - 0.23, "exit" if r["exit"] else f"{int((R > 0).sum())} tokens ask", fontsize=7, color=fs.INK2, ha="center", va="center")
    strip(sure, 3.2, "(a)  The engine is sure: they leave with its answer", GREY_M)
    strip(some, 1.76, "(b)  It is not: the accelerator looks for relations", fs.ORANGE)
    # the rates
    x0, wid = 1.75, W7 - 1.75 - 0.35
    bx = fs.axes_in(fig, x0, 0.52, wid, 0.62)
    fs.style(bx, grid=None, spines=())
    stop, n = test["closed_at_depth"], test["requested_destinations"]
    mine = [100 * stop[0] / n, 100 * stop[1] / n, 100 * (stop[2] + stop[3]) / n, 100 * stop[4] / n]
    theirs = F["stop_depth_pct_of_requested"]["optimized"]
    ramp = [fs.ORANGE, ORANGE_L, ORANGE_P, ORANGE_D]
    for i, vals in enumerate((mine, theirs)):
        x = 0.0
        for v, colr in zip(vals, ramp):
            bx.barh(i, v, left=x, height=0.62, color=colr, edgecolor=fs.SURFACE, linewidth=fs.pt(1.2), alpha=1 if i == 0 else 0.6)
            if v > 4:
                bx.text(x + v / 2, i, f"{v:.0f}", fontsize=7.5, color=fs.INK if colr != ORANGE_D else "white", ha="center", va="center")
            x += v
    bx.set_xlim(0, 100)
    bx.set_ylim(1.5, -0.5)
    bx.set_xticks([])
    bx.set_yticks([0, 1])
    bx.set_yticklabels([f"digits, {n} destinations", "paper, CIFAR-100"], fontsize=7.5, color=fs.INK2)
    fs.title(fig, 0.3, 1.24, "(c)  Where a requested neighbour set closes, %", size=8.5)
    _swatches(ov, 3.55, 1.27, [("after 6 bits", fs.ORANGE, 0.85), ("7", ORANGE_L, 0.36), ("8–9", ORANGE_P, 0.48), ("all 10", ORANGE_D, 0.6)])
    ov.text(W7 - 0.3, 3.2 + 0.4, f"exit: {100 * test['outcomes']['exit'] / test['frames']:.0f} %\n(paper: {F['base_exit_pct_of_frames']['optimized'] if 'base_exit_pct_of_frames' in F else 74} %)", fontsize=8, color=fs.INK, ha="right", va="center", linespacing=1.4)
    fs.save(fig, out / f"{name}{ext}")
    return []


FIGURES = {"system_frame": system_frame, "system_stream": system_stream, "cycles_and_paper": cycles_and_paper, "path_frame": frame, "path_budget": budget,
           "path_deadline": deadline, "path_area": area, "points": points, "digits": digits}
