"""Images with a recorded train / held-out split: CIFAR (torchvision), handwritten digits, a synthetic set.

The paper reports (Sec. 7) accuracy "on a recorded 12k-image train/held-out split" and its paired tests on
the 10,000 CIFAR-100 test images. This module records the split in a JSON file the first time it is made
(a seeded permutation of the training images) and reads it back afterwards, so every seed, the
calibration step and the final evaluation see the same partition. The held-out part is used for model
checks and for fitting the exit threshold, the degree LUT and the output range; the test images are
touched only by the final evaluation. How the paper's 12k split relates to the CIFAR-100 train/test
partition is not stated; docs/ASSUMPTIONS.md records this reading.

``dataset="digits"`` is the demonstration set of this repository: the 1,797 handwritten digits that scikit-learn ships (8 x 8
pixels, from the UCI "Optical Recognition of Handwritten Digits" data, E. Alpaydin and C. Kaynak, CC BY 4.0), enlarged
and put somewhere on a 32 x 32 image among pieces of other digits (``cluttered``), in random colours, with little contrast and
with noise. The digit lies on other tokens in every image, so which tokens belong together depends on the image. It trains on a
processor in minutes, and its images can lie in the repository.

``dataset="synthetic"`` replaces the CIFAR files by seeded images whose class is a visible pattern, so that
the whole flow (training, export, contract, C simulation) can be rehearsed on a machine without the data and
without torchvision. A network trained on it is not the paper's network and its accuracy means nothing.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

NUM_CLASSES = {"cifar10": 10, "cifar100": 100, "synthetic": 100, "digits": 10}
SYNTHETIC_TRAIN, SYNTHETIC_TEST = 1536, 384       # images of the synthetic rehearsal set
DIGITS_TEST = 297                                 # test images of the digits: the last ones of a seeded permutation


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


DIGIT_SIDE = 20                                   # pixels of an enlarged digit


def digits_images() -> tuple[np.ndarray, np.ndarray]:
    """(ink (1797, 20, 20) in 0 .. 1, labels): the 8 x 8 pixels enlarged with linear interpolation between their centres."""
    from sklearn.datasets import load_digits
    d = load_digits()
    x = d.images.astype(np.float64) / 16.0
    at = np.clip((np.arange(DIGIT_SIDE) + 0.5) * 8 / DIGIT_SIDE - 0.5, 0, 7)
    lo = np.minimum(at.astype(int), 6)
    f = at - lo
    x = x[:, lo] * (1 - f)[None, :, None] + x[:, lo + 1] * f[None, :, None]
    x = x[:, :, lo] * (1 - f)[None, None] + x[:, :, lo + 1] * f[None, None]
    return x, d.target.astype(np.int64)


def cluttered(ink: np.ndarray, pieces: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """uint8 images (n, 32, 32, 3) of digits (n, 20, 20), each at a random place among pieces of other digits, and each made harder to
    read by a degree of its own, drawn from 0 to 1: up to six squares of 8 x 8 pixels cut out of ``pieces``; ink of one random
    colour on paper of another, whose contrast per channel falls from 160 to 70 grey levels with the degree; noise with a standard
    deviation of up to 16 grey levels."""
    n, d, c = len(ink), ink.shape[1], 8
    hard = rng.uniform(0, 1, n)
    paper = rng.uniform(30, 225, (n, 3))
    pen = paper + np.where(paper > 128, -1.0, 1.0) * rng.uniform(0.7, 1.0, (n, 3)) * (160 - 90 * hard)[:, None]
    out = np.empty((n, 32, 32, 3))
    for k in range(n):
        g = np.zeros((32, 32))
        for _ in range(int(round(6 * hard[k]))):
            other = pieces[rng.integers(len(pieces))]
            a, b, y, x = *rng.integers(0, d - c + 1, 2), *rng.integers(0, 32 - c + 1, 2)
            g[y:y + c, x:x + c] = np.maximum(g[y:y + c, x:x + c], other[a:a + c, b:b + c])
        y, x = rng.integers(0, 32 - d + 1, 2)
        g[y:y + d, x:x + d] = np.maximum(g[y:y + d, x:x + d], ink[k])
        out[k] = paper[k] + (pen[k] - paper[k]) * g[..., None] + rng.normal(0, 16.0 * hard[k] + 1e-9, (32, 32, 3))
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def digits_parts(split_seed: int, split: dict) -> dict:
    """The training digits, and the held-out and test images, which are composed once, by a recorded seed. The pieces around a digit
    come from training digits everywhere."""
    ink, y = digits_images()
    order = np.random.default_rng(split_seed).permutation(len(ink))              # the last DIGITS_TEST of them are the test images
    rest, test = order[:-DIGITS_TEST], order[-DIGITS_TEST:]
    train, held = rest[np.array(split["train"])], rest[np.array(split["heldout"])]
    fixed = np.random.default_rng([split_seed, 2027])
    return dict(train=(ink[train], y[train]), heldout=(cluttered(ink[held], ink[train], fixed), y[held]),
                test=(cluttered(ink[test], ink[train], fixed), y[test]))


def to_input(images):
    """uint8 images (n, 32, 32, 3) as the network takes them: (n, 3, 32, 32), (pixel - 128) / 128."""
    import torch
    return (torch.as_tensor(np.ascontiguousarray(images)).permute(0, 3, 1, 2).float() - 128.0) / 128.0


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


def make_loaders(root, dataset: str = "cifar100", *, batch_size: int = 128, heldout: int = 12000,
                 split_file=None, split_seed: int = 0, num_workers: int = 4, download: bool = False):
    """(train, heldout, test) DataLoaders. Training images are augmented (random crop with 4 pixels of
    padding, and for CIFAR a horizontal flip); held-out and test images are only brought into the input format."""
    import torch
    from torch.utils.data import DataLoader, Subset

    if dataset in ("synthetic", "digits"):
        from torch.utils.data import TensorDataset
        if dataset == "synthetic":
            xtr, ytr = synthetic_images(SYNTHETIC_TRAIN, split_seed)
            xte, yte = synthetic_images(SYNTHETIC_TEST, split_seed + 1)
        else:
            xtr = digits_images()[0][:-DIGITS_TEST]
        heldout = min(heldout, len(xtr) // 4)
        split = record_split(len(xtr), heldout, split_seed,
                             split_file or Path(root) / f"{dataset}_split_{heldout}.json", dataset)

        def tensors(x, y, idx=None):
            if idx is not None:
                x, y = x[np.array(idx)], y[np.array(idx)]
            return TensorDataset(to_input(x), torch.from_numpy(y))

        gen = torch.Generator().manual_seed(split_seed)
        if dataset == "digits":
            parts = digits_parts(split_seed, split)

            class Fresh(torch.utils.data.Dataset):
                """Training digits, on another image every time."""

                def __init__(self, ink, y):
                    self.ink, self.y = ink, y

                def __len__(self):
                    return len(self.y)

                def __getitem__(self, i):
                    rng = np.random.default_rng(int(torch.randint(0, 1 << 62, (1,))))
                    return to_input(cluttered(self.ink[i:i + 1], self.ink, rng))[0], int(self.y[i])

            return (DataLoader(Fresh(*parts["train"]), batch_size=batch_size, shuffle=True, drop_last=True, generator=gen, num_workers=num_workers),
                    DataLoader(tensors(*parts["heldout"]), batch_size=500, shuffle=False),
                    DataLoader(tensors(*parts["test"]), batch_size=500, shuffle=False))
        train_set = tensors(xtr, ytr, split["train"])

        return (DataLoader(train_set, batch_size=batch_size, shuffle=True, drop_last=True, generator=gen),
                DataLoader(tensors(xtr, ytr, split["heldout"]), batch_size=500, shuffle=False),
                DataLoader(tensors(xte, yte), batch_size=500, shuffle=False))

    import torchvision.transforms as T

    cls = _dataset(dataset)
    base = cls(root, train=True, download=download)
    split = record_split(len(base), heldout, split_seed,
                         split_file or Path(root) / f"{dataset}_split_{heldout}.json", dataset)
    norm = T.Lambda(lambda t: t * (255.0 / 128.0) - 1.0)                 # (pixel - 128) / 128
    train_tf = T.Compose([T.RandomCrop(32, padding=4), T.RandomHorizontalFlip(), T.ToTensor(), norm])
    eval_tf = T.Compose([T.ToTensor(), norm])
    train_ds = Subset(cls(root, train=True, transform=train_tf), split["train"])
    held_ds = Subset(cls(root, train=True, transform=eval_tf), split["heldout"])
    test_ds = cls(root, train=False, transform=eval_tf, download=download)
    kw = dict(num_workers=num_workers, pin_memory=torch.cuda.is_available())
    return (DataLoader(train_ds, batch_size=batch_size, shuffle=True, drop_last=True, **kw),
            DataLoader(held_ds, batch_size=500, shuffle=False, **kw),
            DataLoader(test_ds, batch_size=500, shuffle=False, **kw))
