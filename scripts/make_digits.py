#!/usr/bin/env python3
"""The demonstration network, from a training run to everything the hardware needs (models/digits).

    python -m accord.train.cli train --data data --dataset digits --heldout 300 --out runs/digits --epochs 120 --batch-size 64
    python scripts/make_digits.py --run runs/digits --data data

writes

    models/digits/engine.npz      integer tables of the base engine (accord.export.sbe_tables)
    models/digits/contract.json   the contract: relation path, exit threshold, request rule, fitted on the 300 held-out images
    models/digits/images.npz      the 297 test images with their labels and the base logits of the integer engine
    models/digits/report.json     what was trained, and what the integer engine and the complete accelerator make of the test images
    models/digits/rtl/            the Verilog of the two IPs for this contract, if the open HLS tool is there (docs/OPEN_HLS.md)

The digits are those scikit-learn ships: "Optical Recognition of Handwritten Digits", E. Alpaydin and C. Kaynak, UCI Machine
Learning Repository, CC BY 4.0.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accord import policy, sbe, stream as st  # noqa: E402
from accord.export import sbe_tables  # noqa: E402
from accord.export.calibrate import build_contract  # noqa: E402
from accord.pl import PL  # noqa: E402
from accord.train.data import digits_parts  # noqa: E402

OUT = ROOT / "models" / "digits"


def through_engine(t: sbe.SBETables, images) -> tuple[np.ndarray, np.ndarray]:
    pairs = [sbe.forward(t, im) for im in images]
    return np.stack([h for h, _ in pairs]), np.stack([z for _, z in pairs])


def served(c, H, zB, y) -> dict:
    """The complete accelerator on frames, without a clock: outcomes and accuracy."""
    pl, right, count = PL(c), 0, {"exit": 0, "commit": 0, "base logits": 0}
    changed = helped = hurt = 0
    for f, (h, z, label) in enumerate(zip(H, zB, y)):
        r = st.unpack_out(c.a, pl.frame(st.pack_base(c.a, f, 0, z), st.pack_frame(c.a, f, 0, z, h)))
        count["exit" if r["exit"] else "commit" if r["commit"] else "base logits"] += 1
        before, after = int(np.argmax(z)) == label, int(np.argmax(r["z"])) == label
        right += after
        changed += int(np.argmax(z)) != int(np.argmax(r["z"]))
        helped, hurt = helped + (after and not before), hurt + (before and not after)
    prod = dict(zip(st.PRODUCER_COUNTERS, pl.producer.counters)) if hasattr(st, "PRODUCER_COUNTERS") else {}
    stop = pl.producer.counters[st.PC["stop0"]:st.PC["stop0"] + c.a.DB + 1]
    asked = pl.producer.counters[st.PC["req_r1"]] + pl.producer.counters[st.PC["req_r2"]]
    live = len(y) - count["exit"]
    return dict(prod, frames=len(y), outcomes=count, accuracy_base=round(float((zB.argmax(1) == y).mean()), 4), accuracy=round(right / len(y), 4),
                decisions_changed=changed, corrected=helped, spoiled=hurt, admitted_frames=live,
                requested_destinations=asked, requested_share_of_admitted=round(asked / max(live * c.a.N, 1), 4),
                closed_at_depth=[int(v) for v in stop])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", type=Path, required=True, help="training run (last.pt, log.jsonl)")
    ap.add_argument("--data", type=Path, required=True, help="directory with the recorded split")
    ap.add_argument("--exit-share", type=float, default=0.74, help="part of the held-out frames that exit (the paper's share)")
    ap.add_argument("--shares", type=float, nargs=2, default=(0.17, 0.05), help="requested parts of the destinations of admitted frames at degree 1 "
                                                                               "and 2 (the paper's)")
    ap.add_argument("--no-rtl", action="store_true")
    a = ap.parse_args(argv)
    import torch

    from accord.model.spec import RelationSpec, SBESpec
    from accord.train.loop import build_net
    ck = torch.load(a.run / "last.pt", map_location="cpu", weights_only=False)
    net = build_net(ck, SBESpec(), RelationSpec())
    parts = digits_parts(0, json.loads((a.data / "digits_split_300.json").read_text()))
    t = sbe_tables.tables(net.sbe, "handwritten digits; accord.train.cli, dataset digits")
    equal = sbe_tables.compare(net.sbe, t, np.concatenate([parts["heldout"][0], parts["test"][0]]))
    H, zB = through_engine(t, parts["heldout"][0])
    c, calib = build_contract(net.rel.qparams(), H, zB, parts["heldout"][1], exit_share=a.exit_share, shares=tuple(a.shares))
    Ht, zt = through_engine(t, parts["test"][0])
    OUT.mkdir(parents=True, exist_ok=True)
    t.to_npz(OUT / "engine.npz")
    (OUT / "contract.json").write_text(c.to_json(), encoding="utf-8")
    np.savez_compressed(OUT / "images.npz", images=parts["test"][0], labels=parts["test"][1].astype(np.uint8), logits=zt.astype(np.int32))
    epochs = [json.loads(ln) for ln in (a.run / "log.jsonl").read_text().splitlines()]
    epochs = [e for e in epochs if e["kind"] == "epoch"]
    margins = np.array([policy.winner_rival(z)[2] for z in zt])
    report = dict(
        what="a network for handwritten digits, trained and evaluated by this repository; not the network or the data of the paper",
        training=dict(images=len(parts["train"][1]), epochs=len(epochs), batch=64, seed=int(ck["seed"]), heldout=len(parts["heldout"][1]),
                      heldout_accuracy_float_model=round(epochs[-1]["base_acc"], 4)),
        engine=dict(dense_equivalent_parameters=t.dense_parameters(), stored_bits=t.stored_bits(), bits_per_parameter=round(t.bits_per_parameter(), 4),
                    model_and_tables=equal),
        contract=dict(digest=c.digest(), theta_exit=int(c.theta_exit), out_range=int(c.out_range), calibration=calib),
        heldout=served(c, H, zB, parts["heldout"][1]), test=served(c, Ht, zt, parts["test"][1]),
        test_exit_share=round(float((margins >= c.theta_exit).mean()), 4))
    text = json.dumps(report, indent=1, default=lambda v: v.item())                      # numpy numbers as plain ones
    (OUT / "report.json").write_text(text + "\n", encoding="utf-8")
    print(text)
    if not a.no_rtl:
        cmd = [sys.executable, str(ROOT / "hls" / "bambu" / "build.py"), "--contract", "digits", "--write"]
        return subprocess.run(cmd).returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
