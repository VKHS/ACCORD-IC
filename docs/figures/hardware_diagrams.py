"""Block diagrams of the hardware: the overlay of the Ultra96-V2, the accelerator inside it, the base engine and one of its
stages, the tap, the shell, and one call of the PS. Drawn by make_diagrams.py.

Block names, ports, addresses, sizes and foldings are read from the code (accord.shell, accord.engine, accord.ultra96, accord.rtl);
cycles, cells and proofs from ledger/rtl_path.json, ultra96_overlay.json, rtl_synth.json and rtl_formal.json. The cycles are cycles
of simulated RTL and the cells a Yosys estimate; neither is a measurement on a board. Last comes how the energy of a frame is measured there: its marks are
those of the simulated overlay (data/marks.json), its power is drawn.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from svgkit import ARROW, C, F_BODY, F_SMALL, INK, MUTED, SVG, W, text_width

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "hw" / "synth"))
SUB = dict(size=F_SMALL, color=MUTED)
TINY = dict(size=12.0, color=MUTED)
MONO = dict(size=12.0, color=MUTED, mono=True)


def book(name: str) -> dict:
    return json.loads((ROOT / "ledger" / f"{name}.json").read_text(encoding="utf-8"))


def ram(b: dict) -> str:
    n = b["bram36"] + b["bram18"] / 2
    return f"{n:g} BRAM"


def cells(b: dict, dsp: bool = True) -> str:
    return f"{b['lut']:,} LUT · {b['ff']:,} FF" + (f" · {b['dsp']} DSP" if dsp and b["dsp"] else "") + (f" · {ram(b)}" if b["bram36"] + b["bram18"] else "")


def whole(design: str = "digits") -> dict:
    import run as synth
    return synth.whole(book("rtl_synth"), design)


# ======================================================================================= the overlay
def fig_ultra96_overlay() -> SVG:
    from accord import rtl, ultra96 as u
    sim = book("ultra96_overlay")["scenarios"]
    smoke, burst = sim["smoke"], sim["burst"]
    n_exit, n_work = (smoke[k]["for_the_ps"]["median"] for k in ("exit_frames", "relation_frames"))
    s = SVG(W, 742, "The overlay of the Ultra96-V2: what the PS does and what the PL does",
            "Left the processing system of the Zynq UltraScale+ ZU3EG: a Python program calls the driver, which programs a DMA and reads "
            "counters; images and results lie in the DDR4 memory. Right the programmable logic, one module, accord_ultra96, "
            "with one clock of 200 MHz: the bridge from the PS to the registers, the DMA with an image channel and a result "
            "channel, and the accelerator with the base engine and the relation path. Two AXI connections join the "
            "two sides: M_AXI_HPM0_FPD for control and S_AXI_HP0_FPD for data. Below, the address map and what a simulated "
            "run from port to port gives.")
    s.region(10, 10, 300, 470, "ps_bg", "PS", note="Cortex-A53, PYNQ Linux")
    s.box(24, 48, 272, 74, "your program", [("drv = Ultra96(folder).driver()", MONO), ("drv.classify(images)", MONO)], kind="white", size=F_SMALL)
    d = s.box(24, 138, 272, 108, "accord/driver.py", [("numbers the frames, sizes a burst,", SUB), ("starts the IPs once, starts two DMA", SUB),
                                                      ("transfers per burst, reads counters", SUB), ("and the probe", SUB)], kind="ps", size=F_SMALL)
    b = s.box(24, 262, 272, 70, "accord/ultra96.py", [("DMA channels, register windows,", SUB), ("buffers both sides see", SUB)], kind="ps", size=F_SMALL)
    m = s.box(24, 372, 272, 94, "DDR4", [("images in: header, 768 words", SUB), ("results out: header, flags, logits", SUB)], kind="white", size=F_SMALL)
    s.line([(160, 122), (160, 138)], color=ARROW["ps"])
    s.line([d["b"], b["t"]], color=ARROW["ps"])
    s.line([(96, 332), (96, 372)], color=ARROW["ps"], tail=True)

    s.region(420, 10, 530, 470, "note", "PL: accord_ultra96", note="one clock, 200 MHz (target)")
    br = s.box(436, 48, 148, 74, "bridge", [("AXI4 to", SUB), ("AXI4-Lite", SUB)], kind="ps", size=F_SMALL)
    dma = s.box(436, 372, 148, 94, "DMA", [("images: read", SUB), ("results: write", SUB), ("bursts ≤ 16 beats", TINY)], kind="ps", size=F_SMALL)
    s.region(604, 48, 332, 418, "base_bg", "accelerator", note="accord_system")
    eng = s.box(618, 86, 304, 92, "Stable Base Engine", [("seven convolutions and a classifier,", SUB), ("image in, lattice H on the way,", SUB), ("base logits z_B at the end", SUB)],
                kind="base", size=F_SMALL)
    pr = s.box(618, 206, 304, 82, "producer IP · speculative", [("trunk, exit test, proposal, CA-ARCS:", SUB), ("claims, evidence, payload rows", SUB)], kind="spec", size=F_SMALL)
    ck = s.box(618, 316, 304, 98, "checker IP · trusted", [("recomputes every claim, grants, replays,", SUB), ("commits once per frame; at the", SUB), ("deadline the base logits leave", SUB)],
               kind="trust", size=F_SMALL)
    s.box(618, 426, 304, 30, None, [("shell: queues, payload buffer, timer, probe", dict(size=12.5, color=MUTED))], kind="white", size=F_SMALL)
    s.line([(690, 178), (690, 206)], color=ARROW["base"])
    s.label(682, 197, "H", anchor="end", color=INK, bg_fill="#F7F7F7")
    s.line([(690, 288), (690, 316)], color=ARROW["spec"])
    s.label(682, 307, "claims", anchor="end", color=INK, bg_fill="#F7F7F7")
    s.line([(922, 132), (930, 132), (930, 365), (922, 365)], color=ARROW["base"])
    s.label(898, 302, "z_B", color=INK, bg_fill="#F7F7F7")
    # between the two sides
    s.line([(296, 297), (366, 297), (366, 85), br["l"]], color=ARROW["ps"], sw=1.8, tail=True)
    s.label(365, 74, "M_AXI_HPM0_FPD", color=INK, size=12, mono=True)
    s.label(365, 106, "32 bits, registers", size=12)
    s.line([m["r"], dma["l"]], color=ARROW["ps"], sw=1.8, tail=True)
    s.label(365, 408, "S_AXI_HP0_FPD", color=INK, size=12, mono=True)
    s.label(365, 440, "64 bits, memory", size=12)
    s.line([(584, 72), (604, 72)], color=ARROW["ps"])
    s.line([(510, 122), (510, 372)], color=ARROW["ps"])
    s.label(510, 250, "registers", size=12)
    s.line([(584, 392), (596, 392), (596, 132), (618, 132)], color=ARROW["base"], sw=1.8)
    s.line([(618, 395), (608, 395), (608, 446), (584, 446)], color=ARROW["trust"], sw=1.8)
    # below: addresses, a run
    s.region(10, 494, 462, 238, "ps_bg", "What the PS can address")
    rows = [("0xA000_0000", "probe", "ages, queue levels, histogram"), (f"0xA000_0{rtl.PRODUCER:03X}", "producer IP", "start, scheduler, slack, counters"),
            (f"0xA000_0{rtl.CHECKER:03X}", "checker IP", "start, packets per burst, counters"), (f"0xA000_{u.DMA:04X}", "DMA, images", "address, length, status"),
            (f"0xA000_{u.DMA + 0x30:04X}", "DMA, results", "address, length, status")]
    for k, (at, name, what) in enumerate(rows):
        y = 540 + k * 30
        s.rect(24, y - 4, 434, 26, kind="white", rx=3, sw=1.0)
        s.text(32, y + 13, at, size=12, mono=True, within=(24, 128))
        s.text(130, y + 13, name, size=12, bold=True, within=(126, 220))
        s.text(232, y + 13, what, size=11, color=MUTED, within=(226, 458))
    s.text(24, 710, "It has no port to the payload buffer, and there is no register that grants.", size=12, color=MUTED)
    s.region(484, 494, 466, 238, "trust_bg", "A run from port to port", note="simulated RTL, not a board")
    total = whole()
    rows = [("one image that exits, call to result", f"{n_exit:,.0f} cycles"), ("one image with relation work (median)", f"{n_work:,.0f} cycles"),
            (f"{burst['frames']} images in one call, per image", f"{burst['cycles_per_frame']:,.0f} cycles"), ("the same at 200 MHz", f"{burst['frames_per_second_at_200_mhz']:,.0f} images/s"),
            ("words that differ from the integer reference", "0")]
    for k, (what, n) in enumerate(rows):
        y = 540 + k * 30
        s.rect(498, y - 4, 438, 26, kind="white", rx=3, sw=1.0)
        s.text(506, y + 13, what, size=12.5, within=(498, 800))
        s.text(928, y + 13, n, size=12.5, bold=True, anchor="end")
    s.text(498, 706, f"Cells (Yosys, no place and route): {total['lut']:,} of 70,560 LUT,", size=12, color=MUTED)
    s.text(498, 722, f"{total['dsp']} of 360 DSP, {total['bram36'] + total['bram18'] / 2:g} of 216 block RAMs of the ZU3EG.", size=12, color=MUTED)
    return s


# ======================================================================================= the accelerator
def fig_accelerator() -> SVG:
    P, S = book("rtl_path"), book("rtl_synth")
    im, st, load = P["complete_accelerator"]["images"], P["complete_accelerator"]["stream"], P["contracts"]["load"]["load"]
    pl, sh = S["pl"]["digits"], S["shell"]["digits"]["blocks"]
    s = SVG(W, 824, "The accelerator by trust layer (hw/rtl/accord_system.v)",
            "The base path at the top: images enter the Stable Base Engine, whose base logits go through the Base FIFO to the checker "
            "IP. The speculative layer in the middle: the frame tap takes the lattice while the engine computes it, the "
            "producer IP writes payload rows into the payload buffer and sends evidence and witness records through two "
            "queues. The trusted layer at the bottom: the checker IP takes base packets, evidence and records, reads granted "
            "rows, and is the only one that writes the output stream; the deadline timer counts the age of every frame. "
            "Each block carries what it takes in the simulated RTL and its cells as Yosys estimates them.")
    med = lambda k: im["stages"][k]["median"]                                                  # noqa: E731
    s.region(10, 10, 940, 202, "base_bg", "BASE PATH", note="never held back by anything below it")
    s.box(24, 84, 116, 74, "images", [("from the DMA", SUB)], kind="white", size=F_SMALL)
    e = pl["engine"]["total"]
    s.box(170, 48, 520, 146, None, [], kind="base")
    s.text(430, 69, "Stable Base Engine", size=F_BODY, bold=True, anchor="middle")
    from accord.demo import Digits
    from accord.engine import plan
    plans = plan(Digits().tables)
    for k, p in enumerate(plans):
        x = 182 + k * 71.5
        s.rect(x, 80, 66, 52, kind="white", rx=4, sw=1.0)
        s.text(x + 33, 97, f"{p.cout}", size=13, bold=True, anchor="middle")
        s.text(x + 33, 111, f"{p.side // p.stride} × {p.side // p.stride}", size=11, color=MUTED, anchor="middle")
        s.text(x + 33, 125, f"q{p.bw}", size=11, color=MUTED, anchor="middle")
        if k:
            s.line([(x - 6, 106), (x, 106)], color=ARROW["base"], sw=1.2)
    s.text(430, 150, f"z_B ready {im['base_logits_ready']['median']:,.0f} cycles after the image began; a new image every {book('base_engine')['classes']['10']['interval'][0]:,}", size=12.5, anchor="middle")
    s.text(430, 168, f"the lattice leaves token by token from cycle {im['first_lattice_word']['median']:,.0f} on", size=12.5, anchor="middle")
    s.text(430, 186, cells(e), size=11.5, color=MUTED, mono=True, anchor="middle")
    fifo = s.box(724, 48, 212, 62, "Base FIFO", [("4 packets, strict priority", SUB)], kind="base", size=F_SMALL)
    out = s.box(724, 132, 212, 62, "output queue", [("4 packets, to the DMA", SUB)], kind="base", size=F_SMALL)
    s.line([(140, 121), (170, 121)], color=ARROW["base"])
    s.line([(690, 79), fifo["l"]], color=ARROW["base"])
    s.label(706, 70, "z_B", color=INK, bg_fill="#F7F7F7", size=12)

    s.region(10, 248, 940, 246, "spec_bg", "SPECULATIVE")
    s.text(212, 270, "nothing it does is visible, nothing it leaves undone holds a frame up", size=F_SMALL, color=MUTED, within=(200, 684))
    tap = s.box(24, 286, 186, 88, "frame tap", [("listens; always ready;", SUB), ("a frame whole or not", SUB), (cells(sh["frame_tap"]), dict(size=11, color=MUTED, mono=True))], kind="spec", size=F_SMALL)
    pr = s.box(246, 286, 420, 194, None, [], kind="spec")
    s.text(456, 307, "producer IP (HLS)", size=F_BODY, bold=True, anchor="middle")
    steps = [("integer trunk: q10 words, q8 payload", f"ends {med('trunk'):,.0f} after z_B"), ("exit test and request rule, R_i", ""), ("proposal from q6 codes (NRE)", ""),
             ("CA-ARCS: planes until the set closes", f"{im['stages']['per record']['median']:,.0f} at q6, up to {im['stages']['per record']['max']:,}"),
             ("a claim per destination, an end record", "")]
    for k, (a, n) in enumerate(steps):
        y = 316 + k * 27
        s.rect(258, y, 396, 23, kind="white", rx=3, sw=0.9)
        s.text(266, y + 16, a, size=12.5)
        if n:
            s.text(646, y + 16, n, size=12, color=MUTED, anchor="end")
    s.text(456, 470, cells(pl["ips"]["producer"]), size=11.5, color=MUTED, mono=True, anchor="middle")
    ev = s.box(724, 286, 212, 46, "evidence queue", [("4 packets of score words", TINY)], kind="spec", size=F_SMALL)
    wi = s.box(724, 340, 212, 46, "witness queue", [("32 records", TINY)], kind="spec", size=F_SMALL)
    pay = s.box(724, 396, 212, 84, "payload buffer", [("q8 rows of 4 frames, each", TINY), ("with frame, epoch, owner, CRC;", TINY), ("the producer cannot read back", TINY)], kind="spec", size=F_SMALL)
    s.line([(240, 194), (240, 231), (186, 231), (186, 286)], color=ARROW["base"])
    s.label(248, 235, "the lattice while the engine computes it, a copy of z_B last", anchor="start", color=INK, bg_fill="#FFFFFF", size=12.5)
    s.line([tap["r"], (246, tap["cy"])], color=ARROW["spec"])
    for q in (ev, wi, pay):
        s.line([(666, q["cy"]), q["l"]], color=ARROW["spec"])

    s.line([(10, 508), (950, 508)], color=ARROW["err"], sw=1.8, dash="8 5", head=False)
    s.label(24, 512, "permission boundary: a claim is not a grant", anchor="start", color=ARROW["err"], bold=True, size=12.5)

    s.region(10, 526, 940, 236, "trust_bg", "TRUSTED GATE")
    s.text(212, 548, "the only writer of the output; one Commit per frame", size=F_SMALL, color=MUTED, within=(200, 680))
    s.box(262, 562, 674, 186, None, [], kind="trust")
    s.text(599, 584, "checker IP (HLS)", size=F_BODY, bold=True, anchor="middle")
    left = [("frame number, epoch, age of the frame", ""), ("exit test and request rule again, from its own z_B", ""), ("bounds, closure, order of ties, from the evidence", ""),
            ("grant, into its Graph Commit Table", "")]
    right = [("reads the granted rows, checks their tags", ""), ("messages and correction in shadow state", ""), ("output range, deadline once more", ""), ("Commit: z_B + Δz_G, or z_B", "")]
    for col, x in ((left, 274), (right, 604)):
        for k, (a, _) in enumerate(col):
            y = 594 + k * 27
            s.rect(x, y, 320, 23, kind="white", rx=3, sw=0.9)
            s.text(x + 8, y + 16, a, size=12.5, within=(x, x + 320))
    s.text(599, 717, f"an exit leaves {im['exit_frames']['median'] - im['base_logits_ready']['median']:,.0f} cycles after z_B; after the last claim {med('after the end record'):,.0f} (median)", size=12.5, anchor="middle")
    s.text(599, 738, cells(pl["ips"]["checker"]), size=11.5, color=MUTED, mono=True, anchor="middle")
    ti = s.box(24, 562, 176, 104, "deadline timer", [("one counter per frame,", TINY), ("from the header of its", TINY), ("image on; T_max 80,000", TINY), (cells(sh["deadline_timer"]), dict(size=11, color=MUTED, mono=True))],
               kind="trust", size=F_SMALL)
    s.box(24, 678, 176, 70, "probe", [("ages, levels, histogram,", TINY), ("read by the PS", TINY)], kind="white", size=F_SMALL)
    s.line([ti["r"], (262, ti["cy"])], color=ARROW["trust"])
    s.label(230, ti["cy"] - 8, "expired", size=11.5, color=INK, bg_fill="#F1FAF8")
    s.line([(186, 562), (186, 440), (246, 440)], color=ARROW["trust"], dash="5 4")
    s.label(178, 436, "how many frames", size=11.5, color=INK, bg_fill="#FFF8F0", anchor="end")
    s.label(178, 451, "have left", size=11.5, color=INK, bg_fill="#FFF8F0", anchor="end")
    # from the queues and the buffer down to the checker, along the right side
    s.line([(936, 79), (944, 79), (944, 540), (900, 540), (900, 562)], color=ARROW["base"])
    s.label(872, 556, "z_B", size=12, color=INK, bg_fill="#F1FAF8")
    for q, x in ((ev, 700), (wi, 712)):
        s.line([(724, q["cy"] + 12), (x, q["cy"] + 12), (x, 562)], color=ARROW["spec"])
    s.line([(830, 480), (830, 562)], color=ARROW["trust"], sw=1.8, dash="5 4")
    s.label(822, 498, "granted rows", anchor="end", size=12, color=INK)
    s.line([(690, 562), (690, 236), (708, 236), (708, 163), out["l"]], color=ARROW["trust"], sw=1.8)
    s.box(10, 772, 940, 46, None,
          [(f"Cycles: {im['stages']['base engine']['n']} digits that ask for relations, on the simulated RTL (medians); back to back a digit leaves every {st['mean_interval']:,.0f} cycles. At the", TINY),
           (f"paper's sizes and load a frame that does not exit leaves {load['at_the_papers_interval']['in_system']['median']:,.0f} cycles after its z_B (median). Cells: Yosys, no place and route.", TINY)],
          kind="note", align="left", size=F_SMALL)
    return s


# ======================================================================================= the base engine
def fig_base_engine() -> SVG:
    """The seven stages side by side: what each maps, how it is folded, how long it takes, what it takes on the chip."""
    from accord.demo import Digits
    from accord.engine import head_parallel, latency, plan
    from accord.model.spec import SBESpec
    t = Digits().tables
    plans, st = plan(t), book("rtl_synth")["pl"]["load"]["engine"]["stages"]
    spec, paper = SBESpec(), book("paper_reported")["config"]
    P = book("rtl_path")["complete_accelerator"]["images"]
    s = SVG(W, 742, "The Stable Base Engine: seven folded convolutions and a classifier",
            "The seven convolution stages from left to right with their maps, weights and folding, and the head. Under each stage a bar "
            "with the cycles it needs for one image, against the frame interval the paper reports, and the cells Yosys counts. "
            "All stages work on an image at the same time; the last one gives the lattice token by token, the head pools it "
            "and gives the logits.")
    s.text(24, 30, "Layout: 3 × 3 convolutions, one weight kept of every four neighbouring input channels, except in the first", size=F_BODY, bold=True)
    X0, CW = 146, 101
    rows = [("in", lambda p: f"{p.cin} × {p.side} × {p.side}"), ("out", lambda p: f"{p.cout} × {p.side // p.stride} × {p.side // p.stride}"), ("stride", lambda p: str(p.stride)),
            ("weights", lambda p: f"{p.bw} bits" + (" + 2" if p.sparse else "")), ("activations", lambda p: f"{p.bo} bits" + (" signed" if p.lo < 0 else "")),
            ("parameters", lambda p: f"{spec.conv_params()[p.index]:,}")]
    fold = [("weights × channels", lambda p: f"{p.fold.g} × {p.fold.pe}"), ("multipliers", lambda p: str(p.multipliers)), ("built from", lambda p: "DSP" if p.fold.dsp else "LUT"),
            ("weight memory", lambda p: f"{p.weight_shape[0]} × {p.weight_shape[1]}")]
    for k, p in enumerate(plans):
        x = X0 + k * CW
        s.box(x, 44, CW - 8, 30, f"stage {k}", kind="base", size=F_SMALL)
        if k:
            s.line([(x - 8, 59), (x, 59)], color=ARROW["base"], sw=1.2)
        for r, (_, f) in enumerate(rows):
            s.text(x + (CW - 8) / 2, 98 + r * 21, f(p), size=12, anchor="middle")
        for r, (_, f) in enumerate(fold):
            s.text(x + (CW - 8) / 2, 262 + r * 21, f(p), size=12, anchor="middle")
    for r, (name, _) in enumerate(rows):
        s.text(24, 98 + r * 21, name, size=12.5, color=MUTED)
    s.text(24, 238, "Folding: every cycle a stage multiplies this many weights for each of so many output channels", size=F_BODY, bold=True)
    for r, (name, _) in enumerate(fold):
        s.text(24, 262 + r * 21, name, size=12.5, color=MUTED)
    # the bars
    top, tall, full = 392, 150, 32000
    s.text(24, 372, "Cycles per image", size=F_BODY, bold=True)
    y = lambda c: top + tall - tall * c / full                                                 # noqa: E731
    for v in (0, 10000, 20000, 30000):
        s.line([(X0 - 10, y(v)), (X0 + 7 * CW, y(v))], color="#D9D9D9", sw=1.0, head=False)
        s.text(X0 - 16, y(v) + 4, f"{v:,}", size=11.5, anchor="end", color=MUTED)
    ii = paper["ii_cycles"]["optimized"]
    s.line([(X0 - 10, y(ii)), (X0 + 7 * CW, y(ii))], color=ARROW["ink"], sw=1.4, dash="7 4", head=False)
    s.label(X0 + 7 * CW - 4, y(ii) - 6, f"frame interval the paper reports: {ii:,}", anchor="end", size=12, color=INK)
    for k, p in enumerate(plans):
        x = X0 + k * CW + 14
        s.rect(x, y(p.cycles), CW - 36, top + tall - y(p.cycles), kind="base", rx=2, sw=1.0)
        s.text(x + (CW - 36) / 2, y(p.cycles) - 5, f"{p.cycles:,}", size=12, anchor="middle", bold=True)
        c = st[f"stage{k}"]
        s.text(x + (CW - 36) / 2, top + tall + 20, f"{c['lut']:,}", size=12, anchor="middle")
        s.text(x + (CW - 36) / 2, top + tall + 38, f"{c['dsp']}", size=12, anchor="middle")
        s.text(x + (CW - 36) / 2, top + tall + 56, f"{c['bram36'] + c['bram18'] / 2:g}", size=12, anchor="middle")
    for r, name in enumerate(("LUT (Yosys)", "DSP blocks", "block RAM, 36 Kb")):
        s.text(24, top + tall + 20 + r * 18, name, size=12.5, color=MUTED)
    lat, _ = latency(plans, 10)
    e = book("rtl_synth")["pl"]["load"]["engine"]["total"]
    own = book("paper_reported")["table4_ownership"]["optimized"]["base_sbe_tokenizer_fifo"]
    s.box(24, 616, 446, 116, "At the end", [(f"head: sums over the 16 tokens, a q8 activation, {spec.head_params():,} weights", TINY), (f"of {spec.head_w_bits} bits for 100 classes, {head_parallel(100)} classes at a time", TINY),
                                           (f"z_B ready {P['base_logits_ready']['median']:,.0f} cycles after an image began (simulated RTL);", TINY),
                                           (f"the paper reports {paper['latency_budget_kcycles']['optimized']['base_ready']:.1f}k on the board", TINY)],
          kind="base", size=F_SMALL, align="left")
    s.box(484, 616, 466, 116, "In all, with 100 classes", [(f"{spec.param_count():,} dense-equivalent parameters at {spec.bits_per_param():.2f} stored bits", TINY),
                                                         (f"paper: {paper['sbe']['dense_equivalent_params_m']}M at {paper['sbe']['storage_equivalent_bits']} bits", TINY),
                                                         (f"{e['lut'] / 1000:.1f}k LUT, {e['ff'] / 1000:.1f}k FF, {e['dsp']} DSP, {e['bram36'] + e['bram18'] / 2:g} block RAMs (Yosys estimate)", TINY),
                                                         (f"paper: {own[0]}k, {own[1]}k, {own[2]}, {own[3]} after routing, tokenizer and FIFO included", TINY)],
          kind="note", size=F_SMALL, align="left")
    return s


# ======================================================================================= one stage
def fig_engine_stage() -> SVG:
    """accord_sbe_stage.v with the numbers of stage 2."""
    from accord.demo import Digits
    from accord.engine import BB, MB, plan
    p = plan(Digits().tables)[2]
    g, pe, simd = p.fold.g, p.fold.pe, p.simd
    s = SVG(W, 636, f"One stage of the base engine (hw/rtl/accord_sbe_stage.v), with the numbers of stage {p.index}",
            "The datapath of a convolution stage from left to right: activations of the stage before are gathered into words and "
            "written into a memory of four lines of the input map; a window controller waits until the last position of a "
            "3 by 3 window is there and reads its nine positions word by word; for every kept weight a selector takes one of "
            "four neighbouring input channels; multipliers, an adder tree and an accumulator per output channel give the "
            "sums; a multiplication, an addition and a shift turn each sum into an activation, which waits in the output "
            "queue. A fold begins only when the queue has a place for its results.")
    s.region(10, 10, 940, 394, "base_bg", f"accord_sbe_stage · stage {p.index}: {p.cin} × {p.side} × {p.side} in, {p.cout} × {p.side // p.stride} × {p.side // p.stride} out")
    ga = s.box(24, 60, 150, 84, "gather", [(f"{'an activation' if p.pin == 1 else f'{p.pin} activations'} of", TINY), (f"{p.ba} bits a beat into", TINY), (f"words of {simd}", TINY)], kind="white", size=F_SMALL)
    ln = s.box(204, 60, 168, 84, "four lines", [("of the input map;", TINY), (f"block RAM, {p.line_shape[0]} × {p.line_shape[1]}", TINY), ("a line is free early", TINY)], kind="base", size=F_SMALL)
    wi = s.box(204, 176, 168, 96, "window", [("waits for the last input", TINY), ("position it needs, then", TINY), (f"{p.nf} folds of {p.sf} steps", TINY), ("zeros outside the map", TINY)], kind="white", size=F_SMALL)
    wr = s.box(204, 304, 168, 80, "weights", [(f"block RAM, {p.weight_shape[0]} × {p.weight_shape[1]}", TINY), (f"{p.bw} bits and a position", TINY), ("of 2 bits each", TINY)], kind="con", size=F_SMALL)
    s.line([(0, 102), ga["l"]], color=ARROW["base"])
    s.line([ga["r"], ln["l"]], color=ARROW["base"])
    s.line([(270, 176), (270, 144)], color=ARROW["base"])
    s.label(262, 164, "address", anchor="end", size=11.5, bg_fill="#F7F7F7")
    s.line([(306, 144), (306, 176)], color=ARROW["base"], dash="4 3")
    s.label(314, 164, "is it there?", anchor="start", size=11.5, bg_fill="#F7F7F7")
    s.line([wi["b"], wr["t"]], color=ARROW["base"])
    # one processing element
    s.rect(404, 52, 300, 336, kind="white", rx=8, sw=1.4)
    for k in (2, 1):
        s.rect(404 + 0, 52, 300, 336, rx=8, sw=1.0, fill="none", stroke="#BDBDBD")
    s.text(416, 74, f"one of {pe} output channels", size=F_SMALL, bold=True)
    for k in range(g):
        y = 88 + k * 52
        s.box(418, y, 74, 42, "1 of 4", kind="base", size=12, pad=4)
        s.box(516, y, 48, 42, "×", kind="base", size=16, pad=4)
        s.line([(372, 110), (396, 110), (396, y + 14), (418, y + 14)], color=ARROW["base"], sw=1.1)
        s.line([(372, 344), (388, 344), (388, y + 30), (418, y + 30)], color=ARROW["con"], sw=1.1)
        s.line([(492, y + 21), (516, y + 21)], color=ARROW["base"], sw=1.2)
        s.line([(564, y + 21), (590, y + 21)], color=ARROW["base"], sw=1.2)
    s.box(590, 88, 34, 198, None, [("+", dict(size=18, bold=True))], kind="base", pad=4)
    ac = s.box(642, 160, 52, 54, "Σ", [("18 bits", dict(size=10.5, color=MUTED))], kind="base", size=16, pad=3)
    s.line([(624, 187), (642, 187)], color=ARROW["base"], sw=1.2)
    s.text(418, 318, f"{g} weights a cycle, each stands for four", size=12, color=MUTED)
    s.text(418, 335, "neighbouring input channels and names", size=12, color=MUTED)
    s.text(418, 352, f"the one it takes: {g * pe} products a cycle, in", size=12, color=MUTED)
    s.text(418, 369, "DSP blocks or in LUTs, stage by stage", size=12, color=MUTED)
    rq = s.box(730, 90, 206, 118, "to activations", [("(sum · M + B) >> S, clamped,", TINY), (f"M {MB}, B {BB} bits a channel;", TINY), ("the batch normalisation and", TINY), ("the scales are in M and B", TINY)], kind="base", size=F_SMALL)
    qu = s.box(730, 240, 206, 84, "output queue", [(f"{p.fold.r << p.fold.queue} activations of {p.bo} bits;", TINY), ("a fold begins only when its", TINY), ("results have a place here", TINY)], kind="base", size=F_SMALL)
    s.line([ac["r"], (712, 187), (712, 149), rq["l"]], color=ARROW["base"])
    s.line([rq["b"], qu["t"]], color=ARROW["base"])
    s.line([qu["r"], (958, qu["cy"])], color=ARROW["base"])
    s.text(730, 350, "to the next stage", size=12, color=MUTED)
    s.line([(730, 306), (716, 306), (716, 396), (190, 396), (190, 224), wi["l"]], color=ARROW["base"], dash="4 3")
    s.label(300, 400, "places in the queue", size=11.5, bg_fill="#F7F7F7")
    # below
    s.region(10, 412, 462, 214, "note", "Why one of four")
    s.box(24, 448, 434, 78, None, [("The paper's engine has 0.84M dense-equivalent parameters at 1.44", TINY), ("stored bits, less than any of its q3–q6 weights has. Here a group of", TINY),
                                   ("four input channels shares one weight: b bits and two for its", TINY), ("position make (b + 2) / 4 bits per parameter, 1.44 on average.", TINY)], kind="white", align="left", size=F_SMALL)
    import numpy as np
    demo = [(3, "-"), (0, ""), (0, ""), (0, "")]
    x0 = 44
    for k, (v, lab) in enumerate((("a₀", ""), ("a₁", ""), ("a₂", ""), ("a₃", ""))):
        s.rect(x0 + k * 46, 544, 40, 28, kind="base" if k != 2 else "con", rx=3, sw=1.2)
        s.text(x0 + k * 46 + 20, 563, v, size=13, anchor="middle")
    s.text(x0, 596, "four activations; the weight says 2", size=12, color=MUTED)
    s.line([(x0 + 2 * 46 + 20, 544), (x0 + 2 * 46 + 20, 536), (262, 536), (262, 558), (276, 558)], color=ARROW["con"], sw=1.2)
    s.box(276, 542, 172, 32, None, [("a₂ × w, one product", dict(size=12.5))], kind="base")
    s.region(484, 412, 466, 214, "note", "How the stages keep step")
    s.box(498, 448, 438, 166, None,
          [("Nothing stops a fold once it has begun; there is no enable to route", TINY), ("through the datapath. A stage holds back only the stage before it,", TINY),
           ("by not taking its activations.", TINY), ("", dict(size=5)),
           ("A position begins as soon as the lower right corner of its window", TINY), ("has come, so all seven stages work on an image at once, and the", TINY),
           ("first token of the lattice leaves while stage 2 still computes.", TINY), ("", dict(size=5)),
           (f"Cycles per image: {p.side // p.stride}² positions × {p.nf} folds × {p.sf} steps = {p.cycles:,}", dict(size=11.5, bold=True))], kind="white", align="left", size=F_SMALL)
    return s


# ======================================================================================= the tap
def fig_frame_tap() -> SVG:
    from accord import shell
    from accord.demo import Digits
    P = shell.parameters(Digits().contract, True)
    words, cap = P["FRAME_WORDS"], (1 << P["AW_FRAME"]) + 1
    c = book("rtl_path")["complete_accelerator"]["catch_up"]
    s = SVG(W, 560, "The frame tap: how the speculative layer listens to the base engine (hw/rtl/accord_frame_tap.v)",
            "The base engine puts the lattice of a frame on a stream while it computes. The tap is always ready. With the header "
            "word it decides once whether all words of the frame fit into its queue; then it takes the frame whole, or "
            "passes it over whole and counts it. Behind the header the producer gets the number of the frame, those passed "
            "over included, so that it stays in step. A frame that was passed over leaves the gate with its base logits.")
    s.region(10, 10, 940, 300, "spec_bg", "accord_frame_tap", note=f"{cap:,} words, {cap // words} frames")
    en = s.box(24, 92, 150, 108, "base engine", [("header, 512 words of", TINY), ("lattice, the logits;", TINY), ("it never looks at ready", dict(size=11, color=MUTED))], kind="base", size=F_SMALL)
    de = s.decision(214, 86, 216, 120, "room for all?", [(f"at the header, once:"), (f"no more than {cap - words:,}"), ("words waiting")], kind="spec")
    qu = s.box(482, 60, 200, 76, "words", [(f"queue of {cap:,} words", TINY), ("nothing of a taken frame is lost", dict(size=11, color=MUTED))], kind="spec", size=F_SMALL)
    nu = s.box(482, 156, 200, 62, "numbers", [("how many frames came before", dict(size=11, color=MUTED))], kind="spec", size=F_SMALL)
    pr = s.box(760, 92, 176, 108, "producer IP", [("header, number, lattice,", TINY), ("logits; takes them when", TINY), ("it has time", TINY)], kind="spec", size=F_SMALL)
    s.line([en["r"], (214, 146)], color=ARROW["base"], sw=1.8)
    s.label(194, 80, "ready = 1", size=12, color=INK, bg_fill="#FFF8F0", bold=True)
    s.line([(430, 146), (456, 146), (456, 98), qu["l"]], color=ARROW["spec"], sw=1.8)
    s.line([(456, 146), (456, 187), nu["l"]], color=ARROW["spec"])
    s.label(454, 90, "yes", size=12.5, color=INK, bg_fill="#FFF8F0", anchor="end")
    s.line([qu["r"], (716, 98), (716, 130), (760, 130)], color=ARROW["spec"], sw=1.8)
    s.line([nu["r"], (716, 187), (716, 162), (760, 162)], color=ARROW["spec"])
    ov = s.box(214, 246, 468, 50, None, [("no: passed over as a whole and counted; the probe shows the count", dict(size=12.5))], kind="err")
    s.line([(322, 206), (322, 246)], color=ARROW["err"])
    # what follows
    s.box(10, 326, 306, 124, "Proved for every input", [("the stream of the engine is never held back;", TINY), ("a frame is taken whole or not at all; the", TINY),
                                                        ("header goes out first, then the number", TINY), ("(3-induction; hw/formal)", TINY)], kind="trust", size=F_SMALL)
    s.box(327, 326, 306, 124, "Read from the netlist", [("the output that says ready to the base", TINY), ("engine depends on no input at all: there is", TINY), ("no path from the speculative layer to the", TINY),
                                                        ("base path (the cone check of hw/formal)", TINY)], kind="trust", size=F_SMALL)
    s.box(644, 326, 306, 124, "Tried on the RTL", [(f"{c['images_before_the_start']} images before the producer was started: all", TINY), (f"left with their base logits, the last after {c['largest_age']:,}", dict(size=11.5, color=MUTED)),
                                                   (f"of {c['t_max']:,} cycles; {c['lattices_passed_over']} lattices passed over. Then", TINY), ("it was in step at once", TINY)], kind="white", size=F_SMALL)
    s.box(10, 464, 940, 86, None,
          [("Theorem 1 of the paper needs a base engine that is never back-pressured. A queue in front of the producer is not enough for that: a producer that", TINY),
           ("stops fills any queue. The tap makes the choice explicit: a producer that is too slow loses its own work and nothing else.", TINY),
           ("", dict(size=5)),
           ("When the PS plays the base engine (hw/rtl/accord_path.v alone) it has a DMA channel of its own for these packets, and the tap holds it back instead.", TINY)],
          kind="note", align="left", size=F_SMALL)
    return s


# ======================================================================================= one call
def fig_ps_call() -> SVG:
    from accord import stream as st
    from accord.demo import Digits
    from accord.shell import image_words
    c = Digits().contract
    sim, P = book("ultra96_overlay")["scenarios"], book("rtl_path")["complete_accelerator"]["images"]
    out = st.sizes(c.a, c.ncls)["out"]
    s = SVG(W, 816, "One call of the driver: software on the PS, hardware in the PL",
            "Sequence of drv.classify(images) with F images. The driver packs every image behind a header with frame ID and "
            "epoch into one buffer, writes the burst length into the checker IP, starts the receive transfer and then the "
            "send transfer, each with two register writes, and waits. In the PL the DMA reads the images, the base "
            "engine computes lattice and logits, the relation path serves the frames that do not exit, and the output packets go "
            "back through the DMA. The last one ends the transfer. The driver looks at the status register, checks frame ID and "
            "epoch of every packet and returns the logits.")
    heads = [("your program", "Python", "white"), ("driver", "accord/driver.py", "ps"), ("DDR4", "two buffers", "white"), ("DMA", "accord_dma", "ps"),
             ("base engine", "accord_sbe", "base"), ("relation path", "accord_path", "trust")]
    xs = []
    for k, (t, sub, kind) in enumerate(heads):
        x = 14 + k * 157
        s.box(x, 12, 147, 50, t, [(sub, dict(size=11.5, color=MUTED, mono="_" in sub or "." in sub))], kind=kind, pad=6, size=F_SMALL)
        xs.append(x + 73.5)
    for x in xs:
        s.line([(x, 62), (x, 758)], color="#9A9A9A", sw=1.2, dash="4 4", head=False)
    AP, DR, ME, DM, BE, RP = xs

    def msg(y, a, b, text, color=ARROW["ps"], ret=False, lx=None, anchor="middle"):
        s.line([(a, y), (b, y)], color=color, sw=1.5, dash="6 4" if ret else None)
        s.label(lx if lx is not None else (a + b) / 2, y - 6, text, color=INK, size=12.5, anchor=anchor)

    def note(y, h, x, w, rows, kind="white"):
        s.box(x, y, w, h, None, [(r, TINY) for r in rows], kind=kind, align="left", size=F_SMALL)
    msg(92, AP, DR, "classify(images)")
    note(104, 62, DR - 66, 300, ["give each image a frame ID and an epoch;", f"packets of {image_words()} words: header, 3,072 bytes", "of pixels; one buffer for the burst"], "ps")
    msg(194, DR, ME, "write the images")
    msg(222, DR, RP, "checker IP: packets per burst = F (one register)", lx=(DR + RP) / 2)
    msg(250, DR, DM, "result channel: address, length", lx=(DR + DM) / 2)
    msg(278, DR, DM, "image channel: address, length", lx=(DR + DM) / 2)
    s.rect(ME + 16, 290, 952 - ME - 16, 324, kind="note", rx=4, sw=1.2, fill="none")
    s.text(ME + 26, 308, "for every image; the PS has nothing to do", size=12.5, bold=True)
    msg(334, ME, DM, "bursts of 16 × 64 bits", ret=True)
    msg(334, DM, BE, "header, pixels")
    msg(366, BE, RP, "header", color=ARROW["base"])
    s.label(BE - 8, 358, "the clock of the deadline starts", anchor="end", size=12.5, color=INK)
    msg(394, BE, RP, "lattice, token by token", color=ARROW["base"])
    msg(422, BE, RP, "base logits", color=ARROW["base"])
    note(434, 80, 478, 466, [f"from cycle {P['first_lattice_word']['median']:,.0f} on the trunk works along with the engine;",
                                 f"z_B is ready after {P['base_logits_ready']['median']:,.0f}. A frame that exits leaves at once; for others",
                                 "claims are made, checked and granted, and the frame commits once,",
                                 "or shows z_B when anything fails or the deadline comes"], "trust")
    msg(540, RP, DM, f"output packet: header, flags, logits ({out} words)", color=ARROW["trust"])
    msg(568, DM, ME, "one burst", color=ARROW["ps"])
    s.text(ME + 26, 600, "the next image is already in the engine: the interval is shorter than the latency", size=12.5, color=MUTED)
    msg(642, DR, DM, "status: complete?", ret=True, lx=(DR + DM) / 2)
    msg(670, ME, DR, "read the results", ret=False)
    note(682, 44, DR - 66, 300, ["frame ID and epoch of every packet must be", "those that were sent, or the call fails"], "ps")
    msg(754, DR, AP, "logits and flags")
    ex, bu = sim["smoke"]["exit_frames"]["for_the_ps"]["median"], sim["burst"]
    s.box(10, 768, 940, 38, None, [(f"Simulated from port to port: {ex:,.0f} cycles from the call to the last word in memory for one image that exits; {bu['cycles_per_frame']:,.0f} per image in a call of {bu['frames']}.", TINY)],
          kind="note", align="left", size=F_SMALL)
    return s


# ======================================================================================= the shell
def fig_pl_shell() -> SVG:
    from accord import shell
    from accord.demo import Digits
    formal, S = book("rtl_formal"), book("rtl_synth")
    P = shell.parameters(Digits().contract, True)
    proved = {i: p for p in formal["proofs"] if p["kind"] == "prove" for i in p["instances"]}
    s = SVG(W, 868, "The shell: the hand-written RTL between the base engine, the two IPs and the PS (hw/rtl/accord_pl_shell.v)",
            "Eight instances in four groups. Base path: the Base FIFO from the base engine to the checker IP and the output queue "
            "to the PS. Trusted layer: the deadline timer, which sees images enter and results leave and gives the checker "
            "IP its expired input and the producer IP the count of retired frames. Speculative layer: the frame tap from the "
            "base engine to the producer IP, the evidence queue, the witness queue and the payload buffer with a write port for the "
            "producer IP and a read-only port for the checker IP. Observer: the probe, read by the PS. Each block carries its size, "
            "its Yosys cell estimate and the proof of its properties at these parameters.")

    def est(name):
        b = S["shell"]["digits"]["blocks"][name]
        mem = " · ".join(f"{b[k]} {lab}" for k, lab in (("bram36", "RAMB36"), ("bram18", "RAMB18"), ("lutram", "LUT-RAM")) if b[k])
        return f"{b['lut']} LUT · {b['ff']} FF" + (f" · {mem}" if mem else "")

    def block(y, h, name, what, kind):
        q = proved[name]
        return s.box(300, y, 360, h, name, [(what, SUB), (est(name), dict(size=12.5, color=MUTED, mono=True)),
                                            (f"proved: {q['assertions']} assertions, {q['induction_depth']}-induction", dict(size=12.5, color=ARROW["trust"]))], kind=kind, size=F_SMALL)
    s.region(10, 10, 150, 232, "base_bg", "Base engine")
    s.region(10, 252, 150, 62, "ps_bg", "PS")
    s.region(10, 324, 150, 354, "spec_bg", "Producer IP")
    s.region(10, 688, 150, 92, "ps_bg", "PS")
    s.region(800, 10, 150, 668, "trust_bg", "Checker IP")
    s.region(170, 10, 620, 770, "note", "shell", note="one clock, one reset; no logic joins the groups")
    small = dict(size=11, color=MUTED, mono=True)
    s.box(22, 52, 126, 176, "accord_sbe", [("base logits", TINY), ("lattice", TINY)], kind="base", size=F_SMALL)
    s.box(22, 366, 126, 298, "HLS IP 1", [("accord_producer", small)], kind="spec", size=F_SMALL)
    s.box(812, 52, 126, 612, "HLS IP 2", [("accord_checker", small)], kind="trust", size=F_SMALL)
    cap = lambda aw: f"{(1 << aw) + 1:,} words"                                                # noqa: E731
    base = block(52, 76, "base_fifo", f"the Base FIFO · {cap(P['AW_BASE'])}", "base")
    tap = block(148, 82, "frame_tap", f"{cap(P['AW_FRAME'])}; a frame whole or not", "spec")
    outq = block(246, 76, "out_fifo", f"output queue · {cap(P['AW_OUT'])}", "base")
    tim = block(334, 82, "deadline_timer", f"{P['TIMER_DEPTH']} age counters · expires at {P['T_MAX'] - P['T_GUARD']:,} cycles", "trust")
    evq = block(430, 76, "evidence_fifo", f"evidence queue · {cap(P['AW_EVIDENCE'])}", "spec")
    wiq = block(514, 76, "witness_fifo", f"witness queue · {cap(P['AW_WITNESS'])}", "spec")
    pay = block(598, 80, "payload_buffer", f"{1 << P['AW_PAYLOAD']} words · port A writes, port B only reads", "spec")
    prb = block(696, 76, "probe", "occupancy, ages, histogram, port activity", "white")

    def wire(a, b, col, name, side, dash=None, sw=1.4):
        s.line([a, b], color=col, dash=dash, sw=sw)
        s.text(178 if side == "l" else 782, min(a[1], b[1]) - 6, name, size=12, anchor="start" if side == "l" else "end", color=MUTED, mono=True)
    wire((148, base["cy"]), base["l"], ARROW["base"], "s_base", "l")
    wire(base["r"], (812, base["cy"]), ARROW["base"], "m_base", "r")
    wire((148, tap["cy"]), tap["l"], ARROW["base"], "s_frame", "l")
    s.line([tap["r"], (742, tap["cy"]), (742, 238), (218, 238), (218, 326), (141, 326), (141, 366)], color=ARROW["spec"])
    s.text(782, tap["cy"] - 6, "m_frame", size=12, anchor="end", color=MUTED, mono=True)
    wire((812, outq["cy"]), outq["r"], ARROW["trust"], "s_out", "r")
    wire(outq["l"], (160, outq["cy"]), ARROW["trust"], "m_out", "l")
    wire((148, evq["cy"]), evq["l"], ARROW["spec"], "s_evidence", "l")
    wire(evq["r"], (812, evq["cy"]), ARROW["spec"], "m_evidence", "r")
    wire((148, wiq["cy"]), wiq["l"], ARROW["spec"], "s_witness", "l")
    wire(wiq["r"], (812, wiq["cy"]), ARROW["spec"], "m_witness", "r")
    wire((148, pay["cy"]), pay["l"], ARROW["spec"], "pa_* (port A)", "l")
    wire(pay["r"], (812, pay["cy"]), ARROW["trust"], "pb_* (port B)", "r", sw=1.8)
    wire(prb["l"], (160, prb["cy"]), ARROW["ps"], "s_axi", "l")
    # the timer
    s.line([(660, tim["cy"] - 10), (812, tim["cy"] - 10)], color=ARROW["trust"])
    s.text(782, tim["cy"] - 16, "expired", size=12, anchor="end", color=MUTED, mono=True)
    s.line([(724, outq["cy"]), (724, tim["cy"] - 28), (660, tim["cy"] - 28)], color=ARROW["trust"], dash="4 3")
    s.line([(300, tim["cy"] + 12), (148, tim["cy"] + 12)], color=ARROW["trust"], dash="5 4")
    s.text(178, tim["cy"] + 6, "retired", size=12, anchor="start", color=MUTED, mono=True)
    s.line([(240, tim["cy"] - 18), (300, tim["cy"] - 18)], color=ARROW["trust"], dash="4 3")
    s.text(238, tim["cy"] - 14, "enter_*", size=12, anchor="end", color=MUTED, mono=True)
    t = S["shell"]["digits"]["total"]
    s.box(10, 792, 940, 66, None,
          [(f"Sizes for the digits (accord/shell.py). Cells: {S['tool']}, synth_xilinx for UltraScale+: in all {t['lut']:,} LUT, {t['ff']:,} FF, {t['bram36']} RAMB36, {t['bram18']} RAMB18; an estimate", TINY),
           ("without placement, routing or timing. enter_*: valid and ready of the image stream, where the time of a frame begins. Dashed: what the", TINY),
           ("timer watches, and the count of retired frames, by which the producer knows which of its frames are still in time.", TINY)],
          kind="note", align="left", size=F_SMALL)
    return s


def fig_layer_cones() -> SVG:
    cones = book("rtl_formal")["cones"]
    cols = [("enters", "enter_*", (), ("enter_tvalid", "enter_tready")),
            ("base", "s_/m_base", ("s_base_tdata", "s_base_tlast"), ("s_base_tvalid", "m_base_tready")),
            ("frame", "s_/m_frame", ("s_frame_tdata", "s_frame_tlast"), ("s_frame_tvalid", "m_frame_tready")),
            ("output", "s_/m_out", ("s_out_tdata", "s_out_tlast"), ("s_out_tvalid", "m_out_tready")),
            ("evidence", "…_evidence", ("s_evidence_tdata", "s_evidence_tlast"), ("s_evidence_tvalid", "m_evidence_tready")),
            ("witness", "…_witness", ("s_witness_tdata", "s_witness_tlast"), ("s_witness_tvalid", "m_witness_tready")),
            ("port A", "pa_*", ("pa_addr", "pa_din"), ("pa_en", "pa_we")),
            ("port B", "pb_*", ("pb_addr",), ("pb_en",)),
            ("probe bus", "s_axi_*", ("s_axi_araddr", "s_axi_awaddr"), ("s_axi_arvalid", "s_axi_awvalid", "s_axi_wvalid", "s_axi_bready", "s_axi_rready"))]
    rows = [("stream of the base engine", "base", "ready, as the engine sees it"), ("base path", "base", "base engine to checker IP"), ("output path", "base", "checker IP to PS"),
            ("deadline timer", "trust", "expired, retired"), ("frame tap", "spec", "base engine to producer"), ("evidence queue", "spec", "producer to checker"),
            ("witness queue", "spec", "producer to checker"), ("payload write port", "spec", "data read back on port A"), ("payload read port", "spec", "data read on port B"),
            ("probe", "white", "what the PS reads")]
    s = SVG(W, 700, "Which inputs of the shell can reach which outputs, read from its netlist",
            "A matrix of output groups against input groups of the shell. A filled cell says that data pins of the "
            "input group are in the cone of influence of the output group, a hatched cell that only handshake or "
            "enable pins are, an empty cell that no pin is: no path exists in the flattened netlist, through "
            "registers and memories. What the base engine sees of the tap depends on nothing. The base path, the output path "
            "and the deadline timer depend on nothing of the speculative layer; the write side of the payload buffer does not "
            "depend on the read port; the probe sees handshakes and enables only.")
    x0, y0, cw, ch, lw = 226, 96, 80.5, 46, 214
    s.text(x0 + len(cols) * cw / 2, 30, "input groups of the shell (streams, memory ports, the probe's bus)", size=F_BODY, anchor="middle", bold=True)
    s.text(10, 62, "output group", size=F_SMALL, bold=True)
    s.text(10, 80, "and what it carries", size=12, color=MUTED)
    for k, (name, pins, _, _) in enumerate(cols):
        s.text(x0 + k * cw + cw / 2, 62, name, size=12.5, anchor="middle", bold=True)
        s.text(x0 + k * cw + cw / 2, 80, pins, size=11, anchor="middle", color=MUTED, mono=True)
    full = hatch = 0
    for r, (group, kind, what) in enumerate(rows):
        y = y0 + r * ch
        s.box(10, y + 3, lw - 6, ch - 6, None, [(group, dict(size=12.5, bold=True)), (what, dict(size=11.5, color=MUTED))], kind=kind, align="left")
        seen = set(cones[group]["inputs"])
        for k, (_, _, data, hand) in enumerate(cols):
            x = x0 + k * cw
            s.rect(x + 3, y + 3, cw - 6, ch - 6, kind="white", rx=4, sw=1.0)
            if seen & set(data):
                s.rect(x + 3, y + 3, cw - 6, ch - 6, rx=4, sw=1.0, fill="#4D4D4D", stroke="#4D4D4D")
                s.text(x + cw / 2, y + ch / 2 + 5, "data", size=F_SMALL, anchor="middle", color="#FFFFFF", bold=True)
                full += 1
            elif seen & set(hand):
                s.rect(x + 3, y + 3, cw - 6, ch - 6, rx=4, sw=1.0, fill="#E4E4E4", stroke="#4D4D4D", dash="4 3")
                s.text(x + cw / 2, y + ch / 2 + 4, "handshake", size=11, anchor="middle", color=INK)
                hatch += 1
    y = y0 + len(rows) * ch + 14
    import re
    leaks = (ROOT / "tests" / "test_formal.py").read_text(encoding="utf-8")
    leaks = leaks[leaks.index("CONE_MUTANTS = ["):]
    n = len(re.findall(r'^    \("', leaks[:leaks.index("\n]")], re.M))
    word = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")[n]
    s.box(10, y, 940, 88, None,
          [(f"Empty: no pin of the input group is in the cone of the output group ({len(rows) * len(cols) - full - hatch} of {len(rows) * len(cols)} cells). "
            "Handshake: only valid, ready or enable pins.", TINY),
           ("Cones from Yosys on the flattened shell, through registers and memories (hw/formal/run.py --only cones; ledger/rtl_formal.json). The", TINY),
           (f"payload memory is expanded to registers so that its two ports have separate cones. A test puts {word} leaks into the shell, and each one", TINY),
           ("fails this check. The clock and the reset reach every group and are not drawn.", TINY)],
          kind="note", align="left", size=F_SMALL)
    s.h = int(y + 98)
    return s


# ======================================================================================= the energy of a frame
def fig_energy_measurement() -> SVG:
    import math
    m = json.loads((ROOT / "docs" / "figures" / "data" / "marks.json").read_text(encoding="utf-8"))
    edges, mhz, n = m["edges"], m["clock_mhz"], m["frames"]
    s = SVG(W, 850, "How the energy of a frame is measured: from outside the chip",
            "At the top the bench: a 12 V supply feeds the Ultra96-V2 through a shunt or a current probe. An instrument records the voltage and the "
            "current of this rail and, in the same time base, two lines from the programmable logic: busy, which is high while a frame is in the "
            "accelerator, and frame, which changes with every result. In the middle what it records for a burst of six digits: the power of the rail "
            "above its idle level while busy is high, cut into frames by the edges of the second line. The energy of a frame is the area between "
            "the power and the idle power. At the bottom the programs that turn the trace and the notes of the board into a report. The marks are "
            "those of the simulated overlay; the power is drawn, not measured.")
    power, area = "#7A5C00", ("#FFF3BF", "#FFE58A")                                    # the one colour of this figure that no other has: energy on a rail
    # ---------------------------------------------------------------- the bench
    s.region(10, 10, 940, 262, "white", "On the bench")
    sup = s.box(26, 50, 150, 62, "supply", [("12 V, the input", SUB), ("of the board", SUB)], kind="white", size=F_SMALL)
    s.region(520, 48, 416, 210, "ps_bg", "Ultra96-V2", note="ZU3EG, memory, regulators")
    s.box(534, 90, 128, 108, "PS", [("run_campaign.py", dict(size=11.5, color=MUTED, mono=True)), ("bursts of images,", TINY), ("idle time between", TINY)],
          kind="ps", size=F_SMALL)
    acc = s.box(690, 90, 230, 58, "accelerator", [("PL, accord_ultra96", SUB)], kind="base", size=F_SMALL)
    mark = s.box(690, 176, 230, 64, "accord_marker", [("listens to its two streams,", SUB), ("gives nothing back", SUB)], kind="white", size=F_SMALL)
    s.line([(662, 119), acc["l"]], color=ARROW["ps"], tail=True)
    s.line([acc["b"], mark["t"]], color=ARROW["base"])
    # the rail, and what looks at it
    s.line([sup["r"], (520, 81)], color=power, sw=3.2)
    s.rect(300, 66, 104, 30, kind="white", rx=4, fill="#FFFFFF", stroke=power)
    s.text(352, 86, "shunt or probe", size=12.5, anchor="middle", within=(302, 402))
    s.text(454, 64, "P_boundary", size=F_SMALL, anchor="middle", bold=True, color=power)
    ins = s.box(26, 160, 320, 98, "instrument", [("samples the four lines in one time base:", SUB), ("oscilloscope with digital inputs, power", SUB), ("analyser or data logger; trace.csv", SUB)], kind="white", size=F_SMALL, sw=2.0)
    s.line([(228, 81), (228, 160)], color=power)
    s.label(222, 140, "voltage", anchor="end", size=12.5)
    s.line([(322, 96), (322, 160)], color=power)
    s.label(330, 140, "current", anchor="start", size=12.5)
    s.line([(690, 194), (674, 194), (674, 212), (346, 212)], color=INK)
    s.line([(690, 226), (346, 226)], color=INK)
    s.label(434, 204, "busy: pin 29", size=12.5)
    s.label(434, 246, "frame: pin 30, 1.8 V", size=12.5)
    # ---------------------------------------------------------------- the trace
    s.region(10, 286, 940, 330, "white", "What it records", note=f"marks: simulated RTL, a burst of {n} digits · power: drawn, not measured")
    x0, x1, first, last = 118.0, 934.0, -16_000, edges[-1][0] + 16_000
    X = lambda c: x0 + (c - first) * (x1 - x0) / (last - first)                        # noqa: E731
    idle, work = 482.0, 372.0                                                          # the two levels of the power
    cuts = [e[0] for e in edges]
    # the filter of the supply rounds the edges
    tau, pts, y = 700.0, [], 0.0
    for c in range(first, last + 1, 200):
        y += (1 - math.exp(-200 / tau)) * ((1.0 if cuts[0] <= c < cuts[-1] else 0.0) - y)
        ripple = 0.025 * math.sin(c / 950.0) + 0.018 * math.sin(c / 410.0 + 1)
        pts.append((X(c), idle - (idle - work) * (y + ripple * y) + 1.2 * math.sin(c / 800.0)))
    for k in range(n):
        a, b = X(cuts[k]), X(cuts[k + 1])
        top = [(x, v) for x, v in pts if a < x < b]
        s.raw(f'<polygon points="{a:.1f},{idle:.1f} {a:.1f},{top[0][1]:.1f} ' + " ".join(f"{x:.1f},{v:.1f}" for x, v in top) +
              f' {b:.1f},{top[-1][1]:.1f} {b:.1f},{idle:.1f}" fill="{area[k == 2]}"/>')
        s.text((a + b) / 2, 598, f"{(cuts[k + 1] - cuts[k]) / mhz:.1f} µs", size=12.5, anchor="middle", color=MUTED)
    s.raw('<path d="' + " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{v:.1f}" for i, (x, v) in enumerate(pts)) + f'" fill="none" stroke="{power}" stroke-width="2"/>')
    s.line([(x0, idle), (x1, idle)], color=power, sw=1.2, dash="6 4", head=False)
    s.text(24, 380, "power", size=F_SMALL, bold=True, color=power)
    s.text(24, 397, "of the rail", size=12.5, color=MUTED)
    s.text(24, idle + 4, "P_idle", size=F_SMALL, bold=True, color=power)
    for c in cuts:
        s.line([(X(c), 352), (X(c), 580)], color="#8A8A8A", sw=1.0, dash="2 3", head=False)
    a, b = X(cuts[2]), X(cuts[3])
    s.text((a + b) / 2, 418, "E_frame", size=F_SMALL, anchor="middle", bold=True)
    s.text((a + b) / 2, 436, "this area", size=12.5, anchor="middle")
    s.label((x0 + x1) / 2, 340, "E_frame = ∫ (P_boundary − P_idle) dt,  over the time of a frame", size=F_BODY, color=INK)
    for name, col, base, what in (("busy", 1, 530, "a frame is inside"), ("frame", 2, 570, "a result has left")):
        s.text(24, base - 8, name, size=F_SMALL, bold=True, mono=True)
        level = lambda v: base - 22 * v                                                # noqa: E731
        path = [(x0, level(0))]
        for e in edges:
            path += [(X(e[0]), path[-1][1]), (X(e[0]), level(e[col]))]
        path.append((x1, path[-1][1]))
        s.line(path, color=INK, sw=1.8, head=False)
    s.text(24, 598, "frame time", size=12.5, color=MUTED)
    # ---------------------------------------------------------------- the reduction
    s.region(10, 630, 940, 210, "white", "What becomes of it")
    tr = s.box(26, 668, 186, 48, "trace.csv", [("from the instrument", SUB)], kind="white", size=F_SMALL)
    bu = s.box(26, 730, 186, 48, "bursts.npz, probe.json", [("from the board", SUB)], kind="ps", size=12.5)
    ex = s.box(262, 684, 208, 78, "accord.measure.external", [("cuts the trace at the marks,", SUB), ("takes P_idle where busy is low", dict(size=12, color=MUTED))], kind="ps", size=12.5)
    re_ = s.box(528, 684, 190, 78, "accord.measure.reduce", [("integrates, resamples", SUB), ("whole bursts", SUB)], kind="ps", size=12.5)
    out = s.box(776, 668, 158, 110, "report.json", [("mean energy", SUB), ("p99 latency", SUB), ("EDP99", SUB), ("95 % intervals", SUB)], kind="white", size=F_SMALL)
    s.line([tr["r"], (237, 692), (237, 710), (262, 710)], color=ARROW["ps"])
    s.line([bu["r"], (237, 754), (237, 738), (262, 738)], color=ARROW["ps"])
    s.line([ex["r"], re_["l"]], color=ARROW["ps"])
    s.line([re_["r"], out["l"]], color=ARROW["ps"])
    s.text(26, 804, "The paper: energy is “integrated over matched marked rails after idle subtraction”. Read here as marked: the trace is cut by", size=12.5, color=MUTED, within=(20, 940))
    s.text(26, 822, "the marks of the design; matched: designs are compared on the same rails. The instrument and the rails are not named there.", size=12.5, color=MUTED, within=(20, 940))
    return s


FIGURES = {"ultra96_overlay": fig_ultra96_overlay, "ps_call": fig_ps_call, "accelerator": fig_accelerator, "base_engine": fig_base_engine,
           "engine_stage": fig_engine_stage, "frame_tap": fig_frame_tap, "pl_shell": fig_pl_shell, "layer_cones": fig_layer_cones,
           "energy_measurement": fig_energy_measurement}
