"""The PS-side control flow (accord/driver.py) against the reference pipeline, frame by frame."""
import numpy as np
import pytest
from helpers import make_ev, request_everything

from accord import policy
from accord.contract import Contract
from accord.driver import SoftEngine, run_frame as drive
from accord.pipeline import run_frame as reference


def frames(seed, n=12):
    c = Contract.random(seed, sigma=(seed % 3) * 2, ncls=10, slack=[-1, 2, 5][seed % 3])
    rng = np.random.default_rng(seed)
    for t in range(n):
        ev = make_ev(c, rng, ["wide", "narrow", "neartie"][t % 3], frame=t + 1, epoch=(t % 4) + 1)
        yield c, ev, rng.integers(-5, 6, c.ncls)


@pytest.mark.parametrize("seed", range(4))
def test_driver_equals_reference_pipeline(seed):
    seen_commit = seen_rescue = seen_exit = seen_refusal = 0
    for c, ev, zB in frames(seed):
        c.theta_exit = [10**12, 6, 3][seed % 3]
        if seed % 2:
            request_everything(c)
            c.theta_exit = 10**12 if seed % 3 == 0 else 5
        ref = reference(c, zB, ev)
        got = drive(SoftEngine(c), c, zB, ev)
        np.testing.assert_array_equal(got.z, ref.z)
        np.testing.assert_array_equal(got.R, ref.R)
        assert got.exit == ref.exit and got.c_commit == ref.c_commit
        if not ref.exit:
            np.testing.assert_array_equal(got.Rhat, ref.Rhat)
            assert got.committed == ref.committed and got.verdicts == ref.verdicts
            assert got.rescued == ref.rescued and got.cycles == ref.cycles
        seen_commit += ref.c_commit
        seen_exit += int(ref.exit)
        seen_rescue += len(ref.rescued)
        seen_refusal += sum(v == "refused" for v in ref.verdicts.values())
    assert seen_commit + seen_exit > 0


def test_driver_covers_commits_rescues_exits_and_refusals():
    tot = dict(commit=0, rescue=0, exit=0, refusal=0, frames=0)
    for seed in range(8):
        for c, ev, zB in frames(seed, 16):
            request_everything(c)
            c.theta_exit = [10**12, 4][seed % 2]
            got = drive(SoftEngine(c), c, zB, ev)
            tot["frames"] += 1
            tot["commit"] += got.c_commit
            tot["rescue"] += len(got.rescued)
            tot["exit"] += int(got.exit)
            tot["refusal"] += sum(v == "refused" for v in got.verdicts.values())
    assert tot["commit"] > 5 and tot["exit"] > 0 and tot["refusal"] > 0, tot


def test_a_checker_fault_retires_the_base_logits():
    c = request_everything(Contract.random(3))
    ev = make_ev(c, np.random.default_rng(3), "wide", frame=1, epoch=1)
    zB = np.arange(c.ncls) % 5
    got = drive(SoftEngine(c), c, zB, ev, checker_fault=True)
    np.testing.assert_array_equal(got.z, zB)
    assert got.c_commit == 0 and not got.exit


def test_a_hostile_driver_cannot_widen_what_the_checker_grants():
    """The driver asks the sidecar for a wrong degree: the checker refuses (reason 'request'), so no grant
    exists for that destination and the frame commits nothing for it."""
    c = request_everything(Contract.random(5))
    ev = make_ev(c, np.random.default_rng(5), "wide", frame=2, epoch=2)
    zB = np.arange(c.ncls) % 4
    eng = SoftEngine(c)
    real = eng.sidecar
    R = policy.requests(c, zB)
    wrong = int(np.nonzero(R == 1)[0][0]) if (R == 1).any() else int(np.nonzero(R == 2)[0][0])

    def hostile(ev_, dest, r_req, **kw):
        return real(ev_, dest, 2 if (dest == wrong and r_req == 1) else 1 if dest == wrong else r_req, **kw)

    eng.sidecar = hostile
    got = drive(eng, c, zB, ev)
    assert got.verdicts[wrong] == "request" and wrong not in got.committed


def test_bringup_comparison_detects_each_kind_of_difference():
    import dataclasses
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("bringup", Path(__file__).resolve().parents[1] / "hw" / "ps" / "bringup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    c, ev, zB = next(frames(1))
    request_everything(c)
    a = drive(SoftEngine(c), c, zB, ev)
    assert mod.compare(a, a) == []
    z2 = a.z.copy()
    z2[0] += 1
    assert mod.compare(a, dataclasses.replace(a, z=z2)) == ["z"]
    assert mod.compare(a, dataclasses.replace(a, verdicts={**a.verdicts, 0: "closure"})) == ["verdicts"]
    assert "committed" in mod.compare(a, dataclasses.replace(a, committed={**a.committed, 99: (1,)}))
