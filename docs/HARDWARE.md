# Hardware

The platform is the one of the paper: an **Ultra96-V2** with a Zynq UltraScale+ ZU3EG. "Inference runs at 200 MHz in the PL, and
the PS only does DMA and control" (Sec. 7). This file describes the design as it is in this repository, from the Python call on
the PS to the Commit in the PL, how to simulate it, and how to build it. [CONFORMANCE.md](CONFORMANCE.md) maps the paper's
statements to the code one by one.

Everything in the programmable logic is here as Verilog: the base engine and the shell are written by hand, the two IPs are
C++ that an open HLS tool has turned into RTL ([OPEN_HLS.md](OPEN_HLS.md)). The complete overlay is simulated from the ports of
the PS on, under the same driver that runs on the board. Vivado and the board were not available, so nothing has been placed
and routed for the ZU3EG, and no number here is a measurement. The table at the end says what was run for each piece.

1. [The overlay: PS and PL](#1-the-overlay-ps-and-pl)
2. [The Stable Base Engine](#2-the-stable-base-engine)
3. [The tap](#3-the-tap-the-base-engine-is-never-held-back)
4. [The two IPs](#4-the-two-ips)
5. [The shell](#5-the-shell-queues-payload-buffer-deadline-probe)
6. [Time](#6-time) · 7. [Cells and paths](#7-cells-and-paths) · 8. [Building it](#8-building-it) · 9. [What was run](#9-what-was-run-and-what-was-not)

## 1. The overlay: PS and PL

![the overlay of the Ultra96-V2](figures/ultra96_overlay.svg)

*The overlay. The programmable logic is one module, `hw/rtl/accord_ultra96.v`; two AXI connections join it to the PS.*

| Connection | PS port | Width | Carries |
|---|---|---|---|
| control | `M_AXI_HPM0_FPD`, AXI4 | 32 bits | registers of the probe, the two IPs and the DMA |
| data | `S_AXI_HP0_FPD`, AXI4 | 64 bits | images out of the DDR4 memory, results into it |

The clock is `pl_clk0` at 200 MHz for everything, so there is no clock crossing. The block design that
`hw/ultra96/overlay.tcl` builds has three cells: the PS, its reset, and this module. There is no vendor block in the module:

| Module | What it does |
|---|---|
| `accord_reg_bridge.v` | takes the accesses of the PS (AXI4 with IDs and bursts) and gives them, word by word, to one of two register blocks, with registers on both sides; an address nobody has answers with an error and not with silence |
| `accord_axil_decoder.v` | inside the accelerator: probe, producer IP, checker IP |
| `accord_dma.v` | a read channel for images and a write channel for results, with the registers of the AXI DMA in direct mode; bursts of at most 16 beats that stay inside 128 bytes; it asks only for what its queue can take, so no beat waits on the port |
| `accord_system.v` | the accelerator: base engine and relation path |

**What the PS does.** `accord/driver.py` is the whole PS side. It starts the two IPs once, after that a call of
`classify(images)` is one buffer of image packets, one register (packets per burst), two DMA transfers and a wait. The
counters of both IPs and the probe can be read at any time. There is no register that grants anything, and no port to the
payload buffer.

![one call of the driver](figures/ps_call.svg)

*One call, software and hardware.*

| Address | Block | Registers |
|---|---|---|
| `0xA000_0000` | probe | section 5 |
| `0xA000_0100` | producer IP | `ap_ctrl`, scheduler, slack, 18 counters (`accord/virtual.py`, `REGMAP`) |
| `0xA000_0200` | checker IP | `ap_ctrl`, packets per burst, 29 counters |
| `0xA000_1000` | DMA, images | control, status, address, length (offsets `0x00`, `0x04`, `0x18`, `0x28`) |
| `0xA000_1030` | DMA, results | the same |

The driver runs on four boards with the same calls, and what it is told is the same everywhere:

| Board | What answers | For |
|---|---|---|
| `accord.virtual.VirtualBoard` | the integer reference behind the calls; no clock | `make demo`: 297 images in a second, the notebook |
| `accord.rtl.SystemBoard` | the RTL of the accelerator at its streams (Verilator) | `make demo-rtl`, `hw/path`: the cycles of each part |
| `accord.ultra96.SimulatedUltra96` | the RTL of the overlay, with a memory and a register master at the two ports | `make ultra96`: DMA, addresses, bursts, the AXI rules |
| `accord.ultra96.Ultra96` | the bitstream on the board | `hw/ultra96/bringup.py --board` |

## 2. The Stable Base Engine

In the paper the base engine is a FINN dataflow build with q3–q6 arithmetic, 0.84M dense-equivalent parameters at 1.44 stored
bits, and base logits that are ready after 30.8k cycles. Here it is an engine in the manner of FINN, written in Verilog and
generated for a network by `accord/engine.py`: a sliding window, a folded matrix-vector unit and an activation per layer,
joined by streams.

![the base engine](figures/base_engine.svg)

*The layout, the folding, and what each stage takes.*

The two figures the paper gives for the size decide the layout. 1.44 bits per parameter is less than any q3–q6 weight has, so
most weights cannot be stored one by one. Here one weight is kept of every four neighbouring input channels, with its
position in two bits: `(b + 2) / 4` bits per dense-equivalent parameter. With seven convolutions and the classifier for 100
classes this gives 839,432 parameters at 1.44 bits.

![one stage](figures/engine_stage.svg)

*One stage. The memory of the window holds four lines of the input map; a weight picks one of four channels.*

The same stage at work, clock by clock: [the four lines](clock/README.md#2-four-lines-of-memory), [the queue behind it](clock/README.md#3-two-wires-and-a-queue),
[one of its neurons](clock/README.md#4-one-neuron), and [the classifier](clock/README.md#5-ten-classes-128-votes) at the end of the engine.

* **Batch normalisation and scales** are gone before the hardware: `accord/export/sbe_tables.py` turns a trained Brevitas model
  into integer tables, one multiplier and one offset per channel. The lattice of the RTL equals that of the model in every
  entry; a logit differs from the floating-point one by at most one unit of 2⁻⁸ (`models/digits/report.json`).
* **Nothing stops a fold** once it has begun. A stage begins one only when its output queue has room for the results, so there is
  no enable to route through the datapath.
* **The lattice leaves while the engine computes.** The last convolution gives the 16 tokens one after the other, from cycle
  16,442 on; the base logits follow at 30,199 (30,380 with 100 classes). The relation path uses that time.
* **Products** are built in DSP blocks in stages 0, 1 and 3 and in LUTs elsewhere (`Fold(..., dsp=...)`), which balances the two
  resources of the ZU3EG.

`make engine` compares the RTL with the integer model (`accord/sbe.py`) bit for bit, with 10 and with 100 classes, with and
without pauses on both sides. `accord/export/to_qonnx.py` and `finn_build.py` are the way to FINN itself.

## 3. The tap: the base engine is never held back

![the frame tap](figures/frame_tap.svg)

Theorem 1 of the paper needs a base engine that is "never back-pressured". `accord_frame_tap.v` stands between the engine and the
producer and is always ready. When the header of a frame comes it decides once whether all of its words fit; then it takes the
frame whole or passes it over whole. A frame that was passed over has no evidence and no claims, and retires its base logits at
the deadline. Behind the header the producer gets the number of the frame, those passed over included, so it stays in step.

That the ready signal of this stream depends on no input at all is read from the netlist (section 5, *stream of the base engine*)
and proved for every input sequence.

## 4. The two IPs

![the accelerator by trust layer](figures/accelerator.svg)

*The accelerator, with cycles of the simulated RTL and cells of the estimate.*

"Producer and checker are distinct HLS IPs generated from the same manifest" (Sec. 3). Here:

| IP | Top level | Reads | Writes | Holds |
|---|---|---|---|---|
| Producer (speculative, untrusted) | `accord_producer` in `hls/src/accord_producer_top.cpp` | the frame packets of the tap; the timer's count of retired frames | the payload buffer (write port), the evidence queue, the witness queue | integer trunk, exit test and request rule, q6 proposal, CA-ARCS, frame window |
| Checker (trusted gate) | `accord_checker` in `hls/src/accord_checker_top.cpp` | the Base FIFO, the evidence queue, the witness queue, the payload buffer (read port, granted rows only), the timer's `expired` | the output stream, once per frame | frame-ID rule, independent checker, Graph Commit Table, replay, messages, shadow state, Commit |

Both are free-running: the PS starts them once and each call serves one frame.

**What keeps the layers apart**

* The two IPs are separate projects built from separate sources. The producer is built without the checker, the gate, the grant
  token and the message kernels; the checker without the producer's certification code. A test follows the include graph.
* A grant has no port. The checker mints it and the Graph Commit Table consumes it inside the checker IP (assumption A2).
* The base path has no cell of the producer. The base logits go from the engine through the Base FIFO to the checker IP; the
  producer gets a copy through the tap.
* The checker IP never blocks on the producer. It takes words from the evidence and witness queues as they arrive and drops every
  packet whose frame ID or epoch is not the one it is serving. Between any two pieces of its work it looks at the deadline.
* Payload crosses the permission boundary through one port. The rows stay in the payload buffer, a memory of the speculative
  layer; the checker IP holds its read port and uses it only while it replays a granted entry. No stream carries payload.
* One signal runs from the trusted layer into the speculative one: the timer's count of retired frames.

**Payload buffer and frame window.** The paper has "q8; guarded read port", "payload read only after grant" and replay of the
"current payload; epoch, IDs, CRC". `payload_buffer` is one dual-port memory with `NONREUSE` = 4 frame slots of `N` rows. A row is the
payload bytes and two tag words: CRC-16 and owner, row epoch and frame ID. The producer writes the rows through port A before it
sends anything that names the frame. The checker IP reads through port B in one place, the replay of a destination that has just
got its entry in the Graph Commit Table; the row is copied, its frame ID, epoch, owner and CRC are checked, and the copy that was
checked is the one the messages use. A slot is used again four frames later, so the producer takes frame `a` only when frame
`a − 4` has left the gate; when more frames have left than it has taken, the frame it holds is gone, and it skips it. The window
serves the producer's own results and carries no authority: a producer that ignored it would overwrite rows that are still
needed, replay would see the later frame's ID on them, and the earlier frame would retire its base logits.

**Streams**

![stream packets](figures/record_layouts.svg)

*Every packet and the payload buffer word by word (`hls/include/accord_stream.h`; `accord/stream.py` produces the same words).*

These words on their way: [from a token to q, k and its payload row](clock/README.md#6-a-token-becomes-q-k-and-a-payload), [a claim through the queue into the checker, and the
rows it opens](clock/README.md#8-a-claim-is-checked), [the messages and the Commit](clock/README.md#10-one-commit).

**Word lengths**

![word lengths](figures/word_lengths.svg)

Stored values carry the role formats of the paper: q10 score words, q8 payloads, 8-bit lattice entries, a q24 shadow state. The
accumulators between them get signed widths derived from those formats and the frozen tables (`accord/widths.py`), written into
the kernel header as `W_*` constants. `make -C hls csim-range` checks every narrowed signal against its width, and
`make -C hls csim-apint` runs with `ap_int` storage and datapaths; both reproduce the reference bit for bit on both design
points. A table whose entries leave their role format is refused by the header generator.

**Control registers.** An HLS tool gives an IP a control block on AXI4-Lite. The open tool does not generate one in the layout of
Vitis HLS, so `hw/rtl/accord_ip_regs.v` provides it: `ap_start`, `ap_done`, `ap_idle`, `ap_ready` and auto-restart at offset 0, the
scalar arguments, and the counters as a memory the PS can read. A start that is asked for while the core runs is owed and given
once the core is idle again, however many states the core takes to get there; the proof covers every such core.

## 5. The shell: queues, payload buffer, deadline, probe

![the shell](figures/pl_shell.svg)

Everything between the base engine, the PS and the two IPs is one RTL module, `hw/rtl/accord_pl_shell.v`:

| Instance | Module | Role |
|---|---|---|
| `base_fifo`, `out_fifo` | `accord_axis_fifo` | the Base FIFO and the output queue, 4 packets each (base path) |
| `frame_tap` | `accord_frame_tap` | section 3 (speculative layer) |
| `evidence_fifo`, `witness_fifo` | `accord_axis_fifo` | the producer's queues to the checker: 4 packets, 32 records (speculative layer) |
| `payload_buffer` | `accord_tdp_ram` | the payload rows; port A writes, port B has no write enable and no data input (speculative layer) |
| `deadline_timer` | `accord_deadline_timer` | `expired` for the checker IP, `retired` for the producer IP (trusted layer) |
| `probe` | `accord_probe` | what the PS can read about the above; it drives nothing else |

No logic joins the groups. The parameters follow from the contract (`accord.shell.parameters`); depths in packets are those of the
paper's Fig. 1.

![which inputs reach which outputs](figures/layer_cones.svg)

*The separation of the layers, read from the netlist.*

**Deadline**

![the deadline timer](figures/deadline_timer.svg)

Frames enter and leave in the same order, so the timer keeps one saturating cycle counter per frame in the system. A counter
starts with the header word of the frame's image and is released by the last word of its output packet; `expired` says that the
oldest frame is too old. The timer watches two handshakes and drives neither stream, and nothing of the producer reaches it. It sees them
through a register, and its verdict leaves through another, so that no path runs from the streams through the timer into the checker IP; the two
cycles are taken off its limit. `hw/formal/verdict.v` proves on the shell that `expired` rises in the same cycle as it would without the registers.

A deadline that passes just after the checker IP has looked is noticed at its next look; then the output packet is still to be
written, and frames that waited behind this one leave after it. The timer therefore expires `T_GUARD` cycles before `T_max` =
80,000 (0.40 ms at 200 MHz). `accord.shell.guard` derives the band from the loops of the source: twice the longest piece of work,
the output packet with its stream stalled as long as the envelope allows, and the way out for the other frames that can be in the
system: 2,032 cycles with 10 classes. On the generated checker IP the longest reaction observed is 557 cycles, over 437 deadlines
in every phase of the service.

![a deadline in every phase](figures/path_deadline.svg)

![a producer that never starts](clock/deadline.svg)

*The timer at work, in a run whose producer never starts ([film 12](clock/README.md#12-what-if-nobody-answers)).*

**Probe.** An AXI4-Lite slave with these registers (`accord/shell.py`; a write to offset 0 clears the statistics):

| Offset | Register | Content |
|---|---|---|
| 0x00 | `id` | 0x41435244 ("ACRD") |
| 0x04 | `version` | register-map version, log2 of the histogram bin width in cycles, number of bins |
| 0x08 | `retired` | frames that have left the gate since reset |
| 0x0C | `in_system` | frames in the system now; bit 16 `expired`, bit 17 timer overflow |
| 0x10 | `max_in_system` | most frames in the system at once |
| 0x14 | `expired_events` | times the timer expired |
| 0x18, 0x1C | `last_age`, `max_age` | cycles the last and the slowest retired frame spent in the system |
| 0x20, 0x24 | `payload_written`, `payload_read` | words through the write port and the read port of the payload buffer |
| 0x28 to 0x38 | `occ_base`, `occ_evidence`, `occ_witness`, `occ_out`, `occ_frame` | words in each queue now (low half) and at most (high half) |
| 0x3C | `passed_over` | frames the tap had no room for |
| 0x40 to 0xBC | histogram | 32 bins of 4,096 cycles: frames by the time they spent in the system |

The paper reports depth and maximum occupancy of every queue and the latency against `T_max` for its design; the probe gives the
same quantities for this one.

## 6. Time

![one image, cycle by cycle](figures/system_frame.svg)

*One image that asks for relations, from its first word to the last word of the result.*

![images back to back](figures/system_stream.svg)

*A burst. The engine takes the next image while the last one is still in it, so the interval is shorter than the latency.*

![cycles beside the paper's](figures/cycles_and_paper.svg)

| Cycles | This repository, simulated RTL | Paper, optimized build, measured |
|---|---|---|
| base logits ready | 30,380 (100 classes), 30,199 (digits) | 30.8k |
| an image that exits, whole overlay, call to result in memory | 30,701 | – |
| an image that does not exit, 100 classes, at the paper's load | 32,378 to 33,019 | p99 of all frames 31.6k, p99.9 36.0k |
| frame interval | 21,134 (100 classes), 20,889 (digits), 21,431 (digits, overlay with its DMA) | 31.0k |

The interval of the digits is the average over one burst of 24. The engine itself takes a digit every 21,141 cycles; the first of the burst asks for relations and
leaves late, the last does not, and so the average is a little lower ([film 11](clock/README.md#11-six-digits-in-one-pipeline)).

The relation path adds little because its trunk works along with the engine:

![what the relation path adds](figures/path_budget.svg)

The run with 100 classes has the sizes of the paper's CIFAR-100 design and random tables; its images are chosen so that they ask for as
many relations, and close them as early, as the paper reports.

A cycle count is a property of this RTL. That it runs at 200 MHz has to be confirmed by place and route; section 7 says what is known
about the paths.

## 7. Cells and paths

![cells by trust layer](figures/path_area.svg)

`hw/synth/run.py --all` maps the whole design with Yosys, for the digits (10 classes, the overlay you can build) and, with
`--design load`, for the sizes of the paper's design. At those sizes it takes 47.8k LUTs, 53.3k flip-flops, 257 DSP blocks and
107 block RAMs, which are 68 %, 38 %, 71 % and 50 % of the ZU3EG. The paper's design is smaller: 31.1k, 47.6k, 75 and 46 after
routing. Its base engine and this one are of similar size in LUTs; the difference lies in the DSP blocks of the engine and in the two
IPs, for which the paper uses Vitis HLS.

**What the netlist says about the clock.** A clock period has to cover the longest path from one register to the next, and how long a path
takes is known only after place and route. The netlist says how many levels of logic lie on it, counted as Vivado's timing report counts them.

| Levels on the deepest path; register inputs behind more than ten | digits, 10 classes | 100 classes, the paper's sizes |
|---|---|---|
| shell | 8; none | 8; none |
| base engine | 8; none | 7; none |
| producer IP | 10; none | 10; none |
| checker IP | 12; 51 of 29,915 | 11; 42 of 31,563 |
| the whole overlay, mapped as one design | 12; 43 of 98,713 | 10; none |

For comparison, the same tools give [PicoRV32](https://github.com/YosysHQ/picorv32) with its AXI port six levels at most, and its README reports 1.4 ns
for it on a Kintex UltraScale+ device one speed grade faster than the ZU3EG of the board.

What keeps the paths short: the state machines of the IPs have one register bit per state, their schedule leaves 27 % of the period free, and the kernels
say how wide a number is ([OPEN_HLS.md](OPEN_HLS.md#the-schedule-and-the-clock)); registers stand where the control of one block would run on into the
next, around the timer and in the bridge to the PS. Paths through a multiplier are not in the table. In the generated Verilog the registers of a product stand
behind it, and Vivado takes them into the DSP block, which Yosys does not.

These are estimates without placement and routing. The timing report of an implemented design would replace them.

## 8. Building it

Without vendor tools (Verilator, Icarus Verilog, g++; `pip install -e ".[hw]"` for Yosys, SymbiYosys and Z3):

```bash
make demo              # 297 images through the driver on the integer reference: nothing but Python
make demo-rtl          # digits through the accelerator as RTL, with the cycles of each
make ultra96           # the overlay as RTL, from the ports of the PS
make hw-open           # these and everything below
make path              # every scenario of the accelerator as RTL, against ledger/rtl_path.json
make engine            # the base engine alone, 10 and 100 classes
make rtl formal        # lint; proofs of the blocks, cone check of the layers
make synth-estimate    # Yosys cells of the shell and what surrounds it; synth-all: everything (ten minutes)
make hls-open          # both IPs through the open HLS tool again, compared with the committed Verilog (needs Bambu)
```

With Vivado (2022.2 or later) on `PATH`:

```bash
make overlay                                                                  # the network of models/digits
hw/ultra96/build_overlay.sh contract.json engine.npz build/overlay            # a network of your own (needs Bambu)
```

A network of your own can run as RTL first, without Vivado: `hw/ultra96/bringup.py --overlay --network FOLDER --ips FOLDER`.

1. `hw/ultra96/collect.py` puts the design together: RTL, IPs, base engine, memory images, parameters.
2. `hw/ultra96/overlay.tcl` builds the block design at 200 MHz for `xczu3eg-sbva484-1-e` and implements it. The trust layers are
   hierarchy levels, so `utilization.rpt` shows what each takes, as Table 4 does. A routed design with negative slack stops the
   script, and no bitstream is delivered.
3. The folder `board/` holds what the board needs: `accord.bit`, `accord.hwh`, contract, tables, `overlay.json`.

If 200 MHz is missed, `timing_summary.rpt` names the paths, and there are two ways on. A slower clock is enough for a first session on the board; the
deadline stays 80,000 cycles and lasts longer. A tighter schedule makes the paths of the IPs shorter and costs cycles:

```bash
ACCORD_CLOCK_MHZ=150 make overlay
python3 hls/bambu/build.py --contract digits --period 3 --out build/ips
hw/ultra96/build_overlay.sh models/digits/contract.json models/digits/engine.npz build/overlay build/ips
```

On the board:

```bash
sudo -E python3 hw/ultra96/bringup.py --board board --out bringup.json        # every word against the reference
```

`bringup.py` compares the output packets of the board with those of the integer reference and at the end every counter of both
IPs; `--overlay`, `--rtl` and `--virtual` rehearse the session without a board.

**The energy** is measured from outside, as in the paper: "integrated over matched marked rails after idle subtraction". An overlay built with `ACCORD_MARKER=1 make overlay` has two
more outputs, `mark_busy` and `mark_frame` on pins 29 and 30 of the low-speed connector. An instrument on the supply rail records them next to voltage and current while the board
serves bursts of images:

```bash
# on the board, while the instrument records
sudo -E python3 hw/measure/run_campaign.py --board board --bursts 40 --burst-frames 64 --stratum 0 --out run0
# its trace, cut into frames
python3 -m accord.measure.external --trace trace.csv --time TIME --rail "12V=CH1,CH2" --busy D0 --frame D1 --run run0
# energy, p99 latency, EDP99, intervals
python3 -m accord.measure.reduce --run run0 --out report.json
```

[hw/measure](../hw/measure/README.md) describes the set-up. The marks take 21 flip-flops and some twenty LUTs beside the accelerator (Yosys estimate) and give nothing back to it; without the variable the overlay is
the one described above. `make rehearsal` goes the whole way on the simulated overlay, with an invented power.

![how the energy of a frame is measured](figures/energy_measurement.svg)

A run that should count as a measurement is recorded by adding an entry to `runs` in `ledger/measured.json`, with the instrument and the rails; nothing is added automatically.

**With Vitis HLS.** `hls/scripts/run_hls.tcl` synthesises and exports the same two IPs from the same sources, as in the paper. To put
them into this overlay each needs a small wrapper with the ports of `hw/rtl/accord_producer_ip.v` and `accord_checker_ip.v`. That
is one of the open tasks in [CONTRIBUTING.md](../CONTRIBUTING.md).

## 9. What was run, and what was not

| Piece | File | Status |
|---|---|---|
| Kernels and the two IP top levels | `hls/include`, `hls/src` | C simulation on two design points, bit for bit against the reference; with range checks; with `ap_int` word lengths |
| Base engine | `hw/rtl/accord_sbe_*.v`, `accord/engine.py` | simulated against the integer model, 10 and 100 classes; six injected defects found |
| **The accelerator as RTL** | `hw/rtl/accord_system.v`, `models/digits/rtl` | images in, logits out, under the PS driver: every visible word, flag and counter as in the reference, alone, back to back, with pauses, and with a producer that is started late; with the digits, and with 100 classes and the paper's load |
| The relation path on its own | `hw/rtl/accord_path.v`, `hw/gen` | seven scenarios on each of two contracts and one at the paper's sizes and load; a hostile producer; a deadline in every phase |
| **The overlay as RTL** | `hw/rtl/accord_ultra96.v` | from port to port, with a memory that is late and pauses, and checks the AXI rules |
| Hand-written blocks | `hw/rtl/` | proved by k-induction at the parameters used; layer separation read from the netlist; Yosys cell estimate; 67 injected defects found |
| Overlay scripts | `hw/ultra96/overlay.tcl`, `build_overlay.sh` | run under a recording stand-in that checks cells, connections, parameters and error exits; **not run in Vivado** |
| HLS script | `hls/scripts/run_hls.tcl` | run under a recording stand-in; **not run in Vitis HLS** |
| Bring-up | `hw/ultra96/bringup.py` | the comparison on the simulated overlay; **no board run** |
| Energy, measured from outside | `hw/rtl/accord_marker.v`, `hw/measure/`, `accord/measure/` | the marks proved, and simulated beside the overlay; the campaign and the reduction on that simulation with an invented power, and on constructed traces; **no rail was read** |
| FINN | `accord/export/to_qonnx.py`, `finn_build.py` | the QONNX export runs and is checked; **the FINN build was not run** |

The paper's post-HLS proofs (SVA with PDR and BMC on generated RTL) and its board campaigns are not reproduced.

**Trust assumptions and their hardware counterpart**

* **A2, grant wire.** In the IP the grant goes from the checker function to the Graph Commit Table and has no port. In the C++
  kernels a grant also carries a keyed tag, so that the testbench can try forged and replayed grants on the gate directly; the
  tag stands for the wire and is not a cryptographic design.
* **A3, faults.** `fault_in` is the input for an external fault monitor; the overlay ties it low. A reused frame ID is treated as a
  fault and fails closed.
* **A4, envelope.** The stall bounds of the paper's Table 4 (AXI ≤ 256 cycles, bank conflict ≤ 4, output arbitration ≤ 2) are
  assumptions of its retirement proof, recorded in `accord/config.py`. A PS that reads results too slowly lets frames age; they
  retire their base logits with `DeadlineOK` false.
* **A5, canonical evidence.** The checker trusts the score words of the evidence packet and the payload rows as the output of the
  frozen trunk for the current frame. It enforces format and currency: length, frame ID, epoch, words inside q10; for a row the
  frame ID, epoch and owner it must have and a valid CRC.

GNNACC, the separate graph-layer accelerator in `gnnacc/`, has its own overlay flow for the same board in
`gnnacc/ultra96_overlay/` (see `gnnacc/README.md`).
