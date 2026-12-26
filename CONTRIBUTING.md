# Contributing

Questions, attacks on the checker, design points that break something, runs on a board, ports to other boards and corrections are all welcome.
Open an issue when something is unclear or wrong; a pull request can come without one.

## Setting up

Each level needs a little more than the one before it, and `make test` skips the parts whose tool is missing.

| Level | Install | Runs |
|---|---|---|
| The model | `pip install -e ".[dev]"` | the integer reference, the PS driver on the virtual board, most of the tests |
| The C++ kernels | `apt install g++ make` | C simulation against the reference, attacks, mutation testing |
| The RTL | `apt install verilator iverilog tcl`, `pip install -e ".[hw]"` | the accelerator and the overlay as RTL, proofs, cell estimates |
| Verilog from the C++ | [Bambu](https://release.bambuhls.eu/) | `python3 hls/bambu/build.py` |
| Training | `pip install -e ".[train]"` | networks of your own; a GPU for the paper's recipe |
| The board | Vivado 2022.2 or later, an Ultra96-V2 with PYNQ | `make overlay`, `hw/ultra96/bringup.py --board` |

The development container (`.devcontainer/`) has the first three. It opens in the browser with
[GitHub Codespaces](https://codespaces.new/VKHS/ACCORD-IC) and locally with VS Code.

Before a pull request:

```bash
make smoke          # some minutes: images on the virtual board, on the RTL of the accelerator, through the overlay
make test           # the test suite with every tool that is installed
make hw-open        # after a change to RTL, kernels or the driver
```

## Bringing something of your own

**An attack.** [`examples/fool_the_checker.py`](examples/fool_the_checker.py), and the [page](docs/demo/README.md) that does the
same in a browser, take a function that changes the claim of the fast path and say whether anything wrong was committed. Attacks that lie in other ways (packets, order,
timing, payload) go into `hostile` in `hw/path/run.py`, which plays them to the generated checker, and into `Attack` in
`hls/tb/campaign.cpp`, which runs them by the million.

**A network.** The front page lists the [commands](README.md#commands) from a data set to the overlay. Two files leave the training, a contract and the tables of the
base engine, and `hw/ultra96/bringup.py --overlay --network FOLDER --ips FOLDER` runs them on the simulated overlay.

**A design point.** [`examples/my_contract.py`](examples/my_contract.py) makes a contract with other sizes and word lengths and
simulates both IPs for it (`--csim`). Everything else is generated from the contract. The twelve points of the paper's breadth, up to 96 tokens, are one command
each: `python contract/gen_contract.py --point 96 128 --json n96.json`. A size that fails is worth an issue.

**A request rule.** The table that decides which tokens ask for neighbours is data in the contract (`lut` in
`accord/contract.py`), so a new rule needs no new hardware.

**A scheduler.** `accord/certify.py` decides which bit plane to read next. The checker does not care: any order gives the same
certified sets, and only the number of planes changes. `hls/include/accord_certify.h` has the same choice in hardware.

**Another selection problem.** The protocol (propose with few bits, prove, check, commit once) is not tied to graph layers. Top-k
attention, nearest neighbours or beam search have the same shape. `accord/certify.py` and `accord/checker.py` are the parts
to start from.

## Open tasks

Each says where to start and how to see that it is done.

### An evening

* **A Vivado build for the Ultra96-V2.** The one thing nobody has done yet. `make overlay` needs Vivado and nothing else, and writes the bitstream, a timing
  report and the utilisation by trust layer into `build/overlay`. Done when the two reports are in an issue, whatever they say: whether 200 MHz is met is the open
  question of this repository. [HARDWARE.md](docs/HARDWARE.md#8-building-it) has two ways on if it is not, a slower clock and a tighter schedule, and the worst paths of
  the report say where the sources would have to change.
* **A run on an Ultra96-V2**, with the files of that build: `hw/ultra96/bringup.py --board board --out bringup.json` compares every word of 297 images with the
  reference and prints what the probe counted. Done when the report is in an issue; `ledger/measured.json` is the place for its numbers.
* **The energy of a frame, measured from outside.** With that board, an oscilloscope or a power analyser on its 12 V input, and an overlay built with `ACCORD_MARKER=1 make overlay`.
  [hw/measure](hw/measure/README.md) has the pins, the commands and a rehearsal. Done when the report is in an issue together with the instrument, the rail and the sampling rate.
* **A new attack** on the checker, as above. Done when it is in `hostile` and the RTL and the reference agree on it.
* **A signal layout** for GTKWave or Surfer that groups the signals of `examples/digit_on_rtl.py --waves` by trust layer.
* **Another contract in the test matrix** with sizes nobody has tried: an odd number of tokens, a payload of one word, a deeper
  split of the bits. `test_a_design_point_of_ones_own_simulates` in `tests/test_hls_csim.py` shows how.
* **Installation notes** for a system that is not Ubuntu.
* **A film of your favourite corner.** [Twelve films](docs/clock/README.md) show registers of the accelerator clock by clock. The DMA and the memory of the overlay have none yet, nor has
  a producer that floods the checker. `docs/clock/record.py` writes registers down, `docs/clock/film.py` draws them. Done when `make clock` and `pytest tests/test_clock.py` pass with it.

### A weekend

* **The IPs from Vitis HLS in the overlay.** `hls/scripts/run_hls.tcl` builds the two IPs with the paper's tool. Each needs a wrapper with the ports of
  `hw/rtl/accord_producer_ip.v` and `accord_checker_ip.v`, and `hw/ultra96/collect.py` an option to take them. Done when the overlay simulates with the Verilog
  Vitis writes, or when its block design validates.
* **A faster last step.** With 100 classes two fifths of what the relation path adds come after the last claim. The correction reads eight channels of a class in a cycle
  (`HEAD_WORDS` in `hls/include/accord_graph.h`), three cycles per class, and the output packet takes two more, because the open tool cannot write a stream in a pipelined
  loop. Done when the stage `after the end record` of `contracts.load` in `ledger/rtl_path.json` falls and the C simulation still agrees.
* **A cheaper deadline timer.** `hw/rtl/accord_deadline_timer.v` has sixteen counters of 18 bits and takes 597 of the shell's
  1,195 LUTs. One free-running counter and a queue of entry times would do. Its properties (`ifdef FORMAL`) stay as they are;
  done when `make formal` passes and `make synth-estimate` shows fewer cells.
* **Fewer DSP blocks in the base engine.** It takes 180 with ten classes; the paper reports 57 for its base path. Where the products of a stage are built, and how many
  there are per cycle, is one line per stage in `accord/engine.py` (`FOLDING`). Done when `make engine` still passes and `make synth-all` shows a better balance.
* **A smaller checker.** The generated checker takes 11.1k LUTs, the paper's gate 3.9k. `make synth-all` shows where they are.

### A project

* **The paper's networks.** `accord.train.cli` has the recipe for CIFAR-10 and CIFAR-100: 360 epochs, five seeds. Done when a contract and an engine trained on CIFAR run
  on the simulated overlay and the test accuracy with and without relations is reported beside the paper's. The hardware needs no change for it.
* **A base engine for 64 tokens.** The relation path takes 16 to 96 tokens (`make points`), the base engine here gives 16: its last map is 4 × 4. With one stride less
  in `accord/model/spec.py` the map is 8 × 8, and the last stages need more multipliers to keep the frame interval (`FOLDING` in `accord/engine.py`). Done when a network
  with 64 tokens goes from images to visible logits in `hw/path/run.py`.
* **Another board.** `hw/rtl/accord_ultra96.v` has one AXI4 port for registers, one for memory and nothing vendor-specific inside, so a KV260 or a ZCU104 is a block design and a
  part away. `accord_system.v` alone has one AXI4-Stream input, one output and one AXI4-Lite port.
* **Proofs on the generated checker.** The paper proves that the Graph Commit Table is written only on a token of the checker.
  `hw/gen/accord_checker_hls.v` is the RTL to bind such properties to, `hw/formal/` the flow.

## What a change has to keep

* **The reference decides.** `accord/` is the integer reference. The C++ and the RTL equal it word for word, and a change that
  alters a result alters it there first.
* **Every number has a source.** Values from the paper, simulated values, estimates and measurements stay apart
  (`ledger/`). A document quotes a record, and `tests/test_documents.py` compares the two. A cycle count of a simulation is
  not called a measurement.
* **Generated files are generated.** `hw/gen/` and `models/digits/rtl/` come from `python3 hls/bambu/build.py --write`, figures from
  `make docs-figures`, the contract header from `contract/gen_contract.py`. Change the source and run the script.
* **A check has to be able to fail.** A new check comes with a defect it finds; `tests/test_formal.py`, `tests/test_sbe.py` and
  `tests/test_hls_csim.py` hold the lists of mutants.
* **Nothing of the speculative layer decides.** A new signal from the producer towards the gate, the base path or the
  timer fails the cone check (`hw/formal/run.py`), and should.

By contributing you agree that your contribution is released under the [MIT License](LICENSE) of the repository.
