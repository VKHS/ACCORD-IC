"""Figures of the co-simulation (hw/sim): what the RTL of the shell did, cycle by cycle, in the recorded runs.

Drawn by scripts/make_figures.py --docs from ledger/rtl_cosim.json and docs/figures/data/cosim_*.csv, which
hw/sim/run.py --write records. Every cycle count in these figures follows the assumed timing of the two IP
models (hw/sim/bench.py, Timing); none is a measurement of hardware. Colours: orange for what the producer IP
does, blue for the checker IP, greys for the shell and the PS.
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
NOTE = ("Co-simulation (hw/sim): RTL of the shell under Icarus Verilog with timed models of the two IPs and the PS.\n"
        "Cycle counts follow the assumed timing of the IP models; they are not measurements of hardware.")


def _ledger() -> dict:
    return json.loads((ROOT / "ledger" / "rtl_cosim.json").read_text(encoding="utf-8"))["scenarios"]


def _events(key: str) -> list:
    with open(DATA / f"cosim_{key}_events.csv", newline="") as f:
        return [(r["activity"], int(r["frame"]), int(r["first_cycle"]), int(r["last_cycle"])) for r in csv.DictReader(f)]


def _trace(key: str) -> dict:
    with open(DATA / f"cosim_{key}_trace.csv", newline="") as f:
        rows = list(csv.reader(f))
    cols = np.array(rows[1:], dtype=np.int64).T
    return dict(zip(rows[0], cols))


def _head(fig, height: float, title: str, sub: str | None = None):
    ov = fs.overlay(fig)
    fs.title(fig, 0.3, height - 0.30, title, size=10.5)
    if sub:
        ov.text(0.3, height - 0.52, sub, fontsize=7.5, color=fs.INK2, va="center")
    ov.text(0.3, 0.19, NOTE, fontsize=7, color=fs.MUTED, va="center", linespacing=1.3)
    return ov


def _kcycles(ax, hi: float, step: float, label: bool = True) -> None:
    ticks = np.arange(0, hi + 1, step)
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{t / 1000:g}k" for t in ticks] if label else [], fontsize=7.5)


def _series(ax, x, y, hi_x: float, label: str, fig, left: float, bottom: float, color=None) -> None:
    fs.style(ax, grid="y")
    ax.fill_between(x, y, step="post", color=GREY_L, linewidth=0, zorder=2)
    ax.step(x, y, where="post", color=color or fs.INK2, lw=fs.pt(1.4), zorder=3)
    ax.set_xlim(0, hi_x)
    top = max(int(np.max(y)), 1)
    ax.set_ylim(0, top * 1.18)
    ax.set_yticks([0, top])
    ax.tick_params(axis="y", labelsize=7.5)
    w, h = fig.get_size_inches()
    fig.text((left - 0.3) / w, (bottom + 0.27) / h, label, fontsize=7.5, color=fs.INK2, ha="right", va="center", linespacing=1.25)


# ------------------------------------------------------------------------------------------------- frames
def frames(out: pathlib.Path, name: str = "cosim_frames", ext: str = ".png") -> list[str]:
    ev, tr, led = _events("smoke"), _trace("smoke"), _ledger()["smoke"]
    hi, H = 13000, 6.45
    fig = plt.figure(figsize=(W7, H))
    _head(fig, H, "The first frames of a burst through the shell, cycle by cycle",
          "who does what in which cycle, and what waits in the queues of the shell meanwhile")
    lanes = [("frame packet", "P", "frame packet from the PS"), ("trunk", "P", "trunk"), ("payload rows", "P", "payload rows to port A"),
             ("evidence", "P", "evidence to its queue"), ("witness records", "P", "witness records to their queue"),
             ("base packet", "C", "base packet from the Base FIFO"), ("evidence and records", "C", "waits for evidence and records, checks"),
             ("replay", "C", "replay: granted rows from port B"), ("commit", "C", "messages and Commit"),
             ("output packet", "C", "output packet to its queue")]
    left, bottom = 2.62, 3.0
    ax = fs.axes_in(fig, left, bottom, W7 - left - 0.3, 2.62)
    fs.style(ax, grid="x")
    ypos = {k: i + (0.7 if who == "C" else 0) for i, (k, who, _) in enumerate(lanes)}
    for what, frame, a, b in ev:
        if what not in ypos or a > hi:
            continue
        col = fs.ORANGE if dict((k, w) for k, w, _ in lanes)[what] == "P" else fs.BLUE
        y = ypos[what]
        if b - a < 90:                                  # too short for a bar at this scale: a tick
            ax.plot([a, a], [y - 0.34, y + 0.34], color=col, lw=fs.pt(2), solid_capstyle="butt", zorder=4)
        else:
            ax.barh(y, min(b, hi) - a, left=a, height=0.62, color=col, edgecolor=fs.SURFACE, linewidth=fs.pt(1), zorder=3)
    for what, frame, a, b in ev:                        # frame numbers over the two groups
        if what == "trunk" and (a + b) / 2 < hi:
            ax.text((a + b) / 2, -0.78, f"frame {frame}", fontsize=7.5, color=fs.INK2, ha="center", va="center")
        if what == "evidence and records" and b - a > 600 and (a + b) / 2 < hi:
            ax.text((a + b) / 2, 4.92, f"frame {frame}", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    ax.set_ylim(10.25, -1.25)
    ax.set_xlim(0, hi)
    ax.set_yticks([ypos[k] for k, _, _ in lanes])
    ax.set_yticklabels([lab for _, _, lab in lanes], fontsize=7.5, color=fs.INK2)
    _kcycles(ax, hi, 2000, label=False)
    w, h = fig.get_size_inches()
    for y, txt in ((-0.78, "producer IP (model)"), (4.92, "checker IP (model)")):
        fig.text(0.3 / w, (bottom + 2.62 * (10.25 - y) / 11.5) / h, txt, fontsize=7.5, color=fs.INK, fontweight=fs.W_STRONG, va="center")
    cap = led["capacity"]
    for k, (col, lab) in enumerate((("base", f"Base FIFO, words\n(holds {cap['base']})"), ("evidence", f"evidence queue, words\n(holds {cap['evidence']:,})"),
                                    ("witness", f"witness queue, words\n(holds {cap['witness']})"))):
        b0 = 2.22 - k * 0.66
        axq = fs.axes_in(fig, left, b0, W7 - left - 0.3, 0.5)
        _series(axq, tr["cycle"], tr[col], hi, lab, fig, left - 0.12, b0 - 0.02)
        _kcycles(axq, hi, 2000, label=(k == 2))
    fig.text((left + (W7 - left - 0.3) / 2) / w, 0.55 / h, "cycle of the 200 MHz clock", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    fig.text(0.3 / w, 2.49 / h, "shell (RTL)", fontsize=7.5, color=fs.INK, fontweight=fs.W_STRONG, va="center")
    fs.save(fig, out / f"{name}{ext}")
    return ["cosim_smoke_events.csv", "cosim_smoke_trace.csv"]


# ------------------------------------------------------------------------------------------- backpressure
def backpressure(out: pathlib.Path, name: str = "cosim_backpressure", ext: str = ".png") -> list[str]:
    tr, led = _trace("backpressure"), _ledger()["backpressure"]
    hi, H, rel = int(np.ceil(led["cycles"] / 5000) * 5000), 4.95, led["release_cycle"]
    fig = plt.figure(figsize=(W7, H))
    _head(fig, H, "The PS stops taking output packets: the frame window closes and the queues hold",
          f"twelve frames in one burst; the PS takes no output word before cycle {rel:,} (shaded) and every second one after")
    cap = led["capacity"]
    rows = [("ahead", "frames taken by the producer\nand not yet retired", fs.ORANGE), ("out", f"output queue, words\n(holds {cap['out']})", None),
            ("evidence", f"evidence queue, words\n(holds {cap['evidence']:,})", None), ("base", f"Base FIFO, words\n(holds {cap['base']})", None)]
    left, wid = 2.55, W7 - 2.55 - 0.3
    w, h = fig.get_size_inches()
    for k, (col, lab, colour) in enumerate(rows):
        b0 = 3.45 - k * 0.86
        ax = fs.axes_in(fig, left, b0, wid, 0.62)
        ax.axvspan(0, rel, color="#f1f0ea", zorder=0)
        _series(ax, tr["cycle"], tr[col], hi, lab, fig, left - 0.12, b0 + 0.04, color=colour)
        _kcycles(ax, hi, 10000, label=(k == len(rows) - 1))
        if col == "ahead":
            ax.axhline(4, color=fs.INK2, lw=fs.pt(1.2), ls=(0, (5, 3)), zorder=4)
            ax.set_ylim(0, 6.4)
            ax.set_yticks([0, 4])
            ax.text(hi * 0.01, 5.2, "the frame window closes at 4 frames (the non-reuse window)", fontsize=7.5, color=fs.INK2, ha="left", va="center")
        if col == "out":
            ax.text(rel * 0.985, cap["out"] * 0.42, "full: the checker waits with its output packet", fontsize=7.5, color=fs.INK2, ha="right", va="center")
    fig.text((left + wid / 2) / w, 0.55 / h, "cycle of the 200 MHz clock", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    fs.save(fig, out / f"{name}{ext}")
    return ["cosim_backpressure_trace.csv"]


# ----------------------------------------------------------------------------------------------- deadline
def deadline(out: pathlib.Path, name: str = "cosim_deadline", ext: str = ".png") -> list[str]:
    ev, tr, led = _events("deadline"), _trace("deadline"), _ledger()["deadline"]
    hi, H, limit = 120000, 4.75, led["deadline_cycles"]
    fig = plt.figure(figsize=(W7, H))
    _head(fig, H, "A frame whose producer is too slow retires its base logits at the deadline",
          "four frames, one per transfer; the trunk of frame 1 takes 90,000 cycles longer than it should")
    left, wid = 2.3, W7 - 2.3 - 0.3
    ax = fs.axes_in(fig, left, 2.2, wid, 1.72)
    fs.style(ax, grid="y")
    ax.plot(tr["cycle"], tr["age"], color=fs.BLUE, lw=fs.pt(2), zorder=3)
    ax.axhline(limit, color=fs.INK2, lw=fs.pt(1.2), ls=(0, (5, 3)), zorder=2)
    ax.text(hi * 0.01, limit + 9000, f"the timer expires at {limit:,} cycles: T_max = 80,000 less the guard band of 220", fontsize=7.5, color=fs.INK2, va="center")
    ax.set_xlim(0, hi)
    ax.set_ylim(0, 100000)
    ax.set_yticks([0, 20000, 40000, 60000, 80000])
    ax.set_yticklabels(["0", "20k", "40k", "60k", "80k"], fontsize=7.5)
    _kcycles(ax, hi, 20000, label=False)
    w, h = fig.get_size_inches()
    fig.text((left - 0.5) / w, (2.2 + 0.86) / h, "age of the oldest frame\nin the system, cycles\n(RTL timer)", fontsize=7.5, color=fs.INK2, ha="right", va="center", linespacing=1.25)
    done = {f: b for what, f, a, b in ev if what == "output packet"}
    for f, (age, how) in enumerate(zip(led["ages"], led["outcomes"])):
        commit = how == "commit"
        ax.scatter([done[f]], [age], s=fs.pt(8) ** 2, marker="s" if commit else "D", c=fs.BLUE if commit else fs.SURFACE,
                   edgecolors=fs.SURFACE if commit else fs.INK, linewidths=fs.pt(2 if commit else 1.6), zorder=6)
        if f == 3:                                      # labelled together with frame 2
            continue
        txt = {0: "frame 0: commit", 1: "frame 1: base logits, DeadlineOK false", 2: "frames 2 and 3: commit"}[f]
        tx, ty, ha = {0: (2500, 31000, "left"), 1: (62000, 68000, "right"), 2: (86500, 48000, "left")}[f]
        ax.annotate(txt, (done[f], age), xytext=(tx, ty), fontsize=7.5, color=fs.INK2, ha=ha, va="center", linespacing=1.25,
                    arrowprops=dict(arrowstyle="-", color=fs.BASE, lw=fs.pt(1), shrinkA=0, shrinkB=fs.pt(5)), zorder=7)
    lanes = [("trunk", fs.ORANGE, "producer: trunk"), ("sent", fs.ORANGE, "producer: evidence and\nwitness records sent"),
             ("served", fs.BLUE, "checker: frame in service")]
    axg = fs.axes_in(fig, left, 0.88, wid, 1.12)
    fs.style(axg, grid="x")
    span = {}
    for what, f, a, b in ev:
        if what in ("evidence", "witness records"):
            lo, hi2 = span.get(("sent", f), (a, b))
            span[("sent", f)] = (min(lo, a), max(hi2, b))
        if what == "trunk":
            span[("trunk", f)] = (a, b)
        if what in ("base packet", "output packet"):
            lo, hi2 = span.get(("served", f), (a, b))
            span[("served", f)] = (min(lo, a), max(hi2, b))
    for y, (key, col, _) in enumerate(lanes):
        for (k, f), (a, b) in span.items():
            if k != key:
                continue
            axg.barh(y, max(b - a, 500), left=a, height=0.6, color=col, edgecolor=fs.SURFACE, linewidth=fs.pt(1), zorder=3)
            if key != "sent":
                axg.text((a + b) / 2, y - 0.5, str(f), fontsize=7.5, color=fs.INK2, ha="center", va="center")
    axg.set_ylim(2.55, -0.85)
    axg.set_xlim(0, hi)
    axg.set_yticks(range(len(lanes)))
    axg.set_yticklabels([lab for _, _, lab in lanes], fontsize=7.5, color=fs.INK2, linespacing=1.2)
    _kcycles(axg, hi, 20000)
    a1, b1 = span[("sent", 1)]
    axg.text(a1 - 2500, 1, f"frame 1's packets come too late: {led['dropped_packets']} dropped by frame ID", fontsize=7.5,
             color=fs.INK2, ha="right", va="center")
    fig.text((left + wid / 2) / w, 0.55 / h, "cycle of the 200 MHz clock (numbers over the bars: frame)", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    fs.save(fig, out / f"{name}{ext}")
    return ["cosim_deadline_events.csv", "cosim_deadline_trace.csv"]


# -------------------------------------------------------------------------------------------------- guard
def guard(out: pathlib.Path, name: str = "cosim_guard", ext: str = ".png") -> list[str]:
    S = _ledger()
    H = 3.95
    fig = plt.figure(figsize=(W7, H))
    _head(fig, H, "The guard band: a frame that passes its last look at the timer retires by T_max",
          "the same frame, delayed until its last look is the latest that still passes; what follows the look takes 141 cycles here")
    left, wid = 1.62, W7 - 1.62 - 0.3
    ax = fs.axes_in(fig, left, 0.98, wid, 2.25)
    fs.style(ax, grid="x")
    rows = [("guard_no_guard", "no guard band\n(T_GUARD = 0)"), ("guard", "with the guard band\n(T_GUARD = 220)")]
    for y, (key, lab) in enumerate(rows):
        led, ev = S[key], _events(key)
        t_max, zero = led["t_max"], led["header_cycle"] + 1
        look = led["last_look"][1] - t_max
        phases = {what: (a - zero - t_max, b - zero - t_max) for what, f, a, b in ev if what in ("replay", "commit", "output packet")}
        ax.plot([-330, look], [y, y], color=fs.BLUE, lw=fs.pt(2), zorder=3)                       # still taking records
        for (what, (a, b)), shade in zip(phases.items(), (fs.BLUE, "#184f95", "#6da7ec")):
            ax.barh(y, b - a, left=a, height=0.36, color=shade, edgecolor=fs.SURFACE, linewidth=fs.pt(1), zorder=4)
        lo, hi = min(a for a, _ in phases.values()), max(b for _, b in phases.values())
        ax.text(lo + 5, y - 0.31, f"replay of {led['rows_replayed']} rows, Commit, output packet", fontsize=7.5, color=fs.INK2, ha="left", va="center")
        ax.scatter([look], [y], s=fs.pt(9) ** 2, marker="v", c=fs.INK, edgecolors=fs.SURFACE, linewidths=fs.pt(1.5), zorder=6)
        ax.text(look - 6, y + 0.3, "last look: not expired", fontsize=7.5, color=fs.INK2, ha="right", va="center")
        late = led["retired_after_t_max"][1]
        ax.text(205, y + 0.44, (f"retires {late} cycles after T_max\nand commits" if late > 0 else f"retires {-late} cycles before T_max\nand commits"),
                fontsize=7.5, color=fs.INK, ha="right", va="center", linespacing=1.25, fontweight=fs.W_STRONG if late > 0 else "normal")
        if led["t_guard"]:
            ax.plot([-led["t_guard"]] * 2, [y - 0.62, y + 0.48], color=fs.INK2, lw=fs.pt(1.2), ls=(0, (5, 3)), zorder=2)
            ax.text(-led["t_guard"] - 6, y - 0.55, "the timer expires here", fontsize=7.5, color=fs.INK2, ha="right", va="center")
    ax.axvline(0, color=fs.INK, lw=fs.pt(1.5), zorder=2)
    ax.text(4, -0.62, "T_max", fontsize=7.5, color=fs.INK, ha="left", va="center", fontweight=fs.W_STRONG)
    ax.set_xlim(-330, 210)
    ax.set_ylim(1.6, -0.75)
    ax.set_yticks([0, 1])
    ax.set_yticklabels([lab for _, lab in rows], fontsize=7.5, color=fs.INK2, linespacing=1.25)
    ax.set_xticks(range(-300, 201, 100))
    ax.set_xticklabels([f"{t:+d}" if t else "0" for t in range(-300, 201, 100)], fontsize=7.5)
    w, h = fig.get_size_inches()
    fig.text((left + wid / 2) / w, 0.66 / h, "cycles the frame has been in the system, relative to T_max = 80,000", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    fs.save(fig, out / f"{name}{ext}")
    return ["cosim_guard_events.csv", "cosim_guard_no_guard_events.csv"]


# ----------------------------------------------------------------------------------------------- overload
def overload(out: pathlib.Path, name: str = "cosim_overload", ext: str = ".png") -> list[str]:
    S = _ledger()
    H = 8.35
    fig = plt.figure(figsize=(W7, H))
    ov = _head(fig, H, "More frames than the PL can serve, and what the producer and the driver do about it",
               f"models that need {S['overload']['frame_interval']:,} cycles per frame, about the paper's interval of 31.0k")
    left, wid, tall = 1.0, W7 - 1.0 - 0.3, 1.72
    hi = 350000
    panels = [("overload_no_skip", "(a)  Without the rule for retired frames (a what-if of the model)", 5.35),
              ("overload", "(b)  As built: the producer skips frames that have left the gate before it comes to them", 3.13),
              ("paced", "(c)  As built, and the PS driver sizes its bursts from the frame interval the probe reports", 0.91)]
    says = {"overload_no_skip": "2 of 10 commit. After frame 2 the producer works for\nframes that have retired, so the second burst is lost too",
            "overload": "4 of 10 commit: 4 frames skipped,\nand the second burst is served",
            "paced": "one frame alone, then bursts of 2:\n11 of 11 commit"}
    w, h = fig.get_size_inches()
    for key, title, b0 in panels:
        led, ev = S[key], _events(key)
        n, n_commit = len(led["outcomes"]), led["outcomes"].count("commit")
        assert says[key].replace("\n", " ").find(f"{n_commit} of {n} commit") >= 0, (key, n_commit, n)      # the words follow the record
        fs.title(fig, 0.3, b0 + tall + 0.13, title, size=9)
        ax = fs.axes_in(fig, left, b0, wid, tall)
        fs.style(ax, grid="x")
        end = led["cycles"]
        retired = {f: b for what, f, a, b in ev if what == "output packet"}
        started = {f: a for what, f, a, b in ev if what == "trunk start"}
        finished = {f: b for what, f, a, b in ev if what == "trunk"}
        for f, head in enumerate(led["header_cycles"]):
            ax.plot([head, retired[f]], [f, f], color=GREY_M, lw=fs.pt(5), solid_capstyle="butt", zorder=2)        # in the system
            if f in started:
                ax.barh(f + 0.02, finished.get(f, end) - started[f], left=started[f], height=0.34, color=fs.ORANGE, zorder=3)
            commit = led["outcomes"][f] == "commit"
            ax.scatter([retired[f]], [f], s=fs.pt(8) ** 2, marker="s" if commit else "D", c=fs.BLUE if commit else fs.SURFACE,
                       edgecolors=fs.SURFACE if commit else fs.INK, linewidths=fs.pt(2 if commit else 1.6), zorder=6)
        for what, f, a, b in ev:
            if what == "skipped":
                ax.scatter([b], [f], s=fs.pt(7) ** 2, marker="x", c=fs.ORANGE, linewidths=fs.pt(1.8), zorder=5)
        if "second_burst_cycle" in led:
            at = led["second_burst_cycle"]
            ax.axvline(at, color=fs.INK2, lw=fs.pt(1), ls=(0, (2, 3)), zorder=1)
            ax.text(at + 2500, 0.1, "2 more frames arrive", fontsize=7.5, color=fs.INK2, ha="left", va="center")
        ax.set_xlim(0, hi)
        ax.set_ylim(n - 0.3, -0.7)
        ax.set_yticks(range(n))
        ax.set_yticklabels([str(f) for f in range(n)], fontsize=7.5)
        _kcycles(ax, hi, 50000, label=(key == "paced"))
        fig.text((left - 0.4) / w, (b0 + tall / 2) / h, "frame", fontsize=7.5, color=fs.INK2, ha="center", va="center", rotation=90)
        ax.text(hi * 0.99, 2.0 if key != "paced" else 1.2, says[key], fontsize=7.5, color=fs.INK, ha="right", va="center", linespacing=1.3)
    # key
    y = 7.56
    ov.plot([0.32, 0.62], [y, y], color=GREY_M, lw=fs.pt(5), solid_capstyle="butt")
    ov.text(0.7, y, "frame in the system", fontsize=7.5, color=fs.INK2, va="center")
    ov.add_patch(plt.Rectangle((2.0, y - 0.045), 0.3, 0.09, fc=fs.ORANGE, ec="none"))
    ov.text(2.38, y, "producer's trunk for it", fontsize=7.5, color=fs.INK2, va="center")
    ov.scatter([3.82], [y], s=fs.pt(8) ** 2, marker="s", c=fs.BLUE, edgecolors=fs.SURFACE, linewidths=fs.pt(2))
    ov.text(3.92, y, "commit", fontsize=7.5, color=fs.INK2, va="center")
    ov.scatter([4.55], [y], s=fs.pt(8) ** 2, marker="D", c=fs.SURFACE, edgecolors=fs.INK, linewidths=fs.pt(1.6))
    ov.text(4.65, y, "base logits at the deadline", fontsize=7.5, color=fs.INK2, va="center")
    ov.scatter([6.22], [y], s=fs.pt(7) ** 2, marker="x", c=fs.ORANGE, linewidths=fs.pt(1.8))
    ov.text(6.32, y, "skipped", fontsize=7.5, color=fs.INK2, va="center")
    fig.text((left + wid / 2) / w, 0.55 / h, "cycle of the 200 MHz clock", fontsize=7.5, color=fs.INK2, ha="center", va="center")
    fs.save(fig, out / f"{name}{ext}")
    return [f"cosim_{key}_events.csv" for key, _, _ in panels]


FIGURES = {"cosim_frames": frames, "cosim_backpressure": backpressure, "cosim_deadline": deadline, "cosim_guard": guard,
           "cosim_overload": overload}
