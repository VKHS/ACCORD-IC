# GNNACC

A Vitis HLS accelerator for one quantised graph layer per call, `Y = sat32(Q(A) · (Q(X) · Q(W)ᵀ))`, with W and
the adjacency cached on chip between calls, built as a PYNQ overlay for the Ultra96-V2 and used by a CIFAR-100
GAT notebook for the neighbour aggregation of its attention heads. It is a separate IP from the ACCORD-IC blocks
in the repository's top-level `hls/`.

![GNNACC on the Ultra96-V2](docs/figures/soc_overlay.svg)

| Document | |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System, IP internals, tiling, control and cache state, numerics, on-chip memory, work per call, limits |
| [docs/INTERFACE.md](docs/INTERFACE.md) | Registers, arguments, buffer layouts, status codes and flags, calling sequence, older bitstreams |
| [docs/NOTEBOOK.md](docs/NOTEBOOK.md) | The CIFAR-100 notebook, its PL path, what changed from PL-18, the recorded PL-18 run |
| [docs/REVISION_NOTES.md](docs/REVISION_NOTES.md) | Every finding in the uploaded files, the change and how it is checked |

Status: the kernel, testbenches, host code, notebook and build scripts are checked in C simulation and software
(below). No C synthesis, co-simulation, implementation or board run has been done with this revision; no
resource, timing or latency number in these documents is a measurement.

![one tile, step by step](docs/film/tile.svg)

*One tile, step by step: 16 lanes multiply and fill a memory, a column per node; then 16 lanes walk along the edges of the graph. A step is one turn of a pipelined loop, a clock at best;
the numbers are those of the bit-exact model `pynq/gnnacc_ref.py`.*

## Layout

```
gnnacc/
├── hls/              kernel (gnnacc.hpp, gnnacc_gcn_qbits_channels.cpp), testbenches, Makefile (g++),
│                     mutation tests, Vitis configs (generated) and run scripts
├── pynq/             driver, bit-exact model, emulated overlay, overlay loader, GAT helper, board health,
│                     sanity script and notebook
├── ultra96_overlay/  Vivado block design and implementation with a timing gate → .bit / .hwh / .xsa
├── notebooks/        CIFAR-100 GAT notebook, its module, the recorded PL-18 log
├── tools/            resource and iteration model, Planetoid export, report and handoff tools, copy scripts
├── docs/             the documents above and figures/make_figures.py
│                     film/make_film.py, which draws the film above
├── RUN_ULTRA96_BUILD_ALL_Q.sh   HLS + overlays for Q = 1, 2, 4, 8
├── RUN_OVERLAY.sh               one overlay
└── FIX_PERMS.sh                 restore executable bits
```

## Quick start

**C simulation without Vitis** (g++ and the open-source `ap_int` headers):

```bash
git clone https://github.com/Xilinx/HLS_arbitrary_Precision_Types ~/hls_ap
make -C gnnacc/hls csim AP_INCLUDE=~/hls_ap/include      # 3 testbenches × Q 1, 2, 4, 8 × C-sim / synthesis mode
GNNACC_AP_INCLUDE=~/hls_ap/include python3 -m pytest tests/test_gnnacc_*.py
```

**Vitis HLS** (from `gnnacc/hls`):

```bash
vitis-run --mode hls --csim --config hls_config_q8.cfg --work_dir gnnacc_csim_q8
./run_sweep_csim.sh single                                 # or multi / sweep
v++ -c --mode hls --config hls_config_sweep_q8.cfg --work_dir gnnacc_q8     # C synthesis + IP
python3 ../tools/parse_hls_reports.py --work_dir gnnacc_q8
```

**Overlay** (Vivado and v++ on PATH):

```bash
bash gnnacc/RUN_OVERLAY.sh 8               # → gnnacc/ultra96_overlay/overlay_out_q8/gnnacc_q8.{bit,hwh,xsa}
bash gnnacc/RUN_ULTRA96_BUILD_ALL_Q.sh     # Q = 1, 2, 4, 8
```

**Board** (PYNQ on the Ultra96-V2):

```bash
WITH_NOTEBOOK=1 gnnacc/tools/scp_overlay_and_driver_to_ultra96.sh gnnacc/ultra96_overlay/overlay_out_q8 \
    xilinx@192.168.3.1 /home/xilinx/jupyter_notebooks/gnnacc_q8
```

then run `gnnacc_ultra96_sanity.ipynb` (IP against the bit-exact model) and `cifar100_gat_gnnacc_pl.ipynb` there.

**Without a board**: `python3 gnnacc/pynq/gnnacc_ultra96_sanity.py --emulate --qbits 8`, and the notebook with
`PL_BACKEND = "emulated"`, `DATA = "synthetic"`.

## Tests

| File | What it checks | Needs |
|---|---|---|
| `tests/test_gnnacc_hls.py` | configs; testbenches for every Q in both build modes; Python model = C++ kernel on random call sequences; kernel mutants | g++, `ap_int.h` |
| `tests/test_gnnacc_driver.py` | driver, GAT helper, sanity script, board health against the emulated IP | NumPy |
| `tests/test_gnnacc_notebook.py` | model and graph code, cache export, the notebook end to end | PyTorch, nbclient |
| `tests/test_gnnacc_tools.py` | resource and iteration model, export, report and handoff parsers, run logs | NumPy |
| `tests/test_gnnacc_overlay_flow.py` | overlay scripts and Tcl under stand-in Vivado / v++ | bash, tclsh, zip |

`make gnnacc-test` (repository root) runs them; tests whose tools are missing are skipped.

## Figures

`python3 gnnacc/docs/figures/make_figures.py` redraws every figure from the source tables, the iteration model and
the recorded log (needs matplotlib).
