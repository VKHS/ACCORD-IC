# Examples

Small programs to start from. The first two need only NumPy. Run them from the root of the repository after
`pip install -e .`

| Example | What it shows | Needs |
|---|---|---|
| [`certify_and_check.py`](certify_and_check.py) | the library in a few lines: propose a neighbour set from low-bit codes, prove it, have it checked, commit it | – |
| [`fool_the_checker.py`](fool_the_checker.py) | write an attack on the checker as one small function, and see whether anything wrong becomes visible | – |
| [`digit_on_rtl.py`](digit_on_rtl.py) | a handwritten digit on the RTL of the whole accelerator, image to visible logits, as a timeline in the terminal; `--waves digit.fst` records the signals for [Surfer](https://app.surfer-project.org/) or GTKWave | Verilator, g++; zlib1g-dev for the signals |
| [`my_contract.py`](my_contract.py) | a design point of your own, from the contract to the commands that make hardware of it | g++ for `--csim` |

What happens inside while a digit goes through the RTL, register by register: [docs/clock](../docs/clock/README.md), twelve films and a page where you have the clock.

`python -m accord` is a guided tour of one relation transaction, and
[`notebooks/accelerator.ipynb`](../notebooks/accelerator.ipynb) a PS session: images through the driver, on the integer model, on the RTL or on
the board. A network of your own goes the way of [`models/digits`](../models/digits).
