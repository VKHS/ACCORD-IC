"""PynqEngine against a software model of the three IPs.

The model sits behind fake AXI4-Lite registers and fake DMA buffers: it decodes the registers the engine
wrote, reads the packed records from the buffers it was pointed at, runs the reference model, and writes
packed records back. A frame driven through the engine must therefore equal the reference pipeline's frame.
This checks the PS-side register and buffer protocol, record packing and control flow; it says nothing
about the synthesised hardware.
"""
import hmac

import numpy as np
import pytest
from helpers import make_ev, request_everything

from accord import hwlayout as hw
from accord import policy
from accord.certify import DestProblem, ca_arcs, to_witness
from accord.checker import Checker
from accord.contract import Contract
from accord.driver import run_frame as drive
from accord.gate import GCT, Gate
from accord.pipeline import run_frame as reference
from accord.pynq_engine import CK_BEGIN, GT_ALLOCATE, GT_BEGIN, GT_COMMIT, PynqEngine
from accord.regmap import AP_DONE, AP_IDLE, AP_START, parse_hw_header


class Buf(np.ndarray):
    def __new__(cls, n, phys):
        o = np.zeros(n, dtype=np.uint8).view(cls)
        o.physical_address = phys
        return o

    def flush(self):
        pass

    def invalidate(self):
        pass


def fake_header(scalars: dict, arrays: dict) -> str:
    out = ["#define XFAKE_CONTROL_ADDR_AP_CTRL 0x00", "#define XFAKE_CONTROL_ADDR_GIE 0x04",
           "#define XFAKE_CONTROL_ADDR_IER 0x08", "#define XFAKE_CONTROL_ADDR_ISR 0x0c"]
    off = 0x10
    for name, bits in scalars.items():
        out += [f"#define XFAKE_CONTROL_ADDR_{name.upper()}_DATA 0x{off:x}",
                f"#define XFAKE_CONTROL_BITS_{name.upper()}_DATA {bits}"]
        off += 8
    off = (off + 0xFF) & ~0xFF
    for name, (width, depth) in arrays.items():
        out += [f"#define XFAKE_CONTROL_ADDR_{name.upper()}_BASE 0x{off:x}",
                f"#define XFAKE_CONTROL_ADDR_{name.upper()}_HIGH 0x{off + depth * width // 8 - 1:x}",
                f"#define XFAKE_CONTROL_WIDTH_{name.upper()} {width}",
                f"#define XFAKE_CONTROL_DEPTH_{name.upper()} {depth}"]
        off += depth * width // 8
    return "\n".join(out) + "\n"


class FakeIP:
    """Registers + an ``on_start`` behaviour; ``.mmio`` is itself, as ``overlay.<ip>.mmio``."""

    def __init__(self, header: str, mem: dict, on_start):
        self.rm, self.mem, self.on_start = parse_hw_header(header), mem, on_start
        self.regs, self.done = {}, False
        self.mmio = self

    def write(self, off, v):
        assert 0 <= v < 1 << 32
        self.regs[off] = v
        if off == self.rm["control"]["ap_ctrl"] and v & AP_START:
            self.on_start(self)
            self.done = True

    def read(self, off):
        if off == self.rm["control"]["ap_ctrl"]:
            d, self.done = self.done, False
            return (AP_DONE | AP_IDLE) if d else AP_IDLE
        return self.regs.get(off, 0)

    def arg(self, name):
        r = self.rm["scalars"][name.upper()]
        v = self.regs.get(r["addr"], 0) | (self.regs.get(r["addr"] + 4, 0) << 32 if r["bits"] > 32 else 0)
        return v - (1 << r["bits"]) if v >> (r["bits"] - 1) & 1 and name not in ("ev", "w", "verdict", "witness", "stats",
                                                                               "grant", "allocated", "outcome") else v

    def array(self, name):
        a = self.rm["arrays"][name.upper()]
        out = []
        for n in range(a["depth"]):
            base = a["base"] + n * a["width"] // 8
            v = self.regs.get(base, 0) | (self.regs.get(base + 4, 0) << 32)
            out.append(v - (1 << 64) if v >> 63 & 1 else v)
        return out

    def buffer(self, name):
        return self.mem[self.arg(name)]


class FakeOverlay:
    pass


def build(c: Contract):
    mem, nxt = {}, [0x1000_0000]

    def alloc(n):
        b = Buf(n, nxt[0])
        mem[nxt[0]] = b
        nxt[0] += 0x10000
        return b

    a, state = c.a, {}
    checker = Checker(c)
    ptrs = dict.fromkeys(("ev", "w", "verdict", "witness", "stats", "grant", "allocated", "outcome"), 64)

    def prefix_mac(g):
        return checker._mac(g.frame, g.epoch, g.dest, g.r_commit, g.members, g.rescue)[:8]

    def side(ip):
        ev = hw.unpack_evidence(bytes(ip.buffer("ev")), a)
        dest, r_req = ip.arg("dest"), ip.arg("r_req")
        cand = c.cand(dest)
        p = DestProblem(ev.q[dest], ev.k[cand], c.bias[dest, cand], c.tie_rank[cand])
        sched = ["gap", "level"][ip.arg("scheduler")]
        res = ca_arcs(p, r_req, db=a.DB, sigma=c.sigma, slack=ip.arg("slack"), scheduler=sched,
                      rescue_ok=bool(ip.arg("rescue_ok")))
        w = to_witness(ev.frame, ev.epoch, dest, r_req, res, a.DB, a.RMAX)
        raw = hw.pack_witness(w, a)
        ip.buffer("witness")[:len(raw)] = np.frombuffer(raw, np.uint8)
        raw = hw.pack_stats(res.W, res.WQ, res.tq, res.steps, a)
        ip.buffer("stats")[:len(raw)] = np.frombuffer(raw, np.uint8)

    def check(ip):
        if ip.arg("cmd") == CK_BEGIN:
            checker.begin_frame(ip.arg("frame"), ip.arg("epoch"), ip.array("zB")[:c.ncls], bool(ip.arg("fault")))
            return
        ev = hw.unpack_evidence(bytes(ip.buffer("ev")), a)
        w = hw.unpack_witness(bytes(ip.buffer("w")), a)
        v = checker.check(ev, w)
        if v.grant is not None:                       # the C++ tag is a 64-bit word: 8 bytes of the MAC
            from dataclasses import replace
            v = type(v)(v.ok, v.reason, replace(v.grant, token=v.grant.token[:8]))
        raw = hw.pack_verdict(v, a)
        ip.buffer("verdict")[:len(raw)] = np.frombuffer(raw, np.uint8)

    def gate(ip):
        cmd = ip.arg("cmd")
        if cmd == GT_BEGIN:
            state["gct"] = GCT(lambda g: hmac.compare_digest(g.token, prefix_mac(g)), ip.arg("frame"), ip.arg("epoch"))
        elif cmd == GT_ALLOCATE:
            g = hw.unpack_grant(bytes(ip.buffer("grant")), a)
            ip.buffer("allocated")[0] = int(state["gct"].allocate(g))
        else:
            ev = hw.unpack_evidence(bytes(ip.buffer("ev")), a)
            zB = np.array(ip.array("zB")[:c.ncls], dtype=np.int64)
            out = Gate(c).commit(zB, policy.requests(c, zB), state["gct"], ev, cycles=ip.arg("cycles"),
                                 checker_fault=bool(ip.arg("checker_fault")))
            raw = hw.pack_outcome(out.z, out.c_commit, out.Rhat, out.dz,
                                  (out.adm_ok, out.replay_ok, out.range_ok, out.deadline_ok, out.checker_ok), a)
            ip.buffer("outcome")[:len(raw)] = np.frombuffer(raw, np.uint8)

    zb = {"zB": (64, c.ncls)}
    ov = FakeOverlay()
    ov.accord_sidecar_top_0 = FakeIP(fake_header(dict(dest=32, r_req=32, slack=64, scheduler=32, rescue_ok=32, **ptrs), {}), mem, side)
    ov.accord_checker_top_0 = FakeIP(fake_header(dict(cmd=32, frame=64, epoch=64, fault=32, **ptrs), zb), mem, check)
    ov.accord_gate_top_0 = FakeIP(fake_header(dict(cmd=32, frame=64, epoch=64, cycles=64, checker_fault=32, **ptrs), zb), mem, gate)
    regmaps = {k: getattr(ov, n).rm for k, n in (("sidecar", "accord_sidecar_top_0"), ("checker", "accord_checker_top_0"),
                                                  ("gate", "accord_gate_top_0"))}
    return ov, regmaps, alloc


def frames(seed, n=10):
    c = Contract.random(seed, sigma=(seed % 3) * 2, ncls=10, slack=[-1, 3][seed % 2])
    rng = np.random.default_rng(seed)
    for t in range(n):
        ev = make_ev(c, rng, ["wide", "narrow", "neartie"][t % 3], frame=t + 1, epoch=(t % 4) + 1)
        yield c, ev, rng.integers(-5, 6, c.ncls)


@pytest.mark.parametrize("seed", range(4))
def test_engine_over_fake_ips_equals_the_reference_pipeline(seed):
    tot = dict(commit=0, exit=0, grants=0)
    for t, (c, ev, zB) in enumerate(frames(seed)):
        c.theta_exit = [10**12, 5][seed % 2]
        if seed >= 2:
            request_everything(c)
            c.theta_exit = [10**12, 4][seed % 2]
        ov, regmaps, alloc = build(c)
        eng = PynqEngine(ov, c, regmaps, allocate=alloc)
        ref = reference(c, zB, ev)
        got = drive(eng, c, zB, ev)
        np.testing.assert_array_equal(got.z, ref.z)
        np.testing.assert_array_equal(got.R, ref.R)
        assert got.exit == ref.exit and got.c_commit == ref.c_commit
        if not ref.exit:
            np.testing.assert_array_equal(got.Rhat, ref.Rhat)
            assert got.committed == ref.committed and got.verdicts == ref.verdicts
            assert got.rescued == ref.rescued and got.cycles == ref.cycles
        tot["commit"] += ref.c_commit
        tot["exit"] += int(ref.exit)
        tot["grants"] += len(ref.committed)
    assert tot["commit"] + tot["exit"] > 0


def test_engine_covers_commits_and_refusals():
    commits = refusals = 0
    for seed in range(6):
        for c, ev, zB in frames(seed + 10, 6):
            request_everything(c)
            ov, regmaps, alloc = build(c)
            got = drive(PynqEngine(ov, c, regmaps, allocate=alloc), c, zB, ev)
            commits += got.c_commit
            refusals += sum(v == "refused" for v in got.verdicts.values())
    assert commits > 3 and refusals > 0


def test_a_forged_grant_is_refused_by_the_modelled_gate():
    c = request_everything(Contract.random(7))
    ev = make_ev(c, np.random.default_rng(7), "wide", frame=1, epoch=1)
    zB = np.arange(c.ncls) % 4
    ov, regmaps, alloc = build(c)
    eng = PynqEngine(ov, c, regmaps, allocate=alloc)
    eng.begin(1, 1, zB, False)
    from accord.checker import Grant
    forged = Grant(1, 1, 3, 2, (0, 1), False, b"\x00" * 8)
    assert eng.allocate(forged) is False
    out = eng.commit(zB, ev, checker_fault=False)      # nothing was granted: the Commit adds a zero correction
    np.testing.assert_array_equal(out.z, zB)
    assert out.Rhat.sum() == 0 and out.committed == {} and not np.any(out.dz)
