# Revision notes

What was reviewed, what was wrong or missing, what changed, and how each change is checked. The inputs were the
GNNACC drop-in `gnnacc_dropin_robust_v20.zip` (a superset of `gnnacc_transfer20_v19.zip`: the two differ only in
`README_DROPIN.md` and in the Q = 1 handling of `gnnacc_ultra96_sanity.py`) and the PL-18 notebook with its saved
outputs.

## How the files were checked

* **Kernel and testbenches**: compiled with g++ 13.3 against the open-source `ap_int` headers
  (`github.com/Xilinx/HLS_arbitrary_Precision_Types`), for Q = 1, 2, 4, 8, both as C simulation builds them
  (validation passes on) and as C synthesis does (`GNNACC_ENABLE_VALIDATION=0`); also under AddressSanitizer,
  UndefinedBehaviorSanitizer and valgrind.
* **Mutation testing** (`hls/mutation_test.py`): 35 deliberate defects in the kernel (wrong saturation, wrong
  accumulator width, wrong strides, missing checks, …); a testbench set is as good as the share it notices.
* **A second implementation**: `pynq/gnnacc_ref.py` is a NumPy model of every output word and status word.
  `tb_case_runner.cpp` replays binary call sequences through the C++ kernel, and the tests compare both on random
  sequences. `Build(legacy=True)` models the uploaded kernel the same way.
* **Host code** against an emulated overlay (`pynq/gnnacc_emulated.py`) whose IP runs the model; the notebook is
  executed end to end on synthetic data.
* **Build scripts** under stand-in `vivado` and `v++` executables (`tests/gnnacc_fakes/`) that run the real Tcl
  under `tclsh` with stub commands, to test the scripts' decisions, not Vivado.

No Vitis HLS, Vivado or board was available: C synthesis, C/RTL co-simulation, implementation and board runs were
not done (Figure 1).

## Measured on the uploaded files

| Check (uploaded v20 sources) | Result |
|---|---|
| `tb_gnnacc.cpp`, `tb_gnnacc_3layer.cpp`, Q = 1, 2, 4, 8, C simulation build | pass |
| `tb_gnnacc_sweep.cpp` | does not compile (11 errors; first: `'gnnacc' is not a namespace-name`) |
| `gnnacc.hpp` included without `-DGNNACC_Q_BITS` | does not compile (`GNNACC_Q_BITS` not declared) |
| `tb_gnnacc.cpp` built as C synthesis builds the kernel (`GNNACC_ENABLE_VALIDATION=0`) | fails error test 4: expected `ST_ERR_CSR_A_INVALID`, got 0 — so C/RTL co-simulation of this testbench would fail |
| `tb_gnnacc.cpp` with the flags of the shipped `hls_config_q*.cfg` | 5 dense cases, 0 sparse cases run |
| Dense vs sparse X on the same data (281 of 512 inputs zero) | Q = 1: 494 of 512 outputs differ; Q = 2, 4, 8: none |
| Multi-layer testbench: share of next-layer inputs at ±QMAX | 83.4 % (Q = 2), 87.0 % (Q = 4), 82.8 % (Q = 8) |
| ASan + UBSan on the testbenches | no reports from GNNACC code |
| The 35 mutants against the uploaded `tb_gnnacc` + `tb_gnnacc_3layer` | 9 of 33 detected (2 mutants are equivalent) |

## Findings and changes

### HLS kernel and header

| ID | Finding (uploaded) | Consequence | Change | Checked by |
|---|---|---|---|---|
| H1 | The default `GNNACC_Q_BITS = 8` was defined in the `.cpp` after `#include "gnnacc.hpp"`, which uses it | A testbench including only the header failed to compile, or (with `#if` on an undefined macro) silently used another Q | All defaults in the header; `#error` unless Q ∈ {1, 2, 4, 8} | header compiles alone; every TB per Q |
| H2 | `profile_enable` unused; status words 4–7 always 0, although documented as counters | No way to see the IP's work | Iteration counters in words 4–7 with `profile_enable = 1`, flag PROFILE | TB section 2; model equality; `test_gnnacc_tools.py` checks the counters against the iteration model |
| H3 | The loaders iterated over `MAX_F_OUT · MAX_F_IN` (65 536) and `MAX_NODES + 1 + MAX_EDGES` (17 409) whatever the call's sizes | For the notebook's 16 × 16 identity W, 65 536 iterations per head | Loops over `f_out · f_in` and `N + 1 + E` | TBs, mutants, iteration model |
| H4 | The CSR checks (`row_ptr[0] = 0`, monotone, `row_ptr[N] = E`, column range) were compiled out in synthesis | Hardware cached malformed graphs; a testbench test held only in C simulation | Checks fused into the adjacency loader, in both builds; a failure invalidates the cache and returns 5 | TB in synthesis mode; mutants `csr_check_*`, `bad_csr_keeps_cache` |
| H5 | `x_dense`, `W` and the adjacency pointers had to be non-NULL even when the call did not read them | Sparse-X and compute-only calls needed dummy buffers | Only pointers the call reads are checked | TB section 1; driver shim for revision-0 bitstreams |
| H6 | Q = 1 maps 0 to +1, so dense and sparse X differ, an identity W becomes all +1, and adjacency values are bipolar too | Silent semantic differences | Documented in the header, the driver, ARCHITECTURE.md §4; GAT helper refuses Q = 1; the Cora export never stores a 0 at Q = 1 | TB section 4: dense = sparse for Q > 1, each equal to the reference at Q = 1 |
| H7 | Tile loop `LOOP_TRIPCOUNT max = MAX_F_OUT` (it runs at most `MAX_F_OUT / 16` times) | Misleading latency in the report | `max = P_MAX_TILES` | — |
| H8 | `abort_flag` is read only at the start; `debug_level` only gated the C-simulation passes | Easy to over-trust | Documented (behaviour unchanged) | — |
| H9 | Duplicated comment; a comment named `sat32_ap` for `sat32` | — | Corrected | — |
| H10 | X re-read per output tile; projection and aggregation sequential (no `DATAFLOW`); per-node loop restarts | Cycles | Not changed; analysed in ARCHITECTURE.md §7 | — |
| H11 | `status_out` NULL: the status was still written through it | A crash in C simulation; on the board a write to DDR physical address 0 | NULL `status_out` is rejected and nothing is written | TB section 1 with a sentinel-filled output |

### Testbenches, configs and scripts

| ID | Finding (uploaded) | Change | Checked by |
|---|---|---|---|
| T1 | `tb_gnnacc_sweep.cpp` was written for an older interface (namespace, argument order, types); it did not compile, and its quantiser wrapped where the kernel saturates | Ported to the current interface on the shared reference `tb_ref.hpp` | 42 cases × Q × mode pass |
| T2 | `hls_config_sweep_*.cfg` used that testbench, so their C simulation failed (synthesis does not compile the TB, so the overlay builds were unaffected) | Testbench fixed, configs regenerated | `make csim` |
| T3 | Config files disagreed: `part=` before or inside `[hls]` / `[HLS]`, `-std=c++14` missing in some, unused `-DGNNACC_MAX_*` macros | All 21 configs generated from one table (`gen_hls_configs.py`), layout as in the AMD documentation (`part=` before `[hls]`) | `gen_hls_configs.py --check` in the tests |
| T4 | `tb_gnnacc_3layer.cpp`: the buffer swap re-pointed the next layer's input at the current one (correct only because inputs were read before being overwritten); requantisation by bare clamping | Swap fixed; power-of-two shift with rounding; adjacency loaded once; degree bounded to fit `MAX_EDGES` | saturation share 8.4 % / 52 of 646 912 / 3 of 646 912 (Q = 2 / 4 / 8) |
| T5 | READMEs named `v15` zips, two different project folders and absolute paths of one machine | New READMEs with paths relative to the repository | — |
| T6 | `tb_gnnacc.cpp` ran its sparse cases only if `GNNACC_ENABLE_SPARSE_X` was defined, which only the kernel source did | Default in the header; sparse cases always run | TB output |
| T7 | Every testbench size was a multiple of 16, so a partial last tile was never exercised | Tail shapes: f_out = 1, 17, 20, 40, 255 with f_in = 1, 7, 33, 100, 255 and padded strides, padding checked | mutant `last_partial_tile_dropped` |
| T8 | `run_sweep_csim.sh single` used work directories `gnnacc_q<Q>` (the ones holding the synthesised IP for the overlay) and deleted them first | Separate work directories for C simulation | test that the two sets never collide |

The revised testbenches detect all 33 non-equivalent mutants; the uploaded ones 9. Of the 33, 13 target checks that
did not exist before; of the other 20, the uploaded testbenches missed 11: output saturation in both directions, both
accumulator widths, the three strides, the partial last tile, the abort check, the adjacency shape guard and the
priority of the missing-W error.

### Host side

| ID | Finding (uploaded) | Change | Checked by |
|---|---|---|---|
| P1 | `gnnacc_ultra96_sanity.py` imported `GNNACCPynq` (the driver defines `GNNACCDriver`) and called `clear_state(num_nodes=...)`, `load_weights`, `load_adjacency`, `run_dense(..., y_stride=...)`, none of which existed: the script could not run | Rewritten against the driver and the bit-exact model; `--emulate` runs it without a board | `test_gnnacc_driver.py` |
| P2 | Its reference drew values from `[−2^(Q−1), 2^(Q−1) − 1]` and treated them as is, while the kernel saturates symmetrically | −128, −8, −2 would have been reported as mismatches | Reference = `gnnacc_ref` |
| P3 | Three different command lines: README (`--overlay_dir --overlay`), script (`--bit --qbits`), notebook (`--q --edges`) | One command line (`--overlay` kept as an alias); the notebook calls the script in process | test of the documented options |
| P4 | Driver: only `run_dense`; status neither decoded nor checked; `wait()` without a timeout; `profile_enable` default 1 (a no-op then) | `call`, `run_dense`, `run_sparse`, `load`, `clear_state`; status decoded, `GNNACCError` on errors; 10 s timeout; buffer length and width checks before the start; flush and invalidate around the call; revision-0 compatibility | 28 tests on the emulated IP, three register namings |
| P5 | `export_planetoid_cora.py`: the README's `--dataset Cora --fin 256` did not exist; argparse abbreviation turned `--dataset` into `--dataset_root`; a status line printed `{Fin_target}` literally; `np.power(deg, -0.5, where=deg > 0)` without `out=` leaves the masked entries uninitialised (no effect here, as self loops make every degree ≥ 1) | `--dataset`, `--fin` alias, `allow_abbrev=False`, initialised output, `meta.json`, optional raw CSR | `test_gnnacc_tools.py` (dense formula, kernel model accepts the arrays) |
| P6 | `collect_sweep_resources.py`: the README used `--glob '*/csynth.rpt' --csv`, the script read CSVs and wrote `--out` | Reads CSVs or work directories; `--csv` alias | tests |
| P7 | `parse_hls_reports.py` searched for lines (`Top Function :`, `Estimated Fmax :`, `Latency (cycles): min = …`) that the Vitis reports do not contain in that form | Parses `csynth.xml`, falls back to the text tables by their headers | constructed fixtures; to be confirmed on a real report |
| P8 | `extract_from_xsa.sh` assigned the variable `TMPDIR` | Renamed | test with a scratch `TMPDIR` |

New on the host side: `block7_gnnacc.py` (loads and checks the overlay; replaces `block7_gnnacc.txt`),
`gat_pl.py` (the GAT aggregation helper with bit-exact verification), `gnnacc_health.py`, `gnnacc_emulated.py`,
`tools/gnnacc_resources.py`, `tools/notebook_log.py`, `tools/inspect_hwh.py` exit codes and `--json`.

### Overlay build

| ID | Finding (uploaded) | Change | Checked by |
|---|---|---|---|
| O1 | No timing check: `write_bitstream` completes with negative slack | `timing_summary.rpt`, `utilization.rpt`, `timing.json`; setup or hold slack < 0 stops the build before any `.bit` reaches the output folder (`GNNACC_ALLOW_TIMING_FAIL=1` overrides and records it); outputs of an earlier build are removed first | stand-in Vivado: pass, setup fail, hold fail, override |
| O2 | PL clock 100 MHz for an IP scheduled at 10 ns: consistent | Kept; `GNNACC_PL_MHZ` with the configured value logged | — |
| O3 | Six masters through one SmartConnect onto one HPC port | Kept (ARCHITECTURE.md §7) | — |
| O4 | Reset inverted with `util_vector_logic` and fed to `proc_sys_reset`, correct only while `ext_reset_in` is active high (its default) | Polarity set explicitly and read back; an active-low setting stops the build | stand-in Vivado |
| — | `build_overlay.sh` checked the `.hwh` with `grep` | `tools/inspect_hwh.py` (processing system and an address range for `gnnacc_0`), `.xsa` fallback, top-level scripts with paths relative to the repository | stand-in Vivado: top, sub-design and missing handoffs |

### Notebook

The notebook findings N1–N9 and the changes are in [NOTEBOOK.md](NOTEBOOK.md#what-changed-from-pl-18), with the
analysis of the recorded run.

## How the revision is checked

![verification](figures/verification.svg)

*Figure 1. Each layer and what it is compared against. "run": part of this repository's tests; "not run": needs
Vitis HLS, Vivado or the board.*

```bash
make -C gnnacc/hls csim AP_INCLUDE=/path/to/HLS_arbitrary_Precision_Types/include   # 3 TBs × 4 Q × 2 modes
make -C gnnacc/hls sanitize AP_INCLUDE=...                                           # ASan + UBSan
python3 gnnacc/hls/mutation_test.py --ap-include ...                                 # all 35 mutants
GNNACC_AP_INCLUDE=... python3 -m pytest tests/test_gnnacc_*.py                       # everything else
```

Without `GNNACC_AP_INCLUDE` (or `XILINX_HLS`) the C++ tests are skipped and the rest runs.

![mutation results](figures/mutation_results.svg)

*Figure 2. Every kernel mutant of `hls/mutation_test.py` and the first testbench that failed on it, from a recorded
run (`--json`, kept in `docs/figures/data/mutation_results.json`): 33 of 33 counted mutants detected; the two
equivalent by design survive, as their notes in the script explain.*

## Not changed

The datapath of the kernel (tiling, engines, lanes, widths, storage directives, interfaces) is as uploaded, so
the arithmetic of a computing call is the same: the legacy model matches the uploaded kernel and the revised model
matches the revised kernel on every computing call of the random sequences. What changed is control: which
pointers must be non-NULL, the fused checks, the loaders' trip counts, the NULL-status rule and the status words.

## Not carried over

| Uploaded file | Why |
|---|---|
| `pynq/...PL-17-Copy1_GNNACC_Block7.ipynb` | Superseded by PL-18 and by the revised notebook |
| `pynq/block7_gnnacc.txt` | Replaced by `pynq/block7_gnnacc.py` |
| `NOTEBOOK_PATCH_GNNACC.md`, `README_DROPIN.md`, `gnnacc_python_tools/README.md` | Replaced by the READMEs and these documents |
| `gnnacc_transfer20_v19.zip` | Contained in v20 |
