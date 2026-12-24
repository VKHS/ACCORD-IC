"""The page docs/index.html, where a visitor tries to fool the checker in the browser.

The Python it runs (docs/demo/lab.py) is ordinary code of this repository, so its claims are checked here: no lie gets a wrong
neighbour set committed, true claims do get through, and the results the page shows before Python is loaded are the ones
this code gives."""
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGE = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")


def load():
    spec = importlib.util.spec_from_file_location("accord_lab", ROOT / "docs" / "demo" / "lab.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


lab = load()
DATA = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', PAGE, re.S).group(1))


def test_the_page_shows_what_the_code_gives():
    fresh = json.loads(json.dumps(lab.page_data()))
    assert DATA["claims"] == fresh["claims"] and DATA["lies"] == fresh["lies"], "run python3 docs/demo/lab.py --write"
    # the files the browser fetches exist and are enough: the list may only miss modules this process has loaded beside them
    assert set(DATA["modules"]) <= set(fresh["modules"]) and all((ROOT / f).is_file() for f in DATA["modules"])


def test_the_files_the_browser_fetches_are_enough(tmp_path):
    """Import the page's module from a copy that holds only these files, with NumPy and the standard library."""
    import os
    import subprocess
    import sys
    for f in DATA["modules"]:
        to = tmp_path / f.replace("docs/demo/", "")
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_text((ROOT / f).read_text(encoding="utf-8"), encoding="utf-8")
    code = "import json, lab; r = lab.play(lab.LIES[0][1], 5); assert r['wrong'] == 0 and r['changed'] > 20; print('ok', 'scipy' in __import__('sys').modules)"
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"}, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.split() == ["ok", "False"], r.stdout + r.stderr


@pytest.mark.parametrize("name,code", lab.LIES, ids=[n for n, _ in lab.LIES])
def test_no_lie_of_the_page_gets_a_wrong_set_committed(name, code):
    r = lab.play(code, frames=12, seed=29)
    assert "error" not in r and r["wrong"] == 0 and r["changed"] > 50 and sum(r["refused"].values()) >= 0.9 * r["changed"], r


def test_the_truth_gets_through_and_a_broken_function_is_reported():
    r = lab.play("def lie(claim, pool):\n    return {}\n", frames=8)
    assert r["changed"] == 0 and r["granted"] == r["claims"] == r["committed"] > 50 and r["wrong"] == 0 and r["commits"] == 8
    for code, says in (("def lie(claim, pool):\n    return 1 / 0\n", "division by zero (line 2)"), ("def lie(:", "SyntaxError"), ("x = 1", "no function called lie"),
                       ("def lie(claim, pool):\n    return {'member': 1}\n", "no field 'member'")):
        assert says in lab.play(code, frames=2)["error"], code


def test_a_wrong_set_would_be_seen(monkeypatch):
    """The count is not zero because nothing is compared: against a wrong reference every committed set counts as wrong."""
    honest = "def lie(claim, pool):\n    return {}\n"
    assert lab.play(honest, frames=3)["wrong"] == 0
    monkeypatch.setattr(lab, "truth", lambda ev, i, n: {99})
    r = lab.play(honest, frames=3)
    assert r["wrong"] == r["committed"] > 0


def test_a_checker_that_does_not_check_is_found_out(monkeypatch):
    """The lies are real ones: once the closure test is taken out of the checker, wrong sets do get committed and counted."""
    from accord import checker
    assert lab.play(lab.LIES[0][1], frames=6)["wrong"] == 0
    closure = checker.closure
    monkeypatch.setattr(checker, "closure", lambda L, U, tie, members: (True, closure(L, U, tie, members)[1]))
    assert lab.play(lab.LIES[0][1], frames=6)["wrong"] > 0


def test_the_page_loads_nothing_but_pyodide_and_this_repository():
    hosts = set(re.findall(r"https://([\w.-]+)", PAGE))
    assert hosts == {"github.com", "cdn.jsdelivr.net", "raw.githubusercontent.com"}
    assert not re.search(r"<(?:script|link|img|iframe)[^>]+(?:src|href)=", PAGE)
    # the reasons the checker can give all have words on the page
    from accord.stream import REASONS
    why = PAGE[PAGE.index("const WHY = {"):PAGE.index("const n = v")]
    assert set(re.findall(r"^  (\w+):", why, re.M)) == set(REASONS) - {"ok"}
    assert 'id="run"' in PAGE and "prefers-reduced-motion" in PAGE and "prefers-color-scheme: dark" in PAGE
