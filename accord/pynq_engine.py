"""``Engine`` (accord/driver.py) over the three IPs on the board, through PYNQ.

Each IP is driven through the AXI4-Lite registers its Vitis HLS driver header defines (parsed by
accord/regmap.py); the evidence, witness, grant, verdict, outcome and statistics records live in contiguous
buffers whose physical addresses are written to the IPs' pointer registers (the records are laid out as
accord/hwlayout.py describes). The cycle count handed to the gate is the contract's functional cycle model
(``cycle_source="model"``) unless a callable returning the cycles since ``begin`` is given, e.g. one reading
a PL timer that the design provides; the paper's PL counters are not specified, so none is assumed.

A Python driver adds host latency to every call: use it for bring-up and equivalence checks against the
reference model, not for latency measurements (docs/HARDWARE.md).

Never run on a board in the environment this was written in. tests/test_pynq_engine.py runs it against a
software model of the three IPs, which checks the register and buffer protocol but not the hardware.
"""
from __future__ import annotations

from typing import Callable

import numpy as np

from . import hwlayout as hw
from .checker import Grant, Verdict
from .contract import Contract
from .evidence import Evidence
from .gate import Outcome
from .regmap import RegMap
from .witness import Witness

CK_BEGIN, CK_CHECK = 0, 1
GT_BEGIN, GT_ALLOCATE, GT_COMMIT = 0, 1, 2
SCHEDULERS = {"gap": 0, "level": 1}
DEFAULT_IPS = dict(sidecar="accord_sidecar_top_0", checker="accord_checker_top_0", gate="accord_gate_top_0")


def pynq_allocate(nbytes: int):
    import pynq
    return pynq.allocate(shape=(nbytes,), dtype=np.uint8)


class PynqEngine:
    def __init__(self, overlay, c: Contract, regmaps: dict, *, ip_names: dict | None = None,
                 allocate: Callable | None = None, timeout_s: float = 1.0,
                 cycle_source: Callable[[], int] | str = "model"):
        names = ip_names or DEFAULT_IPS
        self.c, self.timeout_s = c, timeout_s
        self.ip = {k: RegMap(getattr(overlay, names[k]).mmio, regmaps[k]) for k in DEFAULT_IPS}
        alloc = allocate or pynq_allocate
        dts = hw.dtypes(c.a, c.ncls)
        self.dt = dts
        self.buf = {n: alloc(dts[n].itemsize) for n in ("Evidence", "Witness", "Grant", "Verdict", "Outcome",
                                                      "SidecarStats")}
        self.buf["flag"] = alloc(8)
        self._cycle_source = cycle_source
        self._cycles = 0
        self._ev_cached = None
        self._grants: dict[int, Grant] = {}

    # ----------------------------------------------------------------------- buffers
    @staticmethod
    def _put(buf, raw: bytes) -> None:
        buf[:len(raw)] = np.frombuffer(raw, dtype=np.uint8)
        buf.flush()

    def _get(self, buf, name: str) -> bytes:
        buf.invalidate()
        return bytes(buf[:self.dt[name].itemsize])

    def _addr(self, name: str) -> int:
        return int(self.buf[name].physical_address)

    def _evidence(self, ev: Evidence) -> None:
        """Write the canonical evidence once per object; a replaced (e.g. corrupted) copy is written again."""
        if self._ev_cached is not ev:
            self._put(self.buf["Evidence"], hw.pack_evidence(ev, self.c.a))
            self._ev_cached = ev

    def _call(self, which: str, args: dict, arrays: dict | None = None) -> None:
        self.ip[which].call(args, arrays, self.timeout_s)

    # ------------------------------------------------------------------------ Engine
    def begin(self, frame, epoch, zB, fault):
        z = [int(x) for x in zB]
        self._cycles, self._ev_cached, self._grants = 0, None, {}
        self._call("checker", dict(cmd=CK_BEGIN, frame=frame, epoch=epoch, fault=int(fault),
                                   ev=self._addr("Evidence"), w=self._addr("Witness"),
                                   verdict=self._addr("Verdict")), {"zB": z})
        self._call("gate", dict(cmd=GT_BEGIN, frame=frame, epoch=epoch, cycles=0, checker_fault=int(fault),
                                grant=self._addr("Grant"), ev=self._addr("Evidence"),
                                allocated=self._addr("flag"), outcome=self._addr("Outcome")), {"zB": z})

    def sidecar(self, ev: Evidence, dest: int, r_req: int, *, slack: int, scheduler: str, rescue_ok: bool) -> Witness:
        self._evidence(ev)
        self._call("sidecar", dict(ev=self._addr("Evidence"), dest=dest, r_req=r_req, slack=slack,
                                   scheduler=SCHEDULERS[scheduler], rescue_ok=int(rescue_ok),
                                   witness=self._addr("Witness"), stats=self._addr("SidecarStats")))
        st = hw.unpack_stats(self._get(self.buf["SidecarStats"], "SidecarStats"), self.c.a)
        self._cycles += self.c.cost_plane * (st["W"] + st["WQ"])
        return hw.unpack_witness(self._get(self.buf["Witness"], "Witness"), self.c.a)

    def check(self, ev: Evidence, w: Witness) -> Verdict:
        self._evidence(ev)
        self._put(self.buf["Witness"], hw.pack_witness(w, self.c.a))
        self._call("checker", dict(cmd=CK_CHECK, frame=ev.frame, epoch=ev.epoch, fault=0,
                                   ev=self._addr("Evidence"), w=self._addr("Witness"),
                                   verdict=self._addr("Verdict")), {"zB": [0] * self.c.ncls})
        self._cycles += self.c.cost_checker
        return hw.unpack_verdict(self._get(self.buf["Verdict"], "Verdict"), self.c.a)

    def allocate(self, grant: Grant) -> bool:
        self._put(self.buf["Grant"], hw.pack_grant(grant, self.c.a))
        self._call("gate", dict(cmd=GT_ALLOCATE, frame=grant.frame, epoch=grant.epoch, cycles=0, checker_fault=0,
                                grant=self._addr("Grant"), ev=self._addr("Evidence"),
                                allocated=self._addr("flag"), outcome=self._addr("Outcome")),
                   {"zB": [0] * self.c.ncls})
        self.buf["flag"].invalidate()
        ok = bool(self.buf["flag"][0])
        self._cycles += self.c.cost_replay * len(grant.members)
        if ok:
            self._grants[grant.dest] = grant
        return ok

    def commit(self, zB, ev: Evidence, *, checker_fault: bool) -> Outcome:
        self._evidence(ev)
        cycles = (self._cycles + self.c.cost_commit if self._cycle_source == "model" else int(self._cycle_source()))
        self._call("gate", dict(cmd=GT_COMMIT, frame=ev.frame, epoch=ev.epoch, cycles=cycles,
                                checker_fault=int(checker_fault), grant=self._addr("Grant"),
                                ev=self._addr("Evidence"), allocated=self._addr("flag"),
                                outcome=self._addr("Outcome")), {"zB": [int(x) for x in zB]})
        self._cycles = cycles
        o = hw.unpack_outcome(self._get(self.buf["Outcome"], "Outcome"), self.c.a, self.c.ncls)
        committed = ({i: tuple(self._grants[i].members) for i in range(self.c.a.N)
                      if o["Rhat"][i] > 0 and i in self._grants} if o["c_commit"] else {})
        return Outcome(z=o["z"], c_commit=o["c_commit"], Rhat=o["Rhat"], committed=committed, dz=o["dz"],
                       adm_ok=o["adm_ok"], replay_ok=o["replay_ok"], range_ok=o["range_ok"],
                       deadline_ok=o["deadline_ok"], checker_ok=o["checker_ok"])

    def cycles(self) -> int:
        return self._cycles
