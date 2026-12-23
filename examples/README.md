# Examples

Small programs to start from. The first two need only NumPy. Run them from the root of the repository after
`pip install -e .`

| Example | What it shows | Needs |
|---|---|---|
| [`certify_and_check.py`](certify_and_check.py) | the library in a few lines: propose a neighbour set from low-bit codes, prove it, have it checked, commit it | – |
| [`fool_the_checker.py`](fool_the_checker.py) | write an attack on the checker as one small function, and see whether anything wrong becomes visible | – |
| [`frame_on_rtl.py`](frame_on_rtl.py) | one frame on the RTL of the whole accelerator, as a timeline in the terminal; `--waves frame.fst` records 900 signals for [Surfer](https://app.surfer-project.org/) or GTKWave | Verilator, g++; zlib1g-dev for the signals |
| [`my_contract.py`](my_contract.py) | a design point of your own, from the contract to the commands that make hardware of it | g++ for `--csim` |

`python -m accord` is a guided tour of one relation transaction, and
[`notebooks/relation_path.ipynb`](../notebooks/relation_path.ipynb) a PS session on the virtual board.
