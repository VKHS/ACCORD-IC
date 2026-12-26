"""Films of the base engine: how pixels become windows, how two stages work together, one neuron, and the classifier."""
from __future__ import annotations

from bisect import bisect_right

from film import (BAD, BASE, BASE_BG, BG, DIM, FAST, FAST_BG, INK, LINE, MARK, MARK_BG, PANEL, PEN, SOFT, TRUST, TRUST_BG, WELL, W, Film,
                  cycles, data, group, heat, hexa, mix, pixels, png)

PLACE = [mix("#3f74d9", "#a955cf", k / 8) for k in range(9)]                     # the nine places of a window, the middle one marked
PLACE[4] = MARK


def window() -> Film:
    d, look = data("window"), data("journey")
    row, begins, come = d["row"], d["begins"], cycles(d["pixels"])
    clock = [*range(begins[0], begins[2], 2)]
    for x in range(2, 32):
        clock += [begins[x]] * (6 if x == d["sample"]["position"][1] else 1)
    clock += [*range(begins[32], come[(row + 3) * 32 + 31] + 5, 3)]
    clock += [clock[-1]] * 4
    n = len(clock)
    since = lambda c: next(f for f in range(n) if clock[f] >= c)                         # noqa: E731
    at = [min(bisect_right(begins, c) - 1, 32) for c in clock]
    pos = [(row + a // 32, a % 32) for a in at]
    rgb = pixels(look["picture"])
    F = Film("window", 764, n, 0.42, "Four lines of memory",
             "Stage 0 of the base engine keeps four rows of the image. While a window of three rows slides along, one position every 18 clocks, the "
             "next row comes into the line that is no longer needed, one pixel per clock, and then the stage takes no more until another line is free.", rest=26, enter=2)
    F.frame("Four lines of memory", "Stage 0 of the base engine: how a stream of pixels becomes windows of 3 × 3", clock)
    # ---- the image
    top, cell = 104, 9
    F.rect(24, top, 340, 470, PANEL, LINE, rx=12)
    F.head(44, top + 29, "The image", "as far as it has come")
    ix, iy = 50, top + 48
    F.rect(ix - 1, iy - 1, 290, 290, BG, LINE, rx=2, sw=1)
    F.picture(ix, iy, 288, png(rgb))
    here = [bisect_right(come, c) for c in clock]
    F.open(at=(ix, iy), clip=(288, 288))
    veil = ' fill-opacity=".86"'
    F.rect(0, 0, 288, 290, BG, rx=0, cls=F.move([(0, (h // 32 + (1 if h % 32 else 0)) * cell) for h in here], 0), extra=veil)
    F.rect(0, 0, 288, cell, BG, rx=0, cls=F.move([(h % 32 * cell if h % 32 else 300, h // 32 * cell) for h in here], 0), extra=veil)
    F.close(clip=True)
    F.open(at=(ix, iy))
    F.rect(-cell, -cell, 3 * cell, 3 * cell, "none", INK, rx=2, sw=2.5, cls=F.move([(x * cell, y * cell) for y, x in pos]))
    F.close()
    y, x = d["sample"]["position"]
    F.rect(ix + x * cell, iy + y * cell, cell, cell, MARK, PEN, rx=1, sw=1.6)
    F.para(44, iy + 320, "Black: the window. Yellow: the pixel these films follow. Pale: not here yet, the engine has never seen it.", 300, size=16, color=SOFT)
    # ---- the four lines
    F.rect(378, top, 798, 268, BASE_BG, mix(BASE_BG, BASE, .35), rx=12)
    F.head(398, top + 29, "The line memory", "four rows of 32 pixels; row r lies in line r mod 4", BASE)
    lx, ly, cw, ch = 512, top + 48, 20, 38
    for line in range(4):
        yy = ly + line * 52
        now = next(r for r in (row - 2, row - 1, row, row + 1) if r % 4 == line)
        F.text(398, yy + 17, f"line {line}", size=16, weight=600)
        later = now + 4
        full = since(come[later * 32 + 31]) if later <= row + 3 else n
        F.text(398, yy + 35, f"row {now}", size=15, color=SOFT, cls=F.show((0, full)))
        F.text(398, yy + 35, f"row {later}", size=15, color=BASE, weight=600, cls=F.show((full, n)))
        F.rect(lx - 1.5, yy - 1.5, 32 * cw + 3, ch + 3, BG, LINE, rx=3, sw=1)
        if later <= row + 3:                                    # the new row lies below, the old pixels go one by one
            F.picture(lx, yy, 32 * cw, png([rgb[later]]), height=ch)
            for k in range(32):
                F.rect(lx + k * cw, yy, cw, ch, hexa(rgb[now][k]), rx=0, cls=F.show((0, since(come[later * 32 + k]))))
        else:
            F.picture(lx, yy, 32 * cw, png([rgb[now]]), height=ch)
        mine = [now if f < full else later for f in range(n)]
        F.open(at=(lx, yy))
        F.rect(-cw, -3, 3 * cw, ch + 6, "none", INK, rx=4, sw=3, cls=F.move([(p[1] * cw, 0) for p in pos], opacity=[int(abs(m - p[0]) <= 1) for m, p in zip(mine, pos)]))
        F.close()
        if (y % 4) == line:
            F.rect(lx + x * cw + 2, yy + 2, cw - 4, ch - 4, MARK, PEN, rx=2, sw=1.5, cls=F.show((0, full)))
    # the writer
    for r in (row + 2, row + 3):
        a, b = since(come[r * 32]), since(come[r * 32 + 31]) + 1
        F.open(at=(lx, ly + r % 4 * 52))
        F.path(f"M0,{-9} l-6,-9 h12 z", color=BASE, sw=0, fill=BASE, cls=F.move([(max(min(h - r * 32, 32), 0) * cw, 0) for h in here], 0.4, opacity=[int(a <= f < b) for f in range(n)]))
        F.close()
    # ---- the window as the multipliers get it
    wy = top + 282
    F.rect(378, wy, 798, 188, PANEL, LINE, rx=12)
    F.head(398, wy + 29, "The window")
    big = 40
    for j in range(3):
        for k in range(3):
            shade = [hexa(rgb[p[0] - 1 + j][p[1] - 1 + k]) if 0 <= p[1] - 1 + k < 32 and p[0] - 1 + j < 32 else "#ffffff" for p in pos]
            F.rect(402 + k * (big + 3), wy + 44 + j * (big + 3), big, big, "none", LINE, rx=4, sw=1, cls=F.keys([f"fill:{c}" for c in shade]))
    F.rect(402 + big + 3, wy + 44 + big + 3, big, big, "none", MARK, rx=4, sw=4, cls=F.keys([f"opacity:{int(p == (y, x))}" for p in pos]))
    F.path(f"M540,{wy + 106} H578", color=DIM, sw=2, head=True)
    F.text(594, wy + 72, "9 places, 3 colours", size=17, weight=600)
    F.text(594, wy + 97, "36 products in every clock:", size=16, color=SOFT)
    F.text(594, wy + 119, "9 clocks give 12 channels,", size=16, color=SOFT)
    F.text(594, wy + 141, "18 clocks all 24 of them", size=16, color=SOFT)
    F.path(f"M812,{wy + 106} H850", color=DIM, sw=2, head=True)
    F.text(1000, wy + 48, "the map of", size=16, color=SOFT)
    F.text(1000, wy + 70, "stage 0", size=16, color=SOFT)
    F.text(1000, wy + 118, "position", size=16, color=SOFT)
    F.roll(1000, wy + 144, [f"({p[0]}, {p[1]})" for p in pos], size=20, weight=600)
    size = 128
    F.rect(863, wy + 35, size + 2, size + 2, BG, LINE, rx=2, sw=1)
    F.picture(864, wy + 36, size, png(heat(look["maps"][0]["energy"])))
    have = [bisect_right(d["places"], c) for c in clock]
    F.open(at=(864, wy + 36), clip=(size, size))
    F.rect(0, 0, size, size, BG, rx=0, cls=F.move([(0, (h // 32 + (1 if h % 32 else 0)) * size / 32) for h in have], 0))
    F.rect(0, 0, size, size / 32 + .3, BG, rx=0, cls=F.move([(h % 32 * size / 32 if h % 32 else size, h // 32 * size / 32) for h in have], 0))
    F.close(clip=True)
    # ---- the two wires at the input
    vy = top + 486
    F.text(32, vy + 14, "valid", size=16, color=SOFT)
    F.text(32, vy + 44, "ready", size=16, color=SOFT)
    taken = set(come)
    busy = [int(any(c in taken for c in range(clock[f], max(clock[f] + 1, clock[f + 1] if f + 1 < n else 0) if clock[f + 1 if f + 1 < n else f] - clock[f] <= 3 else clock[f] + 1))) for f in range(n)]
    F.wave(96, vy, W - 128, [1] * n, BASE)
    F.wave(96, vy + 30, W - 128, busy, INK)
    F.open(at=(96, vy - 8))
    F.rect(0, 0, 2.5, 66, INK, rx=1, cls=F.move([((W - 128) * (f + 0.5) / n, 0) for f in range(n)]), extra=' fill-opacity=".5"')
    F.close()
    F.probe("stage0.s_valid", "a pixel is there", [1] * n)
    F.probe("stage0.s_ready", "the stage takes it", busy)
    F.probe("stage0.w_row", "the row that comes in, modulo 16", [min(h, 1023) // 32 % 16 for h in here])
    F.probe("stage0.w_x", "its next pixel", [h % 32 for h in here])
    F.probe("stage0.t_line", "the line with the first row of the window", [(p[0] - 1) % 4 for p in pos])
    F.probe("stage0.t_x", "the column in the middle of the window", [p[1] for p in pos])
    F.captions([(0, f"A window needs three rows. Row {row - 2} is no longer needed, so ready goes up and row {row + 2} takes its place, one pixel per clock."),
                (since(come[(row + 2) * 32 + 31]) + 1, "The row is in, and ready falls: the pixels behind it have to wait. The window goes on alone, one position every 18 clocks."),
                (since(d["sample"]["begins"]), "The yellow pixel is in the middle of its window. What comes out is one place of the map, 24 numbers deep."),
                (since(d["sample"]["begins"]) + 8, "Nothing is shifted: the pixels stay where they were written, and only the address of the window moves."),
                (since(begins[32]), f"The next row of the map begins. Row {row - 1} is free now, ready goes up, and the next 32 pixels come in.")])
    return F


def queue() -> Film:
    d = data("queue")
    clock, n = d["cycle"], len(d["cycle"])
    jump = next(f for f in range(1, n) if clock[f] != clock[f - 1] + 1)
    F = Film("queue", 730, n, 0.32, "Two wires and a queue",
             "The queue between stage 0 and stage 1. Stage 1 has no free line and lowers its ready; the results of stage 0 pile up until 30 words wait, and stage 0 "
             "begins no further fold. When a line is free, ready rises and a word leaves in every clock.", rest=60, enter=2)
    F.frame("Two wires and a queue", "How two stages of different speed work together: the queue between stage 0 and stage 1", clock)
    top = 104
    fell, rose = d["ready"].index(0), d["ready"].index(1, d["ready"].index(0))
    # ---- who gives, who takes
    F.rect(24, top, 330, 150, BASE_BG, mix(BASE_BG, BASE, .35), rx=12)
    F.head(44, top + 29, "Stage 0", "gives", BASE)
    F.text(44, top + 60, "folds whose results are on their way", size=15, color=SOFT)
    for k in range(5):
        F.rect(44 + k * 44, top + 72, 38, 26, BG, LINE, rx=4, sw=1)
        F.rect(44 + k * 44, top + 72, 38, 26, BASE, rx=4, cls=F.keys([f"opacity:{int(v > k)}" for v in d["folds"]]))
    full = [int(v >= 5) for v in d["folds"]]
    F.text(44, top + 128, "all five places taken: no new fold", size=16, weight=600, cls=F.keys([f"opacity:{v}" for v in full]))
    F.text(44, top + 128, "a place is free: a new fold begins", size=16, color=SOFT, cls=F.keys([f"opacity:{1 - v}" for v in full]))
    F.rect(846, top, 330, 150, BASE_BG, mix(BASE_BG, BASE, .35), rx=12)
    F.head(866, top + 29, "Stage 1", "takes", BASE)
    F.text(866, top + 62, "all four lines are in use:", size=16, color=SOFT, cls=F.show((fell, rose)))
    F.text(866, top + 86, "ready is low", size=18, weight=650, color=BAD, cls=F.show((fell, rose)))
    F.text(866, top + 62, "a line is free:", size=16, color=SOFT, cls=F.show((0, fell), (rose, n)))
    F.text(866, top + 86, "ready is high", size=18, weight=650, color=TRUST, cls=F.show((0, fell), (rose, n)))
    F.text(866, top + 128, "a word is two activations of 6 bits", size=15, color=SOFT)
    # ---- the exit register between them
    F.rect(368, top, 464, 150, PANEL, LINE, rx=12)
    F.head(388, top + 29, "The word at the exit")
    moved = [int(v and r) for v, r in zip(d["valid"], d["ready"])]
    F.rect(388, top + 46, 150, 50, BG, LINE, rx=8, sw=1.4)
    F.rect(388, top + 46, 150, 50, MARK_BG, PEN, rx=8, sw=2, cls=F.keys([f"opacity:{v}" for v in d["valid"]]))
    F.roll(463, top + 80, [f"{a}  {b}" if v else "" for v, (a, b) in zip(d["valid"], d["data"])], size=24, weight=650, anchor="middle", width=140)
    for k, (name, level) in enumerate((("valid", d["valid"]), ("ready", d["ready"]))):
        x = 560 + k * 92
        F.rect(x, top + 46, 82, 50, BG, LINE, rx=8, sw=1.4)
        F.rect(x, top + 46, 82, 50, TRUST_BG, TRUST, rx=8, sw=2, cls=F.keys([f"opacity:{v}" for v in level]))
        F.text(x + 41, top + 67, name, size=16, anchor="middle")
        F.roll(x + 41, top + 88, [str(v) for v in level], size=18, weight=650, anchor="middle")
    F.path(f"M746,{top + 71} H812", color=DIM, sw=2, head=True)
    F.circle(752, top + 71, 7, MARK, cls=F.keys([f"opacity:{v}" for v in moved]), stroke=PEN)
    F.text(388, top + 128, "both are high: the word is taken", size=16, weight=600, color=TRUST, cls=F.keys([f"opacity:{v}" for v in moved]))
    F.text(388, top + 128, "not both are high: nothing moves", size=16, color=SOFT, cls=F.keys([f"opacity:{1 - v}" for v in moved]))
    # ---- the memory with its two pointers
    my = top + 164
    F.rect(24, my, 1152, 222, PANEL, LINE, rx=12)
    F.head(44, my + 29, "The memory of the queue", "32 words; nothing in it moves, only the two pointers do")
    F.text(1156, my + 29, "words that wait", size=16, color=SOFT, anchor="end")
    F.roll(1030, my + 31, [str(v) for v in d["level"]], size=24, weight=700, anchor="end")
    held: list = [None] * 32
    content: list[list] = [[] for _ in range(32)]
    for f in range(n):
        for s in range(32):
            content[s].append(held[s])
        if d["in"][f]:
            held[d["write"][f] % 32] = d["in_data"][f]
    sx, sy, sw, sh = 44, my + 58, 69.6, 34
    for s in range(32):
        x, y = sx + s % 16 * sw, sy + s // 16 * 70
        F.rect(x, y, sw - 5, sh, BG, LINE, rx=5, sw=1)
        inside = [int((s - r) % 64 < (w - r) % 64 or (s + 32 - r) % 64 < (w - r) % 64) for r, w in zip(d["read"], d["write"])]
        F.rect(x, y, sw - 5, sh, BASE_BG, BASE, rx=5, sw=1.6, cls=F.keys([f"opacity:{v}" for v in inside], 0.4))
        F.roll(x + (sw - 5) / 2, y + 23, ["" if c is None else (f"{c[0]} {c[1]}", INK if v else "#c0c7d2") for c, v in zip(content[s], inside)], size=16, anchor="middle", width=62)
    for key, colour, up, name in (("write", BASE, True, "next word goes here"), ("read", PEN, False, "oldest word")):
        spot = [(v % 16 * sw + (sw - 5) / 2, v % 32 // 16 * 70) for v in d[key]]
        # from the end of a row to the next one without a glide across the picture
        F.open(at=(sx, sy))
        shape = "M0,-3 l-8,-11 h16 z" if up else f"M0,{sh + 3} l-8,11 h16 z"
        F.path(shape, color=colour, sw=0, fill=colour, cls=F.move(spot, 0.35))
        F.close()
    F.text(44, my + 208, "▼ the next word goes here", size=15, color=BASE)
    F.text(254, my + 208, "▲ the oldest word in the memory", size=15, color=PEN)
    # ---- the wires over time
    vy = my + 238
    lanes = [("a word comes in", d["in"], BASE), ("valid", d["valid"], INK), ("ready", d["ready"], INK)]
    for k, (name, level, colour) in enumerate(lanes):
        F.text(32, vy + 14 + k * 27, name, size=15, color=SOFT)
        F.wave(160, vy + k * 27, W - 192, level, colour, 14)
    step = (W - 192) / n
    F.rect(160 + jump * step - 5, vy - 6, 10, 84, BG, rx=0)
    F.text(160 + jump * step, vy + 88, f"{clock[jump] - clock[jump - 1]} clocks left out", size=14, color=SOFT, anchor="middle")
    F.open(at=(160, vy - 6))
    F.rect(0, 0, 2.5, 80, INK, rx=1, cls=F.move([(step * (f + 0.5), 0) for f in range(n)]), extra=' fill-opacity=".5"')
    F.close()
    thirty = d["level"].index(30)
    F.probe("stage0.queue.s_axis_tvalid", "a word comes in", d["in"])
    F.probe("stage0.queue.wptr", "where it goes", d["write"])
    F.probe("stage0.queue.rptr", "which word is the oldest", d["read"])
    F.probe("stage0.queue.occupancy", "words that wait", d["level"])
    F.probe("stage0.m_valid", "a word is at the exit", d["valid"])
    F.probe("stage0.m_ready", "stage 1 takes it", d["ready"])
    F.probe("stage0.m_data", "the word: two activations", [f"{a} {b}" for a, b in d["data"]])
    F.probe("stage0.folds_out", "folds begun, results not all taken", d["folds"])
    F.captions([(0, "A word goes from one stage to the next only in a clock in which both wires are high: valid says that there is one, ready that it can be taken."),
                (fell, "Stage 1 has no free line any more. Its ready falls, and what stage 0 still computes piles up in the queue between them."),
                (fell + 14, "In the memory nothing moves. One pointer says where the next word goes, the other which word is the oldest."),
                (thirty, "30 words wait, the results of five folds. Stage 0 begins no sixth, because its results would find no place. So nothing inside a stage ever has to stop halfway."),
                (jump, f"{clock[rose + 0] - clock[fell]} clocks after it fell, ready rises: a line of stage 1 is free. Now a word leaves in every clock."),
                (n - 12, "The queue is empty and stage 0 is at work again. No word was lost, and none was computed twice.")])
    return F


def neuron() -> Film:
    d = data("neuron")
    n = len(d["cycle"])
    F = Film("neuron", 838, n, 0.55, "One neuron, clock by clock",
             "The registers of a convolution stage while it computes 16 channels of one position. In every clock a word of eight activations "
             "moves on by one register: read, picked, multiplied, added, accumulated. After 27 words the 16 sums are complete and leave one per "
             "clock as five-bit activations.", rest=16, enter=3)
    F.frame("One neuron, clock by clock", "Stage 1 of the base engine at output position (6, 8): 27 words of its window, one per clock", d["cycle"])
    # which word stands in which register: the step the counter showed so many clocks before
    def tag(delay: int) -> list[int | None]:
        out = []
        for f in range(n):
            k = f - delay
            v = d["step"][k] if k >= 0 else None
            out.append(None if v is None or not v[0] or (k < 1) else (v[1] * 3 + v[2]) * 3 + v[3])
        return out
    top, tall = 104, 306
    F.rect(24, top, 1152, tall, PANEL, LINE, rx=12)
    slots = [(44, 126, "step", 0), (198, 104, "address", 1), (330, 84, "memory", 2), (442, 186, "8 activations, 2 weights", 4), (656, 116, "picked", 5),
             (800, 96, "product", 6), (924, 84, "sum", 7), (1036, 122, "accumulator", 8)]
    base = top + 34
    for x, w, name, delay in slots:
        F.text(x, base - 8, name, size=16, color=SOFT)
        t = tag(delay)
        F.rect(x, base + 6, w, 7, WELL, rx=3)
        F.rect(x, base + 6, w, 7, "none", rx=3, cls=F.keys([f"fill:{PLACE[v // 3] if v is not None else WELL}" for v in t]))
        F.rect(x, base + 20, w, 222, WELL, LINE, rx=8, sw=1.2)
    # a word on every wire
    for (x, w, _, delay), (x2, _, _, _) in zip(slots, slots[1:]):
        for y in (base + 86, base + 180) if x > 300 and x < 900 else (base + 131,):
            F.path(f"M{x + w + 3},{y} H{x2 - 4}", color=DIM, sw=1.6)
            F.circle(x + w + 4, y, 4.2, INK, cls=F.beat(x2 - x - w - 8))
    # 1 the counter: where in the window
    x0, y0, c = 53, base + 34, 36
    for r in range(3):
        for k in range(3):
            F.rect(x0 + k * c, y0 + r * c, c - 4, c - 4, MARK_BG if (r, k) == (1, 1) else PANEL, PLACE[r * 3 + k], rx=4, sw=1.3)
    for w in range(3):
        t = tag(0)
        F.rect(x0 + 4 + w * 8, y0 + 7, 7, 18, INK, rx=1.5, cls=F.keys([f"opacity:{int(v is not None and v % 3 == w)};transform:translate({(v // 3 % 3 if v is not None else 0) * c}px,"
                                                                        f"{(v // 9 if v is not None else 0) * c}px)" for v in t]))
    F.roll(107, y0 + 142, ["" if v is None else f"row {v // 9} col {v // 3 % 3}" for v in tag(0)], size=15, anchor="middle", color=SOFT)
    F.roll(107, y0 + 170, ["" if v is None else f"word {v % 3}" for v in tag(0)], size=17, anchor="middle")
    # 2 the address
    for k, (name, key) in enumerate((("line", 0), ("x", 1), ("word", 2))):
        F.text(210, base + 72 + 58 * k, name, size=15, color=SOFT)
        F.roll(290, base + 74 + 58 * k, [a[key] for a in d["address"]], size=20, anchor="end")
    # 3 the memories take two clocks
    for k, name in enumerate(("lines", "weights")):
        y = base + 52 + k * 94
        F.rect(342, y, 60, 66, PANEL, LINE, rx=5)
        F.text(372, y + 26, name, size=14, color=SOFT, anchor="middle")
        for j in range(2):
            F.rect(349 + j * 24, y + 40, 20, 12, WELL, rx=2)
            F.rect(349 + j * 24, y + 40, 20, 12, "none", rx=2, cls=F.keys([f"fill:{PLACE[v // 3] if v is not None else WELL}" for v in tag(2 + j)]))
    F.text(372, base + 232, "2 clocks", size=14, color=SOFT, anchor="middle")
    # 4 the word: two lanes of four activations, and what the weight of each lane picks
    for g in range(2):
        y = base + 44 + g * 98
        for k in range(4):
            x = 450 + k * 43
            hit = [int(w[g][1] == k) for w in d["weights"]]
            F.rect(x, y, 39, 36, PANEL, LINE, rx=4, sw=1)
            F.rect(x, y, 39, 36, FAST_BG, FAST, rx=4, sw=2, cls=F.keys([f"opacity:{h}" for h in hit]))
            F.roll(x + 19.5, y + 25, [v[4 * g + k] for v in d["word"]], size=18, anchor="middle", width=38)
        F.text(450, y + 62, "weight", size=15, color=SOFT)
        F.roll(541, y + 63, [group(w[g][0]) for w in d["weights"]], size=19, color=FAST, anchor="end", weight=650)
        F.text(551, y + 62, "for no.", size=15, color=SOFT)
        F.roll(618, y + 63, [w[g][1] for w in d["weights"]], size=19, color=FAST, anchor="end", weight=650)
    # 5 picked, 6 product
    for g in range(2):
        y = base + 86 + g * 94
        F.roll(692, y + 7, [v[g] for v in d["picked"]], size=21, anchor="end")
        F.text(704, y + 6, "×", size=19, color=SOFT)
        F.roll(764, y + 7, [group(v[g]) for v in d["factor"]], size=21, color=FAST, anchor="end")
        F.roll(886, y + 7, [group(v[g]) for v in d["product"]], size=21, anchor="end")
    # 7 the sum of the two, 8 the accumulator
    F.text(934, base + 100, "+", size=20, color=SOFT)
    F.roll(1000, base + 138, [group(v) for v in d["sum"]], size=21, anchor="end")
    F.text(1046, base + 62, "channel 0", size=15, color=SOFT)
    F.roll(1150, base + 138, [group(v[0]) for v in d["acc"]], size=28, weight=650, anchor="end", color=BASE)
    F.text(1046, base + 212, "of 16", size=15, color=SOFT)
    # ---- the 16 neurons
    y1 = top + tall + 14
    F.rect(24, y1, 1152, 196, PANEL, LINE, rx=12)
    F.text(44, y1 + 28, "16 neurons work on the same word, each with its own two weights. Their accumulators:", size=17)
    zero, reach = y1 + 104, 2600
    F.path(f"M44,{zero} H1156", color=LINE, sw=1.4)
    for p in range(16):
        x = 48 + p * 70
        F.open(at=(x, zero))
        F.rect(0, 0, 54, 52, BASE, rx=0, cls=F.keys([f"transform:scaleY({round(-min(max(v[p], -reach), reach) / reach, 4):g})" for v in d["acc"]], 0.45), extra=' opacity=".9"')
        F.close()
        F.roll(x + 27, y1 + 182, [group(v[p]) for v in d["acc"]], size=16, anchor="middle", width=68)
    # ---- out through the requantiser
    y2 = y1 + 210
    F.rect(24, y2, 1152, 92, PANEL, LINE, rx=12)
    F.text(44, y2 + 30, "one sum per clock", size=16, color=SOFT)
    F.roll(170, y2 + 66, ["" if v is None else group(v) for v in d["taken"]], size=22, color=BASE, anchor="end")
    F.path(f"M184,{y2 + 58} H222", color=DIM, sw=1.6, head=True)
    F.text(236, y2 + 30, "× M + B, then a shift by 32 and a clamp to 0 … 31", size=16, color=SOFT)
    for j in range(4):
        F.rect(238 + j * 60, y2 + 46, 48, 24, WELL, LINE, rx=4, sw=1)
        F.rect(238 + j * 60, y2 + 46, 48, 24, BASE, rx=4, cls=F.show(*[(f, f + 1) for f in range(n) if f - 1 - j >= 0 and d["taken"][f - 1 - j] is not None]), extra=' opacity=".55"')
    F.path(f"M484,{y2 + 58} H520", color=DIM, sw=1.6, head=True)
    F.text(640, y2 + 30, "activations of 5 bits, one after the other to stage 2", size=16, color=SOFT)
    begin = d["done"].index(1, d["cycle"].index(d["begins"]) + 8)
    come = [f for f in range(begin, n) if d["out"][f] is not None][:16]
    for p, f in enumerate(come):
        x = 536 + p * 39
        F.rect(x, y2 + 44, 34, 30, WELL, LINE, rx=4, sw=1)
        cls = F.show((f, n))
        F.rect(x, y2 + 44, 34, 30, mix(BASE_BG, BASE, d["activations"][p] / 14), BASE, rx=4, sw=1.4, cls=cls)
        F.text(x + 17, y2 + 65, d["activations"][p], size=17, anchor="middle", mono=True, cls=cls, color=INK if d["activations"][p] < 8 else BG)
    F.probe("stage1.{ky, kx, cf}", "row, column and word of the window", [f"{v[1]} {v[2]} {v[3]}" if v[0] else None for v in d["step"]])
    F.probe("stage1.r_addr", "line, x and word that are read", [" ".join(map(str, a)) for a in d["address"]])
    F.probe("stage1.act", "the word: eight activations", [" ".join(map(str, v)) for v in d["word"]])
    F.probe("stage1.wgt", "two weights, each with the channel it takes", [" ".join(f"{v}@{c}" for v, c in w) for w in d["weights"]])
    F.probe("stage1.pe[0].lane[*].aq", "the activations that were picked", [" ".join(map(str, v)) for v in d["picked"]])
    F.probe("stage1.pe[0].lane[*].wq", "their weights", [" ".join(map(str, v)) for v in d["factor"]])
    F.probe("stage1.pe[0].lane[*].pq", "the products", [" ".join(map(str, v)) for v in d["product"]])
    F.probe("stage1.pe[0].total", "their sum", d["sum"])
    F.probe("stage1.pe[0].acc", "the accumulator", [v[0] for v in d["acc"]])
    F.probe("stage1.fold_done", "all 16 sums are complete", d["done"])
    F.probe("stage1.v_q", "the sum that is scaled", d["taken"])
    F.probe("stage1.rq[0].map.out", "the activation", d["out"])
    F.captions([(0, "A counter walks through the 3 × 3 window, three words per place. It sets the address; the memories answer two clocks later."),
                (5, "The word is there: eight activations of the stage before. A weight stands for four of them and says itself which one it takes."),
                (9, "Picked, multiplied, added, accumulated: a register behind every step. So a new word can begin in every clock while the ones before it are still on their way."),
                (13, "Yellow marks the pixel all these films follow. It lies in the middle of this window: watch its three words go from register to register."),
                (22, "Nothing ever stops in here. A fold begins only when the queue behind the stage has a place for all its results."),
                (28, "The last of the 27 words has been read, and the first word of the next 16 channels follows without a gap."),
                (begin + 1, "The 16 sums are complete in the same clock. They are copied aside, and one after the other becomes an activation of 5 bits."),
                (begin + 11, "One multiplication, one addition, a shift and a clamp hold batch normalisation and all scales. What is below zero ends as 0.")])
    return F


def vote() -> Film:
    d = data("vote")
    pairs = [d["update"][2 * k + 1] for k in range(128)]
    clock = [c + 1 for c in pairs] + [c for c, _ in d["logits"] for _ in range(2)]
    hold = 34
    clock += [d["sent"][-1]] * hold
    n, first = len(clock), 128
    F = Film("vote", 772, n, 0.15, "Ten classes, one vote per channel",
             "The classifier behind the base engine. One of 128 channels after the other adds its share to the sums of the ten classes; then the ten logits "
             "leave, one per clock. The 2 leads by 848, less than the 884 that would let the image leave at once.", rest=n - 1)
    F.frame("Ten classes, 128 votes", "The end of the base engine: every channel adds its share to all ten classes", clock)
    top = 104
    F.rect(24, top, 1152, 178, BASE_BG, mix(BASE_BG, BASE, .35), rx=12)
    F.head(44, top + 29, "128 channels", "each is a sum over the 16 tokens, brought to 8 bits, and is used in the clock in which it is ready", BASE)
    zero, px = top + 108, 1112 / 128
    F.path(f"M44,{zero} H1156", color=mix(BASE_BG, BASE, .4), sw=1)
    for k, v in enumerate(d["channels"]):
        h = abs(v) / 128 * 56
        F.rect(44 + k * px + 1, zero - h if v > 0 else zero, px - 2, max(h, 1), BASE, rx=1, cls=F.show((k, n)))
    F.open(at=(44, 0))
    F.rect(-1, zero - 62, px + 2, 124, "none", INK, rx=3, sw=2, cls=F.move([(min(f, 127) * px, 0) for f in range(n)], 0.5, opacity=[int(f < 128) for f in range(n)]))
    F.close()
    y1 = top + 192
    F.rect(24, y1, 780, 372, PANEL, LINE, rx=12)
    F.head(44, y1 + 29, "Ten sums", "five classes in a clock, two clocks per channel")
    rows = [d["sums"][2 * k + 1] for k in range(128)]
    least, most = min(min(r) for r in rows), max(max(r) for r in rows)
    scale = 600 / (most - least)
    mid = 186 - least * scale
    F.path(f"M{mid:.1f},{y1 + 44} V{y1 + 356}", color=LINE, sw=1.4)
    for c in range(10):
        y = y1 + 46 + c * 31.2
        winner = c == d["label"]
        F.text(48, y + 20, c, size=20, weight=700 if winner else 400, color=INK if winner else SOFT)
        F.roll(168, y + 20, [group(rows[min(f, 127)][c]) for f in range(n)], size=17, anchor="end", color=INK if winner else SOFT, weight=650 if winner else 400, width=100)
        F.open(at=(mid, y + 3))
        F.rect(0, 0, 400, 21, BASE if winner else mix(BG, BASE, .45), rx=0, cls=F.bar([rows[min(f, 127)][c] * scale / 400 for f in range(n)], 0.6))
        F.close()
    x2 = 818
    F.rect(x2, y1, 358, 372, PANEL, LINE, rx=12)
    F.head(x2 + 20, y1 + 29, "Ten logits", "one per clock")
    for c, (_, z) in enumerate(d["logits"]):
        y, f = y1 + 46 + c * 26, first + 2 * c
        cls = F.show((f, n))
        winner = c == d["label"]
        F.text(x2 + 24, y + 18, c, size=17, weight=700 if winner else 400, color=INK if winner else SOFT)
        F.text(x2 + 130, y + 19, group(z), size=18, mono=True, anchor="end", weight=700 if winner else 400, cls=cls)
        F.open(at=(x2 + 210, y + 4))
        F.rect(0, 0, 120, 16, BASE if winner else mix(BG, BASE, .45), rx=0, cls=F.bar([0 if g < f else z / 1700 for g in range(n)], 0.8))
        F.close()
    said = first + 21
    cls = F.show((said, n))
    order = sorted((z for _, z in d["logits"]), reverse=True)
    F.text(x2 + 20, y1 + 334, f"{group(order[0])} − {group(order[1])} = {group(d['margin'])}", size=19, weight=650, cls=cls)
    F.text(x2 + 20, y1 + 358, f"less than {group(d['enough'])}: ask for relations", size=17, weight=600, color=FAST, cls=cls)
    lead = [r.index(max(r)) for r in rows]
    stays = max(k for k in range(128) if lead[k] != d["label"]) + 1
    wait = d["logits"][0][0] - d["update"][-1]
    F.probe("back.d", "the channel", [min(f, 127) for f in range(n)])
    F.probe("back.q", "its value", [d["channels"][min(f, 127)] for f in range(n)])
    for c in range(10):
        F.probe(f"back.cls[{c % 5}].acc[{c // 5}]", f"the sum of class {c}", [rows[min(f, 127)][c] for f in range(n)])
    F.probe("back.z", "the logit", [d["logits"][(f - first) // 2][1] if first <= f < first + 20 else None for f in range(n)])
    F.captions([(0, "The last token leaves the last stage eight channels at a time. As soon as a channel is complete, it votes: its value times one weight per class."),
                (max(stays + 2, 34), f"From channel {stays} on the {d['label']} is ahead, and it stays ahead."),
                (74, "The ten sums stand in ten registers. Five of them take a product in one clock, the other five in the next."),
                (first, f"All 128 channels have voted. {wait} clocks later the first logit is there, then one in every clock: to the checker, and a copy to the producer."),
                (said, f"The {d['label']} leads by {group(d['margin'])}. With {group(d['enough'])} or more this would be the final answer. It is not enough, so the relations are asked for.")])
    return F
