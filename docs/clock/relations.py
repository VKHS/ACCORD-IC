"""Films of the relation path: a token becomes numbers, bounds become a claim, the claim is checked, and the correction is committed."""
from __future__ import annotations

from film import (BAD, BAD_BG, BASE, BG, DIM, FAST, FAST_BG, INK, LINE, MARK, MARK_BG, PANEL, PEN, SOFT, TRUST, TRUST_BG, W, Film,
                  data, group, mix, signs)


def trunk() -> Film:
    d = data("trunk")
    i, (a, b), start = d["token"], d["sums"], min(d["begins"])
    evidence, stored = d["evidence"], d["stored"]
    step = [*range(16), *(8 * r + 7 for r in range(2, 28))]
    clock = [start + s for s in step] + [c for c, _ in evidence] + [c for c, _, _ in stored]
    clock += [clock[-1]] * 7
    n, sums = len(clock), len(step)
    sent, held = sums + len(evidence), sums + len(evidence) + len(stored)
    step += [223] * (n - sums)
    F = Film("trunk", 800, n, 0.45, "A token becomes a query, a key and a payload",
             "The trunk of the producer. In every clock sixteen entries of token 6 meet two rows of weights, 32 products; after eight clocks two sums are complete. "
             "After 224 clocks the token has its q, its k and its payload; the scores go to the checker as evidence, the payload into the payload buffer.", rest=held, enter=2)
    F.frame(f"Token {i} becomes q, k and a payload", "The trunk of the producer: 32 products in every clock, 224 clocks for a token", clock)
    F.text(W - 32, 82, "8 clocks per picture", size=14, color=SOFT, anchor="end", cls=F.show((16, sums)))
    top = 104
    # ---- the token and the weights
    F.rect(24, top, 570, 372, FAST_BG, mix(FAST_BG, FAST, .4), rx=12)
    F.head(44, top + 29, f"Token {i}", "128 entries of 8 bits, sixteen in every clock", FAST)
    cw, ch = 33.2, 19
    for r in range(8):
        for k in range(16):
            F.rect(44 + k * cw, top + 44 + r * (ch + 2), cw - 2, ch, signs(d["lattice"][r * 16 + k], 110), LINE, rx=2, sw=.6)
    F.open(at=(44, top + 44))
    F.rect(-3, -2.5, 16 * cw + 4, ch + 5, "none", INK, rx=4, sw=2.5,
           cls=F.move([(0, (s % 8) * (ch + 2)) for s in step], 0.35, opacity=[int(f < sums) for f in range(n)]))
    F.close()
    y = top + 262
    F.text(44, y - 24, "the sixteen entries, and the weights they meet in this clock, for q and for k", size=15, color=SOFT, cls=F.show((0, 8)))
    for yy, colour, row in ((y, INK, d["lattice"]), (y + 27, FAST, d["weights"][0]), (y + 54, FAST, d["weights"][1])):
        for k in range(16):
            F.roll(44 + (k + 1) * cw - 3, yy, [str(row[s % 8 * 16 + k]).replace("-", "\u2212") if f < 8 else "" for f, s in enumerate(step)],
                   size=14, color=colour, anchor="end", width=cw + 3)
    F.open(F.show((8, sums)))
    F.para(44, y - 8, "The same 128 entries come round again for every pair of sums, each time with other weights: 16 rounds for q and k, 12 more for the 24 bytes of the payload.",
           530, size=17, color=SOFT)
    F.close()
    F.open(F.show((sums, n)))
    F.para(44, y - 8, "The 28 rounds are done. The trunk is free for the next token, which the base engine is still computing.", 530, size=17, color=SOFT)
    F.close()
    F.text(44, top + 352, "round", size=16, color=SOFT)
    F.roll(130, top + 353, [f"{s // 8 + 1}" for s in step], size=20, weight=650, anchor="end")
    F.text(138, top + 352, "of 28, step", size=16, color=SOFT)
    F.roll(250, top + 353, [f"{s % 8 + 1}" for s in step], size=20, weight=650, anchor="end")
    F.text(258, top + 352, "of 8", size=16, color=SOFT)
    # ---- the two sums
    F.rect(608, top, 568, 122, PANEL, LINE, rx=12)
    F.head(628, top + 29, "Two running sums", "each takes 16 products in a clock")
    turn = next(f for f in range(n) if step[f] >= 128)
    for k, v in enumerate((a, b)):
        x = 628 + k * 272
        F.rect(x, top + 46, 256, 56, BG, LINE, rx=8, sw=1.2)
        F.text(x + 14, top + 81, "for q" if k == 0 else "for k", size=16, color=SOFT, cls=F.show((0, turn)))
        F.text(x + 14, top + 81, "for a byte", size=16, color=SOFT, cls=F.show((turn, n)))
        F.roll(x + 242, top + 83, [group(v[s]) for s in step], size=27, weight=650, color=FAST, anchor="end")
    # ---- what comes out
    F.rect(608, top + 136, 568, 236, PANEL, LINE, rx=12)
    F.head(628, top + 165, "What the token has", "a sum, shifted, rounded, cut to its format")

    def ready(r: int) -> int:
        """The picture behind the last clock of round r."""
        return next(f for f in range(n) if step[f] == 8 * r + 7) + (1 if r < 2 else 0)
    for name, values, yy in (("q", d["q"], top + 182), ("k", d["k"], top + 222)):
        F.text(628, yy + 22, name, size=18, weight=650)
        for k, v in enumerate(values):
            x = 648 + k * 32
            F.rect(x, yy, 30, 32, BG, LINE, rx=3, sw=.8)
            cls = F.show((ready(k), n))
            F.rect(x, yy, 30, 32, signs(v, 512), rx=3, cls=cls)
            F.text(x + 15, yy + 21, str(v).replace("-", "\u2212"), size=12, anchor="middle", mono=True, cls=cls)
    F.text(628, top + 282, "payload", size=18, weight=650)
    F.text(704, top + 282, "24 bytes; q and k: 16 numbers of 10 bits each", size=15, color=SOFT)
    for k, v in enumerate(d["payload"]):
        x, yy = 648 + k % 12 * 42.6, top + 294 + k // 12 * 33
        F.rect(x, yy, 40, 29, BG, LINE, rx=3, sw=.8)
        cls = F.show((ready(16 + k // 2), n))
        F.rect(x, yy, 40, 29, signs(v, 60, TRUST, FAST), rx=3, cls=cls)
        F.text(x + 20, yy + 20, str(v).replace("-", "\u2212"), size=15, anchor="middle", mono=True, cls=cls)
    # ---- where it goes
    y2 = top + 386
    F.rect(24, y2, 700, 202, PANEL, LINE, rx=12)
    F.head(44, y2 + 29, "To the checker, as evidence", "two numbers in a word, a word every second clock")
    for k in range(16):
        x, yy = 44 + k % 4 * 167, y2 + 44 + k // 4 * 37
        cls = F.show((sums + k, n), fade=0.4)
        F.rect(x, yy, 158, 31, BG, LINE, rx=4, sw=1)
        F.rect(x, yy, 158, 31, FAST_BG, FAST, rx=4, sw=1.4, cls=cls)
        pair = (d["q"] if k < 8 else d["k"])[2 * (k % 8):2 * (k % 8) + 2]
        F.text(x + 10, yy + 21, "q" if k < 8 else "k", size=15, color=SOFT)
        for j, v in enumerate(pair):
            F.text(x + 86 + j * 60, yy + 21, str(v).replace("-", "\u2212"), size=16, mono=True, anchor="end", cls=cls)
    F.rect(738, y2, 438, 202, PANEL, LINE, rx=12)
    F.head(758, y2 + 29, "Into the payload buffer", "a word per clock")
    for k, (_, at, w) in enumerate(stored):
        x, yy = 758 + k % 2 * 203, y2 + 44 + k // 2 * 37
        cls = F.show((sent + k, n), fade=0.4)
        F.rect(x, yy, 195, 31, BG, LINE, rx=4, sw=1)
        F.rect(x, yy, 195, 31, TRUST_BG if k < 6 else MARK_BG, TRUST if k < 6 else PEN, rx=4, sw=1.4, cls=cls)
        F.text(x + 10, yy + 21, at, size=15, color=SOFT, mono=True)
        what = (" ".join(str(v).replace("-", "\u2212") for v in d["payload"][4 * k:4 * k + 4]) if k < 6
                else f"CRC {w & 0xFFFF:04x}, token {w >> 16}" if k == 6 else "frame 0, epoch 0")
        F.text(x + 185, yy + 21, what, size=15, mono=k < 6, anchor="end", cls=cls)
    ra, rb = d["registers"]
    F.probe(f"producer {ra}", "the running sum for q, then for a byte", [a[s] if f < sums else None for f, s in enumerate(step)])
    F.probe(f"producer {rb}", "the running sum for k, then for a byte", [b[s] if f < sums else None for f, s in enumerate(step)])
    F.probe("relation_path.pe_tdata", "the evidence word", [f"{evidence[f - sums][1]:08x}" if sums <= f < sent else None for f in range(n)])
    F.probe("relation_path.pa_addr / 4", "where a payload word goes", [stored[f - sent][1] if sent <= f < held else None for f in range(n)])
    F.probe("relation_path.pa_din", "the payload word", [f"{stored[f - sent][2]:08x}" if sent <= f < held else None for f in range(n)])
    F.captions([(0, "In every clock sixteen entries of the token meet two rows of weights at once. One multiplier forms two of the products, so sixteen of them make 32."),
                (8, "After eight clocks two sums are complete: a coordinate of q and the same one of k. The next two begin without a pause."),
                (16, "The film runs eight times as fast now. With every picture two more numbers are ready, first of q and k, then the bytes of the payload."),
                (sums, "The scores go to the checker straight away, as evidence. It will compute the bounds from them itself."),
                (sent, "The payload does not go to the checker. It waits in the buffer with its tags, and only a granted claim may open it.")])
    return F


def scale(lower: list[int], upper: list[int], x: float, w: float):
    """Where a score lies on an axis of width w: from the second smallest bound of the pool to the largest. The one candidate that is far
    behind all others would take half of the axis; it is drawn at its left end."""
    lo, hi = sorted(lower)[1], max(upper)
    lo -= (hi - lo) // 25
    return lambda v: x + min(max((v - lo) / (hi - lo), 0), 1) * w


def bounds() -> Film:
    d = data("bounds")
    i, pool, members, reg = d["token"], d["pool"], d["members"], d["registers"]
    c1, c2 = reg["lower"][1], reg["lower2"][1]                  # when the first bound of each pass stands in its register
    n_pool, both = len(pool), (d["first"], d["last"])
    clock, what = [], []                                        # what: (phase, how many steps of it are done)
    for t in [*range(8), *range(11, 60, 4)]:
        clock.append(c1 + t)
        what.append(("first", t + 1))
    look = reg["frontier"][1]
    for k in (2, 5, 8, 11, 14, 14, 14, 14):
        clock.append(look + k)
        what.append(("look", k + 1))
    codes, gain = reg["codes"][1], reg["gain"][1]
    clock += [codes + 30, codes + 59]
    what += [("codes", 0), ("codes", 1)]
    for k in (2, 5, 8, 11, 14, 14, 14, 14, 14):
        clock.append(gain + k)
        what.append(("gain", k + 1))
    for t in range(3, 60, 4):
        clock.append(c2 + t)
        what.append(("second", t + 1))
    look2 = reg["frontier2"][1]
    for k in (2, 5, 8, 11, 14, 14, 14, 14):
        clock.append(look2 + k)
        what.append(("look2", k + 1))
    for c in d["record"]:
        clock.append(c)
        what.append(("record", c - d["record"][0] + 1))
    clock += [clock[-1]] * 7
    what += [("record", 8)] * 7
    n = len(clock)
    F = Film("bounds", 842, n, 0.4, "Which two of fifteen?",
             "The producer bounds the scores of 15 candidates from the upper 6 of their 10 bits, four coordinates per clock. Two candidates lead, but a third could "
             "still win. One more bit plane of the second candidate and of the query is read, all bounds are computed again, and the two are certain.", rest=n - 1, enter=2)
    F.frame("Which two of fifteen?", f"Token {i} looks for its two best neighbours, with 6 of the 10 bits of every number", clock)
    phase = lambda *names: [f for f in range(n) if what[f][0] in names]                  # noqa: E731
    span = lambda *names: (phase(*names)[0], phase(*names)[-1] + 1)                      # noqa: E731
    top = 104
    F.rect(24, top, 1152, 498, PANEL, LINE, rx=12)
    ax, aw = 232, 790
    at = scale(d["first"]["lower"][3::4], d["first"]["upper"][3::4], ax, aw)
    F.head(44, top + 29, "15 candidates", "a bar is where the score can lie, whatever the unread bits are")
    pitch, y0 = 27.6, top + 46
    seen = {p: [f for f in range(n) if what[f][0] == p] for p in ("first", "second")}
    # the frontier: the smallest bound of the two leaders and the largest one behind them
    low, high = d["first"]["lower"][3::4], d["first"]["upper"][3::4]
    low2, high2 = d["last"]["lower"][3::4], d["last"]["upper"][3::4]
    rival = max((s for s in range(n_pool) if s not in members), key=lambda s: high[s])
    for s, j in enumerate(pool):
        y = y0 + s * pitch
        lead = s in members
        F.path(f"M{ax - 6},{y + 13:.1f} H{ax + aw + 6}", color="#e3e7ee", sw=1)
        F.text(44, y + 19, f"token {j}", size=16, weight=650 if lead else 400, color=INK, cls=F.show((span("look")[0] + 4, n)) if lead else "")
        if lead:
            F.text(44, y + 19, f"token {j}", size=16, cls=F.show((0, span("look")[0] + 4)))
        # the bar: nothing, then the partial sums of its four words, then its place, then the narrower one
        states = []
        for f in range(n):
            p, k = what[f]
            words = k if p == "first" else 60
            done = min(max(words - 4 * s, 0), 4)
            if done == 0:
                states.append("opacity:0;transform:translate(" + f"{at(0):.1f}px,0px) scaleX(0.02)")
                continue
            lo, hi = d["first"]["lower"][4 * s + done - 1], d["first"]["upper"][4 * s + done - 1]
            if p in ("look2", "record") or (p == "second" and k >= 4 * s + 4):
                lo, hi = low2[s], high2[s]
            states.append(f"opacity:1;transform:translate({at(lo):.1f}px,0px) scaleX({max(at(hi) - at(lo), 5) / 100:.4f})")
        certain = span("look2")[0] + 4
        F.open(at=(0, y + 4))
        F.rect(0, 0, 100, 18, "#9aa5b8", rx=0, cls=F.keys(states, 0.5))
        F.close()
        if lead:
            F.open(at=(0, y + 4))
            F.rect(0, 0, 100, 18, FAST, rx=0, cls=F.keys([v if f >= span("look")[0] + 4 else v.replace("opacity:1", "opacity:0") for f, v in enumerate(states)], 0.5))
            F.close()
            F.text(1050, y + 19, "leads", size=16, color=FAST, weight=650, cls=F.show((span("look")[0] + 4, certain)))
            F.text(1050, y + 19, "certain", size=16, color=TRUST, weight=650, cls=F.show((certain, n)))
        if s == rival:
            F.text(1050, y + 19, "could still win", size=16, color=BAD, weight=650, cls=F.show((span("look")[0] + 4, certain)))
            F.text(1050, y + 19, "out", size=16, color=SOFT, cls=F.show((certain, n)))
        if high[s] < min(v for k, v in enumerate(low) if k != s):
            F.text(ax + 14, y + 19, "far below", size=15, color=SOFT, cls=F.show((next(f for f in range(n) if what[f] == ("first", 4 * s + 4)), n)))
        else:
            F.path(f"M{at(d['true'][s]):.1f},{y + 1:.1f} v24", color=INK, sw=2.4, cls=F.show((certain + 2, n)))
    second = min(members, key=lambda s: low[s])
    for v, w, colour in ((low[second], low2[second], FAST), (high[rival], high2[rival], BAD)):
        for value, when in ((v, (span("look")[0] + 4, span("second")[0])), (w, (certain, n))):
            F.path(f"M{at(value):.1f},{y0 - 6} V{y0 + 15 * pitch}", color=colour, sw=1.8, dash="6 5", cls=F.show(when))
    F.text(ax, top + 482, "small score", size=15, color=SOFT)
    F.text(ax + aw, top + 482, "large score", size=15, color=SOFT, anchor="end")
    # the row the hardware is at
    F.open(at=(30, y0))
    F.rect(0, 0, 1140, pitch, "none", INK, rx=5, sw=1.8,
           cls=F.move([(0, (min(max((what[f][1] - 1) // (4 if what[f][0] in ("first", "second") else 1), 0), 14)) * pitch) for f in range(n)], 0.3,
                      opacity=[int(what[f][0] in ("first", "second", "look", "gain", "look2")) for f in range(n)]))
    F.close()
    # ---- what the registers say
    y1 = top + 512
    F.rect(24, y1, 720, 118, FAST_BG, mix(FAST_BG, FAST, .4), rx=12)
    F.head(44, y1 + 29, "Producer", "the two running sums, one for each end of the bar", FAST)
    texts = []
    for f in range(n):
        p, k = what[f]
        if p in ("first", "second"):
            v = both[p == "second"]
            texts.append((group(v["lower"][k - 1]), group(v["upper"][k - 1])))
        else:
            texts.append(("", ""))
    for k, name in enumerate(("smallest", "largest")):
        x = 44 + k * 226
        F.rect(x, y1 + 46, 214, 52, BG, LINE, rx=8, sw=1.2)
        F.text(x + 12, y1 + 78, name, size=15, color=SOFT)
        F.roll(x + 202, y1 + 80, [t[k] for t in texts], size=21, weight=650, color=FAST, anchor="end")
    F.rect(500, y1 + 46, 224, 52, BG, LINE, rx=8, sw=1.2)
    F.text(512, y1 + 78, "coordinates", size=15, color=SOFT)
    F.roll(712, y1 + 79, [f"{4 * ((what[f][1] - 1) % 4)} to {4 * ((what[f][1] - 1) % 4) + 3}" if f in seen["first"][:8] else "all 16" if what[f][0] in ("first", "second") else "" for f in range(n)],
           size=18, weight=650, anchor="end")
    F.rect(758, y1, 418, 118, PANEL, LINE, rx=12)
    F.head(778, y1 + 29, "Bits that have been read")
    opened = d["opened"]
    for r, name in enumerate((f"q of token {i}", f"k of token {pool[opened]}", "all other k")):
        y = y1 + 53 + r * 22
        F.text(778, y + 11, name, size=15, color=SOFT)
        for b in range(10):
            x = 950 + b * 21
            F.rect(x, y - 3, 18, 16, FAST if b < 6 else BG, mix(BG, FAST, .5), rx=3, sw=1)
            if b == 6 and r < 2:
                F.rect(x, y - 3, 18, 16, MARK, PEN, rx=3, sw=1.5, cls=F.show((span("gain")[0] + 5, n)))
    def now(name: str) -> list:
        """What a running value of the two passes is in each frame."""
        return [both[what[f][0] == "second"][name][what[f][1] - 1] if what[f][0] in ("first", "second") else None for f in range(n)]
    for name, text in (("lo", "sum of the smallest products"), ("hi", "sum of the largest products"), ("lower", "with the bias: the lower end"), ("upper", "with the bias: the upper end")):
        F.probe(f"producer {reg[name][0]}", text, now(name))
    behind = {"look": high, "look2": high2}
    F.probe(f"producer {reg['frontier'][0]}", "the largest upper end outside the leading two",
            [max([behind[p][s] for s in range(k) if s not in members], default=None) if p in behind else None for p, k in what])
    F.probe(f"producer {reg['gain'][0]}", "the largest gain so far", [max([-1] + [g for g in d["gain"][:k]]) if p == "gain" else None for p, k in what])
    leaders, third = f"{pool[max(members, key=lambda s: low[s])]} and {pool[second]}", pool[rival]
    F.captions([(0, "Four coordinates in every clock, so a candidate is done after four. Every number is known to 6 of its 10 bits, so each product has a smallest and a largest value."),
                (8, "The film runs four times as fast now, a candidate per picture. While the bounds come in, two registers keep the best two."),
                (span("look")[0], f"A look at all bars: tokens {leaders} lead. But the bar of token {third} reaches past the lower end of {pool[second]}. It could still win."),
                (span("codes")[0], "So more has to be read, and as little as possible. For every candidate the hardware works out how much one more bit plane would help."),
                (span("gain")[0] + 5, f"It helps most at token {pool[opened]}. One more plane of its key is read, and with it the same plane of the query."),
                (span("second")[0], "A new plane of the query moves every bar, so all fifteen are computed again. Watch them become shorter."),
                (certain, "Now nothing can overtake the two, whatever the bits are that nobody has read. The black lines are the full 10-bit scores."),
                (span("record")[0], f"The claim leaves for the checker, eight words, one per clock: token {i} needs {leaders}. From the first bound to here it took {d['record'][0] - c1} clocks.")])
    return F


HEAD = "frame {frame}, epoch 0"


def claim() -> Film:
    d = data("claim")
    i, sent, took, words, rows = d["token"], d["sent"], d["taken"], d["words"], d["rows"]
    a, b = d["members"]
    clock = [sent[0] - 1, *sent, sent[-1] + 1, sent[-1] + 2, took[0] - 2, took[0] - 1]
    left_out = len(sent) + 3
    begin = len(clock)
    clock += took
    seal = len(clock)
    clock += [took[-1] + k for k in (3, 6, 9, 12)]
    c0 = d["registers"]["lower"][1]
    look = len(clock)
    clock += [c0 + t for t in range(3, 60, 4)]
    verdict = len(clock)
    clock += [d["verdict"]] * 6
    read = len(clock)
    for r in rows:
        clock += [c + 1 for c in r["cycle"]] + [r["cycle"][-1] + 1] * 2
    clock += [clock[-1]] * 6
    n = len(clock)
    F = Film("claim", 860, n, 0.48, "A claim and the one that does not believe it",
             "The claim of token 6 goes as eight words from the producer through a queue to the checker. The checker verifies the digest, computes all bounds again "
             "from its own evidence, grants the claim, and only then reads the payload rows of the two neighbours, checking the tags of each.", rest=n - 1, enter=2)
    F.frame("A claim, and the one that checks it", f"Token {i} says: my neighbours are {a} and {b}. Eight words cross from the fast side to the trusted side", clock)
    top = 104
    # ---- the record, twice: as it leaves and as it arrives
    names = ["frame and epoch", f"token {i} asks for 2, claims 2", f"places in the pool: {d['slots'][0]} and {d['slots'][1]}", "planes read, keys 0 to 3", "planes read, keys 4 to 7",
             "planes read, keys 8 to 11", "planes read, keys 12 to 14", "digest of the words above"]
    for x, w, colour, tint, title, rest, start in ((24, 480, FAST, FAST_BG, "Producer", "sends", 1), (752, 424, TRUST, TRUST_BG, "Checker", "receives", begin)):
        F.rect(x, top, w, 312, tint, mix(tint, colour, .4), rx=12)
        F.head(x + 20, top + 29, title, rest, colour)
        for k, v in enumerate(words):
            y = top + 44 + k * 32
            cls = F.show((start + k + (0 if x > 100 else 0), n), fade=0.3)
            F.rect(x + 20, y, w - 40, 28, BG, LINE, rx=4, sw=1)
            F.rect(x + 20, y, w - 40, 28, mix(BG, colour, .1), colour, rx=4, sw=1.3, cls=cls if x > 100 else "")
            F.text(x + 32, y + 20, f"{v:08x}", size=16, mono=True, cls=cls if x > 100 else "", weight=600)
            if x < 100:
                F.text(x + 138, y + 20, names[k], size=16, color=SOFT)
    F.text(884, top + 63, "the header names the frame", size=15, color=SOFT, cls=F.show((begin, n)))
    # ---- the queue between them
    F.rect(518, top, 220, 312, PANEL, LINE, rx=12)
    F.head(538, top + 29, "Queue")
    F.text(640, top + 29, "words wait", size=16, color=SOFT, cls=F.show((1, left_out)))
    wait = []
    for f in range(n):
        c = clock[f]
        wait.append(d["waiting"][min(max(c - sent[0], 0), 7)] if f < left_out else 0)
    F.roll(631, top + 30, [str(v) if 1 <= f < left_out else "" for f, v in enumerate(wait)], size=18, weight=650, anchor="end")
    for k in range(8):
        y = top + 44 + k * 32 + 14
        F.path(f"M508,{y} H748", color=mix(PANEL, INK, .12), sw=1.4, dash="3 5")
    for k in range(8):                                          # the words themselves
        y = top + 44 + k * 32 + 3
        go, come = 1 + k, begin + k
        F.open(F.move([(-110 if f < go else 0 if f < come else 170, 0) for f in range(n)], 0.7, opacity=[0 if f < go else 1 if f < come else 0 for f in range(n)]), at=(556, y))
        F.rect(0, 0, 144, 22, FAST, rx=5)
        F.text(72, 17, f"{words[k]:08x}", size=15, color=BG, weight=600, anchor="middle", mono=True)
        F.close()
    F.text(628, top + 302, f"{took[0] - sent[-1]} clocks in the queue", size=16, color=SOFT, anchor="middle", cls=F.show((left_out - 1, begin + 3)))
    # ---- the checks
    y1 = top + 326
    F.rect(24, y1, 566, 326, PANEL, LINE, rx=12)
    F.head(44, y1 + 29, "The checker computes it again", "from its own evidence", TRUST)
    low, high = d["bounds"]["lower"][3::4], d["bounds"]["upper"][3::4]
    at = scale(low, high, 126, 310)
    rival = max((s for s in range(15) if s not in d["slots"]), key=lambda s: high[s])
    for s, j in enumerate(d["pool"]):
        y = y1 + 44 + s * 17.6
        mine = s in d["slots"]
        F.text(44, y + 13, f"token {j}", size=14, color=INK if mine else SOFT, weight=650 if mine else 400)
        F.path(f"M122,{y + 8:.1f} H440", color="#e3e7ee", sw=1)
        F.rect(at(low[s]), y + 1.5, max(at(high[s]) - at(low[s]), 4), 13, TRUST if mine else "#9aa5b8", rx=2, cls=F.show((look + s, n), fade=0.5))
    second = min(d["slots"], key=lambda s: low[s])
    F.path(f"M{at(low[second]):.1f},{y1 + 40} V{y1 + 312}", color=TRUST, sw=1.6, dash="5 4", cls=F.show((verdict, n)))
    F.path(f"M{at(high[rival]):.1f},{y1 + 40} V{y1 + 312}", color=BAD, sw=1.6, dash="5 4", cls=F.show((verdict, n)))
    steps = [(seal + 1, "digest fits"), (seal + 2, "this frame"), (seal + 3, "2 were asked"), (verdict, "set is closed"), (verdict + 1, "flags are right")]
    for k, (f, name) in enumerate(steps):
        y = y1 + 52 + k * 33
        F.circle(464, y + 6, 9, BG, stroke=LINE, sw=1.5)
        F.circle(464, y + 6, 9, TRUST, cls=F.show((f, n), fade=0.5))
        F.path(f"M459.5,{y + 6} l3.4,3.6 l6,-7", color=BG, sw=2.2, cls=F.show((f, n), fade=0.5))
        F.text(479, y + 11, name, size=15, color=SOFT)
    F.rect(456, y1 + 240, 118, 62, BG, LINE, rx=8, sw=1.3)
    F.rect(456, y1 + 240, 118, 62, TRUST, rx=8, cls=F.show((verdict + 2, n), fade=0.6))
    F.text(515, y1 + 277, "grant?", size=19, weight=650, anchor="middle", color=DIM, cls=F.show((0, verdict + 2)))
    F.text(515, y1 + 277, "granted", size=19, weight=650, anchor="middle", color=BG, cls=F.show((verdict + 2, n), fade=0.6))
    # ---- the rows it opens
    F.rect(604, y1, 572, 326, TRUST_BG, mix(TRUST_BG, TRUST, .4), rx=12)
    F.head(624, y1 + 29, "Only now: two payload rows", "read through the guarded port", TRUST)
    for r, row in enumerate(rows):
        x, f0 = 624 + r * 270, read + r * 10
        F.text(x, y1 + 58, f"row of token {row['token']}", size=16, weight=650)
        for k in range(8):
            y = y1 + 68 + k * 30
            cls = F.show((f0 + k, n), fade=0.3)
            tag = k >= 6
            F.rect(x, y, 256, 26, BG, LINE, rx=4, sw=1)
            F.rect(x, y, 256, 26, MARK_BG if tag else BG, PEN if tag else TRUST, rx=4, sw=1.3, cls=cls)
            F.text(x + 10, y + 18, row["address"][k], size=14, color=SOFT, mono=True)
            what = (" ".join(f"{v}".replace("-", "\u2212") for v in row["payload"][4 * k:4 * k + 4]) if k < 6 else
                    f"CRC {row['words'][6] & 0xFFFF:04x}, token {row['words'][6] >> 16}" if k == 6 else "frame 0, epoch 0")
            F.text(x + 246, y + 18, what, size=15, mono=not tag, anchor="end", cls=cls)
        F.text(x + 128, y1 + 318, "tags are right", size=15, color=TRUST, weight=650, anchor="middle", cls=F.show((f0 + 9, n)))
    flow = lambda when, v: [v[when.index(c)] if c in when and f < read else None for f, c in enumerate(clock)]       # noqa: E731
    F.probe("relation_path.pw_tdata", "the word the producer sends", flow(sent, [f"{v:08x}" for v in words]))
    F.probe("relation_path.shell.occ_witness", "words in the queue", [v if 1 <= f < left_out else None for f, v in enumerate(wait)])
    F.probe("relation_path.sw_tdata", "the word the checker takes", flow(took, [f"{v:08x}" for v in words]))
    for name, reg in (("lower", d["registers"]["lower"]), ("upper", d["registers"]["upper"])):
        F.probe(f"checker {reg[0]}", f"the {name} end of a bound", [d["bounds"][name][clock[f] - c0] if look <= f < verdict else None for f in range(n)])
    seen = [(c + 1, at_, w) for r in rows for c, at_, w in zip(r["cycle"], r["address"], r["words"])]
    F.probe("relation_path.pb_addr / 4", "the payload word that was asked for", [next((a_ for c, a_, _ in seen if c == clock[f] and f >= read), None) for f in range(n)])
    F.probe("relation_path.pb_dout", "what the buffer gives", [next((f"{w:08x}" for c, _, w in seen if c == clock[f] and f >= read), None) for f in range(n)])
    F.captions([(0, "The claim is a record of eight words. It names the frame, the token, the two neighbours and the bit planes that were read. One word leaves per clock."),
                (left_out - 2, f"The checker is still at work on earlier claims. This one waits {took[0] - sent[-1]} clocks in the queue, and the producer goes on meanwhile."),
                (begin, "The checker takes the record, a word every second clock. The digest finds a word that was damaged on the way. It is no secret and gives no right."),
                (look, "Now the real check. All fifteen bounds are computed again from the scores the checker has itself, with the planes the record names."),
                (verdict, f"The lower end of token {d['pool'][second]} lies above the upper end of token {d['pool'][rival]}: the set is closed. The claim is granted, {d['verdict'] - took[-1]} clocks after its last word."),
                (read, "Before the grant the checker does not touch these rows. Now each word is copied and the tags are checked: frame, epoch, owner and CRC have to be right.")])
    return F


def forged() -> Film:
    d = data("forged")
    honest, lie = d["claims"]
    i, pool = d["token"], d["pool"]
    first = honest["taken"][0]
    rel = [c - first for c in honest["taken"]]
    assert rel == [c - lie["taken"][0] for c in lie["taken"]] and honest["bounds"][0][1] - first == lie["bounds"][0][1] - lie["taken"][0], "both claims are served in step"
    c0 = honest["bounds"][0][1] - first
    clock = [0, *rel, rel[-1] + 6, rel[-1] + 12]
    look = len(clock)
    clock += [c0 + t for t in range(3, 60, 4)]
    verdict = len(clock)
    after = [c - first for c in honest["reads"]]
    clock += [c0 + 71] * 7
    read = len(clock)
    clock += [c + 1 for c in after]
    clock += [clock[-1]] * 9
    n = len(clock)
    F = Film("forged", 770, n, 0.45, "The same claim with one neighbour exchanged",
             "Two claims for the same token go through the gate in step. One is honest. In the other a neighbour is exchanged and the digest is made to fit. The "
             "checker computes the bounds again, sees that the set is not closed, and refuses; no payload row is opened.", rest=n - 1, enter=2)
    F.frame("The same claim, with a lie in it", f"One neighbour of token {i} is exchanged, and the digest is made to fit", clock, unit="since the claim came")
    top = 104
    lower, upper = d["lower"], d["upper"]
    for side, (x, c, colour, tint, name) in enumerate(((24, honest, TRUST, TRUST_BG, "An honest claim"), (607, lie, BAD, BAD_BG, "A forged one"))):
        F.rect(x, top, 569, 540, PANEL, LINE, rx=12)
        F.head(x + 20, top + 29, name, f"token {i}: my neighbours are {c['members'][0]} and {c['members'][1]}", colour)
        for k, v in enumerate(c["words"]):
            xx, y = x + 20 + k % 4 * 133, top + 44 + k // 4 * 36
            differs = v != (honest if side else lie)["words"][k] and k > 0
            cls = F.show((1 + k, n), fade=0.3)
            F.rect(xx, y, 126, 30, BG, LINE, rx=5, sw=1)
            F.rect(xx, y, 126, 30, (MARK_BG if side else BG) if differs else BG, (PEN if side else colour) if differs else SOFT, rx=5, sw=1.4 if differs else 1, cls=cls)
            F.text(xx + 63, y + 21, f"{v:08x}", size=16, mono=True, weight=650 if differs else 400, anchor="middle", cls=cls)
        F.circle(x + 30, top + 132, 9, TRUST, cls=F.show((look - 2, n), fade=0.5))
        F.path(f"M{x + 25.5},{top + 132} l3.4,3.6 l6,-7", color=BG, sw=2.2, cls=F.show((look - 2, n), fade=0.5))
        F.text(x + 46, top + 137, "the digest fits" + (", of course" if side else ""), size=16, color=SOFT, cls=F.show((look - 2, n), fade=0.5))
        at = scale(lower, upper, x + 104, 440)
        slots = c["slots"]
        weakest = min(slots, key=lambda s: lower[s])
        rival = max((s for s in range(15) if s not in slots), key=lambda s: upper[s])
        for s, j in enumerate(pool):
            y = top + 156 + s * 18
            mine = s in slots
            F.text(x + 20, y + 13, f"token {j}", size=14, color=INK if mine else SOFT, weight=650 if mine else 400)
            F.path(f"M{x + 100},{y + 8} H{x + 548}", color="#e3e7ee", sw=1)
            F.rect(at(lower[s]), y + 1.5, max(at(upper[s]) - at(lower[s]), 4), 13, colour if mine else "#9aa5b8", rx=2, cls=F.show((look + s, n), fade=0.5))
        for v, c_ in ((lower[weakest], colour), (upper[rival], INK)):
            F.path(f"M{at(v):.1f},{top + 152} V{top + 428}", color=c_, sw=1.6, dash="5 4", cls=F.show((verdict, n)))
        ok = lower[weakest] > upper[rival]
        assert ok == (side == 0)
        F.text(x + 20, top + 452, f"token {pool[weakest]} at least {group(lower[weakest])}, token {pool[rival]} at most {group(upper[rival])}", size=16, cls=F.show((verdict + 1, n)))
        F.rect(x + 20, top + 466, 529, 56, BG, LINE, rx=8, sw=1.2)
        F.rect(x + 20, top + 466, 529, 56, colour, rx=8, cls=F.show((verdict + 2, n), fade=0.6))
        F.text(x + 38, top + 501, "granted" if ok else "refused", size=22, weight=700, color=BG, cls=F.show((verdict + 2, n), fade=0.6))
        if ok:
            for k in range(16):
                F.rect(x + 150 + k * 24 + k // 8 * 6, top + 482, 19, 24, mix(TRUST, BG, .25), rx=3, cls=F.show((verdict + 2, n)))
                F.rect(x + 150 + k * 24 + k // 8 * 6, top + 482, 19, 24, BG, rx=3, cls=F.show((read + k, n), fade=0.4))
        else:
            F.text(x + 140, top + 500, "the set is not closed; no row is opened", size=17, color=BG, cls=F.show((verdict + 2, n), fade=0.6))
    for c, name in ((honest, "honest"), (lie, "forged")):
        F.probe(f"sw_tdata, {name}", "the word of the claim", [f"{c['words'][f - 1]:08x}" if 1 <= f <= 8 else None for f in range(n)])
    for name, values, reg in (("lower", lower, honest["bounds"][0][0]), ("upper", upper, honest["bounds"][1][0])):
        F.probe(f"checker {reg}", f"the {name} end of a bound, the same in both", [values[f - look] if look <= f < verdict else None for f in range(n)])
    F.probe("pb_en, honest", "a payload word is read", [int(f >= read and f < read + 16) for f in range(n)])
    F.probe("pb_en, forged", "a payload word is read", [0] * n)
    k, old, new = d["exchanged"]
    shift = max(abs(p - q) for p, q in zip(honest["z"], lie["z"]))
    F.captions([(0, f"Both records come word by word. In the forged one, token {pool[old]} is replaced by token {pool[new]}, the third best. Yellow: the words that differ."),
                (look - 2, "A digest finds damage, not lies: whoever writes the record can write a digest that fits."),
                (look, "So the checker does not ask who wrote the claim. It computes the fifteen bounds again, for both in the same 60 clocks."),
                (verdict, f"In the forged claim token {pool[old]} stands outside, and it could score more than token {pool[new]}. The bits that were read do not prove this set."),
                (read, "The honest claim opens two payload rows, sixteen words. The forged one opens nothing: it has no entry in the table of grants."),
                (read + 9, f"The frame goes on without token {i}. The other fifteen claims are committed, no logit is more than {shift} away from the honest result, and no wrong neighbour is visible.")])
    return F


def commit() -> Film:
    d = data("commit")
    claims, head, fix, out = d["claims"], d["head"], d["correction"], d["out"]
    clock = []
    for q in claims:
        clock += [q["verdict"], q["end"]]
    end = len(clock)
    clock += [d["end"][0], d["end"][-1]]
    admit = len(clock)
    first, step = d["admission"]
    clock += [first + step * k for k in (3, 7, 11, 15)]
    pool = len(clock)
    clock += [head["cycle"] - 8, head["cycle"] - 2]
    vote_ = len(clock)
    clock += [fix["cycle"] + k for k in range(30)]
    judge = len(clock)
    clock += [out[0][0] - 6 + k for k in range(6)]
    go = len(clock)
    clock += [c for c, _ in out]
    clock += [clock[-1]] * 12
    n = len(clock)
    F = Film("commit", 830, n, 0.3, "One Commit",
             "Sixteen granted claims add their messages to a shadow state no port can read. Behind the last claim the correction of the ten logits is computed from it, "
             "five conditions are looked at, and one Commit makes it visible in the twelve words of the result.", rest=n - 1)
    F.frame("One Commit", "Sixteen messages gather in a state nobody sees, until everything is right at once", clock)
    top = 104
    # ---- the claims
    F.rect(24, top, 700, 128, TRUST_BG, mix(TRUST_BG, TRUST, .4), rx=12)
    F.head(44, top + 29, "Granted claims", "a message per token, from the payload rows of its neighbours", TRUST)
    for k, q in enumerate(claims):
        x = 44 + k * 41.4
        F.rect(x, top + 46, 37, 60, BG, LINE, rx=6, sw=1)
        F.rect(x, top + 46, 37, 60, mix(BG, TRUST, .3), TRUST, rx=6, sw=1.5, cls=F.show((2 * k, n), fade=0.5))
        F.rect(x, top + 46, 37, 60, TRUST, rx=6, cls=F.show((2 * k + 1, n), fade=0.8))
        F.text(x + 18.5, top + 82, q["token"], size=18, weight=600, anchor="middle", color=SOFT, cls=F.show((0, 2 * k + 1)))
        F.text(x + 18.5, top + 82, q["token"], size=18, weight=600, anchor="middle", color=BG, cls=F.show((2 * k + 1, n)))
    # ---- the shadow state
    F.rect(24, top + 142, 700, 254, PANEL, LINE, rx=12)
    F.head(44, top + 171, "Shadow state", "24 sums inside the checker; no port reads them")
    above, below = max(v for q in claims for v in q["pool"]), -min(v for q in claims for v in q["pool"])
    most = (above + below) / 172
    zero = top + 184 + above / most
    F.path(f"M44,{zero:.1f} H704", color=LINE, sw=1.4)
    have = [min((f + 1) // 2, 16) for f in range(n)]
    for c in range(24):
        F.open(at=(48 + c * 27.4, zero))
        F.rect(0, 0, 22, 100, TRUST, rx=0, extra=' fill-opacity=".85"',
               cls=F.keys([f"transform:scaleY({-(claims[h - 1]['pool'][c] / most / 100 if h else 0):.4f})" for h in have], 0.8))
        F.close()
    F.text(44, top + 384, "from now on: divided by 16, and what is below zero counts as nothing", size=15, color=SOFT, cls=F.show((pool, n)))
    F.text(44, top + 384, "each bar is one channel, summed over the tokens so far", size=15, color=SOFT, cls=F.show((0, pool)))
    # ---- the correction
    F.rect(738, top, 438, 396, PANEL, LINE, rx=12)
    F.head(758, top + 29, "Ten logits")
    F.rect(856, top + 18, 14, 13, BASE, rx=2)
    F.text(876, top + 29, "base engine", size=15, color=SOFT)
    F.rect(976, top + 18, 14, 13, TRUST, rx=2)
    F.text(996, top + 29, "with the correction", size=15, color=SOFT)
    base, dz = d["base"], d["dz"]
    total = [a + b for a, b in zip(base, dz)]
    size = 270 / (max(total) - min(total))
    mid = 890 - min(total) * size
    F.path(f"M{mid:.1f},{top + 44} V{top + 384}", color=LINE, sw=1.4)
    for b in range(10):
        y = top + 48 + b * 33.6
        F.text(758, y + 19, b, size=18, weight=700 if b == 2 else 400, color=INK if b == 2 else SOFT)
        F.open(at=(mid, y))
        F.rect(0, 0, 100, 13, BASE, rx=0, cls=F.bar([base[b] * size / 100] * n))
        partial = [0 if f < vote_ + 3 * b else base[b] + fix["values"][min(max(f - vote_, 0), 3 * b + 2)] for f in range(n)]
        F.rect(0, 14, 100, 13, TRUST, rx=0, cls=F.bar([v * size / 100 for v in partial], 0.7))
        F.close()
        F.text(870, y + 12, group(base[b]), size=14, color=BASE, anchor="end", mono=True, cls=F.show((0, vote_ + 3 * b)))
        F.text(870, y + 21, ("+" if dz[b] >= 0 else "") + group(dz[b]), size=16, color=TRUST, weight=650, anchor="end", mono=True, cls=F.show((vote_ + 3 * b + 2, n)))
    # ---- the five conditions
    y1 = top + 410
    F.rect(24, y1, 700, 176, TRUST_BG, mix(TRUST_BG, TRUST, .4), rx=12)
    F.head(44, y1 + 29, "Five conditions", "looked at together, at the end", TRUST)
    names = [("every set is", "as requested", admit + 3), ("every row was", "sound", judge), ("the correction", "is in range", vote_ + 29), ("the frame is", "in time", judge + 2), ("no fault", "was seen", judge + 3)]
    for k, (one, two_, f) in enumerate(names):
        x = 44 + k * 106
        F.rect(x, y1 + 46, 98, 110, BG, LINE, rx=8, sw=1.2)
        F.circle(x + 49, y1 + 74, 14, BG, stroke=LINE, sw=2)
        F.circle(x + 49, y1 + 74, 14, TRUST, cls=F.show((f, n), fade=0.6))
        F.path(f"M{x + 42},{y1 + 74} l5,5.4 l9.4,-11", color=BG, sw=3, cls=F.show((f, n), fade=0.6))
        F.text(x + 49, y1 + 118, one, size=14, anchor="middle", color=SOFT)
        F.text(x + 49, y1 + 136, two_, size=14, anchor="middle", color=SOFT)
    F.rect(576, y1 + 46, 130, 110, BG, LINE, rx=8, sw=1.6)
    F.rect(576, y1 + 46, 130, 110, TRUST, rx=8, cls=F.show((go - 1, n), fade=0.8))
    F.text(641, y1 + 108, "Commit", size=22, weight=700, anchor="middle", color=DIM, cls=F.show((0, go - 1)))
    F.text(641, y1 + 108, "Commit", size=22, weight=700, anchor="middle", color=BG, cls=F.show((go - 1, n)))
    # ---- the packet
    F.rect(738, y1, 438, 176, PANEL, LINE, rx=12)
    F.head(758, y1 + 29, "The result", "twelve words to the PS")
    for k, (_, v) in enumerate(out):
        x, y = 758 + k % 4 * 101, y1 + 46 + k // 4 * 38
        cls = F.show((go + k, n), fade=0.4)
        F.rect(x, y, 95, 32, BG, LINE, rx=5, sw=1)
        F.rect(x, y, 95, 32, TRUST_BG, TRUST, rx=5, sw=1.4, cls=cls)
        F.text(x + 47.5, y + 22, "header" if k == 0 else "flags" if k == 1 else group(total[k - 2]), size=16, anchor="middle", mono=k > 1, weight=650 if k == 4 else 400, cls=cls)
    F.probe("a counter of verdicts", "claims with a verdict", [min(f // 2 + 1, 16) for f in range(n)])
    F.probe(f"checker {head['register']}", "the running sum of a class", [head["sums"][f - vote_] if vote_ <= f < vote_ + 30 else None for f in range(n)])
    F.probe(f"checker {fix['register']}", "the correction it gives", [fix["values"][f - vote_] if vote_ <= f < vote_ + 30 else None for f in range(n)])
    F.probe("relation_path.co_tdata", "the word of the result", [f"{out[f - go][1]:08x}" if go <= f < go + 12 else None for f in range(n)])
    lead = sorted(total)[-1] - sorted(total)[-2]
    was = sorted(base)[-1] - sorted(base)[-2]
    F.captions([(0, "A claim is granted, the rows of its neighbours are checked, and its message goes into the shadow state: 24 sums inside the checker. Nothing of it is visible yet."),
                (16, "Token by token the state fills. If the deadline passed now, or a row were damaged, all of this would simply be left behind."),
                (end, "The end record has come: there are no more claims. First the checker looks whether every token has got the set it asked for, and no other."),
                (pool, "Now the correction, class by class, three clocks each: eight channels of the state meet eight weights in every clock."),
                (judge, f"Five conditions, looked at together. The frame is {group(d['age'])} clocks old at its last word, far below the limit of {group(d['limit'])}."),
                (go, f"One Commit. The twelve words leave, and the 2 leads by {group(lead)} now, not by {group(was)}. Without the Commit the base logits would leave in their place.")])
    return F
