"""Pictures that move with the clock: SVG with CSS animation and nothing else, so that GitHub shows them in a page.

A film is a number of frames of equal length. Every frame belongs to one clock cycle of a recording (or to a few of them, which the
picture then says), and everything in it is what the registers held in that cycle. Three things change from frame to frame:

    roll    a register: the values of all frames stand one below the other behind a window, and the strip jumps by one line per frame
    keys    a property of a shape (position, size, colour, opacity) with a value per frame; ``ease`` lets it glide to the new
            value in the first part of the frame, as a word glides from one register to the next
    show    something that is there from one frame to another

A program that does not animate, and a reader who prefers reduced motion, sees the frame ``rest``. docs/clock/index.html takes the
same files and gives the reader the clock: it sets the time of the animations.
"""
from __future__ import annotations

import base64
import html
import json
import struct
import zlib
from bisect import bisect_right
from pathlib import Path

HERE = Path(__file__).resolve().parent

SANS = "Inter, 'Segoe UI', 'Helvetica Neue', Helvetica, Arial, 'DejaVu Sans', sans-serif"
MONO = "'JetBrains Mono', 'SF Mono', Menlo, Consolas, 'DejaVu Sans Mono', monospace"
W = 1200

# the white cards and the colours of the trust layers of the other figures; the sample a film follows is marked as with a highlighter
BG, PANEL, WELL, LINE = "#ffffff", "#f5f7fa", "#ffffff", "#d3d9e2"
INK, SOFT, DIM = "#16181d", "#525a68", "#98a2b3"
BASE, FAST, TRUST, BAD, MARK, PEN = "#2a78d6", "#c2571a", "#0b7a69", "#b3122e", "#ffc928", "#a87400"
BASE_BG, FAST_BG, TRUST_BG, BAD_BG, MARK_BG = "#e8f1fc", "#fff0e4", "#e2f4f0", "#fdebee", "#fff2bd"


def esc(s) -> str:
    return html.escape(str(s), quote=False)


def num(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def mix(a: str, b: str, t: float) -> str:
    """The colour between a (t = 0) and b (t = 1)."""
    t = min(max(t, 0.0), 1.0)
    x, y = ([int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in (a, b))
    return "#" + "".join(f"{round(p + (q - p) * t):02x}" for p, q in zip(x, y))


def data(name: str) -> dict:
    """The recording behind a film."""
    return json.loads((HERE / "data" / f"{name}.json").read_text(encoding="utf-8"))


def cycles(runs: list[int]) -> list[int]:
    """The clocks of a list [first, how many in a row, first, how many, ...]."""
    return [c + k for c, n in zip(runs[::2], runs[1::2]) for k in range(n)]


def count(when: list[int], clock: list[int]) -> list[int]:
    """How many of the events ``when`` have happened in every frame."""
    return [bisect_right(when, c) for c in clock]


def pixels(rows: list[str]) -> list[list[tuple[int, int, int]]]:
    return [[tuple(bytes.fromhex(r[k:k + 6])) for k in range(0, len(r), 6)] for r in rows]


def heat(rows: list[str], low: str = "#f3f7fd", high: str = "#0b3f86") -> list[list[tuple[int, int, int]]]:
    """A map in 36 steps from light to dark."""
    ramp = [tuple(bytes.fromhex(mix(low, high, k / 35)[1:])) for k in range(36)]
    return [[ramp[int(v, 36)] for v in r] for r in rows]


def hexa(p) -> str:
    return "#" + "".join(f"{v:02x}" for v in p)


def signs(v: int, reach: int, plus: str = BASE, minus: str = FAST) -> str:
    """A colour for a signed number: ``plus`` above zero, ``minus`` below."""
    return mix("#ffffff", plus if v >= 0 else minus, min(abs(v) / reach, 1) ** 0.7 * 0.9)


def width(s: str, size: float, weight: int = 400) -> float:
    """About how wide a text is in the sans-serif fonts above, on the safe side."""
    em = sum(0.3 if ch in " .,:;'!|ijl()[]" else 0.38 if ch in "frt-" else 0.88 if ch in "mwMW" else 0.7 if ch.isupper() else 0.62 if ch.isdigit() or ch in "+=\u2212×" else 0.57 for ch in s)
    return em * size * (1.05 if weight >= 600 else 1.0)


def png(rgb) -> bytes:
    """A small picture, rows of (red, green, blue), as a PNG that is the same on every machine: its data are stored, not compressed."""
    rows = b"".join(b"\0" + bytes(int(v) for p in row for v in p) for row in rgb)
    if len(rows) > 65535:
        raise ValueError("a picture of one stored block at most")
    chunk = lambda name, data: struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))      # noqa: E731
    data = b"\x78\x01\x01" + struct.pack("<HH", len(rows), 0xFFFF ^ len(rows)) + rows + struct.pack(">I", zlib.adler32(rows))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", len(rgb[0]), len(rgb), 8, 2, 0, 0, 0)) + chunk(b"IDAT", data)
            + chunk(b"IEND", b""))


def group(n: int) -> str:
    """A number as it is read: 35,174, with a true minus."""
    return f"{n:,}".replace("-", "\u2212")


class Film:
    def __init__(self, key: str, height: int, frames: int, seconds: float, title: str, desc: str, rest: int = 0, enter: int = 1):
        self.key, self.h, self.n, self.dt, self.title, self.desc, self.rest = key, height, frames, seconds, title, desc, rest
        self.body: list[str] = []
        self.css: list[str] = []
        self.known: dict[str, str] = {}
        self.rolls: set[int] = set()
        self.probes: list[tuple[str, str, list]] = []           # for the page: (name in the Verilog, what it is, value per frame)
        self.enter = enter                                      # the chapter with which name.svg#name begins: a small picture should not start empty

    # ------------------------------------------------------------------ what stands still
    def add(self, s: str) -> None:
        self.body.append(s)

    def rect(self, x, y, w, h, fill=PANEL, stroke="none", rx=8, sw=1.5, cls="", extra="") -> None:
        self.add(f'<rect{self._c(cls)} x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" rx="{num(rx)}" fill="{fill}"'
                 + (f' stroke="{stroke}" stroke-width="{num(sw)}"' if stroke != "none" else "") + f"{extra}/>")

    def text(self, x, y, s, size=17, color=INK, weight=400, anchor="start", mono=False, cls="", extra="") -> None:
        self.add(f'<text class="{"m" if mono else "s"}{" " + cls if cls else ""}" x="{num(x)}" y="{num(y)}" font-size="{num(size)}"'
                 + (f' font-weight="{weight}"' if weight != 400 else "") + (f' text-anchor="{anchor}"' if anchor != "start" else "")
                 + f' fill="{color}"{extra}>{esc(s)}</text>')

    def head(self, x, y, title, rest="", color=INK, size=18) -> None:
        """A heading, and behind it what it means."""
        more = f'<tspan font-size="16" font-weight="400" fill="{SOFT}">{"&#160;&#160;"}{esc(rest)}</tspan>' if rest else ""
        self.add(f'<text class="s" x="{num(x)}" y="{num(y)}" font-size="{num(size)}" font-weight="650" fill="{color}">{esc(title)}{more}</text>')

    def para(self, x, y, s, room, size=17, color=INK, weight=400, step=None, cls="") -> float:
        """Text broken into lines of at most ``room`` pixels; returns the y below it."""
        row = ""
        for word in [*s.split(), None]:
            if row and (word is None or width(f"{row} {word}", size, weight) > room):
                self.text(x, y, row, size, color, weight, cls=cls)
                y += step or size * 1.35
                row = word or ""
            else:
                row = f"{row} {word}".strip()
        return y

    def path(self, d, color=LINE, sw=2.0, fill="none", cls="", dash="", head=False, extra="") -> None:
        if head:
            self.heads = getattr(self, "heads", set()) | {color}
        self.add(f'<path{self._c(cls)} d="{d}" fill="{fill}"' + (f' stroke="{color}" stroke-width="{num(sw)}"' if sw else "")
                 + (f' stroke-dasharray="{dash}"' if dash else "") + (f' marker-end="url(#{self.key}-h{color[1:]})"' if head else "") + f"{extra}/>")

    def circle(self, x, y, r, fill, cls="", stroke="none", sw=1.5) -> None:
        self.add(f'<circle{self._c(cls)} cx="{num(x)}" cy="{num(y)}" r="{num(r)}" fill="{fill}"'
                 + (f' stroke="{stroke}" stroke-width="{num(sw)}"' if stroke != "none" else "") + "/>")

    def open(self, cls="", at=None, clip=None) -> None:
        """A group; ``at`` moves its origin, ``clip`` = (w, h) cuts off what lies outside."""
        x, y = at or (0, 0)
        if clip:
            self.add(f'<svg x="{num(x)}" y="{num(y)}" width="{num(clip[0])}" height="{num(clip[1])}"><g{self._c(cls)}>')
        else:
            self.add(f'<g transform="translate({num(x)},{num(y)})"><g{self._c(cls)}>' if at else f"<g{self._c(cls)}><g>")

    def close(self, clip=False) -> None:
        self.add("</g></svg>" if clip else "</g></g>")

    @staticmethod
    def _c(cls: str) -> str:
        return f' class="{cls}"' if cls else ""

    # ------------------------------------------------------------------ what moves
    def at(self, frame: float) -> str:
        return f"{100 * frame / self.n:.4f}".rstrip("0").rstrip(".") + "%"

    def keys(self, values: list[str], ease: float = 0.0) -> str:
        """A class whose elements have the CSS declarations ``values[f]`` in frame f. With ``ease`` they glide to a new value during this
        share of the frame."""
        if len(values) != self.n:
            raise ValueError(f"{len(values)} values for {self.n} frames")
        stops = [(0.0, values[0])]
        for f in range(1, self.n):
            if values[f] != values[f - 1]:
                if ease:
                    stops.append((float(f), values[f - 1]))
                stops.append((f + ease, values[f]))
        if len(stops) == 1:
            sig = "=" + values[0]
            if sig not in self.known:
                self.known[sig] = f"{self.key}{len(self.known)}"
                self.css.append(f".{self.known[sig]}{{{values[0]}}}")
            return self.known[sig]
        stops.append((float(self.n), values[-1]))
        frames = "".join(f"{self.at(t)}{{{v}}}" for t, v in stops)
        sig = f"{ease}|{frames}"
        if sig not in self.known:
            c = self.known[sig] = f"{self.key}{len(self.known)}"
            how = "cubic-bezier(.4,0,.2,1)" if ease else "step-end"
            self.css.append(f"@keyframes {c}{{{frames}}}.{c}{{{values[self.rest]};animation:{c} {num(self.n * self.dt)}s {how} infinite}}")
        return self.known[sig]

    def show(self, *spans, fade: float = 0.0) -> str:
        """A class whose elements are there in the frames of the spans (first, last + 1)."""
        on = [any(a <= f < b for a, b in spans) for f in range(self.n)]
        return self.keys([f"opacity:{int(x)}" for x in on], fade)

    def move(self, places: list[tuple[float, float]], ease: float = 0.45, opacity=None) -> str:
        """A class that shifts its elements by (dx, dy) in every frame."""
        return self.keys([f"transform:translate({num(float(x))}px,{num(float(y))}px)" + (f";opacity:{num(float(opacity[f]))}" if opacity else "")
                          for f, (x, y) in enumerate(places)], ease)

    def bar(self, values: list[float], ease: float = 0.45) -> str:
        """A class that stretches a shape drawn at x = 0 by a factor per frame."""
        return self.keys([f"transform:scaleX({num(round(float(v), 4))})" for v in values], ease)

    def roll(self, x, y, lines: list, size=17, color=INK, weight=400, anchor="start", mono=True, width=None) -> None:
        """A register: ``lines[f]`` is its text in frame f; (x, y) is the base line. A line may be a pair (text, colour)."""
        if len(lines) != self.n:
            raise ValueError(f"{len(lines)} lines for {self.n} frames")
        texts = [v if isinstance(v, tuple) else (v, None) for v in lines]
        longest = max(len(str(t)) for t, _ in texts)
        w = width or max(longest, 1) * size * 0.64 + 6
        pitch = round(size * 1.5)
        left = {"start": x - 2, "middle": x - w / 2, "end": x - w + 2}[anchor]
        tx = {"start": 2.0, "middle": w / 2, "end": w - 2.0}[anchor]
        self.rolls.add(pitch)
        style = f' font-weight="{weight}"' if weight != 400 else ""
        if anchor != "start":
            style += f' text-anchor="{anchor}"'
        spans = []
        for f, (t, c) in enumerate(texts):
            paint = f' fill="{c}"' if c else ""
            if str(t) != "":
                spans.append(f'<tspan x="{num(tx)}" y="{num(round(f * pitch + size * 1.08, 1))}"{paint}>{esc(t)}</tspan>')
        self.add(f'<svg x="{num(round(left, 1))}" y="{num(round(y - size * 1.08, 1))}" width="{num(round(w, 1))}" height="{pitch}">'
                 f'<text class="{"m" if mono else "s"} {self.key}r{pitch}" font-size="{num(size)}" fill="{color}"{style}>{"".join(spans)}</text></svg>')

    def beat(self, dx: float, dy: float = 0.0, part: float = 0.45) -> str:
        """A class that crosses (dx, dy) at the beginning of every frame and is gone until the next: a word on a wire."""
        sig = f"beat{dx}|{dy}|{part}"
        if sig not in self.known:
            c = self.known[sig] = f"{self.key}b{len(self.known)}"
            self.css.append(f"@keyframes {c}{{0%{{transform:none;opacity:1}}{100 * part:g}%{{transform:translate({num(float(dx))}px,{num(float(dy))}px);opacity:1}}"
                            f"{100 * part + 8:g}%,100%{{transform:translate({num(float(dx))}px,{num(float(dy))}px);opacity:0}}}}"
                            f".{c}{{opacity:0;animation:{c} {num(self.dt)}s cubic-bezier(.4,0,.2,1) infinite}}")
        return self.known[sig]

    def picture(self, x, y, size, png: bytes, cls="", height=None) -> None:
        self.add(f'<image{self._c(cls)} x="{num(x)}" y="{num(y)}" width="{num(size)}" height="{num(height or size)}" preserveAspectRatio="none" style="image-rendering:pixelated" '
                 f'href="data:image/png;base64,{base64.b64encode(png).decode()}"/>')

    def wave(self, x: float, y: float, w: float, levels: list[int], colour: str = INK, height: float = 16) -> None:
        """A wire over the frames of the film: high or low."""
        step, d, last = w / len(levels), "", None
        for f, v in enumerate(levels):
            yy = y + (0 if v else height)
            if v != last:
                d += f"M{x:.1f},{yy:.1f}" if last is None else f"H{x + f * step:.1f}V{yy:.1f}"
            last = v
        self.path(d + f"H{x + w:.1f}", color=colour, sw=2)

    def cursor(self, x: float, y: float, w: float, h: float) -> None:
        """Where the film is on a picture whose width is its length."""
        self.open(at=(x, y))
        self.rect(0, 0, 2.5, h, INK, rx=1, cls=self.move([(w * (f + 0.5) / self.n, 0) for f in range(self.n)]), extra=' fill-opacity=".5"')
        self.close()

    def probe(self, name: str, what: str, values: list) -> None:
        """A register the page shows beside the film, under the name it has in the Verilog."""
        if len(values) != self.n:
            raise ValueError(f"{name}: {len(values)} values for {self.n} frames")
        self.probes.append((name, what, ["" if v is None else v for v in values]))

    def since(self, c: int) -> int:
        """The first frame whose clock is not before ``c``."""
        return next(f for f in range(self.n) if self.cycles[f] >= c)

    # ------------------------------------------------------------------ the parts all films have
    def frame(self, name: str, line: str, cycles: list[int], unit: str = "", what: str = "clock") -> None:
        """The card, its heading, and the clock: ``cycles[f]`` is the cycle of frame f. A film that counts something else says ``what``."""
        self.cycles = [int(c) for c in cycles]
        self.body.insert(0, f'<rect x="1" y="1" width="{W - 2}" height="{self.h - 2}" rx="16" fill="{BG}" stroke="{LINE}" stroke-width="1.5"/>')
        self.text(32, 45, name, size=25, weight=650)
        self.text(32, 74, line, size=17, color=SOFT)
        # the clock: a period per frame
        x, y, p = 896, 26, 25
        wave = "".join(f"M{num(k * p)},{16} v-12 h{p / 2:g} v12 h{p / 2:g}" for k in range(-1, 6)).replace("M", "L").replace("L", "M", 1)
        if what == "clock":
            self.open(at=(x, y), clip=(4 * p, 22))
            self.path(wave, color=INK, sw=2, cls=self.keys([f"transform:translateX({num(-p * (f % 2) * 0.5)}px)" for f in range(self.n)]))
            self.close(clip=True)
            self.text(x, 74, what, size=17, color=SOFT)
        else:
            self.text(W - 32 - max(len(group(c)) for c in self.cycles) * 33 * 0.62 - 14, 57, what, size=17, color=SOFT, anchor="end")
        self.roll(W - 32, 58, [group(c) for c in self.cycles], size=33, color=INK, weight=700, anchor="end")
        if unit:
            self.text(W - 32, 82, unit, size=15, color=SOFT, anchor="end")

    def captions(self, chapters: list[tuple[int, str]], y: float | None = None, lines: int = 2, bar: bool = True) -> None:
        """The sentence below the picture: (first frame, text). And the way through the film."""
        y = y or self.h - 34 - 25 * (lines - 1) - 12
        for k, (f, s) in enumerate(chapters):
            end = chapters[k + 1][0] if k + 1 < len(chapters) else self.n
            cls = self.show((f, end))
            self.open(cls)
            self.para(32, y, s, W - 64, size=19, color=INK, step=26)
            self.close()
        self.chapters = chapters
        if not bar:
            return
        yy = self.h - 14
        self.rect(32, yy - 3, W - 64, 4, LINE, rx=2)
        for f, _ in chapters[1:]:
            self.rect(32 + (W - 64) * f / self.n - 1, yy - 7, 2, 12, SOFT, rx=1)
        self.open(at=(32, yy - 3))
        self.rect(0, 0, W - 64, 4, INK, rx=2, cls=self.bar([(f + 1) / self.n for f in range(self.n)], ease=1.0 if self.n < 200 else 0.0))
        self.close()

    def svg(self) -> str:
        roll = "".join(f"@keyframes {self.key}k{p}{{from{{transform:translateY(0)}}to{{transform:translateY({-p * self.n}px)}}}}.{self.key}r{p}{{transform:translateY({-p * self.rest}px);"
                       f"animation:{self.key}k{p} {num(self.n * self.dt)}s steps({self.n}) infinite}}" for p in sorted(self.rolls))
        scope = f"#{self.key}"
        fonts = f"{scope} .s{{font-family:{SANS}}}{scope} .m{{font-family:{MONO};font-variant-numeric:tabular-nums}}"
        later = f"{scope}:target *{{animation-delay:-{num(self.chapters[self.enter][0] * self.dt)}s}}"
        still = f"@media (prefers-reduced-motion:reduce){{{scope} *{{animation:none!important}}}}"
        heads = "".join(f'<marker id="{self.key}-h{c[1:]}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">'
                        f'<path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in sorted(getattr(self, "heads", set())))
        nl = "\n"
        return (f'<svg xmlns="http://www.w3.org/2000/svg" id="{self.key}" width="{W}" height="{self.h}" viewBox="0 0 {W} {self.h}" role="img" '
                f'aria-labelledby="{self.key}-t {self.key}-d" data-frames="{self.n}" data-ms="{num(self.dt * 1000)}">\n'
                f'<title id="{self.key}-t">{esc(self.title)}</title>\n<desc id="{self.key}-d">{esc(self.desc)}</desc>\n'
                f"<style>{fonts}{roll}{nl.join(self.css)}{later}{still}</style>\n" + (f"<defs>{heads}</defs>\n" if heads else "") + nl.join(self.body) + "\n</svg>\n")

    def save(self, folder: Path) -> Path:
        path = folder / f"{self.key}.svg"
        path.write_text(self.svg(), encoding="utf-8")
        return path
