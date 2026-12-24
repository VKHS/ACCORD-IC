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
| [openXC7](https://github.com/openXC7) | free tools for the 7-series chips of AMD: nextpnr and Project X-Ray | a way from Verilog to a bitstream for a Zynq-7000 without Vivado, which others already use for [builds that repeat byte for byte](https://hub.mender.io/t/building-and-packaging-fpga-bitstreams-for-the-zynq-7000-without-vivado/8323) |
| [ACM artifact badging](https://www.acm.org/publications/policies/artifact-review-and-badging-current) | the review scheme of ACM venues | separate badges for artifacts that are available, evaluated, and whose results were reproduced |

Two groups can be told apart. The accelerator repositories (finn-examples, hls4ml, GNNBuilder, FlowGNN) are
strong where a user meets the hardware: a bitstream to download, a notebook that runs on the board, numbers
measured on it. The infrastructure repositories (verilog-axi, wb2axip, OpenTitan) are strong where a reader has to
trust RTL without running it on anything: every block has a testbench, many have proofs, and a machine reruns
them on every change.

## Where ACCORD-IC stood, and what was added

Before this step the repository had the second kind of strength at the level of C++ and Python: an integer
reference, C++ kernels compared with it bit for bit, attacks, mutation testing, word-length checks, seeded
campaigns, and the paper's numbers recomputed. Below the C++ there was one RTL block, the deadline timer, with a
testbench of its own. The design as a whole had no clock, and the PS driver could not be run without a board.

| Practice | From | Here now |
|---|---|---|
| a cocotb testbench around the RTL, run by a script and in CI | verilog-axi | `hw/sim`: the shell with timed models of both IPs and the PS; fifteen scenario runs, recorded and reproduced, two of them with random timing ([SIMULATION.md](SIMULATION.md)) |
| RTL from an open HLS tool | hls4ml (XLS backend, Bambu backend in development) | `hls/bambu`, `hw/gen`, `hw/path`: both IPs through Bambu, committed as Verilog, and the complete path simulated with Verilator under the PS driver, word for word equal to the reference ([OPEN_HLS.md](OPEN_HLS.md)) |
| properties beside the RTL, proved with SymbiYosys | wb2axip | `hw/formal`: every instance of the shell proved by k-induction at the parameters it is built with; covers show the properties are not vacuous |
| simulation and formal verification side by side, with a statement of what each covers | OpenTitan | [VERIFICATION.md](VERIFICATION.md): the claim, the check, the command; 58 injected RTL defects, each caught by a proof, the cone check or the co-simulation |
| what is built is what was verified | wb2axip, verilog-axi | the block design instantiates the shell that is simulated and proved, in place of vendor FIFOs and a vendor memory |
| a driver that runs without the hardware | finn-examples (drivers and notebooks) | `accord.virtual`: the PS driver on a virtual board; `notebooks/relation_path.ipynb`, which runs on it and, with one line changed, on the overlay; `hw/ps/bringup.py --virtual`; the same driver on the simulated board and on the RTL of the whole path (`--rtl`) |
| numbers a user can read on the board | finn-examples, FlowGNN | the probe: queue occupancies, frame latencies with a histogram, payload-port activity, over AXI4-Lite |
| a bitstream to download, rebuildable from source | finn-examples | `hw/pynq_z2/overlay`, built with Yosys, nextpnr and Project X-Ray and proved equal to its netlist; the workflow that builds it also runs in a fork ([PYNQ_Z2.md](PYNQ_Z2.md)) |
| a cost model before synthesis | GNNBuilder | `hw/synth`: Yosys cells per block of the shell and of the whole path, labelled as an estimate; cycles per frame and per requested destination from the RTL |
| continuous integration | hls4ml, verilog-axi, OpenTitan | `.github/workflows/ci.yml`: tests, C simulation, RTL simulation of the whole path, co-simulation, proofs |

The work also changed the design, in most places because a run or an estimate showed the need:

1. **The checker works in pieces.** On the generated RTL a burst that is too long let a frame leave after `T_max`: late
   frames queued behind one another. The checker IP now looks at the deadline timer between any two pieces of its work and
   replays each destination as soon as it is granted; the timer expires a guard band early that covers the longest piece
   and the frames waiting behind; and a frame that is late before its turn leaves 196 cycles after the one before it ([OPEN_HLS.md](OPEN_HLS.md)).
2. **Size of the helper blocks.** In the Yosys estimate the first version of the timer and the probe took 2,389
   of the shell's 2,450 LUTs. For scale: the paper reports 1.9k LUTs after routing for its checker, GCT and
   replay stage (a Vivado figure; the two are not the same measure). Age counters in the number and the width
   the deadline needs (8 of 18 bits instead of 16 of 32), and a histogram in a small memory, bring the shell to
   794 LUTs with unchanged behaviour.
3. **Frames that have retired are skipped.** Under overload the producer went on computing for frames that had
   left the gate, and so made the frames behind them late as well. The producer IP now drops their packets; the
   recorded overload serves its second burst, which it used to lose.
4. **The driver paces its bursts.** A long burst cannot be served within the deadline when the frame interval is
   a third of it. `AccordDriver.pace()` reads the interval from the probe and sizes the bursts; under the same
   load every frame commits.
5. **Occupancy and latency are observable.** The probe of the shell reports them; before, a board run could only
   return output packets and counters.
6. **The kernels are written for a schedule.** Loops without inner loops, lanes packed into words and sums that are
   written in every iteration bring a frame at the paper's load to 19,254 cycles, below the 31,000 the paper's base
   engine takes per frame.

## What the comparison says is missing

In order of what each item unlocks:

1. **A board run with a recorded result.** The overlay for the PYNQ-Z2 is placed and routed with open tools, its
   bitstream is in the repository, and a proof compares the file with the netlist ([PYNQ_Z2.md](PYNQ_Z2.md)). Missing is a board. `hw/ps/bringup.py` compares it with the model frame by frame and reports the
   probe; it has done so on the RTL. That takes an evening, and it is the step with the greatest effect.
2. **Place and route for the paper's board.** With `hw/pl/build_overlay.sh --open-hls` this needs Vivado alone. It gives the clock the
   design reaches on the ZU3EG and the utilisation by layer that the paper's Table 4 has. With Vitis HLS the same script
   builds the IPs with the paper's tool, and its latency reports can be put next to the cycles of
   [OPEN_HLS.md](OPEN_HLS.md). `ledger/measured.json` is the place for measured numbers.
3. **The paper's proofs on the generated RTL.** The paper states properties of the generated RTL (the Graph Commit Table
   is written only on the checker's token; replay is current; shadow state is isolated). `hw/formal` has the flow and
   the style, and `hw/gen` now has an RTL to bind them to.
4. **The base engine in the overlay.** The overlay built here is the relation path; the PS streams base logits and
   lattices. The FINN build of the Stable Base Engine (`accord/export/finn_build.py`) has not been run.
5. **The energy campaign** of the paper (`hw/measure/run_campaign.py`), which needs the full overlay.
6. **Artifact packaging.** A tagged release with an archived DOI, and a table from each claim of the paper to the command
   that checks it, are what an artifact evaluation asks for. The second is in [CONFORMANCE.md](CONFORMANCE.md) and
   [VERIFICATION.md](VERIFICATION.md); the first is a decision for the author.

Design work that the runs point to, independent of the tools, is listed as open tasks in
[CONTRIBUTING.md](../CONTRIBUTING.md): a producer that starts the trunk of the next frame while it certifies the last one,
stream words at one per cycle, frames numbered by their packets instead of by counting, a cheaper timer.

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
| something moves without special hardware | `make demo-rtl`: the whole accelerator as RTL on a laptop; a page in which a lie meets the checker |
| a reason to fork | a fork builds the bitstream of its own version on GitHub, with nothing to install ([PYNQ_Z2.md](PYNQ_Z2.md#building-it-again)) |
| small programs to start from | [`examples/`](../examples/) |
| parts that can be taken away | the RTL blocks of [`hw/rtl`](../hw/README.md), each one file with its proof |
| a way in for others | [CONTRIBUTING.md](../CONTRIBUTING.md) with open tasks of different sizes, a development container, issue forms |
| findable | description and topics of the repository, `CITATION.cff`, a preview image for links |

## Conclusion

The repository's strength is that every claim has a check a reader can rerun, and that this now holds from the statement
in the paper down to the RTL of the complete relation path, with open tools only. Its hardware can be watched at work
without a vendor licence and without a board, and its RTL blocks come with the kind of evidence the infrastructure
repositories have. It now also has what the accelerator repositories have, a bitstream to load, and something neither kind
usually has: a proof that the file is the design. What it lacks are numbers from a board. The best way to take it to its highest
level is therefore, in this order: a run of the overlay on a PYNQ-Z2, published with its report (item 1), one Vivado run of the
generated Verilog for the paper's board (item 2), the paper's proofs bound to the generated RTL (item 3), and then the full overlay
and the campaign (items 4 and 5). Each of these steps has its script, its reference and its place for the result here already.
