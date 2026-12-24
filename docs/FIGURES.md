# Figures

Every figure of this repository, what it shows, where its numbers come from and the script that draws it. The
figure numbers are those of the top-level [README](../README.md). Five sources of numbers appear:

* **code**: computed by this repository's code when the figure is drawn (constants, closed forms, layouts, the
  bit-exact models, recorded test runs);
* **paper**: values reported in the paper, read from `ledger/paper_reported.json`;
* **constructed**: a seeded example built to have stated properties;
* **simulated RTL**: recorded runs of the whole relation path as Verilog, both IPs included (`ledger/rtl_path.json`). Their
  cycle counts are those of the generated RTL, not measurements on a device;
* **simulated**: recorded runs of the co-simulation of the RTL shell with models of the two IPs (`ledger/rtl_cosim.json`).
  Their cycle counts follow the assumed timing of the models. **estimate** marks the Yosys cell counts
  (`ledger/rtl_synth.json`), which are not a Vivado result.

None of the figures shows a hardware measurement made with this repository. Block diagrams are hand-written SVG
(text stays text) with a white background, so they read the same on a light or a dark page; every box checks that
its text fits, and the scripts stop instead of drawing a label that spills over.

The picture at the top of the README, [hero.svg](figures/hero.svg), is animated with CSS inside the SVG. Its intervals are those
of the destination `python -m accord` shows (**code**), and the source of each of its four numbers is written under it.
`docs/figures/make_hero.py` draws it and the preview image for links, `.github/social_preview.svg`.

## ACCORD-IC: block diagrams (`docs/figures/make_diagrams.py`)

| Fig. | File | Shows | Numbers |
|---|---|---|---|
| 1 | [system_overview.svg](figures/system_overview.svg) | one frame's relation transaction by trust layer, with the payload buffer in the speculative layer and the module of every block | code (module names) |
| 2 | [frame_sequence.svg](figures/frame_sequence.svg) | one frame through the two IPs and the payload buffer: base packet, frame packet, the frame window, payload rows, evidence, witness records, reads of granted rows, output packet | code; the 74 % exit rate is paper |
| 3 | [checker_obligations.svg](figures/checker_obligations.svg) | the checker's checks in order and the reason code of each | code (reason codes checked against `accord_types.h`) |
| 4 | [gate_commit.svg](figures/gate_commit.svg) | GCT allocation, replay, shadow state and the Commit predicate | code (`T_max` from `accord/config.py`) |
| 5 | [bitplane_split.svg](figures/bitplane_split.svg) | q10 word = q6 code + residual planes; residual intervals; the term budget of Eq. (4) | code (`accord/theory.py`) |
| 6 | [ca_arcs_flow.svg](figures/ca_arcs_flow.svg) | CA-ARCS (Algorithm 1) and its three outcomes | code |
| 9 | [rescue_bound.svg](figures/rescue_bound.svg) | the omission bound of Eq. (12) as composed in `accord/rescue.py`, and who evaluates Eq. (13) | code |
| 10 | [training_export.svg](figures/training_export.svg) | training recipe, penalties, bit allocation and export to the contract | paper (recipe and penalty weights via the ledger) |
| 11 | [contract_flow.svg](figures/contract_flow.svg) | where a contract comes from and what reads it | code |
| 12 | [hw_ips.svg](figures/hw_ips.svg) | the block design of `hw/pl/accord_overlay.tcl` by trust layer: the two HLS IPs, the DMA channels, and the instances of the RTL shell (queues, payload buffer with its two ports, deadline timer, probe) | code (depths in words from `accord.stream.sizes`; depths in packets are paper, Fig. 1) |
| 13 | [record_layouts.svg](figures/record_layouts.svg) | every stream packet and the payload buffer word by word, with the bit fields of the header, the payload-row tags, the witness words and the output flags | code (`accord/stream.py`) |
| 14 | [complete_path.svg](figures/complete_path.svg) | the programmable logic as one RTL module: both generated IPs behind their control registers, the shell, the address decoder, and what plays the PS | simulated RTL (medians of the smoke run); estimate (cells) |
| 19 | [open_flow.svg](figures/open_flow.svg) | from one C++ source to RTL, with the vendor's HLS tool or with an open one, and what the Verilog goes into | code (`hw/gen/manifest.json`); estimate (share of the device) |
| 20 | [zynq_overlay.svg](figures/zynq_overlay.svg) | the overlay of the PYNQ-Z2 from the processor's ports to the relation path, its address map, and what checks it | code (`hw/rtl/accord_zynq.v`, `accord/zynq.py`); simulated RTL (`ledger/zynq_overlay.json`); proofs (`ledger/rtl_formal.json`) |
| 21 | [floorplan.svg](figures/floorplan.svg) | the same overlay on the Zynq-7020 after place and route: which tile holds which trust layer, the cells of each, the clock and the proof of the bitstream | open-tool place and route (`ledger/pynq_z2_floorplan.json`, `ledger/pynq_z2.json`) |
| 22 | [pl_shell.svg](figures/pl_shell.svg) | the RTL shell: its seven instances by group, its ports, the size, cell estimate and proof of each block | code (`accord/shell.py`); estimate (`ledger/rtl_synth.json`, Yosys); proofs (`ledger/rtl_formal.json`) |
| 23 | [deadline_timer.svg](figures/deadline_timer.svg) | the deadline timer: a queue of age counters, what starts and releases one, `expired` for the checker IP and `retired` for the producer IP, the guard band | code (`hw/rtl/accord_deadline_timer.v`; `T_max` from `accord/config.py`, the guard band from `accord/shell.py`) |
| 24 | [layer_cones.svg](figures/layer_cones.svg) | which input groups of the shell are in the cone of influence of which output groups | code (`ledger/rtl_formal.json`, read from the netlist by Yosys) |
| 25 | [cosim_bench.svg](figures/cosim_bench.svg) | the co-simulation bench: what is RTL, what is a model, what a run is compared with, and the four boards of the PS driver | code (the number of runs from `ledger/rtl_cosim.json`) |
| 30 | [word_lengths.svg](figures/word_lengths.svg) | role formats of the paper and the derived width and bound of every accumulator of the relation path | code (`accord/widths.py`, for the contract of the C simulation) |
| 31 | [queues_tails.svg](figures/queues_tails.svg) | queue depth and maximum occupancy per stage, conditional tails, the payload buffer with its guarded path to replay, and LUT ownership, after the paper's Fig. 1 | paper (Fig. 1, Table 4) |
| 32 | [toolflow.svg](figures/toolflow.svg) | the paper's compile-time toolflow (Fig. 3a) and the repository entry point of each step | paper (counts); code (file names) |
| 35 | [request_rule.svg](figures/request_rule.svg) | the request table `L(a, b★, γ, π, τ)` and the tie order by source and coordinate key | code (`accord/contract.py`; keys of the C-simulation contract) |
| 41 | [verification_map.svg](figures/verification_map.svg) | which test or tool checks each claim, the RTL shell included | code (the mutant counts are read from the test files, the proofs and runs from `ledger/rtl_*.json`; for the kernels from `tests/test_hls_csim.py`; the full run is `ACCORD_FULL_MUTATION=1`) |
| 66 | [repo_map.svg](figures/repo_map.svg) | the directories of the repository | code |

## ACCORD-IC: data figures (`scripts/make_figures.py --docs`)

The plotted numbers of each figure are written to [figures/data/](figures/data/) as CSV.

| Fig. | File | Shows | Numbers |
|---|---|---|---|
| 7 | [certification.svg](figures/certification.svg) | low-bit certification, after the paper's Fig. 2 | paper (reach probabilities, stopping depths); constructed (the closure example, seed 95) |
| 8 | [certification_depth.svg](figures/certification_depth.svg) | Γ_t per plane (Lemma 2) and `T_cert` per boundary gap (Eq. 8) | code (`accord/theory.py`); the marked example is paper |
| 15 | [path_frame.svg](figures/path_frame.svg) | one frame on the generated RTL, stage by stage, and its first witness record enlarged | simulated RTL (scenario `smoke`) |
| 16 | [path_budget.svg](figures/path_budget.svg) | cycles per stage of a frame under two loads, against the paper's frame interval; cycles per requested destination | simulated RTL (scenarios `smoke` and `load`); the interval is paper |
| 17 | [path_deadline.svg](figures/path_deadline.svg) | from the expiry of the timer to the last output word, for a deadline in every phase of the service | simulated RTL (scenario `deadline`) |
| 18 | [path_area.svg](figures/path_area.svg) | cells of the whole path by block, as shares of the ZU3EG | estimate (`ledger/rtl_synth.json`, Yosys) |
| 26 | [cosim_frames.svg](figures/cosim_frames.svg) | the first frames of a burst through the shell, cycle by cycle, with the occupancy of its queues | simulated (`ledger/rtl_cosim.json`, scenario `smoke`; assumed IP timing) |
| 27 | [cosim_backpressure.svg](figures/cosim_backpressure.svg) | the PS stops taking output packets: frame window and queues | simulated (scenario `backpressure`) |
| 28 | [cosim_deadline.svg](figures/cosim_deadline.svg) | a frame retired at its deadline: age of the oldest frame in the RTL timer, what the producer and the checker do | simulated (scenario `deadline`) |
| 29 | [cosim_overload.svg](figures/cosim_overload.svg) | frames arriving faster than they are served: without and with the producer's rule for retired frames, and with bursts sized by the driver | simulated (scenarios `overload_no_skip`, a what-if of the model, `overload` and `paced`) |
| 33 | [ownership.svg](figures/ownership.svg) | post-route ownership by trust layer and the controls | paper (Table 4) |
| 34 | [latency_budget.svg](figures/latency_budget.svg) | frame latency against the deadline; conditional tails | paper (Fig. 3c, Table 4) |
| 36 | [frame_funnel.svg](figures/frame_funnel.svg) | where 10,000 frames go | paper (Fig. 3b); counts derived from the optimized rates |
| 37 | [paired_controls.svg](figures/paired_controls.svg) | paired CIFAR-100 controls, after the paper's Fig. 4 | paper (Table 5); intervals recomputed by `accord.stats` |
| 38 | [tost_power.svg](figures/tost_power.svg) | Proposition 2: standard error and power of the equivalence test | code (`accord.stats.paired`); the two points are paper |
| 39 | [zero_event_bounds.svg](figures/zero_event_bounds.svg) | zero-event Clopper–Pearson bounds and Table 6's endpoints | code (`accord.stats.bounds`); n per endpoint is paper |
| 40 | [breadth.svg](figures/breadth.svg) | breadth over four tasks, after the paper's Fig. 5: composite plane, ClusterViG ratios, 48 co-designed builds, q6 closure and plane-service demand | paper (Fig. 5; scatter points read from its vector graphics by `scripts/read_paper_fig5.py`) |
| 42 | [model_campaign.svg](figures/model_campaign.svg) | event-free units and zero-event bounds of the seeded C++ campaigns | code (`ledger/model_campaign.json`, written by `scripts/run_campaign.py --full`) |
| 43 | [attack_matrix.svg](figures/attack_matrix.svg) | which checker obligation or gate stage stops each of the 23 injected faults | code (`ledger/model_campaign.json`) |
| 44 | [scheduler_ablation.svg](figures/scheduler_ablation.svg) | gap-gain against level scheduling on four operand regimes | code (`ledger/model_campaign.json`) |
| 45 | [design_space.svg](figures/design_space.svg) | proposal width and pool size on synthetic operands | code (`ledger/model_studies.json`, written by `scripts/run_studies.py`) |
| 46 | [bounds_realized.svg](figures/bounds_realized.svg) | certifiable depth and omission bound against what the model realizes | code (`ledger/model_studies.json`) |

`python scripts/make_figures.py` (without `--docs`) writes the paper's Figs. 2, 4 and 5 as PNG with their CSV files
to `outputs/figures/`.

## GNNACC (`gnnacc/docs/figures/make_figures.py`)

| Fig. | File | Shows | Numbers | Document |
|---|---|---|---|---|
| 47 | [soc_overlay.svg](../gnnacc/docs/figures/soc_overlay.svg) | the Ultra96-V2 overlay | code (`create_overlay.tcl`) | ARCHITECTURE.md, Fig. 1 |
| 48 | [ip_datapath.svg](../gnnacc/docs/figures/ip_datapath.svg) | inside the IP | code (`gnnacc.hpp`) | ARCHITECTURE.md, Fig. 2 |
| 49 | [tiling_schedule.svg](../gnnacc/docs/figures/tiling_schedule.svg) | tiles and loop iterations of one call | code (iteration model, a lower bound) | ARCHITECTURE.md, Fig. 3 |
| 50 | [register_map.svg](../gnnacc/docs/figures/register_map.svg) | AXI4-Lite register map with pointer types and bundles | code (`gnnacc_emulated.py`, kernel pragmas) | INTERFACE.md, Fig. 1 |
| 51 | [call_flow.svg](../gnnacc/docs/figures/call_flow.svg) | what one call does, in order | code | ARCHITECTURE.md, Fig. 4 |
| 52 | [host_stack.svg](../gnnacc/docs/figures/host_stack.svg) | the host software from the notebook to the IP | code | pynq/README.md |
| 53 | [build_flow.svg](../gnnacc/docs/figures/build_flow.svg) | the overlay build and its timing gate | code (`ultra96_overlay/`) | ultra96_overlay/README.md |
| 54 | [pl18_recorded_run.svg](../gnnacc/docs/figures/pl18_recorded_run.svg) | the epochs printed by the uploaded PL-18 notebook | the recorded log | NOTEBOOK.md, Fig. 4 |
| 55 | [memory_layout.svg](../gnnacc/docs/figures/memory_layout.svg) | CSR and dense buffers, strides, status words | code | INTERFACE.md, Fig. 2 |
| 56 | [quantization.svg](../gnnacc/docs/figures/quantization.svg) | the quantiser, widths and bounds, a GAT head as a call | code | ARCHITECTURE.md, Fig. 5 |
| 57 | [status_words.svg](../gnnacc/docs/figures/status_words.svg) | the status words, flag bits and codes | code (`gnnacc.hpp`, `gnnacc_ref.py`) | INTERFACE.md, Fig. 3 |
| 58 | [ps_pl_sequence.svg](../gnnacc/docs/figures/ps_pl_sequence.svg) | one evaluation batch between the PS and the PL | code | INTERFACE.md, Fig. 4 |
| 59 | [notebook_dataflow.svg](../gnnacc/docs/figures/notebook_dataflow.svg) | the notebook's feature cache and one batch | code | NOTEBOOK.md, Fig. 1 |
| 60 | [bram_estimates.svg](../gnnacc/docs/figures/bram_estimates.svg) | BRAM18 per build | code (array-size estimate, `tools/gnnacc_resources.py`) | ARCHITECTURE.md, Fig. 7 |
| 61 | [iteration_model.svg](../gnnacc/docs/figures/iteration_model.svg) | loop iterations per head and per batch | code (iteration model, a lower bound) | ARCHITECTURE.md, Fig. 8 |
| 62 | [accumulator_bounds.svg](../gnnacc/docs/figures/accumulator_bounds.svg) | worst-case accumulator ranges | code (quantiser and widths in `gnnacc.hpp`) | ARCHITECTURE.md, Fig. 6 |
| 63 | [gat_error.svg](../gnnacc/docs/figures/gat_error.svg) | GAT aggregation error against its bound | code (`gat_pl.aggregate_reference`, seeded random inputs) | NOTEBOOK.md, Fig. 3 |
| 64 | [verification.svg](../gnnacc/docs/figures/verification.svg) | each layer and what it is compared against | code | REVISION_NOTES.md, Fig. 1 |
| 65 | [mutation_results.svg](../gnnacc/docs/figures/mutation_results.svg) | the 35 kernel mutants and the testbench that caught each | recorded run (`gnnacc/docs/figures/data/mutation_results.json`, from `mutation_test.py --json`) | REVISION_NOTES.md, Fig. 2 |

## Redrawing

```bash
make docs-figures        # docs/figures: block diagrams and data figures (needs matplotlib, scipy)
make gnnacc-figures      # gnnacc/docs/figures
make figures             # outputs/figures: the paper's Figs. 2 and 4 as PNG with CSV
```

`tests/test_docs_figures.py` redraws the block diagrams and checks that the files are unchanged, and checks that
every image a document shows exists.

The figures of the co-simulation are drawn from its record. To record it again (the run is deterministic, so
the files come out unchanged unless the RTL, the models or the scenarios changed):
`python3 hw/sim/run.py --write` rewrites `ledger/rtl_cosim.json` and `docs/figures/data/cosim_*.csv`, and
`python3 hw/formal/run.py --write` and `python3 hw/synth/run.py --write` the other two records of the shell.

To record the GNNACC mutation run again:
`python3 gnnacc/hls/mutation_test.py --ap-include <dir with ap_int.h> --json gnnacc/docs/figures/data/mutation_results.json`.
