<h1 align="center">ACCORD-IC</h1>

<p align="center"><b>Low-bit graph inference on an FPGA: a fast path proposes, a small checker decides.</b></p>

<p align="center">
<a href="https://github.com/VKHS/ACCORD-IC/actions/workflows/ci.yml"><img src="https://github.com/VKHS/ACCORD-IC/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
<a href="https://doi.org/10.1145/3840404.3848358"><img src="https://img.shields.io/badge/ASP--DAC_2027-10.1145%2F3840404.3848358-0b6b5d.svg" alt="Paper"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2a78d6.svg" alt="License: MIT"></a>
<img src="https://img.shields.io/badge/python-3.10%2B-1f5a96.svg" alt="Python 3.10+">
<a href="docs/PYNQ_Z2.md"><img src="https://img.shields.io/badge/bitstream-open_tools_only-8f4a00.svg" alt="Bitstream built with open tools only"></a>
<a href="https://colab.research.google.com/github/VKHS/ACCORD-IC/blob/main/notebooks/relation_path.ipynb"><img src="https://colab.research.google.com/assets/colab-badge.svg" alt="Open in Colab"></a>
<a href="https://codespaces.new/VKHS/ACCORD-IC"><img src="https://img.shields.io/badge/open_in-Codespaces-24292f.svg" alt="Open in Codespaces"></a>
</p>

<img src="docs/figures/hero.svg" width="100%" alt="Score intervals of five candidate neighbours shrink until two are certain; the claim goes to a checker, which grants it and refuses a forged one">

A graph layer needs the best few neighbours of every token, and near a tie a single bit picks the wrong one. ACCORD-IC
reads 6 of the 10 bits of each score, and further bits only where two neighbours are still too close to call. The result
goes to an independent checker as a claim. The checker computes it again from the evidence; only what it grants can change
the output, in one atomic Commit per frame. Everything else keeps the result of the base network. So the neighbours are
always those of the 10-bit scores, at a fraction of their cost.

This is the implementation of the ASP-DAC 2027 paper *ACCORD-IC: Contract-Checked Relation Transactions for Low-Bit Dynamic
CNN–GNN Inference* by Abdolvahab Khalili Sadaghiani (Linköping University) and Jose Nunez-Yanez (Linköping University and
Universidad Politécnica de Madrid): from the integer model through C++ for HLS to RTL that runs on your laptop, and on to a
bitstream for a PYNQ-Z2, built with open tools only.

## See it work

```bash
git clone https://github.com/VKHS/ACCORD-IC && cd ACCORD-IC && pip install -e .
python -m accord      # one transaction step by step, and a producer that lies; takes a second
make demo-rtl         # the whole accelerator as RTL under its driver; needs verilator and g++
```

```text
frame  outcome       cycles in the system    at 200 MHz  equal to the reference
    0  commit              34,502            172.5 us   yes
    1  commit              34,637            173.2 us   yes
    2  commit              39,952            199.8 us   yes
    3  commit              32,117            160.6 us   yes
    4  commit              34,958            174.8 us   yes
  ...
   11  commit              32,024            160.1 us   yes
   12  exit                   161              0.8 us   yes
   13  commit              31,647            158.2 us   yes
  ...
PASS smoke     32 frames through the PS driver, every word equal; 29,883 to 43,479 cycles, 161 for an exit  [7 s]
```

The last command is not a model of the hardware. It is the Verilog of both IPs, generated from the C++ in this repository
by an open HLS tool, with the queues, the payload buffer, the deadline timer and the control registers, simulated cycle by
cycle while the same Python driver that would run on a Zynq board talks to its pins. The same Verilog is here
[as a bitstream](#on-a-pynq-z2-with-open-tools), proved equal to what was synthesised.

| I want to | Start here |
|---|---|
| understand the idea | `python -m accord`, then [section 1](#1-the-relation-transaction) |
| try to fool the checker | [in your browser](docs/demo/README.md), or [`examples/fool_the_checker.py`](examples/fool_the_checker.py): write an attack in five lines |
| watch the hardware, signal by signal | [`examples/frame_on_rtl.py`](examples/frame_on_rtl.py) `--waves frame.fst` |
| build it for my own model or sizes | [`examples/my_contract.py`](examples/my_contract.py), [docs/OPEN_HLS.md](docs/OPEN_HLS.md) |
| take a proved RTL block for my own design | [hw/README.md](hw/README.md#blocks-to-take-away): stream queue, deadline timer, AXI4-Lite control block, probe |
| put it on a board | [`hw/pynq_z2/overlay`](hw/pynq_z2/overlay): a bitstream for the PYNQ-Z2 and the command that checks it; [docs/HARDWARE.md](docs/HARDWARE.md): Ultra96-V2, the paper's board |
| get a bitstream of my own version, with nothing to install | fork, change the Verilog, push: [a workflow](.github/workflows/pynq-z2.yml) builds it, runs its netlist and proves the file ([how](docs/PYNQ_Z2.md#building-it-again)) |
| change something or add to it | [CONTRIBUTING.md](CONTRIBUTING.md), with open tasks of every size |

### What it achieves

| | The paper, measured on the Ultra96-V2 | This repository, simulated if not said otherwise |
|---|---|---|
| CIFAR-100, optimized build | **93.0 %** Top-1 at **0.158 ms** p99 latency | – |
| Neighbour selections certified from 6 of 10 bits | **87 %** | – |
| Against full 10-bit service | equal accuracy within ±0.25 pp, **51.0 %** lower energy–delay product | – |
| Clock cycles per frame | 31,000, set by the base engine | **19,254** for the relation path, generated RTL, same load |
| Wrong neighbours made visible | 0 in the board campaigns | **0** among 114 million in the C++ model, 0 of 2.63 million injected faults |
| Relation path in LUTs | 7.7k with Vitis HLS, 3.9k of them trusted | 28.3k with the open HLS tool (Yosys estimate) |
| On a chip | Ultra96-V2 at 200 MHz | placed and routed for the PYNQ-Z2 with open tools, 41.7 MHz; no board run yet |

[Three kinds of numbers](#three-kinds-of-numbers) keeps reported, simulated and measured values apart, and every figure says
which kind it shows. The repository also holds **GNNACC**, a separate quantised graph-layer accelerator for the same board
([`gnnacc/`](gnnacc/)).

If this is useful to you, a star helps others find it.

## Contents

1. [The relation transaction](#1-the-relation-transaction)
2. [Certifying identity at low precision](#2-certifying-identity-at-low-precision)
3. [From a trained network to the contract](#3-from-a-trained-network-to-the-contract)
4. [The hardware](#4-the-hardware): [two IPs](#two-ips-and-what-lies-between-them) · [the whole path as RTL](#the-whole-path-as-rtl) ·
   [on a PYNQ-Z2](#on-a-pynq-z2-with-open-tools) · [the shell](#the-shell-proved-and-simulated) · [as in the paper](#as-in-the-paper)
5. [Compatibility with the paper](#5-compatibility-with-the-paper)
6. [What the paper reports, recomputed where the code can](#6-what-the-paper-reports-recomputed-where-the-code-can)
7. [Verification](#7-verification)
8. [GNNACC: a quantised graph-layer accelerator](#8-gnnacc-a-quantised-graph-layer-accelerator)
9. [Where the paper's parts are](#9-where-the-papers-parts-are) · [Repository map](#repository-map) ·
   [Commands](#commands) · [Three kinds of numbers](#three-kinds-of-numbers) · [Figures](#figures) ·
   [Citation](#citation) · [License](#license)

## 1. The relation transaction

A dynamic CNN–GNN selects, for each of N tokens, its Top-R neighbours from reference scores `s_ij = q_iᵀk_j + b_ij` in a
10-bit contract (q10). An untrusted sidecar proposes the sets from 6-bit codes and hands a *witness* to the checker. The
checker trusts nothing in it, and no other part of the design can mint a grant.

<img src="docs/figures/system_overview.svg" width="100%" alt="One frame's relation transaction by trust layer">

*Figure 1. One frame's relation transaction by trust layer, drawn from the code: every block names the module that
implements it in `accord/`. The witness crosses the permission boundary (1); only the independent checker grants
(2); the GCT, replay, messages and shadow state use granted payload only (3–5); one atomic Commit per frame makes
`z_B + Δz_G` visible or retires `z_B` (6). Every block reads the frozen C_q10 contract.*

A frame runs entirely in the programmable logic, through two IPs. The producer IP is the speculative layer: it
runs the integer trunk, proposes neighbour sets from q6 codes and certifies them with CA-ARCS. The checker IP is
the trusted gate: it recomputes everything a witness claims from the contract and the canonical evidence, keeps
the grants in its own Graph Commit Table, replays granted payload and commits once. The payload stays in the
payload buffer of the speculative layer until a grant names it. The PS only moves packets.

<img src="docs/figures/frame_sequence.svg" width="100%" alt="One frame through the two IPs and the payload buffer">

*Figure 2. One frame through the two IPs. The base packet goes to the checker IP through the Base FIFO; the
producer gets its own copy and the lattice on a separate channel. A frame that passes the exit test retires its
base logits at once. Otherwise the producer writes the payload rows into the payload buffer and sends the
evidence packet (score words) and one witness record per requested destination. The checker IP checks each record,
grants, reads the granted rows through the read port and replays them; after the last record it commits. Between any
two of these steps it looks at the deadline timer, and past the deadline a frame retires `z_B`. The 74 % exit rate is the
paper's (optimized build).*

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

## 4. The hardware

### Two IPs and what lies between them

In the paper the producer and the checker are "distinct HLS IPs generated from the same manifest", which keeps
grant authority and recomputation physically apart (Sec. 3). Here they are `accord_producer` and `accord_checker`
(`hls/src/accord_*_top.cpp`): two HLS projects with disjoint sources, free-running, stream to stream.
Between them lie the witness and evidence queues and the payload buffer of the paper's Fig. 1, a memory of the
speculative layer with a guarded read port. [docs/HARDWARE.md](docs/HARDWARE.md) describes the design and the
build.

<img src="docs/figures/hw_ips.svg" width="100%" alt="Block design of the relation-path overlay">

*Figure 12. The block design that `hw/pl/accord_overlay.tcl` builds, by trust layer. Nothing of the speculative
layer is on the base path, and a grant has no net. The payload buffer belongs to the speculative layer: the
producer IP writes it, and the checker IP reads it for granted rows only. The queues, the payload buffer, the
timer and the probe (dashed inner outline) are instances inside one cell, the RTL shell of Figure 22. Queue
depths in packets are the paper's (Fig. 1); depths in words are generated from the contract.*

<img src="docs/figures/record_layouts.svg" width="100%" alt="Stream packets and the payload buffer word by word">

*Figure 13. Every stream packet and the payload buffer word by word. A payload row carries its replay tags
(frame ID, epoch, owner, CRC) and lies in the slot of its frame. `accord/stream.py` and
`hls/include/accord_stream.h` produce the same words, and a test compares them on both design points.*

### The whole path as RTL

The same C++ goes through an open-source HLS tool, [Bambu](https://github.com/ferrandi/PandA-bambu) of Politecnico di Milano, and
the Verilog that comes out is part of this repository. With the shell and the control registers it forms one module,
`hw/rtl/accord_path.v`, and `make path` runs it with Verilator: under the unmodified PS driver, with random traffic, with
frames back to back, overrun by a burst, with faults, with a deadline in every phase of the service, and with a producer that
lies in 21 ways. Every visible word, flag and counter is the one of the integer reference.
[docs/OPEN_HLS.md](docs/OPEN_HLS.md) tells how it is built and what the runs showed.

<img src="docs/figures/complete_path.svg" width="100%" alt="The whole programmable logic as one RTL module">

*Figure 14. The programmable logic as one RTL module and what plays the PS around it. The boxes of the IPs carry the
median cycles of their stages in the recorded smoke run and the cells Yosys estimates.*

<img src="docs/figures/path_frame.svg" width="100%" alt="One frame on the generated RTL, cycle by cycle">

*Figure 15. One frame on this RTL. The trunk and the certification take most of the time; the checker follows the producer
record by record and is never far behind it. Below, one record at a scale at which its words show.*

<img src="docs/figures/path_budget.svg" width="100%" alt="Cycles per stage and per requested destination">

*Figure 16. (a) Where the cycles of a frame go: with the load the paper reports (3.5 requested destinations per frame, most of
them closed with 6 bits) a frame stays well below the paper's frame interval; the test contract asks for three times as
much. (b) What a requested destination costs.*

<img src="docs/figures/path_deadline.svg" width="100%" alt="A deadline in every phase of the service">

*Figure 17. The deadline of one frame moved over its whole service. The checker looks at the timer between any two pieces of
its work; the longest reaction is 918 cycles, less than half of the guard band by which the timer expires early.*

<img src="docs/figures/path_area.svg" width="100%" alt="Cells of the complete path">

*Figure 18. The complete path in cells of the ZU3EG, as Yosys maps the Verilog: an estimate without placement or timing. The
design of the paper, built with Vitis HLS, is smaller (Figure 33).*

<img src="docs/figures/open_flow.svg" width="100%" alt="From one C++ source to RTL">

*Figure 19. From one C++ source to RTL, with the vendor's tool or with an open one. The generated Verilog has the pins and the
registers of the Vitis IPs, so the block design and the driver take either; with it, a bitstream needs Vivado but not
Vitis HLS.*

### On a PYNQ-Z2, with open tools

The paper's board needs Vivado and the vendor's DMA. For the PYNQ-Z2 the repository has an overlay without either: the relation
path, a DMA and the bridge to the processor's ports are all Verilog that you can read, simulate and prove. `make zynq` runs it
from port to port under the PS driver, with a memory that is late and out of order. Yosys, nextpnr and Project X-Ray take it to
a bitstream, which is [in the repository](hw/pynq_z2/overlay):

```bash
# on the board, as root: 200 frames, every word against the reference
python3 hw/ps/bringup.py --pynq-z2 hw/pynq_z2/overlay --synthetic 200
```

[docs/PYNQ_Z2.md](docs/PYNQ_Z2.md) has the design, the address map, the runs, and how the file is built again.

<img src="docs/figures/zynq_overlay.svg" width="100%" alt="The overlay from the processor's ports to the relation path">

*Figure 20. The overlay for a Zynq-7000. Base packets are asked for first, and a channel asks only for what its queue can
take, so the base path stays free of the speculative layer up to the memory port.*

<img src="docs/figures/floorplan.svg" width="100%" alt="The overlay on the chip, by trust layer">

*Figure 21. The same overlay on the Zynq-7020, placed and routed with open tools. The placer knew nothing of the trust layers, and
still the producer, which nobody trusts, and the checker lie apart. The netlist repeats the RTL cycle for cycle under the PS driver,
and the bitstream, read back, is proved equal to the netlist at 45,056 points. It has not run on a board yet.*

### The shell, proved and simulated

Everything in the design that is neither the PS nor one of the two IPs is one RTL module, the *shell*
(`hw/rtl/accord_pl_shell.v`): the four stream queues, the payload buffer, the deadline timer and a probe the PS
can read. The block design instantiates it as it is, so what is simulated and proved is what is built. Its blocks are
proved for every input (SymbiYosys, Z3), the separation of its layers is read from its netlist (Yosys), and it is
co-simulated with models of the two IPs whose timing can be anything: slow, silent, random (Icarus Verilog, cocotb).
[docs/SIMULATION.md](docs/SIMULATION.md) describes these runs.

<img src="docs/figures/pl_shell.svg" width="100%" alt="The shell of the relation path">

*Figure 22. The shell: seven instances in four groups. Each block shows its size at the anchor parameters, its
cell estimate from Yosys (an estimate without placement or timing, not a Vivado result) and the proof of its
properties at these parameters. No logic joins the groups; the dashed lines are what the timer watches and the count of retired
frames.*

<img src="docs/figures/deadline_timer.svg" width="100%" alt="The deadline timer of the trusted layer">

*Figure 23. The deadline timer (`hw/rtl/accord_deadline_timer.v`): one age counter per frame in the system gives
the checker IP its `DeadlineOK` input, and the count of retired frames gives the producer IP its frame window. It
expires a guard band before `T_max` (Figure 17). Fourteen mutated timers are each caught by the testbench and by the
proof.*

<img src="docs/figures/layer_cones.svg" width="100%" alt="Which inputs of the shell reach which outputs">

*Figure 24. Which inputs of the shell can reach which outputs, read from its flattened netlist. An empty cell
means that no path exists: nothing the producer drives reaches the base path, the output path or the deadline
timer, the read port of the payload buffer cannot change the memory, and the probe sees handshakes only. A test
puts five leaks into the shell, one per boundary; each is found.*

<img src="docs/figures/cosim_bench.svg" width="100%" alt="The co-simulation bench">

*Figure 25. The co-simulation bench (`hw/sim`). The shell is RTL. The two IPs are timed models: their decisions
come from the integer reference, their words are handshakes and memory accesses at the pins. The PS is a model
at the pins, or `accord/driver.py` itself. The time between words is an assumption, so the cycle counts of
the next four figures say nothing about speed; what a run is compared with does not depend on them. Two runs put random
delays everywhere and get the same results, on two contracts with shells of different sizes.*

<img src="docs/figures/cosim_frames.svg" width="100%" alt="Frames through the shell, cycle by cycle">

*Figure 26. The first four frames of the recorded smoke run, cycle by cycle: what the producer and the checker do
(models), and what waits in the queues of the shell (RTL). The checker takes words as they arrive, so the
evidence and witness queues stay nearly empty. All 24 frames of the run equal the untimed reference in every
output word, counter, row read and word of the payload memory.*

<img src="docs/figures/cosim_backpressure.svg" width="100%" alt="Backpressure from the PS">

*Figure 27. The PS stops taking output packets. The output queue fills, the checker waits, the count of retired
frames stops, and the producer stops at its frame window of four frames. No queue exceeds what it holds, nothing
is lost, and the twelve frames equal the reference.*

<img src="docs/figures/cosim_deadline.svg" width="100%" alt="A frame retired at its deadline">

*Figure 28. A producer that is too slow for one frame. The frame retires its base logits when the RTL timer
expires; what the producer sends for it later is dropped by frame ID, and the next frames commit. With the
producer silent, every frame retires at its deadline and the base stream never waits.*

<img src="docs/figures/cosim_overload.svg" width="100%" alt="Overload">

*Figure 29. Frames arriving faster than the PL serves them, with models that take about the paper's 31.0k cycles
per frame. (a) A what-if: a producer that goes on computing for frames that have retired loses a second burst as
well. (b) As built: the producer IP skips frames that have left the gate before it came to them. (c) As built,
with the PS driver: it reads the frame interval from the probe and sizes its bursts, and every frame commits.*

<img src="docs/figures/word_lengths.svg" width="100%" alt="Word lengths of the relation path">

*Figure 30. Word lengths. Stored values carry the role formats of the paper; every accumulator between them has
the smallest signed width that holds its worst case, derived from the formats and the frozen tables
(`accord/widths.py`). The C simulation runs with every narrowed signal checked and with `ap_int` word lengths.
Values for the contract of the C simulation.*

### As in the paper

<img src="docs/figures/queues_tails.svg" width="100%" alt="Queues, latency tails and LUT ownership on the transaction path">

*Figure 31. The transaction path with the queue depth and maximum occupancy of every stage, the conditional
latency tails, the payload buffer with its guarded path to replay, and the post-route LUT ownership of the
optimized build, after the paper's Fig. 1 (values reported in the paper).*

<img src="docs/figures/toolflow.svg" width="100%" alt="Compile-time toolflow and the repository entry point of each step">

*Figure 32. The paper's compile-time toolflow (Fig. 3a) with the counts it reports, the file of this repository
behind each step, and what exercises the step without the vendor tools or a board.*

<img src="docs/figures/ownership.svg" width="100%" alt="Post-route ownership by trust layer">

*Figure 33. Post-route resource ownership by trust layer and the totals of the controls, as reported in the paper
(Table 4). The trusted gate holds 12.5 % of the optimized build's LUTs.*

<img src="docs/figures/latency_budget.svg" width="100%" alt="Latency budget">

*Figure 34. Latency at 200 MHz against the 80k-cycle deadline, and the conditional tail of each stage, as reported in
the paper (Fig. 3c, Table 4).*

What this repository builds has not run on a board yet. Vitis HLS and Vivado were not available here, so for the paper's board
nothing has been placed and routed ([docs/HARDWARE.md](docs/HARDWARE.md#what-was-run-and-what-was-not) says what was run for each piece).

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

*Figure 35. The two frozen rules of the contract that decide what is requested and how ties are ordered: the
request table over winner, rival, candidate group, packet class and service class, and the tie order by source key
and coordinate key (keys of the C-simulation contract).*

Vitis HLS, place and route for the Ultra96-V2, the proofs on generated RTL and the board campaigns are not reproduced;
their values are in `ledger/paper_reported.json`.

## 6. What the paper reports, recomputed where the code can

<img src="docs/figures/frame_funnel.svg" width="100%" alt="Where 10,000 frames go">

*Figure 36. Where 10,000 frames go: the per-frame transaction rates the paper reports (Fig. 3b) for the optimized
(thick bars) and reference (thin bars) builds. Counts are derived from the optimized rates.*

<img src="docs/figures/paired_controls.svg" width="100%" alt="Paired CIFAR-100 controls, after the paper's Fig. 4">

*Figure 37. Paired CIFAR-100 controls, redrawn after the paper's Fig. 4: points from the paper's Table 5, intervals
recomputed by `accord.stats` from the paired discordance counts.*

<img src="docs/figures/tost_power.svg" width="100%" alt="Proposition 2: TOST equivalence">

*Figure 38. Proposition 2, computed by `accord.stats.paired` for 10,000 paired images and a ±0.25 pp margin:
equivalence can be declared only while s < δ/z. The matched comparison (76 discordant pairs) is declared with
power 0.78 at a true difference of zero; the ungated one (250) cannot be.*

<img src="docs/figures/zero_event_bounds.svg" width="100%" alt="Zero-event upper bounds">

*Figure 39. One-sided zero-event Clopper–Pearson bounds at α = 0.0125 per endpoint (`accord.stats.bounds`) with the
paper's Table 6 endpoints, recomputed; they agree with the printed bounds within rounding.*

<img src="docs/figures/breadth.svg" width="100%" alt="Breadth over four tasks">

*Figure 40. Breadth over four tasks, redrawn after the paper's Fig. 5. (a) A_R against AEDP relative to the optimized
build for the reference build and four ViG designs; (b) ClusterViG's AEDP ratio split into its EDP99 and U_Σ
factors; (c) the 48 co-designed N–D builds; (d) q6 closure and (e) plane-service demand over the N and D sweeps.
All values are the paper's; the scatter points of (a) and (c) were read from its vector figure by
`scripts/read_paper_fig5.py`.*

## 7. Verification

<img src="docs/figures/verification_map.svg" width="100%" alt="What checks each claim">

*Figure 41. What checks each claim in this repository, and what needs the AMD tools or the board.*

| Check | Result | Command |
|---|---|---|
| Test suite | 605 tests pass (each part is skipped where its tool is missing: `ap_int.h`, PyTorch and Brevitas, tclsh, Icarus Verilog, cocotb, Yosys and Z3, Verilator, Bambu, nbclient) | `pytest` |
| C simulation of the kernels and the two IPs, two design points | 0 mismatches against the golden vectors; every attack refused; every top-level check passes | `make csim` |
| Word lengths | every narrowed signal inside its derived width; same results with `ap_int` storage and datapaths | `make csim-widths` |
| Mutation testing of the kernels and top levels | 60 of 60 mutants detected | `make mutation` |
| **The whole path as RTL**, both IPs as generated Verilog | 15 scenario runs on three contracts reproduce their record; every visible word, flag and counter equals the reference, also with a hostile producer | `make path` |
| **The overlay of the PYNQ-Z2 as RTL**, from the processor's ports through the DMA to the path | 4 scenario runs reproduce their record; every word as in the reference at any speed of the memory; no rule of AXI3 broken | `make zynq` |
| **Its netlist and its bitstream** | 24 frames on the synthesised netlist, equal to the reference in every word and to the RTL in every cycle; the bitstream read back, 45,056 points proved equal to the netlist, 0 differ | `make bitstream` |
| The generated Verilog belongs to the sources | regenerated and compared file by file | `make hls-open` |
| RTL lint, timer testbench | no warning; 32 checks pass; 14 of 14 mutated timers caught | `make rtl` |
| Co-simulation of the relation path on the RTL shell | 15 scenario runs reproduce their record; outputs, counters, rows and memory equal the untimed reference wherever time plays no part, also with random timing and on a second contract | `make cosim` |
| Proofs of the shell, the control blocks, the decoder, the DMA and the bridge; separation of the layers | all 17 instances proved by k-induction at the anchor parameters, 25 covers reached; 8 of 8 cone checks pass | `make formal` |
| Defects injected into the RTL | 58 of 58 caught: 47 by a proof, 5 by the cone check, 6 by the co-simulation | `make mutation` |
| Cell estimates | the shell 794 LUT, 665 FF, 3 RAMB36, 1 RAMB18; the whole path 28,314 LUT, 20,240 FF, 38 RAMB36, 71 DSP (Yosys, UltraScale+; not a Vivado result) | `make synth-estimate`, `make synth-path` |
| PS driver without hardware | on the virtual board, on the simulated shell and on the RTL of the whole path, with equal results and counters; a notebook | `make demo`, `make demo-rtl`, `make notebook` |
| Seeded campaigns of the C++ kernels | 8.2 million honest frames and 2.6 million injected faults in 23 classes: no identity, visibility, admission or liveness event | `make campaign` (smoke), `make campaign-full` |
| The paper's derived numbers | 183 of 183 agree within rounding | `make numbers` |
| GNNACC tests and C simulation for Q = 1, 2, 4, 8 | every test passes | `make gnnacc-test`, `make gnnacc-csim` |
| GNNACC mutation testing | 33 of 33 counted mutants detected (2 equivalent by design) | `python3 gnnacc/hls/mutation_test.py --ap-include …` |

[docs/VERIFICATION.md](docs/VERIFICATION.md) gives the details and the counts.

<img src="docs/figures/model_campaign.svg" width="100%" alt="Zero events in the model campaigns of the C++ kernels">

*Figure 42. The seeded C++ campaigns of `hls/tb/campaign.cpp`: event-free units per endpoint and the zero-event
bound each supports (model level, synthetic frames).*

<img src="docs/figures/attack_matrix.svg" width="100%" alt="Where an injected fault stops">

*Figure 43. Where each of 23 injected faults stops: the checker obligation that refuses it, or the gate stage
that retires the base logits. No fault reached the visible output.*

<img src="docs/figures/scheduler_ablation.svg" width="100%" alt="Two plane schedulers on four operand regimes">

*Figure 44. Gap-gain against level scheduling on four synthetic operand regimes: stopping depth, candidate planes
and query planes per requested destination.*

<img src="docs/figures/design_space.svg" width="100%" alt="Proposal width and pool size on synthetic operands">

*Figure 45. Proposal width and pool size in the integer reference model on synthetic operands.*

<img src="docs/figures/bounds_realized.svg" width="100%" alt="Two analytic bounds against what the model realizes">

*Figure 46. The certifiable depth of Lemma 3 and the omission bound of Eq. (12) against what the model realizes.*

## 8. GNNACC: a quantised graph-layer accelerator

GNNACC computes one quantised graph layer per call, `Y = sat32(Q(A) · (Q(X) · Q(W)ᵀ))`, with W and the adjacency
cached on chip between calls. It is built as a PYNQ overlay for the Ultra96-V2 and used by a CIFAR-100 GAT notebook
for the neighbour aggregation of its 32 attention heads. [gnnacc/README.md](gnnacc/README.md) is its entry point;
[gnnacc/docs/](gnnacc/docs/) documents the architecture, the interface, the notebook and the revision of the
uploaded files.

<img src="gnnacc/docs/figures/soc_overlay.svg" width="100%" alt="GNNACC overlay on the Ultra96-V2">

*Figure 47. The overlay that `gnnacc/ultra96_overlay/create_overlay.tcl` builds on the Ultra96-V2: processing
system and software (blue), the IP in the programmable logic (orange), DDR and AXI4 data traffic (purple),
interconnect (grey).*

<img src="gnnacc/docs/figures/ip_datapath.svg" width="100%" alt="Inside the GNNACC IP">

*Figure 48. Inside `gnnacc_0`: control, the two cache loaders, the on-chip stores (dashed: block RAM), the
projection and aggregation engines that run once per tile of 16 output columns, and the status writer.*

<img src="gnnacc/docs/figures/tiling_schedule.svg" width="100%" alt="Tiling and work per call">

*Figure 49. (a) One call in tiles of 16 output columns. (b) Loop iterations of one call of the notebook's workload
from the iteration model; a lower bound, not a measurement.*

<img src="gnnacc/docs/figures/register_map.svg" width="100%" alt="GNNACC register map">

*Figure 50. The AXI4-Lite register map: control words, the fifteen scalar arguments and the ten 64-bit pointers
with their element types and `m_axi` bundles, as the emulated IP lays them out (`gnnacc/pynq/gnnacc_emulated.py`);
the bundles are read from the kernel's INTERFACE pragmas.*

<img src="gnnacc/docs/figures/call_flow.svg" width="100%" alt="What one call does">

*Figure 51. What one call does, in order. Red: exits with an error code; every exit writes the status words.*

<img src="gnnacc/docs/figures/host_stack.svg" width="100%" alt="GNNACC host software">

*Figure 52. The host software from the notebook to the IP: the GAT helper, the overlay loader, the driver, and
either the PYNQ overlay on the board or the emulated IP around the bit-exact model.*

<img src="gnnacc/docs/figures/build_flow.svg" width="100%" alt="Overlay build with the timing gate">

*Figure 53. The Ultra96-V2 overlay build: HLS IP, block design and implementation, the timing gate that stops
before the bitstream when WNS or WHS is negative, and the handoff to the board.*

<img src="gnnacc/docs/figures/pl18_recorded_run.svg" width="100%" alt="The recorded PL-18 run">

*Figure 54. The epochs printed by the uploaded PL-18 notebook (`gnnacc/notebooks/runs/pl18_v3_recorded_log.csv`).
[gnnacc/docs/NOTEBOOK.md](gnnacc/docs/NOTEBOOK.md) reads the run.*

More GNNACC figures (click to open full size):

<table>
<tr>
<td width="33%" valign="top"><a href="gnnacc/docs/figures/memory_layout.svg"><img src="gnnacc/docs/figures/memory_layout.svg" width="100%" alt="Buffer layouts"></a><br><sub><b>Figure 55.</b> CSR arrays, dense buffers with strides, and the status words.</sub></td>
<td width="33%" valign="top"><a href="gnnacc/docs/figures/quantization.svg"><img src="gnnacc/docs/figures/quantization.svg" width="100%" alt="Quantisation"></a><br><sub><b>Figure 56.</b> The operand quantiser per Q, widths along one output value, and one GAT head mapped onto a call.</sub></td>
<td width="33%" valign="top"><a href="gnnacc/docs/figures/status_words.svg"><img src="gnnacc/docs/figures/status_words.svg" width="100%" alt="Status words"></a><br><sub><b>Figure 57.</b> The eight status words, the flag bits, Q and revision fields, and the status codes.</sub></td>
</tr>
<tr>
<td valign="top"><a href="gnnacc/docs/figures/ps_pl_sequence.svg"><img src="gnnacc/docs/figures/ps_pl_sequence.svg" width="100%" alt="PS and PL sequence"></a><br><sub><b>Figure 58.</b> One evaluation batch of the notebook between the PS and the PL.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/notebook_dataflow.svg"><img src="gnnacc/docs/figures/notebook_dataflow.svg" width="100%" alt="Notebook data flow"></a><br><sub><b>Figure 59.</b> The notebook's feature cache and one batch through the GAT model.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/bram_estimates.svg"><img src="gnnacc/docs/figures/bram_estimates.svg" width="100%" alt="On-chip memory per build"></a><br><sub><b>Figure 60.</b> BRAM18 per build from the array sizes (an estimate; csynth reports the real figure).</sub></td>
</tr>
<tr>
<td valign="top"><a href="gnnacc/docs/figures/iteration_model.svg"><img src="gnnacc/docs/figures/iteration_model.svg" width="100%" alt="Iteration model"></a><br><sub><b>Figure 61.</b> Loop iterations per GAT head and a lower bound per batch, uploaded against revised kernel.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/accumulator_bounds.svg"><img src="gnnacc/docs/figures/accumulator_bounds.svg" width="100%" alt="Accumulator bounds"></a><br><sub><b>Figure 62.</b> Worst-case accumulator ranges: the projection never wraps; sat32 is reachable from five edges at Q = 8.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/gat_error.svg"><img src="gnnacc/docs/figures/gat_error.svg" width="100%" alt="GAT rounding error"></a><br><sub><b>Figure 63.</b> GAT aggregation error per node, computed with the IP's arithmetic, within its bound.</sub></td>
</tr>
<tr>
<td valign="top"><a href="gnnacc/docs/figures/verification.svg"><img src="gnnacc/docs/figures/verification.svg" width="100%" alt="GNNACC verification"></a><br><sub><b>Figure 64.</b> Each GNNACC layer and what it is compared against.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/mutation_results.svg"><img src="gnnacc/docs/figures/mutation_results.svg" width="100%" alt="GNNACC mutation results"></a><br><sub><b>Figure 65.</b> All 35 kernel mutants and the testbench that caught each counted one.</sub></td>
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
| The two HLS IPs (producer, checker) and their kernels; C simulation, mutation tests; their RTL | `hls/`, `contract/gen_contract.py`, `scripts/make_golden.py`, `tests/test_hls_csim.py`; `hls/bambu/`, `hw/gen/`, `hw/path/` |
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

*Figure 66. The directories of the repository and what each holds; `gnnacc/` is a separate accelerator with its own
flow.*

## Commands

```bash
pip install -e ".[dev]"             # NumPy, SciPy, pytest
make test                            # integer reference, statistics, export, C simulation; each part skips what its tool is missing for
make csim csim-widths                # C simulation of the kernels and both IPs against the reference; word lengths
make path                            # the whole path as RTL, every scenario, against its record (Verilator; 4 minutes)
make zynq                            # the PYNQ-Z2 overlay as RTL, from the processor's ports to the path
make bitstream                       # the same as a bitstream, with its netlist simulated and the file read back and proved
make demo demo-rtl                   # the PS driver on the virtual board, and on the RTL
make page                            # the page where a lie in Python meets the checker, in your browser
pip install -e ".[hw]"               # cocotb, Yosys with SymbiYosys (YoWASP builds), Z3
make rtl cosim formal synth-estimate # the shell: lint, co-simulation, proofs and cone check, cell estimate
make hw-open                         # everything about the hardware that runs with open tools
make mutation                        # every mutant of the kernels, the top levels and the RTL
make numbers                         # recompute the paper's derived numbers from its inputs
pip install -e ".[notebook]" && jupyter notebook notebooks/relation_path.ipynb     # a PS session, step by step
pip install -e ".[plots]" && make figures docs-figures                              # every figure again
```

Icarus Verilog, Verilator and tclsh come from the system (`apt install iverilog verilator tcl g++ make`); the
development container in `.devcontainer/` has all of them.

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

`make -C hls csim-manifest MANIFEST=contract.json` runs the C simulation for one exported contract, and
`python3 hls/bambu/build.py --contract contract.json` turns it into Verilog. With Vitis HLS and Vivado on the path,
`hw/pl/build_overlay.sh contract.json build/overlay` goes from the manifest to the two IPs, the block design and a bitstream
that met timing; with `--open-hls` it needs Vivado alone.

`slurm/train.sbatch` runs one seed per array task and `slurm/export.sbatch` the export for one seed; both are
driven by environment variables and carry no cluster-specific settings. `accord.train.cli bitalloc` derives a
layer layout from a trained checkpoint. The hardware flow is in [docs/HARDWARE.md](docs/HARDWARE.md). For GNNACC, `make gnnacc-test` runs its tests and `make gnnacc-figures`
redraws its figures.

## Three kinds of numbers

The repository keeps them apart. `ledger/paper_reported.json` holds values transcribed from the paper;
simulated values are produced under `outputs/` by the code here; `ledger/measured.json` is for board and tool
measurements produced with this repository and is empty until one is recorded. The records of the RTL are
simulated values too: `ledger/rtl_path.json` and `ledger/zynq_overlay.json` (cycles of the generated RTL), `ledger/rtl_cosim.json`
(cycles that follow the assumed timing of the IP models), `ledger/rtl_formal.json` (proofs and cones) and `ledger/rtl_synth.json`
(Yosys estimates). `ledger/pynq_z2.json` holds what place and route with open tools gave. The calibration report written
by `accord.export.cli` is computed on the held-out calibration split and says so; it is not a test result. Every
figure caption above says which kind of number it shows.

## Figures

Every figure is drawn by a script in this repository, and a redraw reproduces the committed files byte for byte
(for the plots, with the same matplotlib version and fonts):

| Figures | Script | Command |
|---|---|---|
| ACCORD-IC block diagrams (`docs/figures/*.svg` drawn by hand in SVG) | `docs/figures/make_diagrams.py` | `make docs-figures` |
| The animated picture at the top, the preview image for links | `docs/figures/make_hero.py` | `make docs-figures` |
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

The code and documentation of this repository are released under the [MIT License](LICENSE). The two patches in `hw/pynq_z2` change
[nextpnr](https://github.com/openXC7/nextpnr) (ISC licence) and [fasm2netlist](https://github.com/jrrk2/fasm2netlist), which
`toolchain.sh` fetches from their own repositories. The paper itself is
published open access by ACM under the Creative Commons Attribution 4.0 International License.
