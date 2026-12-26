# The accelerator as RTL, cycle by cycle

Everything in the programmable logic of the Ultra96-V2 overlay is Verilog in this repository, so all of it can be simulated: the base
engine and the shell are written by hand, the producer IP and the checker IP come from the open HLS flow ([OPEN_HLS.md](OPEN_HLS.md)).
Three benches run it under Verilator, from the inside out. Each compares every word with the integer reference and keeps a record in
`ledger/`; a rerun gives every number again.

| Bench | What is simulated | What plays the rest | Command | Record |
|---|---|---|---|---|
| `hw/sbe` | the base engine | the image stream and the two receivers, with pauses | `make engine` | `base_engine.json` |
| `hw/path` | the accelerator, `accord_system.v`; and the relation path alone, `accord_path.v` | DMA channels and an AXI4-Lite master at the pins, driven by `accord/driver.py` | `make path` | `rtl_path.json` |
| `hw/ultra96` | the overlay, `accord_ultra96.v`, from port to port | the PS: a register master at `M_AXI_HPM0_FPD`, a DDR memory at `S_AXI_HP0_FPD`; `accord/ultra96.py` | `make ultra96` | `ultra96_overlay.json` |

```bash
apt install verilator g++ make                       # Verilator 5
make demo-rtl                                        # twelve digits, a table with the cycles of each
python examples/digit_on_rtl.py                      # one digit, as a timeline in the terminal
python examples/digit_on_rtl.py --waves digit.fst    # ... with the signals, for GTKWave or app.surfer-project.org
```

The driver is the same code in every bench and on the board. The first run of a bench builds the simulation, which takes about a minute.

## One image

![one image, cycle by cycle](figures/system_frame.svg)

The image streams in during the first 18,964 cycles and the seven stages of the engine work on it at once. From cycle 16,442 on the
lattice leaves, token by token, and the trunk of the relation path takes it. The base logits are ready after 30,199 cycles, and 239
cycles later the trunk is done too. What follows is relation work: the producer closes one neighbour set after the other and sends a
claim for each, the checker takes them up as they come, reads each granted payload row once, and commits.

An image that exits leaves 69 cycles after its base logits.

## The same image from the inside

![one digit, clock by clock](clock/journey.svg)

[Twelve films](clock/README.md) show the registers behind these cycles: pixels in the line memories of the first stage, words on their way through a neuron, the bounds of
15 scores as they become narrower, a claim in the queue and in the checker, messages in the shadow state. They were recorded in the accelerator of `hw/path`, with a small
Verilog module that is bound to the testbench and writes registers down in every clock. `make clock` records them again and compares. The page
[`docs/clock/index.html`](clock/index.html) has every word of every stream of this run, down to the single clock.

## The complete accelerator

The images are test digits of `models/digits`: a quarter of a burst asks for relations, and in the paper 26 % of the frames do not exit.

| Scenario | What happens | Result |
|---|---|---|
| `images` | eight digits that ask for relations and four that exit, one at a time | every visible word, flag and counter is the one of the integer reference; base logits after 30,199 cycles, results after 30,268 (exit) and 31,754 to 38,448 (108 requested destinations over the eight) |
| `stream` | 24 digits in one burst | the same results; a frame leaves every 20,889 cycles on average. The engine itself takes an image every 21,141; the first digit of the burst asks for relations and leaves late, the last does not |
| `pauses` | a burst while the image channel and the receiver pause at random | the same results |
| `catch_up` | the producer IP is started after eight images have gone by | the engine has not waited for it: all eight leave with their base logits, the last after 78,019 of 80,000 cycles; the tap has passed over five lattices whole. Then eight more images: every word equal at once |

![images back to back](figures/system_stream.svg)

`catch_up` found a mistake while this bench was written. The control block of the IPs (`accord_ip_regs.v`) took for granted that a core can
accept a start in the cycle in which it says *done*. The checker generated for the digits needs one state more, so a start written while
it ran was lost, and the gate stood still. A start is now owed until the core has been seen idle; the proof model covers cores that
need any number of states, and two mutants keep it that way.

**With the paper's sizes.** `make path-more` generates the IPs for the contract `load`, which has 100 classes, and runs the complete accelerator with them: 24
random images through a base engine with random tables, chosen so that their averages are the paper's (3.46 requested destinations per image, 23 % of
them at degree 2, 88 % closed at q6). Every word equals the reference. The base logits are ready after 30,380 cycles; an image on its own leaves after
32,378 to 33,019, and back to back one leaves every 21,134.

## From port to port

`hw/ultra96` adds what lies between the accelerator and the PS: the register bridge, the DMA, addresses, bursts, a memory that takes its
time. The model of the memory answers late and with pauses, and checks the AXI rules on the way: stable signals while waiting, bursts
inside 4 KB, the right number of beats, no access outside a buffer.

| Scenario | What happens | Result |
|---|---|---|
| `smoke` | twelve digits, one call each | every word equal; from the driver's call to the last word in memory 30,701 cycles for an exit and 35,447 with relation work (medians) |
| `burst` | 32 digits in one call | 21,431 cycles per image, which would be 9,332 images per second at 200 MHz |
| `memory` | the same digits with a quick, an ordinary and a slow memory | the same results; 36,439, 36,442 and 36,952 cycles (medians) |
| `stalled` | the producer IP is never started | images that exit leave as ever; the others leave with their base logits after at most 78,015 of 80,000 cycles |
| `copy` | the DMA alone copies 31,053 words in 400 pieces at random addresses and lengths | no byte wrong; a block of 4,096 words takes 5,531 cycles |

## The relation path on its own

`accord_path.v` is the relation path without the base engine. The PS plays the engine and sends base logits and lattices of synthetic
frames, on two DMA channels. This is where the protocol is tried, with contracts made for it: the test contract asks for more than ten
destinations per frame, most of which need several planes; `stress` has other sizes and word lengths; `load` has the sizes and the load
of the paper's design.

![one frame of the relation path](figures/path_frame.svg)

| Scenario | What happens | Result with the test contract |
|---|---|---|
| `smoke` | 24 frames one at a time through the driver, then 8 in bursts it sizes itself | every word, flag and counter as in the reference; 12,056 to 19,299 cycles with relation work, 111 for an exit |
| `traffic` | the DMA channels pause at random, the PS takes output words at random | the same results |
| `pipeline` | frame packets wait back to back | a frame leaves every 14,569 cycles (median) at 11.8 requested destinations |
| `overload` | a burst of twelve frames, too long for the deadline | the first five commit; the other seven retire their base logits, the last after 78,127 of 80,000 cycles |
| `fault` | the fault line rises during a frame; a bit of a granted row flips; a bit of a row nobody was granted flips | base logits; base logits; no effect |
| `deadline` | the deadline is moved over the whole service of one frame in steps of 11 cycles, 437 times | from *expired* to the last output word at most 557 cycles; the guard band is 2,032 |
| `hostile` | the bench plays the producer and lies: 21 kinds of attack over 400 frames | the RTL and the reference agree on every output word and every counter; 42 frames retire their base logits, 358 commit what the evidence supports |
| `load` | contract `load`: 40 frames with the paper's load, one every 31,000 cycles, the lattice ahead of the logits as the engine delivers it | a frame leaves 2,481 cycles after its base logits (median; at most 3,183); back to back one leaves every 7,267, a third of what the engine needs for an image |

![a deadline in every phase](figures/path_deadline.svg)

With the contract `stress` no frame of the burst is late: the gate holds five frames at a time, and it serves them in less than the
deadline.

## Other numbers of tokens, other lattice widths

The paper's breadth is 48 builds: four tasks at twelve points, N ∈ {16, 32, 64, 96} tokens and D ∈ {64, 128, 256} (Fig. 5). The two IPs, the
queues between them and the driver follow the sizes in a contract, so any of these points goes the same way as the anchor. The two
slices through the anchor were simulated, because for them the paper prints what the load was: how many sets close on their q6 codes and
how many planes are served per set.

![the relation path at other points](figures/points.svg)

| N | D | sets per frame | closed at q6 (paper) | planes per set | trunk | certification | after the last claim | a frame every | LUT | DSP | block RAM |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 16 | 64 | 3.55 | 78.9 % (80 %) | 0.27 | 3,518 | 1,226 | 1,000 | 4,103 | 20,370 | 57 | 13.7 % |
| 16 | 128 | 3.60 | 84.7 % (87 %) | 0.19 | 6,078 | 1,181 | 1,048 | 6,656 | 20,736 | 57 | 14.1 % |
| 16 | 256 | 3.65 | 87.0 % (91 %) | 0.16 | 11,198 | 1,164 | 1,017 | 11,777 | 20,541 | 57 | 16.9 % |
| 32 | 128 | 7.05 | 79.8 % (80 %) | 0.28 | 12,158 | 2,942 | 1,423 | 13,213 | 22,250 | 57 | 20.8 % |
| 64 | 128 | 14.00 | 72.3 % (72 %) | 0.40 | 24,318 | 10,490 | 1,542 | 27,364 | 24,553 | 57 | 29.2 % |
| 96 | 128 | 20.98 | 65.6 % (65 %) | 0.50 | 27,262 | 24,179 | 1,794 | 33,886 | 26,887 | 73 | 38.9 % |

The frames are random, but chosen: together they ask for the paper's 17 % and 5 % of the destinations at degree 1 and 2, and their sets close as
early as the paper reports for CIFAR-100 at the point. Cycles are means over 40 frames, one at a time; *a frame every* is the interval of 50 frames back to
back of which 74 % exit, each with its logits behind its lattice. Every visible word of every run is the one of the integer reference.

* The trunk costs N · D. From 16 to 64 tokens it takes 4.0 times as long; the build with 96 tokens has two units, one for `q` and `k` and one for the
  payload, and gets by with 27,262 cycles instead of about 36,500.
* Certification costs N sets, each with a pass over N candidates, and with more candidates fewer sets close early: from 1,181 cycles at 16 tokens to
  24,179 at 96.
* The checker follows the producer at every size. After the last claim it needs 1,000 to 1,794 cycles, most of them for the 100 classes.

```bash
python3 hw/path/points.py --only 96x128 --no-cells                          # one point: Verilog, frames, cycles (two minutes; needs Bambu)
make points                                                                 # all six with their cells, against the record (an hour)
python3 contract/gen_contract.py --point 96 256 --json build/my.json        # any of the twelve, for the flow of OPEN_HLS.md
make -C hls csim-manifest MANIFEST=build/my.json SCALE=0.05                 # ... and its C simulation
```

These are sizes and loads, not the paper's builds: the tables are random, and there is no base engine for more than 16 tokens here. How the paper's
gives 32, 64 or 96 is not stated in it.

## Beside the paper

![cycles beside the paper's](figures/cycles_and_paper.svg)

Two kinds of numbers stand side by side here. The paper's design was built with FINN, Vitis HLS and Vivado and measured on Ultra96-V2 boards
with CIFAR-100. This RTL is simulated; it has the same architecture and, with 100 classes, the same sizes and load, while its tables are random
and no place and route has confirmed that it runs at 200 MHz.

## Your own runs

```python
from accord.demo import Digits
net = Digits()

from accord.rtl import SystemBoard                       # the accelerator at its streams
board = SystemBoard(net.contract, net.tables, gen=net.rtl)

from accord.ultra96 import SimulatedUltra96              # or the overlay at the ports of the PS
board = SimulatedUltra96()

drv = board.driver()
drv.start()
results = drv.classify(net.images[:4])
print(drv.probe()["max_age"], drv.counters()["producer"]["stop_depth"])
```

`board.idle(channel, share)` makes a channel pause, `board.timeline(results)` returns what happened when, and `accord.rtl.GateRtl` puts a
bench in the place of the producer, which is how `hostile` works. A scenario is a function of `hw/path/run.py` that returns a dict; with
`--write` it goes into the ledger.
