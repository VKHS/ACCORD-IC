<h1 align="center">ACCORD-IC</h1>

<p align="center"><b>Low-bit graph inference on an FPGA: a fast path proposes, a small checker decides.</b></p>

<p align="center">
<a href="https://github.com/VKHS/ACCORD-IC/actions/workflows/ci.yml"><img src="https://github.com/VKHS/ACCORD-IC/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
<a href="https://doi.org/10.1145/3840404.3848358"><img src="https://img.shields.io/badge/ASP--DAC_2027-10.1145%2F3840404.3848358-0b6b5d.svg" alt="Paper"></a>
<a href="docs/HARDWARE.md"><img src="https://img.shields.io/badge/platform-Ultra96--V2-8f4a00.svg" alt="Platform: Ultra96-V2"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-2a78d6.svg" alt="License: MIT"></a>
<img src="https://img.shields.io/badge/python-3.10%2B-1f5a96.svg" alt="Python 3.10+">
<a href="https://colab.research.google.com/github/VKHS/ACCORD-IC/blob/main/notebooks/accelerator.ipynb"><img src="https://colab.research.google.com/assets/colab-badge.svg" alt="Open in Colab"></a>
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
Universidad Politécnica de Madrid), for the paper's platform, the **Ultra96-V2**: training, the integer reference, the two HLS
IPs, the base engine and the overlay with its driver. All of the programmable logic is Verilog that runs on your laptop, image in
and logits out, cycle by cycle.

## Clock by clock

A handwritten 2 goes through the accelerator, and you watch the registers. The film is a recording of the Verilog: what it shows stood there, in the clock that it shows.
One pixel is marked yellow. Follow it from the image to the result.

<a href="docs/clock/README.md#1-one-digit-35174-clocks"><img src="docs/clock/journey.svg" width="100%" alt="A handwritten 2 goes through seven stages of the base engine, the producer, the queue and the checker to ten logits"></a>

*Film 1. One digit, 35,174 clocks, in half a minute. Seven stages work on the image at the same time, and their maps fill place by place. The 2 is ahead, but not by enough, so the
producer claims two neighbours for each of 16 tokens. The checker computes every claim again, and one Commit makes the answer clear.*

[Eleven more films](#inside-the-parts) look into the parts: a neuron, a queue, the search for two certain neighbours, a claim with a lie in it. And in
[a page for your browser](#take-the-clock-in-your-hand) the clock is yours.

## See it work

```bash
git clone https://github.com/VKHS/ACCORD-IC && cd ACCORD-IC && pip install -e .
python -m accord      # one transaction step by step, and a producer that lies; takes a second
make demo-rtl         # images through the whole accelerator as RTL; needs verilator and g++
```

```text
frame  outcome       cycles in the system    at 200 MHz  equal to the reference
    0  commit              36,073            180.4 us   yes
    1  commit              34,968            174.8 us   yes
    2  commit              36,962            184.8 us   yes
    3  commit              38,448            192.2 us   yes
    4  commit              34,592            173.0 us   yes
  ...
    8  exit                30,268            151.3 us   yes
    9  exit                30,268            151.3 us   yes
  ...
PASS images    12 digits, every word equal; exits after 30,268 cycles, relations add 1,555 to 8,249  [7 s]
```

Each row is a handwritten digit. The base engine, a convolutional network in 3 to 6 bits, reads it and is sure of its answer, or it
is not; then the relation path goes to work. What you see run is Verilog: the base engine, the queues, the payload buffer, the deadline timer
and both IPs, simulated cycle by cycle while the Python driver of the board talks to their pins. The IPs come out of the C++ in this
repository through an open HLS tool. Every word is compared with the integer reference.

| I want to | Start here |
|---|---|
| understand the idea | `python -m accord`, then [section 1](#1-the-relation-transaction) |
| see how the hardware works, clock by clock | [twelve films](#inside-the-parts) of its registers, or [the page](#take-the-clock-in-your-hand) where you have the clock in your hand |
| try to fool the checker | [in your browser](docs/demo/README.md), or [`examples/fool_the_checker.py`](examples/fool_the_checker.py): write an attack in five lines |
| watch one image in the hardware, cycle by cycle | [`examples/digit_on_rtl.py`](examples/digit_on_rtl.py), with `--waves digit.fst` signal by signal |
| put it on an Ultra96-V2 | [docs/HARDWARE.md](docs/HARDWARE.md#8-building-it): `make overlay` with Vivado, then one command on the board that compares every word |
| run a network of my own | [`models/digits`](models/digits): a network that has gone the whole way, and how to make the next one |
| take a proved RTL block for my own design | [hw/README.md](hw/README.md#blocks-to-take-away): stream queue, frame tap, deadline timer, small DMA, AXI4-Lite control block, probe |
| change something or add to it | [CONTRIBUTING.md](CONTRIBUTING.md), with open tasks of every size |

### Inside the parts

The same digit and the same yellow pixel, seen from close by. Each picture leads to its place in the [guided tour](docs/clock/README.md), which says what to watch for and
where the pixel is in which clock.

<table>
<tr>
<td width="33%" valign="top"><a href="docs/clock/README.md#2-four-lines-of-memory"><img src="docs/clock/window.svg#window" width="100%" alt="Pixels come into one of four line memories while a window slides along the other three"></a><br><sub><b>Film 2. Four lines of memory.</b> How a stream of pixels becomes windows.</sub></td>
<td width="33%" valign="top"><a href="docs/clock/README.md#3-two-wires-and-a-queue"><img src="docs/clock/queue.svg#queue" width="100%" alt="A queue between two stages fills and empties"></a><br><sub><b>Film 3. Two wires and a queue.</b> How stages of different speed work together.</sub></td>
<td width="33%" valign="top"><a href="docs/clock/README.md#4-one-neuron"><img src="docs/clock/neuron.svg#neuron" width="100%" alt="Words go through the registers of a neuron, one step in every clock"></a><br><sub><b>Film 4. One neuron.</b> A word moves on by one register in every clock.</sub></td>
</tr>
<tr>
<td width="33%" valign="top"><a href="docs/clock/README.md#5-ten-classes-128-votes"><img src="docs/clock/vote.svg#vote" width="100%" alt="128 channels add their share to the sums of ten classes"></a><br><sub><b>Film 5. Ten classes, 128 votes.</b> The classifier. Is its answer enough?</sub></td>
<td width="33%" valign="top"><a href="docs/clock/README.md#6-a-token-becomes-q-k-and-a-payload"><img src="docs/clock/trunk.svg#trunk" width="100%" alt="Sixteen entries of a token meet two rows of weights in every clock"></a><br><sub><b>Film 6. A token becomes q, k and a payload.</b> 32 products in every clock.</sub></td>
<td width="33%" valign="top"><a href="docs/clock/README.md#7-which-two-of-fifteen"><img src="docs/clock/bounds.svg#bounds" width="100%" alt="The bounds on 15 scores; after one more bit plane two of them are certain"></a><br><sub><b>Film 7. Which two of fifteen?</b> Certain with 6 of 10 bits, and one bit more where it is close.</sub></td>
</tr>
<tr>
<td width="33%" valign="top"><a href="docs/clock/README.md#8-a-claim-is-checked"><img src="docs/clock/claim.svg#claim" width="100%" alt="Eight words of a claim cross to the checker, which grants it and reads two payload rows"></a><br><sub><b>Film 8. A claim is checked.</b> Eight words cross from the fast side to the trusted side.</sub></td>
<td width="33%" valign="top"><a href="docs/clock/README.md#9-a-claim-with-a-lie-in-it"><img src="docs/clock/forged.svg#forged" width="100%" alt="An honest and a forged claim side by side; the forged one is refused"></a><br><sub><b>Film 9. A claim with a lie in it.</b> One neighbour exchanged. The digest fits, the bounds do not.</sub></td>
<td width="33%" valign="top"><a href="docs/clock/README.md#10-one-commit"><img src="docs/clock/commit.svg#commit" width="100%" alt="Messages gather in the shadow state until one Commit makes the correction visible"></a><br><sub><b>Film 10. One Commit.</b> Sixteen messages, five conditions, one moment.</sub></td>
</tr>
<tr>
<td width="33%" valign="top"><a href="docs/clock/README.md#11-six-digits-in-one-pipeline"><img src="docs/clock/stream.svg#stream" width="100%" alt="Six digits march through the accelerator, two or three of them at the same time"></a><br><sub><b>Film 11. Six digits in one pipeline.</b> A new one begins long before the last is done.</sub></td>
<td width="33%" valign="top"><a href="docs/clock/README.md#12-what-if-nobody-answers"><img src="docs/clock/deadline.svg#deadline" width="100%" alt="The age of a frame grows to the limit of the timer, and the base result leaves before the deadline"></a><br><sub><b>Film 12. What if nobody answers?</b> The producer never starts. The result is there in time.</sub></td>
<td valign="middle" align="center"><a href="docs/clock/README.md"><b>The guided tour: all twelve, with the code behind each →</b></a><br><sub>docs/clock</sub></td>
</tr>
</table>

### Take the clock in your hand

[`docs/clock/index.html`](docs/clock/index.html) is all twelve films in one page. Open it from your clone with a double click; it needs no server and no network. Stop the
clock, step it forwards and backwards with the arrow keys, read the registers of that clock with their names in the Verilog, and zoom into every word that crossed a stream in
the run, 63,732 of them.

<a href="docs/clock/README.md#take-the-clock-in-your-hand"><img src="docs/clock/page.png" width="100%" alt="The page: a list of the films, one of them stopped at clock 31,540, the clock as a wave to pull, and the sentences of the film"></a>

### What it achieves

| | The paper, measured on the Ultra96-V2 | This repository, simulated RTL |
|---|---|---|
| CIFAR-100, optimized build | **93.0 %** Top-1 at **0.158 ms** p99 latency; 86.6 % without the relations | the paper's networks are not in the repository |
| Against full 10-bit service | equal accuracy within ±0.25 pp, **51.0 %** lower energy–delay product; the energy was [measured externally, on the supply rails](#the-energy-is-measured-from-outside) | – |
| Neighbour sets certified from 6 of 10 bits | **87 %** | 78 % on the digits |
| Base logits ready | 30.8k cycles | **30,380** cycles with 100 classes |
| An image every | 31.0k cycles | **21,134** cycles |
| Result of an image that needs relations | p99 of all images 31.6k cycles | 32,378 to 33,019 cycles at the paper's load |
| Wrong neighbours made visible | 0 in the board campaigns | **0** among 114 million in the C++ model, 0 of 2.63 million injected faults |
| LUTs of the ZU3EG | 31.1k after routing | 47.8k (Yosys estimate) |

The right column has not been on a board. The overlay is complete and simulated from port to port, and the step that is missing is a Vivado
build ([what was run, and what was not](docs/HARDWARE.md#9-what-was-run-and-what-was-not)). [Three kinds of numbers](#three-kinds-of-numbers) keeps
reported, simulated and measured values apart, and every figure says which kind it shows.

The repository also holds **GNNACC**, a separate quantised graph-layer accelerator for the same board ([`gnnacc/`](gnnacc/)).

If this is useful to you, a star helps others find it.

## Contents

Above: [Clock by clock](#clock-by-clock) · [See it work](#see-it-work) · [Inside the parts](#inside-the-parts) · [Take the clock in your hand](#take-the-clock-in-your-hand) · [What it achieves](#what-it-achieves)

1. [The relation transaction](#1-the-relation-transaction)
2. [Certifying identity at low precision](#2-certifying-identity-at-low-precision)
3. [From a trained network to the contract](#3-from-a-trained-network-to-the-contract)
4. [The hardware on the Ultra96-V2](#4-the-hardware-on-the-ultra96-v2): [PS and PL](#ps-and-pl) · [one image, and a stream of them](#one-image-and-a-stream-of-them) ·
   [the base engine](#the-base-engine) · [two IPs](#two-ips-from-one-source) · [the shell](#the-shell) · [other sizes](#other-sizes) · [as in the paper](#as-in-the-paper)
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

A frame runs entirely in the programmable logic. The base engine turns the image into a lattice of 16 tokens and into base logits. The
producer IP is the speculative layer: it runs the integer trunk, proposes neighbour sets from q6 codes and certifies them with
CA-ARCS. The checker IP is the trusted gate: it recomputes everything a witness claims from the contract and the canonical evidence, keeps
the grants in its own Graph Commit Table, replays granted payload and commits once. The payload stays in the payload buffer of the
speculative layer until a grant names it. The PS only moves packets.

<img src="docs/figures/frame_sequence.svg" width="100%" alt="One frame through the base engine, the two IPs and the payload buffer">

*Figure 2. One frame through the programmable logic. While the base engine computes, its lattice goes to the producer token by token, and
the producer writes the payload rows into the payload buffer and sends the score words as evidence. The base logits go to the checker IP
through the Base FIFO. A frame that passes the exit test retires them at once. Otherwise the producer sends one witness record per requested
destination; the checker IP checks each record, grants, reads the granted rows through the read port and replays them; after the last record
it commits. Between any two of these steps it looks at the deadline timer, and past the deadline a frame retires `z_B`. The 74 % exit rate is
the paper's (optimized build).*

<img src="docs/figures/checker_obligations.svg" width="100%" alt="The checker's obligations in order">

*Figure 3. The checker's obligations in the order `accord/checker.py` evaluates them; the first that fails names
the verdict's reason code. The codes are the same in `accord/stream.py` and `hls/include/accord_types.h`, and
the figure script asserts that they agree. Only a witness that passes every check earns a grant.*

<img src="docs/clock/claim.svg" width="100%" alt="Eight words of a claim cross to the checker, which grants it and reads two payload rows">

*Film 8. A claim is checked. The producer sends eight words. The checker takes them, computes the 15 bounds again from its own copy of the scores, and has its
verdict 121 clocks after the last word. Only then does it read the two payload rows, and their tags have to fit.*

<img src="docs/clock/forged.svg" width="100%" alt="An honest and a forged claim side by side; the forged one is refused">

*Film 9. A claim with a lie in it, beside the honest one and in step with it. One neighbour has been exchanged, and the digest was made to fit. In the
bounds the lie shows: a token outside the claimed set could still score more than one inside. No row is opened.*

<img src="docs/figures/gate_commit.svg" width="100%" alt="The trusted gate and the Commit">

*Figure 4. The trusted gate (`accord/gate.py`): what the GCT accepts, what replay checks for every granted payload
row, how the messages and the correction stay in shadow state, and the single Commit, whose five conditions the
gate recomputes itself.*

<img src="docs/clock/commit.svg" width="100%" alt="Messages gather in the shadow state until one Commit makes the correction visible">

*Film 10. One Commit. Sixteen messages gather in sums that no port can read. The correction is computed, five conditions are looked at together, and in one moment the
corrected logits are visible, or those of the base engine.*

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

<img src="docs/clock/bounds.svg" width="100%" alt="The bounds on 15 scores; after one more bit plane two of them are certain">

*Film 7. Which two of fifteen? With 6 bits read, every score lies somewhere in its bar. Token 10 could still beat token 7, so one more bit plane is read where it helps most. Then the two best
are certain. The black lines are the true scores; the producer never needed them.*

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
contract. The base engine goes into integer tables for the hardware of this repository, and to QONNX for FINN.*

<img src="docs/figures/contract_flow.svg" width="100%" alt="One frozen contract shared by every part">

*Figure 11. One frozen C_q10 manifest feeds the integer reference, the C++ kernels (through a generated header) and
the PS side; the golden vectors, the header check and the functional-model test keep them equal.*

The paper's networks are trained on CIFAR for 360 epochs. So that the hardware has real images to work on without them, the repository carries
a small network of the same architecture that has gone the whole way on a CPU ([`models/digits`](models/digits)).

<img src="docs/figures/digits.svg" width="100%" alt="The demonstration network on handwritten digits">

*Figure 12. The demonstration network: handwritten digits among pieces of other digits. (a) Images the base engine is sure of leave with its
answer. (b) For the others the accelerator looks for relations. (c) How many bits a requested neighbour set needs, beside the paper's rates. On
this small set the relations change no decision; the gain the paper reports, 6.4 points on CIFAR-100, is not reproduced by it.*

## 4. The hardware on the Ultra96-V2

"Inference runs at 200 MHz in the PL, and the PS only does DMA and control" (Sec. 7 of the paper). The overlay here is built that way: one module of
Verilog in the PL, two AXI connections to the PS, and a Python driver whose main call is `classify(images)`.
[docs/HARDWARE.md](docs/HARDWARE.md) describes it from the driver to the Commit, with the address map and the build;
[docs/SIMULATION.md](docs/SIMULATION.md) the simulations and what they showed.

### PS and PL

<img src="docs/figures/ultra96_overlay.svg" width="100%" alt="The overlay of the Ultra96-V2">

*Figure 13. The overlay. The PL holds the accelerator, a small DMA and a register bridge, all as Verilog in `hw/rtl`; the block design has the PS, its
reset and this one module. Below: what the PS can address, and a simulated run from port to port.*

<img src="docs/figures/ps_call.svg" width="100%" alt="One call of the driver">

*Figure 14. One call of the driver, software and hardware. The PS writes the images, one register and two DMA transfers; from there on it has nothing to
do until the results are in its memory.*

### One image, and a stream of them

<img src="docs/figures/system_frame.svg" width="100%" alt="One image through the accelerator, cycle by cycle">

*Figure 15. One digit through the accelerator, cycle by cycle. The seven stages of the base engine work on the image at once; its lattice leaves token by
token from cycle 16,442 on, and the integer trunk works along. When the base logits are ready, what is left is relation work: claims go out, the
checker takes them up, reads the granted rows and commits.*

<img src="docs/figures/system_stream.svg" width="100%" alt="Images back to back">

*Figure 16. Images back to back. The next image enters while the last one is still being worked on, so a result leaves every 20,889 cycles although each
image takes more than 30,000. Relation work hides behind the engine: it changes when a result leaves, and not how often.*

<img src="docs/clock/stream.svg" width="100%" alt="Six digits march through the accelerator, two or three of them at the same time">

*Film 11. Six digits back to back in one pipeline. The engine takes a new image every 21,141 clocks, long before the last one is done. (The 20,889 above is the average of a run with 24
digits. Its first digit asks for relations and leaves late, its last does not.)*

<img src="docs/figures/cycles_and_paper.svg" width="100%" alt="Cycles of this RTL beside those the paper reports">

*Figure 17. Cycles of this RTL beside those the paper reports: base logits, results, frame interval. Simulated cycles on one side, measurements on the
board on the other. The run with 100 classes has the sizes and the load of the paper's CIFAR-100 design and random tables.*

### The base engine

The paper builds its Stable Base Engine with FINN: 0.84M dense-equivalent parameters at 1.44 stored bits, base logits after 30.8k cycles. Here it is an
engine in the same manner, written in Verilog and generated for a network by `accord/engine.py`: 839,432 parameters at 1.44 bits with 100
classes, base logits after 30,380 cycles.

<img src="docs/figures/base_engine.svg" width="100%" alt="The base engine: layout, folding, cycles, cells">

*Figure 18. The seven stages: layout, folding, cycles per image and cells (Yosys estimate). One weight is kept of every four neighbouring input channels,
with its position in two bits.*

<img src="docs/figures/engine_stage.svg" width="100%" alt="One stage of the base engine">

*Figure 19. One stage: four lines of the input map, a window, folded multiply–accumulate units, and one multiplication and one addition that hold batch
normalisation and scales. A fold begins only when its results have a place, so nothing in the datapath ever has to stop.*

Four films from the inside of this engine. In films 2 and 4 yellow marks the pixel you know from the first one.

<img src="docs/clock/window.svg" width="100%" alt="Pixels come into one of four line memories while a window slides along the other three">

*Film 2. Four lines of memory. Three hold the rows under the window, the fourth takes in the next one. Nothing is shifted, only the addresses move.*

<img src="docs/clock/queue.svg" width="100%" alt="A queue between two stages fills and empties">

*Film 3. Two wires and a queue. A word goes over in a clock in which valid and ready are both high. Here stage 1 has no free line, the queue fills to 30 words, and stage 0 begins
nothing it could not put down.*

<img src="docs/clock/neuron.svg" width="100%" alt="Words go through the registers of a neuron, one step in every clock">

*Film 4. One neuron; one picture is one clock. Eight activations go through the registers behind address, memory, pick, product, sum and accumulator, and the next eight are
right behind them.*

<img src="docs/clock/vote.svg" width="100%" alt="128 channels add their share to the sums of ten classes">

*Film 5. Ten classes, 128 votes. As soon as a channel is complete, its share goes to all ten sums. The distance between the best and the second decides whether the image
leaves now or asks for relations.*

<img src="docs/figures/frame_tap.svg" width="100%" alt="The tap between the base engine and the producer">

*Figure 20. "The SBE is never back-pressured", says the proof of the paper's Theorem 1. This is how: a tap that is always ready stands in front of the
producer and takes a frame whole or passes it over whole. That holds for every input (proved), and the ready line depends on nothing at all (read from the
netlist).*

### Two IPs from one source

In the paper the producer and the checker are "distinct HLS IPs generated from the same manifest", which keeps grant authority and recomputation
physically apart (Sec. 3). Here they are `accord_producer` and `accord_checker` (`hls/src/accord_*_top.cpp`): two HLS projects with disjoint sources,
free-running, stream to stream.

<img src="docs/figures/accelerator.svg" width="100%" alt="The accelerator by trust layer">

*Figure 21. The accelerator by trust layer, with the cycles of the simulated RTL and the cells Yosys estimates. Nothing of the speculative layer is on the
base path, and a grant has no wire. The payload buffer belongs to the speculative layer: the producer IP writes it, and the checker IP reads it for granted
rows only.*

<img src="docs/clock/trunk.svg" width="100%" alt="Sixteen entries of a token meet two rows of weights in every clock">

*Film 6. A token becomes q, k and a payload: 7,168 products, 32 of them in every clock. The payload goes into the buffer with its owner, its frame and a CRC, and waits for a
grant.*

<img src="docs/figures/record_layouts.svg" width="100%" alt="Stream packets and the payload buffer word by word">

*Figure 22. Every stream packet and the payload buffer word by word. A payload row carries its replay tags
(frame ID, epoch, owner, CRC) and lies in the slot of its frame. `accord/stream.py` and
`hls/include/accord_stream.h` produce the same words, and a test compares them on both design points.*

<img src="docs/figures/word_lengths.svg" width="100%" alt="Word lengths of the relation path">

*Figure 23. Word lengths. Stored values carry the role formats of the paper; every accumulator between them has
the smallest signed width that holds its worst case, derived from the formats and the frozen tables
(`accord/widths.py`). The C simulation runs with every narrowed signal checked and with `ap_int` word lengths.
Values for the contract of the C simulation.*

The C++ is written for Vitis HLS, the paper's tool, and it also goes through an open-source one, [Bambu](https://github.com/ferrandi/PandA-bambu) of
Politecnico di Milano. The Verilog that comes out of the open tool is part of this repository, which is what makes the accelerator run on any laptop
([docs/OPEN_HLS.md](docs/OPEN_HLS.md)).

<img src="docs/figures/open_flow.svg" width="100%" alt="From one C++ source to RTL">

*Figure 24. From one C++ source to RTL, with the vendor's tool or with an open one, and what the Verilog goes into.*

<img src="docs/figures/path_frame.svg" width="100%" alt="One frame of the relation path on its own, cycle by cycle">

*Figure 25. The relation path on its own, with a contract that asks for much and the PS in the place of the base engine. The checker follows the producer record
by record and is never far behind it. Below, one record at a scale at which its words show.*

<img src="docs/figures/path_budget.svg" width="100%" alt="What the relation path adds after the base logits, and what a requested destination costs">

*Figure 26. (a) What the relation path adds after the base logits: at the paper's load 2,506 cycles on average, 8 % of the engine's latency. (b) What a
requested destination costs: 133 cycles if six bits are enough, and more with every plane that has to be disclosed.*

### The shell

Everything between the base engine, the PS and the two IPs is one RTL module, the *shell* (`hw/rtl/accord_pl_shell.v`): the tap, the stream queues, the payload
buffer, the deadline timer and a probe the PS can read. Its blocks are proved for every input (SymbiYosys, Z3), and the separation of its layers is read
from its netlist (Yosys). What is simulated and proved is what is built.

<img src="docs/figures/pl_shell.svg" width="100%" alt="The shell of the relation path">

*Figure 27. The shell: its instances in four groups. Each block shows its size at the anchor parameters, its
cell estimate from Yosys and the proof of its properties at these parameters. No logic joins the groups; the dashed lines are what the timer
watches and the count of retired frames.*

<img src="docs/figures/deadline_timer.svg" width="100%" alt="The deadline timer of the trusted layer">

*Figure 28. The deadline timer (`hw/rtl/accord_deadline_timer.v`): one age counter per frame in the system gives
the checker IP its `DeadlineOK` input, and the count of retired frames gives the producer IP its frame window. It
expires a guard band before `T_max`. Fourteen mutated timers are each caught by the testbench and by the proof.*

<img src="docs/clock/deadline.svg" width="100%" alt="The age of a frame grows to the limit of the timer, and the base result leaves before the deadline">

*Film 12. What if nobody answers? The producer has never been started. At an age of 77,968 clocks the timer raises one wire, and 45 clocks later the last word of the base result has left, 1,987
before the deadline.*

<img src="docs/figures/path_deadline.svg" width="100%" alt="A deadline in every phase of the service">

*Figure 29. The deadline of one frame moved over its whole service, 437 times. The checker looks at the timer between any two pieces of
its work; the longest reaction is 557 cycles, a quarter of the guard band.*

<img src="docs/figures/layer_cones.svg" width="100%" alt="Which inputs of the shell reach which outputs">

*Figure 30. Which inputs of the shell can reach which outputs, read from its flattened netlist. An empty cell
means that no path exists: nothing the producer drives reaches the base path, the output path or the deadline
timer, the read port of the payload buffer cannot change the memory, and the probe sees handshakes only. A test
puts six leaks into the shell; each is found.*

<img src="docs/figures/path_area.svg" width="100%" alt="Cells of the accelerator by trust layer, beside the paper's">

*Figure 31. The accelerator in cells of the ZU3EG by trust layer, at the sizes of the paper's design, beside the paper's Table 4. The upper bars are Yosys'
mapping of this Verilog, without placement or timing; the lower ones the paper's after routing.*

### Other sizes

The paper goes to 96 tokens and lattice widths of 64 to 256: 48 builds, four tasks at twelve points. The IPs, their queues and the driver
follow the sizes in a contract, so each of these points takes one command more than the anchor:

```bash
python contract/gen_contract.py --point 96 128 --json build/n96.json   # 96 tokens of width 128
make -C hls csim-manifest MANIFEST=build/n96.json SCALE=0.05           # C simulation against the reference
python hw/path/points.py --only 96x128 --no-cells                      # Verilog, frames, cycles (needs Bambu)
```

<img src="docs/figures/points.svg" width="100%" alt="The relation path with 16 to 96 tokens and lattice widths of 64 to 256">

*Figure 32. The relation path at the two slices of the paper's breadth, each point under the load the paper reports for it. The trunk grows with N · D,
certification with the candidates of every set. With 74 % of the frames leaving through the base engine, up to 64 tokens fit well into the frame interval of the paper's anchor;
96 need a second unit in the trunk and come close.*

### As in the paper

<img src="docs/figures/queues_tails.svg" width="100%" alt="Queues, latency tails and LUT ownership on the transaction path">

*Figure 33. The transaction path with the queue depth and maximum occupancy of every stage, the conditional
latency tails, the payload buffer with its guarded path to replay, and the post-route LUT ownership of the
optimized build, after the paper's Fig. 1 (values reported in the paper).*

<img src="docs/figures/toolflow.svg" width="100%" alt="Compile-time toolflow and the repository entry point of each step">

*Figure 34. The paper's compile-time toolflow (Fig. 3a) with the counts it reports, the file of this repository
behind each step, and what exercises the step without the vendor tools or a board.*

<img src="docs/figures/ownership.svg" width="100%" alt="Post-route ownership by trust layer">

*Figure 35. Post-route resource ownership by trust layer and the totals of the controls, as reported in the paper
(Table 4). The trusted gate holds 12.5 % of the optimized build's LUTs.*

<img src="docs/figures/latency_budget.svg" width="100%" alt="Latency budget">

*Figure 36. Latency at 200 MHz against the 80k-cycle deadline, and the conditional tail of each stage, as reported in
the paper (Fig. 3c, Table 4).*

## 5. Compatibility with the paper

[docs/CONFORMANCE.md](docs/CONFORMANCE.md) goes through the paper statement by statement. The parts of the
implementation the paper pins down, and where they are:

| The paper states | In this repository |
|---|---|
| Ultra96-V2 (ZU3EG); inference in the PL at 200 MHz; "the PS only does DMA and control" (Sec. 7) | the overlay `hw/rtl/accord_ultra96.v` for that board and clock; `accord/driver.py`: two DMA transfers per call, counters |
| Stable Base Engine: q3–q6, 0.84M dense-equivalent parameters at 1.44 stored bits, base logits after 30.8k cycles (Table 4) | `accord/engine.py`, `hw/rtl/accord_sbe_*.v`: 839,432 at 1.44 bits, 30,380 cycles; a dataflow engine of its own in the manner of FINN, with QONNX export as the way to FINN itself |
| "The SBE is never back-pressured" (Theorem 1); Base FIFO, strict priority, never stalled by the sidecar (Fig. 1) | the tap in front of the producer is always ready (proved); the base path has no producer cell, and the checker IP never blocks on the producer |
| Producer and checker are distinct HLS IPs generated from the same manifest (Sec. 3, Fig. 3a) | `accord_producer`, `accord_checker`; one header from `contract/gen_contract.py` |
| The checker is the sole grant source; "token to GCT only" (Table 2) | the grant is minted and consumed inside the checker IP and has no port |
| Request rule `R_i = L(a, b★, γ_i, π_i, τ_i)`; tie order (score, source, coordinate) (Sec. 3) | a five-axis table with three class tables; two tie keys per token |
| Payload buffer in the speculative layer: "q8; guarded read port"; "payload read only after grant" (Fig. 1) | a block memory between the IPs: the producer IP writes it, the checker IP reads a row only for a granted entry; no stream carries payload |
| Replay of the "current payload; epoch, IDs, CRC" (Fig. 1) | four tags on every payload row (frame ID, epoch, owner, CRC), checked for every row read |
| Queue depths: Base FIFO 4, proposal and witness 32, output 4 (Fig. 1) | the queues of the shell |
| 12-bit frame IDs, 4-frame non-reuse; `T_max` = 80k cycles (Table 4) | header format, the checker IP's ID rule, four frame slots in the payload buffer, the deadline timer |
| Role formats q10, q8, q6, q5, q4, q24 (Fig. 1, Sec. 3) | typed storage; accumulator widths derived from them |
| Energy is "integrated over matched marked rails after idle subtraction"; the counters are validated against the rails (Sec. 7) | measured externally here as well: an instrument samples the supply rail and two marks from the design (`hw/rtl/accord_marker.v`), and `accord/measure` integrates its trace; [Figure 69](#the-energy-is-measured-from-outside) |
| 48 co-designed builds over `N` ∈ {16, 32, 64, 96} and `D` ∈ {64, 128, 256} (Fig. 5) | both IPs, the queues and the driver for each of the twelve points, from its contract; the six of the two slices as RTL under the load the paper reports there |
| Training: 360 epochs, six penalties, graph-aware quantization (Sec. 7) | `accord/train`, `accord/model`; the penalties' definitions are this repository's ([docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md)) |

<img src="docs/figures/request_rule.svg" width="100%" alt="The request rule and the tie order of the contract">

*Figure 37. The two frozen rules of the contract that decide what is requested and how ties are ordered: the
request table over winner, rival, candidate group, packet class and service class, and the tie order by source key
and coordinate key (keys of the C-simulation contract).*

Vitis HLS, place and route, the proofs on generated RTL, the CIFAR networks and the board campaigns are not reproduced;
their values are in `ledger/paper_reported.json`.

## 6. What the paper reports, recomputed where the code can

<img src="docs/figures/frame_funnel.svg" width="100%" alt="Where 10,000 frames go">

*Figure 38. Where 10,000 frames go: the per-frame transaction rates the paper reports (Fig. 3b) for the optimized
(thick bars) and reference (thin bars) builds. Counts are derived from the optimized rates.*

<img src="docs/figures/paired_controls.svg" width="100%" alt="Paired CIFAR-100 controls, after the paper's Fig. 4">

*Figure 39. Paired CIFAR-100 controls, redrawn after the paper's Fig. 4: points from the paper's Table 5, intervals
recomputed by `accord.stats` from the paired discordance counts.*

<img src="docs/figures/tost_power.svg" width="100%" alt="Proposition 2: TOST equivalence">

*Figure 40. Proposition 2, computed by `accord.stats.paired` for 10,000 paired images and a ±0.25 pp margin:
equivalence can be declared only while s < δ/z. The matched comparison (76 discordant pairs) is declared with
power 0.78 at a true difference of zero; the ungated one (250) cannot be.*

<img src="docs/figures/zero_event_bounds.svg" width="100%" alt="Zero-event upper bounds">

*Figure 41. One-sided zero-event Clopper–Pearson bounds at α = 0.0125 per endpoint (`accord.stats.bounds`) with the
paper's Table 6 endpoints, recomputed; they agree with the printed bounds within rounding.*

<img src="docs/figures/breadth.svg" width="100%" alt="Breadth over four tasks">

*Figure 42. Breadth over four tasks, redrawn after the paper's Fig. 5. (a) A_R against AEDP relative to the optimized
build for the reference build and four ViG designs; (b) ClusterViG's AEDP ratio split into its EDP99 and U_Σ
factors; (c) the 48 co-designed N–D builds; (d) q6 closure and (e) plane-service demand over the N and D sweeps.
All values are the paper's; the scatter points of (a) and (c) were read from its vector figure by
`scripts/read_paper_fig5.py`.*

## 7. Verification

<img src="docs/figures/verification_map.svg" width="100%" alt="What checks each claim">

*Figure 43. What checks each claim in this repository, and what needs the AMD tools or the board.*

| Check | Result | Command |
|---|---|---|
| Test suite | 705 tests pass (each part is skipped where its tool is missing: `ap_int.h`, PyTorch and Brevitas, tclsh, Icarus Verilog, Yosys and Z3, Verilator, Bambu, nbclient) | `pytest` |
| **The complete accelerator as RTL**, image in, logits out | digits alone, back to back, with pauses, and with a producer that is started late: every visible word, flag and counter equals the reference; the same with 100 classes at the paper's load | `make path` |
| **The Ultra96-V2 overlay as RTL**, from port to port of the PS | 5 scenario runs reproduce their record; every word as in the reference at any speed of the memory; no AXI rule broken | `make ultra96` |
| **The base engine** | lattice and logits equal the integer model, with 10 and with 100 classes | `make engine` |
| The relation path alone, both IPs as generated Verilog | 15 scenario runs on three contracts reproduce their record, also with a producer that lies in 21 ways and with a deadline in every phase | `make path` |
| Registers inside the accelerator, clock by clock | the recordings of the films reproduce; running sums, bounds, messages and corrections stand in registers of both IPs as the reference computes them | `make clock` |
| The generated Verilog belongs to the sources | regenerated and compared file by file; the rewritten state machines equal the tool's in every state | `make hls-open` |
| Proofs of the shell, the tap, the control blocks, the decoder, the DMA, the bridge and the marks for an instrument; separation of the layers | all 20 instances proved by k-induction at the parameters of the design, 32 covers reached; 10 of 10 cone checks pass | `make formal` |
| Defects injected into the RTL | 73 of 73 caught: 61 by a proof, 6 by the cone check, 6 by the comparison of the base engine | `make mutation` |
| C simulation of the kernels and the two IPs, two design points | 0 mismatches against the golden vectors; every attack refused; every top-level check passes | `make csim` |
| Word lengths | every narrowed signal inside its derived width; same results with `ap_int` storage and datapaths | `make csim-widths` |
| Mutation testing of the kernels and top levels | 95 of 95 mutants detected | `make mutation` |
| Seeded campaigns of the C++ kernels | 8.2 million honest frames and 2.6 million injected faults in 23 classes: no identity, visibility, admission or liveness event | `make campaign` (smoke), `make campaign-full` |
| RTL lint, timer testbench | no warning; 32 checks pass; 14 of 14 mutated timers caught | `make rtl` |
| Cell estimate | the overlay at the sizes of the paper's design: 47,757 LUT, 53,320 FF, 257 DSP, 107 RAMB36 (Yosys, UltraScale+; not a Vivado result) | `make synth-all` |
| PS driver without hardware | on the integer model, on the RTL of the accelerator and on the RTL of the overlay, with equal results and counters; a notebook | `make demo`, `make demo-rtl`, `make notebook` |
| The energy measurement, rehearsed without a board | from the marks of the simulated overlay and an invented power to the report, which gives back the energy that was put in | `make rehearsal` |
| The paper's derived numbers | 183 of 183 agree within rounding | `make numbers` |
| GNNACC tests and C simulation for Q = 1, 2, 4, 8 | every test passes | `make gnnacc-test`, `make gnnacc-csim` |
| GNNACC mutation testing | 33 of 33 counted mutants detected (2 equivalent by design) | `python3 gnnacc/hls/mutation_test.py --ap-include …` |

[docs/VERIFICATION.md](docs/VERIFICATION.md) gives the details and the counts.

<img src="docs/figures/model_campaign.svg" width="100%" alt="Zero events in the model campaigns of the C++ kernels">

*Figure 44. The seeded C++ campaigns of `hls/tb/campaign.cpp`: event-free units per endpoint and the zero-event
bound each supports (model level, synthetic frames).*

<img src="docs/figures/attack_matrix.svg" width="100%" alt="Where an injected fault stops">

*Figure 45. Where each of 23 injected faults stops: the checker obligation that refuses it, or the gate stage
that retires the base logits. No fault reached the visible output.*

<img src="docs/figures/scheduler_ablation.svg" width="100%" alt="Two plane schedulers on four operand regimes">

*Figure 46. Gap-gain against level scheduling on four synthetic operand regimes: stopping depth, candidate planes
and query planes per requested destination.*

<img src="docs/figures/design_space.svg" width="100%" alt="Proposal width and pool size on synthetic operands">

*Figure 47. Proposal width and pool size in the integer reference model on synthetic operands.*

<img src="docs/figures/bounds_realized.svg" width="100%" alt="Two analytic bounds against what the model realizes">

*Figure 48. The certifiable depth of Lemma 3 and the omission bound of Eq. (12) against what the model realizes.*

## 8. GNNACC: a quantised graph-layer accelerator

GNNACC computes one quantised graph layer per call, `Y = sat32(Q(A) · (Q(X) · Q(W)ᵀ))`, with W and the adjacency
cached on chip between calls. It is built as a PYNQ overlay for the Ultra96-V2 and used by a CIFAR-100 GAT notebook
for the neighbour aggregation of its 32 attention heads. [gnnacc/README.md](gnnacc/README.md) is its entry point;
[gnnacc/docs/](gnnacc/docs/) documents the architecture, the interface, the notebook and the revision of the
uploaded files.

<img src="gnnacc/docs/figures/soc_overlay.svg" width="100%" alt="GNNACC overlay on the Ultra96-V2">

*Figure 49. The overlay that `gnnacc/ultra96_overlay/create_overlay.tcl` builds on the Ultra96-V2: processing
system and software (blue), the IP in the programmable logic (orange), DDR and AXI4 data traffic (purple),
interconnect (grey).*

<img src="gnnacc/docs/figures/ip_datapath.svg" width="100%" alt="Inside the GNNACC IP">

*Figure 50. Inside `gnnacc_0`: control, the two cache loaders, the on-chip stores (dashed: block RAM), the
projection and aggregation engines that run once per tile of 16 output columns, and the status writer.*

<img src="gnnacc/docs/figures/tiling_schedule.svg" width="100%" alt="Tiling and work per call">

*Figure 51. (a) One call in tiles of 16 output columns. (b) Loop iterations of one call of the notebook's workload
from the iteration model; a lower bound, not a measurement.*

<img src="gnnacc/docs/film/tile.svg" width="100%" alt="One number of X meets sixteen weights in every step; a memory fills, a column per node; then a second engine walks along the edges of a graph">

*Film 13. One tile of GNNACC, step by step: the 16 tokens of the same 2, with the neighbours ACCORD-IC has granted them. In every step one number of X meets 16 weights; then the second
engine takes one edge per step. The numbers are those of the bit-exact model of the kernel. Unlike films 1 to 12 this is no recording of Verilog, and a step is a clock at best.*

<img src="gnnacc/docs/figures/register_map.svg" width="100%" alt="GNNACC register map">

*Figure 52. The AXI4-Lite register map: control words, the fifteen scalar arguments and the ten 64-bit pointers
with their element types and `m_axi` bundles, as the emulated IP lays them out (`gnnacc/pynq/gnnacc_emulated.py`);
the bundles are read from the kernel's INTERFACE pragmas.*

<img src="gnnacc/docs/figures/call_flow.svg" width="100%" alt="What one call does">

*Figure 53. What one call does, in order. Red: exits with an error code; every exit writes the status words.*

<img src="gnnacc/docs/figures/host_stack.svg" width="100%" alt="GNNACC host software">

*Figure 54. The host software from the notebook to the IP: the GAT helper, the overlay loader, the driver, and
either the PYNQ overlay on the board or the emulated IP around the bit-exact model.*

<img src="gnnacc/docs/figures/build_flow.svg" width="100%" alt="Overlay build with the timing gate">

*Figure 55. The Ultra96-V2 overlay build: HLS IP, block design and implementation, the timing gate that stops
before the bitstream when WNS or WHS is negative, and the handoff to the board.*

<img src="gnnacc/docs/figures/pl18_recorded_run.svg" width="100%" alt="The recorded PL-18 run">

*Figure 56. The epochs printed by the uploaded PL-18 notebook (`gnnacc/notebooks/runs/pl18_v3_recorded_log.csv`).
[gnnacc/docs/NOTEBOOK.md](gnnacc/docs/NOTEBOOK.md) reads the run.*

More GNNACC figures (click to open full size):

<table>
<tr>
<td width="33%" valign="top"><a href="gnnacc/docs/figures/memory_layout.svg"><img src="gnnacc/docs/figures/memory_layout.svg" width="100%" alt="Buffer layouts"></a><br><sub><b>Figure 57.</b> CSR arrays, dense buffers with strides, and the status words.</sub></td>
<td width="33%" valign="top"><a href="gnnacc/docs/figures/quantization.svg"><img src="gnnacc/docs/figures/quantization.svg" width="100%" alt="Quantisation"></a><br><sub><b>Figure 58.</b> The operand quantiser per Q, widths along one output value, and one GAT head mapped onto a call.</sub></td>
<td width="33%" valign="top"><a href="gnnacc/docs/figures/status_words.svg"><img src="gnnacc/docs/figures/status_words.svg" width="100%" alt="Status words"></a><br><sub><b>Figure 59.</b> The eight status words, the flag bits, Q and revision fields, and the status codes.</sub></td>
</tr>
<tr>
<td valign="top"><a href="gnnacc/docs/figures/ps_pl_sequence.svg"><img src="gnnacc/docs/figures/ps_pl_sequence.svg" width="100%" alt="PS and PL sequence"></a><br><sub><b>Figure 60.</b> One evaluation batch of the notebook between the PS and the PL.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/notebook_dataflow.svg"><img src="gnnacc/docs/figures/notebook_dataflow.svg" width="100%" alt="Notebook data flow"></a><br><sub><b>Figure 61.</b> The notebook's feature cache and one batch through the GAT model.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/bram_estimates.svg"><img src="gnnacc/docs/figures/bram_estimates.svg" width="100%" alt="On-chip memory per build"></a><br><sub><b>Figure 62.</b> BRAM18 per build from the array sizes (an estimate; csynth reports the real figure).</sub></td>
</tr>
<tr>
<td valign="top"><a href="gnnacc/docs/figures/iteration_model.svg"><img src="gnnacc/docs/figures/iteration_model.svg" width="100%" alt="Iteration model"></a><br><sub><b>Figure 63.</b> Loop iterations per GAT head and a lower bound per batch, uploaded against revised kernel.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/accumulator_bounds.svg"><img src="gnnacc/docs/figures/accumulator_bounds.svg" width="100%" alt="Accumulator bounds"></a><br><sub><b>Figure 64.</b> Worst-case accumulator ranges: the projection never wraps; sat32 is reachable from five edges at Q = 8.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/gat_error.svg"><img src="gnnacc/docs/figures/gat_error.svg" width="100%" alt="GAT rounding error"></a><br><sub><b>Figure 65.</b> GAT aggregation error per node, computed with the IP's arithmetic, within its bound.</sub></td>
</tr>
<tr>
<td valign="top"><a href="gnnacc/docs/figures/verification.svg"><img src="gnnacc/docs/figures/verification.svg" width="100%" alt="GNNACC verification"></a><br><sub><b>Figure 66.</b> Each GNNACC layer and what it is compared against.</sub></td>
<td valign="top"><a href="gnnacc/docs/figures/mutation_results.svg"><img src="gnnacc/docs/figures/mutation_results.svg" width="100%" alt="GNNACC mutation results"></a><br><sub><b>Figure 67.</b> All 35 kernel mutants and the testbench that caught each counted one.</sub></td>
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
| Exit test and request rule `L(a, b★, γ, π, τ)`; tie order (score, source, coordinate) | `accord/policy.py`, `accord/contract.py` |
| Training (Sec. 7): QAT, bit allocation, six penalties | `accord/model/`, `accord/train/` |
| Contract and engine tables from a trained model, calibration | `accord/export/`, `scripts/make_digits.py` |
| Stable Base Engine | `accord/sbe.py` (integers), `accord/engine.py` with `hw/rtl/accord_sbe_*.v` (hardware), `accord/export/to_qonnx.py`, `finn_build.py` (FINN) |
| The two HLS IPs (producer, checker) and their kernels; C simulation, mutation tests; their RTL | `hls/`, `contract/gen_contract.py`, `scripts/make_golden.py`, `tests/test_hls_csim.py`; `hls/bambu/`, `hw/gen/`, `models/digits/rtl/` |
| Stream formats and the layout of the payload buffer; word lengths; software model of the PL | `hls/include/accord_stream.h`, `accord/stream.py`, `accord/widths.py`, `accord/pl.py` |
| Payload buffer with its guarded read port, queues and their depths, deadline (`T_max`), "never back-pressured" | `hw/rtl/accord_pl_shell.v` with its blocks, `accord/shell.py`; `hw/formal/` |
| The overlay of the Ultra96-V2: block design, build, bring-up; PS side: DMA and control | `hw/ultra96/`, `hw/rtl/accord_ultra96.v`; `accord/driver.py`, `accord/ultra96.py`, `accord/regmap.py` |
| Seeded campaigns and model studies | `hls/tb/campaign.cpp`, `scripts/run_campaign.py`, `scripts/run_studies.py`, `ledger/model_*.json` |
| Statistics: exact McNemar, TOST, zero-event Clopper–Pearson, burst-stratified bootstrap | `accord/stats/` |
| Energy, measured externally on the supply rails: marks for the instrument, campaign on the board, reduction of the trace; latency tails, retirement, counters against rails | `hw/rtl/accord_marker.v`, `hw/measure/`, `accord/measure/` |
| Values printed in the paper, their arithmetic, figures | `ledger/`, `scripts/regenerate_numbers.py`, `scripts/make_figures.py` |

[docs/METHOD.md](docs/METHOD.md) walks through the protocol and the module boundaries;
[docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md) lists every place where the paper leaves a detail open and this
repository chose one.

## Repository map

<img src="docs/figures/repo_map.svg" width="100%" alt="Repository map">

*Figure 68. The directories of the repository and what each holds; `gnnacc/` is a separate accelerator with its own
flow.*

## Commands

```bash
pip install -e ".[dev]"             # NumPy, SciPy, pytest
make test                            # everything the installed tools allow
make demo demo-rtl                   # images through the PS driver: on the integer model, and on the RTL of the accelerator
make path                            # every scenario of the accelerator as RTL, against its record (Verilator; some minutes)
make ultra96                         # the overlay of the Ultra96-V2 as RTL, from the ports of the PS
make engine                          # the base engine alone, with 10 and with 100 classes
make points                          # the relation path with 16 to 96 tokens, from contract to cycles and cells (Bambu; an hour)
make csim csim-widths                # C simulation of the kernels and both IPs against the reference; word lengths
make page                            # the page where a lie in Python meets the checker, in your browser
make clock                           # record the films of docs/clock from the RTL again, and compare (Verilator; two minutes)
pip install -e ".[hw]"               # Yosys with SymbiYosys (YoWASP builds), Z3
make rtl formal synth-estimate       # the hand-written RTL: lint, proofs and cone check, cell estimate
make hw-open                         # everything about the hardware that runs with open tools
make overlay                         # the bitstream of the Ultra96-V2 for the digits (Vivado)
ACCORD_MARKER=1 make overlay         # the same with two marks for an instrument that measures its power from outside
make rehearsal                       # that measurement without a board: marks from the RTL, an invented power (Verilator; a minute)
make mutation                        # every mutant of the kernels, the top levels and the RTL
make numbers                         # recompute the paper's derived numbers from its inputs
pip install -e ".[notebook]" && jupyter notebook notebooks/accelerator.ipynb     # a PS session, step by step
pip install -e ".[plots]" && make figures docs-figures                              # every figure again
```

Icarus Verilog, Verilator and tclsh come from the system (`apt install iverilog verilator tcl g++ make`); the
development container in `.devcontainer/` has all of them.

Training and export need the `train` extra (PyTorch, Brevitas, QONNX, torchvision), and the paper's recipe a GPU. From a data set to
the files for the board:

```bash
pip install -e ".[train]"
RUN=runs/seed0
python -m accord.train.cli train --data data/ --download --out $RUN --seed 0                    # CIFAR-100, 360 epochs, batch 128
python -m accord.train.cli export --data data/ --ckpt $RUN/last.pt --out $RUN/export            # tables of the relation path, calibration split
python -m accord.export.cli --qparams $RUN/export/qparams.npz --calib $RUN/export/calib.npz --out $RUN/export/contract.json \
    --exit-share 0.74 --shares 0.17 0.05                                                        # exit threshold and request rule for the paper's load
python -m accord.export.sbe_tables --ckpt $RUN/last.pt --out $RUN/export/engine.npz             # tables of the base engine
python hls/bambu/build.py --contract $RUN/export/contract.json                                  # Verilog of both IPs (Bambu)
IPS=build/bambu/contract/verilog
python hw/ultra96/bringup.py --overlay --network $RUN/export --ips $IPS                         # the overlay as RTL, every word compared (Verilator)
hw/ultra96/build_overlay.sh $RUN/export/contract.json $RUN/export/engine.npz build/overlay $IPS # the bitstream (Vivado)
```

Every step but the last has been run in this order, with one epoch on generated images; the digits have gone the same way with 120.

`make -C hls csim-manifest MANIFEST=contract.json` runs the C simulation for one exported contract. `slurm/train.sbatch` runs one seed per array task
and `slurm/export.sbatch` the export for one seed; both are driven by environment variables and carry no cluster-specific settings.
`accord.train.cli bitalloc` derives a layer layout from a trained checkpoint. For GNNACC, `make gnnacc-test` runs its tests and
`make gnnacc-figures` redraws its figures.

## Three kinds of numbers

The repository keeps them apart. `ledger/paper_reported.json` holds values transcribed from the paper. `ledger/measured.json` is for board and
tool measurements produced with this repository and is empty until one is recorded. Everything else in `ledger/` is simulated or computed by
the code here and can be made again: `rtl_path.json`, `ultra96_overlay.json` and `base_engine.json` (cycles of the RTL), `rtl_formal.json` (proofs and
cones), `rtl_synth.json` (Yosys estimates), `model_campaign.json` and `model_studies.json` (the C++ kernels and the integer model on synthetic frames).
The calibration report written by `accord.export.cli` is computed on the held-out calibration split and says so; it is not a test result. Every
figure caption above says which kind of number it shows.

### The energy is measured from outside

The energy values of the paper are not the estimate of a tool, and they are not added up from counters in the design. They were measured externally, on the supply
rails: "integrated over matched marked rails after idle subtraction" (Sec. 7). The counters are only held against the rails (slope 0.998, MAPE 0.6 %, R² 0.999). The design in this
repository is prepared for the same measurement.

<img src="docs/figures/energy_measurement.svg" width="100%" alt="The bench with the instrument on the supply rail, the trace it records, and what becomes of it">

*Figure 69. The energy of a frame, measured from outside the chip. An instrument samples voltage and current of the supply rail and, in the same time base, two marks from the
programmable logic: `busy` is high while a frame is inside, `frame` changes with every result. They cut the trace into frames, and what the rail draws without work is subtracted. The marks
are those of the simulated overlay for a burst of six digits; the power is drawn, not measured.*

`ACCORD_MARKER=1 make overlay` puts the marks beside the accelerator, with no way back into it. [hw/measure](hw/measure/README.md) has the set-up, the commands, and what
the paper leaves open. `make rehearsal` goes the whole way without a board: its power is invented, so the energy is known, and the report has to find it again.

## Figures

Every figure is drawn by a script in this repository, and a redraw reproduces the committed files byte for byte
(for the plots, with the same matplotlib version and fonts):

| Figures | Script | Command |
|---|---|---|
| ACCORD-IC block diagrams (`docs/figures/*.svg` drawn by hand in SVG) | `docs/figures/make_diagrams.py` | `make docs-figures` |
| The animated picture at the top, the preview image for links | `docs/figures/make_hero.py` | `make docs-figures` |
| The twelve films and their page (`docs/clock/`) | `docs/clock/films.py`, from what `docs/clock/record.py` recorded in the RTL | `make docs-figures`, `make clock` |
| ACCORD-IC data figures (`docs/figures/*.svg`, plotted numbers in `docs/figures/data/`) | `scripts/make_figures.py --docs` | `make docs-figures` |
| The paper's figures as PNG with their CSV files (`outputs/figures/`) | `scripts/make_figures.py` | `make figures` |
| GNNACC figures (`gnnacc/docs/figures/`) | `gnnacc/docs/figures/make_figures.py` | `make gnnacc-figures` |
| The film of GNNACC (`gnnacc/docs/film/`) | `gnnacc/docs/film/make_film.py`, from the bit-exact model of its kernel | `make gnnacc-figures` |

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

The code and documentation of this repository are released under the [MIT License](LICENSE). The library modules in `accord_hls_lib.v` come from
Bambu (MIT License, Politecnico di Milano). The digits of `models/digits` are derived from *Optical Recognition of Handwritten Digits* by E. Alpaydin and
C. Kaynak, UCI Machine Learning Repository, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The paper itself is
published open access by ACM under the Creative Commons Attribution 4.0 International License.
