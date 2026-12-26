"""Films of the whole accelerator: one digit from the first pixel to the last word, six of them back to back, and the deadline."""
from __future__ import annotations

from bisect import bisect_right

from film import (BAD, BASE, BASE_BG, BG, DIM, FAST, FAST_BG, INK, LINE, MARK, PANEL, PEN, SOFT, TRUST, TRUST_BG, W, Film,
                  cycles, data, group, heat, mix, pixels, png)


def journey() -> Film:
    d = data("journey")
    # how fast the film runs: the base engine 200 clocks per frame, the relations 40
    clock = [*range(0, 30200, 200), *range(30200, 35240, 40)]
    clock += [clock[-1]] * 18
    n, turn, end = len(clock), 151, len(clock) - 18
    F = Film("journey", 884, n, 0.11, "One digit through the accelerator",
             "A handwritten 2 goes through the whole accelerator. Its pixels come in row by row and seven stages of the base engine fill their maps at the same "
             "time; the sixteen tokens of the last map go to the producer; the base logits come out with the 2 only narrowly ahead; the producer claims two "
             "neighbours for every token, the checker grants each claim, reads the payload rows and commits the correction, which widens the lead.", rest=n - 1)
    F.frame("One digit, 35,174 clocks", "A handwritten 2 through the whole accelerator, as its Verilog computes it", clock)
    done = lambda when: [bisect_right(when, c) for c in clock]                          # noqa: E731
    since = lambda c: next(f for f in range(n) if clock[f] >= c)                         # noqa: E731
    F.text(W - 32, 82, "200 clocks per picture", size=14, color=SOFT, anchor="end", cls=F.show((0, turn)))
    F.text(W - 32, 82, "40 clocks per picture", size=14, color=SOFT, anchor="end", cls=F.show((turn, n)))
    # ---------------------------------------------------------------- the base engine
    top = 100
    F.rect(24, top, 1152, 226, BASE_BG, mix(BASE_BG, BASE, .35), rx=12)
    F.head(44, top + 29, "Base engine", "seven stages, all at work on the same image; a map fills as its places are computed", BASE)
    size, gap, x0, y0 = 118, 23.5, 44, top + 66
    boxes = [(x0 + k * (size + gap), y0) for k in range(8)]
    F.text(boxes[0][0], y0 - 9, "image", size=15, color=SOFT)
    row, col = d["sample"]
    places, side = [(row, col)], 32
    for m in d["maps"]:
        k = side // m["side"]
        places.append((places[-1][0] // k, places[-1][1] // k))
        side = m["side"]
    ready, rings = [cycles(d["pixels"])[row * 32 + col]], []
    for k, (x, y) in enumerate(boxes):
        side = 32 if k == 0 else d["maps"][k - 1]["side"]
        cell = size / side
        F.rect(x - 1, y - 1, size + 2, size + 2, BG, LINE, rx=3, sw=1)
        F.picture(x, y, size, png(pixels(d["picture"]) if k == 0 else heat(d["maps"][k - 1]["energy"])))
        have = done(cycles(d["pixels"]) if k == 0 else d["maps"][k - 1]["ready"])
        F.open(at=(x, y), clip=(size, size))
        F.rect(0, 0, size, size + 2, BG, rx=0, cls=F.move([(0, min((h // side + (1 if h % side else 0)) * cell, size + 2)) for h in have], 0))
        F.rect(0, 0, size, cell + 0.3, BG, rx=0, cls=F.move([(h % side * cell if h % side else size + 2, h // side * cell) for h in have], 0))
        F.close(clip=True)
        r, c = places[k]
        rings.append((x + (c + 0.5) * cell, y + (r + 0.5) * cell))
        if k:
            m = d["maps"][k - 1]
            ready.append(m["ready"][r * side + c])
            F.text(x, y - 9, f"stage {k - 1}", size=15, color=SOFT)
            F.text(x + size, y + size + 20, f"{m['channels']} × {side} × {side}", size=15, color=SOFT, anchor="end")
        else:
            F.text(x + size, y + size + 20, "3 × 32 × 32", size=15, color=SOFT, anchor="end")
    for k, (x, y) in enumerate(rings):                          # the marked sample, from map to map
        cls = F.show((since(ready[k]), n), fade=0.5)
        if k:
            F.path(f"M{rings[k - 1][0]:.1f},{rings[k - 1][1]:.1f} L{x:.1f},{y:.1f}", color=PEN, sw=1.8, dash="4 4", cls=cls)
    for k, (x, y) in enumerate(rings):
        side = 32 if k == 0 else d["maps"][k - 1]["side"]
        half = max(size / side / 2, 3.2)
        F.rect(x - half, y - half, 2 * half, 2 * half, "none" if side < 32 else MARK, PEN, rx=2, sw=2.6, cls=F.show((since(ready[k]), n), fade=0.5))
    # ---------------------------------------------------------------- the producer
    y1 = top + 240
    F.rect(24, y1, 410, 316, FAST_BG, mix(FAST_BG, FAST, .4), rx=12)
    F.head(44, y1 + 29, "Producer", "fast, not trusted", FAST)
    F.text(44, y1 + 60, "trunk: q, k, payload", size=15, color=SOFT)
    F.text(44, y1 + 79, "of 16 tokens", size=15, color=SOFT)
    c = 32
    for i in range(16):
        x, y = 44 + i % 4 * (c + 4), y1 + 94 + i // 4 * (c + 4)
        F.rect(x, y, c, c, BG, LINE, rx=4, sw=1)
        F.rect(x, y, c, c, FAST, rx=4, cls=F.show((since(d["trunk"][i][1]), n), fade=0.6), extra=' fill-opacity=".85"')
        F.text(x + c / 2, y + 22, i, size=15, anchor="middle", color=SOFT)
        F.text(x + c / 2, y + 22, i, size=15, anchor="middle", color=BG, weight=600, cls=F.show((since(d["trunk"][i][1]), n)))
        if i == d["token"]:
            F.rect(x - 2, y - 2, c + 4, c + 4, "none", MARK, rx=5, sw=3.5)
    bx, bw = 212, 204
    F.text(bx, y1 + 60, "bounds on 15 scores", size=15, color=SOFT)
    begin = [since(q["begins"]) for q in d["claims"]] + [since(d["end"][0])]
    for s in range(15):
        F.path(f"M{bx - 4},{y1 + 97 + s * 11.6:g} h{bw + 8}", color=mix(FAST_BG, FAST, .16), sw=1)
    for k, q in enumerate(d["claims"]):
        cls = F.show((begin[k], begin[k + 1] if k + 1 < len(d["claims"]) else n))
        F.open(cls)
        F.text(bx, y1 + 79, f"for token {q['token']}: {q['members'][0]} and {q['members'][1]}", size=15, color=FAST, weight=600)
        a, b = min(q["lower"]), max(q["upper"])
        for s in range(15):
            x, w = bx + (q["lower"][s] - a) / (b - a) * bw, (q["upper"][s] - q["lower"][s]) / (b - a) * bw
            F.rect(x - max(6 - w, 0) / 2, y1 + 93 + s * 11.6, max(w, 6), 8, FAST if s in q["slots"] else "#8d96a6", rx=2)
        F.close()
    F.text(44, y1 + 268, "to the checker:", size=15, color=SOFT)
    F.text(44, y1 + 296, "a claim per token, and no answer comes back", size=15, color=SOFT)
    # ---------------------------------------------------------------- the claims on their way
    qx, qy = 448, y1
    F.rect(qx, qy, 132, 316, PANEL, LINE, rx=12)
    F.text(qx + 66, qy + 29, "queue", size=16, color=SOFT, anchor="middle")
    F.text(qx + 66, qy + 49, "claims that wait", size=15, color=SOFT, anchor="middle")
    for k, q in enumerate(d["claims"]):
        sent, taken = since(q["sent"][1]), since(q["taken"][0])
        taken = max(taken, sent + 1)
        where = []
        for f in range(n):
            ahead = sum(1 for p in d["claims"][:k] if since(p["taken"][0]) > f)
            where.append((0 if sent <= f < taken else -70 if f < sent else 78, ahead * 40))
        cls = F.move(where, ease=0.9, opacity=[0 if f < sent - 1 or f >= taken + 2 else 1 for f in range(n)])
        F.open(cls)
        F.rect(qx + 22, qy + 66, 88, 32, FAST, rx=6)
        F.text(qx + 66, qy + 88, f"claim {q['token']}", size=15, color=BG, weight=600, anchor="middle")
        F.close()
    # ---------------------------------------------------------------- the checker
    cx = 594
    F.rect(cx, y1, 330, 316, TRUST_BG, mix(TRUST_BG, TRUST, .4), rx=12)
    F.head(cx + 20, y1 + 29, "Checker", "trusted: computes it again", TRUST)
    F.text(cx + 20, y1 + 60, "granted: who listens to whom", size=15, color=SOFT)
    g, gx, gy = 224, cx + 20, y1 + 74
    F.rect(gx - 1, gy - 1, g + 2, g + 2, BG, LINE, rx=4, sw=1)
    for t in range(16):
        F.circle(gx + (t % 4 + .5) * g / 4, gy + (t // 4 + .5) * g / 4, 7, LINE)
    F.picture(gx, gy, g, png([[tuple(255 - (255 - v) * 38 // 100 for v in p) for p in r] for r in pixels(d["picture"])]), cls=F.show((since(d["base"][-1]), n), fade=0.8))
    at = lambda t: (gx + (t % 4 + .5) * g / 4, gy + (t // 4 + .5) * g / 4)               # noqa: E731
    for t in range(16):
        F.circle(*at(t), 5, SOFT, cls=F.show((since(d["base"][-1]), n), fade=0.8))
    for q in d["claims"]:
        cls = F.show((since(q["verdict"]), n), fade=0.7)
        for j in q["members"]:
            (xa, ya), (xb, yb) = at(q["token"]), at(j)
            F.path(f"M{xa:.1f},{ya:.1f} L{xb:.1f},{yb:.1f}", color=TRUST, sw=1.9, cls=cls)
        F.circle(*at(q["token"]), 7, TRUST, cls=cls)
    read = {t: since(a) for t, a, _ in d["rows"]}
    for t, f in read.items():
        F.circle(*at(t), 13, BG, cls=F.show((f, n), fade=0.7), stroke=TRUST, sw=3)
        F.text(at(t)[0], at(t)[1] + 5, t, size=14, weight=650, anchor="middle", color=TRUST, cls=F.show((f, n), fade=0.7))
    F.text(cx + 258, y1 + 88, "rows read", size=14, color=SOFT)
    for k, (t, f) in enumerate(sorted(read.items(), key=lambda v: v[1])):
        F.rect(cx + 258, y1 + 98 + k * 29, 52, 23, TRUST, rx=5, cls=F.show((f, n), fade=0.6))
        F.text(cx + 284, y1 + 115 + k * 29, t, size=15, color=BG, weight=600, anchor="middle", cls=F.show((f, n), fade=0.6))
    over = since(d["out"][0])
    F.rect(cx + 252, y1 + 258, 66, 40, BG, TRUST, rx=8, sw=1.5)
    F.rect(cx + 252, y1 + 258, 66, 40, TRUST, rx=8, cls=F.show((over, n), fade=0.6))
    F.text(cx + 285, y1 + 283, "Commit", size=15, anchor="middle", color=SOFT)
    F.text(cx + 285, y1 + 283, "Commit", size=15, anchor="middle", color=BG, weight=650, cls=F.show((over, n), fade=0.6))
    # ---------------------------------------------------------------- the result
    rx = 938
    F.rect(rx, y1, 238, 316, PANEL, LINE, rx=12)
    F.head(rx + 18, y1 + 29, "Result", "ten logits")
    z, dz = d["logits"], d["dz"]
    zero, scale = rx + 118, 102 / 2400
    F.path(f"M{zero},{y1 + 44} V{y1 + 268}", color=LINE, sw=1.2)
    for k in range(10):
        y = y1 + 46 + k * 22.4
        F.text(rx + 18, y + 14, k, size=15, weight=650 if k == d["label"] else 400, color=INK if k == d["label"] else SOFT)
        F.open(at=(zero, y))
        come = since(d["base"][1 + k])
        fix = since(d["out"][2 + k])
        F.rect(0, 0, 100, 15, BASE, rx=0, cls=F.bar([0 if f < come else (z[k] if f < fix else z[k] + dz[k]) * scale / 100 for f in range(n)], ease=0.8), extra=' fill-opacity=".9"')
        F.close()
    second = lambda v: sorted(v)[-2]                                                       # noqa: E731
    lead, wide = max(z) - second(z), max(a + b for a, b in zip(z, dz)) - second([a + b for a, b in zip(z, dz)])
    F.text(rx + 18, y1 + 297, f"the 2 leads by {group(lead)}", size=16, weight=600, color=BASE, cls=F.show((since(d["base"][-1]), over)))
    F.text(rx + 18, y1 + 297, f"the 2 leads by {group(wide)}", size=16, weight=600, color=TRUST, cls=F.show((over + 1, n)))
    # ---------------------------------------------------------------- when each part is at work
    y2, lx, lw = y1 + 334, 150, W - 32 - 150
    lanes = [("pixels", BASE, [(cycles(d["pixels"])[0], cycles(d["pixels"])[-1])]), ("base engine", BASE, [(d["maps"][0]["ready"][0], d["base"][-1])]),
             ("trunk", FAST, [(a - 228, b) for a, b in d["trunk"]]), ("claims", FAST, [(q["begins"], q["sent"][1]) for q in d["claims"]]),
             ("checker", TRUST, [(q["taken"][0], q["verdict"]) for q in d["claims"]] + [(d["end"][2], d["out"][-1])])]
    place = lambda c: lx + lw * (bisect_right(clock[:end], c) - 1 + 1) / n                # noqa: E731
    for k, (name, colour, spans) in enumerate(lanes):
        y = y2 + 6 + k * 20
        F.text(32, y + 13, name, size=15, color=SOFT)
        F.rect(lx, y + 1, lw, 14, PANEL, rx=2)
        for a, b in spans:
            F.rect(place(a), y + 2, max(place(b) - place(a) - 1, 1.6), 12, colour, rx=1.5, extra=' fill-opacity=".8"')
    F.open(at=(lx, y2))
    F.rect(0, 0, 2.5, 110, INK, rx=1, cls=F.move([(lw * (f + 1) / n, 0) for f in range(n)], ease=1.0))
    F.close()
    F.probe("pixels taken", "stage0.s_valid and s_ready", done(cycles(d["pixels"])))
    for k, m in enumerate(d["maps"]):
        F.probe(f"places of stage {k}", f"stage{k}.m_valid and m_ready, {m['channels']} channels each", done(m["ready"]))
    F.probe("tokens through the trunk", "their payload rows are written", done([t[1] for t in d["trunk"]]))
    F.probe("claims sent", "relation_path.pw_tvalid and pw_tready", done([q["sent"][1] for q in d["claims"]]))
    F.probe("claims with a verdict", "a counter in the checker", done([q["verdict"] for q in d["claims"]]))
    F.probe("payload rows read", "relation_path.pb_en", done([r[2] for r in d["rows"]]))
    F.probe("words of the result", "relation_path.co_tvalid and co_tready", done(d["out"]))
    exit_ = since(d["base"][-1])
    F.captions([(0, "The pixels come in row by row. No stage waits for a whole map: each begins as soon as the first window of its input is there."),
                (30, "Yellow marks one pixel and the place it leads to in every map. The last map has 16 places, the tokens."),
                (since(d["trunk"][0][1]), "Each finished token goes to the producer at once. Its trunk makes q, k and the payload while the engine still computes the next one."),
                (exit_, f"The base logits are there: a 2, but it leads by {group(lead)} only, and {group(d['exit_margin'])} would be enough to leave now. So the relations are asked for."),
                (exit_ + 22, "For one token after the other the producer bounds 15 scores, picks two neighbours and sends a claim. The checker is slower and trusts nothing: it computes every claim again."),
                (since(d["claims"][9]["verdict"]), "A granted claim opens the payload rows of its two neighbours, and only those. Five rows are read for all sixteen tokens."),
                (over - 2, f"One Commit, and the correction is visible: now the 2 leads by {group(wide)}. Had anything failed, the base logits would have left unchanged.")], bar=False)
    return F


def stream() -> Film:
    d = data("stream")
    n_im, last = len(d["images"]), d["out"][-1][1]
    per = 480
    clock = [*range(0, last + per, per)]
    clock += [clock[-1]] * 14
    n = len(clock)
    F = Film("stream", 806, n, 0.1, "Six digits at once in one pipeline",
             "Six digits enter one behind the other. While the first is still in the last stages, the second is already in the first ones, so an image takes more than "
             "30,000 clocks and yet a new one begins every 21,141. Digits the network is sure of leave without relation work.", rest=n - 1, enter=3)
    every = d["base"][1][1] - d["base"][0][1]
    F.frame("Six digits in one pipeline", f"An image takes more than 30,000 clocks, and a new one begins every {group(every)}", clock, unit=f"{per} clocks per picture")
    top = 104
    tint = ["#6d4bc3", "#b0336f", "#7b6a12", "#31708f", "#8a4b2a", "#56606f"]          # one colour per digit, always with its picture or its number
    pics = [png(pixels(p)) for p in d["pictures"]]
    # ---- where every digit is now
    F.rect(24, top, 1152, 252, PANEL, LINE, rx=12)
    F.head(44, top + 29, "Where every digit is", "a part shows the image it works on; two at once where one ends and the next begins")
    parts = [("pixels", d["image"])] + [(f"stage {i}", s) for i, s in enumerate(d["stages"])] + [("trunk", d["trunk"]), ("claims", d["certification"])]
    behind: list = []
    for f in range(n_im):                                       # from the first record of a digit to its result
        mine = [c for c in d["checked"] if d["certification"][f] and d["certification"][f][0] <= c[0] <= d["out"][f][1]]
        behind.append([mine[0][0], d["out"][f][1]] if mine else [d["base"][f][0], d["out"][f][1]])
    parts.append(("checker", behind))
    step = 1112 / len(parts)
    size = 74
    for k, (name, spans) in enumerate(parts):
        x = 44 + k * step
        colour, back = (BASE, BASE_BG) if k < 8 else (FAST, FAST_BG) if k < 10 else (TRUST, TRUST_BG)
        F.rect(x, top + 46, step - 8, 186, back, mix(back, colour, .4), rx=8, sw=1.3)
        F.text(x + (step - 8) / 2, top + 66, name, size=15, weight=600, color=colour, anchor="middle")
        for f, span in enumerate(spans):
            if span is None:
                continue
            a, b = F.since(span[0]), max(F.since(span[1]), F.since(span[0]) + 2)
            cls = F.show((a, b), fade=0.8)
            y = top + 74 + f % 2 * (size + 3)
            F.open(cls)
            F.picture(x + (step - 8 - size) / 2, y, size, pics[f])
            F.rect(x + (step - 8 - size) / 2, y, size, size, "none", tint[f], rx=2, sw=3.5)
            F.close()
    # ---- the same as bars over time
    y1 = top + 266
    F.rect(24, y1, 842, 318, PANEL, LINE, rx=12)
    F.head(44, y1 + 29, "The same over time")
    F.text(846, y1 + 29, "base engine, then trunk and relations", size=15, color=SOFT, anchor="end")
    x0, w0 = 116, 734
    place = lambda c: x0 + w0 * min(c / clock[-1], 1)                                      # noqa: E731
    for f in range(n_im):
        y = y1 + 48 + f * 42
        F.picture(44, y, 34, pics[f])
        F.rect(44, y, 34, 34, "none", tint[f], rx=2, sw=2.5)
        F.path(f"M{x0},{y + 17} h{w0}", color=LINE, sw=1)
        F.rect(place(d["image"][f][0]), y + 3, place(d["base"][f][1]) - place(d["image"][f][0]), 13, tint[f], rx=2)
        F.rect(place(d["trunk"][f][0]), y + 18, place(d["trunk"][f][1]) - place(d["trunk"][f][0]), 13, mix(BG, tint[f], .55), rx=2)
        if d["certification"][f]:
            F.rect(place(d["certification"][f][0]), y + 18, place(d["out"][f][1]) - place(d["certification"][f][0]), 13, tint[f], rx=2)
        F.path(f"M{place(d['out'][f][1]):.1f},{y - 1} v35", color=INK, sw=2.4)
    F.open(at=(x0, y1 + 42))
    F.rect(0, 0, 2.5, 262, INK, rx=1, cls=F.move([(w0 * min(c / clock[-1], 1), 0) for c in clock], 1.0), extra=' fill-opacity=".55"')
    F.close()
    # ---- the results
    F.rect(880, y1, 296, 318, PANEL, LINE, rx=12)
    F.head(900, y1 + 29, "Results", "in the order they came")
    for f in range(n_im):
        y, cls = y1 + 48 + f * 42, F.show((F.since(d["out"][f][1]), n), fade=0.8)
        F.rect(900, y, 34, 34, BG, LINE, rx=5, sw=1)
        F.rect(900, y, 34, 34, tint[f], rx=5, cls=cls)
        F.text(917, y + 25, d["answers"][f], size=22, weight=700, color=BG, anchor="middle", cls=cls)
        F.text(944, y + 15, f"{group(d['ages'][f])} clocks", size=16, weight=600, cls=cls)
        F.text(944, y + 33, "sure: no relation work" if d["exits"][f] else "with its relations", size=14, color=SOFT, cls=cls)
    for k, (name, spans) in enumerate(parts):
        F.probe(name, "the digit it works on", [" ".join(str(d["labels"][f]) for f, s in enumerate(spans) if s and s[0] <= c <= s[1]) for c in clock])
    F.probe("results", "how many have left", [sum(1 for o in d["out"] if o[1] <= c) for c in clock])
    hard = [f for f in range(n_im) if not d["exits"][f]]
    F.captions([(0, "The first digit goes in. Its stages begin one after the other, each as soon as it has a window of the stage before."),
                (F.since(d["image"][1][0]), "The first pixels of the second digit follow while the first digit is still in all stages. Nothing waits for an image to be finished."),
                (F.since(d["out"][0][0]), f"A {d['labels'][0]}, and the network is sure: the result leaves after {group(d['ages'][0])} clocks, and no claim was needed."),
                (F.since(d["certification"][hard[0]][0]), f"The {d['labels'][hard[0]]} is not that clear and asks for relations. Meanwhile the base engine works on the next two digits: it never waits for the relation path."),
                (F.since(d["out"][hard[0]][1]) + 6, f"So the relations change when one result leaves, and not how many leave in a second: at 200 MHz about {200_000_000 // every:,} images."),
                (n - 14, "All six answers are right, and each is bit for bit the one of the integer reference.")])
    return F


def deadline() -> Film:
    d, good = data("deadline"), data("journey")
    start, late, out = d["entered"], d["expired"][0], d["out"]
    clock = [*range(0, 35200, 800), *range(35200, late - 40, 1600), *range(late - 10, out[-1] + 3, 2)]
    clock += [clock[-1]] * 12
    n = len(clock)
    slow = next(f for f in range(n) if clock[f] >= late - 10)
    F = Film("deadline", 700, n, 0.25, "What happens when nobody answers",
             "The same digit twice. With the producer the result leaves after 35,174 clocks. In the second run the producer never starts: a timer counts the age of the frame, "
             "and at 77,968 clocks the checker gives up waiting and sends the result of the base engine, before the deadline of 80,000.", rest=n - 1)
    F.frame("What if nobody answers?", "The same digit once more, with a producer that never starts", clock)
    top = 104
    F.rect(24, top, 1152, 196, PANEL, LINE, rx=12)
    F.head(44, top + 29, "The age of the frame", "one counter per frame, beside the data")
    x0, w0, full = 212, 930, d["limit"]
    place = lambda age: x0 + w0 * min(age / full, 1)                                       # noqa: E731
    ages = [max(c - start - 2, 0) for c in clock]
    for k, (name, two_, colour, stop) in enumerate((("with the", "producer", TRUST, good["age"]), ("the producer", "never starts", BAD, d["in_system"]))):
        y = top + 52 + k * 56
        F.text(44, y + 15, name, size=16, weight=600)
        F.text(44, y + 34, two_, size=16, weight=600)
        F.rect(x0, y, w0, 38, BG, LINE, rx=4, sw=1)
        F.open(at=(x0, y + 1))
        F.rect(0, 0, w0, 36, mix(BG, colour, .75), rx=0, cls=F.bar([min(a, stop) / full for a in ages], 1.0))
        F.close()
        done = next(f for f in range(n) if ages[f] >= stop - 4)
        F.text(place(stop) + (12 if k == 0 else -12), y + 25, f"result after {group(stop)} clocks", size=16, weight=650, color=colour if k == 0 else BG, anchor="start" if k == 0 else "end", cls=F.show((done, n), fade=0.5))
    for age, name, colour, up in ((d["age_when_expired"], f"timer: {group(d['age_when_expired'])}", FAST, True), (full, f"deadline: {group(full)}", INK, False)):
        F.path(f"M{place(age):.1f},{top + 44} V{top + 158}", color=colour, sw=2.4, dash="" if up else "6 5")
        F.text(place(age) - (4 if up else -4), top + 178, name, size=15, color=colour, anchor="end", weight=600)  if up else F.text(1156, top + 29, name, size=15, color=colour, anchor="end", weight=600)
    # ---- the gate
    y1 = top + 210
    F.rect(24, y1, 470, 254, TRUST_BG, mix(TRUST_BG, TRUST, .4), rx=12)
    F.head(44, y1 + 29, "Checker", "the run without a producer", TRUST)
    base = F.since(d["base"][1])
    for k, (name, f) in enumerate((("base logits", base), ("evidence", None), ("claims", None), ("expired", slow + 5))):
        y = y1 + 46 + k * 48
        on = name == "expired"
        F.rect(44, y, 196, 40, BG, LINE, rx=8, sw=1.2)
        if f is not None:
            F.rect(44, y, 196, 40, FAST if on else BASE, rx=8, cls=F.show((f, n), fade=0.6))
            F.text(58, y + 26, name, size=17, weight=600, color=SOFT, cls=F.show((0, f)))
            F.text(58, y + 26, name + (" = 1" if on else ", 10 words"), size=17, weight=600, color=BG, cls=F.show((f, n)))
        else:
            F.text(58, y + 26, name + ": none", size=17, color=DIM)
    F.para(262, y1 + 72, "It looks at its two streams without waiting for them, and between any two looks it asks the timer.", 214, size=16, color=SOFT)
    F.text(262, y1 + 196, "age", size=16, color=SOFT)
    F.roll(474, y1 + 222, [group(min(a, d["in_system"])) for a in ages], size=30, weight=700, anchor="end")
    # ---- the way out
    F.rect(508, y1, 668, 254, PANEL, LINE, rx=12)
    F.head(528, y1 + 29, "The result", "the logits of the base engine, unchanged")
    z = good["logits"]
    for k in range(12):
        x, y = 528 + k % 4 * 159, y1 + 46 + k // 4 * 52
        f = next(g for g in range(n) if clock[g] >= out[k])
        cls = F.show((f, n), fade=0.4)
        F.rect(x, y, 150, 44, BG, LINE, rx=6, sw=1)
        F.rect(x, y, 150, 44, BASE_BG, BASE, rx=6, sw=1.5, cls=cls)
        F.text(x + 75, y + 28, "header" if k == 0 else "flags: late" if k == 1 else group(z[k - 2]), size=18, anchor="middle", mono=k > 1, weight=650 if k == 4 else 400, cls=cls)
    F.text(528, y1 + 228, f"complete {d['in_system'] - d['age_when_expired']} clocks after the timer, {group(d['limit'] - d['in_system'])} before the deadline", size=17, weight=600, color=TRUST, cls=F.show((n - 13, n)))
    F.probe("deadline_timer.elapsed", "the age of the frame", [min(a, d["in_system"]) for a in ages])
    F.probe("relation_path.expired", "the timer's one wire to the checker", [int(d["expired"][0] <= c <= d["expired"][1]) for c in clock])
    F.probe("words of the result", "relation_path.co_tvalid and co_tready", [sum(1 for o in out if o <= c) for c in clock])
    F.captions([(0, "The age of a frame is counted from the header of its image. In both runs the base logits are there after about 30,000 clocks."),
                (F.since(35200), "With the producer the relations are done and the corrected result has left. Without it the checker waits: no evidence has come, and no claim."),
                (F.since(35200) + 12, "It cannot be held up, though. The producer has no wire to the timer, to the base logits or to the way out."),
                (slow, f"The clock is slow again, two per step. At an age of {group(d['age_when_expired'])} the timer says expired, {group(d['limit'] - d['age_when_expired'])} clocks before the deadline."),
                (slow + 14, "The checker sees it at its next look, computes nothing more, and sends what the base engine said. A frame always has a result, and in time.")])
    return F
