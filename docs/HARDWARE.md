# Hardware

The relation path runs in the programmable logic as the paper describes it: two HLS IPs, a producer and a
checker, generated from one contract manifest, with AXI4-Stream queues and the payload buffer between them and
the PS doing DMA and control only (paper Sec. 3, Fig. 1, Fig. 3a, Sec. 7). This file describes that design as it
is in this repository, how to build it, and what has and has not been run. [CONFORMANCE.md](CONFORMANCE.md) maps
the paper's statements to the code one by one.

Nothing here has been synthesised, placed, run on a board or measured: the vendor tools and the board were not
available. What was run is C simulation of the IPs (with plain integers and with `ap_int` word lengths), RTL
simulation of the deadline timer, the build scripts under recording stand-ins for the tools, and the PS driver
over a software model of the PL.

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
  the one it is serving. When the deadline timer reports that the frame is older than `T_max`, the frame retires
  `z_B` at once and nothing more is taken.
* Payload crosses the permission boundary through one port. The payload rows stay in the payload buffer, a
  memory of the speculative layer; the checker IP holds its read port and uses it only while it replays a
  granted entry. No stream carries payload, and the PS has no port to the buffer.
* One signal runs from the trusted layer into the speculative one: the timer's count of retired frames, which
  the producer needs for its frame window. Nothing of the speculative layer drives a pin of the checker IP, the
  timer or the output path.

## Payload buffer and frame window

In the paper's Fig. 1 the payload buffer stands in the speculative layer ("q8; guarded read port"), the payload
is "read only after grant", and replay checks the "current payload; epoch, IDs, CRC". Here:

* `payload_buffer` is one dual-port block memory with `NONREUSE` = 4 frame slots of `N` rows. A row is the
  payload bytes and two tag words: CRC-16 and owner, row epoch and frame ID. The slot of a frame is its frame
  ID modulo 4.
* The producer IP writes the rows of a frame through port A before it sends anything that names the frame.
* Port B is the guarded read port. The checker IP reads through it in one place, the replay loop over the
  entries of the Graph Commit Table: one read per granted row and frame. The row is copied, then its frame ID,
  epoch, owner and CRC are checked, and the copy that was checked is the one the messages use. The checker IP
  counts these reads (`rows`), so the board shows how many rows crossed the boundary.
* A slot is used again four frames later. The producer therefore takes frame `a` only when frame `a − 4` has
  left the gate: it compares its own count of frames taken with `retired`, the timer's count of output packets,
  and waits while four frames are in flight. Inside this window the producer may run ahead of the checker, and
  every frame finds its own rows.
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

`make -C hw/rtl test` simulates it with Icarus Verilog (29 checks, an unknown value counting as a failure); twelve
mutated timers are each caught by the testbench.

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

## PS side

`accord/driver.py` is the whole PS side: three DMA transfers per burst (base packets, frame packets, output
packets), two control registers for the producer (scheduler, slack), one for the checker (burst), and the
counters both IPs keep (requests, stopping depths, plane counts, verdict reasons, outcomes). It has no call that
reaches a witness, a grant or a payload row. Frame IDs count modulo 2^12 and the epoch advances whenever they
wrap, so a (frame ID, epoch) pair does not repeat for 2^28 frames.

`accord/pl.py` is a software model of the PL (the two IPs, the two queues and the payload buffer, with the
producer's frame window) that produces, word for word, the packets and the payload words of the C++ top levels,
and records every read through the read port. The driver tests and the bring-up comparison run on it.

## Building

With Vitis HLS and Vivado (2022.2 or later) on `PATH`:

```bash
hw/pl/build_overlay.sh contract.json build/overlay
```

1. `contract/gen_contract.py` writes `accord_contract.h` and `overlay_params.tcl` from the manifest.
2. `hls/scripts/run_hls.tcl` synthesises and exports the two IPs, one project each.
3. `hw/pl/accord_overlay.tcl` builds the block design at 200 MHz for the Ultra96-V2 (xczu3eg) and implements it.
   A routed design with negative slack stops the script: no bitstream is delivered.

It writes `accord.bit`, `accord.hwh`, `timing.json` and `utilization_by_layer.rpt` (the hierarchy report from
which ownership by trust layer, as in the paper's Table 4, is read).

Before that, for the contract at hand:

```bash
make -C hls csim-manifest MANIFEST=contract.json                  # C simulation of kernels and top levels
make -C hls csim-manifest MANIFEST=contract.json CHECK=range      # ... with every narrowed signal checked
make -C hls csim-manifest MANIFEST=contract.json CHECK=apint AP_INCLUDE=$XILINX_HLS/include
```

On the board:

```bash
python -m accord.regmap xaccord_producer_hw.h > regmaps/producer.json      # likewise checker.json
python hw/ps/bringup.py --bit accord.bit --contract contract.json --regmaps regmaps/ --frames calib.npz --n 1000
python hw/measure/run_campaign.py --bit accord.bit --contract contract.json --regmaps regmaps/ \
    --frames calib.npz --rails 5V --bursts 20 --burst-frames 64 --stratum 0 --out run0/
python -m accord.measure.reduce --frames run0/frames.npz --rails run0/rails.npz --out report.json
```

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
| Deadline timer | `hw/rtl/` | RTL simulation (Icarus Verilog), 12 mutants caught |
| HLS script | `hls/scripts/run_hls.tcl` | run under a recording stand-in: two projects, disjoint sources, part, clock, export; **not run in Vitis HLS** |
| Block design | `hw/pl/accord_overlay.tcl` | run under a recording stand-in: cells, queue depths, the payload buffer and its two ports, the separation of the layers, the timing gate; **not run in Vivado** |
| Build script | `hw/pl/build_overlay.sh` | run with both stand-ins, including its error exits |
| PS driver | `accord/driver.py` | on the PL model behind DMA and MMIO fakes; the receive channel ends at TLAST as an AXI DMA does |
| Bring-up comparison, measurement reduction | `hw/ps/bringup.py`, `accord/measure/` | on the PL model and on constructed traces; **no board run** |
| Stable Base Engine (FINN) | `accord/export/to_qonnx.py`, `accord/export/finn_build.py` | QONNX export runs and is checked; **the FINN build was not run**, and the overlay built here is the relation-path overlay, in which the PS streams base logits and lattices |

No synthesis report, initiation interval, resource count, timing or power figure comes from this repository.
The interface pragmas (among them the two `bram` interfaces of the payload buffer), the IP port names the block
design expects, the settings of the block memory and the DMA settings are written to the tools' documented
behaviour and have to be confirmed in the first real build. The read port is enabled by the checker IP's own
control logic; a property that it is enabled only inside replay belongs to the proofs on generated RTL. The paper's post-HLS proofs (SVA
with PDR and BMC on generated RTL) and its board campaigns are not reproduced.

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
