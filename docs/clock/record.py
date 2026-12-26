#!/usr/bin/env python3
"""What the registers of the accelerator hold, clock by clock: the recordings behind the films of docs/clock.

    python3 docs/clock/record.py              record again and compare with docs/clock/data
    python3 docs/clock/record.py --write      ... and replace the files

A handwritten digit goes through the RTL of the complete accelerator (accord/rtl.py) while an observer, a Verilog module bound to the
testbench, writes down chosen registers in every clock. It only reads. What it saw is cut into one file per film.

The registers of the hand-written blocks have names one can give. Those of the two generated IPs are called ``out_reg_402_reg_402`` and change
their number when the IP is built again. So they are found by what they hold: the integer reference says which running sums a loop goes
through, and the script looks for a register that takes exactly these values in consecutive clocks. If the hardware computed anything else, or
in another order, no register would fit, and the script would stop.

The cycle numbers count from the end of reset, like those of every other table and figure of this repository. Needs Verilator 5
and a C++ compiler; two minutes, most of them for building the simulations.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from accord import policy, sbe  # noqa: E402
from accord import stream as st  # noqa: E402
from accord.certify import DestProblem, bounds, ca_arcs, scores, to_witness  # noqa: E402
from accord.demo import Digits  # noqa: E402
from accord.evidence import trunk  # noqa: E402
from accord.rtl import CACHE, GateRtl, SystemBoard, build, engine_verilog  # noqa: E402
from accord.witness import make_witness  # noqa: E402

DATA = HERE / "data"
IMAGE = 275                     # the digit of the films: a 2 the base engine is right about and not sure of
TOKEN = 6                       # ... and the token they follow: its place in the 4 x 4 lattice is row 1, column 2
SAMPLE = (12, 16)               # ... and the pixel, row and column, in the middle of the windows that lead to this token
SIX = (212, IMAGE, 147, 61, 103, 262)      # six digits for the film of a stream: 5, 2, 0, 4, 6, 9; the 2 and the 6 ask for relations
TOP = "system_tb.system."
ENGINE, PATH = TOP + "base_engine.", TOP + "relation_path."
CORE = {"producer": PATH + "producer.hls.PBI_accord_producer_hls_i0.Datapath_i.", "checker": PATH + "checker_ip.hls.PBI_accord_checker_hls_i0.Datapath_i."}


# ---------------------------------------------------------------------------------------- the observer
def observer(groups: dict[str, list[str]], top: str) -> str:
    """A module that writes the signals of a group, one line per clock, while the cycle lies in one of the windows of the group. The
    windows come from a file, so that another window needs no new simulation."""
    o = ["// Written by docs/clock/record.py: it reads registers of the design and drives nothing.", "`timescale 1ns / 1ps",
         "module clock_observer (input wire clk, input wire rst_n);", "    reg [31:0] n = 32'd0;                    // cycles since the end of reset",
         "    always @(posedge clk) if (rst_n) n <= n + 32'd1;"]
    for g, signals in groups.items():
        o += [f"    integer f_{g}, i_{g};", f"    reg [31:0] w_{g} [0:63];", f"    reg on_{g};",
              f'    initial begin f_{g} = $fopen("clock_{g}.txt", "w"); $readmemh("clock_{g}.hex", w_{g}); end',
              f"    always @(*) begin on_{g} = 1'b0; for (i_{g} = 0; i_{g} < 32; i_{g} = i_{g} + 1) "
              f"if (n >= w_{g}[2*i_{g}] && n < w_{g}[2*i_{g}+1]) on_{g} = 1'b1; end",
              f"    always @(posedge clk) if (rst_n && on_{g}) begin", f'        $fwrite(f_{g}, "%0d", n);']
        for k in range(0, len(signals), 16):
            part = signals[k:k + 16]
            o.append(f'        $fwrite(f_{g}, "{" %h" * len(part)}", {", ".join(part)});')
        o += [f'        $fwrite(f_{g}, "\\n");', "    end", f"    final $fclose(f_{g});"]
    return "\n".join([*o, "endmodule", f"bind {top} clock_observer clock_observer_i (.clk(clk), .rst_n(rst_n));", ""])


class Seen:
    """What an observer wrote: ``seen[name]`` is the value in every clock of ``seen.cycle``."""

    def __init__(self, path: Path, names: list[str]):
        rows = [line.split() for line in path.read_text().splitlines()]
        self.cycle = np.array([int(r[0]) for r in rows], dtype=np.int64)
        self.at = {int(c): k for k, c in enumerate(self.cycle)}
        self.columns = {n: [r[i + 1] for r in rows] for i, n in enumerate(names)}
        self.cache: dict = {}

    def __getitem__(self, name: str) -> np.ndarray:
        """The values as integers without a sign; those wider than 62 bits as Python integers."""
        if name not in self.cache:
            col = [int(x, 16) for x in self.columns[name]]
            wide = max(len(x) for x in self.columns[name]) * 4 > 62
            self.cache[name] = np.array(col, dtype=object if wide else np.int64)
        return self.cache[name]

    def fires(self, valid: str, ready: str | None = None) -> np.ndarray:
        """The clocks in which a word is taken."""
        v = self[valid] == 1
        return self.cycle[v if ready is None else v & (self[ready] == 1)]

    def when(self, name: str, cycles) -> np.ndarray:
        return self[name][[self.at[int(c)] for c in cycles]]


def signed(v: int, bits: int) -> int:
    v = int(v) & ((1 << bits) - 1)
    return v - (1 << bits) if v >> (bits - 1) else v


def fields(word: int, bits: int, count: int, sign: bool = True) -> list[int]:
    """``count`` numbers of ``bits`` bits, the lowest first."""
    f = [(int(word) >> (k * bits)) & ((1 << bits) - 1) for k in range(count)]
    return [signed(x, bits) for x in f] if sign else f


# ---------------------------------------------------------------------------------------- the registers of a generated IP
class Core:
    """Every register of a generated IP, and a search for the one that goes through given values."""

    def __init__(self, seen: Seen, registers: list[tuple[str, int]]):
        self.cycle, self.columns = seen.cycle, {}               # short name -> (bits, the bits in every clock)
        for name, bits in registers:
            v, short = seen[name], re.sub(r"^out_(reg_\d+)_reg_\d+$", r"\1", name.rsplit(".", 1)[1])
            if bits <= 62:
                self.columns[short] = (bits, np.array(v, dtype=np.int64))
            if bits == 64:
                self.columns[short + "[31:0]"] = (32, np.array([int(x) & 0xFFFFFFFF for x in v], dtype=np.int64))
                self.columns[short + "[63:32]"] = (32, np.array([int(x) >> 32 for x in v], dtype=np.int64))

    @staticmethod
    def of(verilog: str) -> list[tuple[str, int]]:
        """(wire, bits) of every register in the datapath."""
        found = re.findall(r"\n  register_SE #\((.*?)\)\) \w+ \(\.out1\((\w+)\)", verilog, re.S)
        return [(name, int(re.search(r"BITSIZE_out1\((\d+)", p).group(1))) for p, name in found]

    def find(self, values, after: int = 0, before: int = 1 << 60, step: int = 1) -> tuple[str, int]:
        """The register that takes these values, one every ``step`` clocks, and the clock of the first."""
        seq = np.asarray(values, dtype=np.int64)
        span, best = step * (len(seq) - 1), None
        for name, (bits, v) in self.columns.items():
            if seq.min() < -(1 << (bits - 1)) or seq.max() >= 1 << bits:
                continue                                        # it is too narrow for these values
            want = seq & ((1 << bits) - 1)
            for s in np.flatnonzero(v[:len(v) - span] == want[0]):
                c = int(self.cycle[s])
                if c < after or c + span >= before or self.cycle[s + span] - c != span:
                    continue
                if np.array_equal(v[s:s + span + 1:step], want) and (best is None or c < best[1]):
                    best = (name, c)
        if best is None:
            raise LookupError(f"no register goes through {list(seq[:6])} ... between the cycles {after} and {before}")
        return best


# ---------------------------------------------------------------------------------------- one digit through the complete accelerator
PINS = [TOP + x for x in ("s_img_tvalid", "s_img_tready", "s_img_tdata", "base_tvalid", "base_tready", "base_tdata", "frame_tvalid", "frame_tdata")] \
    + [PATH + x for x in ("sf_tvalid", "sf_tready", "sf_tdata", "pe_tvalid", "pe_tready", "pe_tdata", "pw_tvalid", "pw_tready", "pw_tdata",
                          "sb_tvalid", "sb_tready", "sb_tdata", "se_tvalid", "se_tready", "se_tdata", "sw_tvalid", "sw_tready", "sw_tdata",
                          "pa_en", "pa_addr", "pa_din", "pb_en", "pb_addr", "pb_dout", "co_tvalid", "co_tready", "co_tdata", "expired", "retired",
                          "shell.occ_evidence", "shell.occ_witness", "shell.deadline_timer.elapsed", "shell.deadline_timer.frames")]
FLOW = [f"{ENGINE}stage{i}.{x}" for i in range(7) for x in ("s_valid", "s_ready", "m_valid", "m_ready", "queue.occupancy")] \
    + [f"{ENGINE}stage0.s_data"] + [f"{ENGINE}stage{i}.m_data" for i in range(7)]
LINES = [f"{ENGINE}stage0.{x}" for x in ("s_valid", "s_ready", "s_data", "w_row", "w_x", "old", "f_valid", "t_first", "t_line", "t_x", "ky", "kx", "cf", "l_q",
                                         "act", "fold_done", "m_valid", "m_ready", "m_data")]
LANES = [f"{ENGINE}stage1.pe[0].lane[{g}].{x}" for g in range(2) for x in ("wq", "aq", "pq")]
FOLD = [f"{ENGINE}stage1.{x}" for x in ("f_valid", "ky", "kx", "cf", "r_addr", "w_at", "l_q0", "l_q", "m_q0", "m_q", "act", "wgt", "fold_done", "busy", "ch",
                                        "hold", "q_v", "v_q", "t_q", "rq[0].map.a", "rq[0].map.m", "rq[0].map.b0", "rq[0].map.prod", "rq[0].map.b1", "rq[0].map.s",
                                        "rq[0].map.out", "rq[0].map.out_valid", "m_valid", "m_ready", "m_data")] \
    + LANES + [f"{ENGINE}stage1.pe[{p}].acc" for p in range(16)] + [f"{ENGINE}stage1.pe[0].total"]
QUEUE = [f"{ENGINE}stage0.queue.{x}" for x in ("wptr", "rptr", "out_valid", "out_data", "occupancy", "s_axis_tvalid", "s_axis_tdata", "m_axis_tready")] \
    + [f"{ENGINE}stage0.folds_out", f"{ENGINE}stage1.open"]
HEAD = [f"{ENGINE}back.cls[{p}].acc[{h}]" for p in range(5) for h in range(2)] + [f"{ENGINE}back.{x}" for x in ("s_valid", "s_ready", "s_data", "token", "entry", "got", "d", "v", "clear", "picked", "q", "row", "state", "pushing", "z", "z_valid", "z_n",
                                      "m_base_tvalid", "m_base_tready", "m_base_tdata")]


def set_windows(place: Path, windows: dict[str, list]) -> None:
    """The spans of cycles in which each group of signals is written down, where the observer looks for them."""
    for g, spans in windows.items():
        if len(spans) > 32:
            raise ValueError("at most 32 windows")
        flat = [x for span in spans for x in span] + [0] * (64 - 2 * len(spans))
        (place / f"clock_{g}.hex").write_text("\n".join(f"{x:08x}" for x in flat) + "\n")


class Run:
    """Images through the complete accelerator, watched. ``windows`` maps a group of signals to the spans of cycles in which it is written
    down."""

    def __init__(self, net: Digits, images: list[int], groups: dict[str, list[str]], windows: dict[str, list], producer: bool = True, after: int = 400):
        self.net, self.images = net, images
        CACHE.mkdir(parents=True, exist_ok=True)
        source = CACHE / "clock_observer.v"
        source.write_text(observer(groups, "system_tb"))
        kw = dict(gen=net.rtl, extra=(source,))
        with engine_verilog(net.tables) as engine:
            place = build(net.contract, "system", engine=engine, **kw).parent
        set_windows(place, {g: windows[g] for g in groups})
        board = SystemBoard(net.contract, net.tables, **kw)
        driver = board.driver()
        if producer:
            driver.start()
        else:                                                   # the gate alone; the producer IP never starts
            driver.checker.write("burst", 1)
            driver.checker.autostart()
        self.results = driver.classify(net.images[images])
        board.run(after)
        self.timeline = board.timeline(self.results)
        self.age = [f["in_system"] for f in board.frame_cycles()]
        board.close()
        self.seen = {g: Seen(place / f"clock_{g}.txt", names) for g, names in groups.items()}


def runs(cycles) -> list[int]:
    """Cycles in ascending order as [first, how many in a row, first, how many, ...]: short where words follow each other."""
    out: list[int] = []
    for c in map(int, cycles):
        if out and c == out[-2] + out[-1]:
            out[-1] += 1
        else:
            out += [c, 1]
    return out


DIGITS36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def energy(m) -> list[str]:
    """A map of many channels as one picture: how far a place lies from the mean of the map, summed over the channels, in 36 steps from 0
    to z. Integers only, so that it is the same on every machine."""
    m = np.asarray(m, dtype=np.int64)
    size = m.shape[1] * m.shape[2]
    far = np.abs(m * size - m.sum(axis=(1, 2), keepdims=True)).sum(axis=0)
    low, high = int(far.min()), int(far.max())
    return ["".join(DIGITS36[(int(v) - low) * 35 // max(high - low, 1)] for v in row) for row in far]


class Reference:
    """What the integer reference says about the digit: every value the recordings are compared with."""

    def __init__(self, net: Digits, image: int):
        self.c = c = net.contract
        self.maps: list = []
        self.lattice, self.z = sbe.forward(net.tables, net.images[image], self.maps)
        self.ev = trunk(c, self.lattice, frame=0, epoch=0)
        self.R = [int(r) for r in policy.requests(c, self.z)]
        self.pool = [[int(j) for j in c.cand(i)] for i in range(c.a.N)]
        self.asked = [i for i, r in enumerate(self.R) if r]
        self.result = {i: ca_arcs(self.problem(i), self.R[i], db=c.a.DB, sigma=c.sigma) for i in self.asked}
        self.members = {i: [self.pool[i][int(s)] for s in r.members] for i, r in self.result.items()}

    def problem(self, i: int) -> DestProblem:
        cand = self.pool[i]
        return DestProblem(self.ev.q[i], self.ev.k[cand], self.c.bias[i, cand], self.c.tie_rank[cand])

    # ---- the running values of the loops, in the order of the clocks
    def trunk_sums(self, i: int) -> tuple[list[int], list[int]]:
        """The two sums of the trunk for token i: 28 rows of eight steps, sixteen lattice entries in a step."""
        c, x = self.c, np.asarray(self.lattice, dtype=np.int64).reshape(self.c.a.N, -1)[i]
        both = []
        for w, p in ((c.Wq, 0), (c.Wk, 1)):
            rows = np.concatenate([np.asarray(w), np.asarray(c.Wp)[:, p::2]], axis=1)
            both.append((x[:, None] * rows).reshape(-1, 16, rows.shape[1]).sum(axis=1).cumsum(axis=0).T.reshape(-1).tolist())
        return both[0], both[1]

    def bound_sums(self, i: int, tq: int, tc) -> dict[str, list[int]]:
        """One pass over the pool of token i, four coordinates in a clock: the sums of the smallest and the largest products, and the two
        with the bias, which are the score's bounds behind every fourth step."""
        db, out = self.c.a.DB, {"lo": [], "hi": [], "lower": [], "upper": []}

        def ends(x: int, t: int) -> tuple[int, int]:
            full = (1 << db) - 1
            mask = ((1 << t) - 1) << (db - t)
            lo = (x & ~full) | (x & mask)
            return lo, lo + (full & ~mask)
        assert self.c.sigma == 0, "the contract of the digits does not shift its scores"
        for s, j in enumerate(self.pool[i]):
            lo = hi = 0
            for x in range(self.c.a.DS):
                (ql, qh), (kl, kh) = ends(int(self.ev.q[i][x]), tq), ends(int(self.ev.k[j][x]), int(tc[s]))
                lo += (qh if kl < 0 else ql) * (kh if ql < 0 else kl)
                hi += (ql if kl < 0 else qh) * (kl if ql < 0 else kh)
                if x % 4 == 3:
                    b = int(self.c.bias[i, j])
                    for name, v in (("lo", lo), ("hi", hi), ("lower", lo + b), ("upper", hi + b)):
                        out[name].append(v)
        return out


def digit(net: Digits) -> tuple[Run, Reference, dict]:
    """The digit of the films through the accelerator, with everything the films of a single digit need."""
    core = {ip: Core.of((net.rtl / f"accord_{ip}_hls.v").read_text()) for ip in ("producer", "checker")}
    groups = {"pins": PINS, "flow": FLOW, "lines": LINES, "fold": FOLD, "head": HEAD, "queue": QUEUE,
              **{ip: [CORE[ip] + name for name, _ in regs] for ip, regs in core.items()}}
    everything = [(0, 40000)]
    windows = {"pins": everything, "flow": everything, "lines": [(7000, 8420)], "fold": [(9240, 9330)], "head": [(29500, 30260)], "queue": [(8300, 8700)],
               "producer": [(22900, 23560), (30150, 40000)], "checker": [(30150, 40000)]}
    run = Run(net, [IMAGE], groups, windows)
    ref = Reference(net, IMAGE)
    assert list(run.results[0]["z"]) != list(ref.z) and run.results[0]["commit"], "the digit was meant to end in a Commit"
    cores = {ip: Core(run.seen[ip], [(CORE[ip] + name, bits) for name, bits in regs]) for ip, regs in core.items()}
    return run, ref, cores


# ---------------------------------------------------------------------------------------- what each film shows
def neuron(run: Run, ref: Reference) -> dict:
    """One fold of stage 1: 27 words of eight activations through the products of 16 channels, and the sums through the requantiser.
    Position (6, 8) of its output map, channels 0 to 15; every column is a register, one value per clock."""
    s, at = run.seen["fold"], ENGINE + "stage1."
    first, clocks = 9251, 63
    span = range(first, first + clocks)
    get = lambda name: [int(v) for v in s.when(at + name, span)]                     # noqa: E731
    weight = lambda v: [signed(v, 5), (v >> 5) & 3]                                  # a weight and which of its four channels it takes
    lane = lambda name, bits, sign=True: [[signed(x, bits) if sign else x for x in pair]        # noqa: E731
                                          for pair in zip(get(f"pe[0].lane[0].{name}"), get(f"pe[0].lane[1].{name}"))]
    out = {"cycle": list(span), "step": [[v, y, x, w] for v, y, x, w in zip(*(get(n) for n in ("f_valid", "ky", "kx", "cf")))],
           "address": [[a >> 7, (a >> 2) & 31, a & 3] for a in get("r_addr")], "weight_address": get("w_at"),
           "word": [fields(v, 6, 8, False) for v in get("act")], "weights": [[weight(x) for x in fields(v & 0x3FFF, 7, 2, False)] for v in get("wgt")],
           "picked": lane("aq", 6, False), "factor": lane("wq", 5), "product": lane("pq", 12), "sum": [signed(v, 13) for v in get("pe[0].total")],
           "acc": [[signed(v, 18) for v in row] for row in zip(*(get(f"pe[{p}].acc") for p in range(16)))], "done": get("fold_done"),
           "taken": [signed(v, 18) if k else None for v, k in zip(get("v_q"), get("q_v"))],
           "out": [v if k else None for v, k in zip(get("rq[0].map.out"), get("rq[0].map.out_valid"))],
           "sent": [v if a and b else None for v, a, b in zip(get("m_data"), get("m_valid"), get("m_ready"))]}
    # ---- the same from the integer model: the window of this position, the weights, the sums and the activations
    table, y, x = run.net.tables.stages[1], 6, 8
    padded = np.pad(np.asarray(ref.maps[0], dtype=np.int64), ((0, 0), (1, 1), (1, 1)))
    window = padded[:, 2 * y:2 * y + 3, 2 * x:2 * x + 3]
    sums = (np.asarray(table.weight, dtype=np.int64)[:16] * window[None]).sum(axis=(1, 2, 3))
    begin = out["step"].index([1, 0, 0, 0]) + 8                                      # the first word reaches the sum eight clocks later
    done = out["done"].index(1, begin)
    assert out["acc"][done] == sums.tolist() and done == begin + 26, "the sums of the fold are not those of the integer model"
    want = np.asarray(ref.maps[1])[:16, y, x].tolist()
    assert [v for v in out["out"][done:] if v is not None][:16] == want and [v for v in out["taken"][done:] if v is not None][:16] == sums.tolist()
    out.update(position=[y, x], begins=first + begin - 8, sums=sums.tolist(), activations=want,
               mult=[int(v) for v in table.mult[:16]], bias=[int(v) for v in table.bias[:16]], shift=int(table.shift))
    return out


def window(run: Run, ref: Reference) -> dict:
    """Stage 0 while it computes row 12 of its map: when each pixel comes into the four lines, and when each output position begins."""
    s, flow, at = run.seen["lines"], run.seen["flow"], ENGINE + "stage0."
    taken = flow.fires(at + "s_valid", at + "s_ready")
    assert len(taken) == 1024
    # a position begins with the first of its two folds: window row 0, column 0, word 0
    begins = [int(c) for c, v, t, y, x, w in zip(s.cycle, *(s[at + n] for n in ("f_valid", "t_first", "ky", "kx", "cf"))) if v and t and not (y or x or w)]
    left = flow.fires(at + "m_valid", at + "m_ready")
    places = left.reshape(1024, 12)[:, -1]                                           # a position is out with the last of its twelve beats
    row = 12
    first = {c: int(v) for c, v in zip(begins, s.when(at + "t_x", begins))}
    k = min((abs(c - int(taken[(row + 2) * 32])), i) for i, c in enumerate(begins) if first[c] == 0)[1]
    lines = [int(v) for v in s.when(at + "t_line", begins[k:k + 32])]
    cols = [int(v) for v in s.when(at + "t_x", begins[k:k + 32])]
    assert cols == list(range(32)) and set(lines) == {(row - 1) % 4}, "these are not the windows of row 12"
    # what the multipliers get: the nine places of the yellow pixel's window, as the register behind the memory shows them
    yellow = begins[k + SAMPLE[1]]
    words = [fields(v, 8, 3) for v in s.when(at + "act", range(yellow + 4, yellow + 13))]
    pixels = np.asarray(run.net.images[IMAGE], dtype=np.int64) - 128
    y, x = SAMPLE
    assert words == [pixels[y + dy, x + dx].tolist() for dy in (-1, 0, 1) for dx in (-1, 0, 1)], "the window is not the one of the image"
    return {"row": row, "pixels": runs(taken), "begins": begins[k:k + 33], "folds": 2, "steps": 9, "places": [int(c) for c in places],
            "sample": {"position": list(SAMPLE), "begins": yellow, "words": words}}


def queue(run: Run, ref: Reference) -> dict:
    """The queue between stage 0 and stage 1 while stage 1 has no line free: it fills, stage 0 stops by itself, and it empties."""
    s, at = run.seen["queue"], ENGINE + "stage0."
    span = [*range(8387, 8442), *range(8573, 8613)]
    get = lambda n: [int(v) for v in s.when(at + n, span)]                           # noqa: E731
    out = {"cycle": span, "write": get("queue.wptr"), "read": get("queue.rptr"), "level": get("queue.occupancy"), "in": get("queue.s_axis_tvalid"),
           "in_data": [fields(v, 6, 2, False) for v in get("queue.s_axis_tdata")], "valid": get("queue.out_valid"),
           "data": [fields(v & 0xFFF, 6, 2, False) for v in get("queue.out_data")], "ready": get("queue.m_axis_tready"), "folds": get("folds_out")}
    # the words that came in are the ones that go out, and the integer model's activations
    beats = run.seen["flow"].fires(at + "m_valid", at + "m_ready")
    flat = np.asarray(ref.maps[0]).transpose(1, 2, 0).reshape(-1, 2)
    went = [(c, d) for c, v, r, d in zip(out["cycle"], out["valid"], out["ready"], out["data"]) if v and r]
    place = {int(c): i for i, c in enumerate(beats)}
    assert went and all(flat[place[c]].tolist() == d for c, d in went), "the queue does not carry the activations of the integer model"
    return out


def vote(run: Run, ref: Reference) -> dict:
    """The classifier: 128 channel sums, five classes in a clock, then the logits one after the other, and the margin."""
    s, at = run.seen["head"], ENGINE + "back."
    c = ref.c
    update = [int(x) for x, v in zip(s.cycle, s[at + "v"]) if (int(v) >> 6) & 1]
    assert len(update) == 256
    bits = 8 + run.net.tables.head_bits + 7
    sums = [[signed(int(s[at + f"cls[{p}].acc[{h}]"][s.at[x + 1]]), bits) for h in range(2) for p in range(5)] for x in update]
    seen_q = [signed(int(v), 8) for v in s.when(at + "q", [x - 2 for x in update])][::2]
    weights = np.asarray(run.net.tables.head, dtype=np.int64)
    pooled = np.array(seen_q)
    assert (weights @ pooled).tolist() == sums[-1], "the sums of the classifier are not those of the integer model"
    z = [(int(x), signed(v, 32)) for x, v, ok in zip(s.cycle, s[at + "z"], s[at + "z_valid"]) if ok]
    assert [v for _, v in z] == [int(v) for v in ref.z]
    order = np.sort(ref.z)[::-1]
    pins = run.seen["pins"]
    sent = pins.fires(TOP + "base_tvalid", TOP + "base_tready")
    return {"channels": seen_q, "update": update, "sums": sums, "logits": z, "sent": [int(x) for x in sent], "margin": int(order[0] - order[1]),
            "enough": int(c.theta_exit), "label": int(run.net.labels[IMAGE])}


def trunk_film(run: Run, ref: Reference, cores: dict) -> dict:
    """Token 6 in the producer's trunk: two running sums, 28 rows of eight steps, then its words on the evidence stream and its payload row."""
    c, i, pins = ref.c, TOKEN, run.seen["pins"]
    a, b = ref.trunk_sums(i)
    window = (22900, 23560)
    ra, ca = cores["producer"].find(a, *window)
    rb, cb = cores["producer"].find(b, *window)
    P = PATH
    evidence = pins.fires(P + "pe_tvalid", P + "pe_tready")[1 + i * c.a.DS:1 + (i + 1) * c.a.DS]
    writes = pins.cycle[pins[P + "pa_en"] == 1]
    row = st.sizes(c.a, c.ncls)["payload_row"]
    writes = writes[i * row:(i + 1) * row]
    lattice = pins.fires(TOP + "frame_tvalid")[1 + i * 32:1 + (i + 1) * 32]
    came = pins.fires(P + "sf_tvalid", P + "sf_tready")[2 + i * 32:2 + (i + 1) * 32]
    words = [int(v) for v in pins.when(P + "pe_tdata", evidence)]
    stored = [int(v) for v in pins.when(P + "pa_din", writes)]
    assert words == st.pack_evidence(c.a, ref.ev)[1 + i * c.a.DS:1 + (i + 1) * c.a.DS]
    assert stored == st.pack_payload_row(c.a, ref.ev, i), "the payload row is not the one of the reference"
    return {"token": i, "lattice": np.asarray(ref.lattice).reshape(16, 128)[i].tolist(), "lattice_out": runs(lattice), "lattice_in": runs(came),
            "registers": [ra, rb], "begins": [ca, cb], "sums": [a, b], "q": ref.ev.q[i].tolist(), "k": ref.ev.k[i].tolist(), "payload": ref.ev.P[i].tolist(),
            "weights": [np.asarray(w)[:, 0].tolist() for w in (c.Wq, c.Wk)], "shift": [int(c.sq), int(c.sk), int(c.sp)], "evidence": [[int(x), w] for x, w in zip(evidence, words)],
            "stored": [[int(x), int(y) // 4, w] for x, y, w in zip(writes, pins.when(P + "pa_addr", writes), stored)]}


def outside(upper, members) -> list[int]:
    """The survey's running maximum: the largest upper bound among the candidates that are not members."""
    out, most = [], None
    for k, u in enumerate(upper):
        if k not in members:
            most = int(u) if most is None else max(most, int(u))
        out.append(0 if most is None else most)
    return out


def bounds_film(run: Run, ref: Reference, cores: dict) -> dict:
    """Token 6 looks for its two neighbours: every pass of the producer over the pool, from the first bound to the record."""
    c, i, core, pins, P = ref.c, TOKEN, cores["producer"], run.seen["pins"], PATH
    res, pool, ncand = ref.result[i], ref.pool[i], c.a.NCAND
    assert res.tq == 1 and sum(res.tc) == 1, "the film was written for a set that closes with one more plane"
    record = st.sizes(c.a, c.ncls)["witness"]
    sent = pins.fires(P + "pw_tvalid", P + "pw_tready").reshape(-1, record)
    turn = ref.asked.index(i)
    after, before = int(sent[turn - 1][-1]), int(sent[turn][0]) + 1
    where: dict = {}

    def find(name: str, values, skip: int = 0, **kw):
        reg, cyc = core.find(values[skip:], after, before, **kw)
        where[name] = [reg, cyc - skip]
    first, last = ref.bound_sums(i, 0, [0] * ncand), ref.bound_sums(i, res.tq, res.tc)
    low, high = first["lower"][3::4], first["upper"][3::4]
    members = [int(s) for s in res.members]
    for name in ("lo", "hi", "lower", "upper"):
        find(name, first[name])
    find("frontier", outside(high, members), 1)
    # the proposal from the codes alone, which the first plane is measured against
    codes = [[int(v) >> c.a.DB for v in row] for row in ref.ev.k]
    mine, acc, score = [int(v) >> c.a.DB for v in ref.ev.q[i]], [], []
    for j in pool:
        t = 0
        for w in range(4):
            t += sum(mine[x] * codes[j][x] for x in range(4 * w, 4 * w + 4))
            acc.append(t)
        score.append((t << (2 * c.a.DB)) + int(c.bias[i, j]))
    find("codes", acc)
    prop = sorted(range(ncand), key=lambda s: -score[s])[:2]
    worst, rival = min(low[s] for s in prop), max(high[s] for s in range(ncand) if s not in prop)
    gain = [(rival - low[s]) if s in prop else (high[s] - worst) for s in range(ncand)]
    longest = [max([-1] + [g for g in gain[:k + 1] if g >= 0]) for k in range(ncand)]
    find("gain", longest)
    opened = [s for s in range(ncand) if res.tc[s]]
    assert opened == [gain.index(max(gain))], "the plane that was read is not the one with the largest gain"
    high2 = last["upper"][3::4]
    for name in ("lo", "hi", "lower", "upper"):
        find(name + "2", last[name])
    after = where["upper2"][1] + 4 * ncand - 1
    find("frontier2", outside(high2, members), 1)
    return {"token": i, "pool": pool, "members": members, "q": ref.ev.q[i].tolist(), "k": [ref.ev.k[j].tolist() for j in pool], "bias": [int(c.bias[i, j]) for j in pool],
            "low_bits": c.a.DB, "first": first, "last": last, "opened": opened[0], "gain": gain, "true": [int(v) for v in scores(ref.ev.q[i], ref.ev.k[pool], c.bias[i, pool], 0)],
            "registers": where, "record": [int(x) for x in sent[turn]], "previous": int(sent[turn - 1][-1])}


def claim_film(run: Run, ref: Reference, cores: dict) -> dict:
    """The claim of token 6 on its way: the record out of the producer, through the queue, into the checker, the bounds once more, the verdict,
    and the payload rows it opens."""
    c, i, core, pins, P = ref.c, TOKEN, cores["checker"], run.seen["pins"], PATH
    size, turn, res = st.sizes(c.a, c.ncls), ref.asked.index(i), ref.result[i]
    sent = pins.fires(P + "pw_tvalid", P + "pw_tready").reshape(-1, size["witness"])
    took = pins.fires(P + "sw_tvalid", P + "sw_tready").reshape(-1, size["witness"])
    words = [int(v) for v in pins.when(P + "pw_tdata", sent[turn])]
    assert words == [int(v) for v in pins.when(P + "sw_tdata", took[turn])] == st.pack_witness(c.a, to_witness(0, 0, i, ref.R[i], res, c.a.DB))
    again = ref.bound_sums(i, res.tq, res.tc)
    begin, end = int(took[turn][-1]), int(took[turn + 1][0])
    low = core.find(again["lower"], begin, end)
    high = core.find(again["upper"], begin, end)
    verdict = grants(run, ref, core)[turn]
    reads = pins.cycle[pins[P + "pb_en"] == 1]
    reads = [int(x) for x in reads if begin < x < end]
    at = [int(v) // 4 for v in pins.when(P + "pb_addr", reads)]
    got = [int(v) for v in pins.when(P + "pb_dout", [x + 1 for x in reads])]
    rows = []
    for k in range(0, len(reads), size["payload_row"]):
        j = at[k] // size["payload_row"] % c.a.N
        words_j = got[k:k + size["payload_row"]]
        assert words_j == st.pack_payload_row(c.a, ref.ev, j), "the row that was read is not the one that was written"
        rows.append({"token": j, "cycle": reads[k:k + size["payload_row"]], "address": at[k:k + size["payload_row"]], "words": words_j,
                     "payload": ref.ev.P[j].tolist()})
    assert [r["token"] for r in rows] == ref.members[i], "the checker has read rows that were not granted"
    level = {int(x): int(v) for x, v in zip(pins.cycle, pins[P + "shell.occ_witness"])}
    return {"token": i, "members": ref.members[i], "pool": ref.pool[i], "slots": [int(s) for s in res.members], "sent": [int(x) for x in sent[turn]],
            "taken": [int(x) for x in took[turn]], "words": words, "waiting": [level[int(x)] for x in sent[turn]], "bounds": again,
            "registers": {"lower": list(low), "upper": list(high)}, "verdict": verdict, "rows": rows}


def grants(run: Run, ref: Reference, core: Core) -> list[int]:
    """The clock in which each claim gets its verdict: a counter of the checker goes up by one behind every record."""
    P, size = PATH, st.sizes(ref.c.a, ref.c.ncls)["witness"]
    took = run.seen["pins"].fires(P + "sw_tvalid", P + "sw_tready").reshape(-1, size)
    n = len(ref.asked)
    for name, (bits, v) in core.columns.items():
        up = [int(core.cycle[k + 1]) for k in np.flatnonzero(np.diff(v) == 1) if core.cycle[k + 1] > took[0][-1]]
        if len(up) >= n and int(v[core.cycle.searchsorted(took[0][0])]) == 0 and len(np.flatnonzero(np.diff(v[core.cycle.searchsorted(took[0][0]):]))) == n \
                and all(int(took[k][-1]) < up[k] < int(took[k + 1][0]) for k in range(n)):
            return up[:n]
    raise LookupError("no register counts the verdicts")


def commit_film(run: Run, ref: Reference, cores: dict) -> dict:
    """The shadow state of the digit, claim by claim, then the correction, the five conditions and the output packet."""
    from accord.graph_int import dest_message
    from accord.arith import rne_div, rne_shift
    c, core, pins, P = ref.c, cores["checker"], run.seen["pins"], PATH
    size = st.sizes(c.a, c.ncls)
    took = pins.fires(P + "sw_tvalid", P + "sw_tready").reshape(-1, size["witness"])
    verdicts, sums, pool = grants(run, ref, core), [], np.zeros(c.a.DM, dtype=np.int64)
    for k, i in enumerate(ref.asked):
        message = dest_message(c, i, ref.members[i], ref.ev.P)
        pool = pool + message
        # the last product of the message: the even channels, one relation behind the other
        run_ = []
        for r in range(c.a.DM // 2):
            total = 0
            for j in ref.members[i]:
                mult, acc = int(c.gate[i, j]) << int(c.kappa[i, j]), 0
                for w in range(3):
                    acc += int(c.Bmat[int(c.beta[i, j])][2 * r, 8 * w:8 * w + 8] @ ref.ev.P[j][8 * w:8 * w + 8])
                    total += int(rne_shift(acc * mult, c.s_msg)) if w == 2 else 0
                    run_.append(total)
        reg, begin = core.find(run_, verdicts[k], int(took[k + 1][-1]) + 40)
        sums.append({"token": i, "verdict": verdicts[k], "begin": begin, "end": begin + len(run_) - 1, "register": reg, "message": message.tolist(), "pool": pool.tolist()})
    active = np.maximum(rne_div(pool, c.a.N), 0)
    head, value = [], []
    for b in range(c.ncls):
        t = 0
        for w in range(3):
            t += int(c.Wg[b, 8 * w:8 * w + 8] @ active[8 * w:8 * w + 8])
            head.append(t)
            value.append(int(rne_shift(t, c.s_out)))
    after = int(took[len(ref.asked)][-1])
    reg_sum, at_sum = core.find(head, after)
    reg_dz, at_dz = core.find(value, after)
    for step in range(1, 9):
        try:
            reg_i, at_i = core.find(range(1, c.a.N), after, at_sum, step=step)
            break
        except LookupError:
            continue
    out = pins.fires(P + "co_tvalid", P + "co_tready")
    words = [int(v) for v in pins.when(P + "co_tdata", out)]
    dz = value[2::3]
    assert [signed(w, 32) for w in words[2:]] == [int(a) + b for a, b in zip(ref.z, dz)], "the visible logits are not z_B plus the correction"
    flags = {name: bool(words[1] >> b & 1) for b, name in enumerate(st.FLAG_NAMES)}
    return {"claims": sums, "end": [int(x) for x in took[len(ref.asked)]], "admission": [at_i - step, step], "active": active.tolist(), "head": {"cycle": at_sum, "sums": head, "register": reg_sum},
            "correction": {"cycle": at_dz, "values": value, "register": reg_dz}, "range": int(c.out_range), "base": [int(v) for v in ref.z], "dz": dz,
            "out": [[int(x), w] for x, w in zip(out, words)], "flags": flags, "age": run.age[0], "limit": int(c.t_max)}


def journey(run: Run, ref: Reference, cores: dict) -> dict:
    """The whole way of the digit: when every pixel comes in, when every place of every map is ready, when each token, each claim, each row and
    each word of the result goes where."""
    c, pins, flow, P = ref.c, run.seen["pins"], run.seen["flow"], PATH
    size = st.sizes(c.a, c.ncls)
    enter = pins.fires(TOP + "s_img_tvalid", TOP + "s_img_tready")
    pixels = flow.fires(ENGINE + "stage0.s_valid", ENGINE + "stage0.s_ready")
    maps = []
    for i, m in enumerate(ref.maps):
        channels, side = np.asarray(m).shape[0], np.asarray(m).shape[1]
        beats = flow.fires(f"{ENGINE}stage{i}.m_valid", f"{ENGINE}stage{i}.m_ready").reshape(side * side, -1)
        maps.append({"side": side, "channels": channels, "ready": [int(x) for x in beats[:, -1]], "energy": energy(m)})
    lattice = pins.fires(TOP + "frame_tvalid")
    evidence = pins.fires(P + "pe_tvalid", P + "pe_tready")
    checker_evidence = pins.fires(P + "se_tvalid", P + "se_tready")
    stored = pins.cycle[pins[P + "pa_en"] == 1]
    base = pins.fires(TOP + "base_tvalid", TOP + "base_tready")
    sent = pins.fires(P + "pw_tvalid", P + "pw_tready").reshape(-1, size["witness"])
    took = pins.fires(P + "sw_tvalid", P + "sw_tready").reshape(-1, size["witness"])
    reads = pins.cycle[pins[P + "pb_en"] == 1]
    row_of = [int(v) // 4 // size["payload_row"] % c.a.N for v in pins.when(P + "pb_addr", reads)]
    out = pins.fires(P + "co_tvalid", P + "co_tready")
    verdicts = grants(run, ref, cores["checker"])
    claims, behind = [], int(base[-1])
    for k, i in enumerate(ref.asked):
        a, _ = cores["producer"].find(ref.bound_sums(i, 0, [0] * c.a.NCAND)["lo"], behind, int(sent[k][0])), None
        res = ref.result[i]
        L, U = bounds(ref.ev.q[i], ref.ev.k[ref.pool[i]], c.bias[i, ref.pool[i]], res.tq, res.tc, c.a.DB, c.sigma)
        claims.append({"token": i, "members": ref.members[i], "begins": a[1], "sent": [int(sent[k][0]), int(sent[k][-1])], "taken": [int(took[k][0]), int(took[k][-1])],
                       "verdict": verdicts[k], "planes": int(res.tq) + int(sum(res.tc)), "lower": [int(v) for v in L], "upper": [int(v) for v in U],
                       "slots": [int(s) for s in res.members]})
        behind = int(sent[k][-1])
    n = size["payload_row"]
    dz = [int(v) for v in np.asarray(run.results[0]["z"], dtype=np.int64) - ref.z]
    picture = ["".join(f"{int(v):02x}" for v in row.reshape(-1)) for row in run.net.images[IMAGE]]
    return {"image": IMAGE, "label": int(run.net.labels[IMAGE]), "picture": picture, "enter": runs(enter), "pixels": runs(pixels), "maps": maps, "sample": list(SAMPLE), "token": TOKEN,
            "lattice": [int(lattice[1 + 32 * i + 31]) for i in range(c.a.N)],
            "trunk": [[int(evidence[1 + c.a.DS * i]), int(stored[n * i + n - 1])] for i in range(c.a.N)],
            "evidence": [int(checker_evidence[0]), int(checker_evidence[-1])], "base": [int(x) for x in base], "logits": [int(v) for v in ref.z],
            "claims": claims, "end": [int(sent[-1][0]), int(sent[-1][-1]), int(took[-1][0]), int(took[-1][-1])],
            "rows": [[row_of[k], int(reads[k]), int(reads[k + n - 1])] for k in range(0, len(reads), n)], "out": [int(x) for x in out], "dz": dz,
            "exit_margin": int(c.theta_exit), "age": run.age[0]}


def wires(run: Run, ref: Reference) -> dict:
    """Every word that goes from one part of the accelerator to the next while the digit is in it, for the viewer of the page: per stream the
    clocks in which a word is taken, those in which one waits, and the words."""
    pins, flow, P, c = run.seen["pins"], run.seen["flow"], PATH, ref.c
    size = st.sizes(c.a, c.ncls)
    out = []

    def add(name: str, what: str, layer: str, seen: Seen, valid: str, ready: str | None, word: str, wide: int, **more) -> None:
        taken = seen.fires(valid, ready)
        waits = [] if ready is None else seen.cycle[(seen[valid] == 1) & (seen[ready] == 0)]
        digits = (wide + 3) // 4
        gaps, last = [], 0
        for first, n in zip(*[iter(runs(taken))] * 2):          # each run as the distance to the end of the one before, and its length
            gaps += [first - last, n]
            last = first + n
        out.append({"name": name, "what": what, "layer": layer, "digits": digits, "at": gaps, "waits": runs(waits),
                    "words": "".join(f"{int(v):0{digits}x}" for v in seen.when(word, taken)), **more})
    add("image", "header, then the pixels, four bytes in a word", "base", pins, TOP + "s_img_tvalid", TOP + "s_img_tready", TOP + "s_img_tdata", 32, kind="image")
    add("pixels", "into stage 0, a pixel in a word, every colour less 128", "base", flow, ENGINE + "stage0.s_valid", ENGINE + "stage0.s_ready", ENGINE + "stage0.s_data", 24,
        kind="map", channels=3, side=32, lanes=3, bits=8, signed=True)
    widths = [(6, 2), (5, 1), (4, 2), (4, 1), (3, 1), (3, 1), (8, 1)]
    for i, ((bits, lanes), m) in enumerate(zip(widths, ref.maps)):
        m = np.asarray(m)
        s = f"{ENGINE}stage{i}."
        add(f"stage {i}", "its map, " + (f"to stage {i + 1}" if i < 6 else "the lattice, to the head"), "base", flow, s + "m_valid", s + "m_ready", s + "m_data", bits * lanes,
            kind="map", channels=int(m.shape[0]), side=int(m.shape[1]), lanes=lanes, bits=bits, signed=i == 6)
        words, digits = out[-1]["words"], out[-1]["digits"]
        values = [v for k in range(0, len(words), digits) for v in fields(int(words[k:k + digits], 16), bits, lanes, i == 6)]
        assert values == m.transpose(1, 2, 0).reshape(-1).tolist(), f"the words of stage {i} are not the map of the integer model"
    add("lattice", "the tokens and a copy of the logits, to the tap", "fast", pins, TOP + "frame_tvalid", None, TOP + "frame_tdata", 32, kind="frame")
    add("tap", "the same, taken by the producer, with the number of the frame", "fast", pins, P + "sf_tvalid", P + "sf_tready", P + "sf_tdata", 32, kind="tapped")
    add("payload in", "written into the payload buffer", "fast", pins, P + "pa_en", None, P + "pa_din", 32, kind="rows")
    add("evidence", "q and k of every token, from the producer", "fast", pins, P + "pe_tvalid", P + "pe_tready", P + "pe_tdata", 32, kind="evidence")
    add("claims", "witness records, from the producer", "fast", pins, P + "pw_tvalid", P + "pw_tready", P + "pw_tdata", 32, kind="records")
    add("base logits", "header and ten logits, from the base engine", "base", pins, TOP + "base_tvalid", TOP + "base_tready", TOP + "base_tdata", 32, kind="logits")
    add("logits taken", "by the checker", "trust", pins, P + "sb_tvalid", P + "sb_tready", P + "sb_tdata", 32, kind="logits")
    add("evidence taken", "by the checker", "trust", pins, P + "se_tvalid", P + "se_tready", P + "se_tdata", 32, kind="evidence")
    add("claims taken", "by the checker", "trust", pins, P + "sw_tvalid", P + "sw_tready", P + "sw_tdata", 32, kind="records")
    reads = pins.cycle[pins[P + "pb_en"] == 1]
    out.append({"name": "payload out", "what": "read for a granted claim; the word comes a clock later", "layer": "trust", "digits": 8, "at": [], "waits": [], "kind": "read",
                "words": "".join(f"{int(v):08x}" for v in pins.when(P + "pb_dout", reads + 1)), "address": [int(v) // 4 for v in pins.when(P + "pb_addr", reads)]})
    last = 0
    for first, n in zip(*[iter(runs(reads))] * 2):
        out[-1]["at"] += [first - last, n]
        last = first + n
    add("result", "header, flags and ten logits, to the PS", "trust", pins, P + "co_tvalid", P + "co_tready", P + "co_tdata", 32, kind="result")
    assert len(out[-1]["words"]) == 8 * size["out"]
    return {"end": int(pins.fires(P + "co_tvalid", P + "co_tready")[-1]) + 60, "row": size["payload_row"], "streams": out}


# ---------------------------------------------------------------------------------------- other runs
def stream(net: Digits) -> dict:
    """Six digits back to back: when each stage works on which of them."""
    images = list(SIX)
    assert all(int(np.argmax(net.logits[k])) == int(net.labels[k]) for k in images), "digits the network reads correctly were wanted"
    groups = {"flow": FLOW[:35], "pins": PINS[:8]}
    run = Run(net, images, groups, {g: [(0, 200000)] for g in groups})
    reference = net.board().driver()                            # the integer reference behind the same calls
    reference.start()
    for got, want in zip(run.results, reference.classify(net.images[images])):
        assert list(got["z"]) == list(want["z"]) and got["flags"] == want["flags"], "a result is not the one of the integer reference"
    flow, n = run.seen["flow"], len(images)
    stages = []
    for i in range(7):
        took = flow.fires(f"{ENGINE}stage{i}.s_valid", f"{ENGINE}stage{i}.s_ready").reshape(n, -1)
        gave = flow.fires(f"{ENGINE}stage{i}.m_valid", f"{ENGINE}stage{i}.m_ready").reshape(n, -1)
        stages.append([[int(a[0]), int(b[-1])] for a, b in zip(took, gave)])
    lanes: dict = {}
    for what, f, a, b in run.timeline:
        if what in ("image", "trunk", "certification", "base packet", "output packet"):
            lanes.setdefault(what, {}).setdefault(f, []).append([int(a), int(b)])
    spans = lambda what: [[min(x[0] for x in lanes[what][f]), max(x[1] for x in lanes[what][f])] if f in lanes.get(what, {}) else None for f in range(n)]     # noqa: E731
    checked = [[int(a), int(b)] for what, f, a, b in run.timeline if what == "record checked"]
    pictures = [["".join(f"{int(v):02x}" for v in row.reshape(-1)) for row in net.images[k]] for k in images]
    return {"images": images, "pictures": pictures, "labels": [int(net.labels[k]) for k in images], "answers": [int(np.argmax(r["z"])) for r in run.results],
            "exits": [bool(r["exit"]) for r in run.results], "stages": stages, "image": spans("image"), "trunk": spans("trunk"),
            "certification": spans("certification"), "base": spans("base packet"), "out": spans("output packet"), "checked": checked, "ages": run.age}


def deadline(net: Digits) -> dict:
    """The same digit with a producer that never starts: the frame leaves with the result of the base network before the deadline."""
    groups = {"pins": PINS}
    run = Run(net, [IMAGE], groups, {"pins": [(0, 90000)]}, producer=False)
    pins, P = run.seen["pins"], PATH
    r = run.results[0]
    assert not r["commit"] and not r["deadline_ok"] and list(r["z"]) == [int(v) for v in net.logits[IMAGE]], "without a producer the base result was expected"
    late = pins.cycle[pins[P + "expired"] == 1]
    age = pins[P + "shell.deadline_timer.elapsed"]
    out = pins.fires(P + "co_tvalid", P + "co_tready")
    base = pins.fires(TOP + "base_tvalid", TOP + "base_tready")
    at = lambda x: int(age[pins.at[int(x)]])                                          # noqa: E731
    c = net.contract
    return {"limit": int(c.t_max), "age_when_expired": at(late[0]), "expired": [int(late[0]), int(late[-1])], "entered": int(pins.fires(TOP + "s_img_tvalid", TOP + "s_img_tready")[0]),
            "base": [int(base[0]), int(base[-1])], "out": [int(x) for x in out], "words": [int(v) for v in pins.when(P + "co_tdata", out)], "in_system": run.age[0],
            "ages": [[int(x), at(x)] for x in range(0, int(out[-1]) + 40, 400)]}


def forged(net: Digits, ref: Reference) -> dict:
    """The gate alone, with a producer played from here: the frame of the digit once as it was, and once with one neighbour exchanged in the
    claim of token 6 and a digest that fits."""
    c, a, size, i = net.contract, net.contract.a, st.sizes(net.contract.a, net.contract.ncls), TOKEN
    registers = Core.of((net.rtl / "accord_checker_hls.v").read_text())
    inside = "gate_tb.checker_ip.hls.PBI_accord_checker_hls_i0.Datapath_i."
    pins = [f"gate_tb.{x}" for x in ("sw_tvalid", "sw_tready", "sw_tdata", "pb_en", "pb_addr", "co_tvalid", "co_tready", "co_tdata")]
    groups = {"gate": pins, "core": [inside + name for name, _ in registers]}
    CACHE.mkdir(parents=True, exist_ok=True)
    source = CACHE / "clock_gate_observer.v"
    source.write_text(observer(groups, "gate_tb"))
    place = build(c, "gate", net.rtl, extra=(source,)).parent
    set_windows(place, {g: [(0, 60000)] for g in groups})
    board = GateRtl(c, gen=net.rtl, extra=(source,))
    res = ref.result[i]
    rival = max((s for s in range(a.NCAND) if s not in res.members), key=lambda s: ref.bound_sums(i, res.tq, res.tc)["upper"][4 * s + 3])
    honest, shown = [int(s) for s in res.members], []
    for fid, members in enumerate((honest, [honest[0], rival])):
        steps = board.rows({st.payload_at(a, fid, j) + w: x for j in range(a.N) for w, x in enumerate(tagged(a, ref, j, fid))})
        steps += board.packet(board.EVIDENCE, [st.head_word(a, fid, 0), *st.pack_evidence(a, ref.ev)[1:]])
        for d in ref.asked:
            r = ref.result[d]
            w = to_witness(fid, 0, d, ref.R[d], r, a.DB)
            if d == i:
                w = make_witness(fid, 0, d, ref.R[d], r_claim=w.r_claim, members=tuple(members), qmask=w.qmask, cmask=w.cmask, tie_claim=False, rescue=False)
                words = st.pack_witness(a, w)
            steps += board.packet(board.WITNESS, st.pack_witness(a, w))
        steps += board.packet(board.WITNESS, st.end_record(a, fid, 0))
        out = np.zeros(size["out"], dtype=np.uint32)
        board.receive(out)
        board.send(0, st.pack_base(a, fid, 0, ref.z))
        board.script(steps)
        board.wait(2)
        shown.append({"members": [ref.pool[i][s] for s in members], "slots": members, "words": words, "result": st.unpack_out(a, [int(x) for x in out])})
        board.run(200)
    counts = board.checker.read_array("counters", st.CC_COUNT)
    reasons = dict(zip(st.REASONS, counts[st.CC["reason0"]:]))
    board.close()
    gate, core = Seen(place / "clock_gate.txt", pins), Core(Seen(place / "clock_core.txt", groups["core"]), [(inside + n, b) for n, b in registers])
    took = gate.fires("gate_tb.sw_tvalid", "gate_tb.sw_tready").reshape(2, -1, size["witness"])
    reads = gate.cycle[gate["gate_tb.pb_en"] == 1]
    low, high = (ref.bound_sums(i, res.tq, res.tc)[k] for k in ("lower", "upper"))
    assert reasons["closure"] == 1 and reasons["ok"] == 2 * len(ref.asked) - 1, "exactly the forged claim was meant to be refused"
    turn = ref.asked.index(i)
    for f, x in enumerate(shown):
        mine, next_ = took[f][turn], int(took[f][turn + 1][0])
        x["taken"] = [int(v) for v in mine]
        x["bounds"] = [list(core.find(low, int(mine[-1]), next_)), list(core.find(high, int(mine[-1]), next_))]
        x["reads"] = [int(v) for v in reads if mine[-1] < v < next_]
        x["next"] = next_
        z = x.pop("result")
        x.update(commit=z["commit"], z=[int(v) for v in z["z"]])
    # without its neighbours token 6 adds nothing to the shadow state; the fifteen others do
    from accord.graph_int import correction, dest_message
    others = np.array([dest_message(c, d, ref.members[d], ref.ev.P) if d in ref.members and d != i else np.zeros(a.DM, dtype=np.int64) for d in range(a.N)])
    assert shown[1]["commit"] and shown[1]["z"] == [int(p) + int(q) for p, q in zip(ref.z, correction(c, others))], "the frame was meant to lose one message"
    k = honest.index(next(s for s in honest if s not in shown[1]["slots"]))
    return {"token": i, "pool": ref.pool[i], "claims": shown, "lower": low[3::4], "upper": high[3::4], "exchanged": [k, honest[k], rival], "reasons": reasons, "base": [int(v) for v in ref.z]}


def tagged(a, ref: Reference, j: int, frame: int) -> list[int]:
    """The payload row of token j with the tags of this frame."""
    words = st.pack_payload_row(a, ref.ev, j)
    words[-1] = (words[-1] & 0xFFFF) | (frame << 16)
    return words


def recordings(quiet: bool = False) -> dict[str, dict]:
    """Every film's data, recorded now."""
    net = Digits()
    run, ref, cores = digit(net)
    out = {"journey": journey(run, ref, cores), "window": window(run, ref), "neuron": neuron(run, ref), "queue": queue(run, ref), "vote": vote(run, ref),
           "trunk": trunk_film(run, ref, cores), "bounds": bounds_film(run, ref, cores), "claim": claim_film(run, ref, cores), "commit": commit_film(run, ref, cores),
           "wires": wires(run, ref), "forged": forged(net, ref), "stream": stream(net), "deadline": deadline(net)}
    return {name: json.loads(json.dumps(d)) for name, d in out.items()}


def text(d: dict) -> str:
    return "{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(v, separators=(', ', ': '))}" for k, v in d.items()) + "\n}\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true", help="replace the files in docs/clock/data")
    a = ap.parse_args(argv)
    changed = []
    for name, d in recordings().items():
        path, new = DATA / f"{name}.json", text(d)
        if a.write:
            DATA.mkdir(exist_ok=True)
            path.write_text(new, encoding="utf-8")
            print(f"wrote {path.relative_to(ROOT)}, {len(new) / 1024:.0f} KB")
        elif not path.is_file() or path.read_text(encoding="utf-8") != new:
            changed.append(name)
    if changed:
        print("different from docs/clock/data: " + ", ".join(changed))
    elif not a.write:
        print("PASS every recording is the one in docs/clock/data")
    return 1 if changed else 0


if __name__ == "__main__":
    raise SystemExit(main())
