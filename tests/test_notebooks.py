"""notebooks/accelerator.ipynb: the PS notebook runs on the virtual board and prints what is committed.

Needs nbclient and ipykernel (``pip install -e ".[notebook]"``); skipped without them.
"""
from pathlib import Path

import pytest

nbformat = pytest.importorskip("nbformat")
nbclient = pytest.importorskip("nbclient")
pytest.importorskip("ipykernel")
pytest.importorskip("matplotlib")

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = ROOT / "notebooks" / "accelerator.ipynb"


def printed(nb) -> list[str]:
    return ["".join(o["text"] for o in cell.outputs if o.output_type == "stream") for cell in nb.cells if cell.cell_type == "code"]


def test_the_ps_notebook_runs_on_the_virtual_board_and_prints_what_is_committed():
    committed = nbformat.read(NOTEBOOK, as_version=4)
    nbformat.validate(committed)
    want = printed(committed)
    assert sum(bool(t) for t in want) >= 8                       # the committed file carries its outputs
    nb = nbformat.read(NOTEBOOK, as_version=4)
    nbclient.NotebookClient(nb, timeout=300, kernel_name="python3", resources={"metadata": {"path": str(NOTEBOOK.parent)}}).execute()
    assert printed(nb) == want


def test_the_ps_notebook_uses_the_virtual_board_and_says_what_it_does_not_show():
    nb = nbformat.read(NOTEBOOK, as_version=4)
    text = "\n".join(cell.source for cell in nb.cells)
    assert 'BOARD = "virtual"' in text and all(f'BOARD == "{b}"' in text for b in ("rtl", "overlay")) and "Ultra96(" in text
    flat = " ".join(text.split())
    assert "Nothing in this notebook is a measurement" in flat and "it is not a network of the paper" in flat
