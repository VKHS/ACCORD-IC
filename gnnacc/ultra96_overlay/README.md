# Ultra96(-V2) PYNQ overlay for GNNACC

`build_overlay.sh <Q>` turns the HLS IP of one quantisation width into the files PYNQ loads.
The block design and its address map are drawn in `../docs/ARCHITECTURE.md` (SoC figure).

![overlay build](../docs/figures/build_flow.svg)

*The build of one Q: HLS IP when needed, block design and implementation, the timing gate that stops before the
bitstream when WNS or WHS is negative, and the handoff to the board.*

```bash
source /tools/Xilinx/Vivado/<version>/settings64.sh     # vivado and v++ on PATH
bash gnnacc/ultra96_overlay/build_overlay.sh 8           # or: QS="1 2 4 8" bash .../build_overlay_all.sh
```

| Step | What happens | Stops with an error when |
|---|---|---|
| HLS IP | `v++ -c --mode hls --config hls_config_sweep_q<Q>.cfg --work_dir hls/gnnacc_q<Q>`, only when `hls/gnnacc_q<Q>/hls/impl/ip` is missing or `REBUILD_HLS=1` | no `component.xml` is packaged |
| board files | `ensure_board_files.sh` clones Avnet's board definitions once | no Ultra96 board_part |
| block design | PS with the Ultra96-V2 preset; `M_AXI_HPM0_FPD → sc_ctrl → s_axi_control`; the IP's six `m_axi_gmem*` → `sc_ddr` (6×1 SmartConnect) → `S_AXI_HPC0_FPD`; `pl_clk0` = 100 MHz for everything; `pl_resetn0 → NOT → proc_sys_reset` (ext reset active high, set and read back) | a port is missing, the reset polarity is wrong |
| implementation | synthesis, place, route, bitstream (`GNNACC_JOBS` parallel jobs) | a run fails |
| timing gate | `timing_summary.rpt`, `utilization.rpt`, `timing.json` (WNS/TNS/WHS/THS, clocks, tool version) | setup or hold slack < 0, unless `GNNACC_ALLOW_TIMING_FAIL=1` (no `.bit` is written then) |
| outputs | `gnnacc_q<Q>.bit`, `.xsa` (bit included), `.hwh` copied from the block design's `hw_handoff` | — |
| checks | `.bit` not empty; `tools/inspect_hwh.py`: the `.hwh` has a processing system and an address range for `gnnacc_0`; otherwise the top-level `.hwh` is extracted from the `.xsa` (`extract_from_xsa.sh`) and checked again | no usable `.hwh` |

Outputs: `overlay_out_q<Q>/` with the three files above, the reports, `vivado.log` and the
Vivado project `vivado_gnnacc_q<Q>/`. Files of an earlier build are removed when a build starts,
so a failed build never leaves a stale bitstream next to a new handoff.

## Why the timing gate

`write_bitstream` also completes for a routed design with negative slack. Such a bitstream can
load and run and still compute wrong values, intermittently, depending on temperature and
voltage. The earlier flow had no check; this one refuses to deliver it and records the slack in
`timing.json` either way. The PL clock (100 MHz here) must match the `clock=` the IP was
scheduled for (10 ns in the HLS configs); `GNNACC_PL_MHZ` changes the PS clock only.

## The `.hwh` that PYNQ needs

PYNQ reads the processing system and the address map of every IP from the `.hwh` with the
`.bit`'s basename. A SmartConnect sub-design handoff (`design_1_sc_ctrl_0.hwh`, …) has no
processing system and makes `Overlay()` fail with `IndexError: list index out of range`; a
handoff where `s_axi_control` has no address range loads, but `ip_dict` then shows only `'ps'`.
`python3 ../tools/inspect_hwh.py overlay_out_q8/gnnacc_q8.hwh` checks both on any PC
(exit status 0 = usable).

## Copy to the board

```bash
bash gnnacc/tools/scp_overlay_and_driver_to_ultra96.sh gnnacc/ultra96_overlay/overlay_out_q8 \
    xilinx@192.168.3.1 /home/xilinx/jupyter_notebooks/gnnacc_q8
```

Copies the `.bit`/`.hwh` pair (refusing a `.bit` without its `.hwh`), the timing summary and the
host-side files of `../pynq`. Then run `gnnacc_ultra96_sanity.ipynb` on the board. If `ip_dict`
still shows only `'ps'` after replacing an overlay, remove PYNQ's cache: `rm -rf ~/.cache/pynq`.

## Design choices worth knowing

* **One DDR port.** All six AXI masters share `S_AXI_HPC0_FPD` through one SmartConnect. The
  kernel's loops run one after another and each moves at most one element per clock (1–4 bytes
  at 100 MHz) against the port's 16 bytes per clock, so the shared port is not the limit of this
  kernel. All seven PS slave ports are enabled (robust across board presets); one is used.
* **No cache coherence through the port.** The driver flushes every buffer before the start and
  invalidates the outputs after `ap_done`, so the design does not rely on HPC coherency.
* **100 MHz.** The IP was scheduled at 10 ns with 20 % clock uncertainty. The ACCORD-IC blocks
  in this repository's top-level `hls/` target 200 MHz on the same board (`docs/HARDWARE.md`);
  GNNACC is a separate IP with its own overlay and clock.
