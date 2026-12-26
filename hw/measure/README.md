# The energy of a frame, measured from outside

The energy values of the paper are measured externally, on the supply rails. They are not the estimate of a tool, and they are not added up from counters in the design.
The paper has one sentence for it (Sec. 7, "Measurement"): energy is "integrated over matched marked rails after idle subtraction",

    E_frame = ∫ (P_boundary − P_idle) dt        EDP99 = mean(E_frame) · T99

and it holds the counters of the design against the rails, not the other way round: slope 0.998, MAPE 0.6 %, R² 0.999.

This folder takes the same measurement for the design of this repository. Two words of that sentence are read as follows:

* **marked**: two lines from the design run into the instrument, next to voltage and current. They say which part of the trace belongs to which frame.
* **matched**: designs that are compared are measured on the same rails. The tool refuses any other comparison.

The sentence names rails; that they were measured from outside is added here. Which instrument it was, and which rails, is not printed. The set-up below is one that fits the
sentence, not a description of the authors' bench. Nobody has measured the design of this repository yet, and no number on this page is a measurement.

![The bench, what the instrument records, and what becomes of it](../../docs/figures/energy_measurement.svg)

## The set-up

You need an Ultra96-V2 with the overlay, and an instrument that samples two analog and two digital lines **in one time base**: an oscilloscope with digital inputs and a
current probe, a power analyser with digital inputs, or a data logger with a shunt and its amplifier.

**The rail.** The board makes all its voltages [from one supply of 12 V](https://www.avnet.com/wps/portal/apac/products/product-highlights/ultra96-v2-board/). That input is the rail you reach without changing the board: put a shunt into its line or
a current probe around it, and take the voltage at the board. It carries everything: the accelerator, the memory transfers, the PS that starts the DMA and waits for it, and the losses of the
regulators. Idle subtraction takes away what is there without work, so what remains is what a frame costs the whole board. To see the programmable logic alone, measure its
own rails behind the regulators. That takes a change to the board, and the tool takes any number of rails.

**The marks.** [`accord_marker.v`](../rtl/accord_marker.v) stands beside the accelerator, listens to its two streams and gives nothing back to the design. It is built in
only when you ask for it:

```bash
ACCORD_MARKER=1 make overlay            # needs Vivado; without the variable the overlay is the one it was
```

| Line | Meaning | Pin of the ZU3EG | Low-speed connector |
|---|---|---|---|
| `busy` | high from the first word of an image until the last word of its result, and as long as any frame is inside | A6 (`HD_GPIO_6`) | 29 |
| `frame` | changes with every result that has left | C7 (`HD_GPIO_13`) | 30 |
| ground | | | 1, 2, 39 or 40 |

The lines have **1.8 V**. Set the threshold of the instrument to about 0.9 V, and never drive these pins from outside. The pins are those of
[Avnet's constraints](https://community.element14.com/products/devtools/avnetboardscommunity/avnetboard-forums/f/ultra96-hardware-design/39505/using-the-fpga-on-the-ultra96-v2),
the ground pins those of [96Boards](https://iotdk.intel.com/docs/master/mraa/_96boards.html). Before you connect anything, check them against the
[hardware guide](https://community.element14.com/products/devtools/avnetboardscommunity/m/files/2164) in the edition the paper cites, which corrects the table of this connector.

That `busy` is high for as long as any frame is inside and never otherwise, and that `frame` has one edge for every result, is proved for the packets of the digits
(`hw/formal/run.py --only proofs --block marker`).

## A run

1. Let the board warm up, and start the instrument.
2. On the board, while the instrument records:

   ```bash
   sudo -E python3 hw/measure/run_campaign.py --board board --bursts 40 --burst-frames 64 \
       --idle-s 0.1 --gap-s 0.02 --stratum 0 --out run0
   ```

   It streams images in bursts, with idle time before, between and after them, and writes down which image went through in which burst. This run takes a second or two.
3. Stop the instrument and export the trace as a table, one row per sample. Then, on any computer:

   ```bash
   python3 -m accord.measure.external --trace trace.csv --time TIME --rail "12V=CH1,CH2" \
       --busy D0 --frame D1 --run run0
   python3 -m accord.measure.reduce --run run0 --out report.json
   ```

`--rail` names a rail and its columns for voltage and current, or one column for the power; repeat it for more rails. Columns go by the names in the header or by number,
and take a factor: `"12V=CH1,CH2*20"` for a shunt with an amplifier that gives 1 V for 20 A, `--time "TIME*1e-3"` for milliseconds. Decimal commas are understood.

The report has the mean energy of a frame, the p99 latency and EDP99, with 95 % intervals from whole bursts drawn again within each temperature. Several runs make one report,
`--run run0 --run run1 …`; `--stratum` numbers the temperatures. The paper's campaigns had 8 boards with 1,280 bursts and 10 boards with 1,600, at four temperatures each.

The latencies do not come from the trace. In a burst the next image enters long before the last one is done, so the time between two results is not the latency of a frame. The probe in the
programmable logic counts it, and `reduce` takes it from `probe.json`.

**Two designs** are compared by their reports, `python3 -m accord.measure.reduce --run run0 --against other.json`. Both have to be measured on the same rails.

## How fast, how long

* **Sampling.** Results leave this design every 0.106 ms, the paper's every 0.155 ms. 1 MS/s gives a hundred samples per frame and more, 100 kS/s gives ten to fifteen. Below ten the tool says
  that the energy of a single frame means little. The mean over a burst stays sound.
* **Length of a burst.** Capacitors and regulators stand between the chip and the 12 V input, so part of the energy arrives there after the last mark. With a time constant *τ* a burst of length
  *T* loses about the share *τ/T* of its energy: 0.7 % for 50 µs and 64 frames. Longer bursts lose less.
* **Idle time.** `P_idle` is the mean power of the same rails while `busy` is low, a millisecond away from every burst (`--settle`). The clock runs and the logic is configured, so static power and
  the clock tree are in it.
* **What is refused.** A trace whose bursts or edges do not match the notes of the board, that begins or ends in the middle of a burst, that has no idle time, or whose current has the wrong
  sign ends with a message and no report.

## Without a board

```bash
make rehearsal                            # python3 hw/measure/rehearse.py; Verilator, a minute
```

The same scripts run on the RTL of the overlay, with the marks beside it, and on the trace of an instrument that does not exist: its rail draws an invented power, so its energy is known. The
report has to give it back, and does so to a few tenths of a percent. This tests the way from the marks to the report. It says nothing about the energy of the design.

## Why not the sensors on the board

The regulators of the Ultra96-V2 measure their own output, and PYNQ can read them. `run_campaign.py --rails 5V` does that for a rough look, and its report says "sensors on the board".
It is not a measurement in the sense of the paper: a reading goes over a serial bus and through Linux while a frame is done in 0.1 ms; the processor that reads is part of the load; there are
no marks; and the power of the whole board [is not among the readings](https://discuss.pynq.io/t/best-way-to-monitor-power-consumption-on-ultra96-v2/1387), only that of the 5 V bus.

## What to write down

A run that should count goes into `runs` of [`ledger/measured.json`](../../ledger/measured.json), with what another person needs to repeat it:

| Item | For example |
|---|---|
| instrument, and the date of its calibration | maker and model |
| sensor of the current | probe or shunt, its value and accuracy |
| rails, and where they were tapped | `12V`, between supply and board |
| sampling rate and bandwidth | 1 MS/s, 100 kHz |
| board, temperature, stratum | serial number, °C |
| design | commit, digest of the contract, clock and slack from `overlay.json` |
| the report | `report.json` |

## Files

| File | What it does |
|---|---|
| `run_campaign.py` | on the board: bursts of images, idle time between them, notes for the reduction |
| `rehearse.py`, `marks.v` | the whole way on the simulated overlay, with an invented power |
| [`accord/measure/external.py`](../../accord/measure/external.py) | cuts the trace at the marks, finds `P_idle` |
| [`accord/measure/reduce.py`](../../accord/measure/reduce.py) | energy, latencies, EDP99, intervals, comparison |
| [`hw/rtl/accord_marker.v`](../rtl/accord_marker.v), [`hw/formal/marker.sby`](../formal/marker.sby) | the marks and their proof |
| [`tests/test_external_power.py`](../../tests/test_external_power.py) | constructed traces with a known energy, in several formats, and traces that have to be refused |
