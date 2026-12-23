#!/usr/bin/env python3
"""Draw the ACCORD-IC block diagrams of docs/figures.

  python3 docs/figures/make_diagrams.py              writes every diagram next to this script
  python3 docs/figures/make_diagrams.py --only system_overview frame_sequence

Every diagram is drawn from this repository's code: module names, call order, check order, record
offsets (accord.hwlayout), constants (accord.config) and the closed forms of accord.theory. Numbers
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
    s.text(82, 292, "payload rows P,", size=F_SMALL, color=INK)
    s.text(82, 309, "read only after", size=F_SMALL, color=INK)
    s.text(82, 326, "a grant", size=F_SMALL, color=INK)

    # ---------------------------------------------------------------- permission boundary
    s.line([(10, 390), (930, 390)], color=ARROW["err"], sw=1.8, dash="8 5", head=False)
    s.label(24, 394, "permission boundary: no read or write without a grant", anchor="start",
            color=ARROW["err"], bold=True)

    # ---------------------------------------------------------------- trusted gate
    s.region(10, 412, 920, 252, "trust_bg", "TRUSTED GATE")
    nx = 22 + text_width("TRUSTED GATE", F_TITLE, bold=True) + 18
    s.text(nx, 434, "· separate IPs; each reads the contract", size=F_SMALL, color=MUTED, within=(nx - 1, 436))
    ck = s.box(690, 452, 230, 88, "Independent checker", [("separate IP, sole grant source", SUB),
                                                          ("recomputes bounds, ties, R_i", SUB),
                                                          ("checker.py", MOD)], kind="trust")
    gct = s.box(520, 452, 130, 88, "GCT", [("one entry per", SUB), ("granted dest.", SUB), ("gate.py", MOD)],
                kind="trust")
    rp = s.box(330, 452, 160, 88, "Replay", [("payload of this", SUB), ("frame: epoch,", SUB),
                                             ("owner and CRC", SUB)], kind="trust")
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
    # payload rows from the trunk to the replay port (dashed: only after a grant)
    s.line([(70, 260), (70, 372), (446, 372), (446, 452)], color=ARROW["spec"], dash="5 4")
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
    s = SVG(W, 742, "One frame through the three IPs, as driven by accord/driver.py",
            "Sequence of one frame: the base engine delivers z_B and H; the PS driver computes the requests and the "
            "exit test; an exiting frame retires z_B with no IP call. Otherwise the driver begins the frame on the "
            "checker and the gate, runs the sidecar, the checker and, for a grant, the GCT allocation for every "
            "requested destination, and finally asks the gate to commit once.")
    heads = [("PS driver", "driver.py", "ps"), ("Stable Base Engine", "PL, FINN", "base"),
             ("Sidecar IP", "accord_sidecar_top", "spec"), ("Checker IP", "accord_checker_top", "trust"),
             ("Gate IP", "accord_gate_top", "trust")]
    xs = []
    for k, (t, sub, kind) in enumerate(heads):
        x = 20 + k * 186
        s.box(x, 12, 176, 56, t, [(sub, MOD if "_" in sub or sub.endswith(".py") else SUB)], kind=kind, pad=6)
        xs.append(x + 88)
    for x in xs:
        s.line([(x, 68), (x, 700)], color="#9A9A9A", sw=1.2, dash="4 4", head=False)
    D, SB, SC, CK, GT = xs

    def msg(y, a, b, text, color=ARROW["ps"], ret=False, lx=None):
        s.line([(a, y), (b, y)], color=color, sw=1.5, dash="6 4" if ret else None)
        s.label(lx if lx is not None else (a + b) / 2, y - 6, text, color=INK, size=F_SMALL)

    def frame(y0, y1, tag, cond, x0=8, x1=952):
        s.rect(x0, y0, x1 - x0, y1 - y0, kind="note", rx=4, sw=1.2, fill="none")
        tw = text_width(tag, F_SMALL, bold=True) + 16
        s.polygon([(x0, y0), (x0 + tw, y0), (x0 + tw, y0 + 14), (x0 + tw - 8, y0 + 21), (x0, y0 + 21)],
                  "#FFFFFF", "#9A9A9A", sw=1.2)
        s.text(x0 + 7, y0 + 15, tag, size=F_SMALL, bold=True)
        s.text(x0 + tw + 8, y0 + 15, cond, size=F_SMALL, color=MUTED)

    msg(98, SB, D, "z_B and lattice H, every frame", color=ARROW["base"], ret=True)
    s.box(D + 8, 112, 262, 40, None, [("R = requests(z_B): degree LUT", SUB), ("exit = exit test on the z_B margin", SUB)],
          kind="ps", align="left", size=F_SMALL)
    frame(166, 214, "alt", "[exit test passes]")
    s.text(130, 202, "no IP is called: z_B retires as the visible output (paper: 74% of frames, optimized build)",
           size=F_SMALL)
    frame(222, 668, "else", "[relation work]")
    msg(262, D, CK, "CK_BEGIN(frame, epoch, z_B, fault): frame state reset")
    msg(294, D, GT, "GT_BEGIN(frame, epoch): empty GCT")
    frame(312, 562, "loop", "[every destination i with R_i > 0]", x0=16, x1=944)
    msg(354, D, SC, "sidecar(ev, i, R_i, slack, scheduler, rescue_ok)")
    msg(384, SC, D, "witness, stats: W, WQ, stop depth", color=ARROW["spec"], ret=True)
    msg(418, D, CK, "CK_CHECK(ev, witness)")
    msg(448, CK, D, "verdict: ok + grant | refused | reason 2–12", color=ARROW["trust"], ret=True)
    frame(462, 552, "opt", "[the verdict carries a grant]", x0=24, x1=936)
    msg(504, D, GT, "GT_ALLOCATE(grant)")
    msg(536, GT, D, "allocated: frame, epoch, free entry, token verified", color=ARROW["trust"], ret=True)
    msg(598, D, GT, "GT_COMMIT(z_B, ev, cycles, checker_fault)")
    s.rect(GT - 7, 600, 14, 38, kind="trust", rx=2, sw=1.2)
    msg(650, GT, D, "outcome: z, c, R̂, the five Commit conditions", color=ARROW["trust"], ret=True)
    s.box(20, 682, 920, 52, None,
          [("The driver is untrusted. The checker recomputes R_i from z_B (reason 6, request) and the gate", SUB),
           ("re-derives Adm_C from the grants it holds, so a wrong driver can at worst cost a refusal.", SUB)],
          kind="white", align="left", size=F_SMALL)
    return s


# ======================================================================================= checker
def _cpp_reasons() -> dict:
    import re
    txt = (ROOT / "hls" / "include" / "accord_types.h").read_text(encoding="utf-8")
    body = txt[txt.index("enum Reason"):]
    body = body[:body.index("}")]
    return {m.group(1).lower(): int(m.group(2)) for m in re.finditer(r"R_([A-Z_]+)\s*=\s*(\d+)", body)}


def fig_checker_obligations() -> SVG:
    from accord.hwlayout import REASONS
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
            "in accord/hwlayout.py and hls/include/accord_types.h). A refusal (claim 0) is accepted with no grant. Only "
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
            "verifies. At Commit the gate replays every granted payload row (epoch, owner, CRC), recomputes Adm_C from "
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
    s.box(338, 46, 290, 84, "Replay, per granted member j", [("row_epoch[j] = epoch of the frame", SUB),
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
    names = [("Adm_C", "committed degrees admissible"), ("ReplayOK", "rows: epoch, owner, CRC"),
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
        ("2  C++17 kernels of the IPs", ["gen_contract.py writes the header;", "sidecar, checker and gate (hls/)"], 335),
        ("3  PS side and the board", ["driver.py, pynq_engine.py; hw/ scripts", "take --contract contract.json"], 646),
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
def fig_hw_ips() -> SVG:
    from accord.hwlayout import dtypes
    size = {k: v.itemsize for k, v in dtypes().items()}
    s = SVG(W, 628, "The three ACCORD-IC IPs: control registers, record ports and records",
            "PS-side control drives three Vitis HLS top levels through AXI4-Lite registers; each IP reads and writes "
            "records in DDR through one AXI4 master bundle (gmem). Scalar arguments and record base addresses are "
            "AXI4-Lite registers. Record sizes are the host-compiler layout of accord/hwlayout.py.")
    s.region(10, 10, 940, 96, "ps_bg", "PS  ·  Python on the ARM cores")
    s.box(24, 44, 912, 50, "driver.py over PynqEngine (pynq_engine.py)",
          [("one Engine operation per IP call; registers by regmap.py from the generated x<ip>_hw.h; "
            "ap_start, ap_done", SUB)], kind="ps", size=F_SMALL)
    s.region(10, 122, 940, 300, "base_bg", "PL")
    ips = [
        ("Sidecar IP", "accord_sidecar_top", "spec", ["dest, r_req, slack,", "scheduler, rescue_ok"],
         ["ev  → read", "witness  ← write", "stats  ← write"], "CA-ARCS for one destination"),
        ("Checker IP", "accord_checker_top", "trust", ["cmd: CK_BEGIN 0, CK_CHECK 1", "frame, epoch, z_B, fault"],
         ["ev, w  → read", "verdict  ← write"], "static frame state; sole grant source"),
        ("Gate IP", "accord_gate_top", "trust", ["cmd: GT_BEGIN 0, ALLOCATE 1,", "COMMIT 2; frame, epoch, z_B,",
                                                "cycles, checker_fault"],
         ["ev, grant  → read", "allocated, outcome  ← write"], "static GCT; one Commit per frame"),
    ]
    for k, (t, top, kind, regs, ports, role) in enumerate(ips):
        x = 24 + k * 308
        s.box(x, 158, 296, 250, None, [], kind=kind)
        s.text(x + 12, 182, t, size=F_BODY, bold=True)
        s.text(x + 12, 200, top, size=F_SMALL, mono=True, color=MUTED)
        s.text(x + 12, 226, "AXI4-Lite", size=F_SMALL, bold=True)
        for j, r in enumerate(regs):
            s.text(x + 12, 244 + j * 17, r, size=F_SMALL, within=(x, x + 296))
        s.text(x + 12, 312, "AXI4 master (gmem)", size=F_SMALL, bold=True)
        for j, p in enumerate(ports):
            s.text(x + 12, 330 + j * 17, p, size=F_SMALL, mono=True, within=(x, x + 296))
        s.text(x + 12, 396, role, size=F_SMALL, color=MUTED, within=(x, x + 296))
        s.line([(x + 148, 94), (x + 148, 158)], color=ARROW["ps"], tail=True)
    s.label(236, 118, "AXI4-Lite control and status", color=ARROW["ps"], bg_fill="#FFFFFF")
    s.region(10, 440, 940, 120, "con_bg", "DDR  ·  records shared by the PS and the IPs (sizes in bytes)")
    for k in range(3):
        s.line([(172 + k * 308, 408), (172 + k * 308, 440)], color=ARROW["con"], tail=True)
    recs = [("Evidence", "q, k, P, replay"), ("Witness", "sidecar claim"),
            ("SidecarStats", "W, WQ, depth"), ("Verdict", "ok, reason, grant"), ("Grant", "token for the GCT"),
            ("Outcome", "z, c, R̂, Δz_G")]
    x = 24
    for name, what in recs:
        w = 146
        s.box(x, 476, w, 70, name, [(f"{size[name]:,} B", dict(size=F_SMALL, mono=True)), (what, SUB)],
              kind="white", size=F_SMALL)
        x += w + 9.6
    s.box(10, 574, 940, 46, None,
          [("Ports as the INTERFACE pragmas in hls/src declare them, one m_axi bundle (gmem) per IP; Outcome for 100", SUB),
           ("classes. The generated driver header and the synthesised interface are the authority (docs/HARDWARE.md).", SUB)],
          kind="note", align="left", size=F_SMALL)
    return s


def fig_record_layouts() -> SVG:
    from accord.hwlayout import dtypes
    dts = dtypes()
    order = ["Witness", "Grant", "Verdict", "SidecarStats", "Evidence", "Outcome"]
    kinds = {"Witness": "spec", "Grant": "trust", "Verdict": "trust", "SidecarStats": "spec", "Evidence": "con",
             "Outcome": "trust"}
    s = SVG(W, 900, "Byte layout of the records exchanged with the IPs (accord/hwlayout.py)",
            "Each record drawn to its own scale, fields at their offsets in the natural-alignment layout that "
            "tests/test_hwlayout.py checks against the host C++ compiler. Grey: alignment padding.")
    xb, wb = 24, 912
    y = 14
    for name in order:
        dt = dts[name]
        s.text(xb, y + 16, name, size=F_BODY, bold=True)
        s.text(xb + text_width(name, F_BODY, bold=True) + 10, y + 16, f"{dt.itemsize:,} bytes", size=F_SMALL,
               color=MUTED)
        s.text(xb + wb, y + 16, f"offsets 0 … {dt.itemsize - 1}", size=11.5, anchor="end", color=MUTED)
        sc = wb / dt.itemsize
        yb = y + 24
        s.rect(xb, yb, wb, 28, fill="#E6E6E6", stroke="#9A9A9A", rx=2, sw=1.0)
        below = []
        for fname in dt.names:
            sub, off = dt.fields[fname][0], dt.fields[fname][1]
            fx, fw = xb + off * sc, sub.itemsize * sc
            s.rect(fx, yb, max(fw, 1.5), 28, kind=kinds[name], rx=1, sw=0.8)
            if text_width(fname, 11.5) + 6 <= fw:
                s.text(fx + fw / 2, yb + 18, fname, size=11.5, anchor="middle")
            else:
                below.append((fx + fw / 2, fname))
        placed: list = []          # (lane, x0, x1, leader_x)
        for cx, fname in sorted(below):
            tw = text_width(fname, 11.5)
            span = (cx - 4 - tw, cx - 4) if cx - 4 - tw >= xb else (cx + 4, cx + 4 + tw)
            lane = 0
            while True:
                clash = any(p[0] == lane and not (span[1] + 6 < p[1] or span[0] > p[2] + 6) for p in placed)
                crossed = any(p[0] > lane and span[0] - 2 <= p[3] <= span[1] + 2 for p in placed)
                crosses = any(p[0] < lane and p[1] - 2 <= cx <= p[2] + 2 for p in placed)
                if not (clash or crossed or crosses):
                    break
                lane += 1
                if lane > 6:
                    raise Overflow(f"no room for the label {fname} of {name}")
            ly = yb + 44 + lane * 15
            s.line([(cx, yb + 28), (cx, ly - 4)], color="#6B6B6B", sw=0.9, head=False)
            s.text(span[0], ly, fname, size=11.5)
            placed.append((lane, span[0], span[1], cx))
        lane_end = [0] * (1 + max([p[0] for p in placed], default=-1))
        y = yb + 40 + 15 * len(lane_end) + 14
    s.text(xb, y + 8, "Grey: alignment padding. Outcome for 100 classes. The HLS-generated header is the authority "
           "on the board; compare it with accord.hwlayout.describe().", size=11.5, color=MUTED)
    s.h = int(y + 22)
    return s


# ======================================================================================= verification
def fig_verification_map() -> SVG:
    s = SVG(W, 760, "What checks the ACCORD-IC claims in this repository",
            "The paper's model-level claims are checked by pytest against the integer reference; the C++ kernels are "
            "compared with the reference bit for bit, attacked, and mutated; host code, records and statistics have "
            "their own tests. Statements about generated RTL and the board need the AMD tools or an Ultra96.")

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
    y = group(y, "spec_bg", "C++ kernels (tests/test_hls_csim.py, make csim)", [
        ("golden vectors from the reference, every output bit, on two contracts", "scripts/make_golden.py", "pass"),
        ("attacks a vector cannot express: modified, replayed or second grants, second Commit",
         "hls/tb/tb_accord.cpp", "pass"),
        ("28 kernel mutants must each fail the suite (12 in every pytest run)", "ACCORD_FULL_MUTATION=1",
         "28 of 28"),
    ])
    y = group(y, "ps_bg", "Host side, records and statistics", [
        ("record offsets vs the host C++ compiler; register calls on a fake MMIO",
         "test_hwlayout.py, test_regmap.py", "pass"),
        ("driver = reference pipeline frame by frame; PynqEngine on a model of the IPs",
         "test_driver.py, test_pynq_engine.py", "pass"),
        ("McNemar, TOST, Clopper–Pearson, bootstrap; the paper's derived numbers",
         "test_stats.py, test_ledger.py", "pass"),
    ])
    s.rect(10, y, 940, 40 + 46 * 2, kind="note", rx=10, sw=1.6, dash="6 4")
    s.text(22, y + 22, "Needs RTL, the AMD tools or the board", size=F_TITLE, bold=True, color=MUTED)
    for k, (what, by) in enumerate([
            ("post-HLS properties: GCT only from the checker's token, current replay, shadow isolation",
             "paper: SVA with PDR/BMC on the generated RTL"),
            ("board equivalence and the energy campaign", "hw/ps/bringup.py, hw/measure/run_campaign.py")]):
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
        ("hls/", "three IPs as C++17 kernels, testbench,", "Vitis HLS script, csim Makefile", "white"),
        ("scripts/", "golden vectors, derived numbers,", "paper figures", "white"),
        ("ledger/", "paper_reported.json: values from the", "paper; measured.json: board runs", "white"),
        ("hw/, slurm/", "board bring-up and energy campaign;", "training and export jobs", "white"),
        ("tests/, docs/", "pytest suites; method, assumptions,", "hardware, verification, figures", "white"),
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
            "optimized build, followed by the post-route LUT ownership bar. All numbers are values reported in the "
            "paper, read from ledger/paper_reported.json.")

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
    fin = stage(24, 44, 150, 84, "AXI4-Stream in", [f"one frame per", f"{cfg['ii_cycles']['optimized'] / 1000:.1f}k cycles (II)"],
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
    sp = stage(262, 186, 200, 92, "Bit-plane split", ["q6 code +", "4 residual planes"], "spec")
    ca = stage(486, 186, 216, 92, "NRE + CA-ARCS", [f"tails: NRE +{tails['NRE']:.2f}k,",
                                                   f"rescue +{tails['rescue']:.2f}k cycles"], "spec")
    pw = stage(726, 186, 200, 92, "Proposal + witness", ["queue to the checker"], "spec", q="proposal_witness")
    s.line([(218, 128), (218, 186)], color=ARROW["base"])
    s.label(210, 168, "H: 16×128", anchor="end", color=INK, bg_fill="#FFF8F0")
    s.line([tr["r"], sp["l"]], color=ARROW["spec"])
    s.line([sp["r"], ca["l"]], color=ARROW["spec"])
    s.line([ca["r"], pw["l"]], color=ARROW["spec"])

    # ---------------------------------------------------------------- permission boundary
    s.line([(10, 322), (940, 322)], color=ARROW["err"], sw=1.8, dash="8 5", head=False)
    s.label(300, 326, "permission boundary", anchor="start", color=ARROW["err"], bold=True)

    # ---------------------------------------------------------------- trusted gate
    s.region(10, 346, 930, 148, "trust_bg", "TRUSTED GATE", title_right=True)
    ck = stage(24, 382, 172, 100, "Checker", [f"full pool: {F1['checker_full_pool_candidates']} candidates",
                                              f"tail +{tails['checker']:.2f}k cycles"], "trust", q="checker")
    gct = stage(214, 382, 146, 100, "GCT", [f"tail +{tails['GCT']:.2f}k", "cycles"], "trust", q="gct")
    rp = stage(378, 382, 146, 100, "Replay", ["epoch, owner,", "CRC-16"], "trust", q="replay")
    ms = stage(542, 382, 132, 100, "Messages", ["gate q5,", "shift q4"], "trust")
    sh = stage(692, 382, 122, 100, "Shadow", ["q24 state"], "trust", q="shadow")
    cm = s.box(832, 382, 94, 100, "Commit", [("once per", SUB), ("frame", SUB)], kind="trust", sw=2.0, valign="top")
    for n, (a, b) in enumerate([(ck, gct), (gct, rp), (rp, ms), (ms, sh), (sh, cm)], start=2):
        s.line([a["r"], b["l"]], color=ARROW["trust"], sw=1.8 if n == 2 else 1.4)
        s.badge((a["r"][0] + b["l"][0]) / 2, a["cy"] + 24, n, color=ARROW["trust"], r=9)
    s.line([cm["r"], (952, cm["cy"]), (952, outq["cy"]), (926, outq["cy"])], color=ARROW["trust"], sw=2.0)
    s.line([(826, 278), (826, 304), (110, 304), (110, 382)], color=ARROW["spec"], sw=1.8)
    s.badge(110, 322, 1, color=ARROW["err"])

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
         ["hls/src/accord_*_top.cpp", "hls/scripts/run_hls.tcl", "hls/Makefile"],
         ["C simulation of the kernels,", "bit-exact against golden", "vectors of the reference"]),
        ("RTL proofs", [f"{R['reference'][0]}/{R['reference'][1]} (reference),",
                        f"{R['optimized'][0]}/{R['optimized'][1]} (optimized)"], "trust",
         ["accord/theory.py", "tests/test_theory.py", "tests/test_checker.py"],
         ["lemmas, propositions and", "theorems as randomized and", "exhaustive model checks"]),
        ("Place & route", [f"{O['reference']}/{O['optimized']} runs,", "WNS +0.62/+0.85 ns"], "base",
         ["hls/scripts/run_hls.tcl", "accord/regmap.py", "accord/hwlayout.py"],
         ["register map and record", "layouts generated and", "checked against the kernels"]),
        ("Board campaigns", [f"{T['boards']['reference']}/{T['boards']['optimized']} boards,",
                             f"{T['bursts']['reference']}/{T['bursts']['optimized']} bursts"], "ps",
         ["hw/ps/bringup.py", "hw/measure/run_campaign.py", "accord/measure/, accord/stats/"],
         ["driver and reduction run on", "a software model of the", "overlay; statistics on the ledger"]),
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
