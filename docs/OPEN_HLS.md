# Both IPs as RTL, with an open HLS tool

The two IPs of the relation path are written in C++17 for HLS. The paper builds them with Vitis HLS. This
repository also takes the same sources through [Bambu](https://github.com/ferrandi/PandA-bambu), the open-source
HLS tool of the PandA project at Politecnico di Milano, and carries the Verilog that comes out
(`hw/gen`). With it the whole programmable logic exists as RTL that anyone can simulate: the PS driver talks to
the pins, the generated producer and the generated checker exchange every word through the shell, and the number
of cycles is counted instead of assumed.

```bash
make path                                    # the whole path as RTL, every scenario, compared with its record (4 minutes)
python3 hw/path/run.py --only smoke          # 24 frames, a table with the cycles of each (a minute to build, seconds to run)
python3 hw/ps/bringup.py --rtl --test-contract --synthetic 24        # the bring-up script of the board, on the RTL
```

That needs Verilator 5 and a C++ compiler (`apt install verilator g++ make`), not the HLS tool: the Verilog is in the
repository.

![from one source to RTL](figures/open_flow.svg)

## What comes out

| | |
|---|---|
| `hw/gen/accord_producer_hls.v`, `accord_checker_hls.v` | the two IPs for the test contract, each a state machine with its datapath and memories; module names carry a prefix per IP |
| `hw/gen/accord_hls_lib.v` | the modules of the tool's library the two IPs use (MIT license, Politecnico di Milano) |
| `hw/gen/*.mem` | initial contents of memories and tables |
| `hw/gen/manifest.json` | release and revision of the tool, its options, the fingerprint of the contract, and a digest of every source and every file |

`hw/rtl/accord_producer_ip.v` and `accord_checker_ip.v` put the control block `accord_ip_regs.v` around each core.
Seen from outside, the IP then has the pins and the register layout Vitis HLS gives the same function, so the shell,
the block design and `accord/driver.py` do not know which tool built it. `hw/rtl/accord_path.v` joins both IPs, the
shell and an address decoder into one module.

![the whole path as one RTL module](figures/complete_path.svg)

### Generating it again

```bash
export BAMBU=/path/to/bambu
python3 hls/bambu/build.py --check             # build both IPs and compare with hw/gen, file by file (a minute)
python3 hls/bambu/build.py --write             # after a change in hls/: replace hw/gen
python3 hls/bambu/build.py --contract my.json  # a contract of your own, into build/bambu/my/verilog
```

The recorded files come from release 2026.11 (revision `cda4db2e`) with Clang 16. The project offers AppImages at
[release.bambuhls.eu](https://release.bambuhls.eu/); from source it is `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
-DCMAKE_INSTALL_PREFIX=…` with GCC 13 or later. `tests/test_open_hls.py` notices without the tool when a source of an
IP has changed and `hw/gen` has not.

## One line of the tool is corrected

Both IPs look at a stream without waiting for it. In the release used here such a read, when the stream is empty,
stays pending in the generated port logic. It completes with the next word, at a time when nobody waits for the
result, and that word is lost. For this design that is fatal: the checker looks at two streams in turn, and every
look at an empty one costs a word of a witness.

`hls/bambu/build.py` replaces the one line that starts the read, in the four places where it occurs, and stops if it
finds another number of places. The smallest case is in the repository (`hls/bambu/axis_read.cpp` with
`axis_read_tb.v`): 40 words are taken at the pins, and the function counts 16 of them with the Verilog as generated
and all 40 with the correction. `tests/test_path.py` puts the generated line back into the checker: the gate then
misses words and fails closed.

The script also refuses output in which a memory access goes to a bus. When the compiler joins accesses to different
arrays, or to different elements of one, into a single access through a chosen pointer, the tool sends it to a memory
bus. These IPs have no such bus, and the access would read zero without a warning. The kernels avoid the pattern,
and the check stops the build if it comes back.

## What the kernels look like to an HLS tool

The sources are the ones Vitis HLS gets. Four rules make them schedule well in both tools:

* **One loop per pass.** The trunk is two loops without inner loops, the certifier's refresh is one. Counters for
  rows and columns replace the nesting, so no cycle is lost between rows.
* **The last value stays.** A sum is written in every iteration instead of behind an `if`, which keeps the loop body
  free of branches. A loop with a branch is not pipelined by this tool.
* **Lanes as words.** Four coordinates of a query and of a key are one 64-bit word each; the trunk reads eight
  lattice entries as one word. A lane is a small inner loop that is unrolled.
* **Sums as wide as they get.** Every accumulator has the width `accord/widths.py` derives.

| Stage | What runs | Cycles, ideal | Cycles of the RTL |
|---|---|---|---|
| frame packet | 523 words, one every second cycle | 1,046 | 1,046 |
| integer trunk | `N (2 d_s + d_c) D` = 114,688 products on 8 multipliers | 14,336 | 14,578 |
| payload rows | 16 rows of 8 words with CRC | 128 words | 338 |
| evidence packet | score words regrouped, then 257 words | | 802 |
| a destination that closes at q6 | bounds of 15 candidates over 16 coordinates, four per cycle, two passes for ranking and closure, the witness | | 490 to 620 |
| each further plane | bounds of one candidate, or of the whole pool when a query plane is disclosed | | about 118 |
| a record in the checker | bounds of 15 candidates over 16 coordinates, one per cycle, closure, flags, then the granted rows and their message | | 400 to 700 |
| after the end record | the last record, Adm_C, the correction, the Commit, the output packet | | 1,126 to 1,499 |

## What the runs showed

`hw/path/run.py` has seven scenarios for a contract and one more for the paper's load. Every result is recorded in
`ledger/rtl_path.json`; a rerun gives every number again.

![one frame on the RTL](figures/path_frame.svg)

| Scenario | What happens | Result |
|---|---|---|
| `smoke` | 24 synthetic frames one at a time through the unmodified PS driver, then 8 in bursts the driver sizes itself | every output word, flag and counter is the one of the integer reference; 29,883 to 43,479 cycles for a frame with relation work (240 requested destinations over the run), 161 for a frame that exits |
| `traffic` | both DMA channels pause at random, the PS takes output words at random | the same results |
| `pipeline` | frame packets wait back to back | a frame leaves every 34,532 cycles (median) at 11.8 requested destinations |
| `overload` | a burst of 8, far too long for the deadline | frames 0 and 1 commit, the other six retire their base logits, the last after 78,844 of 80,000 cycles; the producer skips four |
| `fault` | the fault line rises during a frame; a bit of a granted row flips; a bit of a row nobody was granted flips | base logits; base logits; no effect |
| `deadline` | the deadline is moved over the whole service of one frame in steps of 11 cycles | from *expired* to the last output word at most 918 cycles; the guard band is 2,032 |
| `hostile` | the bench plays the producer and lies: 21 kinds of attack over 400 frames | the RTL and the reference agree on every output word and every counter; 41 frames retire their base logits, 359 commit what the evidence supports |

### At the paper's load

![where the cycles go](figures/path_budget.svg)

The test contract asks for more than ten destinations per frame and most of them need several planes, which is good
for finding mistakes and says little about speed. The contract `load` has the paper's architecture and a request rule
with the paper's shares, and the scenario picks 40 synthetic frames whose averages are those the paper reports for its
optimised design: 3.52 requested destinations per admitted frame, 23 % of them at degree 2, 86.5 % closed at q6 (paper:
87 %).

| Cycles | Generated RTL at the paper's load | The paper |
|---|---|---|
| Frame interval | **19,254** on average, back to back (17,354 to 21,117) | 31,000, set by the base engine |
| A frame in the system, one arriving every 31,000 cycles | 20,568 (median), 22,429 at most; never two at a time, none late | 31.6k at p99, base engine included |

So this RTL keeps the paper's frame interval with 38 % to spare, counted in cycles. The two columns do not describe the
same hardware: the paper's design was built with Vitis HLS and measured on the board with the base engine in front of
it; the left column is a simulation of the relation path alone, on synthetic frames, and no place and route has
confirmed 200 MHz for it on that device.

### The guard band, measured

![a deadline in every phase](figures/path_deadline.svg)

The checker looks at the deadline timer between any two pieces of its work, and for the last time in the Commit
itself. A deadline that passes just after a look is noticed at the next one, and then the output packet has still to be
written; frames that waited behind that one leave after it. `accord.shell.guard` adds these up from the loop bounds of
the source: 2,032 cycles for the paper's sizes. The scenario `deadline` measures the first part on the generated
checker (918 cycles at most), `overload` the whole (the last late frame leaves 1,156 cycles before `T_max`).

### Cells

![cells of the complete path](figures/path_area.svg)

`python3 hw/synth/run.py --path` maps the Verilog to UltraScale+ cells with Yosys: about 40 % of the LUTs of the
ZU3EG for both IPs and the shell, with 20 % of its DSP blocks and 18 % of its block RAM. The paper's relation path takes 7.7k LUTs
and 18 DSP blocks (Table 4), a quarter of that. The difference is the price of this tool and of these sources with
their eight trunk multipliers and four-lane certifier; the estimate has no placement and no timing.

### A second contract

The contract `stress` has other sizes (`N` = 12, `D` = 64, `d_s` = 12, five residual planes, seven classes) and no
score rounding. Its IPs are generated and run by the same two commands, and all seven scenarios pass:

```bash
python3 hls/bambu/build.py --contract stress
python3 hw/path/run.py --contract stress --gen build/bambu/stress/verilog --check
```

## Your own contract

A trained model gives a contract (`python -m accord.export.cli`), and a contract gives everything else:

```bash
python3 hls/bambu/build.py --contract my.json                                          # Verilog of both IPs
python3 hw/ps/bringup.py --rtl --gen build/bambu/my/verilog --contract my.json --frames calib.npz --n 24
hw/pl/build_overlay.sh --open-hls my.json build/overlay                                # with Vivado: a bitstream
```

The last line builds the overlay without Vitis HLS. It has been run under a recording stand-in for Vivado, not with
Vivado itself. For a PYNQ-Z2 the way to a bitstream needs no vendor tool, and it has been gone
([PYNQ_Z2.md](PYNQ_Z2.md#the-bitstream)).

## Limits

* The cycles belong to this tool's schedule for a 5 ns clock on a Kintex UltraScale device, the closest its library has
  to the ZU3EG. Vitis HLS would give other counts, and the timing of the routed design is open.
* The state the C++ keeps between calls (frame counters, the frame-ID window, a packet being assembled) lies in
  registers and memories that the generated Verilog initialises but does not reset. After `ap_rst_n` the shell starts
  over and the IPs do not. On a device a reset of the path therefore means loading the bitstream again; the
  simulation does the same by starting a new model.
* The simulation has one clock and plays the DMA channels at the pins. The AXI DMA cores and the interconnect of the
  block design are not in it.
* The proofs of `hw/formal` cover the shell, the control blocks and the decoder, not the generated cores.
