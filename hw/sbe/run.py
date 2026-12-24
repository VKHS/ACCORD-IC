#!/usr/bin/env python3
"""Run the base engine as RTL and compare every word with the integer model.

    python3 hw/sbe/run.py --frames 3 --pauses           random tables, with pauses on both sides
    python3 hw/sbe/run.py --tables tables.npz
    python3 hw/sbe/run.py --check                       10 and 100 classes, with and without pauses, against ledger/base_engine.json
    python3 hw/sbe/run.py --write                       ... and rewrite it

The lattice and the logits have to be those of ``accord.sbe.forward`` bit for bit. The cycles are counted from the first word
of an image packet: until the lattice is complete, until the logits are out, and between frames.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
RTL = [ROOT / "hw" / "rtl" / f for f in ("accord_axis_fifo.v", "accord_sbe_input.v", "accord_sbe_stage.v", "accord_sbe_sum.v",
                                         "accord_sbe_requant.v", "accord_sbe_head.v")]


def compile_model(gen: Path) -> Path:
    """Verilate the engine in ``gen``; returns the program. It has to run in ``gen``, where the memory files are."""
    obj = gen / "obj"
    if obj.exists():
        shutil.rmtree(obj)
    p = subprocess.run(["verilator", "--cc", "--exe", "--build", "-j", "0", "-O3", "--x-assign", "fast", "--noassert", "-Wno-fatal", "-CFLAGS", "-O2",
                        "--Mdir", str(obj), "--top-module", "accord_sbe", "-o", "model", *map(str, RTL), str(gen / "accord_sbe.v"), str(HERE / "model.cpp")],
                       capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError("verilator failed\n" + (p.stdout + p.stderr)[-3000:])
    return obj / "model"


def simulate(model: Path, gen: Path, t, images: np.ndarray, seed: int = 0) -> dict:
    from accord import sbe
    from accord.config import ANCHOR
    from accord.stream import head_word
    ncls = t.head.shape[0]
    packets = [sbe.image_packet(5 + i, 3, im) for i, im in enumerate(images)]
    data = np.concatenate([[len(images), ncls], *packets]).astype(np.uint32)
    data.tofile(gen / "images.bin")
    p = subprocess.run([str(model), "images.bin", "words.bin", str(seed)], cwd=gen, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"the simulation ended with code {p.returncode}\n{p.stdout[-2000:]}{p.stderr[-2000:]}")
    rec = np.fromfile(gen / "words.bin", dtype=np.uint32).reshape(-1, 4).astype(np.int64)
    words = {s: rec[rec[:, 0] == s] for s in (0, 1, 2)}
    n_img, wrong, rows = len(packets[0]), 0, []
    n_frame = 1 + t.head.shape[1] * 16 // 4 + ncls
    for i, im in enumerate(images):
        H, z = sbe.forward(t, im)
        h = head_word(ANCHOR, 5 + i, 3)
        lat = (H.reshape(-1).astype(np.int8)).view("<u4").astype(np.int64)
        want_base = np.concatenate([[h], z & 0xFFFFFFFF])
        want_frame = np.concatenate([[h], lat, z & 0xFFFFFFFF])
        b, f = words[2][i * (ncls + 1):(i + 1) * (ncls + 1)], words[1][i * n_frame:(i + 1) * n_frame]
        ok = len(b) == ncls + 1 and len(f) == n_frame and (b[:, 2] == want_base).all() and (f[:, 2] == want_frame).all() \
            and b[-1, 3] == 1 and b[:-1, 3].sum() == 0 and f[-1, 3] == 1 and f[:-1, 3].sum() == 0
        wrong += not ok
        start = words[0][i * n_img, 1]
        rows.append(dict(frame=i, equal=bool(ok), arrives=int(start), lattice_begins=int(f[1, 1]) if len(f) > 1 else -1, lattice=int(f[len(lat), 1]) if len(f) > len(lat) else -1,
                         logits=int(b[-1, 1]) if len(b) else -1))
    return dict(frames=len(images), wrong=wrong, rows=rows, extra=len(words[1]) - n_frame * len(images))


def record() -> dict:
    """The engine with 10 classes, those of models/digits, and with the 100 of the paper's data set: three images each, back to
    back, and again with pauses on both sides."""
    from accord.engine import write
    from accord.sbe_random import random_images, random_tables
    out = {}
    for classes in (10, 100):
        t, gen = random_tables(7, classes=classes), ROOT / "build" / f"sbe{classes}"
        plans = write(t, gen, "for a simulation")
        model, images = compile_model(gen), random_images(3, 1007)
        r, paused = simulate(model, gen, t, images), simulate(model, gen, t, images, 11)
        if r["wrong"] or r["extra"] or paused["wrong"] or paused["extra"]:
            raise AssertionError(f"{classes} classes: the RTL and the model differ")
        rows = r["rows"]
        out[str(classes)] = {"images": len(rows), "equal_to_the_model": True, "equal_with_pauses": True, "dense_equivalent_parameters": t.dense_parameters(),
                             "stored_bits_per_parameter": round(t.bits_per_parameter(), 4), "slowest_stage": max(p.cycles for p in plans),
                             "first_lattice_word": rows[0]["lattice_begins"] - rows[0]["arrives"], "logits_ready": rows[0]["logits"] - rows[0]["arrives"],
                             "interval": [b["logits"] - a["logits"] for a, b in zip(rows, rows[1:])]}
        print(f"{classes:3} classes: every word equal; lattice from cycle {out[str(classes)]['first_lattice_word']:,}, logits after {out[str(classes)]['logits_ready']:,}, "
              f"then an image every {out[str(classes)]['interval'][-1]:,}")
    return {"what": "hw/rtl/accord_sbe_*.v with random tables, simulated with Verilator (hw/sbe/run.py)",
            "cycles": "cycles of this RTL: no measurement on a device", "classes": out}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tables", type=Path)
    ap.add_argument("--random", type=int, default=7)
    ap.add_argument("--classes", type=int, default=10)
    ap.add_argument("--frames", type=int, default=3)
    ap.add_argument("--pauses", type=int, nargs="?", const=11, default=0, help="seed of the random pauses")
    ap.add_argument("--gen", type=Path, default=ROOT / "build" / "sbe")
    ap.add_argument("--again", action="store_true", help="use the program compiled before (same tables)")
    ap.add_argument("--check", action="store_true", help="the recorded runs, compared with ledger/base_engine.json")
    ap.add_argument("--write", action="store_true", help="the recorded runs, written to ledger/base_engine.json")
    a = ap.parse_args(argv)
    if a.check or a.write:
        ledger, seen = ROOT / "ledger" / "base_engine.json", record()
        if a.write:
            ledger.write_text(json.dumps(seen, indent=1) + "\n", encoding="utf-8")
            print(f"wrote {ledger.relative_to(ROOT)}")
            return 0
        same = json.loads(ledger.read_text(encoding="utf-8")) == seen
        print("equals ledger/base_engine.json" if same else "differs from ledger/base_engine.json")
        return 0 if same else 1
    from accord import sbe
    from accord.engine import write
    from accord.sbe_random import random_images, random_tables
    t = sbe.SBETables.from_npz(a.tables) if a.tables else random_tables(a.random, classes=a.classes)
    write(t, a.gen, "for a simulation")
    r = simulate(a.gen / "obj" / "model" if a.again else compile_model(a.gen), a.gen, t, random_images(a.frames, a.random + 1000), a.pauses)
    for x in r["rows"]:
        print(f"frame {x['frame']}: arrives at {x['arrives']:7,}; lattice from {x['lattice_begins'] - x['arrives']:7,} to {x['lattice'] - x['arrives']:7,}, "
              f"logits at {x['logits'] - x['arrives']:7,} cycles after that; {'equal' if x['equal'] else 'DIFFERENT'}")
    print(json.dumps({k: r[k] for k in ("frames", "wrong", "extra")}))
    return 1 if r["wrong"] or r["extra"] else 0


if __name__ == "__main__":
    sys.exit(main())
