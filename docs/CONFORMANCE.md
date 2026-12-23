# Conformance to the paper

What the paper states about the method and its implementation, where each statement is realised in this
repository, and what checks it. The paper is *ACCORD-IC: Contract-Checked Relation Transactions for Low-Bit
Dynamic CNN–GNN Inference* (ASP-DAC 2027, doi:10.1145/3840404.3848358); section, figure, table and equation
numbers are the paper's.

Three kinds of rows appear:

* **as stated**: the code does what the paper states, and a test or a simulation checks it;
* **choice**: the paper leaves the detail open; the choice made here is named, and
  [ASSUMPTIONS.md](ASSUMPTIONS.md) lists all of them;
* **not reproduced**: the statement is about synthesised hardware, generated RTL or the board, which need the
  vendor tools and the Ultra96-V2.

## Contract and arithmetic (Sec. 3)

| Paper | Here | Checked by |
|---|---|---|
| Reference scores `s_ij = q_iᵀk_j + b_ij` in `C_q10`, q10 words, round to nearest even (Eq. 1) | `accord/certify.py::scores`, `accord/arith.py::rne_shift`; `hls/include/accord_arith.h` | `tests/test_arith.py` against exact rational rounding; golden vectors bit for bit |
| Eligible pool `C_i`: all 15 other tokens at the anchor | `Contract.cand`; the checker recomputes bounds for every candidate of the pool | `tests/test_checker.py`; mask-coverage rejection reason `masks` |
| Deterministic tie order (score, source, coordinate) | two frozen keys per token, `tie_source` and `tie_coord`; larger score first, then the smaller source key, then the smaller coordinate key. The rank used in comparisons is derived from the two keys | `tests/test_contract.py::test_tie_order_is_score_then_source_then_coordinate`; tie frames in both golden suites, one contract with a shuffled two-level order; mutant "checker accepts the wrong tie order" |
| Request rule `R_i = L(a, b★, γ_i, π_i, τ_i) ∈ {0, 1, 2}` from winner, rival, candidate group, packet class and service class | a five-axis frozen table `lut[a][b★][γ][π][τ]` and three class tables `gamma`, `pi`, `tau` per destination | `tests/test_contract.py`, `tests/test_export.py` (fit of the table); the checker rejects a witness whose request differs (reason `request`) |
| Admissible committed-degree vectors, `Adm_C` | `Gate.adm_c`: every committed degree is 0 or the request, or 1 after a checked rescue | `tests/test_pipeline.py`; mutant "gate skips Adm_C" |
| Replay ownership and the Commit rule are part of the contract | `accord/gate.py`, `hls/src/accord_gate.cpp` | below |
| Anchor: `N = 16`, `D = 128`, `d_s = 16`, `d_c = d_m = 24`, `(b_p, b_r) = (6, 10)`, `R_max = 2`, `B = 2`, `T_max` = 80k cycles | `accord/config.py::Anchor` | `tests/test_theory.py`, `tests/test_widths.py` |
| Producer and checker are generated from the same manifest | one manifest (`Contract.to_json`) → `contract/gen_contract.py` → one header that every kernel includes, and the parameters of the block design | header reproducible and checked (`--check`); the testbench refuses vectors of another contract |

## Low-bit certification (Sec. 4)

| Paper | Here | Checked by |
|---|---|---|
| q6 proposal code plus four residual planes, disclosed most significant first | `accord/certify.py`: `prefix_mask`, `lo_hi`, `q6_scores` | `tests/test_certify.py`, `tests/test_theory.py` |
| Interval bounds over disclosed planes (Eq. 5) | `certify.bounds`; an independent implementation in `checker.interval_bounds`. Both endpoints are rounded with the contract's rounding, which is monotone, so the interval stays sound and collapses to the exact score at full disclosure | the two implementations agree; soundness for every completion of the hidden bits (Lemma 1) by enumeration |
| Closure (Eq. 6), ties at full disclosure, pruning (Eq. 7) | `certify.closes`, `certify.pruned_mask`; `checker.closure` | `tests/test_certify.py`, `tests/test_checker.py`; mutants "checker skips closure", "checker skips tie flag" |
| Width contraction per plane (Lemma 2), certifiable depth `T_cert` (Lemma 3, Eq. 8), Proposition 1, Corollary 1 | closed forms in `accord/theory.py` | against interval arithmetic and the values the paper prints (`tests/test_theory.py`, `scripts/regenerate_numbers.py`) |
| CA-ARCS (Algorithm 1) with gap-gain and level-synchronous plane requests | `certify.ca_arcs`, schedulers `gap` and `level`; `hls/include/accord_certify.h` | bit for bit in C simulation; with unlimited slack the result is the reference set |
| Requests ordered by gap gain per cycle (Algorithm 1), the cost having plane, bank and service terms | the candidate of highest gain per cost is revealed next, by exact integer comparison (`certify._pick_gap`). **choice**: every request costs one cycle, since the paper gives no values for the three terms; the Python scheduler takes a cost function, the C++ kernel has the uniform cost built in | the order does not affect validity (Lemma 1): every accepted identity is checked against the reference set under both schedulers |
| `T_stop`: the deepest plane disclosed before closure, rescue or refusal, "which the hardware records" | the producer IP counts stopping depths, candidate planes `W` and query planes `WQ` (`PC_STOP0 + t`, `PC_W`, `PC_WQ`), readable over AXI4-Lite | `tests/test_stream.py`, `tests/test_driver.py`: the counters sum to the requests |
| `T_stop ≤ T_cert` under level-synchronous service; tested empirically for gap-gain ordering | model study `depth_vs_gap` (`scripts/run_studies.py`): 24,000 destinations, no violation for either scheduler | `ledger/model_studies.json`, `tests/test_model_campaign.py` |

## Witness, checker and grant (Sec. 5, Table 2)

| Paper | Here | Checked by |
|---|---|---|
| Witness fields: frame, epoch, destination, `R_i`, digest, proposal, claim, disclosure masks, tie claim, rescue flag | `accord/witness.py`; on the wire `pack_witness` (8 words at the anchor) | round trip (`tests/test_stream.py`) |
| Assumption A5, canonical evidence: the checker consumes the q10 words and q8 payloads of the frozen trunk for the current frame and does not re-derive them | the trunk sits in the producer IP. The score words reach the checker IP in the evidence packet, the payloads through the read port of the payload buffer. The checker IP enforces format and currency: packet length, frame ID and epoch, every word inside q10; frame ID, epoch, owner and CRC of every row it reads | out-of-format evidence, packets of other frames and epochs, and rows of other frames are refused (top-level tests, `tests/test_stream.py`) |
| The checker recomputes ownership, epoch and digest, `R_i` from the LUT, bounds for all `j ∈ C_i`, closure, cardinality, mask coverage, tie order and the rescue predicate, "trusting none of the proposer's bounds or coverage" | `accord/checker.py::Checker.check`, `hls/src/accord_checker.cpp`: the checks run in a fixed order and the first that fails names one of eleven rejection reasons | every reason occurs in both golden suites; 14 kinds of rewritten witness in the campaigns; bits flipped at random in the records (`tests/test_stream.py`) |
| "token to GCT only"; the checker is the sole grant source | in the checker IP the grant goes from the checker function to the Graph Commit Table and has no port; in the kernels a grant also carries a tag only the checker source can form | no net of the block design carries a grant (`tests/test_overlay_flow.py`); forged, modified, copied and replayed grants refused by the GCT |
| One verdict per destination and frame | `Checker` keeps the decided destinations | mutant "checker allows a second verdict per destination" |

## Payload, replay and Commit (Sec. 3, Fig. 1, Eqs. 2–3)

| Paper | Here | Checked by |
|---|---|---|
| Replay of the "current payload; epoch, IDs, CRC" (Fig. 1); `ReplayOK` needs current-frame payload with valid epoch, ownership and CRC (Sec. 3) | each payload row carries its frame ID, its epoch, its owner (source token) and a CRC-16, and replay checks all four for every granted row | a granted row of another frame, epoch or owner, or with a wrong CRC, fails `ReplayOK` (golden suites, campaigns, top-level tests) |
| Payload buffer in the speculative layer: "q8; guarded read port" (Fig. 1) | `payload_buffer`, a block memory of the speculative layer with 4 frame slots of 16 tagged rows. The producer IP writes a frame's rows through port A; the checker IP holds port B, the read port. No stream carries payload and the PS has no port to the buffer | the block design read back from the script: one memory, the two ports, no other connection (`tests/test_overlay_flow.py`); the payload words of the C++ top levels equal the model's (`tests/test_stream.py`) |
| "payload read only after grant"; no message or shadow write without a checker grant either | the read port is used in one place, the replay loop over the entries of the GCT: one read per granted row and frame. Messages loop over the same entries | rows nobody was granted, and the other slots, hold arbitrary words and nothing changes; the model's read log equals the granted rows; the row counter of the checker IP moves by the granted rows; mutants "replay reads every row of the slot", "replay reads a granted row once per grant"; attack classes "memory: …" stop at replay or are never read |
| A slot of the payload buffer serves one frame at a time (not stated in the paper) | **choice**: the slot of a frame is its frame ID modulo 4, and the producer takes frame `a` only when frame `a − 4` has left the gate (its frame window, from the timer's count of output packets). A producer that ignores the window overwrites rows still needed: the earlier frame fails `ReplayOK` and retires `z_B` | the producer stops at the window and goes on when a frame retires; an overwritten slot fails replay and nothing else becomes visible (top-level tests, `tests/test_stream.py`); mutants "producer IP ignores the frame window", "the frame window is one frame too wide", "replay reads the slot of another frame" |
| Work for a frame that has already retired (not stated in the paper) | **choice**: the producer skips a frame that has left the gate before the producer came to it. The frame has retired `z_B` at its deadline, and its result could no longer be used | C++ testbench, stream comparison and 4 mutants; the overload runs of the co-simulation |
| Messages `m_i = Sat(Σ Q_msg(g·2^κ·B_β p_j))`, correction `Δz_G = Q_out(W_G ρ(N⁻¹ Σ m_i))` (Eq. 3) | `accord/graph_int.py`, `hls/include/accord_graph.h` | golden vectors; mutants for the saturation, the ReLU and the rounding |
| One atomic Commit: `c = Adm_C ∧ ReplayOK ∧ RangeOK ∧ DeadlineOK ∧ no checker fault`; `z = z_B + c·Δz_G` (Eq. 2); a failed obligation retires `z_B` | `Gate.commit`, once per frame; the checker IP writes the output packet exactly once | every obligation fails in some golden case; a second Commit has no effect; mutants for each obligation |
| Omission-bounded 2→1 rescue (Eqs. 12–13) | `accord/rescue.py`; the checker keeps its own omission budget | the bound holds against real omissions; mutant "omission bound loses one unit" |

## Implementation (Sec. 3, Fig. 1, Fig. 3a, Table 4, Sec. 7)

| Paper | Here | Checked by |
|---|---|---|
| Producer and checker are "distinct HLS IPs generated from the same manifest", so that grant authority and recomputation are physically separate; Fig. 3a: "HLS: 2 IPs", producer and checker | `accord_producer` and `accord_checker`, two HLS projects with disjoint sources; scripts for Vitis HLS and for an open HLS tool, whose Verilog is in `hw/gen` | include closure of each IP; each IP links from its own sources alone; the HLS script builds one project per IP; both IPs as RTL give the words of the reference (`tests/test_hls_csim.py`, `tests/test_overlay_flow.py`, `tests/test_path.py`) |
| Three trust layers: base path, speculative, trusted gate | cells of the block design by layer; the trusted layer is the checker IP and the deadline timer, the speculative layer the producer IP, its two queues and the payload buffer | structure read back from the script: nothing of the speculative layer drives a pin of the checker, the timer or the output path; the one signal into the speculative layer is the count of retired frames |
| Base FIFO, strict priority, "never stalled by the sidecar" | the base packets reach the checker IP through the Base FIFO only; the producer gets its copy on its own DMA channel; the checker IP reads the producer's queues without blocking | a producer that sends nothing, or stops inside a packet: every frame still retires, with `z_B` (`tests/test_driver.py`, top-level tests) |
| Queue depths (Fig. 1): Base FIFO 4, proposal and witness 32, output 4 | depths of the shell's queues, in packets; **choice**: the queues are RTL of this repository (`hw/rtl/accord_axis_fifo.v`), so that what is built is what is simulated and proved | `tests/test_overlay_flow.py` for two contracts; the three queue sizes proved by k-induction; highest occupancies recorded by the co-simulation and readable on the board through the probe |
| Queue depths of the gate's stages (Fig. 1): checker 8, GCT 32, replay 16, shadow 3 | **choice**: the checker IP serves one frame at a time and one record at a time, so these stages are loops, not queues. The Graph Commit Table holds the at most `N` grants of the frame being served, which fits the paper's 32 (`static_assert`); replay reads at most `N` rows per frame, 16 at the anchor | — |
| 12-bit frame IDs, 4-frame non-reuse (Table 4) | 12-bit ID and 16-bit epoch in every packet header; the checker IP refuses an ID used by one of the last 4 frames (the frame fails closed). The driver counts IDs modulo 2^12 and advances the epoch when they wrap. The payload buffer has one slot per frame of this window | reuse inside the window fails closed, the ID is free after it (C++ and model); packets of the same ID in another epoch are dropped; consecutive IDs lie in different slots, also across the wrap |
| Clock 200 MHz, deadline `T_max` = 0.40 ms = 80k cycles (Table 4) | `DeadlineOK` from `hw/rtl/accord_deadline_timer.v`, one age counter per frame in the system; block design at 200 MHz with a timing gate. **choice**: the checker IP looks at the timer between any two pieces of its work, the last time in the Commit itself, and the timer expires a guard band before `T_max` (2,032 cycles at the anchor), so that what follows a look still ends by `T_max` | RTL simulation with 14 mutants and a proof; co-simulation of the deadline and of a silent producer; on the generated RTL a deadline in every phase of the service and a burst that is too long |
| Queue occupancies and latency are reported for the design (Fig. 1, Table 4) | **addition**: a probe in the shell lets the PS read the occupancy of every queue (now and at most), the time of every frame in the system as a histogram, and the words through the two ports of the payload buffer. It has no path into the data path | proved; its registers equal a count at the pins in every co-simulation run; the cone check shows that it drives nothing but its own bus |
| Stall bounds: AXI ≤ 256, bank conflict ≤ 4, output arbitration ≤ 2 cycles (Table 4, configured) | recorded in `accord/config.py::Envelope`. They are premises of the paper's retirement proof and are not enforced by logic here. The payload buffer has one write port and one read port and serves one row at a time, so no access waits for another | — |
| Role formats: q10 score words, q6 proposal codes, q8 payloads, q5 gates, q4 shifts, q24 shadow state | stored values have these widths (`ap_int` in synthesis); accumulators have widths derived from them and the tables (`accord/widths.py`) | C simulation with every narrowed signal range-checked and with `ap_int` storage and datapaths; a table outside its format is refused |
| Inference runs in the PL at 200 MHz; "the PS only does DMA and control" | the two IPs run stream to stream; `accord/driver.py` makes three DMA transfers per burst and reads counters. **addition**: it can size its bursts from the frame interval the probe reports, so that no frame waits past its deadline; in the paper the base engine delivers the frames at its own interval | the driver has no call that reaches a witness, a grant or a payload row, and the block design gives the PS no port to the payload buffer |
| Stable Base Engine: FINN dataflow build, q3–q6 | QONNX export of the base engine (`accord/export/to_qonnx.py`), FINN build script (`accord/export/finn_build.py`) | the exported graphs equal the Brevitas modules (`tests/test_qonnx_export.py`). **not reproduced**: the FINN build |
| Post-route ownership, initiation interval, tails, slack (Table 4, Fig. 3) | values in `ledger/paper_reported.json`, plotted from there. For the generated RTL of this repository: a frame every 19,254 cycles at the paper's load, against the paper's frame interval of 31,000 | cycles counted in simulation (`ledger/rtl_path.json`), cells estimated with Yosys. **not reproduced**: Vitis HLS, place and route, slack |
| Post-HLS proofs: SVA with PDR and BMC on generated RTL; retirement proof | proofs and cone checks of the RTL around the IPs (`hw/formal`); the generated RTL of the IPs is simulated under attack, not proved | **not reproduced** for the two IPs; their statements are checked at model level, on the C++ and in simulation of the RTL (`VERIFICATION.md`) |

## Training (Sec. 7)

| Paper | Here | Checked by |
|---|---|---|
| Brevitas QAT → QONNX; roles q3–q10; AdamW, 360 epochs, cosine decay, 18-epoch warm-up, batch 128 | `accord/model/`, `accord/train/` | `tests/test_torch_model.py`, `tests/test_train_numpy.py`: the torch model equals the integer pipeline in evaluation mode; one training step is finite |
| Six penalties with weights (0.4, 0.2, 0.3, 0.1, 0.1, 0.2) | the weights are the paper's; **choice**: the six definitions | `tests/test_train_numpy.py` |
| Graph-aware quantization (cited) | degree-aware protective masking in training: a source token is protected with a probability that grows with the number of destinations selecting it, and a protected source sends its payload and messages at full precision in that step. **choice**: the two ends of the probability (0 and 0.2) | `tests/test_model_functional.py`, `tests/test_torch_model.py`: masks only in training, the integer path unchanged |
| Sensitivity-aware bit allocation (cited) | `accord/train/bitalloc.py`; **choice**: the surrogate | `tests/test_train_numpy.py` |
| Accuracy, energy, latency (Tables 5–6, Figs. 4–5) | values in the ledger; the statistics that produce the paper's intervals and bounds are implemented (`accord/stats/`) | 183 derived numbers recomputed (`scripts/regenerate_numbers.py`). **not reproduced**: no model was trained to convergence and nothing was measured |

## Guarantees (Table 3) at the level this repository reaches

| Guarantee | Model and C++ | Hardware |
|---|---|---|
| G1 identity: a committed destination uses its reference Top-`R` set | Lemma 1 by enumeration; brute-force q10 reference in the seeded campaigns: no identity event in 5.2 million frames (82.8 million rank decisions) on the anchor contract | proofs on RTL: not reproduced |
| G2 visibility: nothing visible before the one Commit; grants only from the checker | forged and replayed grants, 23 fault classes: 2.63 million injected faults, none escaped | no grant port exists in the block design, and payload reaches the trusted layer through the read port only; 400 frames of a hostile producer on the generated RTL show nothing the evidence does not support; proofs on RTL: not reproduced |
| G3 a checked rescue keeps its winner; a failed frame retires `z_B` | omission bound against real omissions; every failed obligation retires `z_B` | — |
| G4 every frame retires once, by `T_max` | each frame retires exactly once; a silent producer and an expired deadline retire `z_B` | the deadline timer proved; on the generated RTL every one of 1,179 deadlines ends within the guard band, and an overrun burst before `T_max`; the queue and arrival proofs: not reproduced |

The campaign counts are those of `ledger/model_campaign.json` (model level, synthetic frames; they are not
the paper's board campaigns).
