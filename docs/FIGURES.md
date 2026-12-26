# Figures

Every figure of this repository, what it shows, where its numbers come from and the script that draws it. The
figure numbers are those of the top-level [README](../README.md). Five sources of numbers appear:

* **code**: computed by this repository's code when the figure is drawn (constants, closed forms, layouts, the
  bit-exact models, recorded test runs);
* **paper**: values reported in the paper, read from `ledger/paper_reported.json`;
* **constructed**: a seeded example built to have stated properties;
* **simulated RTL**: recorded runs of the Verilog of this repository, both IPs and the base engine included (`ledger/rtl_path.json`,
  `ledger/ultra96_overlay.json`, `ledger/base_engine.json`, `ledger/rtl_points.json`). Their cycles are those of this RTL, not measurements on a device;
* **estimate**: Yosys cell counts (`ledger/rtl_synth.json`, `ledger/rtl_points.json`), which are not a Vivado result.

None of the figures shows a hardware measurement made with this repository; where a measurement appears, it is the paper's. Block diagrams are
hand-written SVG (text stays text) with a white background, so they read the same on a light or a dark page; every box checks that
its text fits, and the scripts stop instead of drawing a label that spills over.

The picture at the top of the README, [hero.svg](figures/hero.svg), is animated with CSS inside the SVG. Its intervals are those
of the destination `python -m accord` shows (**code**), and the source of each of its four numbers is written under it.
`docs/figures/make_hero.py` draws it and the preview image for links, `.github/social_preview.svg`.

## Films (`docs/clock/films.py`)

Twelve pictures that move, in SVG with CSS and without a script, so that they play inside a Markdown page. They stand still for a reader who has asked the system for
less motion. Everything in them is **simulated RTL**: registers of the complete accelerator, written down in every clock and compared with the integer
reference while they were recorded ([`docs/clock/record.py`](clock/record.py), files in [clock/data/](clock/data)). [The tour](clock/README.md) explains them one by one, and
[`docs/clock/index.html`](clock/index.html) holds them all with the clock in the reader's hand. Two things are computed when a film is drawn (**code**): the black lines of film 7,
the full 10-bit scores, which no register holds, and the picture of a map with many channels, which shows how far the values of a place lie from the means of their channels.

Film 13 belongs to GNNACC and comes from another source: the bit-exact model of its kernel, one turn of a loop after the other (**code**,
[`gnnacc/docs/film/make_film.py`](../gnnacc/docs/film/make_film.py)). It counts steps, not clocks.

| Film | File | Shows | Clocks |
|---|---|---|---|
| 1 | [journey.svg](clock/journey.svg) | one digit through the whole accelerator: seven maps as they fill, the tokens in the trunk, bounds, claims in the queue, grants, rows read, logits | 0 to 35,200 |
| 2 | [window.svg](clock/window.svg) | stage 0: the four line memories, the window, valid and ready of its input | 7,793 to 8,405 |
| 3 | [queue.svg](clock/queue.svg) | the queue between stage 0 and stage 1: its memory, both pointers, the folds under way | 8,387 to 8,612 |
| 4 | [neuron.svg](clock/neuron.svg) | stage 1: one word through address, memory, pick, product, sum, accumulator, and the sums of 16 neurons becoming activations | 9,251 to 9,313 |
| 5 | [vote.svg](clock/vote.svg) | the classifier: 128 channels, the sums of ten classes, the logits on their way out | 29,783 to 30,219 |
| 6 | [trunk.svg](clock/trunk.svg) | the trunk of the producer: token 6, two rows of weights, q, k, the payload row and the evidence words | 23,260 to 23,532 |
| 7 | [bounds.svg](clock/bounds.svg) | certification of token 6: lower and upper bound of 15 candidates, two bit planes read, the claim | 31,331 to 31,657 |
| 8 | [claim.svg](clock/claim.svg) | the record of token 6 through the queue into the checker, the bounds computed again, the verdict, two payload rows | 31,649 to 32,458 |
| 9 | [forged.svg](clock/forged.svg) | an honest and a forged claim of token 6 in two runs, in step | 0 to 189, counted from the first word of the claim |
| 10 | [commit.svg](clock/commit.svg) | the messages of 16 tokens in the shadow state, the correction, the five conditions, the result | 30,779 to 35,195 |
| 11 | [stream.svg](clock/stream.svg) | six digits back to back, in a run of their own: which part works on which digit | 0 to 136,320 |
| 12 | [deadline.svg](clock/deadline.svg) | the age of the frame in two runs, one with a producer that never starts | 0 to 78,022 |
| 13 | [tile.svg](../gnnacc/docs/film/tile.svg) | GNNACC: one tile of a graph layer, 16 lanes of the projection, the memory between the engines, 16 lanes along the edges | steps 0 to 288 |

## ACCORD-IC: block diagrams (`docs/figures/make_diagrams.py`, `docs/figures/hardware_diagrams.py`)

| Fig. | File | Shows | Numbers |
|---|---|---|---|
| 1 | [system_overview.svg](figures/system_overview.svg) | one frame's relation transaction by trust layer, with the payload buffer in the speculative layer and the module of every block | code (module names) |
| 2 | [frame_sequence.svg](figures/frame_sequence.svg) | one frame through the base engine, the two IPs and the payload buffer: lattice, evidence and payload rows while the engine computes, base logits, exit test, claims, reads of granted rows, Commit, output packet | code; the 74 % exit rate is paper |
| 3 | [checker_obligations.svg](figures/checker_obligations.svg) | the checker's checks in order and the reason code of each | code (reason codes checked against `accord_types.h`) |
| 4 | [gate_commit.svg](figures/gate_commit.svg) | GCT allocation, replay, shadow state and the Commit predicate | code (`T_max` from `accord/config.py`) |
| 5 | [bitplane_split.svg](figures/bitplane_split.svg) | q10 word = q6 code + residual planes; residual intervals; the term budget of Eq. (4) | code (`accord/theory.py`) |
| 6 | [ca_arcs_flow.svg](figures/ca_arcs_flow.svg) | CA-ARCS (Algorithm 1) and its three outcomes | code |
| 9 | [rescue_bound.svg](figures/rescue_bound.svg) | the omission bound of Eq. (12) as composed in `accord/rescue.py`, and who evaluates Eq. (13) | code |
| 10 | [training_export.svg](figures/training_export.svg) | training recipe, penalties, bit allocation, and export to the contract, to the tables of the base engine and to QONNX | paper (recipe and penalty weights via the ledger) |
| 11 | [contract_flow.svg](figures/contract_flow.svg) | where a contract comes from and what reads it | code |
| 13 | [ultra96_overlay.svg](figures/ultra96_overlay.svg) | the overlay of the Ultra96-V2: PS software, the two AXI connections, DMA, bridge and accelerator; the address map; a run from port to port | code (`hw/rtl/accord_ultra96.v`, `accord/ultra96.py`); simulated RTL (`ledger/ultra96_overlay.json`); estimate (cells) |
| 14 | [ps_call.svg](figures/ps_call.svg) | one call of the driver between the program, the driver, the memory, the DMA and the accelerator | code; simulated RTL (cycles) |
| 18 | [base_engine.svg](figures/base_engine.svg) | the seven stages of the base engine: layout, folding, cycles per image, cells; the head; the totals beside the paper's | code (`accord/model/spec.py`, `accord/engine.py`); simulated RTL (`ledger/base_engine.json`); estimate (cells); paper (Table 4) |
| 19 | [engine_stage.svg](figures/engine_stage.svg) | one stage: lines, window, weights with their positions, products, activation, output queue | code (stage 2 as `accord/engine.py` plans it) |
| 20 | [frame_tap.svg](figures/frame_tap.svg) | the tap between the base engine and the producer: the decision at the header, and how the property is established | code (`hw/rtl/accord_frame_tap.v`); proofs (`ledger/rtl_formal.json`); simulated RTL (scenario `catch_up`) |
| 21 | [accelerator.svg](figures/accelerator.svg) | the accelerator by trust layer: base engine, tap, both IPs, queues, payload buffer, timer, with cycles and cells | simulated RTL (medians of the scenario `images`); estimate (cells) |
| 22 | [record_layouts.svg](figures/record_layouts.svg) | every stream packet and the payload buffer word by word, with the bit fields of the header, the payload-row tags, the witness words and the output flags | code (`accord/stream.py`) |
| 23 | [word_lengths.svg](figures/word_lengths.svg) | role formats of the paper and the derived width and bound of every accumulator of the relation path | code (`accord/widths.py`, for the contract of the C simulation) |
| 24 | [open_flow.svg](figures/open_flow.svg) | from one C++ source to RTL, with the vendor's HLS tool or with an open one, and what the Verilog goes into | code (`hw/gen/manifest.json`) |
| 27 | [pl_shell.svg](figures/pl_shell.svg) | the RTL shell: its instances by group, its ports, the size, cell estimate and proof of each block | code (`accord/shell.py`); estimate (`ledger/rtl_synth.json`); proofs (`ledger/rtl_formal.json`) |
| 28 | [deadline_timer.svg](figures/deadline_timer.svg) | the deadline timer: a queue of age counters, what starts and releases one, `expired` for the checker IP and `retired` for the producer IP, the guard band | code (`hw/rtl/accord_deadline_timer.v`; `T_max` from `accord/config.py`, the guard band from `accord/shell.py`) |
| 30 | [layer_cones.svg](figures/layer_cones.svg) | which input groups of the shell are in the cone of influence of which output groups | code (`ledger/rtl_formal.json`, read from the netlist by Yosys) |
| 33 | [queues_tails.svg](figures/queues_tails.svg) | queue depth and maximum occupancy per stage, conditional tails, the payload buffer with its guarded path to replay, and LUT ownership, after the paper's Fig. 1 | paper (Fig. 1, Table 4) |
| 34 | [toolflow.svg](figures/toolflow.svg) | the paper's compile-time toolflow (Fig. 3a) and the repository entry point of each step | paper (counts); code (file names) |
| 37 | [request_rule.svg](figures/request_rule.svg) | the request table `L(a, b★, γ, π, τ)` and the tie order by source and coordinate key | code (`accord/contract.py`; keys of the C-simulation contract) |
| 43 | [verification_map.svg](figures/verification_map.svg) | which test or tool checks each claim | code (the mutant counts are read from the test files, the proofs and runs from `ledger/rtl_*.json`) |
| 68 | [repo_map.svg](figures/repo_map.svg) | the directories of the repository | code |
| 69 | [energy_measurement.svg](figures/energy_measurement.svg) | how the energy of a frame is measured from outside the chip: the bench, what the instrument records, what becomes of it | the marks are simulated RTL (`figures/data/marks.json`, from `hw/measure/rehearse.py --record`); the power is drawn, not measured; the sentence at the bottom is the paper's |

## ACCORD-IC: data figures (`scripts/make_figures.py --docs`, `scripts/path_figures.py`)

The plotted numbers of each figure are written to [figures/data/](figures/data/) as CSV.

| Fig. | File | Shows | Numbers |
|---|---|---|---|
| 7 | [certification.svg](figures/certification.svg) | low-bit certification, after the paper's Fig. 2 | paper (reach probabilities, stopping depths); constructed (the closure example, seed 95) |
| 8 | [certification_depth.svg](figures/certification_depth.svg) | Γ_t per plane (Lemma 2) and `T_cert` per boundary gap (Eq. 8) | code (`accord/theory.py`); the marked example is paper |
| 12 | [digits.svg](figures/digits.svg) | the demonstration network: test images that exit and that ask for relations, and the bits a requested set needs | code (`models/digits/report.json`: trained and evaluated here); the lower bar and the exit rate in brackets are paper |
| 15 | [system_frame.svg](figures/system_frame.svg) | one digit through the accelerator, stage by stage, and its relation work enlarged | simulated RTL (scenario `images`) |
| 16 | [system_stream.svg](figures/system_stream.svg) | ten images of a burst: when each enters, when its base logits are ready, when it leaves | simulated RTL (scenario `stream`) |
| 17 | [cycles_and_paper.svg](figures/cycles_and_paper.svg) | base logits, results and frame interval of this RTL beside the paper's | simulated RTL (scenarios `full_size`, `images`, `stream`; `burst` of the overlay); paper (Table 4, Fig. 3c) |
| 25 | [path_frame.svg](figures/path_frame.svg) | one frame of the relation path on its own, stage by stage, and its first witness record enlarged | simulated RTL (scenario `smoke`) |
| 26 | [path_budget.svg](figures/path_budget.svg) | cycles after the base logits by stage, at the paper's load and for the digits; cycles per requested destination | simulated RTL (scenarios `load`, `images`, `smoke`) |
| 29 | [path_deadline.svg](figures/path_deadline.svg) | from the expiry of the timer to the last output word, for a deadline in every phase of the service | simulated RTL (scenario `deadline`) |
| 31 | [path_area.svg](figures/path_area.svg) | cells of the accelerator by trust layer, as shares of the ZU3EG, beside the paper's | estimate (`ledger/rtl_synth.json`, Yosys); paper (Table 4) |
| 32 | [points.svg](figures/points.svg) | the relation path at the six points of the two slices of the paper's breadth: cycles per stage, frame interval, the load beside the paper's, cells | simulated RTL and estimate (`ledger/rtl_points.json`, `hw/path/points.py`); paper (load: Fig. 3, Fig. 5 (d, e); frame interval: Table 4) |
| 35 | [ownership.svg](figures/ownership.svg) | post-route ownership by trust layer and the controls | paper (Table 4) |
| 36 | [latency_budget.svg](figures/latency_budget.svg) | frame latency against the deadline; conditional tails | paper (Fig. 3c, Table 4) |
| 38 | [frame_funnel.svg](figures/frame_funnel.svg) | where 10,000 frames go | paper (Fig. 3b); counts derived from the optimized rates |
| 39 | [paired_controls.svg](figures/paired_controls.svg) | paired CIFAR-100 controls, after the paper's Fig. 4 | paper (Table 5); intervals recomputed by `accord.stats` |
| 40 | [tost_power.svg](figures/tost_power.svg) | Proposition 2: standard error and power of the equivalence test | code (`accord.stats.paired`); the two points are paper |
| 41 | [zero_event_bounds.svg](figures/zero_event_bounds.svg) | zero-event Clopper–Pearson bounds and Table 6's endpoints | code (`accord.stats.bounds`); n per endpoint is paper |
| 42 | [breadth.svg](figures/breadth.svg) | breadth over four tasks, after the paper's Fig. 5: composite plane, ClusterViG ratios, 48 co-designed builds, q6 closure and plane-service demand | paper (Fig. 5; scatter points read from its vector graphics by `scripts/read_paper_fig5.py`) |
| 44 | [model_campaign.svg](figures/model_campaign.svg) | event-free units and zero-event bounds of the seeded C++ campaigns | code (`ledger/model_campaign.json`, written by `scripts/run_campaign.py --full`) |
| 45 | [attack_matrix.svg](figures/attack_matrix.svg) | which checker obligation or gate stage stops each of the 23 injected faults | code (`ledger/model_campaign.json`) |
| 46 | [scheduler_ablation.svg](figures/scheduler_ablation.svg) | gap-gain against level scheduling on four operand regimes | code (`ledger/model_campaign.json`) |
| 47 | [design_space.svg](figures/design_space.svg) | proposal width and pool size on synthetic operands | code (`ledger/model_studies.json`, written by `scripts/run_studies.py`) |
| 48 | [bounds_realized.svg](figures/bounds_realized.svg) | certifiable depth and omission bound against what the model realizes | code (`ledger/model_studies.json`) |

`python scripts/make_figures.py` (without `--docs`) writes the paper's Figs. 2, 4 and 5 as PNG with their CSV files
to `outputs/figures/`.

## GNNACC (`gnnacc/docs/figures/make_figures.py`)

| Fig. | File | Shows | Numbers | Document |
|---|---|---|---|---|
| 49 | [soc_overlay.svg](../gnnacc/docs/figures/soc_overlay.svg) | the Ultra96-V2 overlay | code (`create_overlay.tcl`) | ARCHITECTURE.md, Fig. 1 |
| 50 | [ip_datapath.svg](../gnnacc/docs/figures/ip_datapath.svg) | inside the IP | code (`gnnacc.hpp`) | ARCHITECTURE.md, Fig. 2 |
| 51 | [tiling_schedule.svg](../gnnacc/docs/figures/tiling_schedule.svg) | tiles and loop iterations of one call | code (iteration model, a lower bound) | ARCHITECTURE.md, Fig. 3 |
| 52 | [register_map.svg](../gnnacc/docs/figures/register_map.svg) | AXI4-Lite register map with pointer types and bundles | code (`gnnacc_emulated.py`, kernel pragmas) | INTERFACE.md, Fig. 1 |
| 53 | [call_flow.svg](../gnnacc/docs/figures/call_flow.svg) | what one call does, in order | code | ARCHITECTURE.md, Fig. 4 |
| 54 | [host_stack.svg](../gnnacc/docs/figures/host_stack.svg) | the host software from the notebook to the IP | code | pynq/README.md |
| 55 | [build_flow.svg](../gnnacc/docs/figures/build_flow.svg) | the overlay build and its timing gate | code (`ultra96_overlay/`) | ultra96_overlay/README.md |
| 56 | [pl18_recorded_run.svg](../gnnacc/docs/figures/pl18_recorded_run.svg) | the epochs printed by the uploaded PL-18 notebook | the recorded log | NOTEBOOK.md, Fig. 4 |
| 57 | [memory_layout.svg](../gnnacc/docs/figures/memory_layout.svg) | CSR and dense buffers, strides, status words | code | INTERFACE.md, Fig. 2 |
| 58 | [quantization.svg](../gnnacc/docs/figures/quantization.svg) | the quantiser, widths and bounds, a GAT head as a call | code | ARCHITECTURE.md, Fig. 5 |
| 59 | [status_words.svg](../gnnacc/docs/figures/status_words.svg) | the status words, flag bits and codes | code (`gnnacc.hpp`, `gnnacc_ref.py`) | INTERFACE.md, Fig. 3 |
| 60 | [ps_pl_sequence.svg](../gnnacc/docs/figures/ps_pl_sequence.svg) | one evaluation batch between the PS and the PL | code | INTERFACE.md, Fig. 4 |
| 61 | [notebook_dataflow.svg](../gnnacc/docs/figures/notebook_dataflow.svg) | the notebook's feature cache and one batch | code | NOTEBOOK.md, Fig. 1 |
| 62 | [bram_estimates.svg](../gnnacc/docs/figures/bram_estimates.svg) | BRAM18 per build | code (array-size estimate, `tools/gnnacc_resources.py`) | ARCHITECTURE.md, Fig. 7 |
| 63 | [iteration_model.svg](../gnnacc/docs/figures/iteration_model.svg) | loop iterations per head and per batch | code (iteration model, a lower bound) | ARCHITECTURE.md, Fig. 8 |
| 64 | [accumulator_bounds.svg](../gnnacc/docs/figures/accumulator_bounds.svg) | worst-case accumulator ranges | code (quantiser and widths in `gnnacc.hpp`) | ARCHITECTURE.md, Fig. 6 |
| 65 | [gat_error.svg](../gnnacc/docs/figures/gat_error.svg) | GAT aggregation error against its bound | code (`gat_pl.aggregate_reference`, seeded random inputs) | NOTEBOOK.md, Fig. 3 |
| 66 | [verification.svg](../gnnacc/docs/figures/verification.svg) | each layer and what it is compared against | code | REVISION_NOTES.md, Fig. 1 |
| 67 | [mutation_results.svg](../gnnacc/docs/figures/mutation_results.svg) | the 35 kernel mutants and the testbench that caught each | recorded run (`gnnacc/docs/figures/data/mutation_results.json`, from `mutation_test.py --json`) | REVISION_NOTES.md, Fig. 2 |

## Redrawing

```bash
make docs-figures        # docs/figures: block diagrams and data figures (needs matplotlib, scipy)
python3 docs/clock/films.py    # docs/clock: the films and their page (Python alone); part of make docs-figures
make gnnacc-figures      # gnnacc/docs/figures
python3 gnnacc/docs/film/make_film.py    # the film of GNNACC; part of make gnnacc-figures
make figures             # outputs/figures: the paper's Figs. 2 and 4 as PNG with CSV
```

`tests/test_docs_figures.py` redraws the block diagrams and checks that the files are unchanged, and checks that
every image a document shows exists.

`tests/test_clock.py` does the same for the films, and compares what they show with the integer reference. `python3 docs/clock/record.py` records them from the RTL again
and compares (`make clock`); with `--write` it replaces the files in `docs/clock/data`.

The figures of the hardware are drawn from its records. To record a run again (the runs are deterministic, so the files come out unchanged
unless the RTL or the scenarios changed): `python3 hw/path/run.py --write` rewrites `ledger/rtl_path.json` and the event lists in
`docs/figures/data`, and `hw/ultra96/run.py`, `hw/sbe/run.py`, `hw/formal/run.py` and `hw/synth/run.py` take the same option for theirs. `hw/measure/rehearse.py --record`
writes the marks of Figure 69.

To record the GNNACC mutation run again:
`python3 gnnacc/hls/mutation_test.py --ap-include <dir with ap_int.h> --json gnnacc/docs/figures/data/mutation_results.json`.
