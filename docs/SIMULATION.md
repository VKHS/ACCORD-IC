# Co-simulation of the relation path

The design is simulated with a clock in two ways. `hw/path` runs the whole path as RTL, with both IPs as Verilog from
an open HLS tool; [OPEN_HLS.md](OPEN_HLS.md) describes it, and cycle counts are to be taken from there. `hw/sim`, the
subject of this document, runs the RTL of the shell (`hw/rtl/accord_pl_shell.v`: the four stream queues, the payload
buffer, the deadline timer and the probe) under Icarus Verilog, with cycle-level models of the producer IP, the checker
IP and the PS around it.

Models have a use the generated IPs do not have: their timing can be anything. Here a producer can be slow, silent or
random, and a rule of the design can be switched off to see what it is for. This document says what is simulated and what is assumed, lists the recorded runs, and states what they showed.

```bash
pip install -e ".[hw]"              # cocotb, Yosys with SymbiYosys (YoWASP), Z3; Icarus Verilog comes from the system
make cosim                           # all scenarios, compared with ledger/rtl_cosim.json (two to three minutes)
python3 hw/sim/run.py --only smoke   # one scenario
python3 hw/sim/run.py --waves        # keep waveforms for GTKWave (build/cosim/<build>/*.fst)
```

## What is RTL and what is a model

![the co-simulation bench](figures/cosim_bench.svg)

| Part | In the bench | Source |
|---|---|---|
| Shell: queues, payload buffer, deadline timer, probe | **RTL**, the files the block design instantiates, built with the parameters of the contract | `hw/rtl/` |
| Producer IP, checker IP | **timed models**: every decision from the integer reference, every word a handshake or a memory access at the pins of the shell | `hw/sim/bench.py`, `accord/pl.py` |
| PS: two DMA send channels, one receive channel, AXI4-Lite master | **model** at the pins, driven by a scenario or by `accord/driver.py` itself | `hw/sim/bench.py` |

The two IP models take their decisions from `accord.pl`: `ProducerIP`, and `CheckerIP.steps`, a generator that
yields what the checker IP asks of its surroundings (a look at the timer, at the two streams, a payload row) and
continues with the answer. Driven without a clock this generator is the PL model the
tests compare word for word with the C++ top levels (`tests/test_stream.py`); driven cycle by cycle against the
RTL it is the timed checker. The decisions of the co-simulation are therefore the decisions of the C++ sources,
by way of the reference.

## The timing is an assumption

`bench.Timing` collects every cycle count the IP models add between words:

| Quantity | Value in the recorded runs | Origin |
|---|---|---|
| a stream word, a payload word | 1 cycle | the bench |
| integer trunk, per frame | 2,048 cycles (one per lattice entry) | assumed |
| a residual plane fetched by the producer | 1 cycle | `cost_plane` of the contract |
| a witness record checked | 4 cycles | `cost_checker` |
| a replayed row, after its 8 words are read | 2 cycles | `cost_replay` |
| messages, shadow state and Commit | 8 cycles | `cost_commit` |

None of this is an HLS report or a measurement, and no cycle count below says how fast the hardware is. With
these values a frame takes about 3.1k cycles; the generated IPs take 19k to 43k, depending on what is requested, and the
paper reports an initiation interval of 31.0k cycles for its design, which includes the Stable Base Engine. The runs are not there for these numbers. They show what the shell
does with the handshakes it is given, and what the protocol does when something is late, missing or wrong, and
neither may depend on the timing. The scenario `jitter` tests that: with random delays at every step of both
IPs, random gaps in every stream and a PS that stalls at random, 48 frames give the results they give without a
clock.

## The recorded runs

`ledger/rtl_cosim.json` holds what each run observed; `hw/sim/run.py --check` reruns them and compares every
number (the runs are deterministic, the random ones seeded). Frames are seeded synthetic frames on the test
contract (the anchor sizes); they exercise the protocol and say nothing about accuracy. There are fifteen runs:
twelve scenarios on the anchor shell, one of them again on a build without the guard band, and two again on a
shell built for the second design point (another contract with other packet and queue sizes).

| Scenario | What happens | Result |
|---|---|---|
| `smoke` | 24 frames in three bursts of 8 | 23 commit, 1 exits; output packets, all counters of both IPs, the rows read through port B (234) and the 512 words of the payload memory equal the untimed reference |
| `jitter` | 48 frames in bursts of random length, random timing everywhere | 44 commit, 4 exit; output packets, counters, rows and memory equal the untimed reference |
| `smoke`, `jitter` on the second design point | the same scenarios with the other contract and its shell | 21 of 24 and 40 of 48 commit, the others exit; both equal their reference |
| `backpressure` | 12 frames; the PS takes no output word for 40,000 cycles, then every second one | the output queue fills (65 words), the producer stops at its frame window (4 frames), the evidence queue reaches 771 of 2,049 words; all 12 frames commit and equal the reference |
| `deadline` | 4 frames, one per transfer; the trunk of frame 1 takes 90,000 cycles too long | frame 1 retires its base logits 77,981 cycles after it entered, with DeadlineOK false; its 13 late packets are dropped by frame ID; frames 2 and 3 commit |
| `silent_producer` | the producer takes nothing | 3 frames retire their base logits at 77,981 to 78,005 cycles; the base stream never waits |
| `payload_fault` | one bit flips in the memory: in a granted row of frame 1, in a row nobody was granted of frame 2 | frame 1: ReplayOK false, base logits; frame 2 commits unchanged, its flipped row is never read |
| `forged_witness` | the first record of a frame names another neighbour, with a digest that fits | the checker refuses it (`closure`); the frame commits without that destination, as the reference does |
| `guard` | a frame delayed until its last look at the timer is the latest that passes | with the guard band it retires 2,020 cycles before `T_max`; in a build without it, 12 cycles after `T_max`, and commits all the same |
| `driver` | `accord/driver.py`, unmodified, serves two bursts of 6 on the simulated board | 11 commit, 1 exits; results and every counter equal the virtual board; the probe is read through the driver |
| `overload` | 8 frames at once and 2 more at cycle 130,000, with models that need 31.0k cycles per frame | frames 0 and 1 commit; frames 2 to 7 retire their base logits at their deadlines; the producer skips the four that have left before it comes to them, and frames 8 and 9 commit |
| `overload_no_skip` | the same with a producer without that rule (a what-if of the model) | frames 0 and 1 commit, the other eight retire their base logits |
| `paced` | the same load through the PS driver, which serves one frame alone, reads its time from the probe and sizes its bursts | bursts of 2; all 11 frames commit, the slowest after 62,190 cycles |

In every run the bench also checks what must hold whatever happens: port B never reads a word port A writes in
the same cycle; no queue holds more than it can; the producer is never more than four frames ahead of
retirement; the timer never runs out of counters; and the probe's registers equal an independent count at the
pins of the shell (words in less words out per queue, payload words written and read, the age of every frame at
retirement with its histogram).

## What the runs showed

![frames through the shell](figures/cosim_frames.svg)

**The producer sets the pace, the queues stay nearly empty.** The checker takes evidence and witness words as
they arrive, so the evidence queue holds two words and the witness queue eight at most in normal operation. The
queues fill when retirement stops, not when the producer is fast.

![backpressure](figures/cosim_backpressure.svg)

**Backpressure ends at the frame window.** When the PS stops taking output packets, the output queue fills, the
checker waits with its output packet, the count of retired frames stops, and the producer stops four frames
later. The evidence queue then holds three packets; it is sized for four. Nothing is lost, and the frames come
out as the reference computes them.

![deadline](figures/cosim_deadline.svg)

**A late producer costs one frame its relation path, and nothing else.** The frame retires its base logits as
soon as the timer expires; what the producer sends for it afterwards is dropped by frame ID while the next
frame is served, and that frame commits. With the producer silent, every frame retires at its deadline and the
base stream never waits: the base path does not depend on the producer, which the cone check of
[VERIFICATION.md](VERIFICATION.md) shows for every possible behaviour, not only for this run.

**The deadline needs a guard band.** The checker looks at the timer between any two pieces of its work and for the last
time in the Commit itself. A deadline that passes just after a look is noticed at the next one, and then the output
packet has still to be written. In a build of the shell in which the timer expires at `T_max` exactly, a frame that
passes its last look on cycle 80,000 retires 12 cycles after `T_max`, the time of the output packet. The shell therefore
lets the timer expire `T_GUARD` cycles early. How early is not a question for a model: it depends on the longest piece
of work of the real checker IP, and on the frames that wait behind a late one. `accord.shell.guard` bounds it from the
loops of the source (2,032 cycles for the anchor), and [OPEN_HLS.md](OPEN_HLS.md) measures it on the generated RTL.

![overload](figures/cosim_overload.svg)

**Under overload the design degrades to the base classifier frame by frame, and it recovers.** A frame's
deadline counts from the cycle its base packet enters the Base FIFO. If frames arrive faster than the PL serves
them, those that have waited too long retire their base logits, which takes a few cycles each, so the queue of
base packets drains. The producer used not to know: it went on computing, in order, for frames that had retired,
and frames that arrived meanwhile were late before it reached them. Panel (a) shows this producer, which now
exists in the model only: the second burst is lost as well. The producer already reads the count of retired
frames for its frame window, and the same count tells it that the frame at its port has left the gate: more
frames have retired than it has taken. The producer IP now takes the packet of such a frame and computes nothing
(panel b; `hls/src/accord_producer_top.cpp`, counter `skipped`). It is back in step after one packet per frame it
was behind, and the second burst is served.

**The PS can avoid the overload altogether.** A burst enters the Base FIFO as fast as the DMA sends it, so the
k-th frame of a burst leaves after k frame intervals, all of which count against its deadline. With an interval
of 31k cycles and a deadline of 80k, only the first two frames of a burst are served in time.
`AccordDriver.pace()` therefore reads the frame interval from the probe, after one frame that was served alone,
and splits the frames it is given into bursts that fit (`accord.shell.frames_in_time`): two here, and no limit
when seven intervals, the most frames that can be in the system, fit into the deadline. The frames then wait in
the memory of the PS, where no deadline runs, and all of them commit (panel c). In the paper's full system the
Stable Base Engine delivers the frames at its own interval, so this concerns the relation-path overlay, in which
the PS streams them.

## The probe

The probe (`hw/rtl/accord_probe.v`) lets the PS read, on the board, the quantities these runs record: frames
retired and in the system, how often the timer expired, the time the last and the slowest frame spent in the
system with a histogram over all frames, the words written to and read from the payload buffer, and the
occupancy of each queue, now and at its highest. `AccordDriver.probe()` returns them as a dict; the register map
is in [HARDWARE.md](HARDWARE.md). The paper reports the same kind of numbers for its design (queue depth and
maximum occupancy in its Fig. 1, latency against `T_max` in its Table 4), so a board run of this overlay can be
put next to them directly.

## Limits

* The timing of the two IPs is assumed here. For cycles, and for the behaviour of the generated IPs themselves, see
  [OPEN_HLS.md](OPEN_HLS.md).
* The DMA and the AXI interconnect of the block design are not simulated; the PS model drives the pins of the
  shell.
* One clock, no resets during a run, no clock-domain crossing: the shell has none.
* Synthetic frames on two contracts made for the tests. A trained contract changes what is requested and
  granted, not what the shell does with it.
