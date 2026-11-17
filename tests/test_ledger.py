import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT / "ledger" / name).read_text(encoding="utf-8"))


def test_ledgers_are_separate_and_labelled():
    rep, mea = load("paper_reported.json"), load("measured.json")
    assert rep["_meta"]["kind"] == "paper_reported" and mea["_meta"]["kind"] == "measured"
    assert mea["runs"] == []                      # nothing measured with this repository yet


def test_every_table5_row_has_its_counts_and_factors():
    t5 = load("paper_reported.json")["table5"]
    for camp in ("reference_campaign", "optimized_campaign"):
        for r in t5[camp]["controls"]:
            assert len(r["factors"]) == 8 and r["n01"] >= 0 and r["n10"] >= 0
            assert len(r["ci95_pp"]) == 2 and r["ci95_pp"][0] < r["delta_pp"] < r["ci95_pp"][1] or r["delta_pp"] == 0


def test_regenerate_numbers_agrees_with_the_paper():
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "regenerate_numbers.py")],
                         capture_output=True, text=True, cwd=ROOT)
    assert out.returncode == 0, out.stdout[-2000:] + out.stderr[-2000:]
    assert "checks agree with the printed values" in out.stdout and "FAIL" not in out.stdout
