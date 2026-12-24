#!/usr/bin/env python3
"""The accelerator as RTL, simulated cycle by cycle with Verilator, with the PS driver of accord/driver.py at the pins:
complete, images in and logits out (hw/rtl/accord_system.v), and the relation path alone, with the PS in the place of the
base engine (hw/rtl/accord_path.v). Both IPs are the Verilog the open HLS flow generates.

    python3 hw/path/run.py                       every scenario (a few minutes)
    python3 hw/path/run.py --only images         one of them
    python3 hw/path/run.py --check               ... and compare with ledger/rtl_path.json
    python3 hw/path/run.py --write               ... and rewrite the ledger and the data of the figures
    python3 hw/path/run.py --only smoke --waves outputs/path.fst     record the signals (GTKWave, Surfer)
    python3 hw/path/run.py --contract stress --gen build/bambu/stress/verilog     another contract
    python3 hw/path/run.py --contract load --gen build/bambu/load/verilog     the paper's sizes and load
    python3 hw/path/run.py --contract my.json --gen build/bambu/my/verilog --only smoke traffic      a contract of your own

  the complete accelerator, with the network of models/digits
    images     handwritten digits, one at a time: every visible word, flag and counter is the one of the integer
               reference; when the base logits are ready, what the relation path adds, and what each part of it takes
    stream     the same digits back to back: the interval at which frames leave, and the same results
    pauses     back to back while the image channel and the receiver pause at random: the same results
    catch_up   the producer IP starts after eight images have gone by. The base engine has not waited for it: lattices the
               tap had no room for were passed over, whole, and base logits left at the deadline. Then it is in step at once

  the relation path alone, with random frames for the contract hw/gen was generated for, which asks for much
    smoke      the PS driver serves 24 frames; every visible word, flag and counter is the one of the integer
               reference; the cycles of every stage are recorded
    traffic    the DMA channels pause at random and the PS takes output words at random: the same results
    pipeline   frames back to back: the interval at which frames leave when the next one is always waiting
    overload   a burst that is too long: late frames retire their base logits, frames in time are untouched (with a small contract no
               frame is late: the five the gate can hold are served in less than the deadline)
    fault      the external fault monitor raises its line while a frame is served; a bit of a granted payload row
               flips; a bit of a row that nobody was granted flips
    deadline   the deadline is moved over every phase of the checker IP's service: when a late frame leaves
    hostile    a producer that lies: records, evidence and payload rows are altered, cut, repeated, reordered,
               withheld or taken from other frames, and the RTL of the gate answers as the reference does
  for the contract "load", which has the sizes of the paper's CIFAR-100 design (its Verilog: hls/bambu/build.py --contract load)
    full_size  the complete accelerator with 100 classes: random images through a base engine with random tables, chosen so that they
               ask for as many destinations, and close them as early, as those of the paper do on average; one at a time and
               back to back
    load       the relation path alone under the same load, from random frames, once at the paper's frame interval and once
               back to back. The lattice comes ahead of the logits, token by token, at the times at which the base engine delivers it

Cycle counts are cycles of this RTL. They are no measurement on a device, and the clock rate they are quoted with
(200 MHz, the paper's) is the target the HLS tool scheduled for, not a timing report.

Needs: verilator 5 and g++ (apt install verilator g++ make). The Verilog of the IPs is in hw/gen; making it anew
needs the HLS tool (hls/bambu/build.py).
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
import time
from collections import deque
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from accord import policy, shell, stream as st  # noqa: E402
from accord.contract import Contract  # noqa: E402
from accord.demo import CONTRACTS, Digits  # noqa: E402
from accord.pl import CheckerIP, PayloadBuffer, PL, ProducerIP  # noqa: E402
from accord.rtl import GEN, GateRtl, RtlBoard, SystemBoard, contract_of, missing  # noqa: E402
from accord.virtual import VirtualBoard, synthetic_frames  # noqa: E402
from accord.witness import make_witness  # noqa: E402

LEDGER = ROOT / "ledger" / "rtl_path.json"
DATA = ROOT / "docs" / "figures" / "data"
PAPER = ROOT / "ledger" / "paper_reported.json"
MHZ = 200


def kind(r: dict) -> str:
    return "exit" if r["exit"] else "commit" if r["commit"] else "base logits"


def same(a: dict, b: dict) -> bool:
    return (a["frame"], a["epoch"], a["flags"], list(a["z"])) == (b["frame"], b["epoch"], b["flags"], list(b["z"]))


def produced(c, frame: int, epoch: int, zB, H, payload, **kw) -> tuple:
    """What the producer IP makes of a frame: (the IP, evidence packet, records); the payload rows go into ``payload``."""
    ip = ProducerIP(c, **kw)
    return (ip, *ip.frame(st.tap(st.pack_frame(c.a, frame, epoch, zB, H), 0), payload))


def reference(c, zB, H, **start) -> tuple[list, dict]:
    """The driver on the virtual board: the integer reference without a clock."""
    drv = VirtualBoard(c).driver()
    drv.start(**start)
    return drv.infer(zB, H), drv.counters()


class Setup:
    """What the scenarios share: the contract, the generated Verilog and where it comes from."""

    def __init__(self, contract: str, gen: Path, waves: Path | None):
        self.c = CONTRACTS[contract]() if contract in CONTRACTS else Contract.from_json(Path(contract).read_text(encoding="utf-8"))
        self.contract, self.gen, self.waves = contract, gen, waves
        self.size = st.sizes(self.c.a, self.c.ncls)

    def board(self, **kw) -> RtlBoard:
        return RtlBoard(self.c, gen=self.gen, waves=self.waves, **kw)

    def gate(self, **kw) -> GateRtl:
        return GateRtl(self.c, gen=self.gen, waves=self.waves, **kw)

    def system(self, **kw) -> tuple[Digits, SystemBoard]:
        """The demonstration network and the complete accelerator with its tables and its IPs."""
        net = Digits()
        return net, SystemBoard(net.contract, net.tables, gen=net.rtl, waves=self.waves, **kw)


# ------------------------------------------------------------------------------------------------ the driver
def spread(v) -> dict:
    return {"min": int(min(v)), "median": float(np.median(v)), "max": int(max(v))}


def summary(v) -> dict:
    return {**spread(v), "mean": round(float(np.mean(v)), 1), "n": len(v)}


def stage_cycles(events: list, results: list, engine: bool = False, ahead: bool = False) -> dict:
    """Cycles per stage over the frames that did relation work, from the timeline of a run. The stages follow one another
    without a gap, so their means add up. ``trunk`` ends with the last word of the evidence; it begins with the frame packet, or, where
    the lattice comes ahead of the base logits (from the base engine, or from a PS that keeps its times: ``ahead``), counts from the
    logits, since it works while the engine still computes. ``certification`` ends with the end record, and the checker IP is
    through with its last word of output. ``per record`` is the time from one witness record to the next."""
    by = {}
    for what, f, a, b in events:
        by.setdefault((what, f), []).append((a, b))
    names = (["base engine"] if engine else []) + ["trunk", "certification", "after the end record"]
    out = {k: [] for k in (*names, "per record")}
    for f, r in enumerate(results):
        if r["exit"]:
            continue
        begin = ([by[("image", f)][0][0] - 1, by[("base packet", f)][0][1]] if engine else
                 [by[("base packet", f)][0][0] - 1] if ahead else [by[("lattice", f)][0][0] - 1])
        marks = begin + [by[("trunk", f)][0][1], by[("certification", f)][0][1] if ("certification", f) in by else by[("trunk", f)][0][1],
                         by[("output packet", f)][0][1]]
        for k, a, b in zip(names, marks, marks[1:]):
            out[k].append(b - a)
        rec = by[("record", f)]
        out["per record"] += [b[1] - a[1] for a, b in zip([(0, marks[-3])] + rec, rec[:-1])]
    return {k: summary(v) for k, v in out.items() if v}


def smoke(s: Setup) -> dict:
    c, n, more = s.c, 24, 8
    board = s.board()
    drv = board.driver()
    drv.start()
    zB, H = (np.concatenate(x) for x in zip(synthetic_frames(c, n, seed=7), synthetic_frames(c, more, seed=8)))
    drv.burst_max = 1                                                           # one frame at a time: its own cycles
    got = drv.infer(zB[:n], H[:n])
    probe, frames, events = drv.probe(), board.frame_cycles(), board.timeline(got)
    ages, cycles, work = [f["in_system"] for f in frames], board.cycle, drv.counters()
    assert probe["retired"] == n and probe["last_age"] == ages[-1] and probe["max_age"] == max(ages) and probe["expired_events"] == 0
    limit = drv.pace()                                                          # then bursts, sized from the slowest frame
    got += drv.infer(zB[n:], H[n:])
    want, counters = reference(c, zB, H)
    assert all(map(same, got, want)), "a visible result differs from the reference"
    assert drv.counters() == counters, "the counters differ from the reference"
    assert drv.probe()["expired_events"] == 0 and board.clashes() == 0, "an IP used two ports of a memory in one cycle"
    got = got[:n]
    alone = [f for f, r in enumerate(got) if not r["exit"]]
    res = {"frames": n, "cycles": cycles, "outcomes": {k: [kind(r) for r in got].count(k) for k in ("commit", "base logits", "exit")},
           "equals_reference": True, "burst_max": limit, "then_in_bursts": more, "ages": ages, "relation_frames": spread([ages[f] for f in alone]),
           "exit_frames": sorted({ages[f] for f in range(n) if got[f]["exit"]}), "stages": stage_cycles(events, got),
           "requested_destinations": work["producer"]["req_r1"] + work["producer"]["req_r2"],
           "granted_destinations": work["checker"]["grants"], "rows_replayed": work["checker"]["rows"],
           "candidate_transactions": work["producer"]["W"], "query_planes": work["producer"]["WQ"], "probe": probe}
    res["table"] = [(f, kind(r), ages[f], ages[f] / MHZ, True) for f, r in enumerate(got)]
    first = alone[0]
    zero = frames[first]["entered"]
    res["events"] = [(what, a - zero, b - zero) for what, f, a, b in events if f == first]
    res["records"] = record_costs(c, zB, H, events, got)
    return res


def record_costs(c, zB, H, events: list, results: list) -> list:
    """Per requested destination what the producer IP did for it and how long it took: (requested degree, steps, new
    candidate planes, new query planes, cycles from the record before it to its own)."""
    out = []
    records = {}
    for what, f, a, b in events:
        if what in ("record", "trunk"):
            records.setdefault(f, []).append(b)
    for f, r in enumerate(results):
        if r["exit"]:
            continue
        ends = sorted(records[f])
        prod, _, recs = produced(c, 0, 0, zB[f], H[f], PayloadBuffer(c))
        for k, rec in enumerate(recs[:-1]):
            w = st.unpack_witness(c.a, rec)
            wq = bin(w.qmask).count("1")
            out.append((w.r_req, wq, prod.work[k] - wq, ends[k + 1] - ends[k]))
    return out


def traffic(s: Setup) -> dict:
    c, n = s.c, 10
    board = s.board(seed=5)
    drv = board.driver(burst_max=1)
    drv.start()
    for channel, share in ((0, 0.3), (1, 0.3), (2, 0.5)):                       # base DMA, frame DMA, the receiver
        board.idle(channel, share)
    zB, H = synthetic_frames(c, n, seed=21)
    got = drv.infer(zB, H)
    want, counters = reference(c, zB, H)
    assert all(map(same, got, want)) and drv.counters() == counters
    return {"frames": n, "cycles": board.cycle, "equals_reference": True, "pauses": {"base": 0.3, "frame": 0.3, "receiver": 0.5},
            "outcomes": {k: [kind(r) for r in got].count(k) for k in ("commit", "base logits", "exit")}}


def back_to_back(s: Setup, zB, H) -> tuple[list, list, RtlBoard]:
    """Frame packets that all wait at the producer's port, while the base packet of a frame comes when the frame before
    it has left, so that no deadline ends the experiment. The interval at which frames leave is then the time the
    path needs per frame. Returns the results, the intervals and the board."""
    c, n = s.c, len(zB)
    board = s.board()
    drv = board.driver()
    drv.start()
    ids = range(n)
    out = np.zeros(n * s.size["out"], dtype=np.uint32)
    drv.checker.write("burst", n)
    board.receive(out)
    board.send(1, np.concatenate([np.array(st.pack_frame(c.a, i, 0, zB[i], H[i]), dtype=np.uint32) for i in ids]))
    for i in ids:
        while board.read(0x008) < i:                                            # the count of retired frames in the probe
            board.run(20)
        board.send(0, np.array(st.pack_base(c.a, i, 0, zB[i]), dtype=np.uint32))
    board.wait(2)
    want, _ = reference(c, zB, H)
    got = [st.unpack_out(c.a, out[i * s.size["out"]:(i + 1) * s.size["out"]].tolist()) for i in ids]
    assert all(map(same, got, want)), "a visible result differs from the reference"
    return got, [int(g) for g in np.diff([f["left"] for f in board.frame_cycles()])], board


def pipeline(s: Setup) -> dict:
    c, n = s.c, 10
    zB, H = synthetic_frames(c, n, seed=11, exits=False)
    _, gaps, board = back_to_back(s, zB, H)
    d = [int((policy.requests(c, z) > 0).sum()) for z in zB]
    return {"frames": n, "cycles": board.cycle, "equals_reference": True, "interval": spread(gaps),
            "destinations_per_frame": float(np.mean(d)), "intervals": gaps, "destinations": d}


def paper_load() -> dict:
    """The paper's averages over the admitted frames of its optimised design point (Fig. 3), and its frame interval."""
    p = json.loads(PAPER.read_text(encoding="utf-8"))
    r = p["fig3_rates"]
    per = r["derived_counts_per_10k_frames_opt"]
    return {"interval": p["config"]["ii_cycles"]["optimized"], "requested_per_frame": round(per["requested_destinations"] / per["admitted_frames"], 2),
            "closed_at": dict(zip(("q6", "q7", "q8-q9", "q10"), r["stop_depth_pct_of_requested"]["optimized"])),
            "degree_2_share": round(100 * r["requested_R2_pct_of_post_exit_dest"]["optimized"] /
                                    (r["requested_R1_pct_of_post_exit_dest"]["optimized"] + r["requested_R2_pct_of_post_exit_dest"]["optimized"]), 1)}


def like_the_paper(c, zB, H, n: int) -> list[int]:
    """n of these frames, taken one after another so that the running averages (destinations asked for at degree 1 and 2,
    and those that close at q6, q7, q8 or q9, q10) stay as close to the paper's as they can."""
    seen = []
    for z, h in zip(zB, H):
        prod, _, _ = produced(c, 0, 0, z, h, PayloadBuffer(c))
        stop = prod.counters[st.PC["stop0"]:st.PC["stop0"] + c.a.DB + 1]
        seen.append([prod.counters[st.PC["req_r1"]], prod.counters[st.PC["req_r2"]], stop[0], stop[1], stop[2] + stop[3], stop[4]])
    seen, want = np.array(seen, dtype=float), paper_load()
    d, two = want["requested_per_frame"], want["degree_2_share"] / 100
    goal = np.array([d * (1 - two), d * two] + [d * x / 100 for x in want["closed_at"].values()])
    taken, total = [], np.zeros(6)
    for k in range(1, n + 1):
        miss = (((total + seen - goal * k) ** 2) / goal).sum(axis=1)
        miss[taken] = np.inf
        taken.append(int(np.argmin(miss)))
        total += seen[taken[-1]]
    return taken


def load_frames(c, n: int, seed: int = 3, pool: int = 400) -> tuple:
    zB, H = synthetic_frames(c, pool, seed=seed, exits=False)
    taken = like_the_paper(c, zB, H, n)
    return zB[taken], H[taken]


def shares(cnt: dict, n: int) -> dict:
    """The load n frames were, in the terms of the paper: from the counters of the producer IP."""
    asked, stop = cnt["req_r1"] + cnt["req_r2"], cnt["stop_depth"]
    closed = {"q6": stop[0], "q7": stop[1], "q8-q9": stop[2] + stop[3], "q10": stop[4]}
    return {"requested_per_frame": round(asked / n, 2), "degree_2_share": round(100 * cnt["req_r2"] / asked, 1),
            "closed_at": {k: round(100 * v / asked, 1) for k, v in closed.items()}}


# When the base engine delivers the tokens of the lattice: cycles from the first word of each token to the last base logit
# (hw/rtl/accord_system.v; scenario ``images`` checks these numbers against the RTL).
LATTICE_AHEAD = (13753, 13214, 12674, 12242, 8462, 7922, 7382, 6950, 3683, 3143, 2603, 2171, 1739, 1307, 875, 443)
HEADER_AHEAD = 4            # the header of the frame packet comes this many cycles before the first token
TOKEN_CYCLES = 409


def as_the_engine(board, c, i: int, ready: int, zB, H) -> None:
    """Sends a frame as the base engine would: the last logit at cycle ``ready``, the lattice token by token before it."""
    words = np.array(st.pack_frame(c.a, i, 0, zB, H), dtype=np.uint32)
    per, n = c.a.D // 4, c.a.N
    board.send(1, words[:1], at=ready - LATTICE_AHEAD[0] - HEADER_AHEAD)
    for t in range(n):
        for k in range(0, per, 4):                                              # four words at a time, over the time a token takes
            board.send(1, words[1 + t * per + k:1 + t * per + k + 4], at=ready - LATTICE_AHEAD[t] + k * TOKEN_CYCLES // per)
    board.send(1, words[1 + n * per:], at=ready - c.ncls + 1)
    board.send(0, np.array(st.pack_base(c.a, i, 0, zB), dtype=np.uint32), at=ready - c.ncls)


def load(s: Setup) -> dict:
    """The frames of ``load_frames``: at the paper's frame interval, with the lattice ahead of the logits, and back to back."""
    c, n, want = s.c, 40, paper_load()
    zB, H = load_frames(c, n)
    board = s.board()
    drv = board.driver()
    drv.start()
    out = np.zeros(n * s.size["out"], dtype=np.uint32)
    drv.checker.write("burst", n)
    board.receive(out)
    start = board.cycle + LATTICE_AHEAD[0]
    ready = [start + i * want["interval"] for i in range(n)]                    # one frame every 31,000 cycles
    for i in range(n):
        as_the_engine(board, c, i, ready[i], zB[i], H[i])
    board.wait(2)
    ref, _ = reference(c, zB, H)
    got = [st.unpack_out(c.a, out[i * s.size["out"]:(i + 1) * s.size["out"]].tolist()) for i in range(n)]
    assert all(map(same, got, ref)), "a visible result differs from the reference"
    assert all(r["commit"] for r in got), "a frame did not commit"
    frames, probe, cnt = board.frame_cycles(), drv.probe(), drv.counters()["producer"]
    ages = [f["in_system"] for f in frames]
    _, gaps, again = back_to_back(s, zB, H)
    return {"frames": n, "cycles": board.cycle + again.cycle, "equals_reference": True, "commits": n, **shares(cnt, n),
            "at_the_papers_interval": {"interval": want["interval"], "in_system": spread(ages), "late": sum(not r["deadline_ok"] for r in got),
                                       "max_frames_in_system": probe["max_in_system"]},
            "back_to_back": {"interval": spread(gaps), "mean": round(float(np.mean(gaps)), 1)},
            "stages": stage_cycles(board.timeline(got), got, ahead=True), "paper": want}


def overload(s: Setup) -> dict:
    c, n = s.c, 12
    board = s.board()
    drv = board.driver()                                                        # one burst of all frames: too long
    drv.start()
    zB, H = synthetic_frames(c, n, seed=33, exits=False)
    got = drv.infer(zB, H)
    want, _ = reference(c, zB, H)
    late = [f for f, r in enumerate(got) if not r["deadline_ok"]]
    assert late or s.contract != "test", "the burst was meant to be too long"
    for f, (g, w) in enumerate(zip(got, want)):
        assert (list(g["z"]) == list(zB[f]) and not g["commit"]) if f in late else same(g, w), f
    ages = [f["in_system"] for f in board.frame_cycles()]
    assert max(ages) <= board.params["T_MAX"], "a frame left the gate after T_max"
    cnt = drv.counters()
    assert cnt["checker"]["frames"] == cnt["producer"]["frames"] == n
    more = drv.infer(zB[:1], H[:1])                                             # and afterwards the path is as before
    assert list(more[0]["z"]) == list(want[0]["z"]) and more[0]["commit"] == want[0]["commit"]
    return {"frames": n, "cycles": board.cycle, "late_frames": late, "skipped_by_producer": cnt["producer"]["skipped"], "ages": ages,
            "largest_age": max(ages), "t_max": board.params["T_MAX"], "next_frame_commits": True}


def fault(s: Setup) -> dict:
    c = s.c
    zB, H = synthetic_frames(c, 40, seed=7, exits=False)
    f = next(k for k in range(40) if reference(c, zB[k:k + 1], H[k:k + 1])[0][0]["commit"])
    zB, H = np.repeat(zB[f:f + 1], 5, 0), np.repeat(H[f:f + 1], 5, 0)           # the same frame five times
    pl = PL(c)
    pl.frame(st.pack_base(c.a, 0, 0, zB[0]), st.pack_frame(c.a, 0, 0, zB[0], H[0]))
    granted = sorted({j for _, j in pl.payload.reads})
    free = next(j for j in range(c.a.N) if j not in granted)
    board = s.board()
    drv = board.driver()
    drv.start()
    good = drv.infer(zB[:1], H[:1])[0]

    def serve(k: int, hook) -> dict:
        """Frame k, with something that happens when its payload rows are in the buffer and nothing is granted yet."""
        fid, epoch = drv.frame_id()
        out = np.zeros(s.size["out"], dtype=np.uint32)
        drv.sent += 1
        board.receive(out)
        board.send(0, np.array(st.pack_base(c.a, fid, epoch, zB[k]), dtype=np.uint32))
        board.send(1, np.array(st.pack_frame(c.a, fid, epoch, zB[k], H[k]), dtype=np.uint32))
        written = len(board.log()["write"]) + 2                                 # the first and the last word of a slot
        while len(board.log()["write"]) < written:
            board.run(20)
        hook(fid)
        board.wait(2)
        return st.unpack_out(c.a, out.tolist())

    def pulse(_):
        board.fault(True)
        board.run(500)
        board.fault(False)
    drv.checker.write("burst", 1)
    hit = serve(1, pulse)                                                       # over long before the Commit
    row = serve(2, lambda fid: board.script([(4, st.payload_at(c.a, fid, granted[0]), 1 << 5)]))
    spare = serve(3, lambda fid: board.script([(4, st.payload_at(c.a, fid, free), 1 << 5)]))
    after = drv.infer(zB[4:], H[4:])[0]
    assert good["commit"] and not hit["commit"] and not hit["checker_ok"] and hit["replay_ok"] and list(hit["z"]) == list(zB[1])
    assert not row["commit"] and not row["replay_ok"] and row["checker_ok"] and list(row["z"]) == list(zB[2])
    assert spare["commit"] and list(spare["z"]) == list(good["z"]) and after["commit"] and list(after["z"]) == list(good["z"])
    return {"frames": 5, "cycles": board.cycle, "fault line raised": kind(hit), "bit of a granted row": kind(row),
            "bit of a row not granted": kind(spare), "next frame": kind(after)}


# ------------------------------------------------------------------------------------------------ the gate alone
class Played:
    """A producer the bench plays against the RTL of the gate, and the reference on the same packets."""

    def __init__(self, s: Setup, **kw):
        self.s, self.c, self.a, self.gate = s, s.c, s.c.a, s.gate(**kw)
        self.ref, self.memory = CheckerIP(s.c), PayloadBuffer(s.c)
        self.evidence, self.witness = deque(), deque()

    def honest(self, frame: int, epoch: int, zB, H, slack: int = -1):
        """What the producer IP sends for a frame: evidence packet, records, and the payload words of its slot."""
        mem = PayloadBuffer(self.c)
        _, evidence, records = produced(self.c, frame, epoch, zB, H, mem, slack=slack)
        at = st.payload_at(self.a, frame, 0)
        return evidence, records, {at + i: w for i, w in enumerate(mem.slot(frame))} if evidence else {}

    def serve(self, frame: int, epoch: int, zB, evidence: list, records: list, rows: dict, wait: int = 0, gap: int = 0) -> tuple[dict, dict]:
        """One frame through the RTL and the reference; lists of packets in the order in which they are sent.
        Returns both output packets."""
        g, base = self.gate, st.pack_base(self.a, frame, epoch, zB)
        out = np.zeros(self.s.size["out"], dtype=np.uint32)
        g.receive(out)
        g.send(0, np.array(base, dtype=np.uint32))
        ops = [(g.WAIT, wait, 0)] + g.rows(rows)
        for p in evidence:
            ops += g.packet(g.EVIDENCE, p)
        for p in records:
            ops += ([(g.WAIT, gap, 0)] if gap else []) + g.packet(g.WITNESS, p)
        g.script(ops)
        g.wait(2)
        for a, w in rows.items():
            self.memory.words[a] = int(w)
        self.evidence.extend(evidence)
        self.witness.extend(records)
        want = self.ref.frame(base, self.evidence, self.witness, self.memory)
        return st.unpack_out(self.a, out.tolist()), st.unpack_out(self.a, want)


def deadline(s: Setup, step: int = 11) -> dict:
    """The time from ``expired`` to the last word of the output packet, for deadlines in every phase of the service:
    the same frame again and again, its evidence and records a few cycles later each time. The frame is one with
    two rescues and many replayed rows."""
    c = s.c
    t_max = 16000                                                                # shorter waits; the logic is the same
    p = Played(s, params={"T_MAX": t_max, "T_GUARD": 0})
    zB, H = synthetic_frames(c, 60, seed=5, exits=False)

    def weight(k):
        chk, mem = CheckerIP(c), PayloadBuffer(c)
        _, ev, rec = produced(c, 0, 0, zB[k], H[k], mem, slack=8)
        r = st.unpack_out(c.a, chk.frame(st.pack_base(c.a, 0, 0, zB[k]), deque([ev]), deque(rec), mem))
        return (r["commit"], chk.counters[st.CC["rescues"]], len(rec), chk.counters[st.CC["rows"]])
    f = max(range(60), key=weight)
    g, base_words, out_words = p.gate, s.size["base"], s.size["out"]

    def one(k: int, wait: int) -> dict:
        ev, rec, rows = p.honest(k % 4096, 0, zB[f], H[f], slack=8)
        out = np.zeros(out_words, dtype=np.uint32)
        g.receive(out)
        g.send(0, np.array(st.pack_base(c.a, k % 4096, 0, zB[f]), dtype=np.uint32))
        g.script([(g.WAIT, wait, 0)] + g.rows(rows) + g.packet(g.EVIDENCE, ev) + [op for r in rec for op in g.packet(g.WITNESS, r)])
        g.wait(2)
        g.wait(3)
        g.run(64)
        return st.unpack_out(c.a, out.tolist())
    alone = one(0, 0)
    log = g.log()
    service = int(log["out"][-1, 0] - log["base"][0, 0] - 1)
    waits = list(range(t_max - service - 60, t_max - 60, step))
    got = [one(k, w) for k, w in enumerate(waits, 1)]
    log = g.log()
    entered = log["base"][log["base"][:, 1] % base_words == 0][1:, 0]
    left = log["out"][log["out"][:, 1] % out_words == out_words - 1][1:, 0]
    after = (left - entered - 1 - t_max).astype(int).tolist()
    late = [not r["deadline_ok"] for r in got]
    for r, x in zip(got, late):
        assert r["commit"] == (not x) and (r["commit"] or list(r["z"]) == list(zB[f]))
        assert not r["commit"] or list(r["z"]) == list(alone["z"])
    # the deadline as a phase of the service: 0 at the first word the producer sends, service at the last output word
    phase = [t_max - w for w in waits]
    worst = max(a for a, x in zip(after, late) if x)
    committed = max((a for a, x in zip(after, late) if not x), default=None)
    bound = shell.guard(c)
    assert worst < bound and (committed is None or committed < bound)
    return {"deadlines_tried": len(waits), "step": step, "service_cycles": service, "late": sum(late), "in_time": late.count(False),
            "longest_reaction": worst, "latest_commit_after_expired": committed, "guard": bound,
            "curve": [(p_, a, int(x)) for p_, a, x in zip(phase, after, late)]}


def hostile(s: Setup, frames: int = 400) -> dict:
    c, a = s.c, s.c.a
    rng = random.Random(9)
    p = Played(s)
    zB, H = synthetic_frames(c, 48, seed=77, exits=False)
    names, tally, outcome = {}, {}, {"commit": 0, "base logits": 0}
    changed = 0

    def reseal(w, **kw):
        f = dict(r_claim=w.r_claim, members=tuple(w.members), qmask=w.qmask, cmask=w.cmask, tie_claim=w.tie_claim, rescue=w.rescue)
        d = dict(frame=w.frame, epoch=w.epoch, dest=w.dest, r_req=w.r_req)
        for k, v in kw.items():
            (d if k in d else f)[k] = v
        return st.pack_witness(a, make_witness(d["frame"], d["epoch"], d["dest"], d["r_req"], **f))

    def attack(name, fid, epoch, k, ev, rec, rows):
        """Returns (evidence packets, records, rows) after the attack; k picks frame and place."""
        evs, recs, rows = [list(ev)], [list(r) for r in rec], dict(rows)
        i = rng.randrange(len(recs) - 1)                                        # a record, not the end record
        w = st.unpack_witness(a, recs[i])
        if name == "a bit of a record":
            recs[i][rng.randrange(1, len(recs[i]))] ^= 1 << rng.randrange(32)
        elif name == "another neighbour, digest made to fit":
            other = [j for j in range(a.NCAND) if j not in w.members]
            recs[i] = reseal(w, members=(rng.choice(other),) + tuple(w.members[1:]))
        elif name == "planes claimed that were not shown":
            recs[i] = reseal(w, qmask=0, cmask=tuple(0 for _ in w.cmask))
        elif name == "tie flag turned":
            recs[i] = reseal(w, tie_claim=not w.tie_claim)
        elif name == "rescue without need":
            recs[i] = reseal(w, r_claim=1, members=tuple(w.members[:1]), rescue=True)
        elif name == "record of another destination":
            recs[i] = reseal(w, dest=(w.dest + 1 + rng.randrange(a.N - 1)) % a.N)
        elif name == "record twice":
            recs.insert(i + 1, list(recs[i]))
        elif name == "record of another frame":
            recs.insert(i, reseal(w, frame=(fid + 1 + rng.randrange(3)) % 4096))
        elif name == "record of another epoch":
            recs[i] = reseal(w, epoch=(epoch + 1) & 0xFFFF)
        elif name == "record withheld":
            recs.pop(i)
        elif name == "record cut short":
            recs[i] = recs[i][:rng.randrange(1, len(recs[i]))]
        elif name == "record with a word too many":
            recs[i] = recs[i] + [rng.getrandbits(32)]
        elif name == "records in another order":
            body = recs[:-1]
            rng.shuffle(body)
            recs = body + recs[-1:]
        elif name == "end record first":
            recs = recs[-1:] + recs[:-1]
        elif name == "a flood of records":
            recs = [list(recs[i]) for _ in range(s.size["max_records"] + 8)] + recs
        elif name == "evidence of another frame first":
            other = list(ev)
            other[0] = st.head_word(a, (fid + 2) % 4096, epoch, 0) if hasattr(st, "head_word") else other[0] ^ 2
            evs.insert(0, other)
        elif name == "evidence cut short":
            evs.insert(0, list(ev)[:rng.randrange(1, len(ev))])
        elif name == "evidence outside its format":
            bad = list(ev)
            bad[1 + rng.randrange(len(ev) - 1)] = 0x7FFF7FFF
            evs.insert(0, bad)
        elif name == "a bit of a payload row":
            at = rng.choice(list(rows))
            rows[at] ^= 1 << rng.randrange(32)
        elif name == "payload rows of the frame before":
            j = rng.randrange(a.N)
            for n in range(s.size["payload_row"]):
                rows.pop(st.payload_at(a, fid, j) + n)
        elif name == "two payload rows exchanged":
            x, y = rng.sample(range(a.N), 2)
            for n in range(s.size["payload_row"]):
                u, v = st.payload_at(a, fid, x) + n, st.payload_at(a, fid, y) + n
                rows[u], rows[v] = rows[v], rows[u]
        return evs, recs, rows
    kinds = ["honest", "a bit of a record", "another neighbour, digest made to fit", "planes claimed that were not shown", "tie flag turned",
             "rescue without need", "record of another destination", "record twice", "record of another frame", "record of another epoch",
             "record withheld", "record cut short", "record with a word too many", "records in another order", "end record first",
             "a flood of records", "evidence of another frame first", "evidence cut short", "evidence outside its format",
             "a bit of a payload row", "payload rows of the frame before", "two payload rows exchanged"]
    truth = {}
    for n in range(frames):
        fid, epoch, k = n % 4096, 3, n % len(zB)
        name = kinds[n % len(kinds)]
        ev, rec, rows = p.honest(fid, epoch, zB[k], H[k])
        if len(rec) < 3:                                                        # too few requests to attack
            name = "honest"
        evs, recs, rows = (([ev], rec, rows) if name == "honest" else attack(name, fid, epoch, k, ev, rec, rows))
        got, want = p.serve(fid, epoch, zB[k], evs, recs, rows, gap=rng.choice((0, 0, 40)))
        assert same(got, want), f"frame {n}, {name}: the RTL and the reference disagree"
        if k not in truth:                                                      # what an honest producer would have led to
            clean = CheckerIP(c)
            mem = PayloadBuffer(c)
            _, e, r = produced(c, 0, 0, zB[k], H[k], mem)
            truth[k] = st.unpack_out(a, clean.frame(st.pack_base(a, 0, 0, zB[k]), deque([e]), deque(r), mem))
        # whatever was sent: the base logits, or the correction of exactly the relations the evidence supports
        t = tally.setdefault(name, {"frames": 0, "commit": 0, "base logits": 0})
        t["frames"] += 1
        t[kind(got)] += 1
        outcome[kind(got)] += 1
        changed += int(list(got["z"]) != list(truth[k]["z"]))
    counters = p.gate.checker.read_array("counters", st.CC_COUNT)
    for _ in range(100):                                                        # the IP writes them after the last packet
        if counters[0] == frames:
            break
        counters = p.gate.checker.read_array("counters", st.CC_COUNT)
    assert counters == p.ref.counters, ("the counters of the RTL and of the reference disagree: " + ", ".join(
        f"{k} {counters[n]} / {p.ref.counters[n]}" for k, n in st.CC.items() if counters[n] != p.ref.counters[n]))
    reasons = dict(zip(st.REASONS, counters[st.CC["reason0"]:]))
    return {"frames": frames, "cycles": p.gate.cycle, "equals_reference": True, "outcomes": outcome, "attacks": tally,
            "verdicts": reasons, "dropped_packets": counters[st.CC["dropped"]], "failed_replays": counters[st.CC["fail_replay"]]}


# ------------------------------------------------------------------------------------------------ the complete accelerator
def images(s: Setup) -> dict:
    """Digits of the test set, one at a time: eight that ask for relations, the least certain first, and four that exit."""
    net, board = s.system()
    pick = net.asking(8) + net.easy(4)
    drv = board.driver(burst_max=1)
    drv.start()
    got = drv.classify(net.images[pick])
    ref = net.board().driver()
    ref.start()
    want = ref.classify(net.images[pick])
    assert all(map(same, got, want)), "a visible result differs from the reference"
    assert drv.counters() == ref.counters() and board.clashes() == 0
    events = board.timeline(got)
    at = {(what, f): (a, b) for what, f, a, b in events if what in ("image", "base packet", "lattice", "output packet")}
    ready = sorted({at["base packet", f][1] - at["image", f][0] for f in range(len(pick))})
    lattice = sorted({at["lattice", f][0] - at["image", f][0] for f in range(len(pick))})
    out = [at["output packet", f][1] - at["image", f][0] for f in range(len(pick))]
    work = [f for f, r in enumerate(got) if not r["exit"]]
    leave = [f for f, r in enumerate(got) if r["exit"]]
    assert ready[-1] - lattice[0] - HEADER_AHEAD == LATTICE_AHEAD[0], (ready, lattice)
    cnt = drv.counters()["producer"]
    res = {"frames": len(pick), "cycles": board.cycle, "equals_reference": True,
           "outcomes": {k: [kind(r) for r in got].count(k) for k in ("commit", "base logits", "exit")},
           "base_logits_ready": spread(ready), "first_lattice_word": spread(lattice),
           "exit_frames": spread([out[f] for f in leave]) if leave else None,
           "relation_frames": spread([out[f] for f in work]) if work else None,
           "after_the_base_logits": spread([out[f] - ready[-1] for f in work]) if work else None,
           "requested_destinations": cnt["req_r1"] + cnt["req_r2"], "stop_depth": cnt["stop_depth"],
           "stages": stage_cycles(events, got, engine=True) if work else {}}
    if work:
        first = work[0]
        zero = at["image", first][0]
        res["events"] = [(what, a - zero, b - zero) for what, f, a, b in events if f == first]
    res["table"] = [(f, kind(r), out[f], out[f] / MHZ, True) for f, r in enumerate(got)]
    return res


def stream(s: Setup, seed: int = 1, pauses: bool = False) -> dict:
    net, board = s.system(seed=seed)
    n = 24 if not pauses else 8
    pick = (net.asking(n // 4) + net.easy(n))[:n]                                # a quarter asks for relations; in the paper 26 % do not exit
    pick = [pick[(5 * k) % n] for k in range(n)]                                 # and they come mixed
    drv = board.driver()
    drv.start()
    if pauses:
        board.idle(0, 0.2)
        board.idle(2, 0.5)
    got = drv.classify(net.images[pick])                                         # one burst
    ref = net.board().driver()
    ref.start()
    want = ref.classify(net.images[pick])
    assert all(map(same, got, want)), "a visible result differs from the reference"
    assert board.clashes() == 0
    left = np.array([f["left"] for f in board.frame_cycles()])
    probe = drv.probe()
    res = {"frames": n, "cycles": board.cycle, "equals_reference": True, "outcomes": {k: [kind(r) for r in got].count(k) for k in ("commit", "base logits", "exit")},
           "in_system": spread([f["in_system"] for f in board.frame_cycles()]), "max_frames_in_system": probe["max_in_system"],
           "frames_passed_over": probe["passed_over"]}
    if pauses:
        return {**res, "pauses": {"image": 0.2, "receiver": 0.5}}
    lanes = ("image", "base packet", "certification", "output packet")
    res["events"] = [(what, f, a, b) for what, f, a, b in board.timeline(got) if what in lanes]
    return {**res, "interval": spread(np.diff(left)), "mean_interval": round(float(np.diff(left).mean()), 1)}


def pauses(s: Setup) -> dict:
    return stream(s, seed=5, pauses=True)


def catch_up(s: Setup) -> dict:
    net, board = s.system(seed=9)
    drv = board.driver()
    drv.checker.autostart()                                                     # the gate alone; the producer IP has not been started
    early, later = net.asking(8), net.asking(14)[8:] + net.easy(2)
    got = drv.classify(net.images[early])
    for r, k in zip(got, early):
        assert list(r["z"]) == list(net.logits[k]) and not r["commit"] and not r["deadline_ok"], "without a producer a frame shows its base logits"
    entered = [f["entered"] for f in board.frame_cycles()]
    probe = drv.probe()
    assert probe["passed_over"] > 0, "the tap was meant to run full"
    drv.start()
    got = drv.classify(net.images[later])
    ref = net.board().driver()
    ref.start()
    ref.next_id = len(early)
    assert all(map(same, got, ref.classify(net.images[later]))), "after the start a visible result differs from the reference"
    seen = len(early) - probe["passed_over"] + len(later)                       # with the lattices that were waiting when it was started
    for _ in range(1000):
        if drv.producer.read_array("counters", 1)[0] == seen:
            break
    cnt, after = drv.counters()["producer"], drv.probe()
    assert after["passed_over"] == probe["passed_over"] and cnt["frames"] == seen, (cnt, after["passed_over"])
    return {"images_before_the_start": len(early), "cycles": board.cycle, "interval_without_a_producer": spread(np.diff(entered)), "largest_age": probe["max_age"],
            "t_max": net.contract.t_max, "lattices_passed_over": probe["passed_over"], "lattices_kept_and_skipped": cnt["skipped"], "images_after_the_start": len(later),
            "equals_reference_after_the_start": True, "commits_after_the_start": sum(r["commit"] for r in got)}


def full_size(s: Setup) -> dict:
    """The complete accelerator with the sizes of the paper's design: 100 classes. A base engine with random tables, the relation path
    of the contract, and out of 400 random images 24 whose averages are the paper's."""
    from accord import sbe
    from accord.sbe_random import random_images, random_tables
    c, n, alone = s.c, 24, 8
    tables = random_tables(1, classes=c.ncls)
    pool = random_images(400, 9)
    through = [sbe.forward(tables, im) for im in pool]
    pick = like_the_paper(c, [z for _, z in through], [h for h, _ in through], n)
    board = SystemBoard(c, tables, gen=s.gen, waves=s.waves)
    drv = board.driver(burst_max=1)
    drv.start()
    ref = VirtualBoard(c, tables).driver()
    ref.start()
    got = drv.classify(pool[pick[:alone]])
    at = {(what, f): (a, b) for what, f, a, b in board.timeline(got)}
    ready = sorted({at["base packet", f][1] - at["image", f][0] for f in range(alone)})
    out = [at["output packet", f][1] - at["image", f][0] for f in range(alone)]
    assert len(ready) == 1, f"the base engine took {ready} cycles"
    drv.burst_max, before = None, board.cycle
    got += drv.classify(pool[pick])
    want = ref.classify(pool[pick[:alone] + pick])
    assert all(map(same, got, want)), "a visible result differs from the reference"
    assert drv.counters() == ref.counters() and board.clashes() == 0
    assert all(r["commit"] for r in got), "a frame did not commit"
    frames, probe = board.frame_cycles()[alone:], drv.probe()
    gaps = np.diff([f["left"] for f in frames])
    book = VirtualBoard(c, tables).driver()                                     # the load of the burst, without the images before it
    book.start()
    book.classify(pool[pick])
    return {"classes": c.ncls, "images": alone + n, "cycles": board.cycle, "equals_reference": True, "commits": len(got), **shares(book.counters()["producer"], n),
            "one_at_a_time": {"images": alone, "base_logits_ready": ready[0], "in_system": spread(out)},
            "back_to_back": {"images": n, "interval": spread(gaps), "mean_interval": round(float(np.mean(gaps)), 1), "in_system": spread([f["in_system"] for f in frames]),
                             "after_the_base_logits": spread([b - a for a, b in _after(board, got, alone)]), "max_frames_in_system": probe["max_in_system"],
                             "frames_passed_over": probe["passed_over"]}}


def _after(board, got: list, first: int) -> list[tuple[int, int]]:
    """(last word of the base logits, last word of the result) of every frame from ``first`` on."""
    at = {(what, f): b for what, f, _, b in board.timeline(got)}
    return [(at["base packet", f], at["output packet", f]) for f in range(first, len(got))]


SCENARIOS = {"images": images, "stream": stream, "pauses": pauses, "catch_up": catch_up, "smoke": smoke, "traffic": traffic, "pipeline": pipeline,
             "overload": overload, "fault": fault, "deadline": deadline, "hostile": hostile, "load": load, "full_size": full_size}
SYSTEM = ("images", "stream", "pauses", "catch_up")            # with the network of models/digits
OF_THE_PAPER = ("load", "full_size")                           # with the contract "load"
BULK = ("table", "events", "records", "curve")                 # not in the ledger: printed, or data of the figures


def headline(name: str, r: dict) -> str:
    if name == "images":
        after = r["after_the_base_logits"]
        return (f"{r['frames']} digits, every word equal; exits after {r['exit_frames']['median']:,.0f} cycles, relations add "
                f"{after['min']:,} to {after['max']:,}")
    if name == "stream":
        return f"{r['frames']} digits back to back, every word equal: a frame leaves every {r['mean_interval']:,.0f} cycles"
    if name == "pauses":
        return f"{r['frames']} digits with random pauses at the image channel and the receiver: the same results"
    if name == "catch_up":
        return (f"{r['images_before_the_start']} images without a producer leave with their base logits after at most {r['largest_age']:,} cycles, "
                f"{r['lattices_passed_over']} lattices passed over; started, it is in step: {r['images_after_the_start']} images, every word equal")
    if name == "smoke":
        rf = r["relation_frames"]
        return (f"{r['frames'] + r['then_in_bursts']} frames through the PS driver, every word equal; "
                f"{rf['min']:,} to {rf['max']:,} cycles, {r['exit_frames'][0]:,} for an exit")
    if name == "traffic":
        return f"{r['frames']} frames with random pauses on all three streams: the same results"
    if name == "pipeline":
        return f"a frame leaves every {r['interval']['median']:,.0f} cycles (median) with {r['destinations_per_frame']:.1f} requested destinations per frame"
    if name == "overload" and not r["late_frames"]:
        return f"none of {r['frames']} frames late, the last after {r['largest_age']:,} of {r['t_max']:,} cycles: the gate holds five at a time"
    if name == "overload":
        return f"{len(r['late_frames'])} of {r['frames']} frames late, all with their base logits, the last after {r['largest_age']:,} of {r['t_max']:,} cycles"
    if name == "fault":
        return (f"fault line: {r['fault line raised']}; bit of a granted row: {r['bit of a granted row']}; bit of a row not granted: "
                f"{r['bit of a row not granted']}; next frame: {r['next frame']}")
    if name == "load":
        at, to = r["at_the_papers_interval"], r["back_to_back"]
        return (f"{r['requested_per_frame']} requested destinations per frame, {r['closed_at']['q6']:.1f} % closed at q6: at an interval of "
                f"{at['interval']:,} cycles a frame spends {at['in_system']['median']:,.0f} in the system (median; at most {at['in_system']['max']:,}); "
                f"back to back a frame leaves every {to['mean']:,.0f}")
    if name == "full_size":
        one, to = r["one_at_a_time"], r["back_to_back"]
        return (f"{r['images']} images, {r['classes']} classes, every word equal: base logits after {one['base_logits_ready']:,} cycles, the result after "
                f"{one['in_system']['min']:,} to {one['in_system']['max']:,}; back to back one leaves every {to['mean_interval']:,.0f}")
    if name == "deadline":
        return (f"{r['deadlines_tried']:,} deadlines over the whole service: at most {r['longest_reaction']:,} cycles from expired to the last "
                f"output word (guard band {r['guard']:,})")
    return (f"{r['frames']} frames, {len(r['attacks']) - 1} kinds of attack: the RTL and the reference agree on every word; "
            f"{r['outcomes']['base logits']} retired base logits")


def write_data(results: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)

    def table(name: str, head: list, rows) -> None:
        with open(DATA / name, "w", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(head)
            w.writerows(rows)
    if "images" in results:
        table("system_frame_events.csv", ["stage", "first_cycle", "last_cycle"], results["images"]["events"])
    if "stream" in results:
        table("system_stream_events.csv", ["stage", "frame", "first_cycle", "last_cycle"], results["stream"]["events"])
    if "smoke" in results:
        table("path_frame_events.csv", ["stage", "first_cycle", "last_cycle"], results["smoke"]["events"])
        table("path_records.csv", ["requested_degree", "query_planes", "candidate_transactions", "cycles"], results["smoke"]["records"])
    if "deadline" in results:
        table("path_deadline.csv", ["deadline_phase", "cycles_from_expired_to_left", "late"], results["deadline"]["curve"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", default=None, choices=list(SCENARIOS))
    ap.add_argument("--contract", default="test", help="test, stress, load or a contract manifest (.json)")
    ap.add_argument("--gen", type=Path, default=GEN, help="directory with the generated Verilog of the two IPs")
    ap.add_argument("--waves", type=Path, default=None, help="record the signals into this .fst file (one scenario)")
    ap.add_argument("--json", type=Path, default=None, help="write everything observed here, with the event lists")
    ap.add_argument("--check", action="store_true", help="compare with ledger/rtl_path.json")
    ap.add_argument("--write", action="store_true", help="rewrite ledger/rtl_path.json and docs/figures/data/path_*.csv")
    args = ap.parse_args(argv)
    if missing():
        print("missing: " + ", ".join(missing()) + " (apt install verilator g++ make)", file=sys.stderr)
        return 2
    names = args.only or (list(OF_THE_PAPER) if args.contract == "load" else
                          [k for k in SCENARIOS if k not in OF_THE_PAPER and (k not in SYSTEM or args.contract == "test")])
    if args.contract != "load" and set(names) & set(OF_THE_PAPER):
        ap.error("load and full_size need --contract load and its Verilog (hls/bambu/build.py --contract load)")
    if args.contract not in CONTRACTS and (not Path(args.contract).is_file() or args.check or args.write):
        ap.error("--contract is test, stress, load, or the manifest of a contract of your own, which has no record in the ledger")
    if args.waves and len(names) != 1:
        ap.error("--waves records one scenario: name it with --only")
    s = Setup(args.contract, args.gen.resolve(), args.waves)
    t0, results = time.time(), {}
    for name in names:
        t = time.time()
        try:
            r = SCENARIOS[name](s)
        except AssertionError as e:
            print(f"FAIL {name:9} {e}")
            return 1
        results[name] = r
        if "table" in r:
            print("frame  outcome       cycles in the system    at 200 MHz  equal to the reference")
            for f, k, age, us, ok in r["table"]:
                print(f"{f:5}  {k:11} {age:14,} {us:16.1f} us   {'yes' if ok else 'NO'}")
        print(f"PASS {name:9} {headline(name, r)}  [{time.time() - t:.0f} s]")
    nets = [f"{contract_of(Digits().rtl)} (digits)"] * any(k in SYSTEM for k in results) + [f"{contract_of(s.gen)} ({args.contract})"] * any(k not in SYSTEM for k in results)
    print(f"{len(results)} scenarios in {time.time() - t0:.0f} s; Verilog of contract {' and '.join(nets)}")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(results), encoding="utf-8")
    ok = True
    seen = {k: json.loads(json.dumps({x: v for x, v in r.items() if x not in BULK})) for k, r in results.items()}
    key = args.contract
    book = json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.is_file() else {}
    if args.write:
        book["what"] = ("complete_accelerator: hw/rtl/accord_system.v with the network of models/digits; contracts: the relation path alone, "
                        "hw/rtl/accord_path.v; the IPs of hls/bambu, simulated with Verilator")
        book["cycles"] = "cycles of this RTL: no measurement on a device, and no timing report for 200 MHz"
        book.setdefault("contracts", {}).setdefault(key, {}).update({k: v for k, v in seen.items() if k not in SYSTEM})
        book.setdefault("complete_accelerator", {}).update({k: v for k, v in seen.items() if k in SYSTEM})
        LEDGER.write_text(json.dumps(book, indent=1) + "\n", encoding="utf-8")
        if key == "test":
            write_data(results)
        print(f"wrote {LEDGER.relative_to(ROOT)}")
    if args.check:
        want = {**book.get("contracts", {}).get(key, {}), **book.get("complete_accelerator", {})}
        diff = [k for k in seen if seen[k] != want.get(k)]
        ok = not diff
        print(f"{len(seen)} scenarios equal ledger/rtl_path.json" if ok else "differs from ledger/rtl_path.json: " + ", ".join(diff))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
