# hw/

The hardware side of the relation path around the two HLS IPs of `hls/`.

| Directory | Holds | Runs with |
|---|---|---|
| `rtl/` | the shell: stream queue, payload memory, deadline timer, probe, and the module that joins them; the timer's testbench | Icarus Verilog (`make rtl`) |
| `sim/` | co-simulation of the shell with cycle-level models of the two IPs and the PS; twelve scenarios | Icarus Verilog, cocotb (`make cosim`) |
| `formal/` | proofs of the shell's blocks and the cone check of its layers | Yosys, SymbiYosys, Z3 (`make formal`) |
| `synth/` | cell estimate of the shell | Yosys (`make synth-estimate`) |
| `pl/` | block design of the overlay and the build script from a contract to a bitstream | Vitis HLS, Vivado |
| `ps/` | bring-up: the board against the model, frame by frame; `--virtual` runs it without a board | PYNQ on the board; nothing for `--virtual` (`make demo`) |
| `measure/` | the energy campaign on the board | PYNQ |

[docs/HARDWARE.md](../docs/HARDWARE.md) describes the design, [docs/SIMULATION.md](../docs/SIMULATION.md) the
co-simulation and what it showed, [docs/VERIFICATION.md](../docs/VERIFICATION.md) what each check covers.
