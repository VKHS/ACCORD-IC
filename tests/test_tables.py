"""docs/TABLES.md is generated from the ledger; the committed file must be what the generator writes.

The optional test reads panels (a) and (c) of the paper's Fig. 5 from its PDF and compares them with the
ledger. It needs the paper's PDF (set ACCORD_PAPER_PDF to its path) and PyMuPDF, and is skipped otherwise.
"""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_tables_document_is_up_to_date():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "make_tables.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_tables_document_marks_reported_and_recomputed_columns():
    text = (ROOT / "docs" / "TABLES.md").read_text(encoding="utf-8")
    assert text.count("## ") == 8
    assert "reported" in text and "recomputed" in text
    # every Table 5 control appears with its discordances
    led = json.loads((ROOT / "ledger" / "paper_reported.json").read_text(encoding="utf-8"))
    for camp in ("reference_campaign", "optimized_campaign"):
        for row in led["table5"][camp]["controls"]:
            assert f"| {row['name']} |" in text
            assert f"| {row['n01']} | {row['n10']} |" in text


def test_fig5_scatter_points_in_the_ledger_match_the_paper_pdf():
    pdf = os.environ.get("ACCORD_PAPER_PDF")
    if not pdf or not pathlib.Path(pdf).is_file():
        pytest.skip("set ACCORD_PAPER_PDF to the paper's PDF to run this comparison")
    pytest.importorskip("fitz")
    spec = importlib.util.spec_from_file_location("read_paper_fig5", ROOT / "scripts" / "read_paper_fig5.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    got = mod.read(pdf)
    led = json.loads((ROOT / "ledger" / "paper_reported.json").read_text(encoding="utf-8"))["breadth"]["fig5"]
    assert got["a_composite_plane"] == led["a_composite_plane"]
    assert got["c_codesigned"] == led["c_codesigned"]
