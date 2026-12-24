# The demonstration network

A network of the paper's architecture, trained by this repository on handwritten digits, so that the hardware has real images to work on. It has
gone the whole way: quantisation-aware training, calibration, contract, integer tables of the base engine, both IPs as Verilog. The accelerator, the
overlay of the Ultra96-V2, the notebook and the examples all run it.

| | |
|---|---|
| Base engine | the paper's layout with 10 classes: 827,912 dense-equivalent parameters at 1.38 stored bits |
| Training | 1,200 images, 120 epochs on a CPU, seed 0; 300 further images for calibration |
| Test | 297 images: 89.6 % right with the base logits, 89.6 % with the relations; 75 % of them exit |
| Relations | 396 requested neighbour sets on the 74 images that do not exit; 78 % of them close with 6 of the 10 bits |

![the digits](../../docs/figures/digits.svg)

**What it is not.** It is not a network of the paper, and it does not show the gain the paper reports: on this small set the relations change the
logits and no decision. The paper's networks were trained on CIFAR-10 and CIFAR-100 for 360 epochs; `accord.train.cli` has that recipe.

| File | Holds |
|---|---|
| `contract.json` | the frozen contract: trunk, relation tables, exit threshold, request rule, tie order, output range |
| `engine.npz` | weights, positions, multipliers and offsets of the base engine as integers |
| `images.npz` | the test images with their labels and the base logits of the integer engine |
| `report.json` | the numbers above and what they rest on |
| `rtl/` | the Verilog of the two IPs for this contract ([docs/OPEN_HLS.md](../../docs/OPEN_HLS.md)); generated, do not edit |

## Making it again

```bash
pip install -e ".[train]"
python -m accord.train.cli train --data data --dataset digits --heldout 300 --out runs/digits --epochs 120 --batch-size 64
python scripts/make_digits.py --run runs/digits --data data          # the files of this folder; the Verilog needs BAMBU
```

For a network of your own the steps are the ones under [Commands](../../README.md#commands) in the front page: train, export, calibrate, tables of the base engine,
Verilog of the two IPs. Two files, `contract.json` and `engine.npz`, are all the hardware needs to know; `hw/ultra96/bringup.py --overlay --network FOLDER --ips FOLDER`
runs them on the simulated overlay and compares every word.

The digits are those scikit-learn ships: *Optical Recognition of Handwritten Digits*, E. Alpaydin and C. Kaynak, UCI Machine Learning Repository,
[doi:10.24432/C50P49](https://doi.org/10.24432/C50P49), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). They were enlarged, placed among
pieces of other digits, coloured and disturbed with noise (`accord/train/data.py`).
