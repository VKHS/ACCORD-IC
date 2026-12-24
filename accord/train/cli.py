"""Command line of the training side.

    python -m accord.train.cli train    --data DIR --out RUN [--seed S] [--sbe-spec FILE] [--resume]
    python -m accord.train.cli bitalloc --data DIR --ckpt RUN/last.pt --out SPEC.json [--budget B]
    python -m accord.train.cli export   --data DIR --ckpt RUN/last.pt --out DIR
    python -m accord.export.cli --qparams DIR/qparams.npz --calib DIR/calib.npz --out contract.json

The paper's five predeclared seeds are not listed in it: ``--seed`` takes any value and
``slurm/train.sbatch`` runs the seeds given in ``ACCORD_SEEDS`` (see docs/ASSUMPTIONS.md).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _loaders(a):
    from .data import make_loaders
    return make_loaders(a.data, a.dataset, batch_size=a.batch_size, heldout=a.heldout, split_file=a.split_file,
                        split_seed=a.split_seed, num_workers=a.workers, download=a.download)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="accord.train.cli", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--data", required=True, help="directory holding (or receiving) the CIFAR files")
        p.add_argument("--dataset", default="cifar100", choices=["cifar10", "cifar100", "digits", "synthetic"],
                       help="digits: the handwritten digits of scikit-learn, minutes on a processor; synthetic: seeded pattern "
                            "images for rehearsing the flow without any data (no meaningful accuracy)")
        p.add_argument("--heldout", type=int, default=12000, help="size of the held-out split")
        p.add_argument("--split-file", default=None, help="recorded split (written on first use)")
        p.add_argument("--split-seed", type=int, default=0)
        p.add_argument("--workers", type=int, default=4)
        p.add_argument("--batch-size", type=int, default=128)
        p.add_argument("--download", action="store_true")

    t = sub.add_parser("train", help="train one seed")
    common(t)
    t.add_argument("--out", required=True)
    t.add_argument("--seed", type=int, default=0)
    t.add_argument("--epochs", type=int, default=360)
    t.add_argument("--sbe-spec", default=None, help="layer layout JSON (output of bitalloc)")
    t.add_argument("--grad-clip", type=float, default=0.0)
    t.add_argument("--device", default=None)
    t.add_argument("--resume", action="store_true")

    b = sub.add_parser("bitalloc", help="sensitivity-aware bit allocation from a trained checkpoint")
    common(b)
    b.add_argument("--ckpt", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--budget", type=float, default=None, help="mean weight bits of the hidden layers")
    b.add_argument("--device", default=None)

    e = sub.add_parser("export", help="integer relation tables and the calibration split from a checkpoint")
    common(e)
    e.add_argument("--ckpt", required=True)
    e.add_argument("--out", required=True)
    e.add_argument("--device", default=None)

    a = ap.parse_args(argv)
    import torch
    from ..model.spec import PAPER_TRAINING, SBESpec, sbe_spec_from_json, sbe_spec_to_json
    from . import loop
    from .data import NUM_CLASSES

    device = a.device or ("cuda" if torch.cuda.is_available() else "cpu")
    train_l, held_l, _ = _loaders(a)
    if a.cmd == "train":
        spec = sbe_spec_from_json(Path(a.sbe_spec).read_text()) if a.sbe_spec else SBESpec(num_classes=NUM_CLASSES[a.dataset])
        # the paper's warm-up is 18 of 360 epochs; a shortened run keeps that proportion
        warmup = max(1, round(a.epochs * PAPER_TRAINING.warmup_epochs / PAPER_TRAINING.epochs))
        cfg = loop.RunConfig(out_dir=a.out, seed=a.seed, epochs=a.epochs, device=device, sbe_spec=spec,
                             batch_size=a.batch_size, grad_clip=a.grad_clip, warmup_epochs=warmup)
        print(json.dumps(loop.train(cfg, train_l, held_l, resume=a.resume)))
    elif a.cmd == "bitalloc":
        ck = torch.load(a.ckpt, map_location=device, weights_only=False)
        net = loop.build_net(ck, SBESpec(), None).to(device)
        omega = loop.layer_sensitivity(net, held_l, torch.device(device))
        new = loop.reallocate(net.sbe.spec, omega, budget=a.budget)
        Path(a.out).write_text(sbe_spec_to_json(new))
        print(json.dumps(dict(sensitivity=omega, w_bits=[s.w_bits for s in new.stages])))
    else:
        print(json.dumps(loop.export_checkpoint(a.ckpt, a.out, held_l, torch.device(device))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
