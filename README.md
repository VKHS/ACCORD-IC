# ACCORD-IC

Contract-checked relation transactions for low-bit dynamic CNN–GNN inference.

This repository is the implementation of the ASP-DAC 2027 paper *ACCORD-IC: Contract-Checked Relation
Transactions for Low-Bit Dynamic CNN–GNN Inference* (A. Khalili Sadaghiani, J. Nunez-Yanez). A dynamic
CNN–GNN selects, for each of N tokens, its Top-R neighbours from reference scores `s_ij = q_iᵀk_j + b_ij` in a
10-bit contract (q10). ACCORD-IC lets an untrusted sidecar propose the neighbour sets from 6-bit codes, reveal
residual bit planes only where a set is not yet certain, and hand a *witness* to an independent checker; only
the checker can mint a grant, and one atomic Commit per frame makes the correction visible or retires the base
logits `z_B`.

The code has four parts that share one frozen contract manifest: an integer reference model of the protocol
(Python), C++ kernels of the three IPs with a bit-exact C simulation against that model, a training and export
path that produces the contract from a trained network, and the PS-side driver and record reduction for a
board. `docs/VERIFICATION.md` states what has been run and what has not.

## Where the paper's parts are

| Paper | Code |
|---|---|
| Contract `C_q10`, RNE and saturation arithmetic | `accord/arith.py`, `accord/contract.py` |
| Bit-plane certification: bounds (Eqs. 4–5), closure (6), pruning (7), `T_cert` (8), Lemmas 1–3, Props. 1–2 | `accord/certify.py`, `accord/theory.py` |
| CA-ARCS (Algorithm 1) and the witness | `accord/certify.py`, `accord/witness.py` |
| Independent checker, sole grant source | `accord/checker.py` |
| GCT, replay, shadow messages (Eq. 3), the single atomic Commit | `accord/gate.py`, `accord/graph_int.py` |
| Omission-bounded 2→1 rescue (Eqs. 12–13) | `accord/rescue.py` |
| Exit test and degree LUT | `accord/policy.py` |
| One frame end to end, fault injection, Theorems 1–2 as tests | `accord/pipeline.py`, `tests/test_pipeline.py` |
| Training (Sec. 7): QAT, bit allocation, six penalties | `accord/model/`, `accord/train/` |
| Contract from a trained model, calibration | `accord/export/` |
| Three IPs as C++17 kernels, C simulation, mutation tests | `hls/`, `contract/gen_contract.py`, `scripts/make_golden.py`, `tests/test_hls_csim.py` |
| PS control, record layouts, register maps, board scripts | `accord/driver.py`, `accord/hwlayout.py`, `accord/regmap.py`, `accord/pynq_engine.py`, `hw/` |
| Statistics: exact McNemar, TOST, zero-event Clopper–Pearson, burst-stratified bootstrap | `accord/stats/` |
| Board-record reduction: rail energy, latency tails, retirement, counter validation | `accord/measure/` |
| Values printed in the paper, their arithmetic, figures | `ledger/`, `scripts/regenerate_numbers.py`, `scripts/make_figures.py` |

`docs/METHOD.md` walks through the protocol and the module boundaries; `docs/ASSUMPTIONS.md` lists every place
where the paper leaves a detail open and this repository chose one.

## Quick start

```bash
pip install -e ".[dev]"            # NumPy, SciPy, pytest
pytest                              # integer reference, statistics, export, C simulation (needs g++)
python scripts/regenerate_numbers.py   # recompute the paper's derived numbers from its inputs
make -C hls csim                    # C simulation of the kernels against the Python reference
pip install -e ".[plots]" && python scripts/make_figures.py
```

Training and export need the `train` extra (PyTorch, Brevitas, QONNX, torchvision) and a GPU for the full
recipe:

```bash
pip install -e ".[train]"
python -m accord.train.cli train --data data/ --download --out runs/seed0 --seed 0      # 360 epochs, batch 128
python -m accord.train.cli export --data data/ --ckpt runs/seed0/last.pt --out runs/seed0/export
python -m accord.export.cli --qparams runs/seed0/export/qparams.npz \
    --calib runs/seed0/export/calib.npz --out runs/seed0/export/contract.json \
    --report runs/seed0/export/contract.report.json
python contract/gen_contract.py --manifest runs/seed0/export/contract.json --out build/accord_contract.h
```

`make test`, `make csim`, `make mutation`, `make numbers` and `make figures` wrap the commands above, and
`make -C hls csim-manifest MANIFEST=contract.json` runs the C simulation for one exported contract.

`slurm/train.sbatch` runs one seed per array task and `slurm/export.sbatch` the export for one seed; both are
driven by environment variables and carry no cluster-specific settings. `accord.train.cli bitalloc` derives a
layer layout from a trained checkpoint. The Vitis HLS flow is `hls/scripts/run_hls.tcl`; the board flow is in
`docs/HARDWARE.md`.

## GNNACC

`gnnacc/` holds a separate accelerator: GNNACC, a Vitis HLS IP that computes one quantised graph layer per call,
`Y = sat32(Q(A) · (Q(X) · Q(W)ᵀ))` with W and the adjacency cached on chip, its Ultra96-V2 PYNQ overlay, the host
driver with a bit-exact model of the IP, and a CIFAR-100 GAT notebook that runs the neighbour aggregation of its
32 attention heads on it. `gnnacc/README.md` is the entry point; `gnnacc/docs/` documents the architecture with
block diagrams, the interface, the notebook and its recorded run, and every change from the uploaded version.
`make gnnacc-test` runs its tests.

## Three kinds of numbers

The repository keeps them apart. `ledger/paper_reported.json` holds values transcribed from the paper;
simulated values are produced under `outputs/` by the code here; `ledger/measured.json` is for board and tool
measurements produced with this repository and is empty until one is recorded. The calibration report written
by `accord.export.cli` is computed on the held-out calibration split and says so; it is not a test result.

## Citation

A. Khalili Sadaghiani and J. Nunez-Yanez, *ACCORD-IC: Contract-Checked Relation Transactions for Low-Bit
Dynamic CNN–GNN Inference*, ASP-DAC 2027, Tokyo, Japan, January 25–28, 2027.
