"""CIFAR data with a recorded train / held-out split (torchvision).

The paper reports (Sec. 7) accuracy "on a recorded 12k-image train/held-out split" and its paired tests on
the 10,000 CIFAR-100 test images. This module records the split in a JSON file the first time it is made
(a seeded permutation of the training images) and reads it back afterwards, so every seed, the
calibration step and the final evaluation see the same partition. The held-out part is used for model
checks and for fitting the exit threshold, the degree LUT and the output range; the test images are
touched only by the final evaluation. How the paper's 12k split relates to the CIFAR-100 train/test
partition is not stated; docs/ASSUMPTIONS.md records this reading.

``dataset="synthetic"`` replaces the CIFAR files by seeded images whose class is a visible pattern, so that
the whole flow (training, export, contract, C simulation) can be rehearsed on a machine without the data and
without torchvision. A network trained on it is not the paper's network and its accuracy means nothing.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

NUM_CLASSES = {"cifar10": 10, "cifar100": 100, "synthetic": 100}
SYNTHETIC_TRAIN, SYNTHETIC_TEST = 1536, 384       # images of the synthetic rehearsal set


def synthetic_images(n: int, seed: int, classes: int = 100) -> tuple[np.ndarray, np.ndarray]:
    """Seeded uint8 images (n, 32, 32, 3) and labels. Each class has one low-frequency colour pattern;
    an image is its class pattern plus noise, so a classifier can learn the labels."""
    rng = np.random.default_rng([seed, classes])
    yy, xx = np.meshgrid(np.arange(32), np.arange(32), indexing="ij")
    cls = np.random.default_rng(classes)                       # the patterns depend on the class count only
    fx, fy = cls.uniform(0.5, 3.0, (2, classes, 3))
    ph = cls.uniform(0, 2 * np.pi, (classes, 3))
    pattern = np.stack([np.sin(2 * np.pi * (fx[c, :, None, None] * xx / 32 + fy[c, :, None, None] * yy / 32) + ph[c, :, None, None])
                        for c in range(classes)])              # (classes, 3, 32, 32)
    labels = rng.integers(0, classes, n)
    x = 127.5 + 80.0 * pattern[labels] + rng.normal(0, 25.0, (n, 3, 32, 32))
    return np.clip(np.rint(x), 0, 255).astype(np.uint8).transpose(0, 2, 3, 1), labels.astype(np.int64)


def record_split(n_train: int, heldout: int, seed: int, path, dataset: str = "cifar100") -> dict:
    """Draw the held-out indices once (seeded permutation) and record them; an existing file is read back
    and checked, never overwritten."""
    path = Path(path)
    if path.exists():
        rec = json.loads(path.read_text())
        if rec["dataset"] != dataset or rec["n_train"] != n_train or len(rec["heldout"]) != heldout:
            raise ValueError(f"{path} records a different split ({rec['dataset']}, n={rec['n_train']}, "
                             f"heldout={len(rec['heldout'])})")
        return rec
    perm = np.random.default_rng(seed).permutation(n_train)
    rec = dict(dataset=dataset, n_train=n_train, seed=seed,
               heldout=sorted(int(i) for i in perm[:heldout]),
               train=sorted(int(i) for i in perm[heldout:]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec))
    return rec


def _dataset(name: str):
    import torchvision
    return {"cifar10": torchvision.datasets.CIFAR10, "cifar100": torchvision.datasets.CIFAR100}[name]


def channel_stats(images: np.ndarray):
    """Per-channel mean and standard deviation of uint8 images (n, 32, 32, 3), in [0, 1] units."""
    x = images.astype(np.float64) / 255.0
    return tuple(float(v) for v in x.mean((0, 1, 2))), tuple(float(v) for v in x.std((0, 1, 2)))


def make_loaders(root, dataset: str = "cifar100", *, batch_size: int = 128, heldout: int = 12000,
                 split_file=None, split_seed: int = 0, num_workers: int = 4, download: bool = False):
    """(train, heldout, test) DataLoaders. Training images are augmented (random crop with 4 pixels of
    padding, horizontal flip); held-out and test images are only normalized with the statistics of the
    training part of the split."""
    import torch
    from torch.utils.data import DataLoader, Subset

    if dataset == "synthetic":
        from torch.utils.data import TensorDataset
        xtr, ytr = synthetic_images(SYNTHETIC_TRAIN, split_seed)
        xte, yte = synthetic_images(SYNTHETIC_TEST, split_seed + 1)
        heldout = min(heldout, SYNTHETIC_TRAIN // 4)
        split = record_split(len(xtr), heldout, split_seed,
                             split_file or Path(root) / f"synthetic_split_{heldout}.json", dataset)
        mean, std = channel_stats(xtr[np.array(split["train"])])

        def tensors(x, y, idx=None):
            if idx is not None:
                x, y = x[np.array(idx)], y[np.array(idx)]
            t = (torch.from_numpy(x).permute(0, 3, 1, 2).float() / 255.0 - torch.tensor(mean).view(1, 3, 1, 1)) \
                / torch.tensor(std).view(1, 3, 1, 1)
            return TensorDataset(t, torch.from_numpy(y))

        gen = torch.Generator().manual_seed(split_seed)
        return (DataLoader(tensors(xtr, ytr, split["train"]), batch_size=batch_size, shuffle=True, drop_last=True, generator=gen),
                DataLoader(tensors(xtr, ytr, split["heldout"]), batch_size=500, shuffle=False),
                DataLoader(tensors(xte, yte), batch_size=500, shuffle=False))

    import torchvision.transforms as T

    cls = _dataset(dataset)
    base = cls(root, train=True, download=download)
    split = record_split(len(base), heldout, split_seed,
                         split_file or Path(root) / f"{dataset}_split_{heldout}.json", dataset)
    mean, std = channel_stats(base.data[np.array(split["train"])])
    norm = T.Normalize(mean, std)
    train_tf = T.Compose([T.RandomCrop(32, padding=4), T.RandomHorizontalFlip(), T.ToTensor(), norm])
    eval_tf = T.Compose([T.ToTensor(), norm])
    train_ds = Subset(cls(root, train=True, transform=train_tf), split["train"])
    held_ds = Subset(cls(root, train=True, transform=eval_tf), split["heldout"])
    test_ds = cls(root, train=False, transform=eval_tf, download=download)
    kw = dict(num_workers=num_workers, pin_memory=torch.cuda.is_available())
    return (DataLoader(train_ds, batch_size=batch_size, shuffle=True, drop_last=True, **kw),
            DataLoader(held_ds, batch_size=500, shuffle=False, **kw),
            DataLoader(test_ds, batch_size=500, shuffle=False, **kw))
