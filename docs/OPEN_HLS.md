# Both IPs as RTL, with an open HLS tool

The two IPs of the relation path are written in C++17 for HLS. The paper builds them with Vitis HLS. This repository takes the same
sources through [Bambu](https://github.com/ferrandi/PandA-bambu), the open-source HLS tool of the PandA project at Politecnico di
Milano, and carries the Verilog that comes out. Together with the hand-written base engine and shell the whole programmable logic
exists as RTL that anyone can simulate, and the number of cycles is counted.

```bash
make demo-rtl                                # digits through the accelerator, a table with the cycles of each
python3 hw/path/run.py --only hostile        # a producer that lies in 21 ways, against the generated checker
```

That needs Verilator 5 and a C++ compiler (`apt install verilator g++ make`), not the HLS tool: the Verilog is in the repository.

![from one source to RTL](figures/open_flow.svg)

## What comes out

| Folder | Contract |
|---|---|
| `hw/gen` | the test contract of the C simulation: random tables that make every outcome of the protocol occur |
| `models/digits/rtl` | the demonstration network ([models/digits](../models/digits)): what the accelerator and the overlay use |

Each holds `accord_producer_hls.v` and `accord_checker_hls.v`, a state machine each with its datapath and memories;
`accord_hls_lib.v`, the modules of the tool's library they use (MIT license, Politecnico di Milano); `*.mem`, the initial contents of
memories and tables; and `manifest.json` with release and revision of the tool, its options, the fingerprint of the contract, and
a digest of every source and every file.

`hw/rtl/accord_producer_ip.v` and `accord_checker_ip.v` put the control block `accord_ip_regs.v` around each core. Seen from outside
the IP then has the streams, the memory ports and the register layout Vitis HLS gives the same function, and `accord/driver.py` does
not know which tool built it.

### Generating it again

```bash
export BAMBU=/path/to/bambu
python3 hls/bambu/build.py --check                       # build both IPs and compare with hw/gen, file by file (a minute)
python3 hls/bambu/build.py --check --contract digits     # ... and with models/digits/rtl
python3 hls/bambu/build.py --write                       # after a change in hls/: replace hw/gen
python3 hls/bambu/build.py --contract my.json            # a contract of your own, into build/bambu/my/verilog
python3 hls/bambu/build.py --contract digits --period 3  # a tighter schedule, for shorter paths: into build/bambu/digits/verilog
```

The recorded files come from release 2026.11 (revision `cda4db2e`) with Clang 16. The project offers AppImages at
[release.bambuhls.eu](https://release.bambuhls.eu/); from source it is `cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
-DCMAKE_INSTALL_PREFIX=…` with GCC 13 or later. `tests/test_open_hls.py` notices without the tool when a source of an IP has changed
and the committed Verilog has not.

## What the hardware does with the algorithm

The kernels compute what the paper's equations say, in an order that suits hardware. The golden vectors of the Python reference
hold them to the same result, bit for bit.

* **The trunk follows the engine.** The base engine finishes the lattice token by token, so the trunk works token by token as well.
  A lattice entry meets two weights at a time, and one 16-bit multiplier forms both products: sixteen multipliers make
  thirty-two of the 114,688 products of a frame in a cycle, 224 cycles per token. The engine takes about twice that for a token, so
  the trunk waits for the engine and is done 239 cycles after the last base logit.
* **Only what changed is computed again.** A revealed plane changes the bounds of the candidate it belongs to, and those of the others
  only when it was a new plane of the query as well.
* **One pass finds the two best** candidates of a pool, and it is the pass that computes the bounds. Closure and the frontier come out of
  one more.
* **Two products per bound, not four.** The words that agree with what is known of a word have the sign of its q6 code, so the signs say
  which ends of the two intervals make the smallest and the largest product.
* **The head reads eight channels in a cycle.** With 100 classes the graph correction is the longest piece of work behind a frame's last claim: 300
  cycles for its 2,400 products.
* **The checker follows the producer.** It takes the evidence as it comes and judges each claim while the producer works on the next.
* **A pool larger than 16 lies in memories.** For the anchor's 15 candidates, one word holds what is known of all their keys, and the planes a claim
  declares are registers. A build with 32, 64 or 96 tokens keeps both in the words of the witness record, and a claim is sent straight out of them. With
  96 tokens a set that closes on its q6 codes costs the producer about 600 cycles, 380 of them for the bounds of 95 candidates.

| Work | Cycles of the RTL |
|---|---|
| a destination that closes with its q6 prefixes | 133 |
| each further plane of the query, each further plane of a candidate | about 52, about 81 (fit over 240 destinations) |
| a claim in the checker, from taking it up to reading the first granted row | 151 |
| an exit, from the last base logit to the last word of the result | 69 |
| after the last claim: Adm_C, the correction, the Commit, the output packet | 367 to 516 with 10 classes when the checker is not behind |

![one frame of the relation path on its own](figures/path_frame.svg)

![what the relation path adds](figures/path_budget.svg)

## Writing for an HLS tool

* **One loop per pass.** Counters for rows and columns replace the nesting, so no cycle is lost between rows.
* **The last value stays.** A sum is written in every iteration instead of behind an `if`, which keeps the loop body free of branches. A
  loop with a branch is not pipelined by this tool, and neither is one with a choice between an expensive value and a constant.
* **What goes round is short.** A loop starts an iteration every cycle only if whatever one iteration hands to the next is ready within a
  cycle. So a sum takes in the products alone and the bias comes in behind it, and the order of two candidates is one comparison of 29 bits, with
  their numbers carried beside it.
* **Lanes as words.** Four coordinates of a query and of a key are one 64-bit word each; the trunk reads eight lattice entries as one word.
* **Numbers as wide as they are.** Every accumulator has the width `accord/widths.py` derives. What comes out of a memory has the width of the memory again:
  the tool does not remember that a bound of 24 bits lies in a word of 32, or a channel of 16. So it is told once more where a value is used (`ACCORD_W`).
  In the checker that nearly halved the DSP blocks, because the products of the graph head and of the rescue bound fit into one block each.
* **A sign instead of a comparison.** "Greater than zero" looks at a whole word, "not negative" at one bit. The gain of a plane is kept as the distance
  between two bounds, one less than the gain itself, and its sign says whether there is a gain.
* **Member functions of a static object are inlined** (`ACCORD_INLINE`). In the release used here a member function that is not inlined and
  writes `bool` members of a static struct gives hardware that differs from the C++.

`hls/bambu/build.py` prints how many loops start an iteration every cycle: for the digits 15 in the producer and 16 in the checker. The
others are loops around loops; the loops that write a stream, two in the producer and one in the checker, which the tool makes at one word every
second cycle; and two in the checker, the one that reads a payload row through the memory port and the one that adds a message to the shadow
state.

## The schedule and the clock

The clock of the board is 5 ns. The tool is told 3.65 ns: 27 % of the period stay free for what it does not know, the routing above all, which is
the reserve Vitis HLS keeps by default. Its library has no ZU3EG, so its delays are those of a Kintex UltraScale device in the fastest grade.

Whether the tool finds a schedule in which a loop starts an iteration every cycle can hang on a few hundredths of a nanosecond, in either direction. When a
loop of an IP misses it at 3.65 ns, the script tries 3.8, 3.5 and 4.0 as well and keeps the schedule with the fewest slow loops; `manifest.json` says which
period each IP has. The four contracts of this page are all at 3.65.

No place and route has confirmed the clock. What the netlist can say about it is in [HARDWARE.md](HARDWARE.md#7-cells-and-paths): how many
levels of logic stand between two registers.

## What is done to the tool's output

### One line is corrected

Both IPs look at a stream without waiting for it. In the release used here such a read, when the stream is empty, stays pending in the
generated port logic. It completes with the next word, at a time when nobody waits for the result, and that word is lost. For this
design that is fatal: the checker looks at two streams in turn, and every look at an empty one costs a word of a witness.

`hls/bambu/build.py` replaces the one line that starts the read, in the four places where it occurs, and stops if it finds another number of
places. The smallest case is in the repository (`hls/bambu/axis_read.cpp` with `axis_read_tb.v`): 40 words are taken at the pins, and
the function counts 16 of them with the Verilog as generated and all 40 with the correction. `tests/test_path.py` puts the generated
line back into the checker: the gate then misses words and fails closed.

The script also refuses output in which a memory access goes to a bus. When the compiler joins accesses to different arrays into a
single access through a chosen pointer, the tool sends it to a memory bus. These IPs have no such bus, and the access would read zero
without a warning. The kernels avoid the pattern, and the check stops the build if it comes back.

### The state machine gets one register bit per state

The tool writes the state machine of an IP as one `case` over its states, 712 of them in the checker of the digits, and lists in each state the
selects and enables it sets. Synthesised like that, every enable is decoded from the number of the state, which puts four to five levels of LUTs in
front of each multiplexer of the datapath. `hls/bambu/controller.py` turns the table around: a bit per state, and every enable the sum of the states that
set it.

```verilog
wire way_11_0 = state[11] & OUT_MULTIIF_n64[0];          // a way out of state 11
assign next[9] = way_2_0 | way_11_0;                     // the next state
assign wrenable_reg_0 = way_5_1 | way_8_1 | way_11_0;    // the enable of a register
```

It is the same machine, cycle for cycle. The build compiles both forms with Verilator and compares all outputs and the next state in every state, under a
thousand settings of the signals the machine looks at. For the digits, on one schedule:

| | as the tool writes it (`--plain`) | one bit per state |
|---|---|---|
| LUTs of the two IPs (Yosys) | 20,411 | 18,647 |
| register inputs behind more than ten levels of logic | 1,887 | 51 |

## Three contracts beside the digits

| Contract | What it is | Verilog |
|---|---|---|
| `test` | random tables, 10 classes; more than ten requested destinations per frame, most of them needing several planes; range failures, rescues, ties | `hw/gen` |
| `stress` | other sizes: `N` = 12, `D` = 64, `d_s` = 12, five residual planes, seven classes, no score rounding | `python3 hls/bambu/build.py --contract stress` |
| `load` | the sizes of the paper's CIFAR-100 design with 100 classes, and frames chosen to have its load: 3.52 requested destinations per admitted frame, 23 % of them at degree 2, 86.5 % closed at q6 (paper: 87 %) | `python3 hls/bambu/build.py --contract load` |

```bash
python3 hw/path/run.py --contract stress --gen build/bambu/stress/verilog --check
python3 hw/path/run.py --contract load --gen build/bambu/load/verilog --check
```

[SIMULATION.md](SIMULATION.md) says what these runs showed.

More contracts of the kind of `load` come from `contract/gen_contract.py --point N D`: the twelve points of the paper's breadth, 16 to 96 tokens and
lattice widths of 64 to 256. `hw/path/points.py` takes six of them from the contract to cycles and cells.

## Your own network

A trained model gives a contract and the tables of the base engine; they give everything else (`scripts/make_digits.py` is the example):

```bash
python3 hls/bambu/build.py --contract my.json                                                    # Verilog of both IPs
python3 hw/path/run.py --contract my.json --gen build/bambu/my/verilog --only smoke traffic      # the relation path alone as RTL
python3 hw/ultra96/bringup.py --overlay --network FOLDER --ips build/bambu/my/verilog            # with the base engine: the overlay as RTL
hw/ultra96/build_overlay.sh my.json engine.npz build/overlay build/bambu/my/verilog              # with Vivado: a bitstream
```

`FOLDER` holds `contract.json` and `engine.npz`, the tables of the base engine (`python -m accord.export.sbe_tables`). The front page lists the
[commands](../README.md#commands) from a data set on.

## Limits

* The cycles belong to this tool's schedule. Vitis HLS would give other counts, and the timing of the routed design is open.
* The state the C++ keeps between calls (frame counters, the frame-ID window, a packet being assembled) lies in registers and memories
  that the generated Verilog initialises but does not reset. After `ap_rst_n` the shell starts over and the IPs do not. On a device a
  reset of the path therefore means loading the bitstream again; the simulation does the same by starting a new model.
* The proofs of `hw/formal` cover the hand-written blocks, not the generated cores.
