# The overlay for a PYNQ-Z2, ready to load

| File | |
|---|---|
| `accord.bit` | the bitstream for the XC7Z020 of the board, built with open tools from the Verilog of this repository |
| `contract.json` | the contract the logic was made for: tables, formats, limits |
| `overlay.json` | the clock, the tools and their versions, what the design uses, and the digests of the sources and of the bitstream |

On the board, as root, from a clone of this repository:

```bash
python3 hw/ps/bringup.py --pynq-z2 hw/pynq_z2/overlay --synthetic 200
```

It sets the clock, loads the bitstream, runs 200 frames, compares every word with the integer reference and prints what the probe
in the logic counted. From Python: `accord.zynq.PynqZ2("hw/pynq_z2/overlay").driver()`.

[docs/PYNQ_Z2.md](../../../docs/PYNQ_Z2.md) tells what is in it, how it is built again, and why one can say that this file is the
design. This repository has not run it on a board. If you do, please [send the report](../../../CONTRIBUTING.md), whatever it says.
