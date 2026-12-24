"""The relation-path shell (hw/rtl/accord_pl_shell.v) as scripts and the PS see it.

The shell is the RTL between the base engine, the PS, the producer IP and the checker IP: the four stream queues, the
tap in front of the producer, the payload buffer, the deadline timer and the probe. This module gives

    parameters(c)              the Verilog parameters of the shell for a contract (the block design sets the same values)
    guard(c)                   the guard band of the deadline, in cycles
    frames_in_system(c)        the most frames that can be between the Base FIFO and the gate's exit
    frames_in_time(c, cycles)  the longest burst of which every frame is served in time, for a frame interval
    read_probe(rd)             the probe's registers as a dict, read through any ``rd(offset) -> word``

and the register map of the probe. Nothing here is specific to a board.
"""
from __future__ import annotations

from . import stream as st
from .config import envelope
from .contract import Contract

PROBE_ID = 0x41435244           # "ACRD"
PROBE_VERSION = 2
PROBE_BINS = 32
PROBE = {                       # register: byte offset
    "id": 0x00, "version": 0x04, "retired": 0x08, "in_system": 0x0C, "max_in_system": 0x10, "expired_events": 0x14,
    "last_age": 0x18, "max_age": 0x1C, "payload_written": 0x20, "payload_read": 0x24,
    "occ_base": 0x28, "occ_evidence": 0x2C, "occ_witness": 0x30, "occ_out": 0x34, "occ_frame": 0x38, "passed_over": 0x3C,
}
PROBE_HIST = 0x40               # 32 words: the latency histogram
QUEUES = ("base", "evidence", "witness", "out", "frame")
ENGINE_FRAMES = 6               # frames that can be inside the base engine: five headers in its queue and one in its head


def _pow2(n: int) -> int:
    d = 16
    while d < n:
        d *= 2
    return d


def guard(c: Contract) -> int:
    """Guard band of the deadline in cycles.

    The checker IP looks at the deadline timer between the pieces of its work, and for the last time in the Commit
    itself. A deadline that passes just after a look is seen at the next one, and then the output packet is still to
    be written. Frames that waited behind that frame since the same cycle are late with it, and leave one after the
    other. So that every frame has left the gate by T_max, the timer reports ``expired`` this many cycles before
    T_max: the longest piece of work, the output packet with the output stream stalled as long as the envelope
    allows, and the way out for every other frame that can be in the system.

    The pieces are counted in loop iterations of the source, at two cycles each. That this is enough for the
    generated checker IP is measured, not assumed: hw/path moves the deadline over every phase of the service, and
    overruns the path with a burst (ledger/rtl_path.json). For another HLS tool or clock it has to be measured
    again."""
    size, steps = st.sizes(c.a, c.ncls), checker_steps(c)
    out = size["out"] * (1 + envelope(c.a).output_arbitration)
    return 2 * max(steps[k] for k in ("evidence", "record", "replay", "settle")) + out + (frames_in_system(c) - 1) * 2 * steps["late"]


def checker_steps(c: Contract) -> dict:
    """Loop iterations of the pieces of work the checker IP does between two looks at the deadline timer
    (hls/src/accord_checker_top.cpp and the functions it calls), at most."""
    a, size = c.a, st.sizes(c.a, c.ncls)
    omission = c.ncls * (a.DM + 2)                                          # Eq. (13) with its part per frame
    return {
        "evidence": size["evidence"] + a.N * a.DS // 2,                     # a packet taken from its queue, and unpacked
        "record": size["witness"] + a.NCAND * (a.DS + 2) + omission,        # a record taken; masks, bounds, closure, rescue
        "replay": a.RMAX * (size["payload_row"] + a.DC // 4 * (3 + a.DM)) + a.DM,     # rows, CRCs, messages, shadow state
        "settle": 2 * a.N + omission + a.DM + c.ncls * (a.DM + 1),          # Adm_C, pooling, head, range
        "late": size["base"] + 2 * c.ncls + size["out"] + st.CC_COUNT,      # a frame that is late when its turn comes, whole
    }


def depths(c: Contract) -> dict:
    """Words each queue must hold: the paper's depths in packets (Fig. 1) times the packet sizes; the evidence
    queue holds one packet per frame of the non-reuse window."""
    size, env = st.sizes(c.a, c.ncls), envelope(c.a)
    return {"base": env.q_base * size["base"], "evidence": c.a.NONREUSE * size["evidence"],
            "witness": env.q_witness * size["witness"], "out": env.q_out * size["out"]}


def frames_in_system(c: Contract) -> int:
    """Most frames that can be in the system at once. The Base FIFO holds 2**AW_BASE + 1 words, so at most
    2**AW_BASE // BASE_WORDS + 1 frames have a header word in it; one more is being served."""
    return _pow2(depths(c)["base"]) // st.sizes(c.a, c.ncls)["base"] + 2


def timer_depth(c: Contract, engine: bool = False) -> int:
    """Counters of the deadline timer, a power of two: one for every frame that can be in the system, those in the base
    engine included when a frame enters with its image."""
    d = 2
    while d < frames_in_system(c) + (ENGINE_FRAMES if engine else 0):
        d *= 2
    return d


def frames_in_time(c: Contract, interval: int) -> int | None:
    """The longest burst of which every frame is served before the timer expires, when the PL needs ``interval``
    cycles per frame; None if any burst is.

    The deadline of a frame counts from the cycle its base packet enters the Base FIFO. A burst fills that FIFO
    at once, so its k-th frame waits for the k - 1 before it and leaves after k intervals; a frame that has to
    wait for room in the FIFO enters behind at most frames_in_system - 1 others."""
    if interval <= 0:
        raise ValueError("the frame interval is a positive number of cycles")
    limit = c.t_max - guard(c)
    return None if frames_in_system(c) * interval <= limit else max(1, limit // interval)


def hist_shift(t_max: int) -> int:
    """log2 of the histogram bin width: the 32 bins reach at least 1.5 T_max."""
    s = 0
    while (PROBE_BINS << s) < t_max + t_max // 2:
        s += 1
    return s


def image_words(side: int = 32) -> int:
    """Words of an image packet: header, three bytes per pixel."""
    return 1 + side * side * 3 // 4


def parameters(c: Contract, engine: bool = False) -> dict:
    """Verilog parameters for contract c: of ``accord_path``, where the PS plays the base engine and a frame enters with
    its base packet; with ``engine`` of ``accord_system``, where it enters with its image."""
    size = st.sizes(c.a, c.ncls)
    aw = {q: _pow2(n).bit_length() - 1 for q, n in depths(c).items()}
    enter = {"IMAGE_WORDS": image_words()} if engine else {"ENTER_WORDS": size["base"], "FRAME_DROP": 0}
    return {"AW_BASE": aw["base"], "AW_FRAME": _pow2(2 * size["frame"]).bit_length() - 1, "AW_EVIDENCE": aw["evidence"],
            "AW_WITNESS": aw["witness"], "AW_OUT": aw["out"], "AW_PAYLOAD": _pow2(size["payload"]).bit_length() - 1,
            "T_MAX": c.t_max, "T_GUARD": guard(c), **enter, "FRAME_WORDS": size["frame"], "OUT_WORDS": size["out"],
            "TIMER_DEPTH": timer_depth(c, engine), "HIST_SHIFT": hist_shift(c.t_max)}


def read_probe(rd) -> dict:
    """The probe's registers. ``rd(offset)`` returns the 32-bit word at a byte offset."""
    raw = {k: int(rd(off)) & 0xFFFFFFFF for k, off in PROBE.items()}
    if raw["id"] != PROBE_ID:
        raise RuntimeError(f"no probe at this address: ID register reads 0x{raw['id']:08X}, expected 0x{PROBE_ID:08X}")
    out = {"version": raw["version"] & 0xFF, "bin_cycles": 1 << ((raw["version"] >> 8) & 0xFF), "bins": (raw["version"] >> 16) & 0xFF,
           "retired": raw["retired"], "in_system": raw["in_system"] & 0xFFFF, "expired": bool(raw["in_system"] >> 16 & 1),
           "overflow": bool(raw["in_system"] >> 17 & 1), "max_in_system": raw["max_in_system"],
           "expired_events": raw["expired_events"], "last_age": raw["last_age"], "max_age": raw["max_age"],
           "payload_written": raw["payload_written"], "payload_read": raw["payload_read"], "passed_over": raw["passed_over"]}
    for q in QUEUES:
        out[f"occ_{q}"] = raw[f"occ_{q}"] & 0xFFFF
        out[f"max_occ_{q}"] = raw[f"occ_{q}"] >> 16
    out["histogram"] = [int(rd(PROBE_HIST + 4 * k)) & 0xFFFFFFFF for k in range(PROBE_BINS)]
    return out


def clear_probe(wr) -> None:
    """Clear the probe's statistics. ``wr(offset, word)`` writes a register."""
    wr(PROBE["id"], 0)
