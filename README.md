# ACCORD-IC

**Contract-checked relation transactions for low-bit dynamic CNN–GNN inference**

The implementation of the ASP-DAC 2027 paper *ACCORD-IC: Contract-Checked Relation Transactions for Low-Bit Dynamic
CNN–GNN Inference* by Abdolvahab Khalili Sadaghiani (Linköping University) and Jose Nunez-Yanez (Linköping
University and Universidad Politécnica de Madrid),
[doi:10.1145/3840404.3848358](https://doi.org/10.1145/3840404.3848358). The repository also holds **GNNACC**, a
separate quantised graph-layer accelerator for the Ultra96-V2 ([`gnnacc/`](gnnacc/)).

[![License: MIT](https://img.shields.io/badge/license-MIT-2a78d6.svg)](LICENSE)
[![DOI](https://img.shields.io/badge/DOI-10.1145%2F3840404.3848358-2a78d6.svg)](https://doi.org/10.1145/3840404.3848358)
![ASP-DAC 2027](https://img.shields.io/badge/ASP--DAC-2027-5b3a8e.svg)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-1f5a96.svg)
![C++17 · Vitis HLS](https://img.shields.io/badge/C%2B%2B17-Vitis%20HLS-8f4a00.svg)
![Ultra96-V2](https://img.shields.io/badge/board-Ultra96--V2-4d4d4d.svg)

A dynamic CNN–GNN selects, for each of N tokens, its Top-R neighbours from reference scores
`s_ij = q_iᵀk_j + b_ij` in a 10-bit contract (q10). Near a rank boundary one least significant bit can swap a
neighbour, and with it the payload that is read and the class that is predicted. ACCORD-IC keeps the 10-bit
guarantee at a fraction of its cost: an untrusted sidecar proposes the neighbour sets from 6-bit codes, discloses
residual bit planes only where a set is not yet certain, and hands a *witness* to an independent checker. Only the
checker can mint a grant, and one atomic Commit per frame makes the correction visible or retires the base logits
`z_B`.

<img src="docs/figures/system_overview.svg" width="100%" alt="One frame's relation transaction by trust layer">

*Figure 1. One frame's relation transaction by trust layer, drawn from the code: every block names the module that
implements it in `accord/`. The witness crosses the permission boundary (1); only the independent checker grants
(2); the GCT, replay, messages and shadow state use granted payload only (3–5); one atomic Commit per frame makes
`z_B + Δz_G` visible or retires `z_B` (6). Every block reads the frozen C_q10 contract.*

### At a glance

Values reported in the paper (`ledger/paper_reported.json`) for the optimized CIFAR-100 build on the Ultra96-V2:

| | |
|---|---|
| Top-1 accuracy | **93.0 %** at **0.158 ms** p99 latency |
| Requested neighbour selections certified at 6 bits | **87 %** |
| Against matched full-q10 service | accuracy-equivalent within ±0.25 pp, at **51.0 %** lower p99 energy–delay product |
| Trusted gate | **12.5 %** of the system's LUTs, 7 of 75 DSPs |
| Relation path | +0.06 mJ per frame for **+6.4 pp** Top-1 over the base engine |

The code here reproduces the protocol bit for bit in an integer reference model and in C++, builds the relation
path as the paper's two HLS IPs with their queues and the payload buffer, simulates the RTL between the two IPs
cycle by cycle and proves it with open tools, recomputes the paper's 183 derived numbers from their inputs, and
plots the values the paper reports from the ledger.
[Compatibility with the paper](#5-compatibility-with-the-paper) maps the paper's statements to the code, and
[Three kinds of numbers](#three-kinds-of-numbers) keeps reported, simulated and measured values apart.

## Contents

1. [The relation transaction](#1-the-relation-transaction)
2. [Certifying identity at low precision](#2-certifying-identity-at-low-precision)
3. [From a trained network to the contract](#3-from-a-trained-network-to-the-contract)
4. [The hardware side: two HLS IPs, their queues and the payload buffer](#4-the-hardware-side-two-hls-ips-their-queues-and-the-payload-buffer),
   with [the shell in RTL](#the-shell-the-rtl-between-the-ps-and-the-two-ips): simulated cycle by cycle, proved, estimated
5. [Compatibility with the paper](#5-compatibility-with-the-paper)
6. [What the paper reports, recomputed where the code can](#6-what-the-paper-reports-recomputed-where-the-code-can)
7. [Verification](#7-verification)
8. [GNNACC: a quantised graph-layer accelerator](#8-gnnacc-a-quantised-graph-layer-accelerator)
9. [Where the paper's parts are](#9-where-the-papers-parts-are) · [Repository map](#repository-map) ·
   [Quick start](#quick-start) · [Three kinds of numbers](#three-kinds-of-numbers) · [Figures](#figures) ·
   [Citation](#citation) · [License](#license)

## 1. The relation transaction

A frame runs entirely in the programmable logic, through two IPs. The producer IP is the speculative layer: it
runs the integer trunk, proposes neighbour sets from q6 codes and certifies them with CA-ARCS. The checker IP is
the trusted gate: it recomputes everything a witness claims from the contract and the canonical evidence, keeps
the grants in its own Graph Commit Table, replays granted payload and commits once. The payload stays in the
payload buffer of the speculative layer until a grant names it. The PS only moves packets.

<img src="docs/figures/frame_sequence.svg" width="100%" alt="One frame through the two IPs and the payload buffer">

*Figure 2. One frame through the two IPs. The base packet goes to the checker IP through the Base FIFO; the
producer gets its own copy and the lattice on a separate channel. A frame that passes the exit test retires its
base logits at once. Otherwise the producer writes the payload rows into the payload buffer and sends the
evidence packet (score words) and one witness record per requested destination; the checker IP checks and
grants, reads the granted rows through the read port, replays them and commits. Past the deadline a frame
retires `z_B`. The 74 % exit rate is the paper's (optimized build).*

<img src="docs/figures/checker_obligations.svg" width="100%" alt="The checker's obligations in order">

*Figure 3. The checker's obligations in the order `accord/checker.py` evaluates them; the first that fails names
the verdict's reason code. The codes are the same in `accord/stream.py` and `hls/include/accord_types.h`, and
the figure script asserts that they agree. Only a witness that passes every check earns a grant.*

<img src="docs/figures/gate_commit.svg" width="100%" alt="The trusted gate and the Commit">

*Figure 4. The trusted gate (`accord/gate.py`): what the GCT accepts, what replay checks for every granted payload
row, how the messages and the correction stay in shadow state, and the single Commit, whose five conditions the
gate recomputes itself.*

## 2. Certifying identity at low precision

A q10 word splits into a q6 code and four residual planes. Interval arithmetic over the disclosed bits bounds
every score; once the bounds separate the requested Top-R from the rest of the pool, the set is certified for
every value the hidden bits could take (Lemma 1).

<img src="docs/figures/bitplane_split.svg" width="100%" alt="Bit-plane split and residual intervals">

*Figure 5. The bit-plane split behind Eq. (4). (a) A q10 word is its q6 code plus four residual planes disclosed
most significant first. (b) The residual interval and the score-width budget Γ_t after t planes. (c) The
worst-case term budget of Eq. (4): the q6 × q6 term holds 94.4 %. Numbers from `accord/theory.py`.*

<img src="docs/figures/ca_arcs_flow.svg" width="100%" alt="CA-ARCS flow">

*Figure 6. CA-ARCS for one destination (Algorithm 1, `accord/certify.py`): prune, reveal the most useful plane,
re-bound, until the requested Top-R closes or the slack runs out. The result is a full-degree witness, a 2→1
rescue witness or a refusal; all three go to the checker.*

<img src="docs/figures/certification.svg" width="100%" alt="Low-bit certification, after the paper's Fig. 2">

*Figure 7. Low-bit certification, redrawn after the paper's Fig. 2 by `scripts/make_figures.py`. (a) Bit-product
bands and the paper's measured reach probabilities. (b, c) A constructed closure example whose seeded operands
have the properties of the paper's example: open after q6, closed after one plane, Eq. (8) needing three. (d) The
paper's measured stopping-depth tail.*

<img src="docs/figures/certification_depth.svg" width="100%" alt="Width per plane and certifiable depth">

*Figure 8. Why disclosure terminates (`accord/theory.py`). (a) Lemma 2: the worst-case interval width Γ_t more
than halves with each disclosed plane. (b) Eq. (8): the planes needed for a boundary gap Δ. The steps sit at
2Γ_t, at least a factor of two apart, so each halving of the gap costs at most one more plane.*

<img src="docs/figures/rescue_bound.svg" width="100%" alt="Omission-bounded rescue">

*Figure 9. Omission-bounded 2→1 rescue (Eqs. 12–13, `accord/rescue.py`): the bound Ω_{a,b} on how far omitted
messages can move the winner–rival gap, in integer arithmetic with ceilings, and the three places that evaluate
the predicate independently.*

## 3. From a trained network to the contract

<img src="docs/figures/training_export.svg" width="100%" alt="Training and export path">

*Figure 10. Training and export (`accord/train`, `accord/export`): the recipe of the paper's Sec. 7 with its six
penalty weights, bit allocation, and the export of the integer tables and a held-out calibration split to the
contract. The base engine goes to QONNX and FINN.*

<img src="docs/figures/contract_flow.svg" width="100%" alt="One frozen contract shared by every part">

*Figure 11. One frozen C_q10 manifest feeds the integer reference, the C++ kernels (through a generated header) and
the PS side; the golden vectors, the header check and the functional-model test keep them equal.*

## 4. The hardware side: two HLS IPs, their queues and the payload buffer

In the paper the producer and the checker are "distinct HLS IPs generated from the same manifest", which keeps
grant authority and recomputation physically apart (Sec. 3). Here they are `accord_producer` and `accord_checker`
(`hls/src/accord_*_top.cpp`): two Vitis HLS projects with disjoint sources, free-running, stream to stream.
Between them lie the witness and evidence queues and the payload buffer of the paper's Fig. 1, a memory of the
speculative layer with a guarded read port. [docs/HARDWARE.md](docs/HARDWARE.md) describes the design and the
build.

<img src="docs/figures/hw_ips.svg" width="100%" alt="Block design of the relation-path overlay">

*Figure 12. The block design that `hw/pl/accord_overlay.tcl` builds, by trust layer. Nothing of the speculative
layer is on the base path, and a grant has no net. The payload buffer belongs to the speculative layer: the
producer IP writes it, and the checker IP reads it for granted rows only. The queues, the payload buffer, the
timer and the probe (dashed inner outline) are instances inside one cell, the RTL shell of Figure 15. Queue
depths in packets are the paper's (Fig. 1); depths in words are generated from the contract.*

<img src="docs/figures/record_layouts.svg" width="100%" alt="Stream packets and the payload buffer word by word">

*Figure 13. Every stream packet and the payload buffer word by word. A payload row carries its replay tags
(frame ID, epoch, owner, CRC) and lies in the slot of its frame. `accord/stream.py` and
`hls/include/accord_stream.h` produce the same words, and a test compares them on both design points.*

<img src="docs/figures/deadline_timer.svg" width="100%" alt="The deadline timer of the trusted layer">

*Figure 14. The deadline timer (`hw/rtl/accord_deadline_timer.v`): one age counter per frame in the system gives
the checker IP its `DeadlineOK` input, and the count of retired frames gives the producer IP its frame window. It
expires a guard band before `T_max` (Figure 21). Proved by k-induction and simulated with Icarus Verilog;
fourteen mutated timers are each caught by the testbench and by the proof.*

### The shell: the RTL between the PS and the two IPs

Everything in the design that is neither the PS nor one of the two HLS IPs is one RTL module, the *shell*
(`hw/rtl/accord_pl_shell.v`): the four stream queues, the payload buffer, the deadline timer and a probe the PS
can read. The block design instantiates it as it is, so what is simulated and proved is what is built. Checking
it needs no vendor tool: `make hw-open` lints it, co-simulates it with cycle-level models of the two IPs and the
PS (Icarus Verilog, cocotb), proves its blocks (SymbiYosys, Z3), reads the separation of its layers from its
netlist and estimates its cells (Yosys). [docs/SIMULATION.md](docs/SIMULATION.md) describes the runs and what
they showed; [docs/LANDSCAPE.md](docs/LANDSCAPE.md) compares the repository with similar ones and gives the
order of what remains.

<img src="docs/figures/pl_shell.svg" width="100%" alt="The shell of the relation path">

*Figure 15. The shell: seven instances in four groups. Each block shows its size at the anchor parameters, its
cell estimate from Yosys (an estimate without placement or timing, not a Vivado result) and the proof of its
properties at these parameters. No logic joins the groups; the dashed lines are what the timer watches and the count of retired
frames.*

<img src="docs/figures/layer_cones.svg" width="100%" alt="Which inputs of the shell reach which outputs">

*Figure 16. Which inputs of the shell can reach which outputs, read from its flattened netlist. An empty cell
means that no path exists: nothing the producer drives reaches the base path, the output path or the deadline
timer, the read port of the payload buffer cannot change the memory, and the probe sees handshakes only. A test
puts five leaks into the shell, one per boundary; each is found.*

<img src="docs/figures/cosim_bench.svg" width="100%" alt="The co-simulation bench">

*Figure 17. The co-simulation bench (`hw/sim`). The shell is RTL. The two IPs are timed models: their decisions
come from the integer reference, their words are handshakes and memory accesses at the pins. The PS is a model
at the pins, or `accord/driver.py` itself. The time between words is an assumption, so the cycle counts of
Figures 18 to 22 are not measurements; what a run is compared with does not depend on them. Two runs put random
delays everywhere and get the same results, on two contracts with shells of different sizes.*

<img src="docs/figures/cosim_frames.svg" width="100%" alt="Frames through the shell, cycle by cycle">

*Figure 18. The first four frames of the recorded smoke run, cycle by cycle: what the producer and the checker do
(models), and what waits in the queues of the shell (RTL). The checker takes words as they arrive, so the
evidence and witness queues stay nearly empty. All 24 frames of the run equal the untimed reference in every
output word, counter, row read and word of the payload memory.*

<img src="docs/figures/cosim_backpressure.svg" width="100%" alt="Backpressure from the PS">

*Figure 19. The PS stops taking output packets. The output queue fills, the checker waits, the count of retired
frames stops, and the producer stops at its frame window of four frames. No queue exceeds what it holds, nothing
is lost, and the twelve frames equal the reference.*

<img src="docs/figures/cosim_deadline.svg" width="100%" alt="A frame retired at its deadline">

*Figure 20. A producer that is too slow for one frame. The frame retires its base logits when the RTL timer
expires; what the producer sends for it later is dropped by frame ID, and the next frames commit. With the
producer silent, every frame retires at its deadline and the base stream never waits.*

<img src="docs/figures/cosim_guard.svg" width="100%" alt="The guard band of the deadline">

*Figure 21. Why the timer expires before `T_max`. The checker looks at the timer for the last time before replay.
Without a guard band, a frame that passes that look on cycle 80,000 commits and retires 141 cycles late; with
the guard band of 220 cycles the same frame retires before `T_max`. The band is a parameter of the block design
and has to be confirmed against the HLS latency of replay and Commit.*

<img src="docs/figures/cosim_overload.svg" width="100%" alt="Overload">

*Figure 22. Frames arriving faster than the PL serves them, with models that take about the paper's 31.0k cycles
per frame. (a) A what-if: a producer that goes on computing for frames that have retired loses a second burst as
well. (b) As built: the producer IP skips frames that have left the gate before it came to them. (c) As built,
with the PS driver: it reads the frame interval from the probe and sizes its bursts, and every frame commits.*

<img src="docs/figures/word_lengths.svg" width="100%" alt="Word lengths of the relation path">

*Figure 23. Word lengths. Stored values carry the role formats of the paper; every accumulator between them has
the smallest signed width that holds its worst case, derived from the formats and the frozen tables
(`accord/widths.py`). The C simulation runs with every narrowed signal checked and with `ap_int` word lengths.
Values for the contract of the C simulation.*

<img src="docs/figures/queues_tails.svg" width="100%" alt="Queues, latency tails and LUT ownership on the transaction path">

*Figure 24. The transaction path with the queue depth and maximum occupancy of every stage, the conditional
latency tails, the payload buffer with its guarded path to replay, and the post-route LUT ownership of the
optimized build, after the paper's Fig. 1 (values reported in the paper).*

<img src="docs/figures/toolflow.svg" width="100%" alt="Compile-time toolflow and the repository entry point of each step">

*Figure 25. The paper's compile-time toolflow (Fig. 3a) with the counts it reports, the file of this repository
behind each step, and what exercises the step without the vendor tools or a board.*

<img src="docs/figures/ownership.svg" width="100%" alt="Post-route ownership by trust layer">

*Figure 26. Post-route resource ownership by trust layer and the totals of the controls, as reported in the paper
(Table 4). The trusted gate holds 12.5 % of the optimized build's LUTs.*

<img src="docs/figures/latency_budget.svg" width="100%" alt="Latency budget">

*Figure 27. Latency at 200 MHz against the 80k-cycle deadline, and the conditional tail of each stage, as reported in
the paper (Fig. 3c, Table 4).*

The two IPs, the timer and the scripts have run in C simulation, in RTL simulation and under recording stand-ins
for the tools; they have not been synthesised or run on a board ([docs/HARDWARE.md](docs/HARDWARE.md) says what
was run for each piece).

## 5. Compatibility with the paper

[docs/CONFORMANCE.md](docs/CONFORMANCE.md) goes through the paper statement by statement. The parts of the
implementation the paper pins down, and where they are:

| The paper states | In this repository |
|---|---|
| Producer and checker are distinct HLS IPs generated from the same manifest (Sec. 3, Fig. 3a) | `accord_producer`, `accord_checker`; one header and the block-design parameters from `contract/gen_contract.py` |
| The checker is the sole grant source; "token to GCT only" (Table 2) | the grant is minted and consumed inside the checker IP and has no port |
| Request rule `R_i = L(a, b★, γ_i, π_i, τ_i)`; tie order (score, source, coordinate) (Sec. 3) | a five-axis table with three class tables; two tie keys per token |
| Payload buffer in the speculative layer: "q8; guarded read port"; "payload read only after grant" (Fig. 1) | a block memory between the IPs: the producer IP writes it, the checker IP reads a row only for a granted entry; no stream carries payload |
| Replay of the "current payload; epoch, IDs, CRC" (Fig. 1) | four tags on every payload row (frame ID, epoch, owner, CRC), checked for every row read |
| Base FIFO, strict priority, never stalled by the sidecar (Fig. 1) | the base path has no producer cell, and the checker IP never blocks on the producer |
| Queue depths: Base FIFO 4, proposal and witness 32, output 4 (Fig. 1) | the FIFO depths of the block design |
| 12-bit frame IDs, 4-frame non-reuse; 200 MHz; `T_max` = 80k cycles (Table 4) | header format, the checker IP's ID rule, four frame slots in the payload buffer, the deadline timer, the clock of the block design |
| Role formats q10, q8, q6, q5, q4, q24 (Fig. 1, Sec. 3) | typed storage; accumulator widths derived from them |
| Inference runs in the PL at 200 MHz; "the PS only does DMA and control" (Sec. 7) | `accord/driver.py`: three DMA transfers per burst, counters |
| Graph-aware quantization in training (Sec. 7) | degree-aware protective masking in `accord/model/functional.py` |

<img src="docs/figures/request_rule.svg" width="100%" alt="The request rule and the tie order of the contract">

*Figure 28. The two frozen rules of the contract that decide what is requested and how ties are ordered: the
request table over winner, rival, candidate group, packet class and service class, and the tie order by source key
and coordinate key (keys of the C-simulation contract).*

Synthesis, place and route, the proofs on generated RTL and the board campaigns need the vendor tools and the
Ultra96-V2 and are not reproduced; their values are in `ledger/paper_reported.json`.

## 6. What the paper reports, recomputed where the code can

<img src="docs/figures/frame_funnel.svg" width="100%" alt="Where 10,000 frames go">

*Figure 29. Where 10,000 frames go: the per-frame transaction rates the paper reports (Fig. 3b) for the optimized
(thick bars) and reference (thin bars) builds. Counts are derived from the optimized rates.*

<img src="docs/figures/paired_controls.svg" width="100%" alt="Paired CIFAR-100 controls, after the paper's Fig. 4">

*Figure 30. Paired CIFAR-100 controls, redrawn after the paper's Fig. 4: points from the paper's Table 5, intervals
recomputed by `accord.stats` from the paired discordance counts.*

<img src="docs/figures/tost_power.svg" width="100%" alt="Proposition 2: TOST equivalence">

*Figure 31. Proposition 2, computed by `accord.stats.paired` for 10,000 paired images and a ±0.25 pp margin:
equivalence can be declared only while s < δ/z. The matched comparison (76 discordant pairs) is declared with
power 0.78 at a true difference of zero; the ungated one (250) cannot be.*

<img src="docs/figures/zero_event_bounds.svg" width="100%" alt="Zero-event upper bounds">

*Figure 32. One-sided zero-event Clopper–Pearson bounds at α = 0.0125 per endpoint (`accord.stats.bounds`) with the
paper's Table 6 endpoints, recomputed; they agree with the printed bounds within rounding.*

<img src="docs/figures/breadth.svg" width="100%" alt="Breadth over four tasks">

*Figure 33. Breadth over four tasks, redrawn after the paper's Fig. 5. (a) A_R against AEDP relative to the optimized
build for the reference build and four ViG designs; (b) ClusterViG's AEDP ratio split into its EDP99 and U_Σ
factors; (c) the 48 co-designed N–D builds; (d) q6 closure and (e) plane-service demand over the N and D sweeps.
All values are the paper's; the scatter points of (a) and (c) were read from its vector figure by
`scripts/read_paper_fig5.py`.*

## 7. Verification

<img src="docs/figures/verification_map.svg" width="100%" alt="What checks each claim">

*Figure 34. What checks each claim in this repository, and what needs RTL, the AMD tools or the board.*

| Check | Result | Command |
|---|---|---|
| Test suite | 486 tests pass (the `ap_int` builds need `ap_int.h`, the torch tests PyTorch and Brevitas, the flow tests tclsh and Icarus Verilog, the RTL tests cocotb, Yosys and Z3, the notebook test nbclient; each is skipped where its tool is missing) | `pytest` |
| C simulation of the kernels and the two IPs, two design points | 0 mismatches against the golden vectors; every attack refused; every top-level check passes | `make csim` |
| Word lengths | every narrowed signal inside its derived width; same results with `ap_int` storage and datapaths | `make csim-widths` |
| Mutation testing of the kernels and top levels | 52 of 52 mutants detected | `make mutation` |
| RTL of the shell: lint, timer testbench | no warning; 32 checks pass; 14 of 14 mutated timers caught | `make rtl` |
| Co-simulation of the relation path on the RTL shell | 15 scenario runs reproduce their record; outputs, counters, rows and memory equal the untimed reference wherever time plays no part, also with random timing and on a second contract | `make cosim` |
| Proofs of the shell; separation of its layers | all 7 instances proved by k-induction at the anchor parameters, 9 covers reached; 8 of 8 cone checks pass | `make formal` |
| Defects injected into the RTL | 39 of 39 caught: 28 by a proof, 5 by the cone check, 6 by the co-simulation | `make mutation` |
| Cell estimate of the shell | 796 LUT, 665 FF, 3 RAMB36, 1 RAMB18 (Yosys, UltraScale+; an estimate, not a Vivado result) | `make synth-estimate` |
| PS driver without hardware | on the virtual board and on the simulated board, with equal results and counters; a notebook on the virtual board | `make demo`, `make cosim`, `make notebook` |
| Seeded campaigns of the C++ kernels | 8.2 million honest frames and 2.6 million injected faults in 23 classes: no identity, visibility, admission or liveness event | `make campaign` (smoke), `make campaign-full` |
| The paper's derived numbers | 183 of 183 agree within rounding | `make numbers` |
| GNNACC tests and C simulation for Q = 1, 2, 4, 8 | every test passes | `make gnnacc-test`, `make gnnacc-csim` |
| GNNACC mutation testing | 33 of 33 counted mutants detected (2 equivalent by design) | `python3 gnnacc/hls/mutation_test.py --ap-include …` |

[docs/VERIFICATION.md](docs/VERIFICATION.md) gives the details and the counts.

<img src="docs/figures/model_campaign.svg" width="100%" alt="Zero events in the model campaigns of the C++ kernels">

*Figure 35. The seeded C++ campaigns of `hls/tb/campaign.cpp`: event-free units per endpoint and the zero-event
bound each supports (model level, synthetic frames).*

<img src="docs/figures/attack_matrix.svg" width="100%" alt="Where an injected fault stops">

*Figure 36. Where each of 23 injected faults stops: the checker obligation that refuses it, or the gate stage
that retires the base logits. No fault reached the visible output.*

<img src="docs/figures/scheduler_ablation.svg" width="100%" alt="Two plane schedulers on four operand regimes">

*Figure 37. Gap-gain against level scheduling on four synthetic operand regimes: stopping depth, candidate planes
and query planes per requested destination.*

<img src="docs/figures/design_space.svg" width="100%" alt="Proposal width and pool size on synthetic operands">

*Figure 38. Proposal width and pool size in the integer reference model on synthetic operands.*

<img src="docs/figures/bounds_realized.svg" width="100%" alt="Two analytic bounds against what the model realizes">

*Figure 39. The certifiable depth of Lemma 3 and the omission bound of Eq. (12) against what the model realizes.*

## 8. GNNACC: a quantised graph-layer accelerator

GNNACC computes one quantised graph layer per call, `Y = sat32(Q(A) · (Q(X) · Q(W)ᵀ))`, with W and the adjacency
cached on chip between calls. It is built as a PYNQ overlay for the Ultra96-V2 and used by a CIFAR-100 GAT notebook
for the neighbour aggregation of its 32 attention heads. [gnnacc/README.md](gnnacc/README.md) is its entry point;
[gnnacc/docs/](gnnacc/docs/) documents the architecture, the interface, the notebook and the revision of the
uploaded files.

<img src="gnnacc/docs/figures/soc_overlay.svg" width="100%" alt="GNNACC overlay on the Ultra96-V2">

*Figure 40. The overlay that `gnnacc/ultra96_overlay/create_overlay.tcl` builds on the Ultra96-V2: processing
system and software (blue), the IP in the programmable logic (orange), DDR and AXI4 data traffic (purple),
interconnect (grey).*

<img src="gnnacc/docs/figures/ip_datapath.svg" width="100%" alt="Inside the GNNACC IP">

*Figure 41. Inside `gnnacc_0`: control, the two cache loaders, the on-chip stores (dashed: block RAM), the
projection and aggregation engines that run once per tile of 16 output columns, and the status writer.*

<img src="gnnacc/docs/figures/tiling_schedule.svg" width="100%" alt="Tiling and work per call">

*Figure 42. (a) One call in tiles of 16 output columns. (b) Loop iterations of one call of the notebook's workload
from the iteration model; a lower bound, not a measurement.*

<img src="gnnacc/docs/figures/register_map.svg" width="100%" alt="GNNACC register map">

*Figure 43. The AXI4-Lite register map: control words, the fifteen scalar arguments and the ten 64-bit pointers
with their element types and `m_axi` bundles, as the emulated IP lays them out (`gnnacc/pynq/gnnacc_emulated.py`);
the bundles are read from the kernel's INTERFACE pragmas.*

<img src="gnnacc/docs/figures/call_flow.svg" width="100%" alt="What one call does">

*Figure 44. What one call does, in order. Red: exits with an error code; every exit writes the status words.*

<img src="gnnacc/docs/figures/host_stack.svg" width="100%" alt="GNNACC host software">

*Figure 45. The host software from the notebook to the IP: the GAT helper, the overlay loader, the driver, and
either the PYNQ overlay on the board or the emulated IP around the bit-exact model.*

<img src="gnnacc/docs/figures/build_flow.svg" width="100%" alt="Overlay build with the timing gate">

*Figure 46. The Ultra96-V2 overlay build: HLS IP, block design and implementation, the timing gate that stops
before the bitstream when WNS or WHS is negative, and the handoff to the board.*

<img src="gnnacc/docs/figures/pl18_recorded_run.svg" width="100%" alt="The recorded PL-18 run">

*Figure 47. The epochs printed by the uploaded PL-18 notebook (`gnnacc/notebooks/runs/pl18_v3_recorded_log.csv`).
[gnnacc/docs/NOTEBOOK.md](gnnacc/docs/NOTEBOOK.md) reads the run.*

More GNNACC figures (click to open full size):

<table>
<tr>
<td width="33%" valign="top"><a href="gnnacc/docs/figures/memory_layout.svg"><img src="gnnacc/docs/figures/memory_layout.svg" width="100%" alt="Buffer layouts"></a><br><sub><b>Figure 48.</b> CSR arrays, dense buffers with strides, and the status words.</sub></td>
<td width="33%" valign="top"><a href="gnnacc/docs/figures/quantization.svg"><img src="gnnacc/docs/figures/quantization.svg" width="100%" alt="Quantisation"></a><br><sub><b>Figure 49.</b> The operand quantiser per Q, widths along one output value, and one GAT head mapped onto a call.</sub></td>
<td width="33%" valign="top"><a href="gnnacc/docs/figures/status_words.svg"><img src="gnnacc/docs/figures/status_words.svg" width="100%" alt="Status words"></a><br><sub><b>Figure 50.</b> The eight status words, the flag bits, Q and revision fields, and the status codes.</sub></td>
</tr>
<tr>
<td valign="top"><a href="gnnacc/docs/figures/ps_pl_sequence.svg"><img src="gnnacc/docs/figures/ps_pl_sequence.svg" width="100%" alt="PS and PL sequence"></a><br><sub><b>Figure 51.</b> One evaluation batch of the notebook between the PS and the PL.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/notebook_dataflow.svg"><img src="gnnacc/docs/figures/notebook_dataflow.svg" width="100%" alt="Notebook data flow"></a><br><sub><b>Figure 52.</b> The notebook's feature cache and one batch through the GAT model.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/bram_estimates.svg"><img src="gnnacc/docs/figures/bram_estimates.svg" width="100%" alt="On-chip memory per build"></a><br><sub><b>Figure 53.</b> BRAM18 per build from the array sizes (an estimate; csynth reports the real figure).</sub></td>
</tr>
<tr>
<td valign="top"><a href="gnnacc/docs/figures/iteration_model.svg"><img src="gnnacc/docs/figures/iteration_model.svg" width="100%" alt="Iteration model"></a><br><sub><b>Figure 54.</b> Loop iterations per GAT head and a lower bound per batch, uploaded against revised kernel.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/accumulator_bounds.svg"><img src="gnnacc/docs/figures/accumulator_bounds.svg" width="100%" alt="Accumulator bounds"></a><br><sub><b>Figure 55.</b> Worst-case accumulator ranges: the projection never wraps; sat32 is reachable from five edges at Q = 8.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/gat_error.svg"><img src="gnnacc/docs/figures/gat_error.svg" width="100%" alt="GAT rounding error"></a><br><sub><b>Figure 56.</b> GAT aggregation error per node, computed with the IP's arithmetic, within its bound.</sub></td>
</tr>
<tr>
<td valign="top"><a href="gnnacc/docs/figures/verification.svg"><img src="gnnacc/docs/figures/verification.svg" width="100%" alt="GNNACC verification"></a><br><sub><b>Figure 57.</b> Each GNNACC layer and what it is compared against.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/mutation_results.svg"><img src="gnnacc/docs/figures/mutation_results.svg" width="100%" alt="GNNACC mutation results"></a><br><sub><b>Figure 58.</b> All 35 kernel mutants and the testbench that caught each counted one.</sub></td>
<td valign="middle" align="center"><a href="docs/FIGURES.md"><b>Every figure, with the source of its numbers →</b></a><br><sub>docs/FIGURES.md</sub></td>
</tr>
</table>

## 9. Where the paper's parts are

| Paper | Code |
|---|---|
| Contract `C_q10`, RNE and saturation arithmetic | `accord/arith.py`, `accord/contract.py` |
| Bit-plane certification: bounds (Eqs. 4–5), closure (6), pruning (7), `T_cert` (8), Lemmas 1–3, Props. 1–2 | `accord/certify.py`, `accord/theory.py` |
| CA-ARCS (Algorithm 1) and the witness | `accord/certify.py`, `accord/witness.py` |
| Independent checker, sole grant source | `accord/checker.py` |
| GCT, replay, shadow messages (Eq. 3), the single atomic Commit | `accord/gate.py`, `accord/graph_int.py` |
| Omission-bounded 2→1 rescue (Eqs. 12–13) | `accord/rescue.py` |
| One frame end to end, fault injection, Theorems 1–2 as tests | `accord/pipeline.py`, `tests/test_pipeline.py` |
| Training (Sec. 7): QAT, bit allocation, six penalties | `accord/model/`, `accord/train/` |
| Contract from a trained model, calibration | `accord/export/` |
| Exit test and request rule `L(a, b★, γ, π, τ)`; tie order (score, source, coordinate) | `accord/policy.py`, `accord/contract.py` |
| The two HLS IPs (producer, checker) and their kernels; C simulation, mutation tests | `hls/`, `contract/gen_contract.py`, `scripts/make_golden.py`, `tests/test_hls_csim.py` |
| Stream formats and the layout of the payload buffer; word lengths; software model of the PL | `hls/include/accord_stream.h`, `accord/stream.py`, `accord/widths.py`, `accord/pl.py` |
| Payload buffer with its guarded read port, deadline (`T_max`), block design, queue depths, build | `hw/pl/accord_overlay.tcl`, `hw/rtl/accord_pl_shell.v` with its blocks, `hw/pl/build_overlay.sh` |
| PS side: DMA and control; register maps; board scripts | `accord/driver.py`, `accord/regmap.py`, `hw/ps/`, `hw/measure/` |
| Seeded campaigns and model studies | `hls/tb/campaign.cpp`, `scripts/run_campaign.py`, `scripts/run_studies.py`, `ledger/model_*.json` |
| Statistics: exact McNemar, TOST, zero-event Clopper–Pearson, burst-stratified bootstrap | `accord/stats/` |
| Board-record reduction: rail energy, latency tails, retirement, counter validation | `accord/measure/` |
| Values printed in the paper, their arithmetic, figures | `ledger/`, `scripts/regenerate_numbers.py`, `scripts/make_figures.py` |

[docs/METHOD.md](docs/METHOD.md) walks through the protocol and the module boundaries;
[docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md) lists every place where the paper leaves a detail open and this
repository chose one.

## Repository map

<img src="docs/figures/repo_map.svg" width="100%" alt="Repository map">

*Figure 59. The directories of the repository and what each holds; `gnnacc/` is a separate accelerator with its own
flow.*

## Quick start

```bash
pip install -e ".[dev]"            # NumPy, SciPy, pytest
pytest                              # integer reference, statistics, export, C simulation (needs g++)
python scripts/regenerate_numbers.py   # recompute the paper's derived numbers from its inputs
make -C hls csim                    # C simulation of the kernels and the two IPs against the Python reference
make csim-widths rtl                # word lengths (range-checked; ap_int if found) and the RTL of the shell (Icarus Verilog)
pip install -e ".[hw]"              # cocotb, Yosys with SymbiYosys (YoWASP builds), Z3
make cosim formal synth-estimate    # the shell: co-simulation with timed IP models, proofs and cone check, cell estimate
make demo                           # the PS driver and the bring-up comparison on the virtual board
make smoke                          # the same, then a burst and the driver on the RTL shell (seconds)
pip install -e ".[notebook]" && jupyter notebook notebooks/relation_path.ipynb   # the relation path from the PS
pip install -e ".[plots]" && make figures docs-figures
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

`make test`, `make csim`, `make mutation`, `make numbers`, `make figures` and `make docs-figures` wrap the commands
above, and `make -C hls csim-manifest MANIFEST=contract.json` runs the C simulation for one exported contract.
With Vitis HLS and Vivado on the path, `hw/pl/build_overlay.sh contract.json build/overlay` goes from the manifest
to the two IPs, the block design and a bitstream that met timing.

`slurm/train.sbatch` runs one seed per array task and `slurm/export.sbatch` the export for one seed; both are
driven by environment variables and carry no cluster-specific settings. `accord.train.cli bitalloc` derives a
layer layout from a trained checkpoint. The hardware flow is in [docs/HARDWARE.md](docs/HARDWARE.md). For GNNACC, `make gnnacc-test` runs its tests and `make gnnacc-figures`
redraws its figures.

## Three kinds of numbers

The repository keeps them apart. `ledger/paper_reported.json` holds values transcribed from the paper;
simulated values are produced under `outputs/` by the code here; `ledger/measured.json` is for board and tool
measurements produced with this repository and is empty until one is recorded. The records of the RTL shell are
simulated values too: `ledger/rtl_cosim.json` (cycle counts that follow the assumed timing of the IP models),
`ledger/rtl_formal.json` (proofs and cones) and `ledger/rtl_synth.json` (a Yosys estimate). The calibration report written
by `accord.export.cli` is computed on the held-out calibration split and says so; it is not a test result. Every
figure caption above says which kind of number it shows.

## Figures

Every figure is drawn by a script in this repository, and a redraw reproduces the committed files byte for byte
(for the plots, with the same matplotlib version and fonts):

| Figures | Script | Command |
|---|---|---|
| ACCORD-IC block diagrams (`docs/figures/*.svg` drawn by hand in SVG) | `docs/figures/make_diagrams.py` | `make docs-figures` |
| ACCORD-IC data figures (`docs/figures/*.svg`, plotted numbers in `docs/figures/data/`) | `scripts/make_figures.py --docs` | `make docs-figures` |
| The paper's figures as PNG with their CSV files (`outputs/figures/`) | `scripts/make_figures.py` | `make figures` |
| GNNACC figures (`gnnacc/docs/figures/`) | `gnnacc/docs/figures/make_figures.py` | `make gnnacc-figures` |

[docs/FIGURES.md](docs/FIGURES.md) lists every figure with the source of its numbers.

## Citation

```bibtex
@inproceedings{khalilisadaghiani2027accordic,
  author    = {Khalili Sadaghiani, Abdolvahab and Nunez-Yanez, Jose},
  title     = {{ACCORD-IC}: Contract-Checked Relation Transactions for Low-Bit Dynamic {CNN--GNN} Inference},
  booktitle = {Proceedings of the 32nd Asia and South Pacific Design Automation Conference (ASPDAC '27)},
  address   = {Tokyo, Japan},
  publisher = {ACM},
  year      = {2027},
  doi       = {10.1145/3840404.3848358}
}
```

[CITATION.cff](CITATION.cff) carries the same reference for GitHub's "Cite this repository".

## License

The code and documentation of this repository are released under the [MIT License](LICENSE). The paper itself is
published open access by ACM under the Creative Commons Attribution 4.0 International License.
