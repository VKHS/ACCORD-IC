# Verification

This file says what has been run for this repository, what each check establishes, and what has not been run. Everything below was run
in a Linux container with Python 3.13, NumPy, SciPy, PyTorch (CPU) with Brevitas and QONNX, g++ 13, the open-source `ap_int` headers,
tclsh, Verilator 5, Icarus Verilog, Yosys with SymbiYosys and Z3, and the open HLS tool Bambu. There was no GPU, no Vitis HLS or Vivado,
no FINN and no board.

![what checks each claim](figures/verification_map.svg)

## What was run

| Check | Result | Command |
|---|---|---|
| Test suite | 705 tests pass, 4 are skipped because they build further simulations (`ACCORD_FULL_RTL=1`) | `pytest` (with `ACCORD_AP_INCLUDE` or `GNNACC_AP_INCLUDE` naming a directory with `ap_int.h`, and `BAMBU` the HLS tool) |
| **The base engine as RTL** | every lattice word and logit equals the integer model, with 10 and with 100 classes, with and without pauses; `ledger/base_engine.json` reproduces number for number | `make engine` |
| **The complete accelerator as RTL**, base engine to output stream | four scenarios with digits and one with 100 classes at the paper's load; every visible word, flag and counter equals the integer reference | `make path`, `make path-more` |
| **The Ultra96-V2 overlay as RTL**, from port to port of the PS, DMA included | five scenarios reproduce `ledger/ultra96_overlay.json` number for number; every output word equals the reference, no AXI rule broken, no byte misplaced in 400 copies | `make ultra96` |
| **The relation path as RTL**, both IPs as generated Verilog | 7 scenarios on the test contract, 7 on the second and 1 at the paper's load reproduce `ledger/rtl_path.json` number for number | `make path`; the last two after `make path-more` |
| The relation path as RTL with 16 to 96 tokens and lattice widths of 64 to 256 | six points of the paper's breadth, each from its contract to generated Verilog, 90 frames under the paper's load, cycles and cells; every visible word equals the reference, `ledger/rtl_points.json` reproduces | `make points` (needs Bambu and Yosys; an hour) |
| **Registers inside the accelerator**, clock by clock | the recordings of the films reproduce byte for byte; running sums, bounds, messages and corrections stand in registers of the RTL as the integer reference computes them | `make clock`, `pytest tests/test_clock.py` |
| The generated Verilog in the repository | what the flow makes of the sources, file by file, for both contracts | `make hls-open` (needs Bambu) |
| Proofs of the shell, the frame tap, the control blocks of the IPs, the address decoder, the DMA, the register bridge and the marks for an instrument | all 20 instances proved at the parameters of the design (159 assertions in 12 blocks), 32 of 32 covers reached | `make formal` |
| Separation of the layers, from the netlist of the shell | 10 of 10 output groups depend on allowed inputs only | `python3 hw/formal/run.py --only cones` |
| Defects injected into the RTL | 73 of 73 caught: 61 fail a proof, 6 the cone check, 6 the comparison of the base engine | `ACCORD_FULL_MUTATION=1 pytest tests/test_formal.py tests/test_sbe.py` |
| C simulation, anchor design point | 235,425 golden comparisons, 0 mismatches; 242 attack checks, 0 failures; 6,193 top-level checks, 0 failures | `make -C hls csim` |
| C simulation, second design point | 152,474 golden comparisons, 0 mismatches; 242 attack checks, 0 failures; 6,001 top-level checks, 0 failures | `make -C hls csim` |
| C simulation, the other eleven points of the paper's breadth, `N` up to 96 and `D` up to 256 | a small suite of vectors at each: 0 mismatches, 0 failures | `ACCORD_FULL_MUTATION=1 pytest tests/test_points.py` |
| The same with every narrowed signal range-checked, and with `ap_int` storage and datapaths | the same counts, 0 mismatches, no signal outside its derived width | `make -C hls csim-range`, `make -C hls csim-apint AP_INCLUDE=…` |
| Mutation testing of the kernels and the IP top levels | all 95 mutants detected | `ACCORD_FULL_MUTATION=1 pytest tests/test_hls_csim.py tests/test_points.py` |
| Seeded campaigns of the C++ kernels | 8.2 million honest frames (113.7 million rank decisions) and 2.63 million injected faults: no identity, visibility, admission or liveness event; no fault escaped | `python scripts/run_campaign.py --full` |
| Campaign mutants | all 11 kernels with one safety obligation removed produce events | `ACCORD_FULL_MUTATION=1 pytest tests/test_model_campaign.py` |
| RTL lint and the testbench of the deadline timer | no warning; 32 checks pass; all 14 mutated timers fail the testbench | `make rtl`, `pytest tests/test_overlay_flow.py` |
| Cell estimate of the overlay | 47,757 LUTs with the sizes of the paper's CIFAR-100 design, 68 % of the ZU3EG; the two IPs, the engine and the shell separately | `make synth-all` for the digits; `python3 hw/synth/run.py --all --design load --rtl build/bambu/load/verilog` for the paper's sizes |
| Training and export of the digits network | the frozen integers give the lattice of the trained model on 597 images; 16 of 5,970 logits differ, by one unit | `scripts/make_digits.py`, `pytest tests/test_torch_model.py tests/test_export.py` |
| The measurement of the energy, rehearsed | the campaign script on the simulated overlay, its marks, and the trace of an instrument with an invented power: the report gives back the energy that was put in, to half a percent; no rail was read | `make rehearsal`, `pytest tests/test_external_power.py` |
| Paper's derived numbers | 183 of 183 recomputed values agree with the printed ones within rounding | `python scripts/regenerate_numbers.py` |
| GNNACC (`gnnacc/`, see below) | 94 tests pass; 33 of 33 counted mutants detected | `make gnnacc-test`, `python3 gnnacc/hls/mutation_test.py` |

The default `pytest` run samples 27 of the 95 kernel mutants, 5 of the 11 campaign mutants and a third of the RTL defects, and runs short
versions of the longer RTL scenarios; `make mutation` runs all of them. The C-simulation figures are for `SEED = 7`, `SCALE = 1.0` (the
Makefile defaults).

## The integer reference model

`pytest` covers each layer of `accord/` against the paper's statements and against brute force where the state is small enough.

| Area | Tests | What they establish |
|---|---|---|
| Arithmetic (`test_arith.py`, 19) | RNE shift and division against exact rational rounding, monotonicity, saturation, ceiling division, the CRC-16/CCITT-FALSE check value | the primitives every other layer relies on |
| Contract (`test_contract.py`, 8) | deterministic construction and JSON round trip, candidate pool, `ω̄` capped by the shadow word, winner/rival/exit rule, requests from the five-axis table, the tie order by source and coordinate key | the manifest means what the paper says |
| Certification (`test_certify.py`, 40) | uniform-disclosure Lemmas 1–3, Eq. (8) closed form against its definition and the paper's example, interval bounds against the paper's split, closure and the tie rule, CA-ARCS with unlimited slack returning the reference set, both schedulers, slack 0, rescue only when allowed, only the masked bits influencing a bound | the certifier is sound, and equal to the reference when it may disclose everything |
| Checker (`test_checker.py`, 15) | checker bounds equal certifier bounds; an accepted witness is blind to undisclosed bits and sound for every completion; a witness altered without a matching digest fails on the digest, and one with a recomputed digest (the digest is no secret) still fails on closure, cardinality, masks or the rescue flag; refusals carry no grant; exact ties; rescue needs the predicate; the GCT accepts only this frame's checker grants | Lemma 1 as the checker enforces it |
| Rescue (`test_rescue.py`, 4) | the message bound `Ω` holds for every relation, the predicate is monotone in the budget, a closed predicate keeps the winner against real omissions | Eqs. (12)–(13) are respected, with the explicit rounding terms |
| Theory (`test_theory.py`, 10) | anchor constants, Lemma 2 term budget and contraction, the rounded width bound, Corollary 1 bands and floor, Proposition 1 coefficients, stop-depth moments and the bit-product fraction against the paper's reported ranges, the `p_0`-only bound | the closed forms agree with the interval arithmetic and the printed values |
| Pipeline (`test_pipeline.py`, 31) | honest sidecar; a frame without relations retires its base logits, on the model and through the driver; hostile sidecar; forged and replayed grants; payload faults, among them a valid row of another frame; deadline, checker fault and exit; every frame retires once; `Adm_C` refusing inadmissible vectors; unlimited slack equals full q10 service | Theorems 1 and 2 at the model level |
| Statistics (`test_stats.py`, 14) | paired counts, exact McNemar against SciPy including tiny p-values, TOST power by simulation, Proposition 2 worked examples, zero-event bound, stratified bootstrap, and the composite figures of merit (EDP99, reductions, utilization, AR and AEDP) | the inference and arithmetic code does what the paper's methods paragraph says |
| Ledger and figures (`test_ledger.py`, 3; `test_figures.py`, 3) | the kinds of numbers stay in separate files; every Table 5 row has its counts and factors; derived numbers agree with the paper; the constructed example has the properties the paper describes; the figure scripts render | the numeric claims of the paper that are arithmetic are reproduced |

The frame path (`arith`, `certify`, `checker`, `gate`, `graph_int`, `rescue`, `evidence`, `witness`, `pipeline` and the exit test and
request rule of `policy`) uses integer arithmetic only. Floating point appears in the closed forms of `theory`, in the statistics, and in
the calibration step that fits the degree table.

## The base engine

`accord/sbe.py` is the base engine in integers: tables, forward pass, conversion from a trained Brevitas model. `hw/rtl/accord_sbe_*.v` is
the hardware. `tests/test_sbe.py` (13) connects them:

* the convolution of the model against six nested loops, with stride 1 and 2; the integer rounding of sums to activations against exact
  rational arithmetic for every sum an accumulator can hold; a logit off by one unit at most;
* the size: 839,432 weights and biases at 1.44 bits with 100 classes, the paper's 0.84 M at 1.44;
* a Brevitas model and the tables exported from it give the same lattice;
* lattice words and logits of the RTL equal the model's for engines with random tables and with the digits, with and without pauses at the
  image port and at both outputs;
* six defects in the RTL, each of which changes a word: a weight that takes the neighbour of its channel, a window that does not end at the edge
  of the map, a line given away one position too early, activations that are not clipped, a sum that keeps what the fold before has left, a logit
  multiplied by the scale of another one.

`hw/sbe/run.py` runs the engine of the digits and one with 100 classes and records the cycles: the base logits after 30,199 and 30,380, an
image every 21,141.

## C simulation of the kernels

`scripts/make_golden.py` runs the Python reference over a suite of cases and writes the vectors; the testbench `hls/tb/tb_accord.cpp` replays
them through the C++ kernels and compares every output bit for bit: exit flag, requests, visible logits, committed degrees, the correction,
the five Commit conditions, stop depths, plane counts, checker reasons, the functional cycle count and the sidecar's own witnesses; for trunk
cases, the evidence produced from the lattice. The generated contract header carries a contract identifier and the testbench refuses vectors
written for another contract.

Two design points are simulated, each with its own generated header and vectors:

| | Anchor | Second point |
|---|---|---|
| Dimensions | `N = 16`, `D = 128`, `d_c / d_s / d_m = 24 / 16 / 24`, `b_p = 6` | `N = 12`, `D = 64`, `d_c = 16`, `d_s = 12`, `d_m = 16`, `b_p = 5`, 7 classes |
| Class tables | 3 candidate groups, 2 packet classes, 2 service classes | 4 candidate groups, 1 packet class, 3 service classes |
| Tie order | source key shared by four tokens, the coordinate key decides among them | a shuffled order with three source keys |
| Rounding | `σ = 4` | `σ = 0`, `s_msg = 0`, 20-bit shadow state |
| Cases | 497 (16 through the trunk) | 497 (16 through the trunk) |
| Golden comparisons / mismatches | 235,425 / 0 | 152,474 / 0 |
| Attack checks / failures | 242 / 0 | 242 / 0 |
| Top-level checks / failures | 6,193 / 0 | 6,001 / 0 |

The second point exists so that the kernels are not tied to one set of dimensions. The suites are required by a test
(`test_golden_suite_covers_every_outcome`) to contain exits, commits, non-commits, rescues, refusals, range, deadline, checker-fault and
replay failures, ties, forged grants and trunk cases, every checker rejection reason, and a frame that overruns `T_max`. The anchor suite has
50 exits, 305 frames that commit a correction and 142 others that do not (together the 497 cases), 73 destinations committed through a
checked rescue, 858 refused witnesses, 263 witnesses claiming an exact tie, 8 frames with a checker fault and 24 with a payload row that fails
replay (wrong CRC, owner, epoch or frame ID, or changed payload).

The attack part acts on the trusted side with what a vector cannot express, because a grant is a keyed tag that a Python file cannot carry: a
grant with a modified member, degree, destination, rescue flag, member count, frame, epoch or tag (every one refused by the GCT), a second
grant for one destination, a grant replayed into the next frame or epoch, evidence of another frame or epoch (checker reason `epoch`), a second
Commit (no effect), the visible logits being `z_B` or `z_B + Δz_G`, and a gate whose `z_B` differs from the one under which a rescue was granted
(`Adm_C` fails and `z_B` is retired).

The same flow runs for one deployed contract given as a manifest (`make -C hls csim-manifest MANIFEST=...`, with `CHECK=range` or `CHECK=apint`
for the two word-length builds). `test_a_manifest_gives_the_same_vectors_and_the_make_target_runs` checks it on the anchor contract's manifest:
the vectors are byte-identical to the built-in ones and the simulation passes. More than 128 tokens are refused at compile time. Not every contract can show every situation, exact score ties in particular: the generator gives up after a number of tries,
and both it and the testbench name what a contract does not reach.

## The two IPs and the payload buffer

The top-level part of the testbench drives `accord_producer` and `accord_checker` through their AXI4-Stream arguments and the memory between them.

* **Every golden case is replayed through the two IPs** and must give the visible result of the reference: logits, `c`, the exit flag and the
  obligation flags. A case's rewritten witnesses are applied to the records on their way to the checker IP, and its changed payload rows are the
  rows in the payload buffer. For a frame whose deadline has passed the checker IP retires `z_B` without evaluating the other obligations, so
  only `DeadlineOK` is compared there.
* **What happens between the IPs:** packets of another frame, and of the same frame ID in another epoch, in front of the real ones (dropped); a
  record cut short (dropped); a producer that never ends the frame, sends no evidence, or stops inside the evidence packet (the base logits
  retire with `DeadlineOK` false; the following frames drop what was left and are served again); an expired deadline (nothing more is taken or
  checked); a raised fault input; evidence with a word outside q10 (dropped, nothing granted); a frame ID reused inside the 4-frame window (fails
  closed) and after it (accepted); a flood of records (the checker IP takes `4 N` and retires); an exiting frame (the producer makes no claim, the
  checker IP retires at once and drops the evidence that is on its way); output bursts (TLAST on every `burst`-th packet).
* **The payload buffer:** the read port serves one read per granted row and frame, also when several destinations were granted the same row (the
  row counter of the checker IP against the reference's grants); rows of another frame in the slot (the grants are given, replay refuses the
  rows); rows nobody was granted and the three other slots filled with arbitrary words (nothing changes); the frame window (with four frames in
  flight the producer leaves the fifth at its port, takes it when one has retired, and all five are served from their own slots); a producer that
  ignores the window (the earlier frame of the two that share a slot fails replay and retires its base logits, the later one is served).
* **Frames that have left:** three frames retire before the producer has taken a packet, one of them by its exit test. The producer takes the
  three packets, sends no claim, counts two skipped frames and one exit, and serves the next frame as usual.
* **The C++ top levels against the Python model of the PL.** `hls/tb/stream_dump.cpp` prints every word that crosses between the IPs and the
  frame's slot of the payload buffer; `tests/test_stream.py` requires the evidence, witness, payload and output words and all counters to equal
  those of `accord/pl.py`, on both design points, including frames with an expired deadline, a raised fault, and frames that leave the gate
  before the producer comes to them. The model records every read through the read port: over all frames the reads are the granted rows, each
  once, and none for a frame that exits or is late before its turn. The same test file checks that a producer running ahead inside its window
  changes nothing, that one running five or nine frames ahead costs exactly the frames whose slot was written again their correction, and that
  bits flipped at random in the witness records never make anything visible that the reference pipeline would not make visible under the same
  rewritten witnesses.

Separation is tested on the sources: the include closure of the producer IP holds neither the checker, the gate, the grant token nor the message
kernels, and that of the checker IP holds no certification code of the producer; the HLS script builds each IP from exactly its own sources; each
IP links from its own sources alone; only the checker source holds the grant secret; the checker IP names its payload port in one statement, the
read of a member of a Graph Commit Table entry inside the replay loop, and the producer IP writes a frame's rows before it sends a record that names
them. This is a statement about the C++ and the build scripts, not about synthesised logic.

## Word lengths

`accord/widths.py` derives, from the role formats and the frozen tables, a bound and a signed width for every accumulator of the relation path.
`tests/test_widths.py` evaluates every signal with the reference arithmetic on extreme and random inputs: no signal leaves its bound, and the
bounds an input can reach are reached to within one bit (the trunk and score accumulators exactly), so the widths are not padded. The kernels
narrow each signal to its width. Two extra builds of the whole testbench check that this changes nothing:

* `-DACCORD_RANGE_CHECK`: every narrowed signal is checked against its width while the suite runs; a width set too small stops the simulation
  (three such cases are tested);
* `-DACCORD_AP_INT`: stored words are `ap_int<10>`, `ap_int<8>` and `ap_int<SHADOW_BITS>` and every accumulator passes through `ap_int<W>`, as in
  synthesis; the results equal the 64-bit reference, and a width set too small makes the suite fail.

## The hardware as RTL

Three benches simulate the programmable logic, from the base engine out to the ports of the PS; [SIMULATION.md](SIMULATION.md) describes them and
their results. What they establish:

* **The same results.** Digits one at a time and in bursts, 32 images with 100 classes, 24 synthetic frames one at a time and 8 in bursts, 40 with the paper's load:
  every output word, flag and counter of both IPs is the one of the integer reference; so it is with random pauses on all streams, with quick and
  slow memories, and on the second contract. `hw/ultra96/bringup.py --rtl` makes the comparison of the board bring-up on this RTL.
* **The base engine waits for nobody.** Images go through at the engine's rate while the producer IP stands still: eight of eight leave with their
  base logits before the deadline, the lattices nobody takes are passed over whole, and the image after that is served as if nothing had happened.
* **A hostile producer.** The bench takes the place of the producer IP and alters what it sends in 21 ways: bits of a record, another neighbour with
  a digest that fits, planes claimed that were not disclosed, a turned tie flag, a rescue without need, records doubled, withheld, cut, too long,
  reordered, of another destination, frame or epoch, a flood, evidence cut or outside its format, payload rows with a flipped bit, of the frame
  before, or exchanged. Over 400 frames the RTL and the reference give the same output words and the same counters: 42 frames retire their base
  logits, and the others commit exactly what the evidence supports.
* **Every deadline.** The deadline of one frame is moved over the whole service, 437 times. The frame commits its correction or retires its base
  logits, never anything else, and it has left at most 557 cycles after the timer expired; the guard band is 2,032. In a burst that is too long the
  last late frame leaves before `T_max`.
* **Faults.** A pulse on the fault line during a frame, a flipped bit in a granted payload row and one in a row nobody was granted: base logits,
  base logits, no effect; the next frame commits.
* **The way to the PS.** Transfers of any length from any address, with bursts, pauses and refusals the AXI rules allow; a wrong length, an address
  outside the memory and an error answer are reported and the DMA goes on after a reset.
* **The values inside.** The recordings behind the films of [docs/clock](clock/README.md) go below the ports. For one digit, `docs/clock/record.py` takes from the
  integer reference the values the loops of both IPs have to go through: the running sums of the trunk for a token, both ends of every bound in both passes over
  its pool, the bounds of its claim in the checker, the sums behind the 16 messages (every second channel) and behind the ten corrections. Then it looks for them among
  all registers of the generated Verilog. Each series is there, value by value in consecutive clocks. In the base engine the window, the sums of 16 neurons and all
  words between the stages are compared.
* **The Verilog belongs to the sources.** `tests/test_open_hls.py` compares digests of the C++ files with those in the manifests of `hw/gen` and
  `models/digits/rtl` on every run, and with the tool at hand generates the IPs again and compares file by file. It also reproduces the one defect of
  the tool that the flow corrects.
* **The state machines are the tool's.** `hls/bambu/controller.py` writes the state machine of each IP with one register bit per state. The build compares
  it with the tool's own, in every state and under a thousand settings of the signals it looks at: all outputs and the next state are equal. The tests do the
  same for a small machine that uses every form of statement the tool writes, and require that four edits of the result are found.

What a run on this RTL does not show: timing closure, Xilinx' interconnect inside the PS, and the output of Vitis HLS.

## Proofs, cones, defects

**Proofs** (`hw/formal`, SymbiYosys with Z3). Each hand-written block carries its properties in an `ifdef FORMAL` section. They are proved by
k-induction, that is for every sequence of inputs of any length, and for the parameters each of the 20 instances has in the design; a test compares
the parameters of the proofs with those of the design. The proof of a queue assumes one thing of its surroundings, which AXI4-Stream requires: a word
that is offered stays until it is taken. The blocks on AXI4 and AXI4-Lite assume the same of their requests, and the control block that its core answers
as `ap_ctrl_hs` says. The others assume nothing but a reset at the start, the memory not even its initial content. The cover statements run on small
instances, because each is a trace that fills a queue or lets a frame expire; all are reached, so the properties are not satisfied vacuously.

| Block | Proved |
|---|---|
| `accord_frame_tap` | the base engine is never held back; a frame is taken whole or passed over whole, and every word of a taken one has its place and its number |
| `accord_axis_fifo` | the queue never holds more than its capacity; one arbitrary word comes out unchanged, once, and as the same number in the sequence as it went in; the occupancy it reports is words in less words out; the master side keeps its word until it is taken |
| `accord_tdp_ram` | a word read through the read port is the word last written through the write port, or what the memory held at the start if there was none; nothing else changes the memory |
| `accord_deadline_timer` | against a restatement of its specification from its four pins: words and frames are counted as specified; one arbitrary frame keeps its own counter from its header word until it retires; when it is the oldest, `elapsed` is its age and `expired` its age against the deadline; a counter stops at its top; an overflow stays and holds `expired` high; the retirement strobe is the retirement |
| `accord_pl_shell` | the registers around the timer (`hw/formal/verdict.v`), against a second timer that stands directly on the two streams: while the oldest frame stays the oldest, `expired` rises in the same cycle; after a frame has left it speaks of that frame for two more cycles; `retired` counts a frame one cycle after its last word |
| `accord_probe` | AXI4-Lite responses are held until taken and follow requests one for one; the maxima are maxima; one arbitrary histogram bin counts the retirements that fall into it, and counts from zero after a clear |
| `accord_ip_regs` | AXI4-Lite responses are held until taken; every call of an IP was asked for by a start or by auto-restart, none is begun twice and none is lost, however many states the core needs before it can start again; one arbitrary byte of a register keeps what was written; one arbitrary counter reads as the IP wrote it last |
| `accord_axil_decoder` | one answer per request, one at a time, from the block that was addressed; no request reaches another block |
| `accord_dma_mm2s` | exactly the beats that hold the words of a transfer are asked for, in bursts AXI allows; the queue has a place for every beat that comes, so none waits; requests and words keep still until they are taken |
| `accord_dma_s2mm` | every word that comes is counted and goes into a beat at its place, none beyond the buffer; all beats of a burst are there before it is announced; requests and beats keep still until they are taken |
| `accord_reg_bridge` | a burst gets one answer per beat, each from the address it names, the last one marked; a block gets the word the PS gave, and the PS the answer of that block; an address beside the register blocks reaches none of them and is an error; an error of any beat of a write burst is reported; in reset nothing is taken |
| `accord_marker` | one arbitrary frame is marked from the first word of its image to the last word of its result; without a frame inside, the mark is low; the second line has one edge for every result and no other, so a trace cut at its edges has as many pieces as there were frames |

**Cones** (`hw/formal/run.py --only cones`, Yosys). For every group of outputs of the shell, the inputs in its cone of influence are read from the
flattened netlist, through registers and memories, and compared with the inputs the group may depend on. An input outside the cone of an output cannot
influence it whatever the two IPs and the PS do. The ready line of the base engine's lattice stream depends on nothing at all; the base path, the
output path and the deadline timer depend on nothing the producer drives and on nothing of the probe's bus; the write side of the payload buffer does
not depend on the read port; the probe depends on handshakes and enables, never on a data word. This is the separation of the paper's Fig. 1 for the
part of the design that is written by hand; the test of the connections (below) checks it between the shell and the IPs.

![what each output of the shell depends on](figures/layer_cones.svg)

**Defects.** A check that cannot fail shows nothing, so the tests break the RTL and require a failure: 61 edits of a block must fail its proof (among
them the 14 timer edits of the testbench), 6 leaks between layers must fail the cone check, and 6 edits of the base engine must change a word. All
73 are caught.

**Cells** (`hw/synth`, Yosys `synth_xilinx` for UltraScale+; `ledger/rtl_synth.json`). With the sizes of the paper's CIFAR-100 design and 100 classes the
overlay maps to 47,757 LUTs, 53,320 flip-flops, 257 DSP blocks and 107 RAMB36: 68, 38, 71 and 50 % of the ZU3EG. The digits, with 10 classes, take
46,028 LUTs. These are estimates without placement, routing or timing, and not Vivado results.

## The overlay and its build scripts

`tests/test_overlay_flow.py` (33) reads the connections of the Verilog and runs the real build scripts under tclsh against recording stand-ins for the
tools' commands. It checks the structure, not the tools.

* **Connections.** The layers of the accelerator meet only in the shell: the producer drives the evidence queue, the witness queue and the write port of
  the payload buffer, the checker takes from them; nothing of the speculative layer drives a pin of the checker, and the one signal into the
  speculative layer is the count of retired frames; the checker is the only writer of the output stream; no net carries a grant. Nothing reaches back
  into the base engine but the Base FIFO. The PS moves images and results and reads registers.
* `hw/ultra96/collect.py`: every file of the design in one folder, and the tables written for the network at hand.
* `hw/ultra96/overlay.tcl`: the processing system of the Ultra96-V2 and one module of RTL; the part, 200 MHz, the ports and widths, the addresses the
  driver uses; the queue depths of the paper, four frame slots, the deadline with its guard band; the script stops when timing is not met or the design
  is missing.
* `hw/ultra96/build_overlay.sh`: from a network to the files for the board in order, and its error exits.
* `hls/scripts/run_hls.tcl`: two projects for Vitis HLS, the tops `accord_producer` and `accord_checker`, disjoint source lists, the part, the 5 ns
  clock, the export; both ways a tool may pass the script's arguments; its error exits.
* The parameters of the shell for a contract come from `accord.shell.parameters`, and the defaults in the Verilog are those of the anchor.

**More tokens, other widths.** With more than 16 candidates in a pool the kernels keep in memories what is in registers at the anchor, and above 8,192
lattice entries the trunk has two units. `tests/test_points.py` takes this second form through the same flow at the points of the paper's breadth,
checks that the queues with an entry per destination grow with the tokens, and holds the record of the RTL runs (`hw/path/points.py`) against the
sources, the contracts and the loads the paper prints.

## Mutation testing

`tests/test_hls_csim.py` copies the sources, applies one edit, rebuilds the testbench and requires it not to pass. Its 84 edits cover rounding (tie
direction in the shift and the division, a term of the CRC), the checker (tie flag, closure, one member of two looked at, the ends of an interval
product, rescue predicate, digest, a second verdict per destination, evidence epoch, tie order), the gate (deadline off by one, payload CRC,
ownership, epoch and frame ID, GCT tag, `RangeOK`, `Adm_C`, checker fault, a correction visible without a Commit), the certifier (gap-scheduler tie
break, a gain of one taken for none, q6 proposal, bounds left stale after a new query plane, interval ends, the second best forgotten or given another slot, the tie order), the omission
bound and what the whole graph can add to a rival, the message path (shadow saturation, shadow state left from the frame before, words of the shadow sum left
out, the basis of the other neighbour, the ReLU, two products in one multiplier, half of the head's channels), the trunk
(rounding, a word that wraps instead of saturating, a byte in the wrong lane, half a lattice word), the exit test, the rival tie rule, two cycle counts, and the two IP top levels: records or
evidence of another frame taken, the epoch of a packet ignored, the non-reuse window ignored, work continued past the deadline, the fault input ignored,
evidence outside q10 accepted, a record checked before its evidence, a broken seal, a flood taken without limit, every output packet closed, claims sent
for an exiting frame, and the payload buffer with its window: a row read from the wrong source or from the slot of another frame, taken with any CRC,
owner, epoch or frame, read once per grant, every row of the slot read, rows written into the next slot, the frame window ignored or one frame too wide,
and the rule for frames that have left: work for such a frame, a frame in the gate skipped, frames counted by the producer itself, an exit counted as
skipped.

Eighty-one must be detected on both design points. Two are required on the second point only: the anchor's 24-bit shadow state does not saturate in the
vectors, and its tie order agrees with the order of the slots where the edit would show. One is required on the anchor only: the trunk of the second point
never leaves its formats. All 84 were detected in the full run.

Eleven more sit in what only the larger builds use (`tests/test_points.py`, on 96 tokens): flags beyond the 64th, the bytes of a record behind its last
candidate, planes set for the neighbour, kept from the destination before, lost on the list of a pass or taken from the wrong place, a check of the declared
planes that says yes to everything, a digest that leaves the planes out, and the second unit of the trunk. All eleven were detected as well.

Surviving mutants in earlier rounds led to the tie-heavy, near-tie and rescue-boundary vector classes, to the attack part of the testbench and to the
second design point. One edit, the level scheduler's minimum-depth filter, could not be told apart on any input tried (25,711 level steps) and is not
listed ([ASSUMPTIONS.md](ASSUMPTIONS.md)).

## Seeded campaigns and model studies

`hls/tb/campaign.cpp` runs the kernels on seeded synthetic frames (four operand regimes: Gaussian, a planted neighbour, near ties, exact ties) and compares
every committed destination with a brute-force q10 reference. A frame depends only on the seed and its index, so a campaign split into shards gives the
same totals. `ledger/model_campaign.json` records the runs:

| Campaign | Frames | Rank decisions | Events |
|---|---|---|---|
| honest, anchor contract | 5,200,000 | 82,775,640 | 0 |
| honest, anchor contract, slack 8 (rescues and refusals occur) | 1,000,000 | 10,342,359 | 0 |
| honest, second design point | 2,000,000 | 20,593,321 | 0 |
| fault injection, anchor contract | 1,810,927 faults | 29,575,474 | 0; no fault escaped |
| fault injection, second design point | 818,587 faults | 9,363,443 | 0; no fault escaped |

An event is an identity, visibility, admission or liveness violation. The 23 fault classes are 14 kinds of rewritten witness, 2 of forged grants, 5 of payload
rows changed after the check (payload byte, row epoch, row frame ID, owner, CRC), a raised checker fault and a stall past the deadline; every fault is
accounted for by exactly one stopping place (a checker reason, the GCT, replay, the deadline, the fault flag, or a rewritten witness that is itself a correct
claim). The campaign is not vacuous: eleven kernels with one safety obligation removed each produce events.

These are model-level campaigns on synthetic operands. They are not the paper's board campaigns and carry no timing or energy information.

`scripts/run_studies.py` runs four studies with the integer reference (`ledger/model_studies.json`): stopping depth against the certifiable depth of Lemma 3
(24,000 destinations: no destination stops deeper than `T_cert` under either scheduler; mean stopping depth 1.18 with level-synchronous and 1.56 with gap-gain
requests against a mean `T_cert` of 2.97), proposal width, pool size, and how much of the omission bound of Eq. (12) a real 2→1 omission uses (at most 3.6 %
for Gaussian payloads and 11.1 % for full-scale payloads; the bound is never exceeded).

## Training and export

`accord/model/functional.py` is the relation path as one function over a backend. With the NumPy backend it equals the integer pipeline exactly
(`test_model_functional.py`, 13): the forward pass against the reference, also with a degree per destination as the request rule gives it, ties in the
contract order, dense ranks, untrained latents inside their formats, the export round trip, a regime in which the saturations are active, and graph-aware
quantization (protective masks change the training path only). `test_train_numpy.py` (14) checks the specification sizes and the paper's constants, the
learning-rate schedule, bit allocation and the six penalties; for the certifiability penalty, that a gap beyond its widths closes in the certifier (Lemma 3).
`test_export.py` (20) checks the contract round trip through the qparams, the exit-threshold, output-range and LUT fitting over the five axes of the request
table, that `final_logits` equals the protocol when every request is granted, that the calibration report is labelled as calibration-split statistics, and
the command line.

`tests/test_torch_model.py` (11) runs the PyTorch backend and the Brevitas base engine: backend equality with the NumPy backend in evaluation mode, protective
masks in training mode only, gradients reaching every latent, qparams to contract to oracle equality, network shapes, the weight count of the specification,
the training objective on the logits the hardware shows, tables that move with the steps of the optimizer, one finite training step.
`tests/test_qonnx_export.py` (4) exports the base engine and the relation trunk to QONNX and checks that the exported graphs compute what the Brevitas modules
compute.

**The digits.** `models/digits` is a network trained with this code (120 epochs on a CPU) on handwritten digits, from the float model to the Verilog. On its 297
test images 89.6 % are right with the base logits and 89.6 % with the correction: the relations change logits, and no decision on these images. It shows that the
chain from training to hardware is whole; it says nothing about the paper's accuracy.

Not run: the paper's training on CIFAR (no GPU; the recipe is 360 epochs and five seeds) and the FINN build.

## PS side

`test_driver.py`, `test_bringup.py`, `test_virtual.py`, `test_ultra96.py`, `test_notebooks.py`, `test_regmap.py`, `test_measure.py` and `test_external_power.py` check, without a board:

* the driver over the PL model behind DMA and MMIO fakes: the transfers of a burst, the burst register, frame IDs and epochs, the counters, a receive channel that
  ends its transfer at TLAST, a producer that sends nothing (every frame still retires with its base logits), bursts sized by a limit or by the frame interval
  from the probe (other transfers, the same results);
* the class for the board, `accord.ultra96.Ultra96`, with a stand-in for the `pynq` package around the simulated overlay;
* the bring-up comparison: a faithful board shows no difference; neither does one that retires frames at the deadline, before their turn or among their records,
  where the counters that depend on time are compared as bounds; a differing board is reported;
* the virtual board (`accord.virtual`: the driver's calls answered by the integer model), the bring-up script and the notebook run on it, and the register map of the
  probe against the RTL that decodes it;
* the register-map parser and the register-call protocol, and the reduction of board records to energy, latency percentiles, retirement and counter validation on
  constructed traces;
* the way from an instrument on the supply rails to these records: the energy of every frame of a constructed trace comes out as it was put in, with one rail and with three, with noise on
  the rail and on the marks; tables in the formats instruments write are read; a trace that does not belong to the run, starts in the middle of a burst, has no idle time or a current with
  the wrong sign is refused; several runs make one report; designs measured on different rails are not compared; the campaign script asks for the marks, and the whole way runs on the
  simulated overlay with an invented power.

These show that the control flow and the data formats are consistent with the model and with the RTL; they say nothing about a board.

## The paper's guarantees

Table 3 of the paper states what each guarantee rests on. This is how much of that is reproduced here.

| Paper | Reproduced here | Not reproduced |
|---|---|---|
| G1: each committed destination uses its reference Top-`R` identity (Lemma 1, full-pool coverage, tie order, independent recomputation) | Lemma 1, coverage, tie order and recomputation as tests of the model and as bit-exact kernels; mutations of the checker's tie, closure, rescue, digest, epoch and tie-order steps are detected; the generated checker answers 400 altered frames as the reference does | the proof on generated RTL |
| G2: no correction visible before one atomic Commit; the checker is the sole grant source | the Commit rule as one function; forged, modified and replayed grants refused; tag formed only in the checker source; second Commit has no effect; in the checker IP the grant has no port, and no net of the accelerator carries one; the output stream has one writer; the generated RTL shows `z_B` or the supported correction in every run | permission gating and shadow isolation as proofs on synthesised logic |
| G3: a checked rescue keeps its winner; refused work has no authority; a failed frame retires `z_B` | the omission bound and predicate (Eqs. 12–13) against real omissions; retirement on payload, deadline and checker faults | — |
| G4: each frame retires once by `T_max` | each frame retires exactly once in the model, in the kernels and through the two IPs; a silent producer, a producer that stops inside a packet and an expired deadline retire `z_B`; on the generated RTL a deadline in every phase of the service, and a burst that is too long, end before `T_max`; the timer proved | queue, service and arrival proofs of Theorem 2, which need the system's arrival model and RTL timing |
| Theorem 1 | its statement as an end-to-end test against a hostile sidecar, at model level and through the two IPs; replay of current-frame payload only (frame ID, epoch, owner, CRC); no back-pressure on the base engine from the relation path, proved for the tap and read from the netlist; the same with a hostile producer on the generated RTL | the post-HLS properties (GCT allocation only from the checker's token, current replay, no visible path from shadow state before the Commit) as proofs on RTL (the paper uses SVA with PDR and BMC) |
| Accuracy and efficiency | — | measured in the paper; nothing here reproduces them |

## What has not been run

* **Vivado and Vitis HLS.** The build of the overlay and the scripts for the two IPs have run under recording stand-ins only. No timing, area or power figure of the
  vendor tools exists for this design; 200 MHz is the paper's clock, and the HLS tool scheduled for it with 27 % in reserve.
* **The board.** The class for it, the bring-up and the measurement scripts have run against simulations. No supply rail has been read.
* **FINN.** The QONNX export has run; the base engine of this repository is its own RTL with the paper's sizes.
* **The paper's training** on CIFAR-10 and CIFAR-100.
* **The formal proofs on generated RTL** (the paper uses SVA with PDR and BMC) and the queue and arrival proofs of Theorem 2.
* Any accuracy, latency, energy or resource number of the paper's system: the paper's values are in `ledger/paper_reported.json`; `ledger/measured.json` has no runs.

## GNNACC

The GNNACC accelerator in `gnnacc/` was checked later, in a container with Python 3.13, NumPy 2.5, PyTorch 2.6 (CPU), nbclient, g++ 13.3, the open-source `ap_int`
headers and tclsh; there was no Vitis, Vivado or board. Its 94 tests pass (`make gnnacc-test` with `GNNACC_AP_INCLUDE` set): the three testbenches for Q = 1, 2, 4, 8
in the C simulation and C synthesis build modes, the Python model against the C++ kernel on random call sequences, a sample of the kernel mutants (all 33
non-equivalent mutants with `gnnacc/hls/mutation_test.py`), the host code against an emulated IP, the notebook end to end on synthetic data, and the overlay scripts
under stand-in tools. `gnnacc/docs/REVISION_NOTES.md` lists what was found in the uploaded version and how each change is checked; no synthesis, timing, resource or
board figure exists for GNNACC either.
