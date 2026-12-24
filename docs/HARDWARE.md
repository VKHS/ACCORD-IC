# Hardware

The relation path runs in the programmable logic as the paper describes it: two HLS IPs, a producer and a
checker, generated from one contract manifest, with AXI4-Stream queues and the payload buffer between them and
the PS doing DMA and control only (paper Sec. 3, Fig. 1, Fig. 3a, Sec. 7). This file describes that design as it
is in this repository, how to build it, and what has and has not been run. [CONFORMANCE.md](CONFORMANCE.md) maps
the paper's statements to the code one by one.

The vendor tools and the board were not available. What was run instead is said for each piece at the end of this
file; in short, the C++ of both IPs has been simulated with plain integers and with `ap_int` word lengths, both IPs
have been turned into Verilog with an open HLS tool, and the complete programmable logic, both IPs, the shell and the
control registers, runs as RTL under the PS driver ([OPEN_HLS.md](OPEN_HLS.md)). Nothing has been placed and routed,
run on a board or measured.

![the whole path as one RTL module](figures/complete_path.svg)

*The programmable logic as one RTL module, `hw/rtl/accord_path.v`, with the cycles of each stage in the recorded smoke
run and the cells Yosys estimates.*

GNNACC, the separate graph-layer accelerator in `gnnacc/`, has its own overlay flow in
`gnnacc/ultra96_overlay/` (see `gnnacc/README.md`).

## The two IPs

![block design](figures/hw_ips.svg)

*The block design that `hw/pl/accord_overlay.tcl` builds, by trust layer.*

| IP | Top level | Reads | Writes | Holds |
|---|---|---|---|---|
| Producer (speculative, untrusted) | `accord_producer` in `hls/src/accord_producer_top.cpp` | its frame packets: a copy of the base logits and the lattice; the timer's count of retired frames | the payload buffer (write port), the evidence queue and the witness queue | integer trunk, exit test and request rule, q6 proposal, CA-ARCS, frame window |
| Checker (trusted gate) | `accord_checker` in `hls/src/accord_checker_top.cpp` | the Base FIFO, the evidence queue, the witness queue, the payload buffer (read port, granted rows only), the deadline timer's `expired` | the output stream, once per frame | frame-ID rule, independent checker, Graph Commit Table, replay, messages, shadow state, Commit |

Both are free-running: the PS starts them once (`ap_start` with auto-restart) and each call serves one frame.

**What keeps the layers apart.**

* The two IPs are separate Vitis HLS projects built from separate sources (`hls/scripts/run_hls.tcl`). The
  producer is built without the checker, the gate, the grant token and the message kernels; the checker without
  the producer's certification code. A test follows the include graph, and each IP links from its own sources
  alone.
* A grant has no port. The checker function mints it and the Graph Commit Table consumes it inside the checker
  IP, so nothing outside can present one (assumption A2 of the paper).
* The base path does not pass through the producer. The base packets go from their DMA channel through the Base
  FIFO to the checker IP; the producer gets its own copy of the base logits on its own DMA channel. A producer
  that stops therefore stops nothing on the base path: every frame still retires, with its base logits, at the
  deadline.
* The checker IP never blocks on the producer. It takes words from the evidence and witness queues as they
  arrive, watches both queues while it waits for either, and drops every packet whose frame ID or epoch is not
  the one it is serving. It works in pieces: take the evidence, judge a record, replay the destination granted
  before. Between any two it looks at the deadline timer, and when the timer says that the frame is too old, the frame
  retires `z_B` at once and nothing more is taken.
* Payload crosses the permission boundary through one port. The payload rows stay in the payload buffer, a
  memory of the speculative layer; the checker IP holds its read port and uses it only while it replays a
  granted entry. No stream carries payload, and the PS has no port to the buffer.
* One signal runs from the trusted layer into the speculative one: the timer's count of retired frames, which
  the producer needs for its frame window. Nothing of the speculative layer drives a pin of the checker IP, the
  timer or the output path.

## Payload buffer and frame window

In the paper's Fig. 1 the payload buffer stands in the speculative layer ("q8; guarded read port"), the payload
is "read only after grant", and replay checks the "current payload; epoch, IDs, CRC". Here:

* `payload_buffer` is one dual-port memory inside the shell (`hw/rtl/accord_tdp_ram.v`; it maps to one block
  RAM) with `NONREUSE` = 4 frame slots of `N` rows. A row is the
  payload bytes and two tag words: CRC-16 and owner, row epoch and frame ID. The slot of a frame is its frame
  ID modulo 4.
* The producer IP writes the rows of a frame through port A before it sends anything that names the frame.
* Port B is the guarded read port. The checker IP reads through it in one place, the replay of a destination that has
  just got its entry in the Graph Commit Table: one read per granted row and frame. The row is copied, then its frame ID,
  epoch, owner and CRC are checked, and the copy that was checked is the one the messages use. The checker IP
  counts these reads (`rows`), so the board shows how many rows crossed the boundary.
* A slot is used again four frames later. The producer therefore takes frame `a` only when frame `a − 4` has
  left the gate: it compares its own count of frames taken with `retired`, the timer's count of output packets,
  and waits while four frames are in flight. Inside this window the producer may run ahead of the checker, and
  every frame finds its own rows.
* The same count tells the producer that a frame has left before its turn. When frames arrive faster than they
  are served, some retire their base logits at the deadline while the producer is still computing for earlier
  ones. When it has read the packet of a frame and more frames have retired than it has taken, that frame is
  gone: the producer computes and sends nothing for it and counts it (`skipped`). It is back in step after one
  packet per frame it was behind, instead of one trunk per frame ([SIMULATION.md](SIMULATION.md), overload).
* Both rules number the frames by counting, so they rest on the PS sending one frame packet per base packet, in
  the same order, as `accord/driver.py` does. If a frame packet were lost, the producer would number the
  following frames one too low and could skip frames that are still in the gate; they would retire their base
  logits until the next reset. Nothing unsafe follows: neither rule carries authority.
* The window serves the producer's own results, not safety. A producer that ignored it would overwrite rows
  that are still needed; replay then sees the frame ID of the later frame on them, the earlier frame fails
  `ReplayOK` and retires its base logits, and nothing else becomes visible.
* The driver assigns consecutive frame IDs. IDs that are not consecutive can put two frames of the window into
  one slot; the earlier one then retires its base logits in the same way.

## Streams

![stream packets](figures/record_layouts.svg)

*Every packet and the payload buffer word by word (`hls/include/accord_stream.h`; `accord/stream.py` produces
the same words).*

| Stream | From → to | Packet | Anchor size |
|---|---|---|---|
| base | PS → Base FIFO → checker | header, `z_B` | 11 words |
| frame | PS → producer | copy of the base packet, lattice `H` | 523 words |
| evidence | producer → checker | header, `q` and `k` as q10 words | 257 words |
| witness | producer → checker | one record per requested destination, then an end record | 8 words each |
| output | checker → PS | header, flags, visible logits | 12 words |

Base and frame packets have a fixed length and are counted, so one DMA transfer can carry a burst of frames.
Evidence packets and witness records end with TLAST. The checker IP sets TLAST on every `burst`-th output
packet (an AXI4-Lite register the driver writes), so that one receive transfer takes a whole burst.

Queue depths follow the paper's Fig. 1, in packets: Base FIFO 4, proposal and witness 32, output 4. The
evidence queue holds 4 packets, one per frame of the window, and the payload buffer 512 words (4 slots of 16
rows of 8 words). The depths in words and the timer parameters are generated from the contract
(`contract/gen_contract.py --overlay-params`), so the design around the IPs comes from the same manifest as the
IPs.

## Deadline timer

![deadline timer](figures/deadline_timer.svg)

`hw/rtl/accord_deadline_timer.v` gives the checker IP its `DeadlineOK` input. Frames enter the Base FIFO and
retire in the same order, so the timer keeps one saturating cycle counter per frame in the system, started by
the header word of the base packet and released by the last word of the output packet; `expired` says that the
oldest frame is older than `T_max` (80,000 cycles: 0.40 ms at 200 MHz). It observes the two handshakes and
drives neither stream; nothing from the producer reaches it. If more frames were ever in the system than it
has counters (the block design sizes it so that this cannot happen), `expired` stays high until reset, and the
gate retires base logits only. Its second output, `retired`, counts the output packets since reset; the
producer IP reads it for its frame window.

The checker IP looks at `expired` between any two pieces of its work, and for the last time in the Commit itself. A
deadline that passes just after a look is noticed at the next one; then the output packet is still to be written, and
frames that waited behind this one leave after it. The shell therefore lets the timer expire `T_GUARD` cycles before
`T_max`. `accord.shell.guard` derives the band from the loops of the source: twice the longest piece of work (538
iterations, the evidence packet or a record), the output packet with its stream stalled as long as the envelope
allows, and the way out for the six other frames that can be in the system: 2,032 cycles for the anchor. On the
generated checker IP the longest reaction observed is 918 cycles ([OPEN_HLS.md](OPEN_HLS.md)). For the output of another
HLS tool the band has to be measured again, with the same scenario. An age counter has the width the
deadline needs (18 bits for 80,000 cycles) and stops at its top; there are eight, for the at most seven frames
that can be in the system (six with a header word in the Base FIFO and the one being served).

`make -C hw/rtl test` simulates the timer with Icarus Verilog (32 checks, an unknown value counting as a
failure); fourteen mutated timers are each caught by the testbench, and by the proof of `hw/formal`, which
restates the specification from the four pins and follows one arbitrary frame.

## The shell

![the shell](figures/pl_shell.svg)

Everything between the PS and the two IPs is one RTL module, `hw/rtl/accord_pl_shell.v`, which the block design
instantiates as the cell `shell`:

| Instance | Module | Role |
|---|---|---|
| `base_fifo`, `out_fifo` | `accord_axis_fifo` | the Base FIFO and the output queue (base path) |
| `evidence_fifo`, `witness_fifo` | `accord_axis_fifo` | the producer's two queues to the checker (speculative layer) |
| `payload_buffer` | `accord_tdp_ram` | the payload rows; port A writes, port B has no write enable and no data input |
| `deadline_timer` | `accord_deadline_timer` | `expired` for the checker IP, `retired` for the producer IP (trusted layer) |
| `probe` | `accord_probe` | what the PS can read about the above; it drives nothing else |

The module has no logic of its own apart from one gate that tells the probe of a payload write: every instance
connects one group of ports to another. A queue holds
`2**AW + 1` words and keeps TLAST with each word. The parameters come from the contract
(`accord.shell.parameters`, written into the block design by `contract/gen_contract.py --overlay-params`); the
Verilog defaults are those of the anchor, so a simulation without parameters is a simulation of the anchor
design. The same five files are what `hw/sim` simulates, `hw/formal` proves and reads as a netlist, and
`hw/synth` estimates.

The probe is an AXI4-Lite slave with these registers (`accord/shell.py`; a write to offset 0 clears the
statistics):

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
| 0x28 to 0x34 | `occ_base`, `occ_evidence`, `occ_witness`, `occ_out` | words in each queue now (low half) and at most (high half) |
| 0x40 to 0xBC | histogram | 32 bins of 4,096 cycles: frames by the time they spent in the system |

`AccordDriver.probe()` returns them as a dict. The paper reports depth and maximum occupancy of every queue and
the latency against `T_max` for its design; the probe gives the same quantities for this one on the board.

## Word lengths

![word lengths](figures/word_lengths.svg)

Stored values carry the role formats of the paper: q10 score words, q8 payloads, 8-bit lattice entries, a q24
shadow state (`ACCORD_INT` in `hls/include/accord_arith.h`). The accumulators between them get signed widths
derived from those formats and the frozen tables (`accord/widths.py`), written into the kernel header as `W_*`
constants; the kernels narrow each signal to its width (`ap_int<W>` in synthesis). `make -C hls csim-range`
runs the testbench with every narrowed signal checked against its width, and `make -C hls csim-apint` with the
stored words and datapaths passed through `ap_int`, as in synthesis; both reproduce the 64-bit reference bit for
bit on both design points. A table whose entries leave their role format (gate q5, shift q4, basis entries) is
refused by the header generator.

## Control registers and address map

An HLS tool gives an IP a control block on AXI4-Lite. The open tool does not generate one in the layout of Vitis HLS, so
`hw/rtl/accord_ip_regs.v` provides it: `ap_start`, `ap_done`, `ap_idle`, `ap_ready` and auto-restart at offset 0, the
scalar arguments, and the counters as a memory the PS can read. It starts the core once per request, and at once again
under auto-restart. The properties behind that sentence are proved (`hw/formal/ip_regs.sby`).

In `accord_path.v` one AXI4-Lite port reaches all three blocks: the probe at 0x000, the producer IP at 0x100, the checker
IP at 0x200. In the block design each has its own port behind the interconnect. The register maps the driver uses are
in `accord/virtual.py` (`REGMAP`).

## PS side

`accord/driver.py` is the whole PS side: three DMA transfers per burst (base packets, frame packets, output
packets), two control registers for the producer (scheduler, slack), one for the checker (burst), the counters
both IPs keep (requests, stopping depths, plane counts, skipped frames, verdict reasons, outcomes) and the probe
of the shell. It has no call that reaches a witness, a grant or a payload row. Frame IDs count modulo 2^12 and
the epoch advances whenever they wrap, so a (frame ID, epoch) pair does not repeat for 2^28 frames.

`accord/pl.py` is a software model of the PL (the two IPs, the two queues and the payload buffer, with the
producer's frame window) that produces, word for word, the packets and the payload words of the C++ top levels,
and records every read through the read port. The driver tests and the bring-up comparison run on it.

`AccordDriver.pace()` sizes the bursts. The deadline of a frame counts from the cycle its base packet enters the
Base FIFO, and a burst enters it at once, so the k-th frame of a burst leaves after k frame intervals. The driver
takes the interval as an argument or from the probe (the time of a frame that was served alone) and splits what
it is given into bursts of which every frame is served in time: `accord.shell.frames_in_time`, two frames for an
interval of 31k cycles against `T_max` = 80k, no limit below about 11.4k.

The driver runs on four boards with the same calls:

| Board | What answers the driver | Use |
|---|---|---|
| virtual board (`accord.virtual.VirtualBoard`) | the PL model; no clock, no probe | `make demo`, `hw/ps/bringup.py --virtual`, `notebooks/relation_path.ipynb`: rehearse a session and its report on a laptop |
| simulated board (`hw/sim`, `SimBoard`) | the RTL shell with the timed models of the two IPs; DMA transfers and probe reads happen at the pins | the scenario `driver` of the co-simulation |
| the whole PL as RTL (`accord.rtl.RtlBoard`) | the shell and both IPs as generated Verilog, simulated with Verilator; every register access and every word happens at the pins | `make demo-rtl`, `hw/ps/bringup.py --rtl`, `hw/path/run.py`: cycles, and a comparison that means something |
| the overlay (`accord.driver.from_overlay`) | the hardware | `hw/ps/bringup.py --bit …`; not run in this repository |

## Building

Without the vendor tools, the design runs with open ones (Icarus Verilog and Verilator from the system;
`pip install -e ".[hw]"` for cocotb, Yosys with SymbiYosys, and Z3):

```bash
make demo              # the PS driver and the bring-up comparison on the virtual board: nothing but Python
make demo-rtl          # 24 frames through the driver on the RTL of the whole path, with the cycles of each
make hw-open           # everything below
make path              # the whole path as RTL, every scenario, against ledger/rtl_path.json
make rtl               # lint of the RTL, testbench of the deadline timer
make cosim             # the RTL shell with timed IP models, against ledger/rtl_cosim.json
make formal            # proofs of the blocks, cone check of the layers, against ledger/rtl_formal.json
make synth-estimate    # Yosys cells per block of the shell, against ledger/rtl_synth.json
make synth-path        # ... and of the whole path (ten minutes)
make hls-open          # both IPs through the open HLS tool again, compared with hw/gen (needs Bambu)
```

With Vitis HLS and Vivado (2022.2 or later) on `PATH`, or with Vivado alone and the Verilog of the open HLS tool:

```bash
hw/pl/build_overlay.sh contract.json build/overlay
hw/pl/build_overlay.sh --open-hls contract.json build/overlay
```

1. `contract/gen_contract.py` writes `accord_contract.h` and `overlay_params.tcl` from the manifest.
2. `hls/scripts/run_hls.tcl` synthesises and exports the two IPs, one project each; with `--open-hls`,
   `hls/bambu/build.py` generates their Verilog instead (or takes `hw/gen` when it was made for this contract).
3. `hw/pl/accord_overlay.tcl` builds the block design at 200 MHz for the Ultra96-V2 (xczu3eg) and implements it.
   A routed design with negative slack stops the script: no bitstream is delivered.

It writes `accord.bit`, `accord.hwh`, `timing.json` and `utilization_by_layer.rpt` (the hierarchy report from
which ownership by trust layer, as in the paper's Table 4, is read), and collects what the board needs in `board/`.

Before that, for the contract at hand:

```bash
make -C hls csim-manifest MANIFEST=contract.json                  # C simulation of kernels and top levels
make -C hls csim-manifest MANIFEST=contract.json CHECK=range      # ... with every narrowed signal checked
make -C hls csim-manifest MANIFEST=contract.json CHECK=apint AP_INCLUDE=$XILINX_HLS/include
```

On the board:

```bash
# the repository, and the folder board/ the build wrote: accord.bit, accord.hwh, contract.json, regmaps/
python hw/ps/bringup.py --bit board/accord.bit --contract board/contract.json --regmaps board/regmaps --synthetic 200
python hw/ps/bringup.py --bit board/accord.bit --contract board/contract.json --regmaps board/regmaps --frames calib.npz --n 1000
python hw/measure/run_campaign.py --bit board/accord.bit --contract board/contract.json --regmaps board/regmaps \
    --frames calib.npz --rails 5V --bursts 20 --burst-frames 64 --stratum 0 --out run0/
python -m accord.measure.reduce --frames run0/frames.npz --rails run0/rails.npz --out report.json
```

The register maps come from the driver headers Vitis HLS exports with each IP (`python -m accord.regmap <x..._hw.h>`),
or, with `--open-hls`, from the fixed layout of `hw/rtl/accord_ip_regs.v`.

`bringup.py` compares, frame by frame, the output packets of the board with those of the PL model, and at the
end every counter of both IPs. A frame the board retires at its deadline is a legitimate outcome the model
cannot predict; it must carry its base logits, is counted separately, and the model is told about it so that
its queues stay in step. A run that should count as a measurement is recorded by adding an entry to `runs` in
`ledger/measured.json`; nothing is added automatically.

## What was run, and what was not

| Piece | File | Status |
|---|---|---|
| Kernels and the two IP top levels | `hls/include`, `hls/src` | C simulation on two design points, bit for bit against the reference; with range checks; with `ap_int` word lengths |
| The two IPs and the payload buffer | `hls/tb/tb_accord.cpp`, part 3 | every golden case; packets of other frames and epochs; a producer that stops, also inside a packet; a reused frame ID; a record flood; payload rows of another frame; ungranted rows and other slots holding arbitrary words; one read per granted row; the frame window; a slot overwritten by a later frame; output bursts |
| C++ top levels against the PL model | `hls/tb/stream_dump.cpp`, `tests/test_stream.py` | identical evidence, witness, payload and output words and counters |
| **Both IPs as RTL**, with the shell and the control registers | `hw/gen/`, `hw/rtl/accord_path.v` | from Bambu, simulated with Verilator under the PS driver: 7 scenarios on each of two contracts and one at the paper's load, every visible word, flag and counter as in the reference; a hostile producer; a deadline in every phase; Yosys cell estimate. Placed and routed for a Zynq-7020 with open tools ([PYNQ_Z2.md](PYNQ_Z2.md)), **not for the ZU3EG** |
| The shell: queues, payload buffer, deadline timer, probe | `hw/rtl/` | co-simulation with timed models of the two IPs and the PS (15 recorded runs); every instance proved by k-induction at the anchor parameters; layer separation read from the netlist; Yosys cell estimate. **Not run in Vivado** |
| Control registers of the IPs, address decoder | `hw/rtl/accord_ip_regs.v`, `accord_axil_decoder.v` | proved by k-induction; used in every run of the whole path. With the shell, the DMA and the bridge, 58 injected defects caught |
| HLS script | `hls/scripts/run_hls.tcl` | run under a recording stand-in: two projects, disjoint sources, part, clock, export; **not run in Vitis HLS** |
| Block design | `hw/pl/accord_overlay.tcl` | run under a recording stand-in, with the IPs of Vitis HLS and with the generated Verilog: the two IPs and the shell, its parameters, every pin the script names, the payload buffer's two ports, the separation of the layers, the timing gate; **not run in Vivado** |
| Build script | `hw/pl/build_overlay.sh` | run with both stand-ins, including its error exits |
| PS driver | `accord/driver.py` | on the virtual board, on the simulated board (RTL shell) and on the RTL of the whole path; the receive channel ends at TLAST as an AXI DMA does |
| Bring-up comparison, measurement reduction | `hw/ps/bringup.py`, `accord/measure/` | the comparison on the PL model and on the RTL of the whole path (`--rtl`), the reduction on constructed traces; **no board run** |
| Stable Base Engine (FINN) | `accord/export/to_qonnx.py`, `accord/export/finn_build.py` | QONNX export runs and is checked; **the FINN build was not run**, and the overlay built here is the relation-path overlay, in which the PS streams base logits and lattices |

No timing or power figure and no report of the vendor tools comes from this repository. Cycle counts are those of the RTL
of the open HLS tool, in simulation; the cell counts of `ledger/rtl_synth.json` are Yosys estimates. The interface pragmas (among
them the two `bram` interfaces of the payload buffer), the IP port names the block design expects (the block
design connects the pins of the two memory interfaces one by one to the shell: `payload_Addr_A`, `payload_EN_A`,
`payload_WEN_A`, `payload_Din_A`, `payload_Dout_A`), the inference of the shell's stream and AXI4-Lite
interfaces from its port names, and the DMA settings are written to the tools' documented behaviour and have to
be confirmed in the first real build. The read port is enabled by the checker IP's own control logic. In every run on the
RTL its reads are the granted rows and no others; as a property for all runs this belongs to the proofs on generated RTL.
The paper's post-HLS proofs (SVA with PDR and BMC on generated RTL) and its board campaigns are not reproduced.

## Trust assumptions and their hardware counterpart

* **A2, grant wire.** In the IP the grant goes from the checker function to the Graph Commit Table and has no
  port. In the C++ kernels a grant also carries a keyed tag, so that the testbench can try forged and replayed
  grants on the gate class directly; the tag stands for the wire and is not a cryptographic design.
* **A5, canonical evidence.** The checker trusts the score words of the evidence packet and the payload rows it
  reads as the frozen trunk's output for the current frame; it cannot re-derive them. The trunk sits in the
  producer IP. What the checker IP enforces is format and currency: an evidence packet of the right length with
  the frame ID and epoch of the frame being served and every word inside q10; a payload row with the frame ID,
  epoch and owner it must have and a valid CRC.
* **A3, faults.** `fault_in` is the escalation input of an external fault monitor; the block design ties it low.
  A reused frame ID is treated as a fault and fails closed.
* **A4, envelope.** The stall bounds of the paper's Table 4 (AXI ≤ 256 cycles, bank conflict ≤ 4, output
  arbitration ≤ 2) are assumptions of its retirement proof. They are recorded in `accord/config.py` and are not
  enforced by logic here. The payload buffer has one write port and one read port and serves one row at a
  time, so a read waits for no other access. A PS that reads output packets too slowly lets frames age in the
  Base FIFO; such frames retire their base logits with `DeadlineOK` false, which is the fail-closed outcome.
