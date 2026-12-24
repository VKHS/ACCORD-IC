# Contributing

Questions, attacks on the checker, design points that break something, ports to other boards and corrections are all welcome.
Open an issue when something is unclear or wrong; a pull request can come without one.

## Setting up

Each level needs a little more than the one before it, and `make test` skips the parts whose tool is missing.

| Level | Install | Runs |
|---|---|---|
| The model | `pip install -e ".[dev]"` | the integer reference, the PS driver on a virtual board, most of the tests |
| The C++ kernels | `apt install g++ make` | C simulation against the reference, attacks, mutation testing |
| The RTL | `apt install verilator iverilog tcl`, `pip install -e ".[hw]"` | the whole path as RTL, co-simulation, proofs, cell estimates |
| Verilog from the C++ | [Bambu](https://release.bambuhls.eu/) | `python3 hls/bambu/build.py` |

The development container (`.devcontainer/`) has the first three. It opens in the browser with
[GitHub Codespaces](https://codespaces.new/VKHS/ACCORD-IC) and locally with VS Code.

Before a pull request:

```bash
make smoke          # two minutes: the PS driver on the virtual board, on the RTL of the whole path, on the co-simulated shell
make test           # the test suite with every tool that is installed
make hw-open        # after a change to RTL, kernels or the driver
```

## Bringing something of your own

**An attack.** [`examples/fool_the_checker.py`](examples/fool_the_checker.py), and the [page](docs/demo/README.md) that does the
same in a browser, take a function that changes the claim of the fast path and say whether anything wrong was committed. Attacks that lie in other ways (packets, order, timing, payload)
go into `hostile` in `hw/path/run.py`, which plays them to the generated checker, and into `Attack` in
`hls/tb/campaign.cpp`, which runs them by the million.

**A design point.** [`examples/my_contract.py`](examples/my_contract.py) makes a contract with other sizes and word lengths and
simulates both IPs for it (`--csim`). Everything else is generated from the contract. A size that fails is worth an issue.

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

* **A run on a PYNQ-Z2.** The one thing nobody has done yet. The bitstream is in [`hw/pynq_z2/overlay`](hw/pynq_z2/overlay); on the
  board, `python3 hw/ps/bringup.py --pynq-z2 hw/pynq_z2/overlay --synthetic 200` loads it, compares 200 frames with the reference and
  prints what the probe counted. Done when the report is in an issue, whatever it says.
* **A new attack** on the checker, as above. Done when it is in `hostile` and the RTL and the reference agree on it.
* **A signal layout** for GTKWave or Surfer that groups the signals of `examples/frame_on_rtl.py --waves` by trust layer.
* **Another contract in the test matrix** with sizes nobody has tried: an odd number of tokens, a payload of one word, a deeper
  split of the bits. `test_a_design_point_of_ones_own_simulates` in `tests/test_hls_csim.py` shows how.
* **Installation notes** for a system that is not Ubuntu.

### A weekend

* **Stream words at one per cycle.** The generated IPs take and give a word every second cycle, so a frame packet of 523 words
  costs 1,046. The word loops are in `hls/include/accord_stream.h` and `hls/src/`. Done when the stage `frame packet` in
  `ledger/rtl_path.json` is near 523.
* **A cheaper deadline timer.** `hw/rtl/accord_deadline_timer.v` has eight counters of 18 bits and takes 321 of the shell's
  794 LUTs. One free-running counter and a queue of entry times would do. Its properties (`ifdef FORMAL`) stay as they are;
  done when `make formal` passes and `make synth-estimate` shows fewer cells.
* **Resynchronisation.** Both IPs number the frames by counting packets, so a packet that is lost shifts all that follow
  (`docs/HARDWARE.md`). Numbers taken from the packets themselves would mend that.
* **A smaller checker.** The generated checker takes 14.9k LUTs, the one the paper reports 3.9k with the messages and the
  Commit. `make synth-path` shows where they are.

### A project

* **A producer that works on two frames.** The trunk of the next frame could run while the current one is certified. The
  trunk alone takes 14,578 cycles, so the interval at the paper's load could fall from 19,254 towards that.
* **A faster clock on the PYNQ-Z2.** The overlay reaches 45.8 MHz. Three quarters of its longest path are wires, from one
  block memory of the checker through twenty levels of logic to another, and with another seed the same netlist reached 35.5 MHz, so
  the place of things decides. A floorplan that keeps the shell beside the checker, a register in the handshakes between them, or simply more
  seeds: `hw/pynq_z2/build.py --seeds 8`, or the workflow `pynq-z2` with a list of them.
* **Place and route for the Ultra96-V2.** `hw/pl/build_overlay.sh --open-hls --test-contract build/overlay` needs Vivado and nothing
  else. The result goes to `ledger/measured.json` with the tool's version: the clock that is met, cells by trust layer, and, with a
  board, the report of `hw/ps/bringup.py`.
* **Another board.** `hw/rtl/accord_zynq.v` needs the ports of a Zynq-7000 and nothing else, so a Zybo, a ZedBoard or a Cora is a
  top level and a file of pins away. `accord_path.v` alone has two AXI4-Stream inputs, one output and one AXI4-Lite port.
* **Proofs on the generated checker.** The paper proves that the Graph Commit Table is written only on a token of the checker.
  `hw/gen/accord_checker_hls.v` is the RTL to bind such properties to, `hw/formal/` the flow.

## What a change has to keep

* **The reference decides.** `accord/` is the integer reference. The C++ and the RTL equal it word for word, and a change that
  alters a result alters it there first.
* **Every number has a source.** Values from the paper, simulated values, estimates and measurements stay apart
  (`ledger/`). A document quotes a record, and `tests/test_documents.py` compares the two. A cycle count of a simulation is
  not called a measurement.
* **Generated files are generated.** `hw/gen/` comes from `python3 hls/bambu/build.py --write`, figures from
  `make docs-figures`, the contract header from `contract/gen_contract.py`. Change the source and run the script.
* **A check has to be able to fail.** A new check comes with a defect it finds; `tests/test_formal.py` and
  `tests/test_hls_csim.py` hold the lists of mutants.
* **Nothing of the speculative layer decides.** A new signal from the producer towards the gate, the base path or the
  timer fails the cone check (`hw/formal/run.py`), and should.

By contributing you agree that your contribution is released under the [MIT License](LICENSE) of the repository.
