"""The Stable Base Engine as RTL, from the integer tables of ``accord.sbe``.

    python -m accord.engine --tables tables.npz --out build/sbe        an engine for these tables
    python -m accord.engine --random 7 --classes 10 --out build/sbe    random weights with calibrated activations, for tests
    python -m accord.engine --report                                   folding, cycles and memories of the layout

It writes ``accord_sbe.v``, which joins one ``accord_sbe_stage`` per convolution, the front and the head with the folding
below, and the memory files they read. The stages are written by hand (hw/rtl/accord_sbe_*.v) in the manner of a FINN
dataflow engine: a sliding window, a folded matrix-vector unit and an activation per layer, joined by streams.

The folding decides cycles and multipliers. It was chosen for the frame interval of the paper (31.0k cycles) and its base
latency (30.8k): the slowest stage takes 20,736 cycles, and the logits are ready about as long after a frame's first pixel as
the paper reports.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import sbe

ROOT = Path(__file__).resolve().parents[1]
MB, BB = sbe.MULT_BITS, 47


@dataclass(frozen=True)
class Fold:
    """G weights for each of PE output channels per cycle; R activations per cycle leave through a queue of 2**queue beats. Where the
    memories and the products go: block RAM and DSP blocks, or LUTs."""
    g: int
    pe: int
    r: int = 1
    queue: int = 5
    bram_lines: bool = True
    bram_weights: bool = True
    dsp: bool = False


# one entry per stage of accord.model.spec.SBESpec
FOLDING = (
    Fold(3, 12, r=2, queue=5, bram_lines=False, bram_weights=False, dsp=True),
    Fold(2, 16, queue=6, bram_weights=False, dsp=True),
    Fold(4, 32, r=2, queue=6),
    Fold(24, 4, dsp=True),
    Fold(10, 16, queue=6),
    Fold(40, 4),
    Fold(16, 8),
)


@dataclass(frozen=True)
class Plan:
    """One stage of an engine with everything its instance needs."""
    index: int
    side: int
    cin: int
    cout: int
    stride: int
    ba: int
    signed: bool
    bw: int
    sparse: bool
    lo: int
    hi: int
    shift: int
    pin: int
    fold: Fold

    @property
    def simd(self) -> int:
        return self.fold.g * (4 if self.sparse else 1)

    @property
    def sf(self) -> int:
        return 9 * self.cin // self.simd

    @property
    def nf(self) -> int:
        return self.cout // self.fold.pe

    @property
    def bo(self) -> int:
        return 8 if self.lo < 0 else int(self.hi).bit_length()

    @property
    def cycles(self) -> int:
        """Cycles of one frame when nothing holds the stage back."""
        return (self.side // self.stride) ** 2 * self.sf * self.nf

    @property
    def multipliers(self) -> int:
        return self.fold.g * self.fold.pe

    @property
    def weight_shape(self) -> tuple[int, int]:
        """(words, bits) of the weight memory."""
        return self.sf * self.nf, self.multipliers * (self.bw + (2 if self.sparse else 0))

    @property
    def line_shape(self) -> tuple[int, int]:
        cf = self.cin // self.simd
        return 4 * self.side * (1 << math.ceil(math.log2(cf))), self.simd * self.ba

    def check(self) -> None:
        f = self.fold
        bad = [m for ok, m in (
            (self.cin % self.simd == 0, "SIMD does not divide the input channels"),
            (self.cout % f.pe == 0, "PE does not divide the output channels"),
            (self.simd % self.pin == 0, "a word is not a whole number of input beats"),
            (f.pe % f.r == 0 and self.cout % f.r == 0, "R does not divide PE"),
            (f.pe // f.r <= self.sf, "the results of a fold take longer to go out than a fold takes"),
            ((f.r << f.queue) >= 2 * f.pe, "the output queue holds less than two folds"),
            (self.side % 4 == 0 and self.side <= 32, "the side of the map")) if not ok]
        if bad:
            raise ValueError(f"stage {self.index}: " + "; ".join(bad))


def plan(t: sbe.SBETables, folding=FOLDING) -> list[Plan]:
    out, side, ba, signed, pin = [], t.side, 8, True, 3
    for i, (s, f) in enumerate(zip(t.stages, folding, strict=True)):
        p = Plan(i, side, s.shape[1], s.shape[0], s.stride, ba, signed, s.w_bits, s.sparse, s.lo, s.hi, s.shift, pin, f)
        p.check()
        out.append(p)
        side, ba, signed, pin = side // s.stride, p.bo, s.lo < 0, f.r
    return out


def head_parallel(classes: int) -> int:
    """Classes the head works on at once: a divisor that needs at most four steps per channel."""
    return next(h for h in range(1, classes + 1) if classes % h == 0 and classes // h <= 4)


# ---------------------------------------------------------------------------------------- memory files
def _hex(words, bits: int) -> str:
    d = (bits + 3) // 4
    return "\n".join(f"{w:0{d}x}" for w in words) + "\n"


def _join(fields, bits: int) -> int:
    word = 0
    for v in reversed(fields):
        word = (word << bits) | (int(v) & ((1 << bits) - 1))
    return word


def weight_words(p: Plan, w: np.ndarray) -> list[int]:
    """The weight memory: fold by fold, row and column of the window, word of the position; in a word PE x G fields, a weight
    in the lower bits and above it the channel it belongs to within its group of four."""
    g, pe, cf = p.fold.g, p.fold.pe, p.cin // p.simd
    bits = p.bw + (2 if p.sparse else 0)
    words = []
    if p.sparse:
        grouped = w.reshape(p.cout, p.cin // 4, 4, 3, 3)
        pos = np.argmax(grouped != 0, axis=2)                                       # 0 where a group has no weight
        val = np.take_along_axis(grouped, pos[:, :, None], axis=2)[:, :, 0]
        entry = (pos << p.bw) | (val & ((1 << p.bw) - 1))                           # (out, group, 3, 3)
    else:
        entry = w & ((1 << p.bw) - 1)
    for n in range(p.nf):
        block = entry[n * pe:(n + 1) * pe]
        for ky in range(3):
            for kx in range(3):
                for c in range(cf):
                    words.append(_join(block[:, c * g:(c + 1) * g, ky, kx].reshape(-1), bits))
    return words


def requant_words(p: Plan, s: sbe.ConvTable) -> list[int]:
    fields = [(int(m) << BB) | (int(b) & ((1 << BB) - 1)) for m, b in zip(s.mult, s.bias)]
    r = p.fold.r
    return [_join(fields[i:i + r], MB + BB) for i in range(0, len(fields), r)]


def head_words(t: sbe.SBETables, hpe: int) -> list[int]:
    ncls, d = t.head.shape
    return [_join(t.head[h * hpe:(h + 1) * hpe, i], t.head_bits) for i in range(d) for h in range(ncls // hpe)]


# ---------------------------------------------------------------------------------------- the engine
def verilog(t: sbe.SBETables, plans: list[Plan], name: str) -> str:
    ncls, d = t.head.shape
    hpe, last = head_parallel(ncls), plans[-1]
    n = (last.side // last.stride) ** 2
    img = t.side * t.side * 3 // 4
    lit = lambda v: f"-47'sd{-v}" if v < 0 else f"47'sd{v}"                          # noqa: E731
    o = [f"// Generated by accord/engine.py: the Stable Base Engine ({name}).",
         f"// {t.dense_parameters():,} dense-equivalent parameters at {t.bits_per_parameter():.2f} stored bits, {sum(p.multipliers for p in plans)} multipliers in the",
         f"// convolutions; the slowest stage takes {max(p.cycles for p in plans):,} cycles per frame.",
         "`timescale 1ns / 1ps", "module accord_sbe (", "    input  wire        clk,", "    input  wire        rst_n,",
         f"    input  wire [31:0] s_img_tdata,         // header, {img} words of pixels", "    input  wire        s_img_tvalid,",
         "    output wire        s_img_tready,", "    output wire [31:0] m_frame_tdata,       // for the producer IP: header, lattice, logits; it is not held back",
         "    output wire        m_frame_tlast,", "    output wire        m_frame_tvalid,",
         "    output wire [31:0] m_base_tdata,        // for the checker IP: header, logits", "    output wire        m_base_tlast,",
         "    output wire        m_base_tvalid,", "    input  wire        m_base_tready", ");",
         "    wire [31:0] head_in, head_out;", "    wire        head_in_v, head_in_r, head_out_v, head_out_r, unused_last;", "    wire [3:0]  unused_level;",
         "    accord_axis_fifo #(.AW(2), .DW(32)) names (",
         "        .clk(clk), .rst_n(rst_n), .s_axis_tdata(head_in), .s_axis_tlast(1'b0), .s_axis_tvalid(head_in_v), .s_axis_tready(head_in_r),",
         "        .m_axis_tdata(head_out), .m_axis_tlast(unused_last), .m_axis_tvalid(head_out_v), .m_axis_tready(head_out_r), .occupancy(unused_level));",
         "    wire [23:0] d0;", "    wire        v0, r0;",
         f"    accord_sbe_input #(.WORDS({img})) front (", "        .clk(clk), .rst_n(rst_n), .s_tdata(s_img_tdata), .s_tvalid(s_img_tvalid), .s_tready(s_img_tready),",
         "        .head(head_in), .head_valid(head_in_v), .head_ready(head_in_r), .m_data(d0), .m_valid(v0), .m_ready(r0));"]
    for p in plans:
        i, f = p.index, p.fold
        o += [f"    wire [{f.r * p.bo - 1}:0] d{i + 1};", f"    wire       v{i + 1}, r{i + 1};",
              f"    accord_sbe_stage #(                          // {p.cin} x {p.side} x {p.side} -> {p.cout} x {p.side // p.stride} x {p.side // p.stride}, "
              f"{p.multipliers} multipliers, {p.cycles:,} cycles",
              f"        .HI({p.side}), .CI({p.cin}), .CO({p.cout}), .STRIDE({p.stride}), .BA({p.ba}), .SA({int(p.signed)}), .BW({p.bw}), .SPARSE({int(p.sparse)}),",
              f"        .G({f.g}), .PE({f.pe}), .BO({p.bo}), .LO({p.lo}), .UP({p.hi}), .PIN({p.pin}), .R({f.r}), .QAW({f.queue}), .SHIFT({p.shift}),",
              f"        .BRAM_LINES({int(f.bram_lines)}), .BRAM_WEIGHTS({int(f.bram_weights)}), .DSP({int(f.dsp)}), .WEIGHTS(\"sbe_w{i}.mem\"), .REQUANT(\"sbe_q{i}.mem\")",
              f"    ) stage{i} (.clk(clk), .rst_n(rst_n), .s_data(d{i}), .s_valid(v{i}), .s_ready(r{i}), .m_data(d{i + 1}), .m_valid(v{i + 1}), .m_ready(r{i + 1}));"]
    k = len(plans)
    pm, pb, ps = t.pool
    o += [f"    accord_sbe_head #(.N({n}), .D({d}), .NCLS({ncls}), .HPE({hpe}), .BW({t.head_bits}), .PM({pm}), .PS({ps}), .PB({lit(pb)}), .ZM({t.head_mult}), .ZS({t.head_shift}),",
          f"        .ZB({lit(int(t.head_bias))}), .QAW({max(4, math.ceil(math.log2(ncls + 1)))}), .WEIGHTS(\"sbe_head.mem\")) back (",
          f"        .clk(clk), .rst_n(rst_n), .head(head_out), .head_valid(head_out_v), .head_ready(head_out_r), .s_data(d{k}), .s_valid(v{k}), .s_ready(r{k}),",
          "        .m_frame_tdata(m_frame_tdata), .m_frame_tlast(m_frame_tlast), .m_frame_tvalid(m_frame_tvalid),",
          "        .m_base_tdata(m_base_tdata), .m_base_tlast(m_base_tlast), .m_base_tvalid(m_base_tvalid), .m_base_tready(m_base_tready));",
          "endmodule", ""]
    return "\n".join(o)


def write(t: sbe.SBETables, out: Path, name: str, folding=FOLDING) -> list[Plan]:
    sbe.check(t)
    plans = plan(t, folding)
    out.mkdir(parents=True, exist_ok=True)
    for p, s in zip(plans, t.stages):
        (out / f"sbe_w{p.index}.mem").write_text(_hex(weight_words(p, s.weight), p.weight_shape[1]))
        (out / f"sbe_q{p.index}.mem").write_text(_hex(requant_words(p, s), p.fold.r * (MB + BB)))
    hpe = head_parallel(t.head.shape[0])
    (out / "sbe_head.mem").write_text(_hex(head_words(t, hpe), hpe * t.head_bits))
    (out / "accord_sbe.v").write_text(verilog(t, plans, name))
    return plans


# ---------------------------------------------------------------------------------------- figures of a layout
def latency(plans: list[Plan], classes: int, pipe: int = 16) -> tuple[int, int]:
    """(cycles to the last logit, frame interval) of a frame that finds the engine empty, position by position: a position
    begins when the one before it is done and the last pixel of its window is there. A model; the RTL is counted in hw/sbe/run.py."""
    side = plans[0].side
    arrive = [[1 + (y * side + x) * 3 // 4 for x in range(side)] for y in range(side)]
    for p in plans:
        t, out = 0, []
        for y in range(p.side // p.stride):
            row = []
            for x in range(p.side // p.stride):
                iy, ix = min(y * p.stride + 1, p.side - 1), min(x * p.stride + 1, p.side - 1)
                t = max(t, arrive[iy][ix] + 4) + p.sf * p.nf
                row.append(t + pipe + p.fold.pe // p.fold.r)
            out.append(row)
        arrive = out
    return arrive[-1][-1] + classes // head_parallel(classes) + classes + 20, max(p.cycles for p in plans)


def report(plans: list[Plan], classes: int) -> str:
    rows = ["stage  map            layer                 G x PE  multipliers  cycles   weights (words x bits)   lines (words x bits)"]
    for p in plans:
        rows.append(f"{p.index:5}  {p.cin:3} x {p.side:2} x {p.side:2}  {p.cout:3} ch, stride {p.stride}, q{p.bw}  {p.fold.g:4} x {p.fold.pe:2}  {p.multipliers:11}  {p.cycles:6,}  "
                    f"{p.weight_shape[0]:6} x {p.weight_shape[1]:4}          {p.line_shape[0]:4} x {p.line_shape[1]:3}")
    lat, ii = latency(plans, classes)
    rows.append(f"{sum(p.multipliers for p in plans)} multipliers; a frame every {ii:,} cycles; logits after about {lat:,} cycles (model)")
    return "\n".join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--tables", type=Path, help="integer tables (accord.sbe.SBETables.to_npz)")
    src.add_argument("--random", type=int, metavar="SEED", help="random tables with calibrated activations")
    ap.add_argument("--classes", type=int, default=10)
    ap.add_argument("--out", type=Path, default=ROOT / "build" / "sbe")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args(argv)
    from .sbe_random import random_tables
    t = sbe.SBETables.from_npz(a.tables) if a.tables else random_tables(a.random or 0, classes=a.classes)
    if a.report:
        print(report(plan(t), t.head.shape[0]))
        print(f"{t.dense_parameters():,} dense-equivalent parameters, {t.bits_per_parameter():.3f} stored bits per parameter")
        return 0
    plans = write(t, a.out, a.tables.name if a.tables else f"random tables, seed {a.random or 0}")
    t.to_npz(a.out / "tables.npz")
    print(report(plans, t.head.shape[0]))
    print(json.dumps({"out": str(a.out), "classes": t.head.shape[0]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
