"""The programs a visitor starts with: the tour in the terminal and the scripts of examples/. They run as a user runs them,
in a process of their own, and what they claim is checked."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from accord import rtl, tour
from accord.contract import Contract

ROOT = Path(__file__).resolve().parents[1]
needs_sim = pytest.mark.skipif(bool(rtl.missing()), reason="needs verilator, g++ and make")


def run(*args, timeout=900) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8", NO_COLOR="1")
    return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, encoding="utf-8", timeout=timeout, env=env, cwd=ROOT)


@pytest.mark.parametrize("seed", range(12))
def test_the_tour_says_what_the_model_does(seed):
    lines = []
    found = tour.tour(seed, say=lines.append)
    assert found["same_as_reference"] and found["honest"] == "ok" and found["commit"] == 1 and found["fault_shows_base"]
    assert len(found["refused"]) >= 5 and "ok" not in found["refused"].values()
    text = "\n".join(lines)
    assert "could still win" in text and "must not happen" not in text and "\x1b" not in text
    assert text.count(" leads") == 4                         # two of them before and two after the extra planes


def test_the_tour_runs_as_a_module_and_fits_a_terminal():
    r = run("-m", "accord")
    assert r.returncode == 0, r.stderr
    assert "granted" in r.stdout and r.stdout.count("refused") >= 5
    assert max(map(len, r.stdout.splitlines())) <= 120
    assert tour.Ink(True).good("x") == "\x1b[1;32mx\x1b[0m" and tour.Ink(False).good("x") == "x"


@needs_sim
def test_the_tour_ends_on_the_rtl():
    r = run("-m", "accord", "--rtl")
    assert r.returncode == 0 and "every logit equal" in r.stdout, r.stdout + r.stderr


def test_certify_and_check():
    r = run("examples/certify_and_check.py")
    assert r.returncode == 0, r.stderr
    assert "commit: True" in r.stdout and re.search(r"13 grants, \d+ bit planes read where 10-bit scoring reads 832", r.stdout)


def test_fool_the_checker():
    r = run("examples/fool_the_checker.py", "--frames", 60)
    assert r.returncode == 0 and re.search(r"\d+ neighbour sets committed, 0 of them wrong", r.stdout), r.stdout + r.stderr


def test_an_attack_that_changes_nothing_commits_what_the_reference_gives(tmp_path):
    """The count of wrong sets in the example is not zero because nothing is ever committed."""
    text = (ROOT / "examples" / "fool_the_checker.py").read_text(encoding="utf-8")
    honest = re.sub(r"(def my_attack\(.*?\) -> dict:\n    \"\"\".*?\"\"\"\n)", r"\1    return {}\n", text, flags=re.S)
    assert honest != text
    f = tmp_path / "honest.py"
    f.write_text(honest, encoding="utf-8")
    r = run(f, "--frames", 20)
    got = re.search(r"(\d+) neighbour sets committed, (\d+) of them wrong", r.stdout)
    assert r.returncode == 0 and int(got[1]) > 100 and int(got[2]) == 0, r.stdout + r.stderr


@needs_sim
def test_digit_on_rtl():
    r = run("examples/digit_on_rtl.py")
    assert r.returncode == 0 and "equal to the integer reference, bit for bit: True" in r.stdout and "no relation work" not in r.stdout, r.stdout + r.stderr
    lanes = {ln[:17].strip(): ln[18:] for ln in r.stdout.splitlines() if "\u2588" in ln}
    assert set(lanes) == {"image comes in", "base engine", "lattice leaves it", "trunk", "base logits", "certification", "checker", "replay", "result goes out"}
    assert lanes["trunk"].index("\u2588") < lanes["base logits"].index("\u2588")              # the trunk works while the engine still does


@needs_sim
@pytest.mark.skipif(os.environ.get("ACCORD_FULL_RTL") != "1", reason="builds a second simulation: ACCORD_FULL_RTL=1")
def test_digit_on_rtl_records_its_signals(tmp_path):
    f = tmp_path / "digit.fst"
    r = run("examples/digit_on_rtl.py", "--waves", f)
    if r.returncode and "zlib" in r.stderr:
        pytest.skip("needs zlib1g-dev")
    assert r.returncode == 0 and "bit for bit: True" in r.stdout, r.stdout + r.stderr
    assert f.read_bytes()[:1] == b"\x00" and f.stat().st_size > 100_000               # an FST file begins with a header block


def test_my_contract(tmp_path):
    r = run("examples/my_contract.py", "--out", tmp_path / "my.json")
    assert r.returncode == 0, r.stderr
    c = Contract.from_json((tmp_path / "my.json").read_text())
    assert c.a.N == 8 and c.digest() in r.stdout and json.loads((tmp_path / "my.json").read_text())["anchor"]["DS"] == 8


def test_every_example_is_listed():
    text = (ROOT / "examples" / "README.md").read_text(encoding="utf-8")
    assert {p.name for p in (ROOT / "examples").glob("*.py")} == set(re.findall(r"\]\((\w+\.py)\)", text))
