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
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

from svgkit import (ARROW, C, F_BODY, F_SMALL, F_TITLE, INK, MUTED, SVG, W, Overflow,  # noqa: E402,F401
                    legend, text_width)

import hardware_diagrams  # noqa: E402
from accord import theory  # noqa: E402
from accord.config import ANCHOR as A  # noqa: E402

SUB = dict(size=F_SMALL, color=MUTED)
MOD = dict(size=F_SMALL, color=MUTED, mono=True)
TINYT = dict(size=12.5, color=MUTED)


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
    H = 930
    s = SVG(W, H, "One frame through the base engine, the two IPs and the payload buffer",
            "Sequence of one frame in the programmable logic. An image packet enters the base engine and starts the deadline "
            "timer. The engine sends the lattice token by token through the tap to the producer IP while it computes; for every token "
            "the producer writes a payload row with its tags into the payload buffer and sends the score words as evidence. Then the "
            "base logits go to the Base FIFO and a copy to the producer. A frame that passes the exit test makes no claim and retires "
            "its base logits at once. Otherwise the producer sends one witness record per requested destination; the checker IP "
            "checks every record, keeps the grant in its own Graph Commit Table, reads the granted payload rows through the read port "
            "of the payload buffer, replays them and adds the message to shadow state; after the end record it commits once. It looks "
            "at the deadline timer between any two of these steps. The output packet returns to the PS by DMA.")
    heads = [("PS", "DMA, counters", "ps"), ("Base engine", "accord_sbe", "base"), ("Base FIFO", "and the timer", "base"),
             ("Producer IP", "accord_producer", "spec"), ("Payload", "block memory", "spec"),
             ("Queues", "evidence, witness", "white"), ("Checker IP", "accord_checker", "trust")]
    xs = []
    for k, (t, sub, kind) in enumerate(heads):
        x = 10 + k * 135.5
        s.box(x, 12, 127, 52, t, [(sub, dict(size=11, color=MUTED, mono="_" in sub))], kind=kind, pad=4, size=F_SMALL)
        xs.append(x + 63.5)
    for x in xs:
        s.line([(x, 64), (x, H - 64)], color="#9A9A9A", sw=1.2, dash="4 4", head=False)
    PS, BE, BP, PR, PB, QM, CK = xs

    def msg(y, a, b, text, color=ARROW["ps"], ret=False, lx=None, anchor="middle"):
        s.line([(a, y), (b, y)], color=color, sw=1.5, dash="6 4" if ret else None)
        s.label(lx if lx is not None else (a + b) / 2, y - 6, text, color=INK, size=12.5, anchor=anchor)

    def frame(y0, y1, tag, cond, x0=8, x1=952):
        s.rect(x0, y0, x1 - x0, y1 - y0, kind="note", rx=4, sw=1.2, fill="none")
        tw = text_width(tag, F_SMALL, bold=True) + 16
        s.polygon([(x0, y0), (x0 + tw, y0), (x0 + tw, y0 + 14), (x0 + tw - 8, y0 + 21), (x0, y0 + 21)],
                  "#FFFFFF", "#9A9A9A", sw=1.2)
        s.text(x0 + 7, y0 + 15, tag, size=F_SMALL, bold=True)
        s.text(x0 + tw + 8, y0 + 15, cond, size=F_SMALL, color=MUTED)

    msg(94, PS, BE, "image: ID, epoch")
    s.label(BE + 10, 88, "with its header the timer begins to count this frame's age", anchor="start", size=12.5)
    frame(108, 262, "loop", "[each of the 16 tokens, as the engine finishes it]", x0=136, x1=952)
    msg(150, BE, PR, "lattice H, through the tap", color=ARROW["base"], lx=(BE + PR) / 2)
    s.label(PR + 10, 144, "the trunk works along with the engine; a producer that has no", anchor="start", size=12.5)
    s.label(PR + 10, 160, "room for the frame misses it, and the engine does not notice", anchor="start", size=12.5)
    msg(196, PR, PB, "write port", color=ARROW["spec"])
    s.label(PB + 10, 190, "payload row P (q8) with its tags:", anchor="start", size=12.5)
    s.label(PB + 10, 206, "frame ID, epoch, owner, CRC", anchor="start", size=12.5)
    msg(240, PR, QM, "evidence: q, k as q10 words", color=ARROW["spec"], lx=PB - 58, anchor="start")
    msg(240, QM, CK, "as it arrives", color=ARROW["spec"])
    msg(292, BE, BP, "base logits z_B", color=ARROW["base"])
    msg(292, BP, CK, "z_B from the Base FIFO", color=ARROW["base"], lx=(PB + QM) / 2)
    msg(318, BE, PR, "a copy of z_B, last", color=ARROW["base"], lx=(BE + PR) / 2)
    frame(334, 386, "alt", "[exit test passes]")
    s.text(130, 374, "no claim is made; the checker IP retires z_B at once and drops the evidence (paper: 74% of the frames, optimized build)", size=12.5)
    frame(394, 852, "else", "[relation work]")
    frame(424, 726, "loop", "[every destination i with R_i > 0]", x0=16, x1=944)
    msg(470, PR, QM, "witness record: a claim", color=ARROW["spec"], lx=PB - 58, anchor="start")
    msg(494, QM, CK, "as it arrives", color=ARROW["spec"])
    s.box(578, 506, 366, 66, None,
          [("packets of any other frame ID or epoch are dropped", TINYT), ("check: request, bounds, closure, flags", TINYT),
           ("grant → GCT, inside the IP", TINYT)], kind="trust", align="left", size=F_SMALL)
    msg(600, CK, PB, "read port: the rows of this grant, each once per frame", color=ARROW["trust"])
    msg(626, PB, CK, "the rows with their tags", color=ARROW["spec"], ret=True)
    s.box(578, 638, 366, 66, None,
          [("replay: frame ID, epoch, owner, CRC of each row,", TINYT), ("then the message of this destination,", TINYT), ("into shadow state", TINYT)],
          kind="trust", align="left", size=F_SMALL)
    msg(752, PR, QM, "end record", color=ARROW["spec"], lx=PB - 58, anchor="start")
    s.box(578, 764, 366, 48, None,
          [("Adm_C, the correction and its range, a last look", TINYT), ("at the deadline timer, the one Commit", TINYT)], kind="trust", align="left", size=F_SMALL)
    msg(838, BP, CK, "expired, looked at between any two of these steps: the frame retires z_B at once", color=ARROW["base"], ret=True, lx=(BP + CK) / 2 - 20)
    msg(H - 53, CK, PS, "output packet: flags and the visible logits, written once per frame", color=ARROW["trust"])
    s.box(20, H - 40 + 0, 920, 34, None,
          [("The PS moves packets and reads counters; it has no port to the payload buffer. A grant has no port either: it never leaves the checker IP.", TINYT)],
          kind="white", align="left", size=F_SMALL)
    return s


# ======================================================================================= checker
def _cpp_reasons() -> dict:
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
    a3 = s.box(592, 46, 344, 100, "accord.demo contracts", [("random tables: a test point, a stress point,", dict(size=12.5, color=MUTED)),
                                                           ("the paper's sizes under its load; and the one", dict(size=12.5, color=MUTED)),
                                                           ("of the digits in models/digits (trained)", dict(size=12.5, color=MUTED))],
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
        ("3  Overlay and driver", ["queue sizes, timer (accord/shell.py);", "hw/ultra96, accord/driver.py"], 646),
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
            "Images with a recorded train / held-out split train the SBE and the relation path together with "
            "quantization-aware training, a combined loss and six penalties at the paper's weights. Export writes the "
            "integer tables of both; accord.export fits the exit threshold, degree LUT and output range and writes the contract. "
            "The base engine becomes RTL (accord/engine.py), or QONNX for FINN.")
    s.region(10, 10, 940, 300, "ps_bg", "Train  (python -m accord.train.cli train)")
    d = s.box(24, 46, 200, 84, "Images", [("CIFAR-100, or digits;", SUB), ("recorded held-out split", SUB),
                                          ("train/data.py", MOD)], kind="white", size=F_SMALL)
    sbe = s.box(250, 46, 220, 84, "SBE", [("Brevitas CNN, q3–q6 roles", SUB), ("→ z_B and lattice H", SUB),
                                          ("model/sbe.py", MOD)], kind="base", size=F_SMALL)
    rel = s.box(496, 46, 440, 84, "Relation path, same integer arithmetic",
                [("RNE = torch.round; hard Top-R forward, soft backward;", SUB),
                 ("tables by round(clamp(·)), straight-through gradients", SUB),
                 ("model/functional.py, model/relation.py", MOD)], kind="spec", size=F_SMALL)
    s.line([d["r"], sbe["l"]], color=INK)
    s.line([sbe["r"], rel["l"]], color=INK)
    s.text(24, 160, "loss = CE(z_B) + CE(z) + Σ_k w_k · penalty_k,   z as served: exits, one or two neighbours for 17 % and 5 % of the tokens",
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
    e1 = s.box(24, 360, 200, 100, "Checkpoint", [("last.pt", MOD), ("accord.train.cli export,", SUB),
                                                 ("scripts/make_digits.py", SUB)], kind="white", size=F_SMALL)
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
    q1 = s.box(24, 530, 220, 50, "engine.npz", [("export/sbe_tables.py", SUB)], kind="base", size=F_SMALL)
    q2 = s.box(270, 530, 300, 50, "Stable Base Engine as RTL", [("accord/engine.py, hw/rtl/accord_sbe_*", SUB)], kind="base", size=F_SMALL)
    s.line([q1["r"], q2["l"]], color=INK)
    s.line([(110, 500), (610, 500), (610, 530)], color=ARROW["muted"], dash="5 4")
    s.box(596, 530, 340, 50, "or QONNX and FINN, as in the paper", [("export/to_qonnx.py, export/finn_build.py", SUB)], kind="note", size=F_SMALL, dash="5 4")
    return s


# ======================================================================================= hardware
def fig_record_layouts() -> SVG:
    from accord import stream as st
    size = st.sizes(A, 10)
    s = SVG(W, 980, "Stream packets and the payload buffer word by word (accord/stream.py)",
            "Every packet as a strip of 32-bit words, not to scale: the header word with frame ID, epoch and kind; the "
            "image packet; the base packet; the frame packet with lattice and logits, and the number the tap puts behind "
            "its header; the evidence packet with the score words; the payload buffer with its frame slots, and a payload "
            "row with its two tag words; a witness record with the bit fields of its second and last word; the end record; "
            "and the output packet with its flag word.")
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
    s.text(XL, y + 36, "first word of every packet", size=11.5, color=MUTED)
    bits(y + 4, "", [("kind", 31, 28, 4), ("replay epoch (16 bits)", 27, 12, 16), ("frame ID (12 bits)", 11, 0, 12)])
    y += 68
    from accord.shell import image_words
    row(y, "Image packet", image_words(), "PS → DMA → base engine",
        [("header", 1.6), ("R G B R", 1), ("G B R G", 1), ("…  32 × 32 pixels, row by row, four bytes per word  …", 5), ("B R G B", 1)], "base")
    y += 66
    row(y, "Base packet", size["base"], "base engine → FIFO → checker",
        [("header", 1.6)] + [(f"z_B[{c}]", 1) for c in range(4)] + [("…", 0.7), ("z_B[9]", 1)], "base")
    y += 66
    row(y, "Frame packet", size["frame"], "base engine → tap → producer",
        [("header", 1.1), ("number", 0.9), ("H[0][0..3]", 1.2), ("…  lattice: four entries per word  …", 3.4), ("H[15][124..127]", 1.7), ("copy of z_B", 1.4)],
        "spec")
    s.text(X0, y + 54, "number: how many frames came before this one; the tap puts it in, the length does not count it. The logits come last",
           size=11.5, color=MUTED)
    y += 72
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
        [("header", 1.1), ("word 1", 1), ("members", 1.2), ("cmask: planes shown, one byte per candidate, 4 words", 4), ("digest", 1)], "spec")
    y += 60
    bits(y, "word 1", [("query planes shown", 31, 24, 4.6), ("", 23, 17, 1.6), ("rescue", 16, 16, 2), ("tie", 15, 15, 1.4), ("members", 14, 12, 2.4), ("claimed deg.", 11, 10, 3),
                       ("requested deg.", 9, 8, 3.4), ("destination", 7, 0, 3.4)])
    y += 46
    bits(y, "last word", [("", 31, 16, 8), ("digest: CRC-16 of the words before it", 15, 0, 14)])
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
    s = SVG(W, 547, "The deadline timer of the trusted layer (hw/rtl/accord_deadline_timer.v)",
            "Frames enter the programmable logic and retire from the checker IP in the same order, so the timer keeps a queue of "
            "saturating cycle counters, one per frame in the system. A counter starts when the header word of an image "
            "enters the base engine and is released when the last word of an output packet leaves the checker "
            "IP. The head of the queue is the oldest frame; the checker IP is told when that frame is older than T_max. "
            "The timer also counts the output packets: the producer IP reads this count for its frame window.")
    from accord import shell
    from accord.demo import Digits
    guard, depth = _shell_guard(), shell.timer_depth(Digits().contract, True)
    bits = (A.T_MAX).bit_length() + 1
    late = int(re.search(r"localparam integer LATE = (\d+);", (ROOT / "hw" / "rtl" / "accord_pl_shell.v").read_text(encoding="utf-8")).group(1))
    s.region(10, 10, 940, 310, "trust_bg", "accord_deadline_timer",
             note=f"expires at T_max − guard = {A.T_MAX - guard:,} cycles · {depth} counters of {bits} bits")
    obs = s.box(26, 62, 250, 96, "image entering", [("tvalid ∧ tready on the stream", SUB), ("into the base engine;", SUB),
                                                    ("word 0 of every IMAGE_WORDS", SUB)], kind="base", size=F_SMALL)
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
    cmp = s.box(820, 108, 118, 112, "compare", [("age of the", SUB), ("head", SUB), (f"> {A.T_MAX - guard - late:,}", dict(size=F_SMALL, mono=True))],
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
    s.box(10, 436, 940, 101, None,
          [("Packets are told apart by counting words, not by TLAST, so a DMA burst is timed frame by frame. The timer drives neither stream.", SUB),
           ("If a frame ever finds no free counter, expired stays high until reset: the gate then retires base logits only.", SUB),
           (f"It sees the streams through a register, and its verdict leaves through another; the {late} cycles are taken off its limit.", SUB),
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
    """(proofs and cones, synthesis estimate) as recorded in ledger/rtl_*.json."""
    return tuple(json.loads((ROOT / "ledger" / f"rtl_{k}.json").read_text(encoding="utf-8")) for k in ("formal", "synth"))


def _listed(test: str, name: str) -> int:
    """Number of injected defects in a list of a test file, read from the file itself."""
    txt = (ROOT / "tests" / f"{test}.py").read_text(encoding="utf-8")
    block = txt[txt.index(f"{name} = ["):]
    return len(re.findall(r'^    \("', block[:block.index("\n]")], re.M))


def _rtl_defects() -> dict:
    """Defects the tests put into the RTL, by what has to find them."""
    return {"proof": _listed("test_formal", "PROOF_MUTANTS") + _timer_mutants(), "cone": _listed("test_formal", "CONE_MUTANTS"),
            "engine": _listed("test_sbe", "MUTANTS")}


def _timer_mutants() -> int:
    """Number of mutated timers in tests/test_overlay_flow.py."""
    return _listed("test_overlay_flow", "TIMER_MUTANTS")


def _mutant_counts() -> tuple:
    """(all mutants, mutants in every run) of the kernels, read from the files that list them."""
    every, always = 0, 0
    for test, end in (("test_hls_csim", "# Equivalent in practice"), ("test_points", "\nSAMPLE = {")):
        txt = (ROOT / "tests" / f"{test}.py").read_text(encoding="utf-8")
        every += len(re.findall(r'^    \("([^"]+)",', txt[txt.index("MUTANTS = ["):txt.index(end)], re.M))
        sample = txt[txt.index("SAMPLE = {"):]
        always += len(re.findall(r'"([^"]+)"', sample[:sample.index("}")]))
    return every, always


def fig_verification_map() -> SVG:
    s = SVG(W, 1446, "What checks the ACCORD-IC claims in this repository",
            "The paper's model-level claims are checked by pytest against the integer reference; the C++ kernels are "
            "compared with the reference bit for bit, attacked, and mutated; host code, records and statistics have "
            "their own tests; the hand-written RTL is proved, its layers are read from the netlist; the complete accelerator, "
            "base engine and both IPs as Verilog from an open HLS tool, runs under the PS driver, alone and inside the overlay "
            "of the Ultra96-V2. Statements about the RTL of Vitis HLS and about the board need the AMD tools or the board.")

    def group(y, kind, title, rows, status_kind="pass"):
        h = 40 + 46 * len(rows)
        s.region(10, y, 940, h, kind, title)
        for k, (what, by, st) in enumerate(rows):
            yy = y + 34 + k * 46
            s.box(24, yy, 912, 40, None, [], kind="white")
            s.text(36, yy + 17, what, size=F_SMALL, within=(24, 850))
            s.text(36, yy + 33, by, size=11.5, color=MUTED, mono=True, within=(24, 850))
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
        ("golden vectors from the reference, every output bit, on two contracts and at the twelve points of the paper's breadth",
         "scripts/make_golden.py; test_points.py", "pass"),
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
        ("the energy measurement, rehearsed: marks of the simulated overlay, the trace of an invented power, the report",
         "test_external_power.py, test_measure.py, hw/measure/rehearse.py (Verilator)", "pass"),
    ])
    formal, _ = _rtl_ledgers()
    proved = [i for p in formal["proofs"] if p["kind"] == "prove" for i in p["instances"]]
    covers = sum(p["covers"] for p in formal["proofs"] if p["kind"] == "cover")
    bad = _rtl_defects()
    y = group(y, "base_bg", "The hand-written RTL (hw/rtl; open tools)", [
        (f"queues, tap, timer and its registers, payload memory, probe, control, DMA, bridge, marks: k-induction; {covers} covers",
         "test_formal.py, hw/formal (SymbiYosys, Z3)", f"{len(proved)} of {len(proved)}"),
        ("layer separation read from the netlist: every output group depends on its allowed inputs only",
         "hw/formal/run.py --only cones (Yosys)", f"{len(formal['cones'])} of {len(formal['cones'])}"),
        ("the base engine: lattice and logits of every image as in the integer model, with 10 and with 100 classes",
         "test_sbe.py, hw/sbe/run.py (Verilator)", "pass"),
        (f"defects in the RTL: {bad['proof']} must fail a proof, {bad['cone']} the cone check, {bad['engine']} the comparison of the engine",
         "ACCORD_FULL_MUTATION=1", f"{sum(bad.values())} of {sum(bad.values())}"),
    ])
    L = json.loads((ROOT / "ledger" / "rtl_path.json").read_text(encoding="utf-8"))
    U = json.loads((ROOT / "ledger" / "ultra96_overlay.json").read_text(encoding="utf-8"))["scenarios"]
    T, Q = L["contracts"], L["complete_accelerator"]
    hos, dl = T["test"]["hostile"], T["test"]["deadline"]
    y = group(y, "trust_bg", "The accelerator as RTL, with both IPs as generated Verilog (hw/path, hw/ultra96)", [
        (f"images in, logits out: {sum(Q[k]['frames'] for k in ('images', 'stream', 'pauses'))} digits, alone, back to back and with pauses: every word, flag and counter as in the reference",
         "test_path.py, hw/path/run.py --only images stream pauses (Verilator)", "pass"),
        (f"{U['smoke']['frames'] + U['burst']['frames']} digits through the overlay of the Ultra96-V2, from the ports of the PS: registers, DMA, memory at three speeds",
         "test_ultra96.py, hw/ultra96/run.py (Verilator)", "pass"),
        (f"a producer that lies in {len(hos['attacks']) - 1} ways, {hos['frames']} frames: RTL and reference agree on every word",
         "hw/path/run.py --only hostile", "pass"),
        (f"a deadline in every phase of the service ({dl['deadlines_tried']:,}): the guard band covers what the checker needs",
         "hw/path/run.py --only deadline overload", "pass"),
        ("a producer that has not been started: images leave with their base logits; then it is in step at once",
         "hw/path/run.py --only catch_up, hw/ultra96/run.py --only stalled", "pass"),
        ("the committed Verilog is what the flow generates from the sources in the repository",
         "test_open_hls.py, hls/bambu/build.py --check (Bambu)", "pass"),
        ("the state machines of both IPs, written with one bit per state, equal those of the tool in every state",
         "hls/bambu/controller.py (Verilator), test_open_hls.py", "pass"),
        ("a second contract with other sizes and word lengths, and one with the paper's sizes and load",
         "hw/path/run.py --contract stress, --contract load", "pass"),
        ("16 to 96 tokens and lattice widths of 64 to 256, each under the load the paper reports for it",
         "hw/path/points.py (Bambu), test_points.py", "pass"),
    ])
    left = [("the paper's post-HLS proofs (SVA with PDR/BMC) and place and route on the output of Vitis HLS and Vivado",
             "hls/scripts/run_hls.tcl, hw/ultra96/build_overlay.sh"),
            ("the overlay on the board: every word of the output as in the model",
             "hw/ultra96/build_overlay.sh, hw/ultra96/bringup.py"),
            ("the energy of a frame, measured on the supply rail by an instrument outside the chip",
             "hw/rtl/accord_marker.v, hw/measure/run_campaign.py, accord/measure/external.py")]
    s.rect(10, y, 940, 40 + 46 * len(left), kind="note", rx=10, sw=1.6, dash="6 4")
    s.text(22, y + 22, "Needs the AMD tools or the board", size=F_TITLE, bold=True, color=MUTED)
    for k, (what, by) in enumerate(left):
        yy = y + 34 + k * 46
        s.box(24, yy, 912, 40, None, [], kind="white")
        s.text(36, yy + 17, what, size=F_SMALL)
        s.text(36, yy + 33, by, size=11.5, color=MUTED, mono=True)
        s.text(924, yy + 26, "not run", size=F_SMALL, anchor="end", color=MUTED)
    s.h = int(y + 40 + 46 * len(left) + 10)
    return s


# ======================================================================================= repository
def fig_repo_map() -> SVG:
    s = SVG(W, 775, "Repository map", "The directories of the repository, what each holds, and how they feed each "
            "other: the contract and the reference model feed the kernels and their golden vectors; the ledger feeds "
            "the derived numbers and the figures. gnnacc/ is a separate accelerator with its own flow.")
    s.region(10, 10, 632, 755, "base_bg", "ACCORD-IC", note="Python, C++17, Verilog")
    items = [
        ("accord/", "integer reference: arith, contract, certify, checker,", "gate, rescue, policy, pipeline, theory",
         "white"),
        ("accord/model, train, export", "SBE + relation path, QAT recipe; contract", "and tables of the engine from a model",
         "white"),
        ("accord/stats, measure", "McNemar, TOST, Clopper–Pearson,", "bootstrap; board-record reduction", "white"),
        ("contract/", "gen_contract.py: manifest → C++ header", "for every kernel", "con"),
        ("hls/", "kernels and two IP top levels, C++17; scripts", "for Vitis HLS and an open HLS tool", "white"),
        ("scripts/, examples/, slurm/", "golden vectors, numbers, figures; short", "programs to start from; cluster jobs", "white"),
        ("ledger/", "values of the paper; records of campaigns,", "RTL runs and proofs; board runs (empty)", "white"),
        ("hw/", "RTL and generated Verilog; the Ultra96-V2", "overlay; simulations, proofs, estimate", "white"),
        ("models/digits/", "the demonstration network: tables, contract,", "test images, Verilog of its two IPs", "white"),
        ("tests/, docs/, notebooks/", "pytest suites; method, hardware, simulation,", "figures, films, two pages to try; the PS notebook", "white"),
    ]
    for k, (name, l1, l2, kind) in enumerate(items):
        y = 46 + k * 71
        s.box(24, y, 604, 62, None, [], kind=kind)
        s.text(36, y + 36, name, size=13.5, bold=True, mono=True, within=(30, 272))
        s.text(282, y + 26, l1, size=F_SMALL, within=(272, 622))
        s.text(282, y + 45, l2, size=F_SMALL, within=(272, 622))
    s.region(656, 10, 294, 755, "spec_bg", "gnnacc/", note="separate IP")
    gitems = [("hls/", ["kernel, 3 testbenches,", "21 configs, mutants"]),
              ("pynq/", ["driver, bit-exact model,", "emulated IP, GAT helper"]),
              ("notebooks/", ["CIFAR-100 GAT notebook,", "recorded PL-18 log"]),
              ("ultra96_overlay/", ["Vivado Tcl, build scripts,", "timing gate"]),
              ("tools/", ["resource model, exports,", "report parsers, copy"]),
              ("docs/", ["architecture, interface,", "notebook, revision notes"])]
    for k, (name, ls) in enumerate(gitems):
        y = 46 + k * 118
        s.box(670, y, 266, 104, name, [(l, SUB) for l in ls], kind="white", title_size=F_BODY)
    return s


# ======================================================================================= the open HLS flow
def fig_open_flow() -> SVG:
    man = json.loads((ROOT / "hw" / "gen" / "manifest.json").read_text(encoding="utf-8"))
    n_v = len(man["files"])
    s = SVG(W, 640, "From one C++ source to RTL, with the vendor's HLS tool or with an open one",
            "The contract manifest gives a C++ header. The two IP top levels and their kernels are C++17. Two ways lead "
            "from there to Verilog: Vitis HLS, which was not available here, and Bambu, an open-source HLS tool, "
            "whose output is corrected in one kind of line, gets its state machines rewritten with one bit per state, is checked by "
            "hls/bambu/build.py and committed under hw/gen. Both ways end in IPs "
            "with the same streams, memory ports and registers. The generated Verilog is simulated with Verilator, "
            "mapped to cells with Yosys, and is what the overlay of the Ultra96-V2 is made of, for which Vivado alone is needed.")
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
    bam = s.box(328, 188, 292, 82, "C++ → Verilog", [(f"scheduled for {max(man['schedule_ns'].values()):g} of the 5 ns; interfaces", SUB), ("from the directives in hls/bambu/*.cpp", SUB)], kind="white", size=F_SMALL)
    fix = s.box(644, 188, 292, 82, "corrected and rewritten", [("a look at an empty stream loses a word;", SUB), ("the state machine gets a bit per state", SUB)], kind="white", size=F_SMALL)
    chk = s.box(328, 288, 292, 110, "checked", [("both state machines, in every state;", SUB), ("the number of corrected places; no", SUB),
                                                 ("access to a bus nobody connects; same", SUB), ("names in every run", SUB)], kind="white", size=F_SMALL)
    gen = s.box(644, 288, 292, 110, "hw/gen, models/digits/rtl", [(f"{n_v} files: two IPs, their memories, the", SUB), ("tool's library; a manifest with the", SUB),
                                                ("digests of the sources and options, so a", SUB), ("test notices when they no longer fit", SUB)], kind="trust", size=F_SMALL)
    s.line([(690, 108), (690, 134), (474, 134), (474, 188)], color=ARROW["ink"])
    s.line([(690, 134), (159, 134), (159, 158)], color=ARROW["muted"], dash="5 4")
    s.line([bam["r"], fix["l"]], color=ARROW["trust"])
    s.line([fix["b"], (790, 279), (474, 279), chk["t"]], color=ARROW["trust"])
    s.line([chk["r"], gen["l"]], color=ARROW["trust"])
    same = s.box(24, 288, 270, 110, "same streams, same registers", [("the driver takes either; in the overlay", dict(size=12.5, color=MUTED)), ("the IPs of Vitis HLS need wrappers with", dict(size=12.5, color=MUTED)),
                                                                      ("the ports of hw/rtl/accord_*_ip.v, which", dict(size=12.5, color=MUTED)), ("are still to be written", dict(size=12.5, color=MUTED))],
                 kind="white", size=F_SMALL)
    s.line([vit["b"], same["t"]], color=ARROW["muted"], dash="5 4")
    # what uses it
    s.region(10, 426, 940, 158, "ps_bg", "What the Verilog goes into")
    from math import floor
    syn = _rtl_ledgers()[1]
    lut = 100 * sum(syn["pl"]["digits"]["ips"][k]["lut"] for k in ("producer", "checker")) / syn["pl"]["digits"]["device"]["lut"]
    uses = [("simulated", ["hw/path, hw/ultra96 with Verilator: the", "accelerator cycle by cycle under the PS driver"], "white"),
            ("mapped to cells", [f"hw/synth, Yosys: the two IPs take {floor(lut + 0.5)} % of the", "LUTs of the ZU3EG (an estimate)"], "white"),
            ("checked again", ["regenerated and compared file by file", "(test_open_hls.py, with the tool)"], "white"),
            ("the overlay", ["hw/ultra96/build_overlay.sh: Vivado alone,", "without Vitis HLS; not run here"], "note")]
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
    s.box(10, 594, 940, 38, None, [(f"{man['tool']}, contract {man['contract']}. Cycles are a property of this schedule; no place and route has confirmed the clock.", SUB)],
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
         ["a network for digits, trained", "and run on the RTL; the model", "equal to the integer pipeline"]),
        ("Contract → C_q10", ["q10 RNE, tie order,", "Commit rule"], "con",
         ["accord/export/cli.py", "accord/contract.py", "contract/gen_contract.py"],
         ["JSON round trip and digest;", "header up to date", "(gen_contract.py --check)"]),
        ("FINN: Stable Base Engine", ["q3–q6 dataflow build"], "base",
         ["accord/engine.py", "hw/rtl/accord_sbe_*.v", "accord/export/finn_build.py"],
         ["an engine in the manner of FINN", "as open RTL, equal to the model;", "QONNX export for FINN itself"]),
        ("HLS IPs", ["producer and checker", "(paper: 2 IPs)"], "spec",
         ["hls/src/accord_*_top.cpp", "hls/scripts/run_hls.tcl", "hls/bambu/build.py"],
         ["C simulation; both IPs built by", "an open HLS tool and run as", "Verilog, word for word"]),
        ("RTL proofs", [f"{R['reference'][0]}/{R['reference'][1]} (reference),",
                        f"{R['optimized'][0]}/{R['optimized'][1]} (optimized)"], "trust",
         ["accord/theory.py", "tests/test_checker.py", "hw/formal/run.py"],
         ["theorems checked on the model;", "the hand-written RTL proved,", "its layers read out"]),
        ("Place & route", [f"{O['reference']}/{O['optimized']} runs,", "WNS +0.62/+0.85 ns"], "base",
         ["hw/ultra96/overlay.tcl", "hw/ultra96/build_overlay.sh", "hw/rtl/accord_ultra96.v"],
         ["block design read back from the", "script; the whole PL mapped to", "cells with Yosys"]),
        ("Board campaigns", [f"{T['boards']['reference']}/{T['boards']['optimized']} boards,",
                             f"{T['bursts']['reference']}/{T['bursts']['optimized']} bursts"], "ps",
         ["hw/ultra96/bringup.py", "hw/measure/run_campaign.py", "accord/measure/, accord/stats/"],
         ["the same driver on the overlay", "as RTL; the energy measurement", "from outside, rehearsed there"]),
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
    **hardware_diagrams.FIGURES,
    "system_overview": fig_system_overview,
    "frame_sequence": fig_frame_sequence,
    "checker_obligations": fig_checker_obligations,
    "gate_commit": fig_gate_commit,
    "bitplane_split": fig_bitplane_split,
    "ca_arcs_flow": fig_ca_arcs_flow,
    "rescue_bound": fig_rescue_bound,
    "contract_flow": fig_contract_flow,
    "training_export": fig_training_export,
    "record_layouts": fig_record_layouts,
    "verification_map": fig_verification_map,
    "repo_map": fig_repo_map,
    "queues_tails": fig_queues_tails,
    "toolflow": fig_toolflow,
    "word_lengths": fig_word_lengths,
    "deadline_timer": fig_deadline_timer,
    "request_rule": fig_request_rule,
    "open_flow": fig_open_flow,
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
