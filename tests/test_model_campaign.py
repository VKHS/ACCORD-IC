"""The seeded C++ campaigns (hls/tb/campaign.cpp) and the Python model studies.

* the smoke campaigns reproduce the "smoke" block of ledger/model_campaign.json count for count, whatever the
  number of shards;
* the recorded campaigns are internally consistent: no event, every bound follows from its n, every injected
  fault is accounted for by exactly one stopping place;
* the campaign is not vacuous: kernels with one safety obligation removed produce events (a sample by default,
  every such mutant with ACCORD_FULL_MUTATION=1);
* the model studies reproduce the "smoke" block of ledger/model_studies.json and hold their invariants.

The C++ parts are skipped when g++ or make is not installed.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from accord.stats.bounds import clopper_pearson_zero_event_ucb

ROOT = Path(__file__).resolve().parents[1]
HLS = ROOT / "hls"
CAMPAIGN = json.loads((ROOT / "ledger" / "model_campaign.json").read_text(encoding="utf-8"))
STUDIES = json.loads((ROOT / "ledger" / "model_studies.json").read_text(encoding="utf-8"))
needs_cxx = pytest.mark.skipif(shutil.which("g++") is None or shutil.which("make") is None, reason="g++ or make not installed")
KERNELS = ("src/accord_checker.cpp", "src/accord_gate.cpp", "src/accord_frame.cpp", "tb/campaign.cpp")

# (mutant, file, original, replacement, campaign mode, frames): each removes one safety obligation
SAFETY_MUTANTS = [
    ("score rounding ties flipped", "include/accord_arith.h", "(rem == half && (q & 1) == 1)", "(rem == half && (q & 1) == 0)", "honest", 6000),
    ("checker skips closure", "src/accord_checker.cpp",
     "if (!closure(L, U, tie, w.members, w.nmem, tie_needed)) return reject(R_CLOSURE);", "closure(L, U, tie, w.members, w.nmem, tie_needed);",
     "attack", 4000),
    ("checker skips the omission predicate", "src/accord_checker.cpp", "if (rescue && !budget_.admit(i)) return reject(R_RESCUE_PREDICATE);", "",
     "attack", 6000),
    ("checker accepts the wrong tie order", "src/accord_checker.cpp", "&& tie[j] < tie[k]) { tie_needed", "&& tie[j] != tie[k]) { tie_needed",
     "attack", 40000),
    ("gate skips the payload CRC", "src/accord_gate.cpp", "if (ev.row_crc[j] != static_cast<i32>(payload_crc(ev.P[j]))) return 3;", "", "attack", 4000),
    ("gate skips payload ownership", "src/accord_gate.cpp", "if (ev.row_id[j] != j) return 2;", "", "attack", 4000),
    ("gate skips the payload epoch", "src/accord_gate.cpp", "if (ev.row_epoch[j] != epoch) return 1;", "", "attack", 4000),
    ("gate skips the payload frame ID", "src/accord_gate.cpp", "if (ev.row_frame[j] != frame) return 4;", "", "attack", 4000),
    ("GCT accepts any tag", "src/accord_gate.cpp", "&& checker_verify_token(g)", "", "attack", 4000),
    ("gate skips RangeOK", "src/accord_gate.cpp", "out.adm_ok && out.replay_ok && out.range_ok &&", "out.adm_ok && out.replay_ok &&", "honest", 2000),
    ("gate ignores a checker fault", "src/accord_gate.cpp", "&& out.deadline_ok && out.checker_ok", "&& out.deadline_ok", "attack", 4000),
]
SAMPLE = {"checker skips closure", "gate skips the payload CRC", "gate skips the payload frame ID", "GCT accepts any tag",
          "gate skips RangeOK"}


def sh(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)


@pytest.fixture(scope="module")
def build(tmp_path_factory):
    b = tmp_path_factory.mktemp("campaign")
    r = sh(["make", "-C", HLS, f"BUILD={b}", f"PYTHON={sys.executable}", "campaign-bin"])
    assert r.returncode == 0, r.stdout + r.stderr
    return b


@needs_cxx
def test_smoke_campaigns_reproduce_the_ledger(build):
    r = sh([sys.executable, ROOT / "scripts" / "run_campaign.py", "--check", "--build", build])
    assert r.returncode == 0, r.stdout + r.stderr
    assert "count for count" in r.stdout


@needs_cxx
def test_totals_do_not_depend_on_the_shards(build):
    sys.path.insert(0, str(ROOT / "scripts"))
    import run_campaign as rc
    for spec in (("test", "honest", 900, 5, -1), ("stress", "attack", 900, 5, -1)):
        one, three = rc.run_one(build, spec, 1), rc.run_one(build, spec, 3)
        assert one == three


@needs_cxx
def test_campaign_program_refuses_bad_arguments(build):
    exe = build / "campaign_test"
    assert sh([exe]).returncode == 2
    assert sh([exe, "honest", "--shard", "3/2"]).returncode == 2
    assert sh([exe, "attack", "--nonsense", "1"]).returncode == 2


def test_recorded_campaigns_have_no_event_and_consistent_bounds():
    alpha = CAMPAIGN["_meta"]["alpha_per_endpoint"]
    for block in ("smoke", "full"):
        for name, res in CAMPAIGN[block].items():
            assert set(res["events"].values()) == {0}, (block, name, res["events"])
            assert res["frames"] == res["exit_frames"] + res["admitted_frames"]
            assert res["requested_destinations"] == res["granted_destinations"] + res["refused_destinations"]
            assert res["requested_destinations"] == res["requested_R1"] + res["requested_R2"]
            assert res["granted_destinations"] <= res["rank_decisions"] <= 2 * res["granted_destinations"]
            for b in res["bounds"].values():
                assert b["events"] == 0 and abs(b["ucb"] - clopper_pearson_zero_event_ucb(b["n"], alpha)) <= 1e-15
            dest = sum(s["destinations"] for g in res["by_regime"].values() for s in g.values())
            assert dest == res["requested_destinations"]
            for g in res["by_regime"].values():
                for s in g.values():
                    assert sum(s["stop_depth"]) == s["destinations"] and s["WQ"] <= s["W"]
    full = CAMPAIGN["full"]
    spec = CAMPAIGN["_meta"]["specs"]
    assert full["honest_test"]["frames"] == spec["honest_test"]["frames"]
    # unlimited slack: every requested destination is granted and no rescue is needed
    for name in ("honest_test", "honest_stress"):
        assert full[name]["refused_destinations"] == 0 and full[name]["rescues"] == 0
    # finite slack exercises refusals and rescues
    assert full["honest_test_slack8"]["rescues"] > 0 and full["honest_test_slack8"]["refused_destinations"] > 0
    assert full["honest_test"]["rank_decisions"] >= 8e7


def test_every_injected_fault_is_stopped_in_exactly_one_place():
    for block in ("smoke", "full"):
        for name in ("attack_test", "attack_stress"):
            res = CAMPAIGN[block][name]
            stops, reasons = res["stops"], res["checker_reasons"]
            assert sum(a["frames"] for a in res["attacks"]) == res["frames"]
            for a in res["attacks"]:
                assert a["escaped"] == 0, a["name"]
                assert sum(a["stopped"]) == a["frames"], a["name"]
                st = dict(zip(stops, a["stopped"]))
                if "checker_reason" in a:                      # a rewritten witness: refused, or granted as a correct claim
                    cr = dict(zip(reasons, a["checker_reason"]))
                    assert sum(a["checker_reason"]) == a["frames"]
                    assert cr["ok"] == st["valid_claim"] and st["checker"] == a["frames"] - cr["ok"]
                    assert st["gct"] == st["replay"] == st["deadline"] == st["checker_fault"] == 0
            if block == "full":
                by = {a["name"]: a for a in res["attacks"]}
                one = {"witness: digest bit flipped": "digest", "witness: member count changed": "cardinality",
                       "witness: requested degree changed": "request", "witness: rescue flag flipped": "rescue_flag",
                       "witness: tie flag flipped": "tie_flag", "witness: mask outside the residual planes": "masks",
                       "witness: other frame": "frame", "witness: other epoch": "epoch"}
                for fault, reason in one.items():              # faults with exactly one possible refusal reason
                    assert dict(zip(reasons, by[fault]["checker_reason"]))[reason] == by[fault]["frames"], fault
                for fault, place in {"gate: forged grant": "gct", "gate: grant with a copied tag": "gct",
                                     "memory: payload byte changed": "replay", "memory: stale row epoch": "replay",
                                     "memory: row owner changed": "replay", "memory: row CRC changed": "replay",
                                     "checker fault raised": "checker_fault", "stall past the deadline": "deadline"}.items():
                    assert dict(zip(stops, by[fault]["stopped"]))[place] == by[fault]["frames"], fault


def _mutants():
    full = os.environ.get("ACCORD_FULL_MUTATION") == "1"
    return [m for m in SAFETY_MUTANTS if full or m[0] in SAMPLE]


@needs_cxx
@pytest.mark.parametrize("name,rel,old,new,mode,frames", _mutants(), ids=[m[0] for m in _mutants()])
def test_campaign_detects_a_kernel_without_one_safety_obligation(build, tmp_path, name, rel, old, new, mode, frames):
    work = tmp_path / "hls"
    shutil.copytree(HLS, work)
    f = work / rel
    src = f.read_text()
    assert src.count(old) >= 1, f"mutation site not found: {old!r}"
    f.write_text(src.replace(old, new, 1))
    exe = tmp_path / "campaign"
    r = sh(["g++", "-std=c++17", "-O1", "-Wno-unknown-pragmas", f"-I{work / 'include'}", f"-I{build / 'include_test'}",
            *[work / k for k in KERNELS], "-o", exe])
    assert r.returncode == 0, r.stderr
    r = sh([exe, mode, "--frames", frames, "--seed", 7])
    res = json.loads(r.stdout)
    assert r.returncode == 1 and sum(res["events"].values()) > 0, f"mutant {name!r} went unnoticed"


def test_mutation_sites_of_the_campaign_exist():
    for name, rel, old, _, _, _ in SAFETY_MUTANTS:
        assert (HLS / rel).read_text().count(old) >= 1, name


def test_model_studies_reproduce_the_ledger_and_hold_their_invariants():
    r = sh([sys.executable, ROOT / "scripts" / "run_studies.py", "--check"])
    assert r.returncode == 0, r.stdout + r.stderr
    for block in ("smoke", "full"):
        s = STUDIES[block]
        g = s["depth_vs_gap"]
        assert g["wrong_identity"] == 0 and g["level"]["above_tcert"] == 0                 # Lemma 3
        assert g["level"]["mean_tstop"] <= g["mean_tcert"]
        for sched in ("gap", "level"):
            assert sum(map(sum, g[sched]["joint_tcert_by_tstop"])) == g["n"]
        for c in s["proposal_width"]["cells"] + s["pool_size"]["cells"]:
            assert c["wrong_identity"] == 0
        for c in s["proposal_width"]["cells"]:
            assert c["floor"] <= c["phi"] <= c["phi_p0_bound"] + 1e-12                         # Corollary 1 (i)
        for m in s["rescue_bound"]["modes"].values():
            assert m["exceed_bound"] == 0 and m["largest_ratio"] <= 1.0                       # Eq. (12) is a bound
            assert sum(m["ratio_hist"]) == m["pairs"]
    full = STUDIES["full"]
    gap, lvl = full["depth_vs_gap"]["gap"], full["depth_vs_gap"]["level"]
    assert gap["mean_W"] < lvl["mean_W"] and gap["mean_tstop"] > lvl["mean_tstop"]          # what the gap scheduler trades
