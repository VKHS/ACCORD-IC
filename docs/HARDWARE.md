# Hardware flow

Nothing in this repository has been synthesised, placed, run on a board or measured. This file lists what is
here for the hardware side, what is missing, the order in which the pieces are meant to be used, and where the
model's trust assumptions need a hardware counterpart.

GNNACC, the separate graph-layer accelerator in `gnnacc/`, has its own overlay flow, with a timing check, in
`gnnacc/ultra96_overlay/` (see `gnnacc/README.md`); this file is about the ACCORD-IC blocks.

## The three IPs

The paper's system (Fig. 1) has a Stable Base Engine in the PL (FINN, 0.84M dense-equivalent parameters), and
three blocks for the relation transaction: an untrusted sidecar, an independent checker and a trusted gate. The
target is the Ultra96-V2 (Zynq UltraScale+ ZU3EG, 200 MHz). `hls/` holds the three blocks as Vitis HLS C++17
top levels in separate translation units (`hls/include/accord_top.h`):

| IP | Entry point | One call |
|---|---|---|
| Sidecar (untrusted) | `accord_sidecar_top(ev, dest, r_req, slack, scheduler, rescue_ok, witness, stats)` | CA-ARCS for one destination: evidence to witness |
| Checker | `accord_checker_top(cmd, frame, epoch, zB, fault, ev, w, verdict)` | `CK_BEGIN` resets the frame state; `CK_CHECK` checks one witness against the evidence and gives a verdict, with a grant only if accepted |
| Gate (trusted) | `accord_gate_top(cmd, frame, epoch, grant, zB, ev, cycles, checker_fault, allocated, outcome)` | `GT_BEGIN` resets the GCT; `GT_ALLOCATE` takes one grant; `GT_COMMIT` forms the visible result once. The requested degrees are derived from `zB` inside the gate |

Record pointers (evidence, witness, grant, verdict, outcome, statistics) are AXI4 master ports on one bundle;
the PS writes their base addresses into AXI4-Lite registers, and the scalars and `zB` are AXI4-Lite as well. The
record layouts are defined in C++ (`accord_types.h`, `accord_gate.h`) and mirrored by `accord/hwlayout.py`.
The checker and the gate keep their state in `static` objects, which Vitis HLS accepts, but this has not been
synthesised.

![the three IPs](figures/hw_ips.svg)

![record layouts](figures/record_layouts.svg)

*The three IP top levels with their ports, and the byte layout of the records they exchange
(`accord.hwlayout.describe()` prints the same offsets).*

## What the repository has for the board

| Piece | File | Status |
|---|---|---|
| Kernels with interface pragmas | `hls/src/accord_*_top.cpp` | C simulation only |
| Vitis HLS script (csim, csynth, cosim, export; one project per IP) | `hls/scripts/run_hls.tcl` | not run |
| Register maps from the generated `x<ip>_hw.h` headers; register-call protocol | `accord/regmap.py` | tested on a fake MMIO |
| Record layouts and conversion | `accord/hwlayout.py` | offsets checked against the host C++ compiler |
| `Engine` over the three IPs through PYNQ | `accord/pynq_engine.py` | tested on a software model of the IPs |
| Frame driver (admission, sidecar, check, allocate, commit) | `accord/driver.py` | equal to the reference pipeline |
| Hardware-in-the-loop equivalence check | `hw/ps/bringup.py` | not run (no board) |
| Burst energy campaign | `hw/measure/run_campaign.py` | not run (no board) |
| Reduction of board records to energy, latency tails, retirement | `accord/measure/` | tested on constructed traces |

## What is missing

* **Synthesis results.** No csynth report exists: no initiation interval, latency, resource or timing figure.
* **Vivado block design and bitstream.** Connecting the FINN base engine, the three IPs, DMA, interconnect, the
  200 MHz clock and the PS is not scripted, because it could not be checked here.
* **The evidence producer and its boundary.** In the paper the integer trunk produces the q10 words, the q8
  payloads and their replay metadata from the lattice `H`, and assumption A5 says that what the checker
  consumes is what the frozen trunk produced for the current frame; the checker does not re-derive it. Here the
  C++ trunk kernel (`accord_trunk.h`) is C-simulated against the reference but has no IP wrapper, and in
  bring-up the evidence is computed in software (`accord.evidence.trunk`). How the A5 boundary is realised in
  hardware is not specified in the paper and not built here.
* **PL counters and sequencing.** The frame sequencer, the deadline counter for the gate, issue and retire
  records, and counter-based energy estimates are not specified in the paper and not built here.
* **A fast rail sensor.** `run_campaign.py` reads the selected rails through the board's sensors, whose polling
  rate is limited.

## Order of use

With a trained model and the tools:

1. Train and export (README) to `contract.json`.
2. `python contract/gen_contract.py --manifest contract.json --out <dir>/accord_contract.h`.
3. C simulation for that contract:
   `make -C hls csim-manifest MANIFEST=contract.json`. The suite was tuned on the two built-in contracts; read
   `build/golden_manifest_stats.json` to see which frame classes the trained contract actually exercises
   (for example, the tie frames give exact ties only if the contract's biases for the tie-group tokens coincide).
4. `vitis_hls -f hls/scripts/run_hls.tcl -tclargs <dir> build/golden_manifest.txt csim csynth export`. Flow
   options differ between Vitis releases; adjust the script. Check the reports for the initiation interval,
   resources and timing, and that the generated interfaces are the ones described above.
5. Build the block design and bitstream.
6. Register maps, one per IP:
   `python -m accord.regmap xaccord_sidecar_top_hw.h > regmaps/sidecar.json`, and likewise `checker.json`
   and `gate.json`.
7. Compare the record offsets and sizes in the generated driver headers with
   `accord.hwlayout.describe(accord.hwlayout.dtypes()["Evidence"])` and the other records. The generated
   headers and the synthesised interface are the authority; the tests compare against the host compiler's
   layout, which may differ from the one the HLS flow produces.
8. Equivalence on the board:
   `python hw/ps/bringup.py --bit accord.bit --contract contract.json --regmaps regmaps/ --frames calib.npz --n 1000 --out bringup.json`.
   It drives the same frames through the IPs and through the reference driver and compares the visible logits,
   requested and committed degrees, committed sets and the checker's reasons. The exit status is 1 on any
   difference.
9. Measurement:
   `python hw/measure/run_campaign.py --bit accord.bit --contract contract.json --regmaps regmaps/ --frames calib.npz --rails 5V --bursts 20 --burst-frames 50 --stratum 0 --out run0/`,
   then `python -m accord.measure.reduce --frames run0/frames.npz --rails run0/rails.npz --out report.json`.
   A run that should count as a measurement is recorded by adding an entry to `runs` in `ledger/measured.json`
   (date, board, bitstream, contract digest, the report). Nothing is added automatically.

## Where the model's assumptions need a hardware counterpart

* **Gate cycle count.** `DeadlineOK` compares a cycle count with `T_max`. In the C model and in
  `PynqEngine` that count is an argument of the gate (the contract's functional model unless a callable reading
  a PL timer is supplied), so a driver that supplies it could defeat the check. In hardware the count must come
  from a counter the gate owns and the PS cannot write.
* **Checker fault flag and evidence.** `fault` and `checker_fault` are inputs in the model; the evidence the
  gate reads for replay is whatever is in memory at the address it is given. Assumptions A3 and A5 are what
  make these sound; their implementation is outside this repository.
* **Grant token.** The tag is a keyed hash whose key is a constant in `accord_checker.cpp`, and a test checks
  that no other source holds it. It models the checker being the only block wired to the allocate port (A2). It
  is not a cryptographic design and not a netlist-level isolation argument; in the paper that property is
  proved on generated RTL.
* **Host latency.** The Python driver adds milliseconds per frame, far above the paper's reported tail
  latencies. Use it for bring-up and for comparisons made under identical conditions, not for latency figures;
  the paper's measurements need a PL-driven frame sequence.
* **Proofs.** The SVA properties with PDR and BMC and the queue, service and arrival proofs of Theorem 2 need
  RTL and the system's arrival model. They are not reproduced; `docs/VERIFICATION.md` shows which statements are
  checked at the model level.
