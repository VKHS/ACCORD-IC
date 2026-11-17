"""The records of accord/hwlayout.py against the C++ structs, as laid out by the host compiler."""
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from helpers import honest_witness, make_ev, request_everything

from accord import hwlayout as hw
from accord.checker import Checker, Grant
from accord.config import Anchor
from accord.contract import Contract
from accord.witness import make_witness

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not installed")

CPP = r"""
#include <cstdio>
#include <cstddef>
#include <cstring>
#include "accord_types.h"
#include "accord_gate.h"
#include "accord_top.h"
using namespace accord;
#define F(T, f) std::printf("%s %s %zu %zu\n", #T, #f, offsetof(T, f), sizeof(((T*)0)->f))
int main(int argc, char** argv) {
    F(Evidence, q); F(Evidence, k); F(Evidence, P); F(Evidence, frame); F(Evidence, epoch);
    F(Evidence, row_epoch); F(Evidence, row_id); F(Evidence, row_crc);
    F(Witness, frame); F(Witness, epoch); F(Witness, dest); F(Witness, r_req); F(Witness, r_claim);
    F(Witness, nmem); F(Witness, members); F(Witness, qmask); F(Witness, cmask); F(Witness, tie_claim);
    F(Witness, rescue); F(Witness, digest);
    F(Grant, frame); F(Grant, epoch); F(Grant, dest); F(Grant, r_commit); F(Grant, nmem); F(Grant, members);
    F(Grant, rescue); F(Grant, tag);
    F(Verdict, ok); F(Verdict, reason); F(Verdict, has_grant); F(Verdict, grant);
    F(Outcome, z); F(Outcome, c_commit); F(Outcome, Rhat); F(Outcome, dz); F(Outcome, adm_ok);
    F(Outcome, replay_ok); F(Outcome, range_ok); F(Outcome, deadline_ok); F(Outcome, checker_ok);
    F(SidecarStats, W); F(SidecarStats, WQ); F(SidecarStats, tq); F(SidecarStats, steps);
    std::printf("Evidence sizeof 0 %zu\nWitness sizeof 0 %zu\nGrant sizeof 0 %zu\nVerdict sizeof 0 %zu\n"
                "Outcome sizeof 0 %zu\nSidecarStats sizeof 0 %zu\n", sizeof(Evidence), sizeof(Witness), sizeof(Grant), sizeof(Verdict),
                sizeof(Outcome), sizeof(SidecarStats));
    if (argc > 2) {                       // value-level round trip: read a Witness, write a Verdict
        Witness w; FILE* f = std::fopen(argv[1], "rb"); if (!f || std::fread(&w, sizeof w, 1, f) != 1) return 3;
        std::fclose(f);
        std::printf("WIT %lld %lld %d %d %d %d %d %d %d %d %d %d %d\n", (long long)w.frame, (long long)w.epoch, w.dest,
                    w.r_req, w.r_claim, w.nmem, w.members[0], w.members[1], w.qmask, w.cmask[0], (int)w.tie_claim,
                    (int)w.rescue, (int)w.digest);
        Verdict v; std::memset(&v, 0, sizeof v);
        v.ok = true; v.reason = R_OK; v.has_grant = true;
        v.grant.frame = 7; v.grant.epoch = 3; v.grant.dest = 5; v.grant.r_commit = 2; v.grant.nmem = 2;
        v.grant.members[0] = 9; v.grant.members[1] = 4; v.grant.rescue = true; v.grant.tag = 0x0123456789abcdefULL;
        f = std::fopen(argv[2], "wb"); std::fwrite(&v, sizeof v, 1, f); std::fclose(f);
    }
    return 0;
}
"""


def build(tmp: Path, kind_args):
    inc = tmp / "include"
    r = subprocess.run([sys.executable, str(ROOT / "contract" / "gen_contract.py"), *kind_args, "--out",
                        str(inc / "accord_contract.h")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    (tmp / "offsets.cpp").write_text(CPP)
    exe = tmp / "offsets"
    r = subprocess.run(["g++", "-std=c++17", "-O0", "-Wno-unknown-pragmas", f"-I{ROOT / 'hls' / 'include'}", f"-I{inc}",
                        str(tmp / "offsets.cpp"), str(ROOT / "hls" / "src" / "accord_gate.cpp"),
                        str(ROOT / "hls" / "src" / "accord_checker.cpp"), "-o", str(exe)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return exe


@pytest.mark.parametrize("kind,anchor,ncls", [("--test-contract", None, 100), ("--stress-contract", "stress", 7)])
def test_offsets_and_sizes_match_the_host_compiler(tmp_path, kind, anchor, ncls):
    from accord.demo import CONTRACTS
    c = CONTRACTS["stress" if anchor else "test"]()
    exe = build(tmp_path, [kind])
    lines = subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout.split("\n")
    dts = hw.dtypes(c.a, c.ncls)
    seen = 0
    for ln in lines:
        if not ln or ln.startswith(("WIT", "VER")):
            continue
        typ, field, off, size = ln.split()
        d = hw.describe(dts[typ])[field]
        assert d == (int(off), int(size)), f"{typ}.{field}: python {d}, C++ ({off}, {size})"
        seen += 1
    assert seen == 8 + 12 + 8 + 4 + 9 + 4 + 6


def test_witness_and_verdict_round_trip_through_the_cpp_structs(tmp_path):
    exe = build(tmp_path, ["--test-contract"])
    from accord.demo import CONTRACTS
    c = CONTRACTS["test"]()
    ev = make_ev(c, np.random.default_rng(0), "wide", frame=7, epoch=3)
    _, w = honest_witness(c, ev, 5, 2)
    (tmp_path / "w.bin").write_bytes(hw.pack_witness(w, c.a))
    out = subprocess.run([str(exe), str(tmp_path / "w.bin"), str(tmp_path / "v.bin")], capture_output=True, text=True, check=True)
    wit = next(ln for ln in out.stdout.split("\n") if ln.startswith("WIT")).split()[1:]
    got = [int(x) for x in wit]
    m = list(w.members) + [0, 0]
    assert got == [w.frame, w.epoch, w.dest, w.r_req, w.r_claim, len(w.members), m[0], m[1], w.qmask, w.cmask[0],
                   int(w.tie_claim), int(w.rescue), w.digest]
    assert hw.unpack_witness(hw.pack_witness(w, c.a), c.a) == w
    v = hw.unpack_verdict((tmp_path / "v.bin").read_bytes(), c.a)
    assert v.ok and v.reason == "ok" and v.grant == Grant(7, 3, 5, 2, (9, 4), True, (0x0123456789abcdef).to_bytes(8, "little"))
    assert hw.pack_grant(v.grant, c.a)


def test_pack_rejects_what_does_not_fit():
    c = Contract.random(1)
    w = make_witness(1, 1, 0, 1, r_claim=1, members=(0, 1, 2, 3, 4), qmask=0, cmask=(0,) * c.a.NCAND,
                     tie_claim=False, rescue=False)
    with pytest.raises(ValueError):
        hw.pack_witness(w, c.a)
    with pytest.raises(ValueError):
        hw.pack_grant(Grant(1, 1, 0, 1, (1,), False, b"x" * 32), c.a)


def test_evidence_record_round_trips():
    c = Contract.random(2)
    ev = make_ev(c, np.random.default_rng(1), "wide", frame=3, epoch=2)
    raw = hw.pack_evidence(ev, c.a)
    r = np.frombuffer(raw, dtype=hw.dtypes(c.a)["Evidence"], count=1)[0]
    np.testing.assert_array_equal(r["q"], ev.q)
    np.testing.assert_array_equal(r["P"], ev.P)
    np.testing.assert_array_equal(r["row_crc"], ev.row_crc)
    assert int(r["frame"]) == 3 and int(r["epoch"]) == 2 and len(raw) == hw.dtypes(c.a)["Evidence"].itemsize
