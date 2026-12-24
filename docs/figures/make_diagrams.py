#!/usr/bin/env python3
"""Draw the ACCORD-IC block diagrams of docs/figures.

  python3 docs/figures/make_diagrams.py              writes every diagram next to this script
  python3 docs/figures/make_diagrams.py --only system_overview frame_sequence

Every diagram is drawn from this repository's code: module names, call order, check order, packet
layouts (accord.stream), word lengths (accord.widths), constants (accord.config) and the closed forms of
accord.theory. Numbers
taken from the paper are read from ledger/paper_reported.json and say so. Nothing here is a hardware
measurement. Colours and sizes follow svgkit.py.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from svgkit import (ARROW, C, F_BODY, F_SMALL, F_TITLE, INK, MUTED, SVG, W, Overflow,  # noqa: E402,F401
                    legend, text_width)

from accord import theory  # noqa: E402
from accord.config import ANCHOR as A  # noqa: E402

SUB = dict(size=F_SMALL, color=MUTED)
MOD = dict(size=F_SMALL, color=MUTED, mono=True)


def _pow10(v: float) -> str:
    """1e-3 -> 10⁻³ for exact powers of ten, else the plain number."""
    import math
    e = math.log10(v)
    if abs(e - round(e)) > 1e-12:
        return f"{v:g}"
    sup = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")
    return "10" + str(int(round(e))).translate(sup)


def ledger() -> dict:
    return json.loads((ROOT / "ledger" / "paper_reported.json").read_text(encoding="utf-8"))


# ======================================================================================= system
def fig_system_overview() -> SVG:
    s = SVG(W, 766, "ACCORD-IC: one frame's relation transaction by trust layer",
            "The Stable Base Engine produces the base logits z_B and the lattice H every frame. The untrusted "
            "sidecar derives q10 words and q8 payloads, splits the words into q6 codes and residual planes, "
            "proposes Top-R neighbour sets and certifies them with CA-ARCS. The witness crosses the permission "
            "boundary to the independent checker, which alone grants; the GCT, replay, messages and shadow state "
            "use only granted payload, and one atomic Commit makes z_B + c dz_G visible or retires z_B. Every block "
            "reads the frozen C_q10 contract. Module names refer to accord/.")
    # ---------------------------------------------------------------- base path
    s.region(10, 10, 920, 122, "base_bg", "BASE PATH", note="every frame; never stalled by the graph path")
    fr = s.box(24, 46, 144, 72, "Frame", [("CIFAR-100 image", SUB)], kind="white")
    sbe = s.box(194, 46, 256, 72, "Stable Base Engine", [("FINN CNN, q3–q6 roles", SUB),
                                                         ("model/sbe.py", MOD)], kind="base")
    fifo = s.box(520, 46, 224, 72, "Base FIFO", [("strict priority", SUB), ("z_B for every frame", SUB)],
                 kind="base")
    vis = s.box(776, 46, 144, 72, "Visible output", [("z = z_B + c·Δz_G", SUB)], kind="white", sw=2.0)
    s.line([fr["r"], sbe["l"]], color=ARROW["base"])
    s.line([sbe["r"], fifo["l"]], color=ARROW["base"])
    s.label(485, 76, "z_B", color=INK, bg_fill="#F7F7F7")
    s.line([fifo["r"], vis["l"]], color=ARROW["base"])
    s.label(760, 76, "z_B", color=INK, bg_fill="#F7F7F7")

    # ---------------------------------------------------------------- speculative
    s.region(10, 146, 920, 216, "spec_bg", "SPECULATIVE · UNTRUSTED SIDECAR", title_right=True)
    tr = s.box(24, 182, 176, 78, "Integer trunk", [("q, k: q10 words", SUB), ("P: q8 payloads", SUB),
                                                   ("evidence.py", MOD)], kind="spec")
    sp = s.box(222, 182, 160, 78, "Bit-plane split", [("q6 code + 4", SUB), ("residual planes", SUB),
                                                      ("certify.py", MOD)], kind="spec")
    nre = s.box(404, 182, 126, 78, "NRE", [("q6 proposal", SUB), ("Top-R_i", SUB)], kind="spec")
    ca = s.box(586, 182, 334, 78, "CA-ARCS, Algorithm 1", [("bounds (5) · prune (7) · closure (6)", SUB),
                                                         ("plane requests by gap gain per cost", SUB),
                                                         ("certify.py", MOD)], kind="spec")
    adm = s.box(222, 280, 342, 66, "Admission", [("exit test on z_B margins; degree LUT → R_i", SUB),
                                                 ("policy.py", MOD)], kind="spec")
    s.line([(118, 118), (118, 182)], color=ARROW["base"])
    s.label(126, 168, "lattice H: 16×128", anchor="start", color=INK, bg_fill="#FFF8F0")
    s.line([tr["r"], sp["l"]], color=ARROW["spec"])
    s.line([sp["r"], nre["l"]], color=ARROW["spec"])
    s.line([nre["r"], ca["l"]], color=ARROW["spec"])
    s.line([(558, 118), (558, 280)], color=ARROW["base"])
    s.label(550, 168, "z_B", anchor="end", color=INK, bg_fill="#FFF8F0")
    s.line([adm["r"], (606, 313), (606, 260)], color=ARROW["spec"])
    s.label(616, 300, "R_i ∈ {0, 1, 2}", anchor="start", color=INK, bg_fill="#FFF8F0")
    pb = s.box(24, 280, 176, 66, "Payload buffer", [("q8 rows with tags;", SUB), ("guarded read port", SUB)], kind="spec")
    s.line([(112, 260), (112, 280)], color=ARROW["spec"])

    # ---------------------------------------------------------------- permission boundary
    s.line([(10, 390), (930, 390)], color=ARROW["err"], sw=1.8, dash="8 5", head=False)
    s.label(24, 394, "permission boundary: no read or write without a grant", anchor="start",
            color=ARROW["err"], bold=True)

    # ---------------------------------------------------------------- trusted gate
    s.region(10, 412, 920, 252, "trust_bg", "TRUSTED GATE")
    nx = 22 + text_width("TRUSTED GATE", F_TITLE, bold=True) + 18
    s.text(nx, 434, "· one HLS IP of its own; it reads the contract", size=F_SMALL, color=MUTED, within=(nx - 1, 480))
    ck = s.box(690, 452, 230, 88, "Independent checker", [("separate IP, sole grant source", SUB),
                                                          ("recomputes bounds, ties, R_i", SUB),
                                                          ("checker.py", MOD)], kind="trust")
    gct = s.box(520, 452, 130, 88, "GCT", [("one entry per", SUB), ("granted dest.", SUB), ("gate.py", MOD)],
                kind="trust")
    rp = s.box(330, 452, 160, 88, "Replay", [("payload of this", SUB), ("frame: epoch,", SUB),
                                             ("IDs and CRC", SUB)], kind="trust")
    msg = s.box(24, 564, 226, 88, "Messages, Eq. (3)", [("m_i from granted", SUB), ("payload only", SUB),
                                                        ("graph_int.py", MOD)], kind="trust")
    sh = s.box(272, 564, 206, 88, "Shadow state", [("q24 messages and Δz_G;", SUB), ("no path to the", SUB),
                                                   ("visible output", SUB)], kind="trust")
    cm = s.box(500, 564, 420, 88, "Commit, once per frame",
               [("c = Adm_C ∧ ReplayOK ∧ RangeOK ∧ DeadlineOK", SUB), ("∧ no checker fault", SUB),
                ("c = 1: z_B + Δz_G visible; c = 0: z_B retires", SUB)], kind="trust", sw=2.0)
    # witness down, grant left, replay left, then down into the messages
    s.line([(805, 260), (805, 452)], color=ARROW["spec"], sw=1.8)
    s.label(815, 326, "proposal +", anchor="start", color=INK, bg_fill="#FFF8F0")
    s.label(815, 343, "witness", anchor="start", color=INK, bg_fill="#FFF8F0")
    s.badge(805, 390, 1, color=ARROW["err"])
    s.line([ck["l"], gct["r"]], color=ARROW["trust"], sw=1.8)
    s.label(670, 486, "grant", color=INK, bg_fill="#F1FAF8")
    s.badge(670, 514, 2, color=ARROW["trust"])
    s.line([gct["l"], rp["r"]], color=ARROW["trust"])
    s.badge(330, 452, 3, color=ARROW["trust"])
    s.line([rp["l"], (137, 496), (137, 564)], color=ARROW["trust"])
    s.badge(24, 564, 4, color=ARROW["trust"])
    s.line([msg["r"], sh["l"]], color=ARROW["trust"])
    s.badge(272, 564, 5, color=ARROW["trust"])
    s.line([sh["r"], cm["l"]], color=ARROW["trust"])
    s.badge(500, 564, 6, color=ARROW["trust"])
    # payload rows from the payload buffer to replay (the granted path: only after a grant)
    s.line([(70, pb["b"][1]), (70, 376), (446, 376), (446, 452)], color=ARROW["trust"], dash="5 4")
    s.label(258, 380, "payload read only after a grant", color=INK, bg_fill="#FFFFFF")
    # Commit writes the visible output (return path on the right margin)
    s.line([cm["r"], (944, 608), (944, 82), (920, 82)], color=ARROW["trust"], sw=2.0)

    # ---------------------------------------------------------------- contract
    s.box(10, 678, 920, 50, None,
          [("C_q10 contract (contract.py): frozen manifest of arithmetic, tie order, exit test, degree LUT,",
            dict(size=F_SMALL)),
           ("omission bounds Ω and T_max. Read-only for every block; contract/gen_contract.py writes it into "
            "each kernel.", dict(size=F_SMALL))], kind="con", align="left")
    legend(s, 24, 752, [("base path", "base"), ("untrusted", "spec"), ("trusted", "trust"), ("contract", "con")],
           right=600)
    s.badge(640, 747, "1", color=ARROW["err"], r=9)
    s.text(656, 752, "–", size=F_SMALL)
    s.badge(680, 747, "6", color=ARROW["trust"], r=9)
    s.text(698, 752, "transaction steps (paper Fig. 1)", size=F_SMALL)
    return s



# ======================================================================================= sequence
def fig_frame_sequence() -> SVG:
    s = SVG(W, 910, "One frame through the two IPs and the payload buffer",
            "Sequence of one frame in the programmable logic. The PS sends the base packet to the Base FIFO and, on a "
            "separate DMA channel, the frame packet (a copy of the base logits and the lattice) to the producer IP. "
            "The base packet starts the deadline timer and reaches the checker IP. A frame that passes the exit test "
            "retires its base logits at once. Otherwise the producer writes the payload rows into the payload buffer "
            "and sends the evidence packet with the score words and one witness record per requested destination; "
            "the checker IP checks every record, keeps the grant in its own Graph Commit Table, reads the granted "
            "payload rows through the read port of the payload buffer, replays them and adds the message to shadow "
            "state; after the end record it commits once. It looks at the deadline timer between any two of these "
            "steps. The output packet returns to the PS by DMA.")
    heads = [("PS", "DMA, counters", "ps"), ("Base path", "Base FIFO, timer", "base"),
             ("Producer IP", "accord_producer", "spec"), ("Payload buffer", "block memory", "spec"),
             ("Queues", "evidence, witness", "white"), ("Checker IP", "accord_checker", "trust")]
    xs = []
    for k, (t, sub, kind) in enumerate(heads):
        x = 14 + k * 157
        s.box(x, 12, 147, 56, t, [(sub, MOD if "_" in sub else SUB)], kind=kind, pad=6, size=F_SMALL)
        xs.append(x + 73.5)
    for x in xs:
        s.line([(x, 68), (x, 834)], color="#9A9A9A", sw=1.2, dash="4 4", head=False)
    PS, BP, PR, PB, QM, CK = xs

    def msg(y, a, b, text, color=ARROW["ps"], ret=False, lx=None, anchor="middle"):
        s.line([(a, y), (b, y)], color=color, sw=1.5, dash="6 4" if ret else None)
        s.label(lx if lx is not None else (a + b) / 2, y - 6, text, color=INK, size=F_SMALL, anchor=anchor)

    def frame(y0, y1, tag, cond, x0=8, x1=952):
        s.rect(x0, y0, x1 - x0, y1 - y0, kind="note", rx=4, sw=1.2, fill="none")
        tw = text_width(tag, F_SMALL, bold=True) + 16
        s.polygon([(x0, y0), (x0 + tw, y0), (x0 + tw, y0 + 14), (x0 + tw - 8, y0 + 21), (x0, y0 + 21)],
                  "#FFFFFF", "#9A9A9A", sw=1.2)
        s.text(x0 + 7, y0 + 15, tag, size=F_SMALL, bold=True)
        s.text(x0 + tw + 8, y0 + 15, cond, size=F_SMALL, color=MUTED)

    msg(98, PS, BP, "base packet: ID, epoch, z_B")
    msg(128, PS, PR, "frame packet: copy of z_B, lattice H (own DMA channel)", lx=(PS + PR) / 2 + 30)
    msg(158, BP, PR, "retired", color=ARROW["base"], ret=True)
    s.label(PR + 12, 152, "frames that have left the gate: the producer takes a frame", anchor="start")
    s.label(PR + 12, 169, "only while fewer than 4 are in flight (its frame window)", anchor="start")
    msg(200, BP, CK, "base packet from the Base FIFO; the timer counts this frame's age", color=ARROW["base"],
        lx=(BP + CK) / 2)
    D = 42
    frame(174 + D, 220 + D, "alt", "[exit test passes]")
    s.text(130, 210 + D, "the producer writes and sends nothing; the checker IP retires z_B at once (paper: 74% of frames, optimized build)",
           size=F_SMALL)
    frame(228 + D, 748 + D, "else", "[relation work]")
    msg(272 + D, PR, PB, "write port", color=ARROW["spec"])
    s.label(PB + 12, 266 + D, "payload rows P (q8), each with its tags:", anchor="start")
    s.label(PB + 12, 283 + D, "frame ID, epoch, owner, CRC", anchor="start")
    msg(316 + D, PR, QM, "evidence packet: q, k as q10 words", color=ARROW["spec"], lx=PB + 12, anchor="start")
    frame(334 + D, 626 + D, "loop", "[every destination i with R_i > 0]", x0=16, x1=944)
    msg(378 + D, PR, QM, "witness record: a claim", color=ARROW["spec"], lx=PB + 12, anchor="start")
    msg(402 + D, QM, CK, "words as they arrive", color=ARROW["spec"])
    s.box(578, 414 + D, 366, 66, None,
          [("packets of any other frame ID or epoch are dropped", SUB), ("check: request, bounds, closure, flags", SUB),
           ("grant → GCT, inside the IP", SUB)],
          kind="trust", align="left", size=F_SMALL)
    msg(506 + D, CK, PB, "read port: the rows of this grant, each once per frame", color=ARROW["trust"])
    msg(532 + D, PB, CK, "the rows with their tags", color=ARROW["spec"], ret=True)
    s.box(578, 544 + D, 366, 66, None,
          [("replay: frame ID, epoch, owner, CRC of each row,", SUB), ("then the message of this destination,", SUB),
           ("into shadow state", SUB)],
          kind="trust", align="left", size=F_SMALL)
    msg(650 + D, PR, QM, "end record", color=ARROW["spec"], lx=PB + 12, anchor="start")
    s.box(578, 662 + D, 366, 48, None,
          [("Adm_C, the correction and its range, a last look", SUB), ("at the deadline timer, the one Commit", SUB)],
          kind="trust", align="left", size=F_SMALL)
    msg(735 + D, BP, CK, "expired, looked at between any two of these steps: the frame retires z_B at once", color=ARROW["base"], ret=True,
        lx=(BP + CK) / 2 - 60)
    msg(778 + D, CK, PS, "output packet: flags and the visible logits, written once per frame", color=ARROW["trust"])
    s.box(20, 802 + D, 920, 56, None,
          [("The PS moves packets and reads counters; it takes no part in the protocol and has no port to the payload buffer. A grant", SUB),
           ("has no port either: the checker mints it and the Graph Commit Table consumes it inside the checker IP.", SUB)],
          kind="white", align="left", size=F_SMALL)
    return s


# ======================================================================================= checker
def _cpp_reasons() -> dict:
    import re
    txt = (ROOT / "hls" / "include" / "accord_types.h").read_text(encoding="utf-8")
    body = txt[txt.index("enum Reason"):]
    body = body[:body.index("}")]
    codes = {m.group(1).lower(): int(m.group(2)) for m in re.finditer(r"R_([A-Z_]+)\s*=\s*(\d+)", body)}
    codes["ok"] = codes.pop("accepted")                     # R_OK is a macro of <unistd.h>
    return codes


def fig_checker_obligations() -> SVG:
    from accord.stream import REASONS
    code = {name: k for k, name in enumerate(REASONS)}
    assert code == _cpp_reasons(), "Python and C++ reason codes differ"
    steps = [
        ("frame", "witness of this frame?", None),
        ("epoch", "witness and evidence of this epoch?", None),
        ("dest", "destination in range, no verdict yet?", "one verdict per destination per frame"),
        ("digest", "digest = CRC of the witness fields?", None),
        ("request", "r_req = R_i recomputed from z_B and the LUT?", None),
        (None, "r_claim = 0, a refusal?", None),
        ("rescue_flag", "R_i > 0, and rescue flag = (R_i = 2, claim 1)?", "R_i = 0 with a claim: reason 6"),
        ("cardinality", "r_claim members, distinct, in range?", None),
        ("masks", "one mask per candidate of the pool, ≤ Δb planes?", None),
        ("closure", "closure (6) over all 15 candidates, disclosed planes only?", None),
        ("tie_flag", "tie claim = tie order needed?", None),
        ("rescue_predicate", "if a rescue: Eq. (13) admits, own budget?", None),
    ]
    rowh, top = 50, 14
    s = SVG(W, top + rowh * len(steps) + 132, "The checker's obligations in the order accord/checker.py checks them",
            "Every witness passes the same chain of checks; the first that fails names the reason code (the same codes "
            "in accord/stream.py and hls/include/accord_types.h). A refusal (claim 0) is accepted with no grant. Only "
            "a witness that passes every check earns a grant, whose tag only the checker can form.")
    x0, dw = 24, 520
    rx, rw = 604, 332
    y = top
    for k, (reason, q, note) in enumerate(steps):
        d = s.decision(x0, y, dw, 38, q, size=F_SMALL, title_size=F_SMALL)
        if reason is None:
            s.line([d["r"], (rx, y + 19)], color=ARROW["muted"])
            s.label(574, y + 13, "yes", color=INK)
            s.box(rx, y + 1, rw, 36, None, [("refused (1), no grant; with members or flags: 8", dict(size=F_SMALL))],
                  kind="white", align="left", size=F_SMALL)
        else:
            s.line([d["r"], (rx, y + 19)], color=ARROW["err"])
            s.label(574, y + 13, "no", color=ARROW["err"])
            lines = [(f"{code[reason]}  {reason}", dict(size=F_SMALL, mono=True, color="#7A0C20"))]
            s.box(rx, y + 1, rw, 36, None, lines, kind="err", align="left", size=F_SMALL)
            if note:
                s.text(rx + rw - 10, y + 24, note, size=11.5, anchor="end", color=MUTED)
        if k < len(steps) - 1:
            s.line([(x0 + dw / 2, y + 38), (x0 + dw / 2, y + rowh)], color=INK)
            s.text(x0 + dw / 2 + 8, y + 47, "no" if reason is None else "yes", size=11.5, color=MUTED)
        y += rowh
    s.line([(x0 + dw / 2, y - rowh + 38), (x0 + dw / 2, y + 8)], color=INK)
    s.box(x0, y + 8, 912, 60, "0  ok: grant (frame, epoch, destination, members, rescue, tag)",
          [("The tag is a keyed MAC whose key only the checker source holds (tests/test_hls_csim.py checks this);"
            , SUB), ("the GCT accepts a grant only if the tag verifies.", SUB)], kind="trust", align="left",
          size=F_SMALL, title_size=F_BODY)
    s.text(24, y + 96, "The same chain runs in the C++ checker (hls/src/accord_checker.cpp) and is compared bit for bit "
           "in C simulation.", size=F_SMALL, color=MUTED)
    return s


# ======================================================================================= gate
def _and_gate(s: SVG, x, y, w, h, label="AND"):
    r = h / 2
    s.raw(f'<path d="M{x:.1f},{y:.1f} L{x + w - r:.1f},{y:.1f} A{r:.1f},{r:.1f} 0 0 1 {x + w - r:.1f},{y + h:.1f} '
          f'L{x:.1f},{y + h:.1f} Z" fill="{C["trust"][0]}" stroke="{C["trust"][1]}" stroke-width="1.8"/>')
    s.text(x + (w - r) / 2 + 8, y + h / 2 + 5, label, size=F_BODY, anchor="middle", bold=True)
    return dict(r=(x + w, y + h / 2), l=(x, y + h / 2), x=x, y=y, w=w, h=h)


def fig_gate_commit() -> SVG:
    s = SVG(W, 622, "The trusted gate: GCT allocation, replay and the single Commit (accord/gate.py)",
            "A grant enters the GCT only if it is of this frame and epoch, its destination has no entry and its token "
            "verifies. At Commit the gate replays every granted payload row (frame ID, epoch, owner, CRC), recomputes Adm_C from "
            "the grants it holds, forms the messages and the correction in shadow state, and checks the output range, "
            "the deadline and the checker-fault flag. Only if all five hold does z_B + dz_G become visible; otherwise "
            "z_B retires. A gate retires one frame exactly once.")
    s.region(10, 10, 300, 236, "trust_bg", "GCT.allocate(grant)")
    conds = ["grant of this frame", "and of this epoch", "destination has no entry", "token verifies (checker MAC)"]
    for k, c in enumerate(conds):
        s.box(24, 46 + k * 38, 210, 30, None, [(c, dict(size=F_SMALL))], kind="white", align="left", size=F_SMALL,
              pad=8)
        s.line([(234, 61 + k * 38), (246, 61 + k * 38), (246, 120)], color=ARROW["trust"], head=False)
    g = _and_gate(s, 246, 100, 54, 40, label="∧")
    s.box(24, 204, 276, 34, None, [("GCT entry; otherwise rejected", dict(size=F_SMALL))], kind="trust",
          align="left", size=F_SMALL)
    s.line([(273, 140), (273, 204)], color=ARROW["trust"])

    s.region(324, 10, 626, 236, "trust_bg", "Shadow state: only granted payload (graph_int.py)")
    s.box(338, 46, 290, 84, "Replay, per granted member j", [("row frame ID and epoch = this frame's", SUB),
                                                            ("row_id[j] = j (owner)", SUB),
                                                            ("row_crc[j] = CRC-16(P[j])", SUB)],
          kind="trust", align="left", size=F_SMALL)
    s.box(648, 46, 288, 84, "Messages, Eq. (3)", [("m_i = Sat(Σ_j Q_msg(g_ij 2^κ_ij B_β p_j))", SUB),
                                                   ("over committed members only;", SUB),
                                                   ("q24 shadow, no visible path", SUB)],
          kind="trust", align="left", size=F_SMALL)
    s.box(648, 148, 288, 84, "Correction", [("Δz_G = Q_out(W_G ρ(N⁻¹ Σ_i m_i))", SUB), ("ρ = ReLU", SUB)],
          kind="trust", align="left", size=F_SMALL)
    s.line([(792, 130), (792, 148)], color=ARROW["trust"])
    s.box(338, 148, 290, 84, "Adm_C(R, R̂), from the GCT", [("each R̂_i = 0 or R_i, or 1 after a", SUB),
                                                           ("rescue with R_i = 2; Eq. (13) on the", SUB),
                                                           ("omitted total of the frame", SUB)],
          kind="trust", align="left", size=F_SMALL)
    # ------------------------------------------------------------------- commit predicate
    s.text(24, 278, "Commit, once per frame: c = 1 only if all five conditions hold", size=F_BODY, bold=True)
    ys = [292, 342, 392, 442, 492]
    names = [("Adm_C", "committed degrees admissible"), ("ReplayOK", "rows: epoch, IDs, CRC"),
             ("RangeOK", "Δz_G in the output range"), ("DeadlineOK", f"cycles ≤ T_max = {A.T_MAX:,}"),
             ("no checker fault", "fault flag clear")]
    for y, (n, d) in zip(ys, names):
        s.box(24, y, 400, 38, None, [], kind="white")
        s.text(36, y + 24, n, size=F_BODY, bold=True)
        s.text(196, y + 24, d, size=F_SMALL, color=MUTED, within=(190, 420))
        s.line([(424, y + 19), (440, y + 19)], color=ARROW["trust"], head=False)
    s.line([(440, 311), (440, 511)], color=ARROW["trust"], head=False)
    s.line([(440, 411), (456, 411)], color=ARROW["trust"], head=False)
    g = _and_gate(s, 456, 371, 80, 80, label="AND")
    d = s.decision(574, 383, 130, 56, "c = 1 ?", size=F_SMALL)
    s.line([g["r"], d["l"]], color=ARROW["trust"], sw=1.8)
    s.label(555, 403, "c", color=INK, bold=True, size=F_BODY)
    ya = s.box(736, 300, 200, 78, "visible z = z_B + Δz_G", [("R̂ and committed sets", SUB), ("as granted", SUB)],
               kind="trust", sw=2.0, size=F_SMALL, title_size=F_SMALL + 0.5)
    na = s.box(736, 444, 200, 78, "visible z = z_B", [("R̂ = 0; shadow state", SUB), ("discarded", SUB)],
               kind="white", sw=2.0, size=F_SMALL, title_size=F_SMALL + 0.5)
    s.line([(639, 383), (639, 339), ya["l"]], color=ARROW["trust"])
    s.label(660, 352, "yes", color=INK)
    s.line([(639, 439), (639, 483), na["l"]], color=ARROW["muted"])
    s.label(660, 476, "no", color=INK)
    s.box(24, 556, 912, 52, None,
          [("Gate.commit raises if called twice: each frame retires exactly once (Theorem 2 at model level). Every", SUB),
           ("condition is recomputed by the gate; none is taken from the driver or the sidecar.", SUB)],
          kind="note", align="left", size=F_SMALL)
    return s


# ======================================================================================= bit planes
def fig_bitplane_split() -> SVG:
    s = SVG(W, 600, "Bit-plane split of a q10 word and the residual interval per disclosed plane",
            "A q10 reference word x splits into the q6 code floor(x/16), always disclosed, and four residual planes "
            "disclosed most significant first on request. After t planes the residual lies in an interval of width "
            "e_t = 2^(4-t) - 1, and the score bound of Lemma 2 shrinks with it. The bar shows how the worst-case term "
            "budget of Eq. (4) divides between the q6 x q6 term, the cross terms and the residual product.")
    assert A.BR == 10 and A.BP == 6
    s.text(24, 32, "(a)  one q10 reference word x = 16·x⁽⁶⁾ + r,  0 ≤ r < 16", size=F_BODY, bold=True)
    cw, x0, y0 = 72, 120, 48
    for b in range(10):
        bit = 9 - b
        kind = "spec" if bit >= 4 else "white"
        s.rect(x0 + b * cw, y0, cw - 4, 48, kind=kind, rx=4)
        s.text(x0 + b * cw + (cw - 4) / 2, y0 + 30, f"bit {bit}", size=F_SMALL, anchor="middle")
    s.line([(x0, y0 + 62), (x0 + 6 * cw - 4, y0 + 62)], color=ARROW["spec"], head=False, sw=1.8)
    s.text(x0 + 3 * cw - 2, y0 + 82, "q6 code x⁽⁶⁾ = ⌊x / 16⌋: always disclosed", size=F_SMALL, anchor="middle")
    for k in range(4):
        s.text(x0 + (6 + k) * cw + (cw - 4) / 2, y0 + 82, f"plane {k + 1}", size=F_SMALL, anchor="middle",
               color=ARROW["trust"] if False else INK)
    s.text(x0 + 8 * cw - 2, y0 + 102, "residual planes, MSB first, on request", size=F_SMALL, anchor="middle",
           color=MUTED)

    s.text(24, 194, "(b)  after t disclosed planes the residual lies in an interval of width e_t = 2^(4−t) − 1",
           size=F_BODY, bold=True)
    hdr_y = 220
    s.text(36, hdr_y, "t", size=F_SMALL, bold=True)
    s.text(70, hdr_y, "disclosed planes", size=F_SMALL, bold=True)
    s.text(300, hdr_y, "possible residuals r (16 values)", size=F_SMALL, bold=True)
    s.text(700, hdr_y, "e_t", size=F_SMALL, bold=True, anchor="end")
    s.text(936, hdr_y, "Γ_t = 2·d_s·x̄·e_t (Lemma 2)", size=F_SMALL, bold=True, anchor="end")
    for t in range(A.DB + 1):
        y = 236 + t * 34
        s.text(36, y + 19, str(t), size=F_SMALL)
        for k in range(4):
            s.rect(70 + k * 54, y + 4, 50, 22, kind="spec" if k < t else "white", rx=3)
            s.text(95 + k * 54, y + 19, "known" if k < t else "?", size=11, anchor="middle",
                   color=INK if k < t else MUTED)
        width = theory.e_t(t, A) + 1
        cell = 21
        for v in range(16):
            inside = v < width
            s.rect(300 + v * cell, y + 4, cell - 3, 22, kind="trust" if inside else "white", rx=2,
                   sw=1.0)
        s.text(700, y + 19, str(theory.e_t(t, A)), size=F_SMALL, anchor="end", mono=True)
        s.text(936, y + 19, f"{theory.gamma(t, A):,}", size=F_SMALL, anchor="end", mono=True)
    s.text(300, 424, "shaded: the values r can still take (one example interval at its lowest position)",
           size=11.5, color=MUTED)

    s.text(24, 462, "(c)  Eq. (4): s⁽¹⁰⁾ = 256·q⁽⁶⁾ᵀk⁽⁶⁾ + 16·(q⁽⁶⁾ᵀr_k + r_qᵀk⁽⁶⁾) + r_qᵀr_k + b",
           size=F_BODY, bold=True)
    tb = theory.term_budget(A)
    xb, wb, yb = 24, 912, 480
    parts = [("q6 × q6", tb["q6q6"], "spec"), ("cross terms", tb["cross"], "trust"), ("r × r", tb["rr"], "con")]
    x = xb
    for name, frac, kind in parts:
        w = max(wb * frac, 3)
        s.rect(x, yb, w, 34, kind=kind, rx=2)
        x += w
    s.text(xb + wb * tb["q6q6"] / 2, yb + 22, f"q⁽⁶⁾ᵀk⁽⁶⁾ term: {100 * tb['q6q6']:.1f}% of the worst-case budget",
           size=F_SMALL, anchor="middle", bold=True)
    xc = xb + wb * tb["q6q6"]
    s.line([(xc + wb * tb["cross"] / 2, yb + 34), (xc + wb * tb["cross"] / 2, yb + 56)], color=INK, head=False)
    s.text(xc + wb * tb["cross"] / 2 - 6, yb + 70, f"cross terms {100 * tb['cross']:.1f}%", size=F_SMALL, anchor="end")
    s.line([(xb + wb - 1, yb + 34), (xb + wb - 1, yb + 86)], color=INK, head=False)
    s.text(xb + wb - 6, yb + 98, f"r_qᵀr_k {100 * tb['rr']:.2f}%", size=F_SMALL, anchor="end")
    s.text(24, 592, "Numbers from accord/theory.py for the anchor (b_r, b_p) = (10, 6), d_s = 16, x̄ = 512.",
           size=11.5, color=MUTED)
    return s


# ======================================================================================= CA-ARCS
def fig_ca_arcs_flow() -> SVG:
    s = SVG(W, 676, "CA-ARCS for one destination (Algorithm 1, accord/certify.py)",
            "CA-ARCS starts from q6 intervals for the destination's 15 candidates. While slack remains and the "
            "requested Top-R is open it prunes groups that satisfy Eq. (7) and reveals the (candidate, plane) with the "
            "highest gap gain per cost. It ends with a full-degree witness, a 2-to-1 rescue witness, or a refusal; all "
            "three go to the checker.")
    st = s.box(200, 14, 560, 58, "Destination i, request R_i ∈ {1, 2}",
               [("q6 intervals for its 15 candidates; slack S bounds the plane transactions W", SUB)],
               kind="spec")
    d1 = s.decision(270, 102, 420, 56, "W < S and Top-R_i open?", size=F_SMALL)
    s.line([st["b"], d1["t"]], color=INK)
    p1 = s.box(270, 192, 420, 56, "Prune", [("every group G with max U_G < min L of the proposal (Eq. 7)", SUB)],
               kind="spec")
    p2 = s.box(270, 270, 420, 74, "Reveal one plane", [("the (candidate, plane) of highest gap gain per cost;", SUB),
                                                       ("the query's plane too if still hidden (W, WQ += 1)", SUB)],
               kind="spec")
    p3 = s.box(270, 366, 420, 56, "Bounds (5)", [("interval hull of the score from the disclosed bits", SUB)],
               kind="spec")
    s.line([d1["b"], p1["t"]], color=INK)
    s.text(488, 182, "yes", size=F_SMALL, color=MUTED)
    s.line([p1["b"], p2["t"]], color=INK)
    s.line([p2["b"], p3["t"]], color=INK)
    s.line([p3["l"], (230, 394), (230, 130), d1["l"]], color=INK)
    s.text(222, 262, "loop", size=F_SMALL, anchor="end", color=MUTED)
    # exits
    s.line([d1["r"], (740, 130), (740, 452)], color=INK)
    s.label(726, 122, "no", color=INK)
    d2 = s.decision(545, 452, 390, 56, "Top-R_i closes (6)?", ["strictly, or by the fixed tie order"], size=F_SMALL)
    o1 = s.box(24, 452, 380, 56, "Full-degree witness", [("r_claim = R_i, members, masks, tie flag", SUB)],
               kind="spec", sw=2.0)
    s.line([d2["l"], o1["r"]], color=INK)
    s.label(474, 474, "yes", color=INK)
    d3 = s.decision(545, 534, 390, 64, "R_i = 2, Top-1 closes and", ["the frame's omission budget admits i?"],
                    size=F_SMALL)
    s.line([d2["b"], d3["t"]], color=INK)
    s.text(748, 528, "no", size=F_SMALL, color=MUTED)
    o2 = s.box(24, 538, 380, 56, "2 → 1 rescue witness", [("r_claim = 1, rescue flag set (Eqs. 12–13)", SUB)],
               kind="spec", sw=2.0)
    s.line([d3["l"], o2["r"]], color=INK)
    s.label(474, 560, "yes", color=INK)
    o3 = s.box(545, 616, 390, 52, "Refusal: r_claim = 0", [("no members: no payload, no authority", SUB)],
               kind="white", sw=2.0)
    s.line([d3["b"], o3["t"]], color=INK)
    s.text(748, 610, "no", size=F_SMALL, color=MUTED)
    s.box(24, 616, 500, 52, None, [("scheduler 'gap' (default) or 'level' changes the work W, never soundness:", SUB),
                                   ("Lemma 1 holds for any order. Every outcome goes to the checker.", SUB)],
          kind="note", align="left", size=F_SMALL)
    return s


# ======================================================================================= rescue
def fig_rescue_bound() -> SVG:
    s = SVG(W, 470, "Omission-bounded 2-to-1 rescue (accord/rescue.py, Eqs. 12–13)",
            "The bound Omega_{a,b} on how far the omitted messages of rescued destinations can move the gap between "
            "the base winner a and a rival b, composed as accord/rescue.py evaluates it in integer arithmetic, and the "
            "three places that evaluate the predicate: the sidecar advisorily, the checker with its own budget, and "
            "the gate in Adm_C.")
    s.text(24, 30, "Ω_{a,b}: how far the omitted messages can move the gap z_a − z_b (integer, with ceilings)",
           size=F_BODY, bold=True)
    chain = [("Σ ω_i", ["omission bounds of", "the rescued dest."]),
             ("⌈Σω / N⌉ + 1", ["pooled vector;", "one RNE step"]),
             ("× L_ρ", ["activation:", "ReLU, L_ρ = 1"]),
             ("× ‖W_G,a − W_G,b‖₁", ["row difference", "of the head"]),
             ("⌈· / 2^s_out⌉ + 2", ["output shift;", "one RNE per logit"])]
    x = 24
    boxes = []
    for k, (t, ls) in enumerate(chain):
        w = 160 if k != 3 else 190
        b = s.box(x, 48, w, 78, t, [(l, SUB) for l in ls], kind="con", title_size=F_SMALL + 0.5)
        boxes.append(b)
        x += w + 22
    for a_, b_ in zip(boxes, boxes[1:]):
        s.line([a_["r"], b_["l"]], color=ARROW["con"])
    s.box(24, 146, 912, 64, "Predicate (13): rescue only if   M_{a,b} > Ω_{a,b}   for every rival b ≠ a",
          [("M_{a,b} = z_B,a − z_B,b − Ω^all_{a,b}, where Ω^all uses the contract's cap ω̄ on every committed message",
            SUB)], kind="white", sw=2.0)
    s.text(24, 248, "evaluated three times, independently", size=F_BODY, bold=True)
    s.box(24, 262, 290, 110, "Sidecar (advisory)", [("RescueBudget.would_admit(i)", MOD),
                                                    ("sets rescue_ok for CA-ARCS;", SUB),
                                                    ("may be wrong or hostile", SUB)], kind="spec", align="left",
          size=F_SMALL)
    s.box(335, 262, 290, 110, "Checker (authoritative)", [("its own RescueBudget.admit(i)", MOD),
                                                          ("fails: reason 12,", SUB), ("rescue_predicate", SUB)],
          kind="trust", align="left", size=F_SMALL)
    s.box(646, 262, 290, 110, "Gate, inside Adm_C", [("rescue_predicate(c, z_B, Σω)", MOD),
                                                     ("on the omitted total of the frame", SUB),
                                                     ("from the grants in the GCT", SUB)], kind="trust",
          align="left", size=F_SMALL)
    s.box(24, 392, 912, 64, None,
          [("A rescue removes a relation, never alters one: the committed Top-1 is still certified against the", SUB),
           ("reference. Output saturation is outside the composition: RangeOK refuses a correction that would saturate.",
            SUB)], kind="note", align="left", size=F_SMALL)
    return s


# ======================================================================================= contract
def fig_contract_flow() -> SVG:
    s = SVG(W, 560, "One frozen contract shared by every part of the repository",
            "The C_q10 manifest comes from a trained model through accord.export, or from accord.demo for tests. The "
            "Python reference model reads it directly; contract/gen_contract.py writes it into the C++ header of the "
            "three kernels; the PS driver and the board scripts take it as an argument; the golden vectors of the C "
            "simulation are computed by the reference model under the same contract.")
    s.region(10, 10, 940, 150, "spec_bg", "Where a contract comes from")
    a1 = s.box(24, 46, 196, 100, "Trained network", [("accord.train.cli", MOD), ("train · export", SUB),
                                                     ("qparams.npz, calib.npz", SUB)], kind="white", size=F_SMALL)
    a2 = s.box(246, 46, 320, 100, "accord.export.cli", [("checks the integer tables (qparams.py)", SUB),
                                                        ("fits exit threshold, degree LUT and", SUB),
                                                        ("output range on the held-out split", SUB)],
               kind="white", size=F_SMALL)
    a3 = s.box(592, 46, 344, 100, "accord.demo contracts", [("hls_test_contract, stress contract,", SUB),
                                                           ("Contract.random: self-consistent", SUB),
                                                           ("contracts for tests (not trained)", SUB)],
               kind="white", size=F_SMALL)
    s.line([a1["r"], a2["l"]], color=INK)
    con = s.box(300, 196, 360, 74, "C_q10 manifest  ·  contract.json", [("accord/contract.py: Contract.to_json()", MOD),
                                                                      ("frozen; read-only for every block", SUB)],
                kind="con", sw=2.2)
    s.line([a2["b"], (406, 196)], color=ARROW["con"])
    s.line([a3["b"], (764, 180), (600, 180), (600, 196)], color=ARROW["con"])
    cons = [
        ("1  Integer reference model", ["accord/: arith, certify, checker,", "gate, rescue, policy, pipeline"], 24),
        ("2  C++17 kernels of the IPs", ["gen_contract.py writes the header;", "producer and checker IPs (hls/)"], 335),
        ("3  Block design and the board", ["overlay parameters from the manifest;", "hw/ scripts take contract.json"], 646),
    ]
    for t, ls, x in cons:
        b = s.box(x, 316, 290, 84, t, [(l, SUB) for l in ls], kind="white", size=F_SMALL, title_size=F_BODY)
        s.line([(480, 270), (480, 292), (b["cx"], 292), (b["cx"], 316)], color=ARROW["con"])
    s.region(10, 424, 940, 122, "trust_bg", "Kept equal by tests")
    s.box(24, 458, 290, 74, "Golden vectors", [("scripts/make_golden.py: the reference", SUB),
                                               ("runs the frames; csim compares bits", SUB)], kind="white",
          size=F_SMALL)
    s.box(335, 458, 290, 74, "Header up to date", [("gen_contract.py --check exits 1", SUB),
                                                   ("if the header differs", SUB)], kind="white", size=F_SMALL)
    s.box(646, 458, 290, 74, "Model = integer pipeline", [("NumPy backend of functional.py", SUB),
                                                          ("equals accord/ bit for bit", SUB)], kind="white",
          size=F_SMALL)
    return s


# ======================================================================================= training
def fig_training_export() -> SVG:
    L = ledger()["training"]
    s = SVG(W, 606, "Training and export path (accord/train, accord/export)",
            "CIFAR-100 with a recorded train / held-out split trains the SBE and the relation path together with "
            "quantization-aware training, a combined loss and six penalties at the paper's weights. Export writes the "
            "integer tables and a calibration split; accord.export fits the exit threshold, degree LUT and output "
            "range and writes the contract. The SBE goes to QONNX and FINN.")
    s.region(10, 10, 940, 300, "ps_bg", "Train  (python -m accord.train.cli train)")
    d = s.box(24, 46, 200, 84, "CIFAR-100", [("torchvision; recorded", SUB), ("train / held-out split", SUB),
                                             ("train/data.py", MOD)], kind="white", size=F_SMALL)
    sbe = s.box(250, 46, 220, 84, "SBE", [("Brevitas CNN, q3–q6 roles", SUB), ("→ z_B and lattice H", SUB),
                                          ("model/sbe.py", MOD)], kind="base", size=F_SMALL)
    rel = s.box(496, 46, 440, 84, "Relation path, same integer arithmetic",
                [("RNE = torch.round; hard Top-R forward, soft backward;", SUB),
                 ("tables by round(clamp(·)), straight-through gradients", SUB),
                 ("model/functional.py, model/relation.py", MOD)], kind="spec", size=F_SMALL)
    s.line([d["r"], sbe["l"]], color=INK)
    s.line([sbe["r"], rel["l"]], color=INK)
    s.text(24, 160, "loss = CE(z_B) + CE(z_B + Δz_G) + Σ_k w_k · penalty_k     (train/loop.py, train/penalties.py)",
           size=F_SMALL, bold=True)
    names, vals = L["penalty_weights"]["order"], L["penalty_weights"]["values"]
    x = 24
    bw = (912 - 5 * 12) / 6
    for n, v in zip(names, vals):
        s.rect(x, 172, bw, 52, kind="white", rx=5)
        s.text(x + bw / 2, 192, n, size=F_SMALL, anchor="middle", within=(x, x + bw))
        s.rect(x + 10, 202, (bw - 84) * v / max(vals), 12, kind="spec", rx=2, sw=1.0)
        s.text(x + bw - 8, 212, f"w = {v:g}", size=11.5, anchor="end", color=MUTED)
        x += bw + 12
    opt = (f"{L['optimizer']} · {L['epochs']} epochs · {L['warmup_epochs']}-epoch warm-up · {L['schedule']} "
           f"{_pow10(L['lr_start'])} → {_pow10(L['lr_end'])} · batch {L['batch']} · weight decay "
           f"{_pow10(L['weight_decay'])} · {L['seeds']} seeds")
    s.box(24, 238, 912, 58, None, [(opt, dict(size=F_SMALL, bold=True)),
                                   ("bit allocation (train/bitalloc.py): greedy, the bit that lowers Σ_l Ω_l 4^(−b_l) "
                                    "most per stored bit", SUB)], kind="white", align="left", size=F_SMALL)
    s.region(10, 324, 940, 268, "con_bg", "Export  (accord.train.cli export, then accord.export.cli)")
    e1 = s.box(24, 360, 200, 100, "Checkpoint", [("runs/seed*/last.pt", MOD), ("accord.train.cli", SUB),
                                                 ("export", SUB)], kind="white", size=F_SMALL)
    e2 = s.box(250, 360, 210, 46, "qparams.npz", [("integer tables", SUB)], kind="white", size=F_SMALL)
    e3 = s.box(250, 414, 210, 46, "calib.npz", [("held-out H, z_B, labels", SUB)], kind="white", size=F_SMALL)
    e4 = s.box(486, 360, 226, 100, "accord.export.cli", [("checks the tables;", SUB), ("calibrate.py fits exit", SUB),
                                                       ("threshold, degree LUT,", SUB), ("output range", SUB)],
               kind="white", size=F_SMALL)
    e5 = s.box(738, 360, 198, 100, "contract.json", [("+ report: statistics of", SUB), ("the calibration split,", SUB),
                                                     ("not test results", SUB)], kind="con", sw=2.0, size=F_SMALL)
    s.line([(224, 383), (250, 383)], color=INK)
    s.line([(224, 437), (250, 437)], color=INK)
    s.line([(460, 383), (486, 383)], color=INK)
    s.line([(460, 437), (486, 437)], color=INK)
    s.line([e4["r"], e5["l"]], color=ARROW["con"], sw=1.8)
    s.line([(110, 460), (110, 530)], color=INK)
    q1 = s.box(24, 530, 300, 50, "SBE → QONNX", [("export/to_qonnx.py: split at the lattice", SUB)], kind="base",
               size=F_SMALL)
    q2 = s.box(348, 530, 300, 50, "FINN dataflow build", [("export/finn_build.py, for the Ultra96-V2", SUB)],
               kind="base", size=F_SMALL)
    s.line([q1["r"], q2["l"]], color=INK)
    s.box(672, 530, 264, 50, None, [("next: gen_contract.py → kernels", SUB), ("(figure: one frozen contract)", SUB)],
          kind="note", size=F_SMALL)
    return s


# ======================================================================================= hardware
def _fifo_words(n: int) -> int:
    d = 16
    while d < n:
        d *= 2
    return d


def fig_hw_ips() -> SVG:
    from accord import stream as st
    from accord.config import ENVELOPE as E
    size = st.sizes(A, 10)
    fw = {q: _fifo_words(d * size[q]) for q, d in (("base", E.q_base), ("witness", E.q_witness), ("evidence", A.NONREUSE),
                                                    ("out", E.q_out))}
    s = SVG(W, 718, "Block design of the relation-path overlay: two HLS IPs and the RTL shell between them",
            "The design of hw/pl/accord_overlay.tcl by trust layer. Base path: one DMA, the Base FIFO to the checker IP "
            "and the output FIFO back to the PS. Speculative layer: a second DMA that feeds the producer IP, which "
            "writes the evidence queue, the witness queue and the payload buffer. Trusted layer: the checker IP, "
            "which reads the Base FIFO and the two queues, reads granted rows through the read port of the payload "
            "buffer and is the only writer of the output stream, and the deadline timer. The queues, the payload "
            "buffer, the timer and a probe the PS can read are instances inside one cell, the RTL shell. Nothing of "
            "the speculative layer is on the base path; the one signal into it from the trusted layer is the count of "
            "retired frames.")

    def inside(b):                                      # an instance inside the cell `shell`: dashed inner outline
        s.rect(b["x"] + 4, b["y"] + 4, b["w"] - 8, b["h"] - 8, rx=4, sw=1.0, dash="3 3", fill="none", stroke=MUTED)
        return b
    # PS column
    s.region(10, 10, 150, 622, "ps_bg", "PS")
    s.box(22, 52, 126, 160, "dma_base", [("MM2S: base", SUB), ("packets", SUB), ("S2MM: output", SUB), ("packets", SUB)],
          kind="ps", size=F_SMALL)
    s.box(22, 370, 126, 96, "dma_producer", [("MM2S: frame", SUB), ("packets", SUB)], kind="ps", size=F_SMALL)
    inside(s.box(22, 232, 126, 118, "probe", [("queues, ages,", SUB), ("payload ports;", SUB), ("read by the PS", SUB)],
                 kind="white", size=F_SMALL))
    s.box(22, 496, 126, 122, "AXI4-Lite", [("start once;", SUB), ("scheduler, slack,", dict(size=12.0, color=MUTED)),
                                           ("burst, counters,", SUB), ("probe (no lines)", SUB)], kind="ps", size=F_SMALL)
    # base path
    s.region(170, 10, 432, 216, "base_bg", "Base path")
    out_f = inside(s.box(184, 52, 406, 50, "out_fifo", [(f"{E.q_out} packets · {fw['out']} + 1 words", SUB)], kind="base", size=F_SMALL))
    base_f = inside(s.box(184, 150, 406, 56, "base_fifo  (the Base FIFO)", [(f"{E.q_base} packets · {fw['base']} + 1 words", SUB)],
                          kind="base", size=F_SMALL))
    # speculative layer
    s.region(170, 240, 432, 392, "spec_bg", "Speculative layer")
    s.box(184, 282, 190, 336, "accord_producer", [("HLS IP 1", SUB), ("", SUB), ("integer trunk", SUB), ("admission, NRE", SUB),
                                                  ("CA-ARCS", SUB), ("", SUB), ("frame window:", SUB),
                                                  (f"{A.NONREUSE} frames in flight;", SUB), ("skips frames that", SUB),
                                                  ("have left already", SUB), ("", SUB), ("no grant leaves", SUB),
                                                  ("or enters here", SUB)], kind="spec", size=F_SMALL)
    pay = inside(s.box(402, 282, 188, 112, "payload_buffer", [(f"memory · {size['payload']} words", SUB),
                                                              (f"{A.NONREUSE} frame slots of {A.N} rows", SUB), ("port A: write", SUB),
                                                              ("port B: read only", SUB)], kind="spec", size=F_SMALL))
    ev_f = inside(s.box(402, 408, 188, 58, "evidence_fifo", [(f"{A.NONREUSE} packets · {fw['evidence']} + 1", SUB)], kind="spec",
                        size=F_SMALL))
    wi_f = inside(s.box(402, 480, 188, 58, "witness_fifo", [(f"{E.q_witness} records · {fw['witness']} + 1", SUB)], kind="spec",
                        size=F_SMALL))
    # trusted layer
    s.region(612, 10, 338, 622, "trust_bg", "Trusted layer")
    s.box(626, 52, 310, 476, "accord_checker", [("HLS IP 2", SUB), ("", SUB), ("frame ID and non-reuse window", SUB),
                                                ("independent checker", SUB), ("Graph Commit Table", SUB),
                                                ("replay: granted rows only,", SUB), ("epoch, IDs, CRC of each", SUB),
                                                ("messages, shadow state", SUB), ("the one Commit (Eq. 2)", SUB), ("", SUB),
                                                ("only writer of the output stream", SUB)], kind="trust", size=F_SMALL)
    inside(s.box(626, 556, 310, 64, "deadline_timer", [("one age counter per frame in the system", SUB)], kind="trust",
                 size=F_SMALL))
    # streams
    s.line([(148, 178), base_f["l"]], color=ARROW["base"])
    s.line([base_f["r"], (626, 178)], color=ARROW["base"])
    s.line([(626, 77), out_f["r"]], color=ARROW["trust"])
    s.line([out_f["l"], (148, 77)], color=ARROW["trust"])
    s.line([(148, 418), (184, 418)], color=ARROW["ps"])
    for b, col in ((ev_f, ARROW["spec"]), (wi_f, ARROW["spec"])):
        s.line([(374, b["cy"]), b["l"]], color=col)
        s.line([b["r"], (626, b["cy"])], color=col)
    # payload: written by the producer, read by the checker for granted rows (the granted path)
    s.line([(374, pay["cy"]), pay["l"]], color=ARROW["spec"])
    s.line([pay["r"], (626, pay["cy"])], color=ARROW["trust"], sw=1.8)
    s.line([(700, 556), (700, 528)], color=ARROW["trust"])
    s.label(712, 547, "expired", color=ARROW["trust"], bg_fill="#F1FAF8", anchor="start")
    # frames that have left the gate, for the producer's frame window
    s.line([(626, 590), (374, 590)], color=ARROW["trust"], dash="5 4")
    s.label(500, 584, "retired frames", color=ARROW["trust"], bg_fill="#FFF8F0")
    s.box(10, 646, 940, 62, None,
          [("Dashed inner outline: an instance inside the one cell shell (hw/rtl/accord_pl_shell.v), the RTL that hw/sim simulates and hw/formal checks.", dict(size=12.5, color=MUTED)),
           ("Queue depths in packets are the paper's (Fig. 1): Base FIFO 4, witness 32, output 4; evidence queue and payload buffer hold 4 frames.", SUB),
           ("Depths in words are for the anchor packet sizes; contract/gen_contract.py --overlay-params gives them for a contract.", SUB)],
          kind="note", align="left", size=F_SMALL)
    return s


def fig_record_layouts() -> SVG:
    from accord import stream as st
    size = st.sizes(A, 10)
    s = SVG(W, 980, "Stream packets and the payload buffer word by word (accord/stream.py)",
            "Every packet as a strip of 32-bit words, not to scale: the header word with frame ID, epoch and kind; the "
            "base packet; the producer's frame packet; the evidence packet with the score words; the payload buffer "
            "with its frame slots, and a payload row with its two tag words; a witness record with the bit fields of "
            "its second and third word; the end record; and the output packet with its flag word.")
    XL, X0, X1 = 24, 250, 936

    def row(y, name, words, note, cells, kind):
        """cells: (label, relative width). One strip of words from X0 to X1."""
        s.text(XL, y + 18, name, size=F_BODY, bold=True)
        s.text(XL, y + 36, f"{words} word{'s' if words != 1 else ''}", size=F_SMALL, color=MUTED, mono=True)
        if note:
            s.text(XL, y + 52, note, size=11.5, color=MUTED)
        total = sum(w for _, w in cells)
        x = X0
        for label, w in cells:
            cw = (X1 - X0) * w / total
            s.rect(x, y + 4, cw, 34, kind=kind, rx=2, sw=1.0)
            s.text(x + cw / 2, y + 26, label, size=11.5, anchor="middle", within=(x, x + cw))
            x += cw

    def bits(y, name, fields):
        """fields: (label, hi, lo, relative width) of one 32-bit word, MSB left; the bit range is written below."""
        s.text(XL + 20, y + 18, name, size=F_SMALL, color=MUTED)
        total = sum(f[3] for f in fields)
        x = X0
        for label, hi, lo, rw in fields:
            cw = (X1 - X0) * rw / total
            s.rect(x, y, cw, 26, kind="white" if label else "note", rx=1, sw=0.9, fill=None if label else "#EFEFEF")
            if label:
                s.text(x + cw / 2, y + 17, label, size=11.5, anchor="middle", within=(x, x + cw))
            s.text(x + cw / 2, y + 38, str(hi) if hi == lo else f"{hi}:{lo}", size=10, color=MUTED, anchor="middle")
            x += cw

    y = 14
    s.text(XL, y + 18, "Header word", size=F_BODY, bold=True)
    s.text(XL, y + 36, "first word of a base, frame,", size=11.5, color=MUTED)
    s.text(XL, y + 50, "evidence, witness, output packet", size=11.5, color=MUTED)
    bits(y + 4, "", [("kind", 31, 28, 4), ("replay epoch (16 bits)", 27, 12, 16), ("frame ID (12 bits)", 11, 0, 12)])
    y += 68
    row(y, "Base packet", size["base"], "PS → Base FIFO → checker",
        [("header", 1.6)] + [(f"z_B[{c}]", 1) for c in range(4)] + [("…", 0.7), ("z_B[9]", 1)], "base")
    y += 66
    row(y, "Frame packet", size["frame"], "PS → producer, own channel",
        [("copy of the base packet", 2.6), ("H[0][0..3]", 1.3), ("…  lattice: four 8-bit entries per word  …", 4), ("H[15][124..127]", 1.8)],
        "spec")
    y += 66
    row(y, "Evidence packet", size["evidence"], "producer → checker (A5)",
        [("header", 1.0), ("q[0]: 8 words", 1.5), ("k[0]: 8 words", 1.5), ("…  q10 words in 16-bit fields, two per word  …", 4.2),
         ("q[15]", 1.0), ("k[15]", 1.0)], "spec")
    y += 68
    row(y, "Payload buffer", size["payload"], "memory, speculative layer",
        [(f"slot {k}: rows 0 … {A.N - 1}", 1) for k in range(A.NONREUSE)], "con")
    s.text(X0, y + 54, f"slot of a frame = frame ID mod {A.NONREUSE}; written by the producer IP, read by the checker IP for granted rows only",
           size=11.5, color=MUTED)
    y += 72
    row(y, "Payload row", size["payload_row"], "in a slot of the buffer",
        [("P: 24 q8 values, four per word (6 words)", 6), ("tag word 1", 1.7), ("tag word 2", 1.7)], "con")
    y += 60
    bits(y, "tag word 1", [("", 31, 28, 2), ("owner: source token (12 bits)", 27, 16, 8), ("CRC-16 of the row", 15, 0, 8)])
    y += 46
    bits(y, "tag word 2", [("", 31, 28, 2), ("frame ID of the row (12 bits)", 27, 16, 8), ("row epoch (16 bits)", 15, 0, 8)])
    y += 58
    row(y, "Witness record", size["witness"], "producer → checker: a claim",
        [("header", 1.1), ("word 1", 1), ("word 2", 1), ("members", 1.2), ("cmask: one byte per candidate, 4 words", 4)], "spec")
    y += 60
    bits(y, "word 1", [("", 31, 17, 3), ("rescue", 16, 16, 2), ("tie", 15, 15, 2), ("member count", 14, 12, 3.4), ("claimed degree", 11, 10, 3.6),
                       ("requested degree", 9, 8, 4), ("destination", 7, 0, 4)])
    y += 46
    bits(y, "word 2", [("", 31, 24, 4), ("query plane mask", 23, 16, 8), ("digest (16 bits)", 15, 0, 10)])
    y += 58
    row(y, "End record", size["witness"], "closes the frame's records",
        [("header, kind 1", 2), ("zero", 6)], "spec")
    y += 66
    row(y, "Output packet", size["out"], "checker → PS, once per frame",
        [("header", 1.6), ("flags", 1)] + [(f"z[{c}]", 1) for c in range(3)] + [("…", 0.7), ("z[9]", 1)], "trust")
    y += 60
    bits(y, "flags", [("", 31, 8, 2), ("ID accepted", 7, 7, 3), ("no fault", 6, 6, 2.6), ("DeadlineOK", 5, 5, 3), ("RangeOK", 4, 4, 2.6),
                      ("ReplayOK", 3, 3, 2.6), ("Adm_C", 2, 2, 2.2), ("exit", 1, 1, 1.6), ("c (Commit)", 0, 0, 3)])
    y += 58
    s.text(XL, y + 6, "Not to scale; bit ranges under the fields, grey: unused. Sizes for the anchor (N = 16, D = 128, d_s = 16, "
           "d_c = 24, 10 classes).", size=11.5, color=MUTED)
    s.text(XL, y + 22, "hls/include/accord_stream.h and accord/stream.py produce the same words; tests/test_stream.py compares "
           "them on both design points.", size=11.5, color=MUTED)
    s.h = int(y + 36)
    return s


def fig_word_lengths() -> SVG:
    from accord.demo import hls_test_contract
    from accord.widths import role_formats, signal_widths
    c = hls_test_contract()
    w = signal_widths(c)
    rf = role_formats(c)
    s = SVG(W, 690, "Word lengths of the relation path: role formats of the paper and the accumulators derived from the contract",
            "The datapath from the lattice to the logit correction as a chain of signals. Purple: stored values in the "
            "role formats the paper fixes. White: accumulators whose signed width is derived from those formats and the "
            "frozen tables, with the bound on the magnitude each one can take. Shown for the contract of the C simulation.")
    X0, SC = 200, 13.0          # x of bit 0, pixels per bit

    def bar(y, name, nbits, kind, what, bound=None):
        s.text(X0 - 12, y + 17, name, size=F_SMALL, anchor="end", mono=kind == "white")
        s.rect(X0, y + 2, nbits * SC, 22, kind=kind, rx=2, sw=1.1)
        s.text(X0 + nbits * SC / 2, y + 18, f"{nbits} bits", size=F_SMALL, anchor="middle", bold=True)
        tail = what if bound is None else f"|x| ≤ {bound:,}  ·  {what}"
        s.text(X0 + nbits * SC + 10, y + 18, tail, size=11.5, color=MUTED)

    y = 14
    groups = [
        ("Trunk", [("lattice entry H", A.H_BITS, "con", "input format", None),
                   ("W_TRUNK_ACC", w["TRUNK_ACC"]["bits"], "white", "H W before its shift", w["TRUNK_ACC"]["bound"]),
                   ("score word q, k", rf["score word (q, k)"], "con", "q10: q6 proposal code + 4 residual planes", None),
                   ("payload P", rf["payload"], "con", "q8", None)]),
        ("Scores and bounds", [("W_SCORE_ACC", w["SCORE_ACC"]["bits"], "white", "q·k + b and every corner of Eq. (5)", w["SCORE_ACC"]["bound"]),
                               ("W_SCORE", w["SCORE"]["bits"], "white", "after the contract's rounding", w["SCORE"]["bound"])]),
        ("Messages", [("gate g", rf["gate"], "con", "q5", None), ("shift κ", rf["shift exponent"], "con", "q4", None),
                      ("W_MSG_ACC", w["MSG_ACC"]["bits"], "white", "B_β p", w["MSG_ACC"]["bound"]),
                      ("W_MSG_SCALED", w["MSG_SCALED"]["bits"], "white", "g 2^κ B_β p", w["MSG_SCALED"]["bound"]),
                      ("W_MSG", w["MSG"]["bits"], "white", "after Q_msg (the contract's ω)", w["MSG"]["bound"]),
                      ("W_DEST_SUM", w["DEST_SUM"]["bits"], "white", "R_max messages", w["DEST_SUM"]["bound"]),
                      ("shadow state m_i", min(rf["shadow state"], 24), "con", "q24, saturating", None)]),
        ("Correction", [("W_POOL_SUM", w["POOL_SUM"]["bits"], "white", "sum over the destinations", w["POOL_SUM"]["bound"]),
                        ("W_POOLED", w["POOLED"]["bits"], "white", "N⁻¹ Σ m_i", w["POOLED"]["bound"]),
                        ("W_HEAD_ACC", w["HEAD_ACC"]["bits"], "white", "W_G ρ(·)", w["HEAD_ACC"]["bound"]),
                        ("W_DZ", w["DZ"]["bits"], "white", "Δz_G", w["DZ"]["bound"])]),
    ]
    for title, rows in groups:
        s.text(24, y + 14, title, size=F_BODY, bold=True)
        y += 22
        for name, nbits, kind, what, bound in rows:
            bar(y, name, nbits, kind, what, bound)
            y += 28
        y += 10
    legend(s, 24, y + 14, [("role format fixed by the paper (stored value)", "con"),
                           ("accumulator: width derived from the formats and the tables", "white")])
    s.text(24, y + 38, "Widths are signed. Contract of the C simulation (random tables, digest " + c.digest() + "); a trained contract gives its own "
           "W_* constants.", size=11.5, color=MUTED)
    s.text(24, y + 54, "contract/gen_contract.py writes them into the kernel header; the kernels narrow every signal to its width "
           "(ap_int<W> in synthesis).", size=11.5, color=MUTED)
    s.h = int(y + 68)
    return s


def fig_deadline_timer() -> SVG:
    s = SVG(W, 530, "The deadline timer of the trusted layer (hw/rtl/accord_deadline_timer.v)",
            "Frames enter the Base FIFO and retire from the checker IP in the same order, so the timer keeps a queue of "
            "saturating cycle counters, one per frame in the system. A counter starts when the header word of a base "
            "packet enters the Base FIFO and is released when the last word of an output packet leaves the checker "
            "IP. The head of the queue is the oldest frame; the checker IP is told when that frame is older than T_max. "
            "The timer also counts the output packets: the producer IP reads this count for its frame window.")
    from accord import shell
    from accord.demo import hls_test_contract
    guard, depth = _shell_guard(), shell.timer_depth(hls_test_contract())
    bits = (A.T_MAX).bit_length() + 1
    s.region(10, 10, 940, 310, "trust_bg", "accord_deadline_timer",
             note=f"expires at T_max − guard = {A.T_MAX - guard:,} cycles · {depth} counters of {bits} bits")
    obs = s.box(26, 62, 250, 96, "base packet entering", [("tvalid ∧ tready on the stream", SUB), ("into the Base FIFO;", SUB),
                                                          ("word 0 of every BASE_WORDS", SUB)], kind="base", size=F_SMALL)
    ret = s.box(26, 196, 250, 96, "output packet leaving", [("tvalid ∧ tready on the checker's", SUB), ("output stream; the last word", SUB),
                                                            ("of every OUT_WORDS", SUB)], kind="trust", size=F_SMALL)
    xs = []
    labels = [("head", "oldest"), ("", "next"), ("", "…"), ("tail", "newest")]
    for k, (tag, what) in enumerate(labels):
        x = 334 + k * 118
        b = s.box(x, 108, 104, 112, tag or " ", [(what, SUB), ("", SUB), (f"age[{bits - 1}:0]", dict(size=F_SMALL, mono=True)),
                                                 ("+1 per clock", SUB)], kind="white", size=F_SMALL)
        xs.append(b)
    s.line([obs["r"], (304, 110), (304, 88), (xs[3]["cx"], 88), (xs[3]["cx"], 108)], color=ARROW["base"])
    s.label(520, 82, "push: a new counter starts at 0", color=ARROW["base"], bg_fill="#F1FAF8")
    s.line([ret["r"], (322, 244), (xs[0]["cx"], 244), (xs[0]["cx"], 220)], color=ARROW["trust"])
    s.label(520, 252, "pop: the oldest frame has retired", color=ARROW["trust"], bg_fill="#F1FAF8", anchor="middle")
    cmp = s.box(820, 108, 118, 112, "compare", [("age of the", SUB), ("head", SUB), (f"> {A.T_MAX - guard:,}", dict(size=F_SMALL, mono=True))],
                kind="white", size=F_SMALL)
    s.line([(xs[0]["cx"] + 20, 220), (xs[0]["cx"] + 20, 232), (810, 232), (810, 164), cmp["l"]], color=ARROW["trust"])
    s.box(10, 334, 390, 88, "Producer IP", [("reads retired, the count of output packets: it takes", SUB),
                                            (f"frame a only when frame a − {A.NONREUSE} has retired (its slot is", SUB),
                                            ("free) and computes nothing if frame a itself has", SUB)], kind="spec", size=F_SMALL)
    s.box(414, 334, 536, 88, "Checker IP", [("looks at expired between any two pieces of its work, and for the last", SUB),
                                            ("time in the Commit itself (DeadlineOK): an expired frame retires z_B", SUB),
                                            ("and takes nothing more", SUB)], kind="trust", size=F_SMALL)
    s.line([(150, 292), (150, 334)], color=ARROW["trust"])
    s.label(162, 308, "retired", color=ARROW["trust"], anchor="start", bg_fill="#F1FAF8")
    s.line([(879, 220), (879, 334)], color=ARROW["trust"])
    s.label(868, 276, "expired", color=ARROW["trust"], anchor="end", bg_fill="#F1FAF8")
    s.box(10, 436, 940, 84, None,
          [("Packets are told apart by counting words, not by TLAST, so a DMA burst is timed frame by frame. The timer drives neither stream.", SUB),
           ("If a frame ever finds no free counter, expired stays high until reset: the gate then retires base logits only.", SUB),
           (f"It expires {guard:,} cycles before T_max: the longest piece of work between two looks, the output packet, and the way out for frames", SUB),
           (f"that waited behind it. So every frame has left by T_max. Proved by k-induction; {_timer_mutants()} mutated timers are each caught.", SUB)],
          kind="note", align="left", size=F_SMALL)
    return s


def fig_request_rule() -> SVG:
    from accord.demo import hls_test_contract
    c = hls_test_contract()
    ng, npi, nt = c.class_shape()
    s = SVG(W, 500, "The request rule and the tie order of the contract",
            "Left: the request R_i of a destination is read from a frozen table indexed by the winner and the rival "
            "class of the base logits and by three class codes of the destination: its candidate group, its packet "
            "class and its service class. Right: candidates with equal scores are ordered by their source key and then "
            "by their coordinate key; the two keys of every token are frozen in the contract.")
    s.region(10, 10, 560, 400, "con_bg", "Request rule  R_i = L(a, b★, γ_i, π_i, τ_i) ∈ {0, 1, 2}")
    zb = s.box(26, 56, 200, 86, "base logits z_B", [("winner a = argmax z_B", SUB), ("rival b★ = best other class", SUB)], kind="base", size=F_SMALL)
    cls = s.box(26, 170, 200, 132, "destination i", [("γ_i  candidate group", SUB), ("π_i  packet class", SUB), ("τ_i  service class", SUB),
                                                     ("frozen per destination", SUB)], kind="con", size=F_SMALL)
    lut = s.box(280, 96, 274, 150, "frozen table L", [(f"[{c.ncls}][{c.ncls}][{ng}][{npi}][{nt}] entries", dict(size=F_SMALL, mono=True)),
                                                      ("each 0, 1 or 2", SUB), ("", SUB), ("fitted on a calibration split", SUB),
                                                      ("to the measured gain of degree", SUB), ("1 and 2 per cell", SUB)],
                kind="con", size=F_SMALL)
    s.line([zb["r"], (280, 130)], color=ARROW["base"])
    s.line([cls["r"], (280, 214)], color=ARROW["con"])
    out = s.box(280, 284, 274, 100, "request R_i", [("0: no relation work for i", SUB), ("1 or 2: CA-ARCS certifies the top-R_i", SUB),
                                                    ("the checker recomputes it from z_B", SUB)], kind="white", size=F_SMALL)
    s.line([lut["b"], out["t"]], color=ARROW["con"])
    s.text(26, 340, "accord/policy.py: requests", size=F_SMALL, mono=True, color=MUTED)
    s.text(26, 358, "hls/include/accord_policy.h", size=F_SMALL, mono=True, color=MUTED)
    s.text(26, 376, "fit: fit_degree_lut", size=F_SMALL, mono=True, color=MUTED)

    s.region(584, 10, 366, 400, "con_bg", "Tie order (score, source, coordinate)")
    steps = [("1  larger score first", "scores are compared in C_q10"), ("2  then the smaller source key", "tie_source[j]"),
             ("3  then the smaller coordinate key", "tie_coord[j]")]
    y = 56
    for t, sub in steps:
        b = s.box(600, y, 334, 60, t, [(sub, MOD if "[" in sub else SUB)], kind="white", size=F_SMALL)
        if y > 56:
            s.line([(b["cx"], y - 16), b["t"]], color=ARROW["con"])
        y += 76
    src = [int(v) for v in c.tie_source[:8]]
    co = [int(v) for v in c.tie_coord[:8]]
    s.text(600, 300, "tokens 0…7 of the C-simulation contract", size=F_SMALL, color=MUTED)
    for k in range(8):
        x = 600 + k * 41.5
        s.rect(x, 310, 38, 24, kind="con", rx=2, sw=0.9)
        s.text(x + 19, 327, str(src[k]), size=F_SMALL, anchor="middle")
        s.rect(x, 338, 38, 24, kind="white", rx=2, sw=0.9)
        s.text(x + 19, 355, str(co[k]), size=F_SMALL, anchor="middle")
    s.text(600, 382, "top: source key · bottom: coordinate key", size=11.5, color=MUTED)
    s.text(600, 398, "(source, coordinate) pairs are distinct: a strict order", size=11.5, color=MUTED)
    s.box(10, 424, 940, 66, None,
          [("Both rules are frozen data of the contract manifest, so the producer, the checker and the reference read the same tables.", SUB),
           ("A tie is certified only at full disclosure, where bounds are exact scores, and the witness must flag it (tie_claim);", SUB),
           ("the checker recomputes the order from the two keys.", SUB)], kind="note", align="left", size=F_SMALL)
    return s


# ======================================================================================= verification
def _shell_guard() -> int:
    """Guard band of the deadline for the anchor sizes (accord.shell.guard on the test contract)."""
    from accord import shell
    from accord.demo import hls_test_contract
    return shell.guard(hls_test_contract())


def _rtl_ledgers() -> tuple:
    """(formal, co-simulation, synthesis estimate) as recorded in ledger/rtl_*.json."""
    return tuple(json.loads((ROOT / "ledger" / f"rtl_{k}.json").read_text(encoding="utf-8")) for k in ("formal", "cosim", "synth"))


def _rtl_defects() -> dict:
    """Numbers of RTL defects the tests inject, read from the test files themselves."""
    import re
    formal = (ROOT / "tests" / "test_formal.py").read_text(encoding="utf-8")
    cosim = (ROOT / "tests" / "test_cosim.py").read_text(encoding="utf-8")

    def entries(txt, name):
        block = txt[txt.index(f"{name} = ["):]
        return len(re.findall(r'^    \("', block[:block.index("\n]")], re.M))
    return {"proof": entries(formal, "PROOF_MUTANTS") + _timer_mutants(), "cone": entries(formal, "CONE_MUTANTS"),
            "cosim": entries(cosim, "COSIM_MUTANTS")}


def _timer_mutants() -> int:
    """Number of mutated timers in tests/test_overlay_flow.py, read from the test file itself."""
    import re
    txt = (ROOT / "tests" / "test_overlay_flow.py").read_text(encoding="utf-8")
    block = txt[txt.index("TIMER_MUTANTS = ["):]
    block = block[:block.index("\n]")]
    return len(re.findall(r'^    \("', block, re.M))


def _mutant_counts() -> tuple:
    """(all mutants, mutants in every run) of tests/test_hls_csim.py, read from the test file itself."""
    import re
    txt = (ROOT / "tests" / "test_hls_csim.py").read_text(encoding="utf-8")
    block = txt[txt.index("MUTANTS = ["):txt.index("# Equivalent in practice")]
    names = re.findall(r'^    \("([^"]+)",', block, re.M)
    sample = txt[txt.index("SAMPLE = {"):]
    sample = sample[:sample.index("}")]
    return len(names), len(re.findall(r'"([^"]+)"', sample))


def fig_verification_map() -> SVG:
    s = SVG(W, 1400, "What checks the ACCORD-IC claims in this repository",
            "The paper's model-level claims are checked by pytest against the integer reference; the C++ kernels are "
            "compared with the reference bit for bit, attacked, and mutated; host code, records and statistics have "
            "their own tests; the RTL shell between the PS and the two IPs is co-simulated, proved and read as a "
            "netlist; both IPs exist as Verilog from an open HLS tool and run with the shell under the PS driver. "
            "Statements about the RTL of Vitis HLS and about the board need the AMD tools or an Ultra96.")

    def group(y, kind, title, rows, status_kind="pass"):
        h = 40 + 46 * len(rows)
        s.region(10, y, 940, h, kind, title)
        for k, (what, by, st) in enumerate(rows):
            yy = y + 34 + k * 46
            s.box(24, yy, 912, 40, None, [], kind="white")
            s.text(36, yy + 17, what, size=F_SMALL, within=(24, 700))
            s.text(36, yy + 33, by, size=11.5, color=MUTED, mono=True, within=(24, 760))
            s.text(924, yy + 26, st, size=F_SMALL, anchor="end", bold=(st != "not run"),
                   color=INK if st != "not run" else MUTED)
        return y + h + 12

    y = 10
    y = group(y, "trust_bg", "Integer reference model (pytest)", [
        ("Lemma 1: an accepted witness is sound for every completion of the hidden bits",
         "test_checker.py, test_certify.py", "pass"),
        ("Lemmas 2–3, Eq. (8), Prop. 1, Cor. 1 against interval arithmetic and printed values",
         "test_theory.py, test_certify.py", "pass"),
        ("Theorem 1 against a hostile sidecar, forged and replayed grants, payload faults",
         "test_pipeline.py", "pass"),
        ("Theorem 2 at model level: each frame retires once; deadline and checker fault",
         "test_pipeline.py", "pass"),
        ("rescue: the omission bound holds, the predicate is monotone and keeps the winner",
         "test_rescue.py", "pass"),
    ])
    nmut, nsample = _mutant_counts()
    y = group(y, "spec_bg", "C++ kernels and the two IP top levels (tests/test_hls_csim.py, make csim)", [
        ("golden vectors from the reference, every output bit, on two contracts", "scripts/make_golden.py", "pass"),
        ("attacks a vector cannot express: modified, replayed or second grants, second Commit",
         "hls/tb/tb_accord.cpp", "pass"),
        ("the two IPs and the payload buffer: every golden case, stale packets, the frame window, bursts",
         "hls/tb/tb_accord.cpp, part 3", "pass"),
        ("word lengths: every narrowed signal checked; ap_int storage and datapaths as in synthesis",
         "make -C hls csim-range csim-apint", "pass"),
        (f"{nmut} mutants of the kernels and top levels must each fail the suite ({nsample} in every pytest run)",
         "ACCORD_FULL_MUTATION=1", f"{nmut} of {nmut}"),
        ("seeded campaigns: honest frames and 23 fault classes, zero events; safety mutants are detected",
         "test_model_campaign.py, ledger/model_campaign.json", "pass"),
    ])
    y = group(y, "ps_bg", "PL model, PS driver, build flow and statistics", [
        ("the C++ top levels and the Python model of the PL exchange the same words, on two contracts",
         "test_stream.py", "pass"),
        ("PS driver over a software PL with DMA TLAST semantics; the bring-up comparison",
         "test_driver.py, test_bringup.py, test_regmap.py", "pass"),
        (f"HLS and block-design scripts under recording stand-ins; deadline timer RTL, {_timer_mutants()} mutants",
         "test_overlay_flow.py (tclsh, Icarus Verilog)", "pass"),
        ("McNemar, TOST, Clopper–Pearson, bootstrap; the paper's derived numbers",
         "test_stats.py, test_ledger.py", "pass"),
    ])
    formal, cosim, _ = _rtl_ledgers()
    proved = [i for p in formal["proofs"] if p["kind"] == "prove" for i in p["instances"]]
    covers = sum(p["covers"] for p in formal["proofs"] if p["kind"] == "cover")
    bad = _rtl_defects()
    y = group(y, "base_bg", "The RTL shell between the PS and the two IPs (hw/rtl; open tools)", [
        (f"co-simulation with timed models of the two IPs and the PS: {len(cosim['scenarios'])} scenario runs reproduce their record",
         "test_cosim.py, hw/sim (Icarus Verilog, cocotb)", "pass"),
        (f"shell, control blocks, decoder, DMA and bridge proved by k-induction; all {covers} covers reached",
         "test_formal.py, hw/formal (SymbiYosys, Z3)", f"{len(proved)} of {len(proved)}"),
        ("layer separation read from the netlist: every output group depends on its allowed inputs only",
         "hw/formal/run.py --only cones (Yosys)", f"{len(formal['cones'])} of {len(formal['cones'])}"),
        (f"defects in the RTL: {bad['proof']} must fail a proof, {bad['cone']} the cone check, {bad['cosim']} the co-simulation",
         "ACCORD_FULL_MUTATION=1, ACCORD_FULL_COSIM=1", f"{sum(bad.values())} of {sum(bad.values())}"),
    ])
    T = _path_ledger()
    hos, dl = T["test"]["hostile"], T["test"]["deadline"]
    y = group(y, "trust_bg", "The whole path as RTL, with both IPs as generated Verilog (hw/gen, hw/path)", [
        (f"{T['test']['smoke']['frames'] + T['test']['smoke']['then_in_bursts']} frames under the unmodified PS driver: every word, flag and counter as in the reference",
         "test_path.py, hw/path (Verilator)", "pass"),
        (f"a producer that lies in {len(hos['attacks']) - 1} ways, {hos['frames']} frames: RTL and reference agree on every word",
         "hw/path/run.py --only hostile", "pass"),
        (f"a deadline in every phase of the service ({dl['deadlines_tried']:,}): the guard band covers what the checker needs",
         "hw/path/run.py --only deadline overload", "pass"),
        ("the committed Verilog is what the flow generates from the sources in the repository",
         "test_open_hls.py, hls/bambu/build.py --check (Bambu)", "pass"),
        ("a second contract, with other sizes and word lengths, generated and run in the same way",
         "hw/path/run.py --contract stress", "pass"),
        ("the overlay of the PYNQ-Z2 from the PS ports through its DMA: the same words, no AXI3 rule broken",
         "test_zynq.py, hw/pynq_z2/run.py (Verilator)", "pass"),
        ("its netlist repeats the RTL cycle for cycle; its bitstream, read back, is proved equal to the netlist",
         "hw/pynq_z2/run.py --netlist, hw/pynq_z2/readback.py (Yosys, nextpnr, Project X-Ray)", "pass"),
    ])
    s.rect(10, y, 940, 40 + 46 * 2, kind="note", rx=10, sw=1.6, dash="6 4")
    s.text(22, y + 22, "Needs the AMD tools or the board", size=F_TITLE, bold=True, color=MUTED)
    for k, (what, by) in enumerate([
            ("the paper's post-HLS proofs (SVA with PDR/BMC) and place and route on the output of Vitis HLS and Vivado",
             "hls/scripts/run_hls.tcl, hw/pl/build_overlay.sh"),
            ("the overlay on the board: equivalence with the model and the energy campaign",
             "hw/pl/build_overlay.sh, hw/ps/bringup.py, hw/measure/run_campaign.py")]):
        yy = y + 34 + k * 46
        s.box(24, yy, 912, 40, None, [], kind="white")
        s.text(36, yy + 17, what, size=F_SMALL)
        s.text(36, yy + 33, by, size=11.5, color=MUTED, mono=True)
        s.text(924, yy + 26, "not run", size=F_SMALL, anchor="end", color=MUTED)
    s.h = int(y + 40 + 46 * 2 + 10)
    return s


# ======================================================================================= repository
def fig_repo_map() -> SVG:
    s = SVG(W, 704, "Repository map", "The directories of the repository, what each holds, and how they feed each "
            "other: the contract and the reference model feed the kernels and their golden vectors; the ledger feeds "
            "the derived numbers and the figures. gnnacc/ is a separate accelerator with its own flow.")
    s.region(10, 10, 632, 684, "base_bg", "ACCORD-IC", note="Python, C++17, scripts")
    items = [
        ("accord/", "integer reference: arith, contract, certify, checker,", "gate, rescue, policy, pipeline, theory",
         "white"),
        ("accord/model, train, export", "SBE + relation path, QAT recipe, bit", "allocation; contract from a model",
         "white"),
        ("accord/stats, measure", "McNemar, TOST, Clopper–Pearson,", "bootstrap; board-record reduction", "white"),
        ("contract/", "gen_contract.py: manifest → C++ header", "for every kernel", "con"),
        ("hls/", "kernels and two IP top levels, C++17; scripts", "for Vitis HLS and an open HLS tool", "white"),
        ("scripts/, examples/", "golden vectors, derived numbers, figures;", "short programs to start from", "white"),
        ("ledger/", "values of the paper; records of campaigns,", "RTL runs and proofs; board runs (empty)", "white"),
        ("hw/, slurm/", "RTL, generated Verilog, simulations, proofs,", "estimate; block design, bring-up; jobs", "white"),
        ("tests/, docs/, notebooks/", "pytest suites; method, hardware, simulation,", "figures, a page to try it; the PS notebook", "white"),
    ]
    for k, (name, l1, l2, kind) in enumerate(items):
        y = 46 + k * 71
        s.box(24, y, 604, 62, None, [], kind=kind)
        s.text(36, y + 36, name, size=13.5, bold=True, mono=True, within=(30, 272))
        s.text(282, y + 26, l1, size=F_SMALL, within=(272, 622))
        s.text(282, y + 45, l2, size=F_SMALL, within=(272, 622))
    s.region(656, 10, 294, 684, "spec_bg", "gnnacc/", note="separate IP")
    gitems = [("hls/", ["kernel, 3 testbenches,", "21 configs, mutants"]),
              ("pynq/", ["driver, bit-exact model,", "emulated IP, GAT helper"]),
              ("notebooks/", ["CIFAR-100 GAT notebook,", "recorded PL-18 log"]),
              ("ultra96_overlay/", ["Vivado Tcl, build scripts,", "timing gate"]),
              ("tools/", ["resource model, exports,", "report parsers, copy"]),
              ("docs/", ["architecture, interface,", "notebook, revision notes"])]
    for k, (name, ls) in enumerate(gitems):
        y = 46 + k * 106
        s.box(670, y, 266, 92, name, [(l, SUB) for l in ls], kind="white", title_size=F_BODY)
    return s


# ======================================================================================= the RTL shell
def fig_pl_shell() -> SVG:
    from accord import shell
    from accord.demo import hls_test_contract
    formal, _, synth = _rtl_ledgers()
    P = shell.parameters(hls_test_contract())
    proved = {i: p for p in formal["proofs"] if p["kind"] == "prove" for i in p["instances"]}
    s = SVG(W, 800, "The shell of the relation path: the RTL between the PS and the two IPs (hw/rtl/accord_pl_shell.v)",
            "Seven instances in four groups. Base path: the Base FIFO from the PS to the checker IP and the output queue "
            "back. Trusted layer: the deadline timer, which watches the two handshakes of the base path and gives the "
            "checker IP its expired input and the producer IP the count of retired frames. Speculative layer: the "
            "evidence queue, the witness queue and the payload buffer with a write port for the producer IP and a "
            "read-only port for the checker IP. Observer: the probe, read by the PS. Each block carries its size at "
            "the anchor parameters, its Yosys cell estimate and the proof of its properties at those parameters.")

    def est(name):
        b = synth["blocks"][name]
        mem = " · ".join(f"{b[k]} {lab}" for k, lab in (("bram36", "RAMB36"), ("bram18", "RAMB18"), ("lutram", "LUT-RAM")) if b[k])
        return f"{b['lut']} LUT · {b['ff']} FF" + (f" · {mem}" if mem else "")

    def block(y, h, name, what, kind, proof):
        b = s.box(300, y, 360, h, name, [(what, SUB), (est(name), dict(size=12.5, color=MUTED, mono=True)),
                                         (proof, dict(size=12.5, color=ARROW["trust"]))], kind=kind, size=F_SMALL)
        return b

    def tag(b):                                         # each instance at its own parameters
        return f"proved: {proved[b]['assertions']} assertions, {proved[b]['induction_depth']}-induction"

    s.region(10, 10, 150, 316, "ps_bg", "PS")
    s.region(10, 336, 150, 262, "spec_bg", "Producer IP")
    s.region(10, 608, 150, 104, "ps_bg", "PS")
    s.region(800, 10, 150, 588, "trust_bg", "Checker IP")
    s.region(170, 10, 620, 702, "note", "shell", note="one clock, one reset; no logic joins the groups")
    dma = s.box(22, 52, 126, 150, "dma_base", [("MM2S", SUB), ("", SUB), ("", SUB), ("S2MM", SUB)], kind="ps", size=F_SMALL)
    small = dict(size=11, color=MUTED, mono=True)
    prod = s.box(22, 378, 126, 206, "HLS IP 1", [("accord_producer", small)], kind="spec", size=F_SMALL)
    s.box(22, 639, 126, 48, "AXI4-Lite", [], kind="ps", size=F_SMALL)
    chk = s.box(812, 52, 126, 532, "HLS IP 2", [("accord_checker", small)], kind="trust", size=F_SMALL)

    cap = lambda aw: f"{(1 << aw) + 1:,} words"
    base = block(52, 76, "base_fifo", f"the Base FIFO · {cap(P['AW_BASE'])}", "base", tag("base_fifo"))
    outq = block(136, 76, "out_fifo", f"output queue · {cap(P['AW_OUT'])}", "base", tag("out_fifo"))
    tim = block(226, 92, "deadline_timer", f"{P['TIMER_DEPTH']} age counters · expires at {P['T_MAX'] - P['T_GUARD']:,} cycles", "trust",
                tag("deadline_timer"))
    evq = block(336, 76, "evidence_fifo", f"evidence queue · {cap(P['AW_EVIDENCE'])}", "spec", tag("evidence_fifo"))
    wiq = block(420, 76, "witness_fifo", f"witness queue · {cap(P['AW_WITNESS'])}", "spec", tag("witness_fifo"))
    pay = block(504, 92, "payload_buffer", f"{1 << P['AW_PAYLOAD']} words · port A writes, port B only reads", "spec", tag("payload_buffer"))
    prb = block(622, 82, "probe", "occupancy, ages, histogram, port activity", "white", tag("probe"))
    # streams and ports, with their names at the edge of the shell
    def wire(a, b, col, name, side, dash=None, sw=1.4):
        s.line([a, b], color=col, dash=dash, sw=sw)
        x = 178 if side == "l" else 782
        s.text(x, min(a[1], b[1]) - 6, name, size=12, anchor="start" if side == "l" else "end", color=MUTED, mono=True)
    wire((148, base["cy"]), base["l"], ARROW["base"], "s_base", "l")
    wire(base["r"], (812, base["cy"]), ARROW["base"], "m_base", "r")
    wire((812, outq["cy"]), outq["r"], ARROW["trust"], "s_out", "r")
    wire(outq["l"], (148, outq["cy"]), ARROW["trust"], "m_out", "l")
    wire((148, evq["cy"]), evq["l"], ARROW["spec"], "s_evidence", "l")
    wire(evq["r"], (812, evq["cy"]), ARROW["spec"], "m_evidence", "r")
    wire((148, wiq["cy"]), wiq["l"], ARROW["spec"], "s_witness", "l")
    wire(wiq["r"], (812, wiq["cy"]), ARROW["spec"], "m_witness", "r")
    wire((148, pay["cy"]), pay["l"], ARROW["spec"], "pa_* (port A)", "l")
    wire(pay["r"], (812, pay["cy"]), ARROW["trust"], "pb_* (port B)", "r", sw=1.8)
    wire(prb["l"], (148, prb["cy"]), ARROW["ps"], "s_axi", "l")
    # the timer: what it watches and what it tells
    s.line([(236, base["cy"]), (236, tim["cy"] - 14), (300, tim["cy"] - 14)], color=ARROW["trust"], dash="4 3")
    s.line([(724, outq["cy"]), (724, tim["cy"] - 14), (660, tim["cy"] - 14)], color=ARROW["trust"], dash="4 3")
    s.line([(660, tim["cy"] + 22), (812, tim["cy"] + 22)], color=ARROW["trust"])
    s.text(782, tim["cy"] + 16, "expired", size=12, anchor="end", color=MUTED, mono=True)
    s.line([(300, tim["cy"] + 22), (140, tim["cy"] + 22), (140, 378)], color=ARROW["trust"], dash="5 4")
    s.text(178, tim["cy"] + 16, "retired", size=12, anchor="start", color=MUTED, mono=True)
    t = synth["total"]
    s.box(10, 722, 940, 68, None,
          [(f"Sizes for the anchor contract (accord/shell.py). Cells: {synth['tool']}, synth_xilinx for UltraScale+. The shell in all: "
            f"{t['lut']:,} LUT, {t['ff']:,} FF,", SUB),
           (f"{t['bram36']} RAMB36, {t['bram18']} RAMB18. An estimate without placement, routing or timing, not a Vivado result; the two HLS IPs are not part of it.", SUB),
           ("Dashed: what the timer watches (valid and ready of two streams) and the count of retired frames for the producer's frame window.", SUB)],
          kind="note", align="left", size=F_SMALL)
    return s


def fig_layer_cones() -> SVG:
    formal, _, _ = _rtl_ledgers()
    cones = formal["cones"]
    cols = [("base", "s_/m_base", ("s_base_tdata", "s_base_tlast"), ("s_base_tvalid", "m_base_tready")),
            ("output", "s_/m_out", ("s_out_tdata", "s_out_tlast"), ("s_out_tvalid", "m_out_tready")),
            ("evidence", "s_/m_evidence", ("s_evidence_tdata", "s_evidence_tlast"), ("s_evidence_tvalid", "m_evidence_tready")),
            ("witness", "s_/m_witness", ("s_witness_tdata", "s_witness_tlast"), ("s_witness_tvalid", "m_witness_tready")),
            ("port A", "pa_*", ("pa_addr", "pa_din"), ("pa_en", "pa_we")),
            ("port B", "pb_*", ("pb_addr",), ("pb_en",)),
            ("probe bus", "s_axi_*", ("s_axi_araddr", "s_axi_awaddr"), ("s_axi_arvalid", "s_axi_awvalid", "s_axi_wvalid", "s_axi_bready", "s_axi_rready"))]
    rows = [("base path", "base", "PS to checker IP"), ("output path", "base", "checker IP to PS"), ("deadline timer", "trust", "expired, retired"),
            ("evidence queue", "spec", "producer to checker"), ("witness queue", "spec", "producer to checker"),
            ("payload write port", "spec", "data read back on port A"), ("payload read port", "spec", "data read on port B"),
            ("probe", "white", "what the PS reads")]
    s = SVG(W, 590, "Which inputs of the shell can reach which outputs, read from its netlist",
            "A matrix of output groups against input groups of the shell. A filled cell says that data pins of the "
            "input group are in the cone of influence of the output group, a hatched cell that only handshake or "
            "enable pins are, an empty cell that no pin is: no path exists in the flattened netlist, through "
            "registers and memories. The base path, the output path and the deadline timer depend on nothing of the "
            "evidence queue, the witness queue, the payload ports or the probe bus; the write side of the payload "
            "buffer does not depend on the read port; the probe sees handshakes and enables only.")
    x0, y0, cw, ch, lw = 264, 96, 98, 46, 250
    s.text(x0 + 7 * cw / 2, 30, "input groups of the shell (streams, memory ports, the probe's bus)", size=F_BODY, anchor="middle", bold=True)
    s.text(10, 62, "output group", size=F_SMALL, bold=True)
    s.text(10, 80, "and what it carries", size=12, color=MUTED)
    for k, (name, pins, _, _) in enumerate(cols):
        s.text(x0 + k * cw + cw / 2, 62, name, size=F_SMALL, anchor="middle", bold=True)
        s.text(x0 + k * cw + cw / 2, 80, pins, size=11.5, anchor="middle", color=MUTED, mono=True)
    full = hatch = 0
    for r, (group, kind, what) in enumerate(rows):
        y = y0 + r * ch
        s.box(10, y + 3, lw - 6, ch - 6, None, [(group, dict(size=F_SMALL, bold=True)), (what, dict(size=12, color=MUTED))], kind=kind, align="left")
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
                s.text(x + cw / 2, y + ch / 2 + 5, "handshake", size=12, anchor="middle", color=INK)
                hatch += 1
    y = y0 + len(rows) * ch + 14
    s.box(10, y, 940, 88, None,
          [(f"Empty: no pin of the input group is in the cone of the output group ({len(rows) * len(cols) - full - hatch} of {len(rows) * len(cols)} cells). "
            "Handshake: only valid, ready or enable pins.", SUB),
           ("Cones from Yosys on the flattened shell at the anchor parameters, through registers and memories (hw/formal/run.py --only cones;", SUB),
           ("ledger/rtl_formal.json). The payload memory is expanded to registers so that its two ports have separate cones. A test puts five", SUB),
           ("leaks into the shell, one per boundary; each one fails this check. The clock and the reset reach every group and are not drawn.", SUB)],
          kind="note", align="left", size=F_SMALL)
    return s


def fig_cosim_bench() -> SVG:
    _, cosim, _ = _rtl_ledgers()
    sc = cosim["scenarios"]
    s = SVG(W, 742, "The co-simulation bench: what is RTL, what is a model, and what each run is compared with",
            "In the middle the RTL of the shell, simulated by Icarus Verilog. Left the PS: DMA channels and an "
            "AXI4-Lite master at the pins, driven by the scenario or by the PS driver itself. Right the two IPs as "
            "timed models: every decision comes from the integer reference, every word is a handshake or a memory "
            "access at the pins, and the time between words is an assumption. Below, what a run is compared with, and "
            "the four boards one PS driver runs on.")
    s.region(10, 10, 268, 372, "ps_bg", "PS (model)")
    s.region(288, 10, 384, 372, "note", "RTL, simulated", note="Icarus Verilog")
    s.region(682, 10, 268, 372, "spec_bg", "The IPs (timed models)")
    ps1 = s.box(24, 52, 240, 92, "DMA channels", [("base packets in, frame", SUB), ("packets to the producer, output", SUB),
                                                   ("packets back; TLAST ends one", SUB)], kind="ps", size=F_SMALL)
    ps2 = s.box(24, 158, 240, 70, "AXI4-Lite master", [("reads the probe; the control", SUB), ("registers of the IPs are models", SUB)],
                kind="ps", size=F_SMALL)
    s.box(24, 242, 240, 126, "who drives them", [("a scenario of test_shell.py or", SUB), ("accord/driver.py itself,", SUB),
                                                  ("unmodified, through SimBoard", SUB), ("(a thread beside the run)", SUB)],
          kind="white", size=F_SMALL)
    dut = s.box(300, 52, 360, 176, "accord_pl_shell", [("hw/rtl, the files the block design instantiates", SUB), ("", SUB),
                                                        ("base_fifo · out_fifo · evidence_fifo · witness_fifo", SUB),
                                                        ("payload_buffer · deadline_timer · probe", SUB), ("", SUB),
                                                        ("built with the parameters of the contract", SUB)], kind="white", size=F_SMALL)
    s.box(300, 242, 360, 126, "what the bench reads inside the RTL", [("the payload memory, word for word, after a run", SUB),
                                                                         ("occupancies and ages for the recorded traces", SUB),
                                                                         ("nothing else: every check below uses pins,", SUB),
                                                                         ("packets, counters or the probe's registers", SUB)],
          kind="white", size=F_SMALL, dash="5 4")
    ip1 = s.box(696, 52, 240, 92, "decisions", [("accord.pl: ProducerIP and the", SUB), ("steps of CheckerIP, the code", SUB),
                                                 ("compared with the C++ tops", SUB)], kind="spec", size=F_SMALL)
    ip2 = s.box(696, 158, 240, 70, "pins", [("a handshake for every word;", SUB), ("ports A and B; the expired pin", SUB)],
                kind="spec", size=F_SMALL)
    s.box(696, 242, 240, 126, "time: an assumption", [("one cycle per stream or memory", SUB), ("word; the contract's cost fields", SUB),
                                                       ("between (bench.Timing). Not an", SUB), ("HLS report, not a measurement", SUB)],
          kind="note", size=F_SMALL, dash="5 4")
    s.line([ps1["r"], (300, ps1["cy"])], color=ARROW["ps"], tail=True)
    s.line([ps2["r"], (300, ps2["cy"])], color=ARROW["ps"], tail=True)
    s.line([(660, ip2["cy"]), ip2["l"]], color=ARROW["spec"], tail=True)
    s.line([ip1["b"], ip2["t"]], color=ARROW["spec"])
    # what a run is compared with
    s.region(10, 396, 940, 176, "trust_bg", "What a run is compared with")
    cmp = [("the untimed reference", ["output packets, counters,", "rows read and the memory:", "equal wherever time", "plays no part"]),
           ("the count at the pins", ["words in less words out per", "queue, payload words,", "frame ages: equal to what", "the probe reports"]),
           ("the protocol", ["the frame window, no read", "of a word being written,", "queue capacity, one output", "packet per frame"]),
           ("the record", [f"{len(sc)} scenario runs in", "ledger/rtl_cosim.json;", "a rerun gives every", "number again"])]
    for k, (title, lines) in enumerate(cmp):
        s.box(24 + k * 229, 438, 215, 120, title, [(ln, SUB) for ln in lines], kind="white", size=F_SMALL)
    # one driver, three boards
    s.region(10, 586, 940, 146, "ps_bg", "One PS driver (accord/driver.py), four boards")
    boards = [("virtual board", ["the software PL behind", "the PYNQ calls; no clock", "(accord.virtual)"], "white"),
              ("this bench", ["the RTL shell with timed", "models of the two IPs", "(hw/sim SimBoard)"], "spec"),
              ("the whole PL as RTL", ["both IPs as generated", "Verilog; their cycles", "(accord.rtl RtlBoard)"], "white"),
              ("an overlay", ["on a Zynq, or its RTL", "from the PS ports on", "(accord.zynq, from_overlay)"], "note")]
    for k, (title, lines, kind) in enumerate(boards):
        s.box(24 + k * 229, 626, 215, 94, title, [(ln, SUB) for ln in lines], kind=kind, size=F_SMALL, dash="5 4" if kind == "note" else None)
    return s


def _path_ledger() -> dict:
    """The recorded runs of the complete path as RTL (hw/path/run.py --write), by contract."""
    return json.loads((ROOT / "ledger" / "rtl_path.json").read_text(encoding="utf-8"))["contracts"]


# ======================================================================================= the complete path as RTL
def fig_complete_path() -> SVG:
    _, _, synth = _rtl_ledgers()
    T = _path_ledger()["test"]
    st, blocks = T["smoke"]["stages"], synth["path"]["blocks"]
    s = SVG(W, 742, "The whole programmable logic as one RTL module (hw/rtl/accord_path.v), as hw/path simulates it",
            "Left the PS: the driver, two DMA send channels, one receive channel and an AXI4-Lite master. Right, inside one "
            "module, the producer IP and the checker IP as the open HLS flow generates them, each behind its control "
            "registers, and between them the shell with the base queues, the deadline timer, the evidence and witness "
            "queues, the payload buffer and the probe. The boxes of the IPs carry the median cycles of their stages in "
            "the recorded smoke run and the cells Yosys estimates.")
    s.region(10, 10, 172, 520, "ps_bg", "PS")
    s.region(194, 10, 756, 520, "note", "accord_path", note="hw/rtl, hw/gen · one clock, one reset")
    mono = lambda size=12.0, **kw: dict(dict(size=size, mono=True), **kw)
    axi = s.box(22, 48, 148, 42, "AXI4-Lite master", [], kind="ps", size=F_SMALL)
    dma = s.box(22, 104, 148, 96, "DMA", [("base packets", SUB), ("", SUB), ("output packets", SUB)], kind="ps", size=F_SMALL)
    fdma = s.box(22, 226, 148, 60, "DMA", [("frame packets", SUB)], kind="ps", size=F_SMALL)
    s.box(22, 312, 148, 204, "accord/driver.py", [("start the IPs once,", SUB), ("send and receive", SUB), ("bursts, size them", SUB), ("from the probe,", SUB),
                                                   ("read the counters;", SUB), ("unmodified, as on", SUB), ("a board", SUB)], kind="white", size=F_SMALL)
    dec = s.box(206, 48, 732, 42, None, [("accord_axil_decoder · control port: 0x000 probe, 0x100 producer IP, 0x200 checker IP", SUB)], kind="ps", size=F_SMALL)
    s.line([axi["r"], dec["l"]], color=ARROW["ps"], tail=True)
    base = s.box(330, 104, 240, 42, "base_fifo", [], kind="base", size=F_SMALL)
    outq = s.box(330, 158, 240, 42, "out_fifo", [], kind="base", size=F_SMALL)
    tim = s.box(452, 214, 232, 42, "deadline_timer", [], kind="trust", size=F_SMALL)
    evq = s.box(452, 288, 232, 42, "evidence_fifo", [], kind="spec", size=F_SMALL)
    wiq = s.box(452, 342, 232, 42, "witness_fifo", [], kind="spec", size=F_SMALL)
    pay = s.box(452, 396, 232, 56, "payload_buffer", [("port A writes, port B reads", dict(size=12.0, color=MUTED))], kind="spec", size=F_SMALL)
    s.box(452, 474, 232, 42, "probe", [], kind="white", size=F_SMALL)

    def ip(x, y, w, h, kind, name, core, rows, cells):
        s.region(x, y, w, h, kind + "_bg", name)
        s.box(x + 12, y + 36, w - 24, 30, None, [("accord_ip_regs", mono())], kind="white", size=F_SMALL)
        s.box(x + 12, y + 76, w - 24, h - 88, None, [], kind=kind)
        s.text(x + w / 2, y + 96, core, size=12.5, anchor="middle", mono=True, bold=True)
        s.text(x + w / 2, y + 113, "generated Verilog; cycles:", size=12, anchor="middle", color=MUTED)
        for k, (what, n) in enumerate(rows):
            yy = y + 137 + k * 19.5
            s.text(x + 22, yy, what, size=12.5, color=INK, within=(x + 12, x + w - 12))
            s.text(x + w - 22, yy, n, size=12.5, anchor="end", color=INK)
        c = blocks[cells]
        ram = c["bram36"] + c["bram18"] / 2
        s.text(x + w / 2, y + h - 38, f"{c['lut']:,} LUT · {c['ff']:,} FF", size=12, anchor="middle", color=MUTED, mono=True)
        s.text(x + w / 2, y + h - 21, f"{c['dsp']} DSP · {ram:g} RAMB36", size=12, anchor="middle", color=MUTED, mono=True)
    med = lambda k: f"{st[k]['median']:,.0f}"
    per = st["per record"]
    ip(206, 214, 232, 304, "spec", "producer IP", "accord_producer_hls",
       [("frame packet", med("frame packet")), ("integer trunk", med("trunk")), ("payload rows", med("payload rows")), ("evidence packet", med("evidence")),
        ("a destination", f"{per['min']:,}–{per['max']:,}")], "producer")
    ip(698, 104, 240, 414, "trust", "checker IP", "accord_checker_hls",
       [("a frame that exits", f"{T['smoke']['exit_frames'][0]:,}"), ("after the end record", med("after the end record")),
        ("past the deadline", f"≤ {T['deadline']['longest_reaction']:,}")], "checker")
    # streams
    s.line([(170, base["cy"]), base["l"]], color=ARROW["base"])
    s.line([base["r"], (698, base["cy"])], color=ARROW["base"])
    s.line([(698, outq["cy"]), outq["r"]], color=ARROW["trust"])
    s.line([outq["l"], (170, outq["cy"])], color=ARROW["trust"])
    s.line([(170, 256), (206, 256)], color=ARROW["ps"])
    s.line([(684, tim["cy"]), (698, tim["cy"])], color=ARROW["trust"])
    s.line([(452, tim["cy"]), (438, tim["cy"])], color=ARROW["trust"], dash="4 3")
    for b, back in ((evq, ARROW["spec"]), (wiq, ARROW["spec"]), (pay, ARROW["trust"])):
        s.line([(438, b["cy"]), b["l"]], color=ARROW["spec"])
        s.line([b["r"], (698, b["cy"])], color=back, sw=1.8 if b is pay else 1.4)
    s.label(568, 276, "expired →   ← retired", color=ARROW["trust"], size=12)
    # how it runs, and what came out
    s.region(10, 544, 462, 188, "ps_bg", "How it runs")
    s.box(24, 582, 434, 138, None,
          [("Verilator turns the Verilog into a library; hw/path/model.cpp", SUB), ("plays the DMA channels and the AXI4-Lite master at the pins.", SUB),
           ("accord/rtl.py puts the calls of a PYNQ board on top of it:", SUB), ("", dict(size=5)),
           ("drv = RtlBoard().driver(); drv.start()", mono(12.5)), ("results = drv.infer(zB, H)", mono(12.5)), ('drv.probe()["last_age"]   # cycles', mono(12.5))],
          kind="white", align="left", size=F_SMALL)
    s.region(484, 544, 466, 188, "trust_bg", "What came out")
    hos, d, o = T["hostile"], T["deadline"], T["overload"]
    s.box(498, 582, 438, 138, None,
          [(f"{T['smoke']['frames'] + T['smoke']['then_in_bursts']} frames through the driver: every output word, flag and", SUB), ("counter is the one of the integer reference", SUB),
           (f"{hos['frames']} frames from a producer that lies in {len(hos['attacks']) - 1} ways: the RTL and", SUB), ("the reference answer alike, word for word", SUB),
           (f"{d['deadlines_tried']:,} deadlines in every phase of the service, and a burst", SUB), (f"that is too long: the last frame leaves after {o['largest_age']:,} cycles", SUB),
           (f"of {o['t_max']:,}", SUB)], kind="white", align="left", size=F_SMALL)
    return s


# ======================================================================================= the overlay of the PYNQ-Z2
def fig_zynq_overlay() -> SVG:
    sim = json.loads((ROOT / "ledger" / "zynq_overlay.json").read_text(encoding="utf-8"))["scenarios"]
    formal = _rtl_ledgers()[0]
    n = {q["block"]: q["assertions"] for q in formal["proofs"] if q["kind"] == "prove"}
    s = SVG(W, 760, "The overlay for a Zynq-7000 in open RTL: from the ports of the processor to the relation path",
            "Left the processing system: the PS driver, the DMA calls and the DDR memory, with the general-purpose port, the "
            "high-performance port and the clock. Right the programmable logic, hw/rtl/accord_zynq.v: a bridge from the "
            "general-purpose port to the registers, a DMA with two read channels and one write channel, and the relation path "
            "with the shell between the two generated IPs. Base packets go first. Below, the address map and what checks the parts.")
    s.region(10, 10, 212, 482, "ps_bg", "Processing system")
    s.region(322, 10, 628, 482, "note", "accord_zynq", note="hw/rtl · no vendor block in it")
    s.box(22, 48, 188, 62, "accord/driver.py", [("the same on every board", dict(size=12.5, color=MUTED))], kind="white", size=F_SMALL)
    api = s.box(22, 128, 188, 104, "accord/zynq.py", [("DMA channels: address,", SUB), ("length, status; buffers", SUB), ("both sides see", SUB)], kind="ps", size=F_SMALL)
    ddr = s.box(22, 268, 188, 154, "DDR memory", [("base packets", SUB), ("frame packets", SUB), ("output packets", SUB)], kind="ps", size=F_SMALL)
    clk = s.box(22, 440, 188, 40, "FCLK0, reset", [], kind="white", size=F_SMALL)
    s.line([(116, 110), (116, 128)], color=ARROW["ps"])
    s.line([(116, 232), (116, 268)], color=ARROW["ps"], tail=True)
    # the PL
    bri = s.box(336, 142, 236, 76, "accord_gp_bridge", [("a burst becomes one access", SUB), ("per word", SUB)], kind="ps", size=F_SMALL)
    s.region(336, 238, 294, 242, "note", "accord_dma")
    ch = {}
    for k, (name, what, note, kind) in enumerate((("base", "read channel 0", "base packets, always first", "base"), ("frame", "read channel 1", "frame packets", "spec"),
                                                  ("out", "write channel", "output packets", "trust"))):
        ch[name] = s.box(350, 272 + 68 * k, 266, 58, what, [(note, SUB)], kind=kind, size=F_SMALL)
    s.region(664, 48, 274, 432, "note", "accord_path")
    ctl = s.box(678, 84, 246, 40, "registers and probe", [], kind="ps", size=F_SMALL)
    prod = s.box(678, 338, 246, 62, "producer IP", [("generated Verilog", SUB)], kind="spec", size=F_SMALL)
    shell = s.box(678, 230, 246, 88, "shell", [("queues, payload buffer,", SUB), ("deadline timer", SUB)], kind="base", size=F_SMALL)
    chk = s.box(678, 142, 246, 62, "checker IP", [("generated Verilog", SUB)], kind="trust", size=F_SMALL)
    # registers
    s.line([api["r"], bri["l"]], color=ARROW["ps"], tail=True)
    s.label(272, 168, "M_AXI_GP0", color=INK, size=12)
    s.label(272, 196, "32 bits", color=MUTED, size=12)
    s.line([(454, 142), (454, 104), ctl["l"]], color=ARROW["ps"], tail=True)
    s.line([(454, 218), (454, 238)], color=ARROW["ps"], tail=True)
    # memory
    for name, y, back in (("base", ch["base"]["cy"], False), ("frame", ch["frame"]["cy"], False), ("out", ch["out"]["cy"], True)):
        a, b = (210, y), (350, y)
        s.line([b, a] if back else [a, b], color=ARROW["trust"] if back else ARROW["base"] if name == "base" else ARROW["spec"])
    s.label(272, 290, "S_AXI_HP3", color=INK, size=12)
    s.label(272, 422, "64 bits", color=MUTED, size=12)
    s.line([clk["r"], (322, clk["cy"])], color=ARROW["muted"], dash="5 4")
    # streams
    s.line([ch["base"]["r"], (678, ch["base"]["cy"])], color=ARROW["base"])
    s.line([ch["frame"]["r"], (678, ch["frame"]["cy"])], color=ARROW["spec"])
    s.line([(924, 274), (931, 274), (931, ch["out"]["cy"]), ch["out"]["r"]], color=ARROW["trust"])
    s.line([(801, 204), (801, 230)], color=ARROW["trust"], tail=True)
    s.line([(801, 318), (801, 338)], color=ARROW["spec"], tail=True)
    # below
    s.region(10, 508, 370, 242, "ps_bg", "Addresses, from 0x4000 0000")
    rows = (("0x0000", "probe: queues, latencies, histogram"), ("0x0100", "producer IP"), ("0x0200", "checker IP"), ("0x1000", "base packets, memory to stream"),
            ("0x1030", "output packets, stream to memory"), ("0x1100", "frame packets, memory to stream"))
    for k, (at, what) in enumerate(rows):
        s.text(26, 558 + 25 * k, at, size=12.5, mono=True)
        s.text(96, 558 + 25 * k, what, size=12.5, color=MUTED, within=(95, 372))
    s.text(26, 558 + 25 * 6 + 8, "The DMA has the registers of the AXI DMA", size=12.5, color=MUTED, within=(20, 372))
    s.text(26, 558 + 25 * 6 + 25, "(direct register mode).", size=12.5, color=MUTED)
    s.region(394, 508, 556, 242, "trust_bg", "What checks it")
    sm, cp, me, st_ = sim["smoke"], sim["copy"], sim["memory"], sim["stalled"]
    s.box(408, 546, 528, 190, None,
          [("proved by induction (hw/formal)", dict(size=F_SMALL, bold=True)),
           (f"read channel {n['dma_mm2s']}, write channel {n['dma_s2mm']}, bridge {n['gp_bridge']} assertions: AXI3 bursts,", SUB),
           ("every word once and at its place, no beat ever waits on the port", SUB), ("", dict(size=5)),
           ("simulated from port to port (hw/pynq_z2/run.py)", dict(size=F_SMALL, bold=True)),
           (f"{sm['frames']} frames under the driver, equal to the reference in every word;", SUB),
           ("the same results with a quick and with a slow memory;", SUB),
           (f"{cp['copies']} copies at random addresses and lengths, no byte wrong;", SUB),
           ("a frame channel that stands still holds up no base packet", SUB)], kind="white", align="left", size=F_SMALL)
    return s


# ======================================================================================= where the layers lie on the chip
def fig_floorplan() -> SVG:
    plan = json.loads((ROOT / "ledger" / "pynq_z2_floorplan.json").read_text(encoding="utf-8"))
    made = json.loads((ROOT / "ledger" / "pynq_z2.json").read_text(encoding="utf-8"))
    columns, rows = plan["columns"], plan["rows"]
    s = SVG(W, 700, "The overlay on the Zynq-7020 of a PYNQ-Z2, placed and routed with open tools",
            "The chip as a grid of tiles. Top left the processor. Orange tiles belong to the producer IP, which nobody trusts, "
            "teal tiles to the checker IP, grey ones to the shell and blue ones to the DMA and the bridge. The placer knew "
            "nothing of the layers, yet the producer fills the upper half and the checker the lower one, with the shell and "
            "the DMA beside the processor.")
    x0, y0, dx, dy = 22, 62, 7.6, 4.1
    s.region(10, 10, 2 * (x0 - 10) + columns * dx, 680, "note", "XC7Z020, one mark per tile")
    paint = {"p": ("#D9822B", "#F2C391"), "c": ("#14806F", "#8FCCC1"), "s": ("#4D4D4D", "#A8A8A8"), "m": ("#1F5A96", "#9DBFE0"), "g": ("#1F5A96", "#9DBFE0")}

    def marks(picture: list, wanted: str, color: str) -> None:
        """Every run of tiles in a row as one stroke of a path."""
        d = []
        for r, line in enumerate(picture):
            k = 0
            while k < columns:
                n = k
                while n < columns and line[n] in wanted:
                    n += 1
                if n > k:
                    d.append(f"M{x0 + k * dx:.1f} {y0 + r * dy:.1f}h{(n - k) * dx - 0.8:.1f}v{dy - 0.5:.1f}h-{(n - k) * dx - 0.8:.1f}z")
                k = n + 1
        if d:
            s.raw(f'<path d="{"".join(d)}" fill="{color}"/>')

    marks(plan["tiles"], "#bd", "#E9E9E9")
    for letter, (full, some) in paint.items():
        marks(plan["blocks"], letter, some)
        marks(plan["blocks"], letter.upper(), full)
    # the processor, and where its two ports meet the logic (rows of the interconnect: hw/pynq_z2/accord_pynq_z2.v)
    first = min(line.find("#") for line in plan["tiles"][:rows // 3] if "#" in line)
    edge, foot = x0 + first * dx - 5, y0 + (rows - 50) * dy - 6
    s.box(x0, y0, edge - x0, foot - y0, "Processor", [("Arm cores,", SUB), ("DDR controller", SUB)], kind="ps", size=F_SMALL, valign="top", pad=14)
    for low, high, name, what in ((71, 80, "S_AXI_HP3", "packets"), (51, 63, "M_AXI_GP0", "registers")):
        top, bottom = y0 + (rows - 1 - high) * dy, y0 + (rows - low) * dy
        s.raw(f'<rect x="{edge - 5:.1f}" y="{top:.1f}" width="9" height="{bottom - top:.1f}" fill="{ARROW["ps"]}"/>')
        s.text(edge - 11, (top + bottom) / 2 + 4 - 8, name, size=12, anchor="end", mono=True, color=INK)
        s.text(edge - 11, (top + bottom) / 2 + 4 + 8, what, size=12, anchor="end", color=MUTED)
    # what is what
    cells = made["cells"]
    both = lambda *names: {k: sum(cells[n][k] for n in names) for k in cells[names[0]]}      # noqa: E731
    x, w = 620, 330
    rows_ = (("spec", "p", "producer IP", "proposes; nobody trusts it", cells["producer IP"]), ("trust", "c", "checker IP", "checks and decides", cells["checker IP"]),
             ("base", "s", "shell", "queues, payload buffer, deadline timer", cells["shell"]),
             ("ps", "m", "DMA and bridge", "between the shell and the processor", both("DMA", "bridge", "around the PS")))
    for k, (kind, letter, name, what, n) in enumerate(rows_):
        y = 10 + 98 * k
        s.box(x, y, w, 88, None, [], kind=kind)
        s.raw(f'<rect x="{x + 14}" y="{y + 14}" width="16" height="16" rx="2" fill="{paint[letter][0]}"/>')
        s.text(x + 40, y + 27, name, size=F_BODY, bold=True)
        s.text(x + 40, y + 47, what, size=F_SMALL, color=MUTED, within=(x, x + w))
        ram = n["bram36"] + n["bram18"] / 2
        s.text(x + 40, y + 69, f"{n['lut']:,} LUT · {n['ff']:,} FF" + (f" · {ram:g} RAM" if ram else "") + (f" · {n['dsp']} DSP" if n["dsp"] else ""),
               size=12.5, within=(x, x + w))
    use = made["use"]
    share = lambda kind: round(100 * use[kind][0] / use[kind][1])                          # noqa: E731
    s.box(x, 10 + 98 * 4, w, 146, None,
          [("placed and routed", dict(size=F_SMALL, bold=True)), (f"{share('SLICE_LUTX')} % of the LUT sites, {share('DSP48E1')} % of the DSPs,", SUB),
           (f"{share('RAMB36E1')} % of the block RAM", SUB), (f"{made['fmax_mhz']:.1f} MHz after routing, no hold violation", SUB), (f"clock: {made['clock_mhz']:.1f} MHz", SUB)],
          kind="white", align="left", size=F_SMALL)
    back = made.get("readback")
    s.box(x, 10 + 98 * 4 + 156, w, 680 - 98 * 4 - 156, None,
          [("read back", dict(size=F_SMALL, bold=True)),
           *(((f"{back['proved']:,} points of the bitstream proved", SUB), ("equal to the synthesised netlist, none", SUB), ("differs (hw/pynq_z2/readback.py)", SUB)) if back else ())],
          kind="white", align="left", size=F_SMALL)
    return s


# ======================================================================================= the open HLS flow
def fig_open_flow() -> SVG:
    man = json.loads((ROOT / "hw" / "gen" / "manifest.json").read_text(encoding="utf-8"))
    n_v = len(man["files"])
    s = SVG(W, 640, "From one C++ source to RTL, with the vendor's HLS tool or with an open one",
            "The contract manifest gives a C++ header. The two IP top levels and their kernels are C++17. Two ways lead "
            "from there to Verilog: Vitis HLS, which was not available here, and Bambu, an open-source HLS tool, "
            "whose output is corrected and checked by hls/bambu/build.py and committed under hw/gen. Both ways end in IPs "
            "with the same pins and the same register layout. The generated Verilog is simulated with Verilator, "
            "mapped to cells with Yosys, and built into a bitstream for the PYNQ-Z2 with open tools; for the Ultra96-V2 Vivado "
            "alone is needed.")
    s.region(10, 10, 940, 112, "con_bg", "One source")
    man_b = s.box(24, 48, 210, 60, "contract manifest", [("tables, formats, T_max", SUB)], kind="con", size=F_SMALL)
    hdr = s.box(264, 48, 250, 60, "accord_contract.h", [("generated: tables, word lengths", SUB)], kind="con", size=F_SMALL)
    src = s.box(544, 48, 392, 60, "hls/src, hls/include", [("two top levels and their kernels, C++17", SUB)], kind="white", size=F_SMALL)
    s.line([man_b["r"], hdr["l"]], color=ARROW["con"])
    s.line([hdr["r"], src["l"]], color=ARROW["con"])
    # two ways
    vit = s.box(24, 158, 270, 112, "Vitis HLS", [("hls/scripts/run_hls.tcl", MOD), ("the paper's tool", SUB), ("run under a recording stand-in only", SUB)],
                kind="note", size=F_SMALL, dash="6 4")
    s.region(314, 150, 636, 262, "trust_bg", "Bambu, an open-source HLS tool", note="hls/bambu/build.py", title_right=True)
    bam = s.box(328, 188, 292, 82, "C++ → Verilog", [("5 ns target; interfaces read from", SUB), (f"the directives of hls/bambu/*.cpp", SUB)], kind="white", size=F_SMALL)
    fix = s.box(644, 188, 292, 82, "corrected", [("one line of the tool per stream that is", SUB), ("read without blocking (it loses a word)", SUB)], kind="white", size=F_SMALL)
    chk = s.box(328, 288, 292, 110, "checked", [("no access to a bus nobody connects,", SUB), ("the number of corrected places, the", SUB),
                                                 ("modules and memories each IP brings;", SUB), ("same names in every run", SUB)], kind="white", size=F_SMALL)
    gen = s.box(644, 288, 292, 110, "hw/gen", [(f"{n_v} files: two IPs, their memories, the", SUB), ("tool's library; a manifest with the", SUB),
                                                ("digests of the sources and options, so a", SUB), ("test notices when they no longer fit", SUB)], kind="trust", size=F_SMALL)
    s.line([(690, 108), (690, 134), (474, 134), (474, 188)], color=ARROW["ink"])
    s.line([(690, 134), (159, 134), (159, 158)], color=ARROW["muted"], dash="5 4")
    s.line([bam["r"], fix["l"]], color=ARROW["trust"])
    s.line([fix["b"], (790, 279), (474, 279), chk["t"]], color=ARROW["trust"])
    s.line([chk["r"], gen["l"]], color=ARROW["trust"])
    same = s.box(24, 288, 270, 110, "same pins, same registers", [("AXI4-Stream, block-memory ports,", SUB), ("AXI4-Lite in the layout of Vitis HLS", SUB),
                                                                   ("(hw/rtl/accord_*_ip.v): the block", SUB), ("design and the driver see no change", SUB)],
                 kind="white", size=F_SMALL)
    s.line([vit["b"], same["t"]], color=ARROW["muted"], dash="5 4")
    # what uses it
    s.region(10, 426, 940, 158, "ps_bg", "What the Verilog goes into")
    uses = [("simulated", ["hw/path, Verilator: the whole path", "cycle by cycle under the PS driver"], "white"),
            ("mapped to cells", ["hw/synth --path, Yosys: 40 % of the", "LUTs of the ZU3EG (an estimate)"], "white"),
            ("checked again", ["regenerated and compared file by file", "(test_open_hls.py, with the tool)"], "white"),
            ("a bitstream", ["PYNQ-Z2: open tools, built and proved;", "Ultra96-V2: Vivado alone, not run here"], "white")]
    from math import floor
    b = _rtl_ledgers()[2]["path"]
    lut = 100 * (b["blocks"]["producer"]["lut"] + b["blocks"]["checker"]["lut"] + _rtl_ledgers()[2]["total"]["lut"]) / b["device"]["lut"]
    uses[1][1][0] = f"hw/synth --path, Yosys: {floor(lut + 0.5)} % of the"
    for k, (title, lines, kind) in enumerate(uses):
        bx = s.box(24 + k * 229, 464, 215, 106, title, [], kind=kind, size=F_SMALL, dash="6 4" if kind == "note" else None, valign="top", pad=14)
        words = " ".join(lines).split(" ")
        row, rows = "", []
        for wd in words:
            if text_width(row + " " + wd, 12.5) > 190:
                rows.append(row)
                row = wd
            else:
                row = (row + " " + wd).strip()
        rows.append(row)
        for r, t in enumerate(rows):
            s.text(bx["cx"], 507 + r * 17, t, size=12.5, anchor="middle", color=MUTED, within=(bx["x"], bx["x"] + 215))
    s.line([gen["b"], (790, 426)], color=ARROW["trust"])
    s.box(10, 594, 940, 38, None, [(f"{man['tool']}, contract {man['contract']}. Cycles are a property of this schedule; no place and route has confirmed the 5 ns.", SUB)],
          kind="note", align="left", size=F_SMALL)
    return s


# ======================================================================================= paper Fig. 1
def _ledger() -> dict:
    return json.loads((ROOT / "ledger" / "paper_reported.json").read_text(encoding="utf-8"))


def fig_queues_tails() -> SVG:
    L = _ledger()
    F1, cfg, own = L["fig1_dataflow"], L["config"], L["table4_ownership"]["optimized"]
    Q, bar = F1["queues_depth_max_occupancy"], F1["lut_bar_optimized"]
    cap = L["table4_ownership"]["zu3eg_capacity"]["lut"]
    tails = dict(zip(cfg["conditional_tails_kcycles"]["order"], cfg["conditional_tails_kcycles"]["optimized"]))
    lat = cfg["latency_budget_kcycles"]["optimized"]
    s = SVG(W, 664, "Queues, latency tails and LUT ownership on the transaction path (after the paper's Fig. 1)",
            "The stages of one frame's transaction in three trust layers, each with the queue depth and maximum "
            "occupancy, the tensor shapes and formats, and the conditional latency tails the paper reports for the "
            "optimized build, the payload buffer of the speculative layer with its guarded path to replay, and the "
            "post-route LUT ownership bar. All numbers are values reported in the paper, read from "
            "ledger/paper_reported.json.")

    def queue(b, key, col):
        depth, occ = Q[key]
        x0, x1, y = b["x"] + 12, b["x"] + b["w"] - 12, b["y"] + b["h"] - 24
        tw = text_width(f"{occ} / {depth}", F_SMALL)
        w = x1 - x0 - tw - 8
        s.rect(x0, y, w, 12, rx=2, sw=1.2, fill="#FFFFFF", stroke=col)
        s.rect(x0, y, w * occ / depth, 12, rx=2, sw=1.2, fill=col, stroke=col)
        s.text(x1, y + 11, f"{occ} / {depth}", size=F_SMALL, anchor="end")

    def stage(x, y, w, h, title, lines, kind, q=None):
        b = s.box(x, y, w, h, title, [(ln, SUB) for ln in lines], kind=kind, valign="top")
        if q:
            queue(b, q, C[kind][1])
        return b

    # ---------------------------------------------------------------- base path
    s.region(10, 10, 930, 128, "base_bg", "BASE PATH", note="every frame; the graph path cannot stall it")
    fin = stage(24, 44, 150, 84, "AXI4-Stream in", ["one frame per", f"{cfg['ii_cycles']['optimized'] / 1000:.1f}k cycles (II)"],
                "white")
    sbe = stage(198, 44, 292, 84, "Stable Base Engine", ["FINN CNN, q3–q6 roles",
                f"{cfg['sbe']['dense_equivalent_params_m']}M dense-equivalent parameters",
                f"at {cfg['sbe']['storage_equivalent_bits']} storage-equivalent bits"], "base")
    fifo = stage(540, 44, 170, 84, "Base FIFO", ["strict priority"], "base", q="base_fifo")
    outq = stage(760, 44, 166, 84, "Output queue", [f"p99.9 {lat['p999']:.1f}k of 80k"], "white", q="output")
    s.line([fin["r"], sbe["l"]], color=ARROW["base"])
    s.line([sbe["r"], fifo["l"]], color=ARROW["base"])
    s.label(515, 80, "z_B", color=INK, bg_fill="#F7F7F7")
    s.line([fifo["r"], outq["l"]], color=ARROW["base"])
    s.label(735, 80, "z_B", color=INK, bg_fill="#F7F7F7")

    # ---------------------------------------------------------------- speculative
    s.region(10, 150, 930, 140, "spec_bg", "SPECULATIVE · UNTRUSTED", title_right=True)
    tr = stage(24, 186, 214, 92, "Integer trunk", ["P: 16×24 payloads (q8)", "q, k: 16×16 words (q10)"], "spec")
    sp = stage(250, 186, 146, 92, "Bit-plane split", ["q6 code +", "4 residual planes"], "spec")
    ca = stage(408, 186, 170, 92, "NRE + CA-ARCS", [f"tails: NRE +{tails['NRE']:.2f}k,",
                                                   f"rescue +{tails['rescue']:.2f}k cycles"], "spec")
    pw = stage(590, 186, 182, 92, "Proposal + witness", ["queue to the checker"], "spec", q="proposal_witness")
    pay = stage(784, 186, 142, 92, "Payload buffer", ["q8; guarded", "read port"], "spec")
    s.line([(218, 128), (218, 186)], color=ARROW["base"])
    s.label(210, 168, "H: 16×128", anchor="end", color=INK, bg_fill="#FFF8F0")
    s.line([tr["r"], sp["l"]], color=ARROW["spec"])
    s.line([sp["r"], ca["l"]], color=ARROW["spec"])
    s.line([ca["r"], pw["l"]], color=ARROW["spec"])

    # ---------------------------------------------------------------- permission boundary
    s.line([(10, 322), (940, 322)], color=ARROW["err"], sw=1.8, dash="8 5", head=False)
    s.label(130, 326, "permission boundary", anchor="start", color=ARROW["err"], bold=True)

    # ---------------------------------------------------------------- trusted gate
    s.region(10, 346, 930, 148, "trust_bg", "TRUSTED GATE", title_right=True)
    ck = stage(24, 382, 172, 100, "Checker", [f"full pool: {F1['checker_full_pool_candidates']} candidates",
                                              f"tail +{tails['checker']:.2f}k cycles"], "trust", q="checker")
    gct = stage(214, 382, 146, 100, "GCT", [f"tail +{tails['GCT']:.2f}k", "cycles"], "trust", q="gct")
    rp = stage(378, 382, 146, 100, "Replay", ["epoch, IDs,", "CRC-16"], "trust", q="replay")
    ms = stage(542, 382, 132, 100, "Messages", ["gate q5,", "shift q4"], "trust")
    sh = stage(692, 382, 122, 100, "Shadow", ["q24 state"], "trust", q="shadow")
    cm = s.box(832, 382, 94, 100, "Commit", [("once per", SUB), ("frame", SUB)], kind="trust", sw=2.0, valign="top")
    for n, (a, b) in enumerate([(ck, gct), (gct, rp), (rp, ms), (ms, sh), (sh, cm)], start=2):
        s.line([a["r"], b["l"]], color=ARROW["trust"], sw=1.8 if n == 2 else 1.4)
        s.badge((a["r"][0] + b["l"][0]) / 2, a["cy"] + 24, n, color=ARROW["trust"], r=9)
    s.line([cm["r"], (952, cm["cy"]), (952, outq["cy"]), (926, outq["cy"])], color=ARROW["trust"], sw=2.0)
    s.line([(pw["cx"], 278), (pw["cx"], 298), (110, 298), (110, 382)], color=ARROW["spec"], sw=1.8)
    s.badge(110, 322, 1, color=ARROW["err"])
    # the granted path: payload leaves the payload buffer only for replay, after a grant
    s.line([(910, pay["b"][1]), (910, 310), (rp["cx"], 310), (rp["cx"], 382)], color=ARROW["trust"], dash="5 4")
    s.label(700, 306, "payload read only after grant", anchor="start", color=INK, bg_fill="#FFFFFF")

    # ---------------------------------------------------------------- LUT ownership bar
    s.text(24, 524, f"Post-route LUTs, optimized build ({bar['total_k']}k of {cap / 1000:.1f}k on the ZU3EG)", size=F_BODY, bold=True)
    parts = [("base_sbe_tokenizer_fifo", "base", C["base"][0], C["base"][1]),
             ("speculative_trunk_qk_ca_arcs", "spec.", C["spec"][0], C["spec"][1]),
             ("gate_checker_gct_replay", "", C["trust"][0], C["trust"][1]),
             ("gate_messages_shadow_commit", "", "#B5DED5", C["trust"][1])]
    tot = sum(own[k][0] for k, *_ in parts)
    x = 24.0
    for k, name, fill, stroke in parts:
        w = 912 * own[k][0] / tot
        s.rect(x, 536, w, 30, rx=3, fill=fill, stroke=stroke)
        lab = f"{name} {own[k][4]}% · {own[k][0]}k" if name == "base" else (f"{name} {own[k][4]}%" if name else f"{own[k][4]}%")
        s.text(x + w / 2, 556, lab, size=F_SMALL, anchor="middle", within=(x, x + w))
        x += w
    s.text(24, 588, "base path: SBE, tokenizer, FIFO · spec.: trunk, q/k words, CA-ARCS", size=F_SMALL, color=MUTED)
    gate = f"gate {bar['gate_pct']}% of LUTs · {bar['gate_dsp'][0]} of {bar['gate_dsp'][1]} DSP · proof + visibility state {bar['proof_plus_visibility_kib']} KiB"
    s.text(936, 588, gate, size=F_SMALL, color=MUTED, anchor="end")

    # ---------------------------------------------------------------- key
    s.rect(24, 612, 60, 12, rx=2, sw=1.2, fill="#FFFFFF", stroke=MUTED)
    s.rect(24, 612, 30, 12, rx=2, sw=1.2, fill=MUTED, stroke=MUTED)
    s.text(92, 623, "a / b: maximum occupancy a of queue depth b", size=F_SMALL)
    s.badge(446, 618, "1", color=ARROW["err"], r=9)
    s.text(462, 623, "–", size=F_SMALL)
    s.badge(486, 618, "6", color=ARROW["trust"], r=9)
    s.text(504, 623, "transaction steps", size=F_SMALL)
    s.text(24, 650, "Values reported in the paper (Fig. 1 and Table 4, optimized build); source: ledger/paper_reported.json.",
           size=F_SMALL, color=MUTED)
    return s


# ======================================================================================= paper Fig. 3(a)
def fig_toolflow() -> SVG:
    T = _ledger()["fig3a_toolflow"]
    s = SVG(W, 766, "Compile-time toolflow of the paper and the repository entry point of each step",
            "Left: the seven compile-time steps of the paper's Fig. 3(a) with the counts the paper reports. Middle: "
            "the file of this repository that implements or drives the step. Right: how the step is exercised "
            "without the vendor tools or a board.")
    heads = [(24, 290, "Step (paper, Fig. 3a)"), (334, 300, "Entry point in this repository"),
             (654, 282, "Exercised here by")]
    for x, w, t in heads:
        s.text(x, 30, t, size=F_BODY, bold=True)
    R, O = T["rtl_proofs"], T["pnr_runs"]
    rows = [
        ("Brevitas QAT → QONNX", ["q3–q10 roles, 360 epochs,", "5 seeds"], "con",
         ["accord/train/cli.py", "accord/model/network.py", "slurm/train.sbatch"],
         ["NumPy training of the same", "objective; torch model equal", "to the integer pipeline"]),
        ("Contract → C_q10", ["q10 RNE, tie order,", "Commit rule"], "con",
         ["accord/export/cli.py", "accord/contract.py", "contract/gen_contract.py"],
         ["JSON round trip and digest;", "header up to date", "(gen_contract.py --check)"]),
        ("FINN: Stable Base Engine", ["q3–q6 dataflow build"], "base",
         ["accord/export/to_qonnx.py", "accord/export/finn_build.py", "slurm/export.sbatch"],
         ["QONNX graph export checked", "for integer tables and", "quantizer annotations"]),
        ("HLS IPs", ["producer and checker", "(paper: 2 IPs)"], "spec",
         ["hls/src/accord_*_top.cpp", "hls/scripts/run_hls.tcl", "hls/bambu/build.py"],
         ["C simulation; both IPs built by", "an open HLS tool and run as", "Verilog, word for word"]),
        ("RTL proofs", [f"{R['reference'][0]}/{R['reference'][1]} (reference),",
                        f"{R['optimized'][0]}/{R['optimized'][1]} (optimized)"], "trust",
         ["accord/theory.py", "tests/test_checker.py", "hw/formal/run.py"],
         ["theorems checked on the model;", "the RTL between the two IPs", "proved, its layers read out"]),
        ("Place & route", [f"{O['reference']}/{O['optimized']} runs,", "WNS +0.62/+0.85 ns"], "base",
         ["hw/pl/accord_overlay.tcl", "hw/pl/build_overlay.sh", "hw/rtl/accord_pl_shell.v"],
         ["block design read back from the", "script; the whole path mapped", "to cells with Yosys"]),
        ("Board campaigns", [f"{T['boards']['reference']}/{T['boards']['optimized']} boards,",
                             f"{T['bursts']['reference']}/{T['bursts']['optimized']} bursts"], "ps",
         ["hw/ps/bringup.py", "hw/measure/run_campaign.py", "accord/measure/, accord/stats/"],
         ["the same driver on a virtual", "board and on the whole path as", "RTL; bring-up; the reduction"]),
    ]
    y = 46
    for i, (title, sub, kind, entry, how) in enumerate(rows):
        a = s.box(24, y, 290, 84, title, [(ln, SUB) for ln in sub], kind=kind)
        b = s.box(334, y, 300, 84, None, [(ln, MOD) for ln in entry], kind="white", align="left")
        c = s.box(654, y, 282, 84, None, [(ln, SUB) for ln in how], kind="white", align="left")
        s.badge(24, y, i + 1, color=C[kind][1])
        s.line([a["r"], b["l"]], color=ARROW["muted"])
        s.line([b["r"], c["l"]], color=ARROW["muted"])
        if i < len(rows) - 1:
            s.line([(a["cx"], y + 84), (a["cx"], y + 98)], color=ARROW["ink"])
        y += 98
    s.text(24, y + 8, "Counts in the left column are values reported in the paper (reference/optimized build). Synthesis, "
           "place and route", size=F_SMALL, color=MUTED)
    s.text(24, y + 26, "and board runs need the vendor tools and the ZU3EG board; the right column lists what runs "
           "without them.", size=F_SMALL, color=MUTED)
    return s



FIGURES = {
    "system_overview": fig_system_overview,
    "frame_sequence": fig_frame_sequence,
    "checker_obligations": fig_checker_obligations,
    "gate_commit": fig_gate_commit,
    "bitplane_split": fig_bitplane_split,
    "ca_arcs_flow": fig_ca_arcs_flow,
    "rescue_bound": fig_rescue_bound,
    "contract_flow": fig_contract_flow,
    "training_export": fig_training_export,
    "hw_ips": fig_hw_ips,
    "record_layouts": fig_record_layouts,
    "verification_map": fig_verification_map,
    "repo_map": fig_repo_map,
    "queues_tails": fig_queues_tails,
    "toolflow": fig_toolflow,
    "word_lengths": fig_word_lengths,
    "deadline_timer": fig_deadline_timer,
    "request_rule": fig_request_rule,
    "pl_shell": fig_pl_shell,
    "layer_cones": fig_layer_cones,
    "cosim_bench": fig_cosim_bench,
    "complete_path": fig_complete_path,
    "open_flow": fig_open_flow,
    "zynq_overlay": fig_zynq_overlay,
    "floorplan": fig_floorplan,
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--out", type=Path, default=HERE)
    args = ap.parse_args(argv)
    for name, fn in FIGURES.items():
        if args.only and name not in args.only:
            continue
        fn().save(args.out / f"{name}.svg")
        print(f"wrote {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
