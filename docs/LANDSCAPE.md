# Where this repository stands, and how to take it further

This document compares the repository with open projects of the same kind, says what was adopted from them, and
gives an order for what remains. It was written in December 2026; the statements about other projects are taken
from their own pages, linked below.

## Projects looked at

| Project | What it is | What it does that matters here |
|---|---|---|
| [finn-examples](https://github.com/Xilinx/finn-examples) | FINN-built quantised accelerators for PYNQ boards | pre-built bitfiles, PYNQ Python drivers and Jupyter notebooks, installable with pip, rebuildable from source; the Ultra96 is among its boards |
| [hls4ml](https://github.com/fastmachinelearning/hls4ml) | a compiler from trained models to HLS | packaged releases with a DOI, a documentation site, contribution rules, continuous integration, several HLS backends |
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

## Where ACCORD-IC stood, and what was added

Before this step the repository had the second kind of strength at the level of C++ and Python: an integer
reference, C++ kernels compared with it bit for bit, attacks, mutation testing, word-length checks, seeded
campaigns, and the paper's numbers recomputed. Below the C++ there was one RTL block, the deadline timer, with a
testbench of its own. The design as a whole had no clock, and the PS driver could not be run without a board.

| Practice | From | Here now |
|---|---|---|
| a cocotb testbench around the RTL, run by a script and in CI | verilog-axi | `hw/sim`: the shell with timed models of both IPs and the PS; fifteen scenario runs, recorded and reproduced, two of them with random timing ([SIMULATION.md](SIMULATION.md)) |
| properties beside the RTL, proved with SymbiYosys | wb2axip | `hw/formal`: every instance of the shell proved by k-induction at the parameters it is built with; covers show the properties are not vacuous |
| simulation and formal verification side by side, with a statement of what each covers | OpenTitan | [VERIFICATION.md](VERIFICATION.md): the claim, the check, the command; 39 injected RTL defects, each caught by a proof, the cone check or the co-simulation |
| what is built is what was verified | wb2axip, verilog-axi | the block design instantiates the shell that is simulated and proved, in place of vendor FIFOs and a vendor memory |
| a driver that runs without the hardware | finn-examples (drivers and notebooks) | `accord.virtual`: the PS driver on a virtual board; `notebooks/relation_path.ipynb`, which runs on it and, with one line changed, on the overlay; `hw/ps/bringup.py --virtual`; the same driver on the simulated board |
| numbers a user can read on the board | finn-examples, FlowGNN | the probe: queue occupancies, frame latencies with a histogram, payload-port activity, over AXI4-Lite |
| a cost model before synthesis | GNNBuilder | `hw/synth`: Yosys cells per block of the shell, labelled as an estimate |
| continuous integration | hls4ml, verilog-axi, OpenTitan | `.github/workflows/ci.yml`: tests, C simulation, RTL simulation, co-simulation, proofs |

The step also changed the design in five places, four of them because a run or an estimate showed the need:

1. **Guard band of the deadline.** A frame could pass its last look at the timer and retire after `T_max`. The
   timer now expires `T_GUARD` cycles early ([SIMULATION.md](SIMULATION.md)).
2. **Size of the helper blocks.** In the Yosys estimate the first version of the timer and the probe took 2,389
   of the shell's 2,450 LUTs. For scale: the paper reports 1.9k LUTs after routing for its checker, GCT and
   replay stage (a Vivado figure; the two are not the same measure). Age counters in the number and the width
   the deadline needs (8 of 18 bits instead of 16 of 32), and a histogram in a small memory, bring the shell to
   796 LUTs with unchanged behaviour: the co-simulation reproduces its record cycle for cycle.
3. **Frames that have retired are skipped.** Under overload the producer went on computing for frames that had
   left the gate, and so made the frames behind them late as well. The producer IP now drops their packets; the
   recorded overload serves its second burst, which it used to lose.
4. **The driver paces its bursts.** A long burst cannot be served within the deadline when the frame interval is
   a third of it. `AccordDriver.pace()` reads the interval from the probe and sizes the bursts; under the same
   load every frame commits.
5. **Occupancy and latency are observable.** The probe of the shell reports them; before, a board run could only
   return output packets and counters.

## What the comparison says is missing

In order of what each item unlocks:

1. **A synthesis run of the two IPs.** Everything below the C++ of the two IPs is still unbuilt. One run of
   `hw/pl/build_overlay.sh` with Vitis HLS and Vivado gives the latency reports that replace the assumed timing
   of the co-simulation, confirms or corrects the interface names the block design uses, sets `T_GUARD` from the
   reported latency of replay and Commit, and yields the utilisation by layer that the paper's Table 4 has.
   `ledger/measured.json` is the place for these numbers.
2. **RTL co-simulation of the generated IPs.** With the Verilog that Vitis HLS exports, the two timed models of
   `hw/sim` can be replaced by the real IPs one at a time. The scenarios, the reference comparison and the checks
   stay as they are. This is the step from "the protocol and the shell are right" to "the hardware is right" that
   needs no board.
3. **The paper's proofs on the generated RTL.** The paper states properties of the generated RTL (the Graph
   Commit Table is written only on the checker's token; replay is current; shadow state is isolated). `hw/formal`
   has the flow and the style; the properties belong in files bound to the generated modules.
4. **A board run with a recorded result.** `hw/ps/bringup.py` compares the board with the model frame by frame
   and now reports the probe, and the notebook is ready for the overlay. A release that adds the bitstream, the
   hardware handoff file and the register maps is what finn-examples offers for its designs, and what lets
   someone else rerun the measurement.
5. **The base engine in the overlay.** The overlay built here is the relation path; the PS streams base logits
   and lattices. The FINN build of the Stable Base Engine (`accord/export/finn_build.py`) has not been run.
6. **The energy campaign** of the paper (`hw/measure/run_campaign.py`), which needs the full overlay.
7. **Artifact packaging.** A tagged release with an archived DOI, and a table from each claim of the paper to
   the command that checks it, are what an artifact evaluation asks for. The repository has the second in
   [CONFORMANCE.md](CONFORMANCE.md) and [VERIFICATION.md](VERIFICATION.md); the first is a decision for its
   author.

Design work that the co-simulation points to, independent of the tools:

* **Frames numbered by the packets, not by counting.** The producer's frame window and its skip rule count
  packets, which rests on the PS never losing one. A timer that also gave out the frame ID of the last retired
  frame would let the producer resynchronise.
* **A pipelined producer.** The models serve one frame after the other. The queues and the payload buffer hold
  four frames, so a producer that starts the trunk of the next frame while it certifies the last one would fit
  without a change to the shell or the checker.
* **A cheaper timer.** The eight age counters cost 323 LUTs in the estimate. A timer that stores one entry time
  per frame instead of counting per frame would be smaller; its proof needs a different invariant.

## Conclusion

The repository's strength is that every claim has a check that a reader can rerun, and this step extends that
from the C++ down to the RTL between the IPs and up to the PS driver, with open tools only. The largest
remaining gap is the one no amount of modelling closes: the two IPs have not been through Vitis HLS and the
overlay has not been on a board. The best way to take the repository to its highest level is therefore, in this
order: one tool run that records the reports (item 1), co-simulation with the generated RTL (item 2), a board
run published with its bitstream and notebook (item 4), and then the proofs, the full overlay and the campaign
(items 3, 5 and 6). Each of these steps has its script, its reference and its place for the result here already.
