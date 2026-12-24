"""The stream formats between the two IPs, the payload buffer and the software model of the PL.

* packing and unpacking of every packet are inverse to each other, and the slots of the payload buffer follow
  the frame IDs;
* the PL model (accord/pl.py) gives, frame for frame, the visible result of the reference pipeline, and reads
  through the read port of the payload buffer exactly the rows that were granted;
* the C++ top levels and the PL model exchange the same words: hls/tb/stream_dump.cpp is compiled and its
  evidence, witness, payload and output words and its counters are compared with the model's (needs g++);
* packets of other frames or epochs, a stalled producer, a reused frame ID, an expired deadline and payload
  rows of another frame behave in the model as in the C++ testbench;
* inside its frame window the producer may run ahead of the checker without changing anything; a producer
  that ignores the window overwrites rows that are still needed, which costs those frames their correction
  at replay and makes nothing else visible;
* a producer that is behind computes nothing for frames that have left the gate already and is back in step at
  the first frame that has not;
* a frame the tap has passed over is missing for the producer alone: the number behind the header of the next one
  keeps it in step with the gate.
"""
import dataclasses
import shutil
import subprocess
import sys
from collections import deque
from pathlib import Path

import numpy as np
import pytest

from accord import policy, stream as st
from accord.certify import DestProblem, ca_arcs, to_witness
from accord.demo import hls_stress_contract, hls_test_contract
from accord.evidence import trunk
from accord.pipeline import Faults, run_frame
from accord.pl import PL, CheckerIP, PayloadBuffer, ProducerIP
from accord.witness import witness_digest

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = {"test": hls_test_contract, "stress": hls_stress_contract}


def frames(c, n, seed, zscale=60000):
    rng = np.random.default_rng(seed)
    out = []
    for f in range(n):
        H = rng.integers(-60, 61, (c.a.N, c.a.D))
        zB = np.rint(rng.normal(0, zscale if f % 5 else 3 * c.theta_exit, c.ncls)).astype(np.int64)
        out.append((100 + f, 7 + f % 3, zB, H))
    return out


@pytest.mark.parametrize("kind", sorted(CONTRACTS))
def test_packets_round_trip(kind):
    c = CONTRACTS[kind]()
    a = c.a
    rng = np.random.default_rng(1)
    size = st.sizes(a, c.ncls)
    zB = rng.integers(-(1 << 30), 1 << 30, c.ncls)
    words = st.pack_base(a, 4095, 65535, zB)
    assert len(words) == size["base"] and all(0 <= w < 1 << 32 for w in words)
    f, e, z = st.unpack_base(a, words)
    assert (f, e) == (4095, 65535) and (z == zB).all()
    H = rng.integers(-128, 128, (a.N, a.D))
    assert len(st.pack_lattice(a, H)) == size["lattice"] and (st.unpack_lattice(a, st.pack_lattice(a, H)) == H).all()
    packet = st.pack_frame(a, 4095, 65535, zB, H)
    f, e, z, H2 = st.unpack_frame(a, packet, c.ncls)
    assert len(packet) == size["frame"] == size["base"] + size["lattice"] and (f, e) == (4095, 65535) and (z == zB).all() and (H2 == H).all()
    ev = trunk(c, rng.integers(-60, 61, (a.N, a.D)), 77, 9)
    words = st.pack_evidence(a, ev)
    f, e, q, k = st.unpack_evidence(a, words)
    assert len(words) == size["evidence"] == 1 + a.N * a.DS and (f, e) == (77, 9) and (q == ev.q).all() and (k == ev.k).all()
    mem = PayloadBuffer(c)
    assert len(mem.words) == size["payload"] == a.NONREUSE * a.N * size["payload_row"] and size["payload_slot"] == a.N * size["payload_row"]
    mem.write(ev, 77)
    assert mem.slot(77) == [w for j in range(a.N) for w in st.pack_payload_row(a, ev, j)]
    assert sum(w != 0 for w in mem.words) == sum(w != 0 for w in mem.slot(77))          # nothing outside the frame's slot
    for j in range(a.N):
        P, crc, owner, epoch, frame = mem.read_row(77, j)
        assert (P == ev.P[j]).all() and len(st.pack_payload_row(a, ev, j)) == size["payload_row"]
        assert (crc, owner, epoch, frame) == (int(ev.row_crc[j]), j, 9, 77)   # the replay tags: epoch, IDs, CRC
    assert mem.reads == [(77, j) for j in range(a.N)]
    # consecutive frame IDs lie in different slots, also across the wrap of the ID counter; NONREUSE apart they share one
    ids = [(4094 + n) % (1 << a.ID_BITS) for n in range(a.NONREUSE)]
    assert len({st.payload_at(a, f_, 0) for f_ in ids}) == a.NONREUSE
    assert st.payload_at(a, 5, 3) == st.payload_at(a, 5 + a.NONREUSE, 3) != st.payload_at(a, 6, 3)
    assert st.payload_at(a, 5, 3) - st.payload_at(a, 5, 0) == 3 * size["payload_row"]
    assert st.head_is(a, words[0], 77, 9) and not st.head_is(a, words[0], 78, 9) and not st.head_is(a, words[0], 77, 10)
    assert st.head_is(a, st.end_record(a, 77, 9)[0], 77, 9)             # the record kind is not part of the frame's name
    cand = c.cand(3)
    res = ca_arcs(DestProblem(ev.q[3], ev.k[cand], c.bias[3, cand], c.tie_rank[cand]), 2, db=a.DB, sigma=c.sigma)
    w = to_witness(77, 9, 3, 2, res, a.DB)
    words = st.pack_witness(a, w)
    assert len(words) == size["witness"] and st.unpack_witness(a, words) == w
    assert st.head_fields(a, st.end_record(a, 77, 9)[0]) == (77, 9, st.WK_END)
    o = st.unpack_out(a, st.pack_out(a, 12, 3, st.OF_COMMIT | st.OF_ID, zB))
    assert o["commit"] and o["id_ok"] and not o["exit"] and (o["z"] == zB).all() and o["frame"] == 12


@pytest.mark.parametrize("kind,scheduler,slack", [("test", "gap", -1), ("test", "level", 8), ("stress", "gap", 3)])
def test_pl_model_gives_the_visible_result_of_the_reference(kind, scheduler, slack):
    c = CONTRACTS[kind]()
    pl = PL(c, scheduler, slack)
    seen = {"commit": 0, "exit": 0, "base": 0}
    rows = 0
    for frame, epoch, zB, H in frames(c, 40, 3):
        out = st.unpack_out(c.a, pl.frame(st.pack_base(c.a, frame, epoch, zB), st.pack_frame(c.a, frame, epoch, zB, H)))
        ref = run_frame(c, zB, trunk(c, H, frame, epoch), scheduler=scheduler, slack=slack)
        np.testing.assert_array_equal(out["z"], ref.z)
        assert out["commit"] == bool(ref.c_commit) and out["exit"] == ref.exit and out["id_ok"]
        if not ref.exit:
            o = ref.outcome
            assert (out["adm_ok"], out["replay_ok"], out["range_ok"], out["deadline_ok"], out["checker_ok"]) == \
                   (o.adm_ok, o.replay_ok, o.range_ok, o.deadline_ok, o.checker_ok)
        seen["commit" if ref.c_commit else "exit" if ref.exit else "base"] += 1
        # the read port served the rows that were granted, each once, and no others
        reads, pl.payload.reads = pl.payload.reads, []
        assert all(f == frame for f, _ in reads) and len(set(reads)) == len(reads)
        if ref.c_commit:
            assert {j for _, j in reads} == {m for members in ref.committed.values() for m in members}
        if ref.exit:
            assert reads == []
        rows += len(reads)
    assert seen["exit"] > 0 and seen["commit"] + seen["base"] > 0 and rows == pl.checker.counters[st.CC["rows"]] > 0
    cc, pc = pl.checker.counters, pl.producer.counters
    assert cc[st.CC["frames"]] == pc[st.PC["frames"]] == 40 and cc[st.CC["exit"]] == pc[st.PC["exit"]] == seen["exit"]
    assert cc[st.CC["commit"]] == seen["commit"] and cc[st.CC["dropped"]] == 0
    assert not pl.evidence and not pl.witness and not pl.frames    # nothing is left in the queues


def test_checker_ip_drops_other_frames_and_fails_closed():
    c = hls_test_contract()
    a = c.a
    frame, epoch, zB, H = next(f for f in frames(c, 30, 5) if not policy.exit_test(c, f[2]) and run_frame(c, f[2], trunk(c, f[3], f[0], f[1])).c_commit)
    base, packet = st.pack_base(a, frame, epoch, zB), st.pack_frame(a, frame, epoch, zB, H)
    ref = run_frame(c, zB, trunk(c, H, frame, epoch))
    tag2 = a.DC // 4 + 1                                  # word of a payload row with the row epoch and the frame ID

    def served(mutate=None, rows=None, **kw):
        prod, chk, mem = ProducerIP(c), CheckerIP(c), PayloadBuffer(c)
        evidence, records = prod.frame(st.tap(packet, 0), mem)
        ev, wit = deque([list(evidence)]), deque(records)
        if mutate:
            mutate(ev, wit)
        if rows:
            rows(mem)
        served.mem = mem
        return st.unpack_out(a, chk.frame(base, ev, wit, mem, **kw)), chk, ev, wit

    out, chk, _, _ = served()
    np.testing.assert_array_equal(out["z"], ref.z)
    # packets of another frame, and of this frame ID in another epoch, in front of the real ones
    def stale(ev, wit):
        ev.appendleft(st.pack_evidence(a, trunk(c, H, (frame + 9) % 4096, epoch)))
        ev.appendleft(st.pack_evidence(a, trunk(c, H, frame, epoch + 1)))
        wit.appendleft(st.end_record(a, (frame + 9) % 4096, epoch))
        wit.appendleft(st.end_record(a, frame, epoch + 1))
        wit.appendleft([st.head_word(a, frame, epoch), 5])       # a record cut short
    out, chk, _, _ = served(stale)
    np.testing.assert_array_equal(out["z"], ref.z)
    assert chk.counters[st.CC["dropped"]] == 5
    # the producer never ends the frame, or never sends evidence, or the deadline has expired
    out, chk, _, wit = served(lambda ev, wit: wit.pop())
    assert not out["commit"] and not out["deadline_ok"] and (out["z"] == zB).all() and not wit
    out, chk, _, wit = served(lambda ev, wit: ev.clear())
    assert not out["commit"] and not out["deadline_ok"] and (out["z"] == zB).all()
    assert chk.pending is not None and chk.counters[st.CC["grants"]] == 0     # one record waits for evidence that never comes
    sent = len(ProducerIP(c).frame(st.tap(packet, 0), PayloadBuffer(c))[1])
    out, chk, ev, wit = served(deadline_expired=True)
    assert not out["commit"] and not out["deadline_ok"] and (out["z"] == zB).all()
    assert len(wit) == sent and chk.counters[st.CC["dropped"]] == 0           # past T_max no record is taken any more ...
    assert not ev                                                             # ... and the evidence nobody asks for is thrown away
    assert out["adm_ok"] and out["replay_ok"] and out["range_ok"]             # not evaluated, reported as met
    out, chk, _, _ = served(fault_in=True)
    assert not out["commit"] and not out["checker_ok"] and (out["z"] == zB).all()
    # evidence with a word outside the q10 format is not canonical evidence: dropped, nothing is granted
    for word in (a.XBAR, -a.XBAR - 1, 0x7FFF):
        def wide(ev, wit, word=word):
            ev[0][3] = (ev[0][3] & 0xFFFF0000) | (word & 0xFFFF)
        out, chk, _, _ = served(wide)
        assert not out["commit"] and not out["deadline_ok"] and (out["z"] == zB).all()
        assert chk.counters[st.CC["dropped"]] == 1 and chk.counters[st.CC["grants"]] == 0
    def edge(ev, wit):                                    # the two ends of the format are evidence like any other
        ev[0][3] = (ev[0][3] & 0xFFFF0000) | ((a.XBAR - 1) & 0xFFFF)
        ev[0][4] = (ev[0][4] & 0xFFFF0000) | (-a.XBAR & 0xFFFF)
    out, chk, _, _ = served(edge)
    assert chk.counters[st.CC["dropped"]] == 0 and out["deadline_ok"]
    # a payload row changed in the buffer, or a valid row of another frame in its place: replay refuses it
    j = next(iter(next(iter(ref.committed.values()))))
    def corrupt(mem):
        mem.words[st.payload_at(a, frame, j)] ^= 0x40
    out, chk, _, _ = served(rows=corrupt)
    assert not out["commit"] and not out["replay_ok"] and (out["z"] == zB).all()
    def foreign(mem):                                     # CRC, owner and epoch still valid; frame ID of the next frame
        mem.words[st.payload_at(a, frame, j) + tag2] ^= 1 << 16
    out, chk, _, _ = served(rows=foreign)
    assert not out["commit"] and not out["replay_ok"] and out["deadline_ok"] and (out["z"] == zB).all()
    assert chk.counters[st.CC["grants"]] > 0              # the grants were given; replay stopped the frame
    granted = {m for members in ref.committed.values() for m in members}
    free = [x for x in range(a.N) if x not in granted]
    rng = np.random.default_rng(4)
    def unread(mem):                                      # rows nobody was granted, and the other slots, may hold anything
        keep = {st.payload_at(a, frame, x) + w for x in granted for w in range(mem.size["payload_row"])}
        for n in range(len(mem.words)):
            if n not in keep:
                mem.words[n] = int(rng.integers(0, 1 << 32))
    out, chk, _, _ = served(rows=unread)
    np.testing.assert_array_equal(out["z"], ref.z)
    assert out["commit"] and free
    assert sorted(served.mem.reads) == [(frame, x) for x in sorted(granted)]     # the read port served the granted rows only
    assert chk.counters[st.CC["rows"]] == len(granted)
    # a frame whose deadline has passed before it is taken up reads nothing; one whose producer never ends it has read the
    # rows it was granted so far, no others, and shows none of them
    out, chk, _, _ = served(deadline_expired=True)
    assert served.mem.reads == [] and chk.counters[st.CC["rows"]] == 0 and not out["commit"]
    out, chk, _, _ = served(lambda ev, wit: wit.pop())
    assert {x for _, x in served.mem.reads} <= granted and len(served.mem.reads) == chk.counters[st.CC["rows"]] <= len(granted)
    assert not out["commit"] and (out["z"] == zB).all()
    # a frame ID reused inside the window fails closed; after the window it is free again
    pl = PL(c)
    assert st.unpack_out(a, pl.frame(base, packet))["id_ok"]
    again = st.unpack_out(a, pl.frame(base, packet))
    assert not again["id_ok"] and not again["commit"] and not again["checker_ok"] and (again["z"] == zB).all()
    for n in range(a.NONREUSE):
        pl.frame(st.pack_base(a, frame + 50 + n, epoch, zB), st.pack_frame(a, frame + 50 + n, epoch, zB, H))
    later = st.unpack_out(a, pl.frame(base, packet))
    assert later["id_ok"] and later["commit"] == bool(ref.c_commit)
    assert pl.checker.counters[st.CC["id_reuse"]] == 1


def test_inside_its_frame_window_the_producer_may_run_ahead():
    """In the PL the producer may finish several frames before the checker takes up the first of them. Its
    frame window holds it at NONREUSE frames in flight, so every frame finds its own rows in its slot: the
    frames are served as if one at a time."""
    c = hls_test_contract()
    a = c.a
    fr = [(f, 3, zB, H) for f, (_, _, zB, H) in enumerate(frames(c, 24, 13), start=4090)]   # consecutive IDs across the wrap
    pl = PL(c)
    for frame, epoch, zB, H in fr:                                        # the whole burst waits at the producer's port
        pl.offer(st.pack_frame(a, frame % 4096, epoch, zB, H))
    commits, widest = 0, 0
    for frame, epoch, zB, H in fr:
        while pl.produce():                                               # the producer goes as far as it may ...
            pass
        widest = max(widest, pl.producer.admitted - pl.retired)
        assert pl.producer.admitted - pl.retired <= a.NONREUSE
        out = st.unpack_out(a, pl.serve(st.pack_base(a, frame % 4096, epoch, zB)))     # ... then the checker retires one frame
        ref = run_frame(c, zB, trunk(c, H, frame % 4096, epoch))
        np.testing.assert_array_equal(out["z"], ref.z)
        assert out["commit"] == bool(ref.c_commit) and out["replay_ok"] and out["deadline_ok"]
        commits += out["commit"]
    assert widest == a.NONREUSE and commits > 5                           # the window was reached and did bind
    assert pl.checker.counters[st.CC["dropped"]] == 0 and not pl.evidence and not pl.witness and not pl.frames


@pytest.mark.parametrize("ahead", [5, 9])
def test_a_producer_that_ignores_the_window_only_costs_corrections(ahead):
    """A producer that runs past its window writes slots whose frames are still to be served. Replay sees the
    frame ID of the later frame on those rows: the earlier frame retires its base logits, and no frame shows
    anything but its own reference result or its base logits."""
    c = hls_test_contract()
    a = c.a
    fr = [(f, 3, zB, H) for f, (_, _, zB, H) in enumerate(frames(c, 27, 13))]
    prod, chk, mem = ProducerIP(c), CheckerIP(c), PayloadBuffer(c)
    evq, wq = deque(), deque()
    lost = kept = 0
    for start in range(0, len(fr), ahead):
        chunk = fr[start:start + ahead]
        for frame, epoch, zB, H in chunk:                                 # the producer first, as if all had retired
            evidence, records = prod.frame(st.tap(st.pack_frame(a, frame, epoch, zB, H), prod.admitted), mem, retired=prod.admitted)
            if evidence is not None:
                evq.append(evidence)
            wq.extend(records)
        for frame, epoch, zB, H in chunk:
            out = st.unpack_out(a, chk.frame(st.pack_base(a, frame, epoch, zB), evq, wq, mem))
            ref = run_frame(c, zB, trunk(c, H, frame, epoch))
            later = [f for f, *_ in chunk if f > frame and (f - frame) % a.NONREUSE == 0]    # an exit writes its rows too
            if later and ref.c_commit:                                    # its slot was written again before it was served
                assert not out["commit"] and not out["replay_ok"] and out["adm_ok"] and (out["z"] == zB).all()
                lost += 1
            else:
                np.testing.assert_array_equal(out["z"], ref.z)
                assert out["commit"] == bool(ref.c_commit)
                kept += out["commit"]
    assert lost > 0 and kept > 0 and not evq and not wq


def test_a_checker_that_times_out_recovers_on_the_following_frames():
    """A frame retired at its deadline leaves its packets in the queues; later frames drop them by frame ID and
    are served normally."""
    c = hls_test_contract()
    a = c.a
    fr = [f for f in frames(c, 30, 17) if not policy.exit_test(c, f[2])][:6]
    pl = PL(c)
    for n, (frame, epoch, zB, H) in enumerate(fr):
        out = st.unpack_out(a, pl.frame(st.pack_base(a, frame, epoch, zB), st.pack_frame(a, frame, epoch, zB, H),
                                        deadline_expired=n in (1, 2)))
        ref = run_frame(c, zB, trunk(c, H, frame, epoch))
        if n in (1, 2):
            assert not out["commit"] and not out["deadline_ok"] and (out["z"] == zB).all()
        else:
            np.testing.assert_array_equal(out["z"], ref.z)
            assert out["commit"] == bool(ref.c_commit)
    assert pl.checker.counters[st.CC["dropped"]] > 0 and not pl.evidence and not pl.witness


@pytest.mark.parametrize("skip", [True, False])
def test_a_producer_that_is_behind_skips_the_frames_that_have_left(skip):
    """Six frames retire at their deadline before the producer has taken a packet. It takes the six packets and
    computes nothing for them; the next frames are served as if nothing had happened. Without the rule
    (skip=False) it computes all six, and what it sends is dropped by frame ID: the results are the same, the
    work is not."""
    c = hls_test_contract()
    a = c.a
    fr = [f for f in frames(c, 60, 41) if not policy.exit_test(c, f[2])][:7]
    fr[2:2] = [f for f in frames(c, 60, 43) if policy.exit_test(c, f[2])][:1]       # the third frame exits
    fr = [(200 + n, 7, zB, H) for n, (_, _, zB, H) in enumerate(fr)]
    left, exits = 6, 1
    prod, chk, mem = ProducerIP(c, skip=skip), CheckerIP(c), PayloadBuffer(c)
    evq, wq = deque(), deque()
    for frame, epoch, zB, H in fr[:left]:                                 # the gate goes on without the producer
        out = st.unpack_out(a, chk.frame(st.pack_base(a, frame, epoch, zB), evq, wq, mem, deadline_expired=True))
        assert not out["commit"] and (out["z"] == zB).all() and out["exit"] == policy.exit_test(c, zB)
    before = list(mem.words)
    for n, (frame, epoch, zB, H) in enumerate(fr[:left]):
        evidence, records = prod.frame(st.tap(st.pack_frame(a, frame, epoch, zB, H), n), mem, retired=left)
        if evidence is not None:
            evq.append(evidence)
        wq.extend(records)
    pc = prod.counters
    assert (pc[st.PC["frames"]], pc[st.PC["exit"]], pc[st.PC["skipped"]]) == (left, exits, left - exits if skip else 0)
    assert (len(evq), mem.words == before) == ((0, True) if skip else (left, False))      # the trunk does not wait for z_B
    for n, (frame, epoch, zB, H) in enumerate(fr[left:]):
        evidence, records = prod.frame(st.tap(st.pack_frame(a, frame, epoch, zB, H), left + n), mem, retired=left + n)
        assert evidence is not None and prod.counters[st.PC["skipped"]] == (left - exits if skip else 0)
        evq.append(evidence)
        wq.extend(records)
        out = st.unpack_out(a, chk.frame(st.pack_base(a, frame, epoch, zB), evq, wq, mem))
        ref = run_frame(c, zB, trunk(c, H, frame, epoch))
        np.testing.assert_array_equal(out["z"], ref.z)
        assert out["commit"] == bool(ref.c_commit)
    assert (chk.counters[st.CC["dropped"]] == 0) == skip


def test_a_hostile_producer_cannot_change_what_becomes_visible():
    """Bits flipped in the witness records on their way to the checker: the output packet equals what the
    reference pipeline makes visible under the same rewritten witnesses, and is z_B whenever nothing commits."""
    c = hls_test_contract()
    a = c.a
    rng = np.random.default_rng(11)
    tried = changed = 0
    for frame, epoch, zB, H in frames(c, 80, 7):
        if policy.exit_test(c, zB):
            continue
        prod, chk, mem = ProducerIP(c), CheckerIP(c), PayloadBuffer(c)
        base = st.pack_base(a, frame, epoch, zB)
        evidence, records = prod.frame(st.tap(st.pack_frame(a, frame, epoch, zB, H), 0), mem)
        forged, by_dest = [], {}
        for r in records:
            r = list(r)
            if st.head_fields(a, r[0])[2] == st.WK_WITNESS:
                dest = r[1] & 0xFF
                if rng.random() < 0.7:
                    r[int(rng.integers(1, len(r)))] ^= 1 << int(rng.integers(0, 24))      # one bit of one field
                w = st.unpack_witness(a, r)
                fields = (w.frame, w.epoch, w.dest, w.r_req, w.r_claim, w.members, w.qmask, w.cmask, w.tie_claim, w.rescue)
                if not st.sealed(r) and w.digest == witness_digest(*fields):     # the bit lies where no field does: it breaks the
                    w = dataclasses.replace(w, digest=w.digest ^ 1)              # seal of the words, which the reference has not
                by_dest[dest] = w
            forged.append(r)
        out = st.unpack_out(a, chk.frame(base, deque([evidence]), deque(forged), mem))
        ev = trunk(c, H, frame, epoch)
        ref = run_frame(c, zB, ev, faults=Faults(witness=lambda w, e: by_dest[w.dest]))
        np.testing.assert_array_equal(out["z"], ref.z)
        assert out["commit"] == bool(ref.c_commit) and (out["commit"] or (out["z"] == zB).all())
        changed += int(not np.array_equal(ref.z, run_frame(c, zB, ev).z))
        tried += 1
    assert tried > 30 and changed > 0             # some rewrites did cost the frame its correction


@pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not installed")
@pytest.mark.parametrize("kind", sorted(CONTRACTS))
def test_cpp_top_levels_and_the_pl_model_exchange_the_same_words(kind, tmp_path):
    c = CONTRACTS[kind]()
    a = c.a
    inc = tmp_path / "inc"
    r = subprocess.run([sys.executable, str(ROOT / "contract" / "gen_contract.py"), f"--{kind}-contract", "--out",
                        str(inc / "accord_contract.h")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    hls = ROOT / "hls"
    exe = tmp_path / "dump"
    srcs = [hls / "src" / s for s in ("accord_checker.cpp", "accord_gate.cpp", "accord_producer_top.cpp", "accord_checker_top.cpp")]
    r = subprocess.run(["g++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Wno-unknown-pragmas", "-Wno-unused-label",
                        f"-I{hls / 'include'}", f"-I{hls / 'sim'}", f"-I{inc}", *map(str, srcs), str(hls / "tb" / "stream_dump.cpp"),
                        "-o", str(exe)], capture_output=True, text=True)
    assert r.returncode == 0 and r.stderr == "", r.stderr
    fr = frames(c, 30, 9)
    rng = np.random.default_rng(2)
    lines = [str(len(fr))]
    plan = []
    exit_at = next(n for n in range(18, 30) if policy.exit_test(c, fr[n][2]))
    go_on = [n for n in range(18, 29) if not policy.exit_test(c, fr[n][2])][:2]
    gone = {exit_at, *go_on}                                              # these leave the gate before the producer comes to them
    for n, (frame, epoch, zB, H) in enumerate(fr):
        sched, slack = ("gap", "level")[n % 2], int(rng.choice([-1, 3, 8]))
        left = int(n in gone)
        expired, fault = int(n == 11 or left), int(n == 17)
        plan.append((sched, slack, expired, fault, left))
        lines.append(" ".join(map(str, [frame, epoch, n % 2, slack, expired, fault, left, *zB.tolist(), *H.reshape(-1).tolist()])))
    (tmp_path / "frames.txt").write_text("\n".join(lines) + "\n")
    r = subprocess.run([str(exe), str(tmp_path / "frames.txt")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = [[int(x) for x in ln.split()[2:]] for ln in r.stdout.splitlines()]
    assert len(got) == 4 * len(fr) + 2

    prod, chk, mem = ProducerIP(c), CheckerIP(c), PayloadBuffer(c)
    evq, wq = deque(), deque()
    for n, (frame, epoch, zB, H) in enumerate(fr):
        sched, slack, expired, fault, left = plan[n]
        prod.scheduler, prod.slack = sched, slack
        base = st.pack_base(a, frame, epoch, zB)
        gate = lambda: chk.frame(base, evq, wq, mem, deadline_expired=bool(expired), fault_in=bool(fault))     # noqa: E731
        out = gate() if left else None
        evidence, records = prod.frame(st.tap(st.pack_frame(a, frame, epoch, zB, H), n), mem, retired=n + left)
        E, W, M, O = got[4 * n:4 * n + 4]
        if evidence is not None:
            evq.append(evidence)
        wq.extend(records)
        # the dump shows what stands in the two queues when the checker takes the frame up: the packets of this
        # frame behind whatever a frame retired at its deadline left there
        assert E == [w for p_ in evq for w in p_], f"frame {n}: evidence words"
        assert W == [w for r_ in wq for w in r_], f"frame {n}: witness words"
        assert M == mem.slot(frame), f"frame {n}: the frame's slot of the payload buffer"
        assert O == (out if left else gate()), f"frame {n}: output packet"
    assert got[-2] == prod.counters and got[-1] == chk.counters
    assert prod.counters[st.PC["skipped"]] == 2                           # the third of them left as an exit
    assert chk.counters[st.CC["fail_deadline"]] >= 0 and chk.counters[st.CC["frames"]] == len(fr)
    assert chk.counters[st.CC["rows"]] == len(mem.reads) > 0
