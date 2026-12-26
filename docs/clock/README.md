# Clock by clock

Twelve films show how data move through the accelerator, from the first pixel to the last word of the result. They are recordings of the Verilog: what
you see in the registers stood there, in the clock that the film shows in its upper right corner.

One handwritten 2 goes through all of them, and one of its pixels is marked yellow. You can follow it from the line memory into a neuron, from there into token
6, into a claim, past the checker and into the Commit.

## Take the clock in your hand

[`index.html`](index.html) holds the same twelve films, and there the clock is yours: stop it, step it forwards and backwards with the arrow keys, pull it along the
wave. Beside each film stand the registers it shows, with their names in the Verilog. Below them is every word that crosses a stream in the whole run,
63,732 of them, to zoom into down to a single clock.

It is one file. Open it from a clone with a double click; it needs no server and no network. On a website of your own it is there as soon as GitHub Pages
serves the folder `docs`.

<img src="page.png" width="100%" alt="The page: a list of the films, the film of the bounds stopped at clock 31,540, the clock as a wave to pull, and the sentences of the film">

The address of the page names the film and the picture at which you have stopped it, so you can show somebody a clock: `index.html#bounds@36`. And this is the whole run, all
streams between the parts, before you zoom in:

<img src="words.png" width="100%" alt="Twenty streams over 35,000 clocks: the seven stages of the base engine overlap, then claims go out, are taken, and the result leaves">

## The films

Blue is the base engine, orange the producer, green the checker. Yellow marks what to follow. The clock stands in the upper right corner, and where a film leaves clocks out or
runs faster it says so. The line at the bottom is the length of the film, with a mark where the sentence above it changes.

| | Film | What it shows |
|---|---|---|
| 1 | [One digit, 35,174 clocks](#1-one-digit-35174-clocks) | the whole way, in half a minute |
| 2 | [Four lines of memory](#2-four-lines-of-memory) | how a stream of pixels becomes windows |
| 3 | [Two wires and a queue](#3-two-wires-and-a-queue) | how stages of different speed work together |
| 4 | [One neuron](#4-one-neuron) | a word moves on by one register in every clock |
| 5 | [Ten classes, 128 votes](#5-ten-classes-128-votes) | the classifier, and the question whether that is enough |
| 6 | [A token becomes q, k and a payload](#6-a-token-becomes-q-k-and-a-payload) | 32 products in every clock |
| 7 | [Which two of fifteen?](#7-which-two-of-fifteen) | certain with 6 of 10 bits, and one bit more where it is close |
| 8 | [A claim is checked](#8-a-claim-is-checked) | eight words cross from the fast side to the trusted side |
| 9 | [A claim with a lie in it](#9-a-claim-with-a-lie-in-it) | the same claim with one neighbour exchanged |
| 10 | [One Commit](#10-one-commit) | sixteen messages, five conditions, one moment |
| 11 | [Six digits in one pipeline](#11-six-digits-in-one-pipeline) | why a new image begins before the last one is done |
| 12 | [What if nobody answers?](#12-what-if-nobody-answers) | the deadline, with a producer that never starts |

A thirteenth shows [one tile of GNNACC](../../gnnacc/docs/ARCHITECTURE.md#27-tiling), the other accelerator of this repository, at work on the tokens and neighbours of the same 2. It is drawn from the
model of its kernel and not from Verilog, so it counts steps instead of clocks.

### 1. One digit, 35,174 clocks

<img src="journey.svg" width="100%" alt="A handwritten 2 goes through seven stages of the base engine, the producer, the queue and the checker to ten logits">

The base engine has seven stages, and all of them work on the image at the same time: a stage begins as soon as the first window of its input is there. The
pictures show the maps as they fill, a place per position, dark where the network reacts. The last map has 4 × 4 places. These are the tokens.

After 30,199 clocks the base logits are there. The 2 is ahead by 848, and 884 would be enough to leave now. So the relations are asked for: the *producer*
bounds the scores of 15 candidates for every token and claims two neighbours; the *checker* computes every claim again, reads the payload rows of the neighbours
it has granted, and commits once. Then the 2 is ahead by 1,451.

Watch the queue between the two. The producer needs 132 clocks for a token whose neighbours are clear after 6 bits, the checker at least 265 for any claim. So
claims wait, and only where the producer has to read more bits does the checker catch up.

*In the code:* [`hw/rtl/accord_system.v`](../../hw/rtl/accord_system.v) joins the parts, [`accord/driver.py`](../../accord/driver.py) sends the image.

### 2. Four lines of memory

<img src="window.svg" width="100%" alt="Pixels come into one of four line memories while a window of three rows slides along the others">

A window of 3 × 3 pixels needs three rows of the image, so a stage keeps four: three for the window, and one that is being filled. Row *r* lies in line *r* mod 4
and stays where it was written. Nothing is shifted, only the addresses move.

The first stage takes a row in 32 clocks, one pixel in each, and then nothing for more than 500, because the window needs 18 clocks per position. In that time
its *ready* is low, and the image waits outside. That is how 128 pixels of memory do the work of a picture of 1,024.

*In the code:* [`hw/rtl/accord_sbe_stage.v`](../../hw/rtl/accord_sbe_stage.v), the sections "the four lines" and "which position comes next".

### 3. Two wires and a queue

<img src="queue.svg" width="100%" alt="A queue between two stages fills while the second is not ready, and empties one word per clock afterwards">

All parts of the accelerator are joined in the same way. Beside the data run two wires: *valid* says that there is a word, *ready* that it can be taken. In a clock in which
both are high the word goes over. In any other clock it stays.

Here stage 1 has no free line for a while. The results of stage 0 pile up in the queue between them until 30 words wait, and then stage 0 begins no new fold: a fold
begins only when there is a place for everything that will come out of it. So the arithmetic inside a stage never has to stop halfway, and needs no wire that could stop
it.

*In the code:* [`hw/rtl/accord_axis_fifo.v`](../../hw/rtl/accord_axis_fifo.v), proved to lose, repeat and reorder nothing; `folds_out` in the stage.

### 4. One neuron

<img src="neuron.svg" width="100%" alt="Words of eight activations go through the registers of a neuron: read, picked, multiplied, added, accumulated">

The slowest film: one picture is one clock. The counter on the left walks through the window, and the word it asks for is there four clocks later. A weight
stands for four neighbouring input channels and says in two bits which of them it takes. That is how the engine of the paper's size stores its 839,432 parameters in
1.44 bits each.

There is a register behind every step: address, memory, pick, product, sum, accumulator. A word needs eight clocks from the counter to the accumulator, and
yet a new one begins in every clock, because the earlier ones have moved on. Follow the yellow one.

16 neurons work on the same word. After 27 words their sums are complete in the same clock; one multiplication and one addition per sum then hold batch
normalisation and all scales.

*In the code:* [`hw/rtl/accord_sbe_stage.v`](../../hw/rtl/accord_sbe_stage.v) from "the steps of a fold" on, [`hw/rtl/accord_sbe_requant.v`](../../hw/rtl/accord_sbe_requant.v).

### 5. Ten classes, 128 votes

<img src="vote.svg" width="100%" alt="128 channels add their share to the sums of ten classes, one after the other">

The classifier does not wait for the last map to be finished. As soon as the sum of a channel over the 16 tokens is final, it is multiplied by a weight for each class and
added to ten registers. What you see is a race with 128 rounds.

Then the ten logits leave, one per clock: to the checker, which will need them whatever happens, and a copy to the producer. The distance between the best and the second
decides whether the image leaves now or asks for relations.

*In the code:* [`hw/rtl/accord_sbe_head.v`](../../hw/rtl/accord_sbe_head.v), [`accord/policy.py`](../../accord/policy.py).

### 6. A token becomes q, k and a payload

<img src="trunk.svg" width="100%" alt="Sixteen entries of a token meet two rows of weights in every clock; q, k and the payload fill up">

A token has 128 numbers. The trunk turns them into a query *q*, a key *k* and 24 bytes of *payload*: 7,168 products. One multiplier of the FPGA forms two of them at once, so
sixteen make 32 in a clock, and a token takes 224.

The scores go to the checker as evidence. The payload goes into a buffer, with its owner, its frame and a CRC beside it, and waits for a grant.

*In the code:* [`hls/include/accord_trunk.h`](../../hls/include/accord_trunk.h).

### 7. Which two of fifteen?

<img src="bounds.svg" width="100%" alt="The bounds on 15 scores; two lead, a third could still win, and after one more bit plane the two are certain">

This is the idea of the paper in one picture. A score is a sum of 16 products of 10-bit numbers. With only 6 bits of each number read, the score is not known, but
it lies between two bounds, whatever the other bits are. If the two best bars lie wholly to the right of all others, the two are certain, and reading more would be
waste.

Token 6 is a close case. Token 10 reaches past the lower end of token 7. The hardware works out where one more bit plane helps most, reads that one, and with it the same plane
of the query, and computes all bounds again. Now a gap is there. The black lines are the true scores; the producer never needed them.

*In the code:* [`hls/include/accord_certify.h`](../../hls/include/accord_certify.h): `refresh`, `survey`, `ca_arcs`. The theory is in [METHOD.md](../METHOD.md).

### 8. A claim is checked

<img src="claim.svg" width="100%" alt="Eight words of a claim cross to the checker, which computes the bounds again, grants it and reads two payload rows">

The producer is fast and may be wrong, broken or hostile. So its word counts for nothing. The checker takes the claim, looks whether the digest fits, and then does the work once
more: 15 bounds from its own copy of the scores, in 60 clocks. 121 clocks after the last word of the claim the verdict is there.

Only then does the checker read the two payload rows. The tags of a row say to which frame and to which token it belongs, and a CRC says that it is whole.

*In the code:* [`hls/src/accord_checker.cpp`](../../hls/src/accord_checker.cpp), [`hls/src/accord_checker_top.cpp`](../../hls/src/accord_checker_top.cpp); the words of a record
in [`accord/stream.py`](../../accord/stream.py).

### 9. A claim with a lie in it

<img src="forged.svg" width="100%" alt="An honest and a forged claim side by side: the first is granted, the second refused">

The same claim twice, in step. On the right one neighbour has been exchanged for the third best, and the digest was made to fit. The digest is no secret, so it finds
damage and not lies.

The bounds tell them apart. In the forged claim token 7 stands outside the set and could still score more than token 10, which is in it. The set is refused, no row is
opened, and the frame goes on with the fifteen claims that were true.

*Try it yourself:* [write a lie in your browser](../demo/README.md), or with [`examples/fool_the_checker.py`](../../examples/fool_the_checker.py).

### 10. One Commit

<img src="commit.svg" width="100%" alt="Messages gather in the shadow state, the correction of ten logits is computed, five conditions hold, and one Commit makes it visible">

The message of a granted token goes into 24 sums inside the checker that no port can read. As long as anything can still go wrong, nothing is visible.

After the last claim the correction is computed from these sums, and five conditions are looked at together. If all hold, the corrected logits leave. If one does not, the
logits of the base engine leave in their place. There is no third way, and no frame that is corrected by half.

*In the code:* [`hls/include/accord_graph.h`](../../hls/include/accord_graph.h), [`hls/src/accord_gate.cpp`](../../hls/src/accord_gate.cpp).

### 11. Six digits in one pipeline

<img src="stream.svg" width="100%" alt="Six digits march through the parts of the accelerator, two or three of them at the same time">

An image takes more than 30,000 clocks from its first pixel to its result, and still a new one begins every 21,141: the first stages are free long before the last ones are done. That
is what makes a pipeline fast.

The 2 and the 6 ask for relations. Their results leave later, but the digits behind them are not held up, because the base engine never waits for the relation path.

*In the code:* [`hw/path/run.py`](../../hw/path/run.py) does the same with 24 digits, scenario `stream`; [`hw/rtl/accord_frame_tap.v`](../../hw/rtl/accord_frame_tap.v) is why nothing waits.

### 12. What if nobody answers?

<img src="deadline.svg" width="100%" alt="The age of a frame grows to the limit of the timer, and the base result leaves before the deadline">

The digit once more, but now the producer has never been started. The checker has the base logits and waits for claims that do not come. A timer beside it counts the age of
the frame. At 77,968 clocks it raises one wire, and 45 clocks later the last word of the base result has left, 1,987 before the deadline.

The producer cannot prevent this. No path leads from it to the timer, to the base logits or to the output. That is read from the netlist, and the timer is proved.

*In the code:* [`hw/rtl/accord_deadline_timer.v`](../../hw/rtl/accord_deadline_timer.v); [what is proved](../VERIFICATION.md).

## The way of the yellow pixel

| Clock | Where it is |
|---:|---|
| 6,487 | it comes in: row 12, column 16 of the image, three bytes |
| 8,081 | in the middle of a window of stage 0 (film 2) |
| 8,119 | in place (12, 16) of the map of stage 0, 24 channels |
| 9,252 | in the first window of stage 1 that has it in its middle (film 4) |
| 9,363 | in place (6, 8) of stage 1, 48 channels |
| 10,881 | in place (6, 8) of stage 2, 96 channels |
| 13,010 | in place (3, 4) of stage 3, 120 channels |
| 16,230 | in place (3, 4) of stage 4, 160 channels |
| 16,955 | in place (1, 2) of stage 5, 192 channels |
| 23,245 | in place (1, 2) of stage 6, 128 channels: this is token 6 |
| 23,532 | in q, k and the payload row of token 6 (film 6) |
| 30,219 | in the base logits, with all other pixels |
| 31,657 | in a claim: token 6 needs tokens 11 and 7 (film 7) |
| 32,405 | the claim is granted (film 8) |
| 32,548 | in the shadow state, as the message of token 6 (film 10) |
| 35,195 | in the result |

## The words of the films and those of the paper

| In the films | In the paper and in the code |
|---|---|
| base engine | Stable Base Engine; `accord_sbe` |
| token | an entry of the last map, 128 numbers; all 16 are the *lattice* |
| producer | the speculative layer: integer trunk, proposal from q6 codes, CA-ARCS, payload |
| bit plane | one of the four residual planes behind the q6 code of a 10-bit word |
| certain, closed | the requested Top-R set is separated from the rest of the pool for every value of the unread bits (Lemma 1) |
| claim | witness: frame, epoch, destination, members, bit planes read, digest |
| checker | the independent checker and the trusted gate behind it, one IP |
| granted | the checker has written an entry of the Graph Commit Table; nothing else can |
| rows read | replay: granted payload with the tags frame, epoch, owner, CRC |
| shadow state | the messages of Eq. (3), summed where no port reaches |
| Commit | the one moment in which `z_B + Δz_G` replaces `z_B`, or does not |
| leaves at once, asks for relations | the exit test passes, or does not |

## How the films were made

```bash
python3 docs/clock/record.py     # record again, compare with docs/clock/data (Verilator; two minutes)
python3 docs/clock/films.py      # draw the films and build the page (Python alone)
```

[`record.py`](record.py) sends the digit through the RTL of the complete accelerator while an *observer*, a small Verilog module bound to the testbench, writes down
registers in every clock. The observer only reads.

The hand-written blocks have names for their registers. The two IPs come out of an HLS tool, where a register is called `out_reg_402_reg_402` and gets another number in the next
build. So the script does not look for names there. It works out with the integer reference through which values a loop has to go, and searches all 1,750 registers for the one that takes
exactly these values, clock after clock. It finds the running sums of the trunk, both ends of every bound, the messages and the correction. If the hardware computed
anything else, no register would fit, and the script would stop.

What the films show is a simulation of the Verilog. It is not a measurement on a board, and the digits are the [demonstration network](../../models/digits/README.md) of this
repository, not the networks of the paper.

| File | |
|---|---|
| [`record.py`](record.py) | the observer, the recordings, and the comparison with the integer reference |
| [`data/`](data) | what was recorded, one file per film; `wires.json` holds every word of the run |
| [`film.py`](film.py) | the film kit: pictures, registers that roll, shapes that move, in SVG with CSS and no script |
| [`engine.py`](engine.py), [`relations.py`](relations.py), [`whole.py`](whole.py) | the twelve films |
| [`films.py`](films.py), [`page.html`](page.html) | draw them all, and build [`index.html`](index.html) |
| [`tests/test_clock.py`](../../tests/test_clock.py) | the films are those the data give, the data those the RTL gives |

A film of your own design is a function of thirty lines and more: take a recording, say for every picture which clock it is, and draw what the registers held.
