# Verification

This file says what has been run for this repository, what each check establishes, and what has not been run.
Everything below was run in a Linux container with Python, NumPy, SciPy and g++. There was no GPU, no PyTorch,
no Vitis or Vivado, no FINN and no board.

![what checks each claim](figures/verification_map.svg)

## What was run

| Check | Result | Command |
|---|---|---|
| Test suite | 238 tests pass in about 95 s; one module, `tests/test_torch_model.py`, is skipped because PyTorch is not installed | `pytest` |
| C simulation, anchor design point | 218,067 golden comparisons, 0 mismatches; 242 attack checks, 0 failures; 530 top-level checks, 0 failures | `make -C hls csim` |
| C simulation, second design point | 141,790 golden comparisons, 0 mismatches; 242 attack checks, 0 failures; 414 top-level checks, 0 failures | `make -C hls csim` |
| Mutation testing of the kernels | all 28 mutants detected | `ACCORD_FULL_MUTATION=1 pytest tests/test_hls_csim.py` |
| Paper's derived numbers | 183 of 183 recomputed values agree with the printed ones within rounding | `python scripts/regenerate_numbers.py` |
| GNNACC (`gnnacc/`, run later, see below) | 94 tests pass | `make gnnacc-test` |
| Documentation figures (run with the figures, December 2026) | 21 tests pass: every image and local link of a document exists, every figure is listed and on the front page, the block diagrams redraw byte for byte, the plots redraw | `pytest tests/test_docs_figures.py` |
| Whole repository at that point, with the GNNACC C++ parts enabled | 353 tests pass, 1 skipped (`tests/test_torch_model.py`: Brevitas not installed); both C-simulation design points and all 28 ACCORD-IC mutants as above; 33 of 33 counted GNNACC mutants | `GNNACC_AP_INCLUDE=… pytest` |

The default `pytest` run samples 12 of the 28 mutants; `ACCORD_FULL_MUTATION=1` runs all of them. The C-simulation
figures are for `SEED = 7`, `SCALE = 1.0` (the Makefile defaults).

## The integer reference model

`pytest` covers each layer of `accord/` against the paper's statements and against brute force where the
state is small enough.

| Area | Tests | What they establish |
|---|---|---|
| Arithmetic (`test_arith.py`, 19) | RNE shift and division against exact rational rounding, monotonicity, saturation, ceiling division, the CRC-16/CCITT-FALSE check value | the primitives every other layer relies on |
| Contract (`test_contract.py`, 7) | deterministic construction and JSON round trip, candidate pool, `ω̄` capped by the shadow word, winner/rival/exit rule, LUT requests | the manifest means what the paper says |
| Certification (`test_certify.py`, 40) | uniform-disclosure Lemmas 1–3, Eq. (8) closed form against its definition and the paper's example, interval bounds against the paper's split, closure and the tie rule, CA-ARCS with unlimited slack returning the reference set, both schedulers, slack 0, rescue only when allowed, only the masked bits influencing a bound | the certifier is sound, and equal to the reference when it may disclose everything |
| Checker (`test_checker.py`, 15) | checker bounds equal certifier bounds; an accepted witness is blind to undisclosed bits and sound for every completion; a witness altered without a matching digest fails on the digest, and one with a recomputed digest (the digest is no secret) still fails on closure, cardinality, masks or the rescue flag; refusals carry no grant; exact ties; rescue needs the predicate; the GCT accepts only this frame's checker grants | Lemma 1 as the checker enforces it |
| Rescue (`test_rescue.py`, 4) | the message bound `Ω` holds for every relation, the predicate is monotone in the budget, a closed predicate keeps the winner against real omissions | Eqs. (12)–(13) are respected, with the explicit rounding terms |
| Theory (`test_theory.py`, 10) | anchor constants, Lemma 2 term budget and contraction, the rounded width bound, Corollary 1 bands and floor, Proposition 1 coefficients, stop-depth moments and the bit-product fraction against the paper's reported ranges, the `p_0`-only bound | the closed forms agree with the interval arithmetic and the printed values |
| Pipeline (`test_pipeline.py`, 28) | honest sidecar; hostile sidecar; forged and replayed grants; payload faults; deadline, checker fault and exit; every frame retires once; `Adm_C` refusing inadmissible vectors; unlimited slack equals full q10 service | Theorems 1 and 2 at the model level |
| Statistics (`test_stats.py`, 14) | paired counts, exact McNemar against SciPy including tiny p-values, TOST power by simulation, Proposition 2 worked examples, zero-event bound, stratified bootstrap, and the composite figures of merit (EDP99, reductions, utilization, AR and AEDP) | the inference and arithmetic code does what the paper's methods paragraph says |
| Ledger and figures (`test_ledger.py`, 3; `test_figures.py`, 3) | the three kinds of numbers stay in separate files; every Table 5 row has its counts and factors; derived numbers agree with the paper; the constructed example has the properties the paper describes; the figure scripts render | the numeric claims of the paper that are arithmetic are reproduced |

The frame path (`arith`, `certify`, `checker`, `gate`, `graph_int`, `rescue`, `evidence`, `witness`, `pipeline`
and the exit test and request rule of `policy`) uses integer arithmetic only. Floating point appears in the
closed forms of `theory`, in the statistics, and in the calibration step that fits the degree LUT.

## C simulation of the kernels

`scripts/make_golden.py` runs the Python reference over a suite of cases and writes the vectors; the testbench
`hls/tb/tb_accord.cpp` replays them through the C++ kernels and compares every output bit for bit: exit flag,
requests, visible logits, committed degrees, the correction, the five Commit conditions, stop depths, plane
counts, checker reasons, the functional cycle count and the sidecar's own witnesses; for trunk cases, the
evidence produced from the lattice. The generated contract header carries a contract identifier and the testbench
refuses vectors written for another contract.

Two design points are simulated, each with its own generated header and vectors:

| | Anchor | Second point |
|---|---|---|
| Dimensions | `N = 16`, `D = 128`, `d_c / d_s / d_m = 24 / 16 / 24`, `b_p = 6` | `N = 12`, `D = 64`, `d_c = 16`, `d_s = 12`, `d_m = 16`, `b_p = 5`, 7 classes, 4 groups |
| Rounding | `σ` as in the random contract | `σ = 0`, `s_msg = 0`, 20-bit shadow state |
| Cases | 461 (16 through the trunk) | 461 (16 through the trunk) |
| Witnesses compared | 4,476 | 3,398 |
| Golden comparisons / mismatches | 218,067 / 0 | 141,790 / 0 |
| Attack checks / failures | 242 / 0 | 242 / 0 |
| Top-level checks / failures | 530 / 0 | 414 / 0 |

The second point exists so that the kernels are not tied to one set of dimensions. The suites are required by a
test (`test_golden_suite_covers_every_outcome`) to contain exits, commits, non-commits, rescues, refusals,
range, deadline, checker-fault and replay failures, ties, forged grants and trunk cases, every checker rejection
reason, and a frame that overruns `T_max`. The anchor suite has 46 exits, 276 frames that commit a correction
and 139 non-exit frames that do not (together the 461 cases), 81 destinations committed through a checked
rescue, 885 refused witnesses, 285 witnesses claiming an exact tie and 7 frames with a checker fault.

The attack part acts on the trusted side with what a vector cannot express, because a grant is a keyed tag that
a Python file cannot carry: a grant with a modified member, degree, destination, rescue flag, member count,
frame, epoch or tag (every one refused by the GCT), a second grant for one destination, a grant replayed into
the next frame or epoch, evidence of another frame or epoch (checker reason `epoch`), a second Commit (no
effect), the visible logits being `z_B` or `z_B + Δz_G`, and a gate whose `z_B` differs from the one under which
a rescue was granted (`Adm_C` fails and `z_B` is retired). The top-level part runs the three IP entry points
and requires them to reproduce the frame function exactly.

The same flow runs for one deployed contract given as a manifest (`make -C hls csim-manifest MANIFEST=...`).
`test_a_manifest_gives_the_same_vectors_and_the_make_target_runs` checks it on the anchor contract's manifest:
the vectors are byte-identical to the built-in ones and the simulation passes. No trained contract exists here,
so the flow has not been run on one; the tie frames in particular give exact ties only when the contract's
biases allow it, and the coverage statistics written with the vectors show what a given contract exercises.

Source-level separation is tested too: the checker and gate sources do not include the sidecar's certification
header, the gate does not include the checker (it sees only the token header), and only the checker source holds
the grant secret. This is an include-graph check on the C++, not a statement about synthesised logic.

## Mutation testing

`tests/test_hls_csim.py` copies the kernel sources, applies one edit, rebuilds the testbench and requires it to
fail. The 28 edits cover rounding (tie direction in the shift and the division, CRC shift), the checker (tie
flag, closure, rescue predicate, digest, a second verdict per destination, evidence epoch, tie order), the gate
(deadline off by one, payload CRC, ownership, epoch, GCT tag, `RangeOK`, `Adm_C`, checker fault), the certifier
(gap-scheduler tie break, q6 proposal), the omission bound, the shadow saturation, the ReLU, trunk rounding,
the exit test, the rival tie rule and two cycle counts. Twenty-seven must be detected on both design points;
the shadow-saturation edit is required on the second point only, because the anchor's 24-bit shadow state does
not saturate in the vectors. All 28 were detected in the full run.

Surviving mutants in earlier rounds led to the tie-heavy, near-tie and rescue-boundary vector classes, to the
attack part of the testbench and to the second design point. One edit, the level scheduler's minimum-depth
filter, could not be told apart on any input tried (25,711 level steps) and is not listed
(`docs/ASSUMPTIONS.md`).

## Training and export

`accord/model/functional.py` is the relation path as one function over a backend. With the NumPy backend it
equals the integer pipeline exactly (`test_model_functional.py`, 10): the forward pass against the reference,
ties in the contract order, dense ranks, untrained latents inside their formats, the export round trip, and a
regime in which the saturations are active. `test_train_numpy.py` (12) checks the specification sizes and the
paper's constants, the learning-rate schedule, bit allocation and the six penalties. `test_export.py` (20)
checks the contract round trip through the qparams, the exit-threshold, output-range and LUT fitting, that
`final_logits` equals the protocol when every request is granted, that the calibration report is labelled as
calibration-split statistics, and the command line.

Not run: the PyTorch backend, the Brevitas base engine, the training loop, the QONNX export and the FINN build.
`tests/test_torch_model.py` is written for them (backend equality with the NumPy backend, gradients reaching
every latent, qparams to contract to oracle equality, network shapes, the weight count of the specification, one
finite training step) and is skipped where PyTorch is missing. No trained model exists, so no accuracy number
comes from this repository.

## PS side

`test_driver.py` (8), `test_hwlayout.py` (5), `test_regmap.py` (5), `test_pynq_engine.py` (6) and
`test_measure.py` (6) check, without hardware: the driver against the reference pipeline for commits, rescues,
exits and refusals; a hostile driver unable to widen what the checker grants; the record layouts against the host
C++ compiler's offsets and sizes; the register-map parser and the register-call protocol on a fake MMIO; the
PYNQ engine against a software model of the three IPs; and the reduction of board records to energy, latency
percentiles, retirement and counter validation on constructed traces. These show that the control flow and the
data formats are consistent with the model; they say nothing about the hardware.

## The paper's guarantees

Table 3 of the paper states what each guarantee rests on. This is how much of that is reproduced here.

| Paper | Reproduced here | Not reproduced |
|---|---|---|
| G1: each committed destination uses its reference Top-`R` identity (Lemma 1, full-pool coverage, tie order, independent recomputation) | Lemma 1, coverage, tie order and recomputation as tests of the model and as bit-exact kernels; mutations of the checker's tie, closure, rescue, digest, epoch and tie-order steps are detected | the proof on generated RTL |
| G2: no correction visible before one atomic Commit; the checker is the sole grant source | the Commit rule as one function; forged, modified and replayed grants refused; tag formed only in the checker source; second Commit has no effect | permission gating, shadow isolation and the wire from the checker to the GCT as properties of synthesised logic |
| G3: a checked rescue keeps its winner; refused work has no authority; a failed frame retires `z_B` | the omission bound and predicate (Eqs. 12–13) against real omissions; retirement on payload, deadline and checker faults | — |
| G4: each frame retires once by `T_max` | each frame retires exactly once in the model and in the kernels; deadline failures retire `z_B` | queue, service and arrival proofs of Theorem 2, which need the system's arrival model and RTL timing |
| Theorem 1 | its statement as an end-to-end test against a hostile sidecar | the post-HLS properties (GCT allocation only from the checker's token, current replay, no visible path from shadow state before the Commit, no back-pressure of the base engine) as proofs on RTL (the paper uses SVA with PDR and BMC) |
| Accuracy and efficiency | — | measured in the paper; nothing here is trained or measured |

## What has not been run

* PyTorch training, the Brevitas model and the FINN flow (no PyTorch in the environment; package installs were
  not possible).
* Vitis HLS: `hls/scripts/run_hls.tcl` and the interface pragmas have not been run. No synthesis, co-simulation,
  timing, area or power figure exists for these kernels.
* Vivado block design, bitstream, board bring-up, rail measurements: not built or run; no block-design script is
  provided because it could not be checked.
* The formal proofs on generated RTL.
* Any accuracy, latency, energy or resource number: the paper's values are in `ledger/paper_reported.json`;
  `ledger/measured.json` has no runs.

## GNNACC

The GNNACC accelerator in `gnnacc/` was checked later, in a container with Python 3.13, NumPy 2.5, PyTorch 2.6
(CPU), nbclient, g++ 13.3, the open-source `ap_int` headers and tclsh; there was no Vitis, Vivado or board. Its 94
tests pass (`make gnnacc-test` with `GNNACC_AP_INCLUDE` set): the three testbenches for Q = 1, 2, 4, 8 in the C
simulation and C synthesis build modes, the Python model against the C++ kernel on random call sequences, a
sample of the kernel mutants (all 33 non-equivalent mutants with `gnnacc/hls/mutation_test.py`), the host code against an
emulated IP, the notebook end to end on synthetic data, and the overlay scripts under stand-in tools.
`gnnacc/docs/REVISION_NOTES.md` lists what was found in the uploaded version and how each change is checked; no
synthesis, timing, resource or board figure exists for GNNACC either.
