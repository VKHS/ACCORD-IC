# The overlay for a PYNQ-Z2, in open RTL and with open tools

The paper's board is the Ultra96-V2, and its block design ([HARDWARE.md](HARDWARE.md)) needs Vivado and two DMA cores of the
vendor. This overlay needs neither. Everything in the programmable logic of the Zynq-7020 is Verilog of this repository: the
two IPs from the open HLS flow, the shell between them, a DMA, and the bridge from the processor's port to the registers. The
only vendor primitives are the processor itself and a clock buffer. The whole design runs in a simulator from port to port.
Yosys, nextpnr and Project X-Ray take it to a bitstream, which is in [`hw/pynq_z2/overlay`](../hw/pynq_z2/overlay), and a proof
shows that the bitstream is the design.

![the overlay from the processor's ports to the relation path](figures/zynq_overlay.svg)

```bash
python3 hw/pynq_z2/run.py                                              # the overlay at work, no board needed (Verilator)
python3 hw/ps/bringup.py --zynq --test-contract --synthetic 24         # the bring-up script of the board, on the same RTL
python3 hw/ps/bringup.py --pynq-z2 hw/pynq_z2/overlay --synthetic 200  # on a PYNQ-Z2, as root
```

## What is in it

| Module | What it does |
|---|---|
| `hw/pynq_z2/accord_pynq_z2.v` | the top level: `PS7`, the clock buffer, the reset, four LEDs |
| `hw/rtl/accord_zynq.v` | the programmable logic from port to port, without a vendor primitive: this is what is simulated |
| `hw/rtl/accord_gp_bridge.v` | AXI3 of `M_AXI_GP0` on one side, the register blocks on the other; a burst becomes one access per word, an address beside the blocks is answered with DECERR |
| `hw/rtl/accord_dma.v` | two read channels and a write channel on `S_AXI_HP3`, with the registers of the AXI DMA in direct register mode |
| `hw/rtl/accord_dma_mm2s.v`, `accord_dma_s2mm.v` | one channel each: any word address, any number of words, bursts of up to 16 beats of 64 bits |
| `hw/rtl/accord_path.v` | the relation path of [OPEN_HLS.md](OPEN_HLS.md), unchanged |

**The base path stays free up to the memory.** In the paper the base logits are never stalled by the sidecar. Here base packets
and frame packets share one memory port, so the DMA has to keep the promise: base packets are asked for first, and a channel asks
only for what its own queue can take. No beat ever waits on the read port, and a producer that takes nothing holds up nobody.
The proof of the read channel states this, and the scenario `stalled` shows it.

**A write burst is announced when it is complete.** All its beats are in the queue by then, so the path cannot hold up the write
port either.

**In reset the register port takes nothing.** The processor is not in the reset of the logic. An address taken in reset would
never be answered, and the processor would wait for ever. So the bridge holds such an access until the logic is there.

**Port 3, not port 0.** The pins of `S_AXI_HP3` enter the logic right above those of `M_AXI_GP0`, and the DMA talks to both.
Those of `S_AXI_HP0` lie 25 rows of tiles further up.

### Addresses

`M_AXI_GP0` begins at `0x4000_0000`.

| Offset | Block |
|---|---|
| `0x0000` | the probe of the shell |
| `0x0100` | the producer IP |
| `0x0200` | the checker IP |
| `0x1000` | DMA, base packets from memory: control `0x00`, status `0x04`, address `0x18`, length `0x28` |
| `0x1030` | DMA, output packets to memory, the same four registers |
| `0x1100` | DMA, frame packets from memory, the same four registers |

## The PS side

`accord/zynq.py` holds what the PS does with these registers. The driver on top of it (`accord/driver.py`) is the one of every
other board.

```python
from accord.zynq import PynqZ2, SimulatedZynq

board = SimulatedZynq()                      # or, on the board: PynqZ2("hw/pynq_z2/overlay")
drv = board.driver()
drv.start()
results = drv.infer(zB, H)                   # three transfers per burst, as with the vendor's DMA
drv.probe()["last_age"]                      # cycles the last frame spent in the path
```

On the board, `PynqZ2` sets FCLK0 first, so that the logic never runs faster than it can, loads the bitstream, and makes sure
that the memory port is 64 bits wide. PYNQ takes the `.bit` file as it is. A hardware description beside it is not needed,
because the addresses are those of `accord/zynq.py`.

## What the simulation showed

`hw/pynq_z2/run.py` puts a model of the processor's ports around the RTL (`hw/pynq_z2/model.cpp`): a register master, and a
memory that answers late, with pauses, and mixes the answers of the two read channels. The model checks the AXI3 rules on every
cycle. The results are in `ledger/zynq_overlay.json`, and a rerun gives every number again.

| Scenario | What happens | Result |
|---|---|---|
| `smoke` | 24 frames, one at a time | every word, flag and counter equals the integer reference; a frame with relation work spends 33,780 cycles in the path (median) and takes 34,070 from the driver's call to the last word in memory |
| `memory` | the same with a quick, an ordinary and a slow memory | the same results; 36,816, 36,872 and 38,255 cycles per frame (median) |
| `stalled` | nobody starts the producer IP | the base packets are in after 134 cycles; three frames leave with their base logits at the deadline; the frame channel still waits |
| `copy` | the DMA with its streams joined copies memory | 400 copies of 25,988 words at random addresses and lengths: no wrong byte, none beside a transfer touched; 4,096 words in 5,558 cycles |

So the way through registers, DMA and memory costs a frame about 300 cycles, one per cent of its time in the path.

The two DMA channels and the bridge are proved by induction for every input the protocol allows (`hw/formal`): bursts AXI3
allows, every word once and at its place, no word beyond a buffer, requests that keep still until they are taken, one answer per
beat, nothing taken in reset. Eleven defects put into them are each found by the proofs. The registers of the DMA and the choice
between its read channels are covered by the simulation.

## The bitstream

![the blocks on the chip after placement](figures/floorplan.svg)

[`hw/pynq_z2/overlay`](../hw/pynq_z2/overlay) holds what the board needs: the bitstream, the contract it was made for, and
`overlay.json` with the clock, the tools and the digests of the sources and of the file.

| After place and route | |
|---|---|
| LUT sites | 31,499 of 53,200 (59 %) |
| flip-flops | 20,134 of 106,400 (19 %) |
| carry cells | 2,377 of 13,300 (18 %) |
| block RAM | 38 whole and 1 half of 140 (27 %) |
| DSP | 71 of 220 (32 %) |
| fastest clock | 45.84 MHz, with the delays Project X-Ray has measured; no hold violation |
| clock of the overlay | 41.7 MHz, the fastest the PS can make that leaves a margin of 10 % |

| Cells after synthesis | LUT | LUT as memory | flip-flops | block RAM | DSP |
|---|---|---|---|---|---|
| producer IP | 11,751 | 83 | 8,886 | 13 | 38 |
| checker IP | 13,771 | 132 | 9,742 | 22 | 33 |
| shell | 712 | 30 | 611 | 3.5 | 0 |
| DMA | 852 | 33 | 748 | 0 | 0 |
| bridge, decoder, top level | 206 | 0 | 147 | 0 | 0 |

### Is the bitstream the design?

Each step from the C++ to the bitstream is checked by something that does not depend on the step.

| Step | Check | Result |
|---|---|---|
| C++ → Verilog of the two IPs (Bambu) | the relation path under the PS driver, against the integer reference: `hw/path` | [every visible word, flag and counter equal](OPEN_HLS.md) |
| the overlay around it, in Verilog | `hw/pynq_z2/run.py`, as above | equal, whatever the memory does |
| Verilog → netlist (Yosys) | `hw/pynq_z2/run.py --netlist`: the PS driver on the LUTs, flip-flops, DSPs and block memories of the netlist | 24 frames equal in every word, and **cycle for cycle** what the RTL did |
| netlist → bitstream (nextpnr, Project X-Ray) | `hw/pynq_z2/readback.py`: the file is read back into a netlist, and an equivalence checker compares it with the synthesis | **45,056 points proved equal, 0 differ, 0 unknown** |

The points of the last step are what every flip-flop takes next, with its clock edge; every pin of a DSP and of a block memory
with their settings and contents; and the 510 pins of the processor the design uses. The first values of 15,977 registers are
compared as well, because no reset reaches the generated IPs. What happens inside a DSP, a memory or the processor is not part of
the proof, and neither is timing. A test takes a small design to a bitstream and back and changes a table, a wire and a pin of the
processor; the proof finds each.

The third step has earned its place. The first netlist did not answer its first register access. The RTL was simulated with a
reset of its own, while the top level keeps the logic in reset for 128 cycles longer, and in those cycles the bridge took an
address and lost it. That is the origin of the rule about the reset above, of its proof and of a check in the model of the
ports.

### Building it again

```bash
hw/pynq_z2/toolchain.sh                         # once, about ten minutes: the tools at the versions used here
export OPENXC7=build/toolchain                  # and Yosys on the path (oss-cad-suite)
python3 hw/pynq_z2/build.py --first-seed 9      # synthesis 6 to 9 minutes, place and route 8 to 15
cmp build/pynq_z2/overlay/accord.bit hw/pynq_z2/overlay/accord.bit
python3 hw/pynq_z2/readback.py --folder build/pynq_z2/seed_9
```

The same sources and tools give the same file, byte for byte, also on another machine. The workflow
[pynq-z2.yml](../.github/workflows/pynq-z2.yml) does all of this on GitHub whenever the hardware changes, and says whether the file is
the one in the repository. **It also runs in a fork**: switch on Actions there, change the Verilog, push, and
take the overlay of your design from the artifacts of the run. Its netlist is compared with your RTL, cycle for cycle, and its
bitstream with the netlist. Not every placement can be routed in reasonable time; the workflow can be started by hand with a list
of seeds, one job each. For another contract, give `build.py` the options `--contract my.json --gen build/bambu/my/verilog`
([OPEN_HLS.md](OPEN_HLS.md)).

### Why the tools are built from source

The release of openXC7 of 17 December 2026 does not get this design onto the chip, for three reasons.
[`toolchain.sh`](../hw/pynq_z2/toolchain.sh) therefore builds nextpnr at a later commit, with
[two small changes](../hw/pynq_z2/nextpnr-zynq.patch).

* **Multipliers with one register at the input.** The release writes no setting for them, and 41 of the 71 multipliers here have one at
  each input. The commit used has the correction
  ([openXC7/nextpnr#351](https://github.com/openXC7/nextpnr/pull/351)).
* **Logic where the processor is.** The static placer does not know that a Zynq has no slices there. It fills the area and then
  carries the logic across the chip. With one line changed, the wires got shorter by 29 % and the router, which had stood still at
  12,883 wires used twice, came to an end.
* **The pins of the processor.** For every net at the PS the router took a wire inside the processor's own tiles for the place
  where the net enters the logic, and searched where no route can be. The first pass over the same placement now takes 75 seconds
  instead of 775.

The equivalence checker that comes with nextpnr gets [a patch](../hw/pynq_z2/readback.patch) too. It built the function of a LUT in the
order of its pins, which place and route permutes, so the two sides had few nodes in common and a SAT solver had to prove whole cones
of logic. For this design it had not finished after ten minutes, when the memory was used up. With the tables in a canonical form both
sides build the same nodes, no question is left for the solver, and the comparison takes four seconds after the two netlists are read.
The other change lets the reader see a row of memory contents with a single one in it.

## Limits

* Not run on a board by this repository. `bringup.py --pynq-z2` is the first thing to do with one; it compares every frame with
  the reference and prints what the probe counted.
* The timing is that of nextpnr with the delays of Project X-Ray, not a report of the vendor's tools. The margin of 10 % is there
  for that reason.
* The clock is slower than the 200 MHz of the Ultra96-V2. The deadline is counted in cycles (80,000), so it gets longer with the
  clock's period; a contract with another `t_max` changes it.
* The IPs keep state through a reset ([OPEN_HLS.md](OPEN_HLS.md#limits)): to start over, load the bitstream again.
* The DMA has no interrupts and no scatter-gather. The driver looks at the status register.
