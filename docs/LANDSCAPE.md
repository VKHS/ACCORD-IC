# Where this repository stands, and how to take it further

This document compares the repository with open projects of the same kind, says what was adopted from them, and
gives an order for what remains. It was written in December 2026; the statements about other projects are taken
from their own pages and from the sources linked below.

## Projects looked at

| Project | What it is | What it does that matters here |
|---|---|---|
| [finn-examples](https://github.com/Xilinx/finn-examples) | FINN-built quantised accelerators for PYNQ boards | pre-built bitfiles, PYNQ Python drivers and Jupyter notebooks, installable with pip, rebuildable from source; the Ultra96 is among its boards |
| [hls4ml](https://github.com/fastmachinelearning/hls4ml) | a compiler from trained models to HLS | packaged releases with a DOI, a documentation site, contribution rules, continuous integration, several HLS backends, among them one that writes Verilog with an [open tool, Google XLS](https://fastmachinelearning.org/hls4ml/backend/xls.html); a [backend for Bambu](https://indico.cern.ch/event/1707614/contributions/7181962/attachments/3328549/5961779/Abuhassan_Shahd.pdf), the tool used here, is being developed |
| [GNNBuilder](https://github.com/sharc-lab/gnn-builder) | a generator of GNN accelerators with HLS | one flow from the model to testbench, synthesis, bitstream and execution on the device; a performance model with a stated error |
| [FlowGNN](https://github.com/sharc-lab/flowgnn) | a dataflow architecture for GNN inference | the implementation and the on-board measurements are public; each model is checked against PyTorch |
| [verilog-axi](https://github.com/alexforencich/verilog-axi) | AXI components in Verilog | full cocotb testbenches, run in continuous integration |
| [wb2axip](https://github.com/ZipCPU/wb2axip) | bus bridges and AXI components | most cores are formally verified; the properties are in the repository |
| [OpenTitan](https://github.com/lowRISC/opentitan) | an open silicon root of trust, with a written design verification methodology | simulation and formal property verification side by side; a testplan and a status per block; development stages with checklists |
| [ACM artifact badging](https://www.acm.org/publications/policies/artifact-review-and-badging-current) | the review scheme of ACM venues | separate badges for artifacts that are available, evaluated, and whose results were reproduced |

Two groups can be told apart. The accelerator repositories (finn-examples, hls4ml, GNNBuilder, FlowGNN) are
strong where a user meets the hardware: a bitstream to download, a notebook that runs on the board, numbers
measured on it. The infrastructure repositories (verilog-axi, wb2axip, OpenTitan) are strong where a reader has to
trust RTL without running it on anything: every block has a testbench, many have proofs, and a machine reruns
them on every change.

## What was adopted

| Practice | From | Here |
|---|---|---|
| the platform of the paper, from the driver to the pins | finn-examples | the overlay of the Ultra96-V2: base engine, relation path and DMA in the PL, a Python driver in the manner of PYNQ on the PS ([HARDWARE.md](HARDWARE.md)) |
| a driver that runs without the hardware | finn-examples (drivers and notebooks) | the same driver on the integer model, on the RTL of the accelerator, on the RTL of the overlay and on the board; `notebooks/accelerator.ipynb` runs on any of them |
| from a trained model to the hardware in one flow | hls4ml, GNNBuilder | training, contract, tables of the base engine, both IPs, simulation, overlay: `models/digits` is a network that has gone the whole way, `scripts/make_digits.py` the flow in one file |
| RTL from an open HLS tool | hls4ml (XLS backend, Bambu backend in development) | `hls/bambu`: both IPs through Bambu, committed as Verilog ([OPEN_HLS.md](OPEN_HLS.md)) |
| a testbench around the RTL, run by a script and in CI | verilog-axi | `hw/sbe`, `hw/path`, `hw/ultra96`: engine, accelerator and overlay under Verilator, word for word equal to the reference, every run recorded ([SIMULATION.md](SIMULATION.md)) |
| properties beside the RTL, proved with SymbiYosys | wb2axip | `hw/formal`: every hand-written block around the engine and the IPs proved by k-induction at the parameters it is built with; covers show that the properties are not vacuous |
| simulation and formal verification side by side, with a statement of what each covers | OpenTitan | [VERIFICATION.md](VERIFICATION.md): the claim, the check, the command; 73 injected RTL defects, each caught |
| what is built is what was verified | wb2axip, verilog-axi | the block design holds the PS and one module, the one that is simulated from port to port; no vendor FIFO, DMA or memory in between |
| numbers a user can read on the board | finn-examples, FlowGNN | the probe: queue occupancies, frame latencies with a histogram, payload-port activity, over AXI4-Lite |
| a cost model before synthesis | GNNBuilder | `hw/synth`: Yosys cells per block and levels of logic between registers, labelled as an estimate; cycles per frame and per requested destination from the RTL |
| continuous integration | hls4ml, verilog-axi, OpenTitan | `.github/workflows/ci.yml`: tests, C simulation, the accelerator and the overlay as RTL, proofs |

Running the hardware also changed it, in most places because a run or an estimate showed the need:

1. **The base engine never waits.** The producer used to take the lattice at its own pace. A tap now stands in between that takes a frame whole or
   passes it over whole, and the property is proved ([HARDWARE.md](HARDWARE.md#3-the-tap-the-base-engine-is-never-held-back)).
2. **The trunk works while the engine does.** The lattice goes to the producer token by token as the last convolution finishes it, and the logits come
   last. The trunk ends 239 cycles after the base logits, and with 100 classes at the paper's load an image that does not exit leaves 1,998 to 2,639
   cycles after them.
3. **A start is not lost.** The control block of the IPs gave a start in the cycle in which an IP says *done*, which one of the generated IPs does not
   accept. The run that starts the producer late found it; a start is now owed until the IP is idle.
4. **The checker works in pieces.** In a burst that is too long, frames queued behind one another and one left after `T_max`. The checker IP now looks
   at the deadline timer between any two pieces of its work, and the timer expires a guard band early; the longest reaction observed is 557 cycles.
5. **Frames that have retired are skipped.** Under overload the producer went on computing for frames that had left the gate, and so made the frames
   behind them late as well.
6. **The training serves what the hardware serves.** Relations were trained with every destination served and used with a fifth of them; the penalty for
   certifiability rewarded a graph that was the same for every image. Both showed when the first network was exported and run
   ([ASSUMPTIONS.md](ASSUMPTIONS.md#training-paper-sec-7)).
7. **Size of the helper blocks.** In the first Yosys estimate the timer and the probe took nearly all LUTs of the shell. Age counters in the number and the
   width the deadline needs, and a histogram in a small memory, bring the shell with its tap to 1,195 LUTs.
8. **Short paths.** A count of the levels of logic between registers showed where 200 MHz would be hard to meet. Since then the state machines of the
   generated IPs have a register bit per state, their schedule leaves 27 % of the period free, and registers stand around the timer
   ([HARDWARE.md](HARDWARE.md#7-cells-and-paths)).

## What the comparison says is missing

In order of what each item unlocks:

1. **A bitstream for the Ultra96-V2.** `make overlay` needs Vivado and nothing else. It gives the clock the design reaches on the ZU3EG and the
   utilisation by layer that Table 4 of the paper has, and it is what a visitor with a board would download. By the Yosys estimate the design fits
   (68 % of the LUTs, 71 % of the DSP blocks at the paper's sizes); whether it meets 200 MHz is open.
2. **A board run with a recorded result.** `hw/ultra96/bringup.py` compares the board with the reference image by image and reports the probe; it has done
   so on the RTL. `ledger/measured.json` is the place for measured numbers.
3. **The paper's networks.** The training code has the recipe for CIFAR-10 and CIFAR-100; it takes a GPU. A contract and an engine made from them would
   replace the demonstration network everywhere, without another change.
4. **Vitis HLS.** `hls/scripts/run_hls.tcl` builds the two IPs with the paper's tool. Two small wrappers would put them into the same overlay, next to the
   ones from the open tool.
5. **The paper's proofs on the generated RTL.** The paper states properties of the generated RTL (the Graph Commit Table is written only on the checker's
   token; replay is current; shadow state is isolated). `hw/formal` has the flow and the style, and there is an RTL to bind them to.
6. **The energy campaign** of the paper, which needs items 1 and 2 and an instrument on the supply rail. The energy is measured from outside, not estimated: the overlay can give the
   instrument its marks, and the way from its trace to the report has been rehearsed ([hw/measure](../hw/measure/README.md)).
7. **Artifact packaging.** A tagged release with an archived DOI, and a table from each claim of the paper to the command that checks it, are what an
   artifact evaluation asks for. The second is in [CONFORMANCE.md](CONFORMANCE.md) and [VERIFICATION.md](VERIFICATION.md); the first is a decision for the
   author.

Design work that the runs point to is listed as open tasks in [CONTRIBUTING.md](../CONTRIBUTING.md).

## What makes such a repository used

Being right is not enough to be found, tried and built upon. Studies of public repositories name features that go with
stars and forks: README files with usage information, installation instructions, code snippets and links to images tend to
have more stars ([Liu, Noei and Lyons 2022](https://doi.org/10.1016/j.infsof.2022.106924));
for academic AI repositories, links to other repositories, images in the README and a license separate popular ones from
the rest best ([Fan et al.](https://arxiv.org/abs/2010.02472)); repositories with folders such as `docs`, `tests` and
`examples` tend to attract more forks (prior work summarised in [this paper](https://arxiv.org/abs/2611.20227)). These are
correlations, not recipes. Two hardware projects show what they look like in practice: [tiny-gpu](https://github.com/adam-maj/tiny-gpu) has
12.5k stars for a small design that promises one thing in one sentence, to learn how GPUs work from the ground up, and
runs in a simulator; [verilog-axi](https://github.com/alexforencich/verilog-axi) has 2.1k stars and 532 forks for blocks
that others can take out and use, with testbenches (both counts as of June 2026).

What follows from this for the present repository:

| Practice | Here |
|---|---|
| one sentence, one picture, one command | the first screen of the README; `python -m accord` runs in seconds with nothing but NumPy |
| something moves without special hardware | `make demo-rtl`: images through the whole accelerator as RTL on a laptop; a page in which a lie meets the checker |
| a reason to fork | a network of your own on the same hardware: one script from a trained model to the overlay ([`scripts/make_digits.py`](../scripts/make_digits.py)); a fork runs every check on GitHub, with nothing to install |
| small programs to start from | [`examples/`](../examples/) |
| parts that can be taken away | the RTL blocks of [`hw/rtl`](../hw/README.md), each one file with its proof |
| a way in for others | [CONTRIBUTING.md](../CONTRIBUTING.md) with open tasks of different sizes, a development container, issue forms |
| findable | description and topics of the repository, `CITATION.cff`, a preview image for links |

## Conclusion

The repository's strength is that every claim has a check a reader can rerun, and that this holds from the statement in the paper down to the RTL of the
complete overlay for the paper's board, with open tools only. Its hardware can be watched at work without a vendor licence and without a board, and its RTL
blocks come with the kind of evidence the infrastructure repositories have. What it lacks is what the accelerator repositories have: a bitstream, and
numbers from a board. The best way to take it to its highest level is therefore, in this order: one Vivado run of the overlay (item 1), an evening with an
Ultra96-V2 and the bring-up script, published with its report (item 2), the paper's networks (item 3), and then the proofs and the energy campaign. Each of
these steps has its script, its reference and its place for the result here already.
