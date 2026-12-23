"""Smoke and demonstration runs of the relation path on the RTL of the shell (cocotb; hw/sim/run.py starts them).

Each test builds the bench of hw/sim/bench.py around the shell, runs one scenario, checks it, and writes what
it observed to $ACCORD_COSIM_OUT/<scenario>.json. Wherever the outcome does not depend on time, it is compared
with the untimed reference of accord.pl, packet for packet and counter for counter. Cycle counts depend on the
assumed timing of the two IP models (bench.Timing) and are no statement about the hardware.

    smoke           24 frames in three bursts: outputs, counters and memory equal the reference; the probe
                    equals an independent per-cycle observer
    jitter          48 frames in bursts of random length, with random delays in both IPs, random gaps in every
                    stream and a PS that stalls at random: the same results as without a clock
    backpressure    the PS stops taking output packets: the frame window closes, the queues stay within
                    their depths, nothing is lost
    deadline        one slow frame is retired at its deadline with its base logits; its late evidence and
                    witness records are dropped; the next frames commit
    silent_producer the producer takes nothing: every frame retires its base logits at the deadline
    payload_fault   a bit of a granted payload row flips in the memory: ReplayOK fails, base logits retire;
                    a flipped bit in a row that is not granted changes nothing
    forged_witness  a witness record is altered on the wire: the checker refuses it
    guard           a frame whose last look at the timer is as late as it can be: where it retires relative
                    to T_max, with and without the guard band
    driver          the PS driver of accord/driver.py, unmodified, on the simulated board
    overload        frames arrive faster than the models serve them: late frames retire their base logits, and
                    the producer skips the frames that have left the gate before it came to them
    overload_no_skip  the same with a producer without that rule (a what-if of the model, not the HLS source)
    paced           the same load through the PS driver, which sizes its bursts from the frame interval the
                    probe reports: every frame is served

The contract is the test contract (the anchor sizes), or the second design point with
ACCORD_COSIM_CONTRACT=stress; the shell must have been built with its parameters.
"""
from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

import cocotb
import numpy as np
from cocotb.task import bridge
from cocotb.triggers import ClockCycles

from accord import shell, stream as st
from accord.demo import hls_stress_contract, hls_test_contract
from accord.pl import PL
from accord.virtual import VirtualBoard, synthetic_frames
from accord.witness import make_witness
from bench import Bench, SimBoard, Timing

OUT = Path(os.environ.get("ACCORD_COSIM_OUT", "."))
C = {"test": hls_test_contract, "stress": hls_stress_contract}[os.environ.get("ACCORD_COSIM_CONTRACT", "test")]()
A = C.a
SIZE = st.sizes(A, C.ncls)
TRACE = ("cycle", "base", "evidence", "witness", "out", "frames", "age", "expired", "ahead")


def packets(zB, H, first: int = 0, epoch: int = 0):
    ids = [(first + f) % (1 << A.ID_BITS) for f in range(len(zB))]
    return ([st.pack_base(A, i, epoch, z) for i, z in zip(ids, zB)],
            [st.pack_frame(A, i, epoch, z, h) for i, z, h in zip(ids, zB, H)])


def reference(bursts, pl: PL | None = None) -> tuple[PL, list]:
    """The untimed model on the same bursts: the burst waits at the producer's port, and the producer runs as
    far ahead of the checker as its frame window allows."""
    pl = pl or PL(C)
    out = []
    for base, frames in bursts:
        for p in frames:
            pl.offer(p)
        for b in base:
            while pl.produce():
                pass
            out.append(pl.serve(b))
    return pl, out


def outcome(words) -> str:
    r = st.unpack_out(A, words)
    return "exit" if r["exit"] else "commit" if r["commit"] else "base logits"


def capacity(bench: Bench) -> dict:
    return {q: (1 << bench.params[f"AW_{q.upper()}"]) + 1 for q in shell.QUEUES}


async def memory(dut) -> list[int]:
    return [int(dut.payload_buffer.mem[i].value) for i in range(SIZE["payload"])]


def save(name: str, result: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(result))


def common(bench: Bench, probe: dict) -> dict:
    """Facts every scenario reports, with the checks that hold in every scenario."""
    ages, cap = bench.ages(), capacity(bench)
    assert not bench.collisions(), "port B read a word port A wrote in the same cycle"
    assert probe["retired"] == len(bench.checker.retired) and not probe["overflow"]
    assert probe["payload_written"] == len(bench.producer.writes) and probe["payload_read"] == len(bench.checker.reads)
    assert probe["last_age"] == ages[-1] and probe["max_age"] == max(ages)
    assert probe["histogram"] == np.bincount(np.minimum(np.array(ages) >> bench.params["HIST_SHIFT"], shell.PROBE_BINS - 1),
                                             minlength=shell.PROBE_BINS).tolist()
    peaks = bench.peaks()
    for q in shell.QUEUES:
        assert probe[f"max_occ_{q}"] == peaks[q] <= cap[q], q      # the occupancy the shell reports, against the count at its pins
    assert bench.producer.widest <= A.NONREUSE
    assert probe["max_in_system"] <= bench.params["TIMER_DEPTH"]
    return {"frames": len(ages), "cycles": bench.now(), "ages": ages, "probe": probe, "capacity": cap,
            "widest_window": bench.producer.widest, "payload_collisions": 0,
            "skipped_by_producer": bench.producer.ip.counters[st.PC["skipped"]],
            "stalled_cycles": {"base": bench.ps.base.stalled, "evidence": bench.producer.evidence.stalled,
                               "witness": bench.producer.witness.stalled, "out": bench.checker.out.stalled}}


@cocotb.test()
async def smoke(dut):
    bench = Bench(dut, C)
    await bench.start(trace_step=1)
    assert bench.params == shell.parameters(C), "the shell was not built with the parameters of this contract"
    zB, H = synthetic_frames(C, 24, seed=7)
    bursts = [packets(zB[lo:lo + 8], H[lo:lo + 8], first=lo) for lo in (0, 8, 16)]
    got = []
    for base, frames in bursts:
        got += await bench.serve(base, frames)
        assert bench.ps.tlast == [(len(base) - 1, SIZE["out"] - 1)]            # TLAST ends the burst, and only there
    await ClockCycles(dut.clk, 8)
    ref, want = reference(bursts)
    assert got == want, "output packets differ from the reference"
    assert bench.producer.ip.counters == ref.producer.counters and bench.checker.ip.counters == ref.checker.counters
    assert bench.checker.rows == ref.payload.reads                             # the same rows, in the same order, each once
    assert await memory(dut) == ref.payload.words                              # the memory holds what the reference buffer holds
    probe = await bench.ps.probe()
    res = common(bench, probe)
    # the probe against the per-cycle observer of the bench
    tr = np.array(bench.trace)
    for k, q in enumerate(shell.QUEUES):
        assert probe[f"max_occ_{q}"] == int(tr[:, 1 + k].max()), q
    assert probe["max_in_system"] == int(tr[:, 5].max()) and probe["expired_events"] == 0 and not tr[:, 7].any()
    cc = dict(zip(st.CC, bench.checker.ip.counters))
    res.update(outcomes={k: [outcome(w) for w in got].count(k) for k in ("commit", "base logits", "exit")},
               equals_reference=True, grants=cc["grants"], rows_replayed=cc["rows"],
               timing=vars(bench.t), parameters=bench.params)
    keep = tr[tr[:, 0] <= 13000][::16]
    res["trace"] = {name: keep[:, k].tolist() for k, name in enumerate(TRACE)}
    res["events"] = [e for e in bench.events if e[2] <= 13000 and e[0] != "trunk start"]
    save("smoke", res)


@cocotb.test()
async def backpressure(dut):
    bench = Bench(dut, C, seed=11)
    await bench.start(trace_step=16)
    zB, H = synthetic_frames(C, 12, seed=21, exits=False)
    burst = packets(zB, H)
    release = 40000                                     # the PS takes no output word before this cycle ...
    bench.ps.hold_out = lambda: bench.now() < release or bench.rng.random() < 0.5      # ... and every second one after
    bench.ps.gap = lambda: int(bench.rng.random() < 0.25)                               # the base DMA idles now and then
    got = await bench.serve(*burst)
    await ClockCycles(dut.clk, 8)
    ref, want = reference([burst])
    assert got == want and bench.checker.ip.counters == ref.checker.counters
    probe = await bench.ps.probe()
    res = common(bench, probe)
    tr = np.array(bench.trace)
    assert bench.producer.widest == A.NONREUSE          # the window closed, and held
    assert int(tr[:, 8].max()) == A.NONREUSE and probe["expired_events"] == 0
    stopped = tr[(tr[:, 0] > release - 2000) & (tr[:, 0] < release)]
    assert stopped[:, 4].min() == res["capacity"]["out"]                       # the output queue was full ...
    assert len(set(stopped[:, 8])) == 1 and stopped[0, 8] == A.NONREUSE        # ... and the producer waited at its window
    res.update(release_cycle=release, equals_reference=True, outcomes={k: [outcome(w) for w in got].count(k)
                                                                         for k in ("commit", "base logits", "exit")})
    res["trace"] = {name: tr[::8, k].tolist() for k, name in enumerate(TRACE)}
    save("backpressure", res)


@cocotb.test()
async def deadline(dut):
    bench = Bench(dut, C)
    await bench.start(trace_step=64)
    zB, H = synthetic_frames(C, 4, seed=33, exits=False)
    base, frames = packets(zB, H)
    slow, extra = 1, bench.params["T_MAX"] + 10000
    bench.producer.trunk_extra[slow] = extra            # the trunk of frame 1 takes longer than the deadline allows
    got = []
    for b, f in zip(base, frames):                      # one frame per transfer: the next is sent when the last is back
        got += await bench.serve([b], [f])
    await ClockCycles(dut.clk, 8)
    # the reference: the producer has taken frame 1 in time, but nothing it sends is taken before the deadline
    ref = PL(C)
    want = [ref.frame(base[0], frames[0]), ref.frame(base[1], frames[1], deadline_expired=True)]
    want += [ref.frame(base[2], frames[2]), ref.frame(base[3], frames[3])]
    assert got == want and bench.checker.ip.counters == ref.checker.counters
    r = [st.unpack_out(A, w) for w in got]
    assert not r[slow]["commit"] and not r[slow]["deadline_ok"] and list(r[slow]["z"]) == list(zB[slow])
    assert all(x["deadline_ok"] for k, x in enumerate(r) if k != slow)
    probe = await bench.ps.probe()
    res = common(bench, probe)
    limit = bench.params["T_MAX"] - bench.params["T_GUARD"]
    assert probe["expired_events"] == 1
    assert limit < res["ages"][slow] <= limit + 4 + SIZE["out"]                # retired as soon as the timer expired
    cc = dict(zip(st.CC, bench.checker.ip.counters))
    assert cc["fail_deadline"] == 1 and cc["dropped"] > 0                      # what came late was dropped
    res.update(slow_frame=slow, extra_trunk_cycles=extra, deadline_cycles=limit, equals_reference=True,
               outcomes=[outcome(w) for w in got], dropped_packets=cc["dropped"])
    tr = np.array(bench.trace)
    res["trace"] = {name: tr[::4, k].tolist() for k, name in enumerate(TRACE)}
    res["events"] = [e for e in bench.events if e[0] != "trunk start"]
    save("deadline", res)


@cocotb.test()
async def silent_producer(dut):
    bench = Bench(dut, C)
    await bench.start()
    bench.producer.alive = False
    zB, H = synthetic_frames(C, 3, seed=5, exits=False)
    base, frames = packets(zB, H)
    got = await bench.serve(base, frames)
    await ClockCycles(dut.clk, 8)
    ref = PL(C)
    want = [ref.serve(b, deadline_expired=True) for b in base]
    assert got == want and bench.checker.ip.counters == ref.checker.counters
    assert all(list(st.unpack_out(A, w)["z"]) == list(z) for w, z in zip(got, zB))          # the base logits, unchanged
    probe = await bench.ps.probe()
    res = common(bench, probe)
    limit = bench.params["T_MAX"] - bench.params["T_GUARD"]
    assert all(limit < age <= limit + 3 * (SIZE["out"] + SIZE["base"] + 4) for age in res["ages"])
    assert bench.ps.base.stalled == 0                   # the base path never waited for the producer
    assert probe["payload_written"] == 0 and probe["payload_read"] == 0
    res.update(deadline_cycles=limit, equals_reference=True, outcomes=[outcome(w) for w in got])
    save("silent_producer", res)


@cocotb.test()
async def payload_fault(dut):
    bench = Bench(dut, C)
    await bench.start()
    zB, H = synthetic_frames(C, 4, seed=7, exits=False)
    base, frames = packets(zB, H)
    clean, clean_out = reference([(base, frames)])
    granted = {f: [j for g, j in clean.payload.reads if g == f] for f in range(4)}
    hit, spare = 1, 2                                   # frame 1: a granted row; frame 2: a row nobody was granted
    free = [j for j in range(A.N) if j not in granted[spare]]
    assert granted[hit] and free, "the frames of this seed do not offer both cases"
    flips = {hit: st.payload_at(A, hit, granted[hit][0]), spare: st.payload_at(A, spare, free[0])}

    async def flip(frame):                              # after the producer wrote the rows, before the checker replays
        if frame in flips:
            word = dut.payload_buffer.mem[flips[frame]]
            word.value = int(word.value) ^ 1
            await ClockCycles(dut.clk, 1)
    bench.producer.after_rows = flip
    got = []
    for b, f in zip(base, frames):
        got += await bench.serve([b], [f])
    await ClockCycles(dut.clk, 8)
    ref, want = PL(C), []
    for k, (b, f) in enumerate(zip(base, frames)):      # the same flips in the reference buffer
        ref.offer(f)
        while ref.produce():
            pass
        if k in flips:
            ref.payload.words[flips[k]] ^= 1
        want.append(ref.serve(b))
    assert got == want and bench.checker.ip.counters == ref.checker.counters
    r = [st.unpack_out(A, w) for w in got]
    assert not r[hit]["replay_ok"] and not r[hit]["commit"] and list(r[hit]["z"]) == list(zB[hit])
    assert got[spare] == clean_out[spare] and r[spare]["commit"]              # the other flip changed nothing
    assert (spare, free[0]) not in bench.checker.rows   # the row nobody was granted was never read
    probe = await bench.ps.probe()
    res = common(bench, probe)
    res.update(flipped={"granted row": [hit, granted[hit][0]], "row not granted": [spare, free[0]]},
               equals_reference=True, outcomes=[outcome(w) for w in got],
               fail_replay=dict(zip(st.CC, bench.checker.ip.counters))["fail_replay"])
    save("payload_fault", res)


@cocotb.test()
async def forged_witness(dut):
    bench = Bench(dut, C)
    await bench.start()
    zB, H = synthetic_frames(C, 3, seed=7, exits=False)
    base, frames = packets(zB, H)
    target = 1

    def tamper(frame, records):
        """The first record of the target frame names another neighbour; its digest is made to fit, so the
        record is well formed and only the recomputation of the checker can tell."""
        if frame != target:
            return records
        w = st.unpack_witness(A, records[0])
        other = next(j for j in range(A.NCAND) if j not in w.members)
        forged = make_witness(w.frame, w.epoch, w.dest, w.r_req, r_claim=w.r_claim, members=(other,) + tuple(w.members[1:]),
                              qmask=w.qmask, cmask=w.cmask, tie_claim=w.tie_claim, rescue=w.rescue, rmax=A.RMAX)
        return [st.pack_witness(A, forged)] + [list(r) for r in records[1:]]
    bench.producer.tamper = tamper
    got = []
    for b, f in zip(base, frames):
        got += await bench.serve([b], [f])
    await ClockCycles(dut.clk, 8)
    ref, want = PL(C), []
    for k, (b, f) in enumerate(zip(base, frames)):
        ref.offer(f)
        while ref.produce():
            pass
        if k == target:
            fixed = tamper(k, list(ref.witness))
            ref.witness.clear()
            ref.witness.extend(fixed)
        want.append(ref.serve(b))
    assert got == want and bench.checker.ip.counters == ref.checker.counters
    clean, honest = reference([(base, frames)])
    r, h = st.unpack_out(A, got[target]), st.unpack_out(A, honest[target])
    reasons = dict(zip(st.REASONS, bench.checker.ip.counters[st.CC["reason0"]:]))
    refused = {k: v - w for (k, v), w in zip(reasons.items(), clean.checker.counters[st.CC["reason0"]:]) if v != w}
    assert h["commit"] and refused.pop("ok") == -1 and list(refused.values()) == [1]        # one grant fewer, one refusal more
    assert "digest" not in refused                      # the record was well formed: the recomputation refused it
    assert got[target] != honest[target]
    probe = await bench.ps.probe()
    res = common(bench, probe)
    res.update(target_frame=target, verdict_change=refused, honest_outcome=outcome(honest[target]),
               tampered_outcome=outcome(got[target]), tampered_flags={k: bool(r[k]) for k in ("commit", "adm_ok", "replay_ok")},
               equals_reference=True, outcomes=[outcome(w) for w in got])
    save("forged_witness", res)


@cocotb.test()
async def guard(dut):
    bench = Bench(dut, C)
    await bench.start()
    t_max, t_guard = bench.params["T_MAX"], bench.params["T_GUARD"]
    limit = t_max - t_guard
    zB, H = synthetic_frames(C, 1, seed=7, exits=False)
    zB, H = np.repeat(zB, 3, 0), np.repeat(H, 3, 0)     # the same frame three times, under three frame IDs
    base, frames = packets(zB, H)
    got = await bench.serve([base[0]], [frames[0]])     # 0: as fast as the models are
    look = bench.checker.looked[0] - bench.ps.headers[0] - 1                   # the timer's count at the last look
    bench.producer.trunk_extra = {1: limit - look, 2: limit - look + 1}        # 1: the last look that still passes; 2: one cycle later
    got += await bench.serve([base[1]], [frames[1]])
    got += await bench.serve([base[2]], [frames[2]])
    await ClockCycles(dut.clk, 8)
    r = [st.unpack_out(A, w) for w in got]
    ages = bench.ages()
    looks = [(None if lk is None else lk - h - 1) for lk, h in zip(bench.checker.looked, bench.ps.headers)]
    assert r[0]["commit"] and looks[1] == limit and r[1]["commit"] and r[1]["deadline_ok"]
    assert not r[2]["commit"] and not r[2]["deadline_ok"] and list(r[2]["z"]) == list(zB[2])
    tail = ages[1] - looks[1]                           # replay, Commit and the output packet after the last look
    if t_guard >= tail:
        assert ages[1] <= t_max                         # with the guard band a frame that commits has retired by T_max
    else:
        assert ages[1] > t_max                          # without it, it retires after T_max and commits all the same
    probe = await bench.ps.probe()
    res = common(bench, probe)
    res.update(t_max=t_max, t_guard=t_guard, last_look=looks, tail_cycles=tail, guard_bound=shell.guard(C),
               retired_after_t_max=[a - t_max for a in ages], outcomes=[outcome(w) for w in got],
               rows_replayed=len([1 for f, _ in bench.checker.rows if f == 1]))
    res["events"] = [e for e in bench.events if e[1] == 1 and e[0] != "trunk start"]
    res["header_cycle"] = bench.ps.headers[1]
    save("guard", res)


@cocotb.test()
async def driver(dut):
    bench = Bench(dut, C)
    await bench.start()
    board = SimBoard(bench)
    drv = board.driver(epoch=3)
    zB, H = synthetic_frames(C, 12, seed=13)

    def session():                                      # plain PS code, as it would run on the board
        drv.start(scheduler="gap", slack=-1)
        out = drv.infer(zB[:6], H[:6]) + drv.infer(zB[6:], H[6:])
        return out, drv.counters(), drv.probe()
    got, counters, probe = await bridge(session)()
    await ClockCycles(dut.clk, 8)
    vb = VirtualBoard(C)
    vd = vb.driver(epoch=3)
    vd.start(scheduler="gap", slack=-1)
    want = vd.infer(zB[:6], H[:6]) + vd.infer(zB[6:], H[6:])
    assert [(g["frame"], g["epoch"], g["flags"], list(g["z"])) for g in got] == [(w["frame"], w["epoch"], w["flags"], list(w["z"])) for w in want]
    assert counters == vd.counters()                    # every counter of both IPs, read through the driver
    res = common(bench, probe)
    assert probe == await bench.ps.probe()
    res.update(equals_virtual_board=True, outcomes={k: ["exit" if g["exit"] else "commit" if g["commit"] else "base logits"
                                                         for g in got].count(k) for k in ("commit", "base logits", "exit")},
               register_writes={k: len(v.writes) for k, v in board.regs.items()}, dma_transfers=board.transfers)
    save("driver", res)


SLOW = 29930        # trunk cycles with which the models need about 31.0k cycles per frame, the interval the paper reports


async def overloaded(dut, skip: bool) -> dict:
    """Eight frames at once to models that need about 31.0k cycles per frame, and two more frames later."""
    bench = Bench(dut, C, timing=replace(Timing.of(C), trunk=SLOW), skip=skip)
    await bench.start()
    zB, H = synthetic_frames(C, 10, seed=42, exits=False)
    base, frames = packets(zB, H)
    got = await bench.serve(base[:8], frames[:8])
    second = 130000
    await ClockCycles(dut.clk, second - bench.now())
    got += await bench.serve(base[8:], frames[8:])
    await ClockCycles(dut.clk, 8)
    _, clean = reference([(base, frames)])
    assert all(outcome(w) == "commit" for w in clean)   # served in time, every one of these frames commits
    r = [st.unpack_out(A, w) for w in got]
    for k, x in enumerate(r):
        if x["deadline_ok"]:
            assert got[k] == clean[k], k                # a frame that is served in time is served as the reference serves it
        else:
            assert not x["commit"] and list(x["z"]) == list(zB[k]), k          # a late frame retires its base logits
    probe = await bench.ps.probe()
    res = common(bench, probe)
    limit = bench.params["T_MAX"] - bench.params["T_GUARD"]
    late = [k for k, x in enumerate(r) if not x["deadline_ok"]]
    assert all(age <= limit + 8 * (SIZE["out"] + SIZE["base"] + 4) for age in res["ages"])       # no frame stays past its deadline
    assert [k for k in range(10) if k not in late][:2] == [0, 1]               # the first two are served in time
    assert bench.ps.base.stalled < 2 * second           # the base path waited for its own queue only
    trunks = [e for e in bench.events if e[0] == "trunk start"]
    wasted = [e[1] for e in trunks if e[2] > bench.checker.retired[e[1]]]      # trunk runs begun after the frame had retired
    res.update(frame_interval=bench.checker.retired[1] - bench.checker.retired[0], deadline_cycles=limit, second_burst_cycle=second,
               outcomes=[outcome(w) for w in got], retired_at_deadline=late, trunk_runs_for_retired_frames=wasted)
    res["events"] = [e for e in bench.events if e[0] in ("trunk", "trunk start", "skipped", "output packet")]
    res["header_cycles"] = bench.ps.headers
    return res


@cocotb.test()
async def overload(dut):
    res = await overloaded(dut, skip=True)
    assert res["retired_at_deadline"] == [2, 3, 4, 5, 6, 7] and res["skipped_by_producer"] == 4
    assert res["outcomes"][:2] == ["commit", "commit"] and res["outcomes"][8:] == ["commit", "commit"]
    assert not res["trunk_runs_for_retired_frames"]
    save("overload", res)


@cocotb.test()
async def overload_no_skip(dut):
    res = await overloaded(dut, skip=False)
    assert res["retired_at_deadline"] == [2, 3, 4, 5, 6, 7, 8, 9] and res["skipped_by_producer"] == 0
    assert res["outcomes"][:2] == ["commit", "commit"] and res["trunk_runs_for_retired_frames"]      # the second burst is lost as well
    save("overload_no_skip", res)


@cocotb.test()
async def paced(dut):
    """The load of ``overload`` through the PS driver. It serves one frame alone, takes the frame interval from
    the probe, sizes its bursts, and serves the other ten."""
    bench = Bench(dut, C, timing=replace(Timing.of(C), trunk=SLOW))
    await bench.start()
    drv = SimBoard(bench).driver()
    zB, H = synthetic_frames(C, 11, seed=42, exits=False)

    def session():
        drv.start()
        first = drv.infer(zB[:1], H[:1])
        limit = drv.pace()
        return first + drv.infer(zB[1:], H[1:]), limit, drv.probe()
    got, limit, probe = await bridge(session)()
    await ClockCycles(dut.clk, 8)
    base, frames = packets(zB, H)
    _, clean = reference([(base, frames)])
    assert [st.pack_out(A, g["frame"], g["epoch"], g["flags"], g["z"]) for g in got] == clean      # every frame as without a clock
    res = common(bench, probe)
    interval = res["ages"][0]
    assert limit == shell.frames_in_time(C, interval) == 2 and probe["expired_events"] == 0 and res["skipped_by_producer"] == 0
    assert max(res["ages"]) <= bench.params["T_MAX"] - bench.params["T_GUARD"]
    res.update(frame_interval=interval, burst_max=limit, outcomes=[outcome(w) for w in clean], header_cycles=bench.ps.headers,
               deadline_cycles=bench.params["T_MAX"] - bench.params["T_GUARD"], equals_reference=True)
    assert res["outcomes"] == ["commit"] * 11
    res["events"] = [e for e in bench.events if e[0] in ("trunk", "trunk start", "output packet")]
    save("paced", res)


@cocotb.test()
async def jitter(dut):
    """The outcome of a frame that is served in time does not depend on time."""
    bench = Bench(dut, C, seed=5, jitter=True)
    await bench.start()
    n, rng = 48, bench.rng
    zB, H = synthetic_frames(C, n, seed=17)
    bench.ps.hold_out = lambda: rng.random() < 0.3
    bench.ps.gap = lambda: rng.choice((0, 0, 0, 0, 1, 5))
    bursts, lo = [], 0
    while lo < n:
        k = min(n - lo, rng.randint(1, 12))
        bursts.append(packets(zB[lo:lo + k], H[lo:lo + k], first=lo))
        lo += k
    got = []
    for base, frames in bursts:
        got += await bench.serve(base, frames)
        assert bench.ps.tlast == [(len(base) - 1, SIZE["out"] - 1)]
        await ClockCycles(dut.clk, rng.randint(1, 3000))
    ref, want = reference(bursts)
    assert got == want, "output packets differ from the reference"
    assert bench.producer.ip.counters == ref.producer.counters and bench.checker.ip.counters == ref.checker.counters
    assert bench.checker.rows == ref.payload.reads and await memory(dut) == ref.payload.words
    probe = await bench.ps.probe()
    res = common(bench, probe)
    assert probe["expired_events"] == 0
    res.update(bursts=[len(b) for b, _ in bursts], equals_reference=True,
               outcomes={k: [outcome(w) for w in got].count(k) for k in ("commit", "base logits", "exit")})
    save("jitter", res)
