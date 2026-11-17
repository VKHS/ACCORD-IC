"""C simulation of the HLS kernels against the Python reference.

The kernels in hls/ are plain C++17. Here they are compiled with g++ for two design points
(the anchor dimensions, and a second contract with other dimensions, sigma = 0, s_msg = 0 and a
20-bit shadow state), run on golden vectors written by scripts/make_golden.py, and attacked by
the testbench. The mutation tests then check that the suite can fail: each mutant is a small
edit of a kernel (a rounding rule, a skipped check, an off-by-one) and must be caught.

Skipped when g++ is not installed. ACCORD_FULL_MUTATION=1 runs every mutant instead of a sample.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HLS = ROOT / "hls"
GEN = ROOT / "contract" / "gen_contract.py"
GOLDEN = ROOT / "scripts" / "make_golden.py"
KINDS = ("test", "stress")
KERNEL_SOURCES = ("accord_checker.cpp", "accord_gate.cpp", "accord_frame.cpp", "accord_sidecar_top.cpp",
                  "accord_checker_top.cpp", "accord_gate_top.cpp")

pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not installed")


def sh(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)


def compile_tb(hls_dir: Path, include_dir: Path, exe: Path, opt: str = "-O2"):
    srcs = [hls_dir / "src" / s for s in KERNEL_SOURCES] + [hls_dir / "tb" / "tb_accord.cpp"]
    return sh(["g++", "-std=c++17", opt, "-Wall", "-Wextra", "-Wno-unknown-pragmas", "-Wno-unused-label", f"-I{hls_dir / 'include'}",
               f"-I{include_dir}", *srcs, "-o", exe])


@pytest.fixture(scope="module")
def csim(tmp_path_factory):
    build = tmp_path_factory.mktemp("csim")
    for kind in KINDS:
        inc = build / f"include_{kind}"
        r = sh([sys.executable, GEN, f"--{kind}-contract", "--out", inc / "accord_contract.h"])
        assert r.returncode == 0, r.stderr
        r = sh([sys.executable, GOLDEN, "--contract", kind, "--out", build / f"golden_{kind}.txt", "--scale", "0.5",
                "--stats", build / f"stats_{kind}.json"])
        assert r.returncode == 0, r.stderr
        r = compile_tb(HLS, inc, build / f"tb_{kind}")
        assert r.returncode == 0, r.stderr
        assert r.stderr == "", f"compiler warnings:\n{r.stderr}"
    return build


def run_tb(build: Path, kind: str):
    return sh([build / f"tb_{kind}", build / f"golden_{kind}.txt"])


@pytest.mark.parametrize("kind", KINDS)
def test_kernels_match_the_python_reference_bit_for_bit(csim, kind):
    r = run_tb(csim, kind)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr
    assert r.stdout.rstrip().endswith("PASS")
    m = re.search(r"golden checks: (\d+), mismatches: (\d+)", r.stdout)
    assert m and int(m.group(2)) == 0
    assert int(m.group(1)) > 50_000          # the comparison really ran over the vectors
    a = re.search(r"attack checks: (\d+), failures: (\d+)", r.stdout)
    assert a and int(a.group(2)) == 0 and int(a.group(1)) > 100
    t = re.search(r"top-level checks: (\d+), failures: (\d+)", r.stdout)
    assert t and int(t.group(2)) == 0 and int(t.group(1)) > 100


@pytest.mark.parametrize("kind", KINDS)
def test_golden_suite_covers_every_outcome(csim, kind):
    st = json.loads((csim / f"stats_{kind}.json").read_text())
    for key, floor in dict(exits=5, commits=30, noncommits=10, rescues=4, refusals=10, range_fail=2,
                           deadline_fail=2, checker_fault=2, replay_fail=4, ties=4, forged=4, trunk=4).items():
        assert st[key] >= floor, (key, st[key])
    reasons = set(st["rejected_reasons"])
    assert reasons >= {"frame", "epoch", "dest", "digest", "request", "rescue_flag", "cardinality", "masks",
                       "closure", "tie_flag", "rescue_predicate"}
    assert st["max_cycles"] > 80_000                # a frame that overruns T_MAX is in the suite


def test_vectors_for_another_contract_are_refused(csim):
    r = sh([csim / "tb_test", csim / "golden_stress.txt"])
    assert r.returncode == 2 and "kernels were built for" in r.stderr


def test_checker_and_gate_share_no_certification_code_with_the_sidecar():
    """The checker is a separate implementation: it must not include the producer's certification
    kernels, and the gate trusts neither of them. Each IP top level pulls in only its own side."""
    inc = re.compile(r'#include\s+"([^"]+)"')

    def deps(sub, f):
        return set(inc.findall((HLS / sub / f).read_text()))
    sidecar_side = {"accord_certify.h"}
    for sub, f in (("include", "accord_checker.h"), ("src", "accord_checker.cpp"), ("src", "accord_checker_top.cpp"),
                   ("include", "accord_gate.h"), ("src", "accord_gate.cpp"), ("src", "accord_gate_top.cpp")):
        assert not deps(sub, f) & sidecar_side, f
    for sub, f in (("include", "accord_gate.h"), ("src", "accord_gate.cpp"), ("src", "accord_gate_top.cpp"),
                   ("include", "accord_certify.h"), ("src", "accord_sidecar_top.cpp")):
        assert "accord_checker.h" not in deps(sub, f), f            # the gate only sees accord_token.h
    for sub, f in (("include", "accord_checker.h"), ("src", "accord_checker.cpp"), ("src", "accord_checker_top.cpp"),
                   ("include", "accord_certify.h"), ("src", "accord_sidecar_top.cpp")):
        assert "accord_gate.h" not in deps(sub, f), f


def test_only_the_checker_translation_unit_can_form_a_grant_tag():
    text = (HLS / "src" / "accord_checker.cpp").read_text()
    assert "kSecret" in text and "tag_of" in text
    for f in list((HLS / "include").glob("*.h")) + [HLS / "src" / "accord_gate.cpp", HLS / "src" / "accord_frame.cpp"]:
        assert "kSecret" not in f.read_text(), f.name


# ------------------------------------------------------------------------------- mutants
# (name, file, old text, new text, contracts on which the mutant must die)
M = "test", "stress"
MUTANTS = [
    ("rne tie-to-even flipped", "include/accord_arith.h", "(rem == half && (q & 1) == 1)", "(rem == half && (q & 1) == 0)", M),
    ("rne_div tie flipped", "include/accord_arith.h", "(twice == n && (q & 1) == 1)", "(twice == n && (q & 1) == 0)", M),
    ("crc shift", "include/accord_arith.h", "(static_cast<u16>(byte) << 8)", "(static_cast<u16>(byte) << 7)", M),
    ("checker skips tie flag", "src/accord_checker.cpp", "if (tie_needed != w.tie_claim) return reject(R_TIE_FLAG);", "", M),
    ("checker skips closure", "src/accord_checker.cpp", "if (!closure(L, U, tie, w.members, w.nmem, tie_needed)) return reject(R_CLOSURE);", "closure(L, U, tie, w.members, w.nmem, tie_needed);", M),
    ("checker skips rescue predicate", "src/accord_checker.cpp", "if (rescue && !budget_.admit(i)) return reject(R_RESCUE_PREDICATE);", "", M),
    ("checker skips digest", "src/accord_checker.cpp", "if (w.digest != witness_digest(w)) return reject(R_DIGEST);", "", M),
    ("checker allows a second verdict per destination", "src/accord_checker.cpp", "|| decided_[w.dest]", "", M),
    ("checker ignores the evidence epoch", "src/accord_checker.cpp", "|| ev.epoch != epoch_ || ev.frame != frame_", "", M),
    ("checker accepts the wrong tie order", "src/accord_checker.cpp", "&& tie[j] < tie[k]) { tie_needed", "&& tie[j] != tie[k]) { tie_needed", M),
    ("gate deadline off by one", "src/accord_gate.cpp", "cycles <= T_MAX", "cycles < T_MAX", M),
    ("gate skips the payload CRC", "src/accord_gate.cpp", "if (ev.row_crc[j] != static_cast<i32>(payload_crc(ev.P[j]))) return 3;", "", M),
    ("gate skips payload ownership", "src/accord_gate.cpp", "if (ev.row_id[j] != j) return 2;", "", M),
    ("gate skips the payload epoch", "src/accord_gate.cpp", "if (ev.row_epoch[j] != epoch) return 1;", "", M),
    ("GCT accepts any tag", "src/accord_gate.cpp", "&& checker_verify_token(g)", "", M),
    ("gate skips RangeOK", "src/accord_gate.cpp", "out.adm_ok && out.replay_ok && out.range_ok &&", "out.adm_ok && out.replay_ok &&", M),
    ("gate skips Adm_C", "src/accord_gate.cpp", "const bool ok = out.adm_ok && out.replay_ok", "const bool ok = out.replay_ok", M),
    ("gate ignores a checker fault", "src/accord_gate.cpp", "&& out.deadline_ok && out.checker_ok", "&& out.deadline_ok", M),
    ("gap scheduler breaks ties to the last slot", "include/accord_certify.h", "g[c] > g[best])) best = c;", "g[c] >= g[best])) best = c;", M),
    ("q6 proposal ignored", "include/accord_certify.h", "if (W == 0) {", "if (false) {", M),
    ("omission bound loses one unit", "include/accord_rescue.h", "<< S_OUT) + 2", "<< S_OUT) + 1", M),
    ("shadow saturation dropped", "include/accord_graph.h", "out[r] = sat(s[r], SHADOW_BITS);", "out[r] = s[r];", ("stress",)),
    ("ReLU removed", "include/accord_graph.h", "act[r] = pooled > 0 ? pooled : 0;", "act[r] = pooled;", M),
    ("trunk rounds by truncation", "include/accord_trunk.h", "sat(rne_shift(aq, SQ), BR)", "sat(aq >> SQ, BR)", M),
    ("exit test is strict", "include/accord_policy.h", "return m >= THETA_EXIT;", "return m > THETA_EXIT;", M),
    ("rival ties go to the last class", "include/accord_policy.h", "if (c != a && z[c] > z[b]) b = c;", "if (c != a && z[c] >= z[b]) b = c;", M),
    ("checker cycles mis-counted", "src/accord_frame.cpp", "cycles += COST_CHECKER;", "cycles += COST_CHECKER + 1;", M),
    ("replay cycles dropped", "src/accord_frame.cpp", "cycles += static_cast<i64>(COST_REPLAY) * v.grant.nmem;", "", M),
]
# Equivalent in practice, so not listed: the level scheduler's "minimum depth" filter. Over 25 711 level
# steps (random and tie-heavy destinations) the ambiguous candidates were never at different depths.
SAMPLE = {"rne tie-to-even flipped", "checker skips tie flag", "checker accepts the wrong tie order",
          "checker ignores the evidence epoch", "gate deadline off by one", "gate skips the payload CRC",
          "GCT accepts any tag", "omission bound loses one unit", "shadow saturation dropped",
          "exit test is strict", "rival ties go to the last class", "q6 proposal ignored"}


def _selected():
    full = os.environ.get("ACCORD_FULL_MUTATION") == "1"
    return [m for m in MUTANTS if full or m[0] in SAMPLE]


@pytest.mark.parametrize("name,rel,old,new,kinds", _selected(), ids=[m[0] for m in _selected()])
def test_mutant_is_caught(csim, tmp_path, name, rel, old, new, kinds):
    work = tmp_path / "hls"
    shutil.copytree(HLS, work)
    f = work / rel
    src = f.read_text()
    assert src.count(old) >= 1, f"mutation site not found: {old!r}"
    f.write_text(src.replace(old, new, 1))
    for kind in kinds:
        exe = tmp_path / f"tb_{kind}"
        r = compile_tb(work, csim / f"include_{kind}", exe, opt="-O1")
        assert r.returncode == 0, r.stderr
        res = sh([exe, csim / f"golden_{kind}.txt"])
        assert res.returncode == 1 and res.stdout.rstrip().endswith("FAIL"), \
            f"mutant {name!r} survived on the {kind} contract"


def test_mutation_sites_exist_in_the_sources():
    for name, rel, old, _, _ in MUTANTS:
        assert old in (HLS / rel).read_text(), name


# ----------------------------------------------------------------------------- generator
def test_generated_header_is_reproducible_and_checked(tmp_path):
    out = tmp_path / "accord_contract.h"
    assert sh([sys.executable, GEN, "--test-contract", "--out", out]).returncode == 0
    assert sh([sys.executable, GEN, "--test-contract", "--out", out, "--check"]).returncode == 0
    out.write_text(out.read_text() + "// edited\n")
    assert sh([sys.executable, GEN, "--test-contract", "--out", out, "--check"]).returncode == 1


def test_generator_refuses_an_inconsistent_manifest(tmp_path):
    sys.path.insert(0, str(ROOT))
    from accord.demo import hls_test_contract
    d = hls_test_contract().to_dict()
    bad = json.loads(json.dumps(d))
    bad["tie_rank"][1] = bad["tie_rank"][0]                  # not a strict order
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(bad))
    r = sh([sys.executable, GEN, "--manifest", p, "--out", tmp_path / "x.h"])
    assert r.returncode != 0 and "tie_rank" in r.stderr
    bad = json.loads(json.dumps(d))
    bad["lut"][0][0][0] = 3                                  # degree outside {0, 1, 2}
    p.write_text(json.dumps(bad))
    r = sh([sys.executable, GEN, "--manifest", p, "--out", tmp_path / "x.h"])
    assert r.returncode != 0 and "lut" in r.stderr


# ------------------------------------------------------------------- a deployed contract (manifest)
def test_a_manifest_gives_the_same_vectors_and_the_make_target_runs(tmp_path):
    sys.path.insert(0, str(ROOT))
    from accord.demo import hls_test_contract
    manifest = tmp_path / "contract.json"
    manifest.write_text(hls_test_contract().to_json())
    a, b = tmp_path / "builtin.txt", tmp_path / "manifest.txt"
    assert sh([sys.executable, GOLDEN, "--contract", "test", "--out", a, "--scale", "0.2"]).returncode == 0
    assert sh([sys.executable, GOLDEN, "--contract", manifest, "--out", b, "--scale", "0.2"]).returncode == 0
    assert a.read_bytes() == b.read_bytes()                  # the manifest round trip loses nothing
    r = sh([sys.executable, GOLDEN, "--contract", tmp_path / "missing.json", "--out", tmp_path / "c.txt"])
    assert r.returncode != 0 and "manifest" in r.stderr
    if shutil.which("make"):                                  # header from the manifest, vectors, build, run
        r = sh(["make", "--no-print-directory", "-C", HLS, "csim-manifest", f"MANIFEST={manifest}",
                f"BUILD={tmp_path / 'build'}", "SCALE=0.2"])
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr
        assert re.search(r"golden checks: \d+, mismatches: 0", r.stdout) and r.stdout.rstrip().endswith("PASS")
        r = sh(["make", "--no-print-directory", "-C", HLS, "csim-manifest"])
        assert r.returncode == 2 and "usage" in r.stderr
