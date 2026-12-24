#!/usr/bin/env python3
"""Where the blocks of the overlay lie on the chip: from the placement of a build to ledger/pynq_z2_floorplan.json, from which
docs/figures/make_diagrams.py draws.

    python3 hw/pynq_z2/floorplan.py [FOLDER]        a folder with placement.json (default: build/pynq_z2)

The result has two pictures of the chip, a string per row from the top and a character per column of tiles:

    tiles     # two slices, b block RAM, d DSP, . neither
    blocks    p producer IP, c checker IP, s shell, m DMA, g bridge and what is around the PS; a capital where the tile is at
              least half full
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

from build import block_of, database                                         # noqa: E402

LETTER = {"producer IP": "p", "checker IP": "c", "shell": "s", "DMA": "m", "bridge": "g", "around the PS": "g"}
LEDGER = ROOT / "ledger" / "pynq_z2_floorplan.json"
KIND = {"CLBLL": "#", "CLBLM": "#", "BRAM": "b", "DSP": "d"}
TILE = re.compile(r"(CLBLL|CLBLM|BRAM|DSP)_[LR]_X(\d+)Y(\d+)$")


def plan(placement: dict, tiles: list[str]) -> dict:
    chip = {(int(m[2]), int(m[3])): KIND[m[1]] for m in map(TILE.match, tiles) if m}
    columns, rows = max(x for x, _ in chip) + 1, max(y for _, y in chip) + 1
    cells: dict = collections.defaultdict(collections.Counter)
    filled: dict = collections.defaultdict(set)
    for name, at in placement.items():
        m = TILE.match(at["tile"])
        if not m:
            continue
        where = int(m[2]), int(m[3])
        cells[where][LETTER[block_of(name)]] += 1
        filled[where].add((at["site"], at["bel"][0] if m[1].startswith("CLB") else at["bel"], "FF" in at["bel"]))
    picture, blocks = [["."] * columns for _ in range(rows)], [["."] * columns for _ in range(rows)]
    for (x, y), kind in chip.items():
        for up in range(1 if kind == "#" else 5):                            # a memory or a DSP tile is five rows high
            picture[y + up][x] = kind
            if cells[x, y]:
                letter = min(cells[x, y], key=lambda b: (-cells[x, y][b], b))
                full = kind != "#" or max(sum(1 for f in filled[x, y] if f[2] is ff) for ff in (True, False)) >= 4
                blocks[y + up][x] = letter.upper() if full else letter
    text = lambda rows_: ["".join(r) for r in reversed(rows_)]                # noqa: E731
    return {"columns": columns, "rows": rows, "tiles": text(picture), "blocks": text(blocks)}


def main() -> int:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "pynq_z2"
    grid = json.loads((database() / "xc7z020" / "tilegrid.json").read_text())
    res = {"what": "the blocks of the overlay on the XC7Z020, as nextpnr placed them (hw/pynq_z2/floorplan.py)",
           "bitstream": json.loads((ROOT / "ledger" / "pynq_z2.json").read_text())["bitstream"],
           **plan(json.loads((folder / "placement.json").read_text()), list(grid))}
    LEDGER.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {LEDGER.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
