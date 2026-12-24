# Assumptions and open details

The paper fixes the arithmetic, the pool, the tie order, the request rule, replay ownership and the Commit
rule. It does not state everything an implementation needs. This file lists each place where this repository
had to choose, what the paper says, what was chosen, and where to change it. Nothing below is presented as a
result of the paper. [CONFORMANCE.md](CONFORMANCE.md) is the other direction: every statement of the paper and
where the code realises it.

## Arithmetic and contract

| Item | Paper | Chosen here | Where |
|---|---|---|---|
| CRC for payload rows and witness digest | a CRC protects replay | CRC-16/CCITT-FALSE (poly `0x1021`, init `0xFFFF`) | `accord/arith.py::crc16`, `hls/include/accord_arith.h` |
| Activation `ρ` of the graph head | `L_ρ` enters the omission bound | ReLU, `L_ρ = 1` | `accord/graph_int.py`, `Contract.L_rho` |
| Shadow state overflow | a q24 shadow state | saturate at 24 bits (`Sat_wa`) | `accord/graph_int.py::dest_message` |
| Correction word | `RangeOK` bounds `Δz_G` | saturate at 32 bits; `out_range` refuses anything near it. No test vector reaches the 32-bit saturation | `accord/graph_int.py::OUT_BITS` |
| Message-basis entry width | not given | 6-bit signed (`BASIS_BITS`) | `accord/config.py` |
| Lattice entry width | not given | 8-bit signed (`H_BITS`); the stream formats carry lattice entries and payloads as bytes | `accord/config.py`, `hls/include/accord_stream.h` |
| Trunk and head weight widths | not given | `Wq, Wk, Wp` 4-bit signed, `W_G` 6-bit signed | `accord/model/spec.py`, `accord/export/qparams.py` |
| Class codes of a destination | `R_i = L(a, b*, γ_i, π_i, τ_i)`: candidate group, packet class, service class; their values are not given | three tables `gamma`, `pi`, `tau` and a five-axis LUT, as in the paper. The values exported for the 4 × 4 token grid: candidate group = corner / edge / interior, one packet class, one service class | `accord/contract.py`, `accord/export/qparams.py::grid_classes` |
| Tie keys | a deterministic order `(score, source, coordinate)`; the keys of a token are not given | two keys per token, `tie_source` and `tie_coord`, whose pairs must be distinct; the trained model uses the token index for both | `accord/contract.py`, `accord/model/relation.py` |
| q6 proposal score | q6 proposes | `RNE_σ(2^{2Δb} q6·k6 + b)` | `accord/certify.py::q6_scores` |
| Query-plane accounting | demand ledger `W_i` | a candidate plane request also reveals that plane of the query if hidden; `WQ` counts first reveals of query planes | `accord/certify.py::ca_arcs` |
| Omission bound `ω`, cap `ω̄` | Eqs. (12)–(13) | `ω_i` from the message path norms (`‖B_β‖`, gate, shift, payload range, rounding), `ω̄_i = min(R_max·ω_i, shadow cap)` | `accord/contract.py::derive_bounds` |
| Arithmetic term of `Ω` | made explicit in the paper's proof | +1 on the pooled bound (one RNE step) and +2 on the logit gap (one per logit) | `accord/rescue.py::omega_bound` |
| Functional cycle model | measured latencies | constants `cost_plane = 1`, `cost_checker = 4`, `cost_replay = 2`, `cost_commit = 8`; used to exercise `DeadlineOK`, never reported as a latency | `Contract`, `accord/pipeline.py` |
| Grant token | checker is the only block wired to the GCT (A2) | a keyed MAC in Python and a keyed 64-bit hash in C++; a model of the wire, not a cryptographic or RTL design | `accord/checker.py`, `hls/include/accord_token.h` |
| Accumulator widths | the role formats (q10, q8, q6, q5, q4, q24) | every accumulator between two role formats gets the smallest signed width that holds its worst case, derived from the formats and the frozen tables | `accord/widths.py`, the `W_*` constants of the generated header |
| Deadline counter | `DeadlineOK`: retirement by `T_max` | one saturating age counter per frame in the system, in RTL beside the checker IP; frames are told apart by counting the words of base and output packets | `hw/rtl/accord_deadline_timer.v` |
| Past the deadline | a failed obligation retires `z_B` | the checker IP stops taking packets and retires `z_B` at once; the obligations it did not evaluate are reported as met, `DeadlineOK` as false | `hls/src/accord_checker_top.cpp`, `Gate.retire_base` |
| Stream formats | AXI4-Stream between the blocks | 32-bit words; header with 12-bit frame ID, 16-bit epoch and a 4-bit kind; packet layouts as in `docs/figures/record_layouts.svg` | `hls/include/accord_stream.h`, `accord/stream.py` |
| Payload buffer | in the speculative layer, "q8; guarded read port"; replay of the "current payload; epoch, IDs, CRC" | one dual-port block memory with one slot per frame of the non-reuse window (4 slots of `N` rows); a row is the payload bytes and two tag words (CRC-16 and owner; row epoch and frame ID); the slot of a frame is its frame ID modulo 4. The producer IP writes through port A, the checker IP reads through port B for granted rows only | `hls/include/accord_stream.h`, `hw/pl/accord_overlay.tcl` |
| Frame window | not stated; the paper's frames arrive from the base engine at its initiation interval | the producer IP takes frame `a` only when frame `a − 4` has left the gate (it reads the timer's count of output packets), so a slot is never rewritten while its frame is being served. The driver assigns consecutive frame IDs | `hls/src/accord_producer_top.cpp`, `hw/rtl/accord_deadline_timer.v` |
| Frames that retired before their turn | not stated | the producer IP takes the packet of a frame that has already left the gate (more frames have retired than it has taken) and computes nothing for it; it counts such frames (`skipped`). A frame that exits counts as an exit | `hls/src/accord_producer_top.cpp` |
| Request cost of the gap scheduler | gap gain per cycle, the cost having plane, bank and service terms | one cycle per request (`cost_plane`); the Python scheduler takes a cost function | `accord/certify.py::_pick_gap`, `hls/include/accord_certify.h` |
| The producer's copy of the base logits | the sidecar uses the margins of `z_B` | a copy of the base packet in front of the lattice, on the producer's own stream, so that the base path does not pass through the producer. The checker recomputes every request from its own `z_B` | `accord_stream.h::write_frame` |
| Evidence queue | not in Fig. 1 | 4 packets, the length of the non-reuse window | `contract/gen_contract.py::overlay_params` |
| Stages of the gate with a queue in Fig. 1 (checker 8, GCT 32, replay 16, shadow 3) | queue depths and maximum occupancies | the checker IP serves one frame and one record at a time, so these are loops; the GCT holds the grants of one frame | `hls/src/accord_checker_top.cpp` |
| Output bursts | not given | TLAST on every `burst`-th output packet (a register), so that one DMA transfer receives a burst | `hls/src/accord_checker_top.cpp`, `accord/driver.py` |
| Frame IDs and epochs from the PS | 12-bit IDs, 4-frame non-reuse | IDs count modulo 2^12; the epoch advances when they wrap | `accord/driver.py` |
| Record limit per frame | not given | the checker IP takes at most `4 N` witness records for one frame | `MAX_RECORDS` in `accord_stream.h` |

## Training (paper Sec. 7)

| Item | Paper | Chosen here | Where |
|---|---|---|---|
| Penalties | certifiability, mode, envelope, bank/replay, representation, calibration with weights `(0.4, 0.2, 0.3, 0.1, 0.1, 0.2)` | the weights are the paper's; **all six definitions are choices**: a hinge of the Top-`R` gap against `2Γ̄_t`; a squared deviation of the soft exit rate from a target rate (default 0.74, the base-exit share the paper reports for the optimized design); mean excess of `q`, `k`, shadow messages and correction over their limits; expected payload-bank conflicts; mean squared quantization error; binary cross-entropy of the soft exit decision against base correctness | `accord/train/penalties.py` |
| Objective | not stated | `CE(z_B) + CE(z_B + Δz_G) + Σ w_k penalty_k`, every destination at the maximum degree | `accord/train/loop.py::objective` |
| Optimizer and schedule | AdamW, 360 epochs, cosine decay, 18-epoch warm-up, batch 128, `1e-3 → 1e-5`, weight decay `1e-4` | as stated; the warm-up ramps linearly from `lr_min`, the cosine ends at `lr_min` at the last epoch | `accord/train/schedule.py` |
| Seeds | five predeclared seeds, values not listed | default `0 1 2 3 4` in `slurm/train.sbatch` (`ACCORD_SEEDS`); a placeholder, not the paper's seeds | `slurm/train.sbatch` |
| Train / held-out split | "a recorded 12k-image train/held-out split" | a seeded permutation of the 50,000 CIFAR-100 training images, 12,000 held out, written to a JSON file on first use. The held-out part is used for checks and calibration; the 10,000 test images only for the final evaluation. The wording of the paper admits other readings | `accord/train/data.py` |
| Base engine layout | 0.84M dense-equivalent parameters at 1.44 storage-equivalent bits; q3–q6 roles | seven 3 × 3 convolutions and a linear head with 843,104 dense-equivalent parameters and 3–6-bit weights (mean about 3.5 dense bits). The sparsity and storage packing behind 1.44 bits are not modelled | `accord/model/spec.py::SBESpec` |
| Clipping and step-size QAT | cited | Brevitas' default learned per-tensor scales and statistics-initialised clipping; no separate implementation | `accord/model/sbe.py` |
| Sensitivity-aware bit allocation | cited | greedy allocation on the surrogate `Σ Ω_l 4^{-b_l}` per stored bit, with `Ω_l` the loss increase when layer `l` is rounded to 3 bits; hidden layers only | `accord/train/bitalloc.py`, `accord/train/loop.py` |
| Graph-aware quantization | cited (degree-aware protective masking) | in a training step a source token is protected with a probability that grows linearly with the number of destinations selecting it, from 0 (selected by none) to 0.2 (selected by every other token); a protected source sends its payload and its messages at full precision in that step. Evaluation and export use the integer path only | `accord/model/functional.py`, `accord/model/spec.py` (`protect_min`, `protect_max`) |
| Top-`R` selection in training | not stated | hard in the forward pass, softmax-weighted (temperature 32768) in the backward pass | `accord/model/relation.py` |
| Training-time shifts and ranges | not stated | `s_msg = 4`, `s_out = 2`, shift exponent `κ ≤ 3`, base logits in units of `2^{-8}` | `accord/model/spec.py::RelationSpec` |
| Input pipeline | not stated | per-channel normalisation from the training part of the split, random crop (4-pixel padding) and horizontal flip | `accord/train/data.py` |

## Calibration

The exit threshold, the degree LUT and the output range are contract inputs the paper does not give. The rules
in `accord/export/calibrate.py` are simple starting points, fitted on the held-out split:

* **Exit threshold:** the smallest `θ` for which the frames with margin ≥ `θ` that the base engine classifies
  correctly make up at least 99% of them (whole ties only); nothing exits if no set reaches the target.
* **Degree LUT:** per `(winner, rival, group)` cell, the mean gain in correctness from serving that destination
  alone, smoothed as `sum / (n + 1)`. Degree 2 if the degree-2 gain exceeds 0.02 and is at least the degree-1
  gain; degree 1 if the degree-1 gain exceeds 0.02; otherwise 0. The attribution ignores interactions between
  destinations.
* **Output range:** the `out_quantile` (default 1.0, i.e. the maximum) of the per-frame `max|Δz_G|` over the
  frames that do not exit and have a nonzero correction, and at least 1.

Every number in the calibration report is a held-out statistic and is labelled `"split": "calibration"`.

## Statistics and measurement

| Item | Chosen here |
|---|---|
| Bootstrap | 10,000 replicates, percentile interval, whole bursts resampled within each temperature stratum (`accord/stats/bootstrap.py`) |
| Percentile rule for `T_99`, `T_99.9` | numpy's `higher` method, never optimistic; a parameter (`accord/measure/rails.py`) |
| EDP unit in the reducer | mJ·ms (mean frame energy times the p99 latency) |
| Rails | the caller selects the matched rails; the board script sums the rails it is given |
| Board latency and energy | the Python-driven system, with host call overhead; not the paper's PL-driven measurement (`docs/HARDWARE.md`) |

## Reproduction of the paper's figures and examples

* **Fig. 2 (b, c), constructed example.** The paper does not publish the seed. `accord/demo.py` searches for
  the lowest seed of its own generator whose destination is open after q6, closed after one uniformly
  disclosed plane, and has Eq. (8) depth 3. The example is this repository's and is labelled as such.
* **Figs. 1, 3 and 5.** Every number these figures print is in the ledger (`fig1_dataflow`, `fig3_rates`,
  `fig3a_toolflow`, `breadth.fig5`) and the figures are redrawn from it. The marker positions of Fig. 5 (a) and
  (c) are not printed in the paper; `scripts/read_paper_fig5.py` reads them from the vector graphics of the
  figure and the ledger keeps them to three decimals, which is the plotting precision of the figure and no more.
  Two consistency properties of those points are checked by `scripts/regenerate_numbers.py`: the ClusterViG
  points reproduce the ratios printed in panel (b), and the 48 AEDP values of panel (c) factorise into a factor
  of N times a factor of D.
* **Tables.** `ledger/paper_reported.json` is a transcription of the accepted paper. A quantity the paper does
  not report is left out of the ledger, not filled in.

## Verification gaps that are known

* The level scheduler's "minimum depth" filter could not be told from its mutation on any input tried: over
  25,711 level steps (random and tie-heavy destinations) the ambiguous candidates were never at different
  depths. It is treated as an equivalent mutant and is not among the listed mutants (comment in
  `tests/test_hls_csim.py`).
* The post-HLS RTL proofs (checker, replay, shadow isolation, Commit; SVA with PDR and BMC) and the queue and
  service proofs of Theorem 2 are not reproduced. The shell between the two IPs is proved; the generated RTL of the IPs
  is simulated, against a hostile producer among others, and not proved. `docs/VERIFICATION.md` lists the checks that
  mirror the paper's statements.
* `hls/scripts/run_hls.tcl`, `hw/pl/accord_overlay.tcl` and the interface pragmas have run under recording
  stand-ins only, not in Vitis HLS or Vivado. The Verilog of the two IPs in `hw/gen` comes from another HLS tool
  (`docs/OPEN_HLS.md`): its cycles are counted and its cells estimated with Yosys, and no place and route has confirmed
  200 MHz for it. On the Zynq-7020 of a PYNQ-Z2 open tools place and route it (`docs/PYNQ_Z2.md`).
* The generated IPs do not reset the state the C++ keeps between calls. After `ap_rst_n` the shell starts over and the
  IPs do not, so a reset of the path means loading the bitstream again.
* The PL model (`accord/pl.py`) has no clock. The co-simulation (`hw/sim`) gives it one against the RTL of the
  shell, but the time the two IPs take there is assumed (`bench.Timing`: one cycle per word, the contract's cost
  fields, 2,048 cycles for the trunk). Its statements about the protocol and the shell do not depend on that. Cycle
  counts of the IPs come from the simulation of their generated RTL (`hw/path`).
* The guard band of the deadline (2,032 cycles at the anchor) is a bound counted in loop iterations of the source, at two
  cycles each. On the generated checker IP the longest reaction observed is 918 cycles, over 1,179 deadlines
  (`ledger/rtl_path.json`). For the output of another HLS tool it has to be measured again.
* The producer numbers frames by counting, for its frame window and for skipping frames that have left the gate.
  Both rules rest on the PS sending one frame packet per base packet, in the same order. A lost frame packet
  would cost the frames after it their relation path until a reset; it could not make anything unsafe visible.
