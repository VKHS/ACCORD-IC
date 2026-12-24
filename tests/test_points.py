"""The points of the paper's breadth: N tokens and a lattice width D other than those of the anchor.

What the kernels know of a pool of up to sixteen candidates is in registers, what they know of a larger one in memories, and a build with
many lattice entries has two units in its trunk. The anchor and with it most tests see the first form only. Here the second one goes
through the same golden vectors and is broken on purpose, and the record of the points simulated as RTL (ledger/rtl_points.json,
hw/path/points.py) is held against the code and against what the paper prints.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from accord import shell, stream as st
from accord.config import ANCHOR, ENVELOPE, envelope
from accord.demo import POINTS, hls_load_contract, hls_point_contract

ROOT = Path(__file__).resolve().parents[1]
HLS = ROOT / "hls"
sys.path.insert(0, str(ROOT))
LEDGER = json.loads((ROOT / "ledger" / "rtl_points.json").read_text(encoding="utf-8"))
PAPER = json.loads((ROOT / "ledger" / "paper_reported.json").read_text(encoding="utf-8"))


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


points = load("points", ROOT / "hw" / "path" / "points.py")


def sh(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, cwd=ROOT, **kw)


def simulate(contract, folder: Path, scale: float, hls: Path = HLS):
    """The C simulation of the kernels and of both IPs for a contract (hls/Makefile, csim-manifest)."""
    (folder / "c.json").write_text(contract.to_json())
    return sh(["make", "--no-print-directory", "-C", hls, "csim-manifest", f"MANIFEST={folder / 'c.json'}", f"BUILD={folder / 'build'}", f"SCALE={scale}"])


# --------------------------------------------------------------------------------------------- what a point is
def test_the_points_are_those_of_the_paper():
    b = PAPER["breadth"]
    assert POINTS == tuple((n, d) for n in b["N"] for d in b["D"]) and len(POINTS) * len(b["tasks"]) == b["codesigned_builds"] == 48
    assert hls_point_contract(ANCHOR.N, ANCHOR.D).digest() == hls_load_contract().digest()
    for n, d in POINTS:
        a = hls_point_contract(n, d).a
        assert (a.N, a.D) == (n, d) and (a.DC, a.DS, a.DM, a.BR, a.BP, a.T_MAX) == (ANCHOR.DC, ANCHOR.DS, ANCHOR.DM, ANCHOR.BR, ANCHOR.BP, ANCHOR.T_MAX)


def test_the_queues_with_an_entry_per_destination_grow_with_the_tokens():
    assert envelope(ANCHOR) == ENVELOPE and (ENVELOPE.q_witness, ENVELOPE.q_gct) == (32, 32)
    assert [(envelope(hls_point_contract(n, 64).a).q_witness, envelope(hls_point_contract(n, 64).a).q_gct) for n in (16, 32, 64, 96)] == \
        [(32, 32), (64, 32), (128, 64), (128, 128)]
    for n, d in POINTS:
        c = hls_point_contract(n, d)
        p, size = shell.parameters(c), st.sizes(c.a, c.ncls)
        assert 2 ** p["AW_WITNESS"] >= (n + 1) * size["witness"]
        assert 2 ** p["AW_EVIDENCE"] >= c.a.NONREUSE * size["evidence"] and 2 ** p["AW_FRAME"] >= 2 * size["frame"]
        assert max(v for k, v in p.items() if k.startswith("AW_")) <= 14                    # the probe shows a level in sixteen bits
        assert p["T_GUARD"] < c.t_max // 3


# --------------------------------------------------------------------------------------------- the kernels
@pytest.fixture(scope="module")
def large(tmp_path_factory):
    """96 tokens of width 128, simulated once: a pool in memories, flags of more than 64 bits, two units in the trunk."""
    folder = tmp_path_factory.mktemp("large")
    r = simulate(hls_point_contract(96, 128), folder, 0.02)
    assert r.returncode == 0 and r.stdout.rstrip().endswith("PASS"), r.stdout[-1500:] + r.stderr[-1500:]
    return folder, r.stdout


def test_96_tokens_match_the_reference_bit_for_bit(large):
    checks, missed = map(int, re.search(r"golden checks: (\d+), mismatches: (\d+)", large[1]).groups())
    assert checks > 400_000 and missed == 0
    assert re.search(r"attack checks: \d+, failures: 0", large[1]) and re.search(r"top-level checks: \d+, failures: 0", large[1])


@pytest.mark.parametrize("n, d", [(32, 256), (64, 64)] if not os.environ.get("ACCORD_FULL_MUTATION") else [p for p in POINTS if p != (96, 128)])
def test_another_point_matches_the_reference_bit_for_bit(tmp_path, n, d):
    r = simulate(hls_point_contract(n, d), tmp_path, 0.02)
    assert r.returncode == 0 and r.stdout.rstrip().endswith("PASS") and "mismatches: 0" in r.stdout, r.stdout[-1500:] + r.stderr[-1500:]


# what only the large form has: (name, file, text, its defect)
MUTANTS = [
    ("flags beyond the 64th fall onto the first ones", "include/accord_types.h", "high |= i < 64 ? 0 : one;", "low |= i < 64 ? 0 : one;"),
    ("bytes behind the last candidate count as planes", "include/accord_types.h", "words[n] & (n == WORDS - 1 ? LAST : 0xFFFFFFFFu)", "words[n]"),
    ("a plane is set for the neighbour", "include/accord_types.h", "const int at = 8 * (j % 4);\n        w[j / 4]", "const int at = 8 * ((j + 1) % 4);\n        w[j / 4]"),
    ("a key never gets past its first plane", "include/accord_certify.h", "(known.of(c) >> 1) | (1 << (DB - 1))", "1 << (DB - 1)"),
    ("planes of the destination before are still known", "include/accord_certify.h", "known.w[n] = 0;", "if (n > 0) known.w[n] = 0;"),
    ("a listed candidate comes without its planes", "include/accord_certify.h", "return c | (known.of(c) << 8);", "return c;"),
    ("the pass over the pool takes the planes of the list", "include/accord_certify.h", "return whole_pool ? mask : entry >> 8;", "return entry >> 8;"),
    ("the checker takes any byte for planes", "src/accord_checker.cpp", "ok = ok & ((p.w[n] & NOT_A_PLANE) == 0);", "ok = ok & true;"),
    ("a claim is sent with a digest that leaves out its planes", "src/accord_producer_top.cpp", "s.write(axis_make(x, false));\n        crc = crc16_word(crc, x);\n    }\n    s.write",
     "s.write(axis_make(x, false));\n    }\n    s.write"),
    ("the second unit of the trunk forms the rows of the first", "include/accord_trunk.h", "trunk_step(DS + (byte ? r : 0), n, x0, x1, c, d);", "trunk_step(byte ? r : 0, n, x0, x1, c, d);"),
    ("the second unit of the trunk stops a row early", "include/accord_trunk.h", "byte = r < DC / 2;", "byte = r < DC / 2 - 1;"),
]
SAMPLE = {"flags beyond the 64th fall onto the first ones", "a listed candidate comes without its planes"}


@pytest.mark.parametrize("name, rel, old, new", MUTANTS if os.environ.get("ACCORD_FULL_MUTATION") else [m for m in MUTANTS if m[0] in SAMPLE])
def test_a_defect_in_the_large_form_is_caught(large, tmp_path, name, rel, old, new):
    work = tmp_path / "hls"
    shutil.copytree(HLS, work)
    text = (work / rel).read_text()
    assert text.count(old) == 1, f"mutation site not found: {old!r}"
    (work / rel).write_text(text.replace(old, new))
    header, golden = next((large[0] / "build").glob("include_*")), next((large[0] / "build").glob("golden_*.txt"))
    exe = tmp_path / "tb"
    sources = [work / "src" / f for f in ("accord_checker.cpp", "accord_gate.cpp", "accord_frame.cpp", "accord_producer_top.cpp", "accord_checker_top.cpp")]
    r = sh(["g++", "-std=c++17", "-O1", "-w", "-DACCORD_ANY_CONTRACT", f"-I{work / 'include'}", f"-I{work / 'sim'}", f"-I{header}", *sources, work / "tb" / "tb_accord.cpp", "-o", exe])
    assert r.returncode == 0, r.stderr
    r = sh([exe, golden])
    assert r.returncode != 0 and not r.stdout.rstrip().endswith("PASS"), f"{name!r} was not noticed"


def test_the_places_of_the_defects_exist():
    for name, rel, old, _ in MUTANTS:
        assert (HLS / rel).read_text().count(old) == 1, name


# --------------------------------------------------------------------------------------------- the record of the RTL
def test_random_frames_are_chosen_to_ask_for_the_papers_load():
    c, want = hls_point_contract(32, 128), points.paper_load(32, 128)
    zB, H = points.frames_like(c, 12, want, tries=3)
    _, counters = load("path_run", ROOT / "hw" / "path" / "run.py").reference(c, zB, H)
    cnt = counters["producer"]
    asked = cnt["req_r1"] + cnt["req_r2"]
    assert cnt["exit"] == 0 and abs(asked / 12 / (0.22 * 32) - 1) < 0.1
    assert abs(100 * cnt["stop_depth"][0] / asked - want["closed_at_q6_pct"]) < 5
    z, h = points.with_exits(c, zB, H, 40, 0.74)
    from accord import policy
    left = [policy.exit_test(c, x) for x in z]
    assert sum(left) == round(0.74 * 40) and np.array_equal(h[[i for i, e in enumerate(left) if not e]], H[:40 - sum(left)])


def test_the_record_belongs_to_these_sources_and_contracts():
    build = load("bambu_build", HLS / "bambu" / "build.py")
    assert LEDGER["sources"] == points.source_digest(build), "the kernels have changed since hw/path/points.py --write ran"
    assert list(LEDGER["points"]) == [points.key(n, d) for n, d in points.SLICES]
    for n, d in points.SLICES:
        r, c = LEDGER["points"][points.key(n, d)], hls_point_contract(n, d)
        assert r["contract"] == c.digest() and r["equals_reference"] and r["paper"] == points.paper_load(n, d)
        assert r["trunk_units"] == (2 if n * d > 8192 else 1)


def test_the_load_of_every_point_is_near_the_papers():
    for (n, _), r in zip(points.SLICES, LEDGER["points"].values()):
        got, want = r["load"], r["paper"]
        assert abs(got["requested_per_frame"] / (0.22 * n) - 1) < 0.05
        assert abs(got["closed_at_q6_pct"] - want["closed_at_q6_pct"]) <= 4
        assert abs(got["planes_per_set"] / (points.PLANES * want["planes_over_anchor"]) - 1) < 0.05


def test_the_cycles_of_the_points_are_consistent():
    p = {k: r["stages"] for k, r in LEDGER["points"].items()}
    trunk = {k: s["trunk"]["mean"] for k, s in p.items()}
    assert abs(trunk["32x128"] / trunk["16x128"] - 2) < 0.02 and abs(trunk["64x128"] / trunk["16x128"] - 4) < 0.04      # token by token
    assert trunk["16x64"] < trunk["16x128"] < trunk["16x256"] and trunk["96x128"] < 1.5 * trunk["64x128"]                 # two units for 96
    for k, r in LEDGER["points"].items():
        every, mixed = r["interval"]["every_frame_with_relations"], r["interval"]["with_the_papers_exits"]
        assert trunk[k] < mixed < every and r["interval"]["exits"] == round(points.STREAM * r["paper"]["exit_pct"] / 100)
        assert r["in_system"]["max"] < ANCHOR.T_MAX - shell.guard(hls_point_contract(*map(int, k.split("x"))))
    synth = json.loads((ROOT / "ledger" / "rtl_synth.json").read_text())
    here, there = LEDGER["points"]["16x128"]["cells"], synth["pl"]["load"]
    assert here["shell"] == synth["shell"]["load"]["total"]
    assert all(here[w] == {k: v for k, v in there["ips"][w].items() if k != "layer"} for w in ("producer", "checker"))


@pytest.mark.skipif(not os.environ.get("ACCORD_FULL_RTL") or not os.environ.get("BAMBU"), reason="ACCORD_FULL_RTL=1 and BAMBU: generates and simulates a point")
def test_a_point_runs_from_its_contract_to_the_record():
    r = sh([sys.executable, "hw/path/points.py", "--only", "32x128", "--no-cells", "--check"])
    assert r.returncode == 0 and "equals ledger/rtl_points.json" in r.stdout, r.stdout + r.stderr
