# Verification

This file says what has been run for this repository, what each check establishes, and what has not been run.
Everything below was run in a Linux container with Python 3.13, NumPy, SciPy, PyTorch (CPU) with Brevitas and
QONNX, g++ 13, the open-source `ap_int` headers, tclsh, Icarus Verilog with cocotb, Verilator, Yosys with SymbiYosys
and Z3, the open HLS tool Bambu, and nextpnr with Project X-Ray. There was no GPU, no Vitis HLS or Vivado, no FINN and no board.

![what checks each claim](figures/verification_map.svg)

## What was run

| Check | Result | Command |
|---|---|---|
| Test suite | 605 tests pass, 2 are skipped because they build further simulations (`ACCORD_FULL_COSIM=1`) | `pytest` (with `ACCORD_AP_INCLUDE` or `GNNACC_AP_INCLUDE` naming a directory with `ap_int.h`, and `BAMBU` the HLS tool) |
| C simulation, anchor design point | 233,560 golden comparisons, 0 mismatches; 242 attack checks, 0 failures; 6,115 top-level checks, 0 failures | `make -C hls csim` |
| C simulation, second design point | 151,253 golden comparisons, 0 mismatches; 242 attack checks, 0 failures; 5,929 top-level checks, 0 failures | `make -C hls csim` |
| The same with every narrowed signal range-checked, and with `ap_int` storage and datapaths | the same counts, 0 mismatches, no signal outside its derived width | `make -C hls csim-range`, `make -C hls csim-apint AP_INCLUDE=…` |
| Mutation testing of the kernels and the IP top levels | all 60 mutants detected | `ACCORD_FULL_MUTATION=1 pytest tests/test_hls_csim.py` |
| RTL of the shell: lint and the timer's testbench | no warning; 32 checks pass; all 14 mutated timers fail the testbench | `make rtl`, `pytest tests/test_overlay_flow.py` |
| Co-simulation of the relation path on the RTL shell | 15 scenario runs pass and reproduce `ledger/rtl_cosim.json` number for number | `make cosim`, `ACCORD_FULL_COSIM=1 pytest tests/test_cosim.py` |
| **The whole path as RTL**: both IPs as generated Verilog, the shell and the control blocks under the PS driver | 7 scenarios on the test contract, 7 on the second and 1 at the paper's load reproduce `ledger/rtl_path.json` number for number; every output word, flag and counter equals the integer reference | `make path` |
| **The overlay of the PYNQ-Z2 as RTL**, from the ports of the processor to the relation path, DMA included | 4 scenarios reproduce `ledger/zynq_overlay.json` number for number; every output word, flag and counter equals the integer reference, no AXI3 rule broken, no byte misplaced in 400 copies | `make zynq` |
| **Its netlist** (Yosys), on LUTs, flip-flops, DSPs and block memories | 24 frames under the PS driver: every word equals the reference, every cycle, burst and beat is that of the RTL | `python3 hw/pynq_z2/run.py --netlist …`, part of `make bitstream` |
| **Its bitstream** (nextpnr, Project X-Ray), read back | 45,056 points proved equal to the netlist, 0 differ, 0 unknown, among them 510 pins of the processor; 15,977 registers with their first value | `hw/pynq_z2/readback.py`, part of `make bitstream` |
| The generated Verilog in the repository | what the flow makes of the sources, file by file | `make hls-open` (needs Bambu) |
| Proofs of the shell, the control blocks of the IPs, the address decoder, and the DMA and the bridge of the PYNQ-Z2 overlay | all 17 instances proved at the anchor parameters (124 assertions in 9 blocks), 25 of 25 covers reached | `make formal` |
| Separation of the shell's layers, from its netlist | 8 of 8 output groups depend on allowed inputs only | `python3 hw/formal/run.py --only cones` |
| Defects injected into the RTL | 58 of 58 caught: 47 fail a proof, 5 the cone check, 6 the co-simulation | `ACCORD_FULL_MUTATION=1 pytest tests/test_formal.py`, `ACCORD_FULL_COSIM=1 pytest tests/test_cosim.py` |
| Cell estimate of the shell and of the whole path | both map to UltraScale+ with Yosys; the whole path takes about 40 % of the LUTs of the ZU3EG | `make synth-estimate`, `make synth-path` |
| Seeded campaigns of the C++ kernels | 8.2 million honest frames (113.7 million rank decisions) and 2.63 million injected faults: no identity, visibility, admission or liveness event; no fault escaped | `python scripts/run_campaign.py --full` |
| Campaign mutants | all 11 kernels with one safety obligation removed produce events | `ACCORD_FULL_MUTATION=1 pytest tests/test_model_campaign.py` |
| Paper's derived numbers | 183 of 183 recomputed values agree with the printed ones within rounding | `python scripts/regenerate_numbers.py` |
| GNNACC (`gnnacc/`, see below) | 94 tests pass; 33 of 33 counted mutants detected | `make gnnacc-test`, `python3 gnnacc/hls/mutation_test.py` |

The default `pytest` run samples 23 of the 60 mutants and 5 of the 11 campaign mutants; `ACCORD_FULL_MUTATION=1`
runs all of them. The C-simulation figures are for `SEED = 7`, `SCALE = 1.0` (the Makefile defaults). The
default run also holds five of the 15 co-simulation runs, short runs of the whole path as RTL and a sample of the RTL defects; `ACCORD_FULL_COSIM=1`
and `ACCORD_FULL_MUTATION=1` run all of them, and `make mutation` sets both.

## The integer reference model

`pytest` covers each layer of `accord/` against the paper's statements and against brute force where the
state is small enough.

| Area | Tests | What they establish |
|---|---|---|
| Arithmetic (`test_arith.py`, 19) | RNE shift and division against exact rational rounding, monotonicity, saturation, ceiling division, the CRC-16/CCITT-FALSE check value | the primitives every other layer relies on |
| Contract (`test_contract.py`, 8) | deterministic construction and JSON round trip, candidate pool, `ω̄` capped by the shadow word, winner/rival/exit rule, requests from the five-axis table, the tie order by source and coordinate key | the manifest means what the paper says |
| Certification (`test_certify.py`, 40) | uniform-disclosure Lemmas 1–3, Eq. (8) closed form against its definition and the paper's example, interval bounds against the paper's split, closure and the tie rule, CA-ARCS with unlimited slack returning the reference set, both schedulers, slack 0, rescue only when allowed, only the masked bits influencing a bound | the certifier is sound, and equal to the reference when it may disclose everything |
| Checker (`test_checker.py`, 15) | checker bounds equal certifier bounds; an accepted witness is blind to undisclosed bits and sound for every completion; a witness altered without a matching digest fails on the digest, and one with a recomputed digest (the digest is no secret) still fails on closure, cardinality, masks or the rescue flag; refusals carry no grant; exact ties; rescue needs the predicate; the GCT accepts only this frame's checker grants | Lemma 1 as the checker enforces it |
| Rescue (`test_rescue.py`, 4) | the message bound `Ω` holds for every relation, the predicate is monotone in the budget, a closed predicate keeps the winner against real omissions | Eqs. (12)–(13) are respected, with the explicit rounding terms |
| Theory (`test_theory.py`, 10) | anchor constants, Lemma 2 term budget and contraction, the rounded width bound, Corollary 1 bands and floor, Proposition 1 coefficients, stop-depth moments and the bit-product fraction against the paper's reported ranges, the `p_0`-only bound | the closed forms agree with the interval arithmetic and the printed values |
| Pipeline (`test_pipeline.py`, 30) | honest sidecar; hostile sidecar; forged and replayed grants; payload faults, among them a valid row of another frame; deadline, checker fault and exit; every frame retires once; `Adm_C` refusing inadmissible vectors; unlimited slack equals full q10 service | Theorems 1 and 2 at the model level |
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
| Dimensions | `N = 16`, `D = 128`, `d_c / d_s / d_m = 24 / 16 / 24`, `b_p = 6` | `N = 12`, `D = 64`, `d_c = 16`, `d_s = 12`, `d_m = 16`, `b_p = 5`, 7 classes |
| Class tables | 3 candidate groups, 2 packet classes, 2 service classes | 4 candidate groups, 1 packet class, 3 service classes |
| Tie order | source key shared by four tokens, the coordinate key decides among them | a shuffled order with three source keys |
| Rounding | `σ = 4` | `σ = 0`, `s_msg = 0`, 20-bit shadow state |
| Cases | 493 (16 through the trunk) | 493 (16 through the trunk) |
| Golden comparisons / mismatches | 233,560 / 0 | 151,253 / 0 |
| Attack checks / failures | 242 / 0 | 242 / 0 |
| Top-level checks / failures | 6,115 / 0 | 5,929 / 0 |

The second point exists so that the kernels are not tied to one set of dimensions. The suites are required by a
test (`test_golden_suite_covers_every_outcome`) to contain exits, commits, non-commits, rescues, refusals,
range, deadline, checker-fault and replay failures, ties, forged grants and trunk cases, every checker rejection
reason, and a frame that overruns `T_max`. The anchor suite has 51 exits, 306 frames that commit a correction
and 136 non-exit frames that do not (together the 493 cases), 69 destinations committed through a checked
rescue, 844 refused witnesses, 263 witnesses claiming an exact tie, 8 frames with a checker fault and 24 with
a payload row that fails replay (wrong CRC, owner, epoch or frame ID, or changed payload).

The attack part acts on the trusted side with what a vector cannot express, because a grant is a keyed tag that
a Python file cannot carry: a grant with a modified member, degree, destination, rescue flag, member count,
frame, epoch or tag (every one refused by the GCT), a second grant for one destination, a grant replayed into
the next frame or epoch, evidence of another frame or epoch (checker reason `epoch`), a second Commit (no
effect), the visible logits being `z_B` or `z_B + Δz_G`, and a gate whose `z_B` differs from the one under which
a rescue was granted (`Adm_C` fails and `z_B` is retired).

The same flow runs for one deployed contract given as a manifest (`make -C hls csim-manifest MANIFEST=...`,
with `CHECK=range` or `CHECK=apint` for the two word-length builds).
`test_a_manifest_gives_the_same_vectors_and_the_make_target_runs` checks it on the anchor contract's manifest:
the vectors are byte-identical to the built-in ones and the simulation passes. The flow has also been run on fifteen
other random contracts at five design points (`N` from 6 to 24, 8-bit scores, a 7-bit prefix, an exit threshold of 40): 0
mismatches. A pool that does not fit the paper's witness queue is refused at compile time. No contract of a model
trained to convergence exists here. Not every contract can show every situation, exact score ties in particular: the
generator gives up after a number of tries, and both it and the testbench name what a contract does not reach.

## The two IPs and the payload buffer

The top-level part of the testbench drives `accord_producer` and `accord_checker` through their AXI4-Stream
arguments and the memory between them, as the block design connects them.

* **Every golden case is replayed through the two IPs** and must give the visible result of the reference:
  logits, `c`, the exit flag and the obligation flags. A case's rewritten witnesses are applied to the records on
  their way to the checker IP, and its changed payload rows are the rows in the payload buffer. For a frame
  whose deadline has passed the checker IP retires `z_B` without evaluating the other obligations, so only
  `DeadlineOK` is compared there.
* **What happens between the IPs:** packets of another frame, and of the same frame ID in another epoch, in front
  of the real ones (dropped); a record cut short (dropped); a producer that never ends the frame, sends no
  evidence, or stops inside the evidence packet (the base logits retire with `DeadlineOK` false; the following
  frames drop what was left and are served again); an expired deadline (nothing more is taken or checked); a
  raised fault input; evidence with a word outside q10 (dropped, nothing granted); a frame ID reused inside the
  4-frame window (fails closed) and after it (accepted); a flood of records (the checker IP takes `4 N` and
  retires); an exiting frame (the producer writes and sends nothing, the checker IP retires at once); output
  bursts (TLAST on every `burst`-th packet).
* **The payload buffer:** the read port serves one read per granted row and frame, also when several
  destinations were granted the same row (the row counter of the checker IP against the reference's grants);
  rows of another frame in the slot (the grants are given, replay refuses the rows); rows nobody was granted
  and the three other slots filled with arbitrary words (nothing changes); the frame window (with four frames
  in flight the producer leaves the fifth at its port, takes it when one has retired, and all five are served
  from their own slots); a producer that ignores the window (the earlier frame of the two that share a slot
  fails replay and retires its base logits, the later one is served).
* **Frames that have left:** three frames retire before the producer has taken a packet, one of them by its exit
  test. The producer takes the three packets, writes no payload word, sends nothing, counts two skipped frames
  and one exit, and serves the next frame as usual.
* **The C++ top levels against the Python model of the PL.** `hls/tb/stream_dump.cpp` prints every word that
  crosses between the IPs and the frame's slot of the payload buffer; `tests/test_stream.py` requires the
  evidence, witness, payload and output words and all counters to equal those of `accord/pl.py`, on both design
  points, including frames with an expired deadline, a raised fault, and frames that leave the gate before the
  producer comes to them. The model records every read through
  the read port: over all frames the reads are the granted rows, each once, and none for a frame that exits or is
  late before its turn; a frame that stalls may have read rows granted to it by then, never any other. The same test file checks that a producer running ahead inside its window
  changes nothing, that one running five or nine frames ahead costs exactly the frames whose slot was written
  again their correction, and that bits flipped at random in the witness records never make anything visible
  that the reference pipeline would not make visible under the same rewritten witnesses.

Separation is tested on the sources: the include closure of the producer IP holds neither the checker, the gate,
the grant token nor the message kernels, and that of the checker IP holds no certification code of the producer;
the HLS script builds each IP from exactly its own sources; each IP links from its own sources alone; only the
checker source holds the grant secret; the checker IP names its payload port in one statement, the read of a
member of a Graph Commit Table entry inside the replay loop, and the producer IP writes a frame's rows before it
sends anything that names the frame. This is a statement about the C++ and the build scripts, not about
synthesised logic.

## Word lengths

`accord/widths.py` derives, from the role formats and the frozen tables, a bound and a signed width for every
accumulator of the relation path. `tests/test_widths.py` evaluates every signal with the reference arithmetic on
extreme and random inputs: no signal leaves its bound, and the bounds an input can reach are reached to within
one bit (the trunk and score accumulators exactly), so the widths are not padded. The kernels narrow each signal
to its width. Two extra builds of the whole testbench check that this changes nothing:

* `-DACCORD_RANGE_CHECK`: every narrowed signal is checked against its width while the suite runs; a width set
  too small stops the simulation (three such cases are tested);
* `-DACCORD_AP_INT`: stored words are `ap_int<10>`, `ap_int<8>` and `ap_int<SHADOW_BITS>` and every accumulator
  passes through `ap_int<W>`, as in synthesis; the results equal the 64-bit reference, and a width set too small
  makes the suite fail.

## Block design, build scripts and the deadline timer

`tests/test_overlay_flow.py` runs the real scripts under tclsh against recording stand-ins for the tools'
commands and reads back what they ask for. It checks the structure, not the tools.

* `hls/scripts/run_hls.tcl`: two projects, the tops `accord_producer` and `accord_checker`, disjoint source
  lists, the part, the 5 ns clock, the export; both ways a tool may pass the script's arguments; its error exits.
* `hw/pl/accord_overlay.tcl`: exactly two HLS IPs, and one cell for everything between them, the RTL shell,
  built from the five files that are simulated and proved; the base packets reach the checker through the shell
  alone; the producer is fed by its own DMA channel only and reaches the checker through the evidence and
  witness queues only; the producer drives the write port of the payload buffer, the checker the read port, and
  the two pins of the checker's memory interface that could write stay unconnected; nothing of the speculative
  layer drives a pin of the checker, and the one signal into the speculative layer is the count of retired
  frames; the checker is the only writer of the output stream; no net carries a grant; every pin the script
  names exists on the shell with that direction, and every plain pin of the shell is connected; the shell gets
  the parameters `accord.shell.parameters` derives for the contract (queue depths of the paper for the packet
  sizes of two contracts, four frame slots, the deadline with its guard band, a counter for every frame that can
  be in the system), and its Verilog defaults are those of the anchor; the script stops when timing is not met
  or an IP is missing.
* `hw/pl/build_overlay.sh`: from a manifest to a checked bitstream in order, and its error exits.
* The parameters written into the block-design script equal those generated from the anchor contract, so the two
  cannot drift apart.
* `hw/rtl/accord_deadline_timer.v` in RTL simulation: age from the header word, expiry exactly one cycle after
  `T_max`, several frames in the system, stalled handshakes, bursts without gaps, a frame entering as another
  retires, a stray output packet, overflow failing closed, the count of retired frames at every step and the
  retirement strobe. An unknown value counts as a failure. Fourteen edits of the timer each make the testbench
  fail.

## The whole path as RTL

`hw/path` simulates the programmable logic as one piece of Verilog: the shell, and both IPs as the open HLS flow
generates them from the C++ sources ([OPEN_HLS.md](OPEN_HLS.md)). The PS driver works at its pins. This closes the gap
between the C simulation, which has no clock, and the co-simulation of the shell, in which the IPs are models:

* **The same results.** 24 frames one at a time and 8 in bursts through `accord/driver.py`: every output word, flag and
  counter of both IPs is the one of the integer reference; so it is with random pauses on all three streams, on the
  second contract, and on 40 frames with the paper's load. `hw/ps/bringup.py --rtl` makes the comparison of the board
  bring-up on this RTL.
* **A hostile producer.** The bench takes the place of the producer IP and alters what it sends in 21 ways: bits of a
  record, another neighbour with a digest that fits, planes claimed that were not disclosed, a turned tie flag, a rescue
  without need, records doubled, withheld, cut, too long, reordered, of another destination, frame or epoch, a flood,
  evidence cut or outside its format, payload rows with a flipped bit, of the frame before, or exchanged. Over 400 frames
  the RTL and the reference give the same output words and the same counters: 41 frames retire their base logits, and
  the others commit exactly what the evidence supports.
* **Every deadline.** The deadline of one frame is moved over the whole service, 1,179 times. The frame commits its
  correction or retires its base logits, never anything else, and it has left at most 918 cycles after the timer
  expired; the guard band is 2,032. In a burst that is too long the last late frame leaves before `T_max`.
* **Faults.** A pulse on the fault line during a frame, a flipped bit in a granted payload row and one in a row nobody
  was granted: base logits, base logits, no effect; the next frame commits.
* **The Verilog belongs to the sources.** `tests/test_open_hls.py` compares digests of the C++ files with those in
  `hw/gen/manifest.json` on every run, and with the tool at hand generates both IPs again and compares file by file.
  It also reproduces the one defect of the tool that the flow corrects.

The IP control blocks (`accord_ip_regs.v`) and the address decoder of `accord_path.v` are proved like the blocks of the
shell. What a run on this RTL does not show: timing closure, the AXI DMA cores, and the output of Vitis HLS.

## The RTL shell: co-simulation, proofs, netlist

The shell (`hw/rtl/accord_pl_shell.v`) is the RTL between the PS and the two IPs: four stream queues, the
payload buffer, the deadline timer and the probe. Three checks run on it with open tools.

**Co-simulation** (`hw/sim`, Icarus Verilog and cocotb; [SIMULATION.md](SIMULATION.md)). The shell runs with
cycle-level models of the two IPs and the PS. The models decide what the integer reference decides, and put
every word on the pins. Fifteen scenario runs are recorded in `ledger/rtl_cosim.json` and reproduce number for
number. Where time plays no part (a burst, backpressure from the PS, a flipped payload bit, a forged witness
record), output packets, every counter of both IPs, the rows read through the read port and the content of the
memory equal the untimed reference; so they do with random delays at every step of both IPs and in every stream,
on two contracts with shells of different sizes. Where time decides (a slow producer, a silent one, overload),
frames retire their base logits at the deadline of the RTL timer and every frame served in time equals the
reference. In every run
the registers of the probe equal a count made at the pins of the shell, port B never reads a word port A writes
in the same cycle, and no queue exceeds what it holds. The PS driver itself (`accord/driver.py`, unmodified)
serves two bursts on the simulated board and returns what it returns on the virtual board; sizing its bursts
from the probe, it serves without a miss the load under which six of ten frames are late otherwise.

**Proofs** (`hw/formal`, SymbiYosys with Z3). Each block carries its properties in an `ifdef FORMAL` section.
They are proved by k-induction, that is for every sequence of inputs of any length, and for the parameters each
of the seven instances has in the shell at the anchor (queues of 64, 256 and 2,048 words in the memory, the
512-word payload buffer, eight age counters against 77,968 cycles); a test compares the parameters of the proofs
with those of the design. The control blocks of the two IPs, the address decoder of the whole path, and the DMA
channels and the bridge of the PYNQ-Z2 overlay are proved in the same way. The queue's proof assumes one thing of its surroundings, which AXI4-Stream requires:
a word that is offered stays until it is taken. The blocks on AXI4-Lite assume the same of their requests, and the
control block that its core answers as the generated ones do. The others assume nothing but a reset at the start, the
memory not even its initial content. The cover statements run on small instances, because each is a trace that
fills a queue or lets a frame expire; all are reached, so the properties are not satisfied vacuously.

| Block | Proved |
|---|---|
| `accord_axis_fifo` | the queue never holds more than its capacity; one arbitrary word comes out unchanged, once, and as the same number in the sequence as it went in; the occupancy it reports is words in less words out; the master side keeps its word until it is taken |
| `accord_tdp_ram` | a word read through the read port is the word last written through the write port, or what the memory held at the start if there was none; nothing else changes the memory |
| `accord_deadline_timer` | against a restatement of its specification from its four pins: words and frames are counted as specified; one arbitrary frame keeps its own counter from its header word until it retires; when it is the oldest, `elapsed` is its age and `expired` its age against the deadline; a counter stops at its top; an overflow stays and holds `expired` high; the retirement strobe is the retirement |
| `accord_probe` | AXI4-Lite responses are held until taken and follow requests one for one; the maxima are maxima; one arbitrary histogram bin counts the retirements that fall into it, and counts from zero after a clear |
| `accord_ip_regs` | AXI4-Lite responses are held until taken; every call of an IP was asked for by a start or by auto-restart, and none is begun twice; one arbitrary byte of a register keeps what was written; one arbitrary counter reads as the IP wrote it last |
| `accord_axil_decoder` | one answer per request, one at a time, from the block that was addressed; no request reaches another block |
| `accord_dma_mm2s` | exactly the beats that hold the words of a transfer are asked for, in bursts AXI3 allows; the queue has a place for every beat that comes, so none waits; requests and words keep still until they are taken |
| `accord_dma_s2mm` | every word that comes is counted and goes into a beat at its place, none beyond the buffer; all beats of a burst are there before it is announced; requests and beats keep still until they are taken |
| `accord_gp_bridge` | a burst gets one answer per beat, each from the address it names, the last one marked; an address beside the register blocks reaches none of them and is an error; an error of any beat of a write burst is reported; in reset nothing is taken |

**Cones** (`hw/formal/run.py --only cones`, Yosys). For every group of outputs of the shell at the anchor
parameters, the inputs in its cone of influence are read from the flattened netlist, through registers and
memories, and compared with the inputs the group may depend on. An input outside the cone of an output cannot
influence it whatever the two IPs and the PS do. The base path, the output path and the deadline timer depend on
nothing the producer drives and on nothing of the probe's bus; the write side of the payload buffer does not
depend on the read port; the probe depends on handshakes and enables, never on a data word. This is the
separation of the paper's Fig. 1 for the part of the design that is RTL here; the block-design test above checks
it between the shell and the IPs.

**Defects.** A check that cannot fail shows nothing, so the tests break the RTL and require a failure:
47 edits of a block must fail its proof (among them the fourteen timer edits of the testbench), 5 leaks
between layers must fail the cone check, and 6 edits must fail the co-simulation. All 58 are caught.

**Cell estimate** (`hw/synth`, Yosys `synth_xilinx` for UltraScale+; `ledger/rtl_synth.json`). The shell maps
to 794 LUTs, 665 flip-flops, 3 RAMB36 and 1 RAMB18; the evidence queue, the witness queue and the payload
buffer become block RAM, the two small queues LUT-RAM. With both generated IPs the whole path takes 28,314 LUTs,
20,240 flip-flops, 38 RAMB36 and 71 DSP blocks, 40 % of the LUTs of the ZU3EG. These are estimates without
placement, routing or timing, and not Vivado results.

**From the netlist to the bitstream** (`hw/pynq_z2`). For the PYNQ-Z2 the chain does not end at an estimate. Yosys maps the overlay to
the cells of the Zynq-7020, and the PS driver runs on those cells in a simulation: the models of LUTs and carry chains are proved
equal to Yosys' own, the block memories have a model of their own that refuses every mode it does not cover. nextpnr places and
routes them, and the bitstream is read back and compared with the netlist: what every flip-flop takes next, every pin, setting and
content of a memory or a DSP, the pins of the processor, and the first value of every register. The comparison is one that can
fail; a test changes a table, a wire and a pin, and each is found. [PYNQ_Z2.md](PYNQ_Z2.md#is-the-bitstream-the-design) has the
steps and what the netlist run found.

## Mutation testing

`tests/test_hls_csim.py` copies the sources, applies one edit, rebuilds the testbench and requires it not to
pass. The 60 edits cover rounding (tie direction in the shift and the division, a term of the CRC), the checker (tie
flag, closure, one member of two looked at, the ends of an interval product, rescue predicate, digest, a second verdict
per destination, evidence epoch, tie order), the gate
(deadline off by one, payload CRC, ownership, epoch and frame ID, GCT tag, `RangeOK`, `Adm_C`, checker fault),
the certifier (gap-scheduler tie break, q6 proposal, bounds left stale after a new query plane, interval ends, the
tie order), the omission bound, the shadow saturation, shadow state left from the frame before, the ReLU, the trunk (rounding,
a byte in the wrong lane, half a lattice word), the exit test, the rival tie rule, two cycle counts, and the two IP top levels: records or evidence of
another frame taken, the epoch of a packet ignored, the non-reuse window ignored, work continued past the
deadline, the fault input ignored, evidence outside q10 accepted, a record checked before its evidence, a flood
taken without limit, every output packet closed, packets sent for an exiting frame, the sign of an evidence
word lost on the wire, and the payload buffer with its window: a row read from the wrong source or from the
slot of another frame, a granted row read once per grant, every row of the slot read, rows written into the
next slot, the frame window ignored or one frame too wide, and the rule for frames that have left: work for
such a frame, a frame in the gate skipped, a skipped frame not counted as taken, an exit counted as skipped.
Fifty-nine must be detected on both design
points; the shadow-saturation edit is required on the second point only, because the anchor's 24-bit shadow
state does not saturate in the vectors. All 60 were detected in the full run.

Surviving mutants in earlier rounds led to the tie-heavy, near-tie and rescue-boundary vector classes, to the
attack part of the testbench and to the second design point. One edit, the level scheduler's minimum-depth
filter, could not be told apart on any input tried (25,711 level steps) and is not listed
(`docs/ASSUMPTIONS.md`).

## Seeded campaigns and model studies

`hls/tb/campaign.cpp` runs the kernels on seeded synthetic frames (four operand regimes: Gaussian, a planted
neighbour, near ties, exact ties) and compares every committed destination with a brute-force q10 reference. A
frame depends only on the seed and its index, so a campaign split into shards gives the same totals.
`ledger/model_campaign.json` records the runs:

| Campaign | Frames | Rank decisions | Events |
|---|---|---|---|
| honest, anchor contract | 5,200,000 | 82,775,640 | 0 |
| honest, anchor contract, slack 8 (rescues and refusals occur) | 1,000,000 | 10,342,359 | 0 |
| honest, second design point | 2,000,000 | 20,593,321 | 0 |
| fault injection, anchor contract | 1,810,927 faults | 29,575,474 | 0; no fault escaped |
| fault injection, second design point | 818,587 faults | 9,363,443 | 0; no fault escaped |

An event is an identity, visibility, admission or liveness violation. The 23 fault classes are 14 kinds of
rewritten witness, 2 of forged grants, 5 of payload rows changed after the check (payload byte, row epoch, row
frame ID, owner, CRC), a raised checker fault and a stall past the deadline; every fault is accounted for by
exactly one stopping place (a checker reason, the GCT, replay, the deadline, the fault flag, or a rewritten
witness that is itself a correct claim). The campaign is not vacuous: eleven kernels with one safety obligation
removed each produce events.

These are model-level campaigns on synthetic operands. They are not the paper's board campaigns and carry no
timing or energy information.

`scripts/run_studies.py` runs four studies with the integer reference (`ledger/model_studies.json`): stopping
depth against the certifiable depth of Lemma 3 (24,000 destinations: no destination stops deeper than `T_cert`
under either scheduler; mean stopping depth 1.18 with level-synchronous and 1.56 with gap-gain requests against
a mean `T_cert` of 2.97), proposal width, pool size, and how much of the omission bound of Eq. (12) a real 2→1
omission uses (at most 3.6 % for Gaussian payloads and 11.1 % for full-scale payloads; the bound is never
exceeded).

## Training and export

`accord/model/functional.py` is the relation path as one function over a backend. With the NumPy backend it
equals the integer pipeline exactly (`test_model_functional.py`, 11): the forward pass against the reference,
ties in the contract order, dense ranks, untrained latents inside their formats, the export round trip, a
regime in which the saturations are active, and graph-aware quantization (protective masks change the training
path only). `test_train_numpy.py` (12) checks the specification sizes and the paper's constants, the
learning-rate schedule, bit allocation and the six penalties. `test_export.py` (20) checks the contract round
trip through the qparams, the exit-threshold, output-range and LUT fitting over the five axes of the request
table, that `final_logits` equals the protocol when every request is granted, that the calibration report is
labelled as calibration-split statistics, and the command line.

`tests/test_torch_model.py` (8) runs the PyTorch backend and the Brevitas base engine: backend equality with the
NumPy backend in evaluation mode, protective masks in training mode only, gradients reaching every latent,
qparams to contract to oracle equality, network shapes, the weight count of the specification, one finite
training step. `tests/test_qonnx_export.py` (4) exports the base engine and the relation trunk to QONNX and
checks that the exported graphs compute what the Brevitas modules compute.

Not run: training to convergence (no GPU; the recipe is 360 epochs) and the FINN build. No trained model exists,
so no accuracy number comes from this repository.

## PS side

`test_driver.py`, `test_bringup.py`, `test_virtual.py`, `test_notebooks.py`, `test_regmap.py` and `test_measure.py` check,
without hardware:

* the driver over the PL model behind DMA and MMIO fakes: three transfers per burst, the burst register, frame IDs
  and epochs, the counters, a receive channel that ends its transfer at TLAST as an AXI DMA does, a producer that
  sends nothing (every frame still retires with its base logits), bursts sized by a limit or by the frame interval
  from the probe (other transfers, the same results);
* the bring-up comparison: a faithful board shows no difference; neither does one that retires frames at the
  deadline, before their turn or among their records, where the counters that depend on time are compared as
  bounds; a differing board is reported;
* the virtual board (`accord.virtual`: the driver's PYNQ calls answered by the PL model), the bring-up script and
  the notebook `notebooks/relation_path.ipynb` run on it, and the register map of the probe against the RTL that
  decodes it;
* the same bring-up script on the whole path as RTL (`--rtl`), where the comparison is between generated hardware and the
  model;
* the register-map parser and the register-call protocol, and the reduction of board records to energy, latency
  percentiles, retirement and counter validation on constructed traces.

These show that the control flow and the data formats are consistent with the model and with the generated RTL; they say
nothing about a board.

## The paper's guarantees

Table 3 of the paper states what each guarantee rests on. This is how much of that is reproduced here.

| Paper | Reproduced here | Not reproduced |
|---|---|---|
| G1: each committed destination uses its reference Top-`R` identity (Lemma 1, full-pool coverage, tie order, independent recomputation) | Lemma 1, coverage, tie order and recomputation as tests of the model and as bit-exact kernels; mutations of the checker's tie, closure, rescue, digest, epoch and tie-order steps are detected; the generated checker answers 400 altered frames as the reference does | the proof on generated RTL |
| G2: no correction visible before one atomic Commit; the checker is the sole grant source | the Commit rule as one function; forged, modified and replayed grants refused; tag formed only in the checker source; second Commit has no effect; in the checker IP the grant has no port, and the block design has no net that carries one; the output stream has one writer; the generated RTL shows `z_B` or the supported correction in every run | permission gating and shadow isolation as proofs on synthesised logic |
| G3: a checked rescue keeps its winner; refused work has no authority; a failed frame retires `z_B` | the omission bound and predicate (Eqs. 12–13) against real omissions; retirement on payload, deadline and checker faults | — |
| G4: each frame retires once by `T_max` | each frame retires exactly once in the model, in the kernels and through the two IPs; a silent producer, a producer that stops inside a packet and an expired deadline retire `z_B`; on the generated RTL a deadline in every phase of the service, and a burst that is too long, end before `T_max`; the timer proved | queue, service and arrival proofs of Theorem 2, which need the system's arrival model and RTL timing |
| Theorem 1 | its statement as an end-to-end test against a hostile sidecar, at model level and through the two IPs; replay of current-frame payload only (frame ID, epoch, owner, CRC); the base path free of the producer by construction of the block design; the same with a hostile producer on the generated RTL | the post-HLS properties (GCT allocation only from the checker's token, current replay, no visible path from shadow state before the Commit, no back-pressure of the base engine) as proofs on RTL (the paper uses SVA with PDR and BMC) |
| Accuracy and efficiency | — | measured in the paper; nothing here is trained or measured |

## What has not been run

* Vitis HLS and Vivado: the scripts and the interface pragmas have run under recording stand-ins only. The RTL that is
  simulated here comes from another HLS tool. No synthesis, timing, area or power figure of the vendor tools exists for
  these IPs or this block design.
* Place and route for the Ultra96-V2: 200 MHz is the target the HLS tool scheduled for, and nothing here has confirmed it. The overlay
  for the PYNQ-Z2 is placed and routed with open tools and reaches 45.8 MHz by their timing model, which is not the vendor's.
* The FINN build of the Stable Base Engine, and training to convergence.
* Board bring-up and rail measurements.
* The formal proofs on generated RTL (the paper uses SVA with PDR and BMC) and the queue and arrival proofs of
  Theorem 2. The proofs of `hw/formal` are about the shell, the control blocks and the decoder, not about the two cores.
* Any accuracy, latency, energy or resource number of the paper's system: the paper's values are in
  `ledger/paper_reported.json`; `ledger/measured.json` has no runs.

## GNNACC

The GNNACC accelerator in `gnnacc/` was checked later, in a container with Python 3.13, NumPy 2.5, PyTorch 2.6
(CPU), nbclient, g++ 13.3, the open-source `ap_int` headers and tclsh; there was no Vitis, Vivado or board. Its 94
tests pass (`make gnnacc-test` with `GNNACC_AP_INCLUDE` set): the three testbenches for Q = 1, 2, 4, 8 in the C
simulation and C synthesis build modes, the Python model against the C++ kernel on random call sequences, a
sample of the kernel mutants (all 33 non-equivalent mutants with `gnnacc/hls/mutation_test.py`), the host code against an
emulated IP, the notebook end to end on synthetic data, and the overlay scripts under stand-in tools.
`gnnacc/docs/REVISION_NOTES.md` lists what was found in the uploaded version and how each change is checked; no
synthesis, timing, resource or board figure exists for GNNACC either.
