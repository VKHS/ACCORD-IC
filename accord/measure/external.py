"""Power measured externally: from the trace of an instrument on the supply rails to the records ``accord.measure.reduce`` reads.

The paper integrates the energy of a frame "over matched marked rails after idle subtraction" (Sec. 7),

    E_frame = integral (P_boundary - P_idle) dt .

P_boundary is the power that flows into the design, measured on its supply rails from outside the chip. It is not the estimate of a tool, and not a count of
activity in the design: such a count is only held against the rails ("counter-to-rail validation"). Read here as

    marked     the instrument samples, in the same time base as voltage and current, a line that is high while a frame is in the accelerator, and a second one
               that changes with every result (hw/rtl/accord_marker.v). They cut the trace into frames
    matched    designs that are compared are measured on the same rails. ``accord.measure.reduce --against`` refuses anything else

The trace is a table with a row per sample, as oscilloscopes, power analysers and data loggers export it: a column for the time in seconds, for every rail one for
the voltage and one for the current, or one for the power, and one or two for the marks. Columns go by the names in the header or by number, from 1. A column
that is not in seconds, volts, amperes or watts takes a factor: ``CH2*20`` for a shunt with its amplifier that gives 1 V for 20 A, ``TIME*1e-3`` for milliseconds.

    python -m accord.measure.external --trace trace.csv --time t --rail 12V=v,i --busy d0 --frame d1 --run run0
    python -m accord.measure.reduce --run run0 --out report.json

``--run`` is the folder that hw/measure/run_campaign.py has filled on the board: which frames went through in which burst, and whether they were right. The
script writes ``frames.npz`` and ``rails.npz`` beside them. hw/measure/README.md describes the set-up.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np


# ---------------------------------------------------------------------------------------- the trace
def scaled(column: str) -> tuple[str, float]:
    """``CH2*20`` is column CH2 times 20; a name without a factor is taken as it is."""
    name, star, factor = column.rpartition("*")
    try:
        return (name, float(factor)) if star and name else (column, 1.0)
    except ValueError:
        return column, 1.0


def read_trace(path, columns: dict[str, str], delimiter: str | None = None) -> dict[str, np.ndarray]:
    """The columns of a table of numbers: ``columns`` maps the name wanted here to the name in the header or to a number from 1, with a factor if it needs one
    (``scaled``). Lines before the numbers are the header; the last of them that names the column counts. An ``.npz`` goes by the names of its arrays."""
    path = Path(path)
    factor = {key: scaled(c)[1] for key, c in columns.items()}
    columns = {key: scaled(c)[0] for key, c in columns.items()}
    if path.suffix == ".npz":
        with np.load(path) as f:
            missing = sorted({c for c in columns.values() if c not in f.files})
            if missing:
                raise ValueError(f"{path.name} has no {', '.join(missing)}; it holds {', '.join(f.files)}")
            return {k: np.asarray(f[c], dtype=float) * factor[k] for k, c in columns.items()}
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        head = [f.readline() for _ in range(200)]
    if delimiter is None:
        delimiter = max(",;\t", key=lambda d: sum(ln.count(d) for ln in head))
    comma = delimiter == ";"                                                      # 0,125;3,2: a table from a system that writes decimal commas

    def numbers(line: str) -> list | None:
        cells = [c.strip().replace(",", ".") if comma else c.strip() for c in line.rstrip("\r\n").split(delimiter)]
        while cells and cells[-1] == "":
            cells.pop()
        try:
            return [float(c) for c in cells] if cells else None
        except ValueError:
            return None
    first = next((k for k, ln in enumerate(head) if numbers(ln) and numbers(head[k + 1] if k + 1 < len(head) else ln)), None)
    if first is None:
        raise ValueError(f"no table of numbers in the first lines of {path.name} (columns are split at {delimiter!r})")
    names = [[c.strip() for c in row] for row in csv.reader(head[:first], delimiter=delimiter)]
    where = {}
    for key, c in columns.items():
        row = next((r for r in reversed(names) if c in r), None)
        if row is not None:
            where[key] = row.index(c)
        elif c.isdigit() and 1 <= int(c) <= len(numbers(head[first])):
            where[key] = int(c) - 1
        else:
            raise ValueError(f"{path.name} has no column {c!r}; its header reads {names[-1] if names else 'nothing'}")
    use = sorted(set(where.values()))
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        lines = (ln.replace(",", ".") for ln in f) if comma else f
        data = np.loadtxt(lines, delimiter=delimiter, skiprows=first, usecols=use, ndmin=2)
    return {key: data[:, use.index(k)] * factor[key] for key, k in where.items()}


def boundary_power(trace: dict[str, np.ndarray], rails: list[str]) -> np.ndarray:
    """P_boundary: the sum over the rails, each as voltage times current or as the power the instrument has worked out."""
    if not rails:
        raise ValueError("name at least one rail")
    return sum(trace[f"{r}.p"] if f"{r}.p" in trace else trace[f"{r}.v"] * trace[f"{r}.i"] for r in rails)


# ---------------------------------------------------------------------------------------- the marks
def crossings(t: np.ndarray, line: np.ndarray, what: str = "mark") -> tuple[np.ndarray, np.ndarray]:
    """The times at which a sampled line goes up and down. It has gone up when it passes 60 % of its swing and down at 40 %, so that noise on an edge gives
    one edge; the time is where it passes the middle, between two samples."""
    t, line = np.asarray(t, dtype=float), np.asarray(line, dtype=float)
    low, high = float(line.min()), float(line.max())
    if high - low < 0.2:
        raise ValueError(f"the {what} never changes in this trace ({low:g} to {high:g})")
    x = (line - low) / (high - low)
    state = np.where(x > 0.6, 1, np.where(x < 0.4, 0, -1))
    known = np.flatnonzero(state >= 0)
    flips = np.flatnonzero(np.diff(state[known]) != 0)
    up, down = [], []
    for k in flips:
        a, b = known[k], known[k + 1]                                             # the last sample on one side and the first on the other
        rising = state[b] == 1
        part = x[a:b + 1] if rising else 1 - x[a:b + 1]
        j = a + int(np.argmax(part >= 0.5)) - 1
        j = max(j, a)
        (up if rising else down).append(float(t[j] + (t[j + 1] - t[j]) * np.clip((0.5 - x[j]) / (x[j + 1] - x[j]), 0, 1)))
    return np.array(up), np.array(down)


def marked_windows(t: np.ndarray, busy: np.ndarray) -> np.ndarray:
    """(n, 2): from when to when the accelerator was at work. The trace has to begin and to end while it is idle."""
    up, down = crossings(t, busy, "busy mark")
    if len(up) == 0 or len(up) != len(down) or np.any(down <= up) or np.any(up[1:] <= down[:-1]):
        raise ValueError("the trace begins or ends while the accelerator is at work; record some idle time on both sides")
    return np.stack([up, down], axis=1)


def idle_power(t: np.ndarray, p: np.ndarray, windows: np.ndarray, settle_s: float = 1e-3) -> tuple[float, float]:
    """(P_idle, seconds it was averaged over): the mean power of the same rails while no frame is in the accelerator, at least ``settle_s`` away from one."""
    near = np.zeros(len(t), dtype=bool)
    for i, j in zip(np.searchsorted(t, windows[:, 0] - settle_s, "right"), np.searchsorted(t, windows[:, 1] + settle_s, "left")):
        near[i:j] = True
    step = np.diff(t, prepend=t[0])
    seconds = float(step[~near].sum())
    if np.count_nonzero(~near) < 20:
        raise ValueError(f"no idle time to measure P_idle in: leave more than {2 * settle_s:g} s between the bursts, or lower --settle")
    return float(p[~near].mean()), seconds


def frame_windows(windows: np.ndarray, per_burst: list[int], edges: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """((frames, 2), the burst of each frame). With the edges of the second mark a frame lasts from one result to the next, the first of a burst from its
    first word on; without them a burst is divided evenly."""
    if len(windows) != len(per_burst):
        raise ValueError(f"the trace shows {len(windows)} bursts, the board has served {len(per_burst)}")
    out, burst = [], []
    for b, ((a, z), n) in enumerate(zip(windows, per_burst)):
        if edges is None:
            cut = np.linspace(a, z, n + 1)
        else:
            slack = 0.02 * (z - a)                                                # the last edge comes with the end of the burst
            mine = edges[(edges > a) & (edges < z + slack)]
            if len(mine) != n:
                raise ValueError(f"burst {b} held {n} frames, and the frame mark has {len(mine)} edges in it")
            cut = np.concatenate([[a], mine[:-1], [z]])
        out.append(np.stack([cut[:-1], cut[1:]], axis=1))
        burst += [b] * n
    return np.concatenate(out), np.array(burst)


# ---------------------------------------------------------------------------------------- the records
def records(trace: dict[str, np.ndarray], rails: list[str], bursts: dict, *, settle_s: float = 1e-3) -> tuple[dict, dict]:
    """(frames, rails) for ``accord.measure.reduce.reduce_run``. ``bursts`` is what the board wrote down: ``burst`` with the burst of every frame, and if they are
    there ``correct``, ``stratum``, and ``t_start_s``, ``t_end_s`` of every burst on the clock of the PS."""
    t = trace["t"]
    if np.any(np.diff(t) <= 0):
        raise ValueError("the time of the trace does not rise from sample to sample")
    p = boundary_power(trace, rails)
    windows = marked_windows(t, trace["busy"])
    of = np.asarray(bursts["burst"])
    per_burst = [int(np.count_nonzero(of == b)) for b in np.unique(of)]
    edges = np.sort(np.concatenate(crossings(t, trace["frame"], "frame mark"))) if "frame" in trace else None
    cut, burst = frame_windows(windows, per_burst, edges)
    if "t_start_s" in bursts:                                                     # the PS waits a little longer than the PL works, and never less
        ps = np.asarray(bursts["t_end_s"], dtype=float) - np.asarray(bursts["t_start_s"], dtype=float)
        pl = windows[:, 1] - windows[:, 0]
        if np.any(pl > 1.01 * ps):
            b = int(np.argmax(pl / ps))
            raise ValueError(f"burst {b} is marked for {pl[b] * 1e3:.3f} ms, and the board served it in {ps[b] * 1e3:.3f} ms: this is not the trace of this run")
    within = np.searchsorted(t, cut[:, 1], "left") - np.searchsorted(t, cut[:, 0], "right")
    p_idle, idle_s = idle_power(t, p, windows, settle_s)
    if p_idle <= 0:
        raise ValueError(f"the rails take {p_idle:.3g} W while nothing runs: the current has the wrong sign (give its column the factor -1), or it is not measured")
    frames = {"t_start_s": cut[:, 0], "t_end_s": cut[:, 1], "burst": burst}
    for k in ("correct", "stratum"):
        if k in bursts:
            frames[k] = np.asarray(bursts[k])
    return frames, {"t_s": t, "p_w": p, "p_idle_w": p_idle, "source": "external instrument", "rails": np.array(rails), "samples_per_frame": float(within.mean()),
                    "idle_s": idle_s}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trace", required=True, help="table of the instrument (.csv, .txt, .tsv) or .npz")
    ap.add_argument("--time", default="1", help="column of the time in seconds")
    ap.add_argument("--rail", action="append", required=True, metavar="NAME=V,I",
                    help="a rail with its columns for voltage and current, or NAME=P with one for the power; COLUMN*FACTOR scales one; repeat it for more rails")
    ap.add_argument("--busy", required=True, help="column of the mark that is high while a frame is in the accelerator")
    ap.add_argument("--frame", default=None, help="column of the mark that changes with every result; without it a burst is divided evenly")
    ap.add_argument("--run", required=True, type=Path, help="folder of hw/measure/run_campaign.py with bursts.npz")
    ap.add_argument("--settle", type=float, default=1e-3, help="seconds around a burst that do not count as idle")
    ap.add_argument("--delimiter", default=None)
    a = ap.parse_args(argv)
    columns, rails = {"t": a.time, "busy": a.busy, **({"frame": a.frame} if a.frame else {})}, []
    for r in a.rail:
        name, _, cells = r.partition("=")
        cells = cells.split(",")
        if not name or name in rails or len(cells) not in (1, 2) or not all(cells):
            ap.error(f"--rail {r}: NAME=V,I or NAME=P, each name once")
        rails.append(name)
        columns.update({f"{name}.p": cells[0]} if len(cells) == 1 else {f"{name}.v": cells[0], f"{name}.i": cells[1]})
    try:
        with np.load(a.run / "bursts.npz") as f:
            bursts = {k: f[k] for k in f.files}
        frames, power = records(read_trace(a.trace, columns, a.delimiter), rails, bursts, settle_s=a.settle)
    except (OSError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    np.savez(a.run / "frames.npz", **frames)
    np.savez(a.run / "rails.npz", **power)
    print(json.dumps({"frames": len(frames["burst"]), "bursts": int(frames["burst"][-1]) + 1, "rails": rails, "samples_per_frame": round(power["samples_per_frame"], 1),
                      "p_idle_w": round(power["p_idle_w"], 4), "idle_s": round(power["idle_s"], 4)}))
    if power["samples_per_frame"] < 10:
        print("NOTE: fewer than ten samples fall into a frame. The mean over a burst is still sound; the energy of a single frame is not.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
