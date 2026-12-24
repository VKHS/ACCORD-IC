# The overlay for a PYNQ-Z2, in open RTL and with open tools

The paper's board is the Ultra96-V2, and its block design ([HARDWARE.md](HARDWARE.md)) needs Vivado and two DMA cores of the
vendor. This overlay needs neither. Everything in the programmable logic of the Zynq-7020 is Verilog of this repository: the
two IPs from the open HLS flow, the shell between them, a DMA, and the bridge from the processor's port to the registers. The
only vendor primitives are the processor itself and a clock buffer. The whole design runs in a simulator from port to port, and
Yosys with [openXC7](https://github.com/openXC7) takes it to a bitstream.

![the overlay from the processor's ports to the relation path](figures/zynq_overlay.svg)

```bash
python3 hw/pynq_z2/run.py                                              # the overlay at work, no board needed (Verilator)
python3 hw/ps/bringup.py --zynq --test-contract --synthetic 24         # the bring-up script of the board, on the same RTL
python3 hw/pynq_z2/build.py                                            # synthesis, place and route, bitstream
```

## What is in it

| Module | What it does |
|---|---|
| `hw/pynq_z2/accord_pynq_z2.v` | the top level: `PS7`, the clock buffer, the reset, four LEDs |
| `hw/rtl/accord_zynq.v` | the programmable logic from port to port, without a vendor primitive: this is what is simulated |
| `hw/rtl/accord_gp_bridge.v` | AXI3 of `M_AXI_GP0` on one side, the register blocks on the other; a burst becomes one access per word, an address beside the blocks is answered with DECERR |
| `hw/rtl/accord_dma.v` | two read channels and a write channel on `S_AXI_HP0`, with the registers of the AXI DMA in direct register mode |
| `hw/rtl/accord_dma_mm2s.v`, `accord_dma_s2mm.v` | one channel each: any word address, any number of words, bursts of up to 16 beats of 64 bits |
| `hw/rtl/accord_path.v` | the relation path of [OPEN_HLS.md](OPEN_HLS.md), unchanged |

**The base path stays free up to the memory.** In the paper the base logits are never stalled by the sidecar. Here base packets
and frame packets share one memory port, so the DMA has to keep the promise: base packets are asked for first, and a channel asks
only for what its own queue can take. No beat ever waits on the read port, and a producer that takes nothing holds up nobody.
The proof of the read channel states this, and the scenario `stalled` shows it.

**A write burst is announced when it is complete.** All its beats are in the queue by then, so the path cannot hold up the write
port either.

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
that the memory port is 64 bits wide.

## What the simulation showed

`hw/pynq_z2/run.py` puts a model of the processor's ports around the RTL (`hw/pynq_z2/model.cpp`): a register master, and a
memory that answers late, with pauses, and mixes the answers of the two read channels. The model checks the AXI3 rules on every
cycle. The results are in `ledger/zynq_overlay.json`, and a rerun gives every number again.

| Scenario | What happens | Result |
|---|---|---|
| `smoke` | 24 frames, one at a time | every word, flag and counter equals the integer reference; a frame with relation work spends 33,793 cycles in the path (median) and takes 34,087 from the driver's call to the last word in memory |
| `memory` | the same with a quick, an ordinary and a slow memory | the same results; 36,816, 36,916 and 38,661 cycles per frame (median) |
| `stalled` | nobody starts the producer IP | the base packets are in after 133 cycles; three frames leave with their base logits at the deadline; the frame channel still waits |
| `copy` | the DMA with its streams joined copies memory | 400 copies of 25,988 words at random addresses and lengths: no wrong byte, none beside a transfer touched; 4,096 words in 5,516 cycles |

So the way through registers, DMA and memory costs a frame about 300 cycles, one per cent of its time in the path.

The two DMA channels and the bridge are proved by induction for every input the protocol allows (`hw/formal`): bursts AXI3
allows, every word once and at its place, no word beyond a buffer, requests that keep still until they are taken, one answer per
beat. Ten defects put into them are each found by the proofs. The registers of the DMA and the choice between its read channels
are covered by the simulation.

## Building the bitstream

`hw/pynq_z2/build.py` runs Yosys, nextpnr-xilinx, `fasm2frames` and `xc7frames2bit`. The tools come as archives from
[YosysHQ/oss-cad-suite-build](https://github.com/YosysHQ/oss-cad-suite-build/releases) and
[openXC7/distribution](https://github.com/openXC7/distribution/releases); unpack them, put the first one's `bin` on the path and
set `OPENXC7` to the folder of the second. For another contract, add `--contract my.json --gen build/bambu/my/verilog`.

Synthesis takes ten minutes and place and route hours, because the design fills more than half of the device. The workflow
[pynq-z2.yml](../.github/workflows/pynq-z2.yml) does both on GitHub, for two seeds and with both routers of the tool, and keeps the results as artifacts.

| Cells after synthesis | LUT | LUT as memory | flip-flops | block RAM | DSP |
|---|---|---|---|---|---|
| producer IP | 12,399 | 83 | 8,886 | 13 | 38 |
| checker IP | 14,851 | 132 | 9,742 | 22 | 33 |
| shell | 754 | 30 | 611 | 3.5 | 0 |
| DMA | 881 | 33 | 748 | 0 | 0 |
| bridge and decoder | 207 | 0 | 105 | 0 | 0 |

## Limits

* Not run on a board by this repository.
* The clock is slower than the 200 MHz of the Ultra96-V2. The deadline is counted in cycles (80,000), so it gets longer with the
  clock's period; a contract with another `t_max` changes it.
* The IPs keep state through a reset ([OPEN_HLS.md](OPEN_HLS.md#limits)): to start over, load the bitstream again.
* The DMA has no interrupts and no scatter-gather. The driver looks at the status register.
