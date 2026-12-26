#!/usr/bin/env python3
"""The films of docs/clock: the data of one image on its way through the accelerator, clock by clock.

    python3 docs/clock/films.py [--out DIR]          draw every film, and build the page that holds them all
    python3 docs/clock/films.py NAME ...             draw only these films

Every value and every cycle comes from docs/clock/data, which record.py wrote from the RTL. This script only draws, and it needs nothing
but Python.

    film.py        frames, registers that roll, shapes that move: SVG with CSS animation
    engine.py      window, queue, neuron, vote        the base engine
    relations.py   trunk, bounds, claim, forged, commit      producer, checker, gate
    whole.py       journey, stream, deadline          the accelerator as a whole
    page.html      the page around them, with the clock in the reader's hand
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine import neuron, queue, vote, window  # noqa: E402
from film import Film, data  # noqa: E402
from relations import bounds, claim, commit, forged, trunk  # noqa: E402
from whole import deadline, journey, stream  # noqa: E402

# in the order in which the data goes; a heading of the page where a part begins, and what the page calls the film
FILMS = {"journey": (journey, "The whole way", "One digit, 35,174 clocks"),
         "window": (window, "Base engine", "Four lines of memory"), "queue": (queue, "", "Two wires and a queue"), "neuron": (neuron, "", "One neuron"),
         "vote": (vote, "", "Ten classes, 128 votes"),
         "trunk": (trunk, "Producer", "A token becomes q, k, payload"), "bounds": (bounds, "", "Which two of fifteen?"),
         "claim": (claim, "Checker", "A claim is checked"), "forged": (forged, "", "A claim with a lie in it"), "commit": (commit, "", "One Commit"),
         "stream": (stream, "More than one image", "Six digits in one pipeline"), "deadline": (deadline, "", "What if nobody answers?")}


def page(films: dict[str, Film]) -> str:
    """index.html: page.html with every film, the registers behind it, and the words of the whole run."""
    about = [{"key": key, "part": FILMS[key][1], "name": FILMS[key][2], "ms": round(F.dt * 1000), "cycles": F.cycles, "chapters": F.chapters, "probes": F.probes}
             for key, F in films.items()]
    pack = lambda d: json.dumps(d, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")                   # noqa: E731
    pictures = []
    for key, F in films.items():
        svg = re.sub(r"#\w+:target \*\{.*?\}@media \(prefers-reduced-motion:reduce\)\{.*?\}\}", "", F.svg())       # the page has the clock, and asks for this itself
        pictures.append(f'<template id="film-{key}">{svg.strip()}</template>')
    text = (HERE / "page.html").read_text(encoding="utf-8")
    for mark, part in (("@FILMS@", pack(about)), ("@WIRES@", pack(data("wires"))), ("@PICTURES@", "\n".join(pictures))):
        assert text.count(mark) == 1
        text = text.replace(mark, part)
    return text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=HERE)
    ap.add_argument("names", nargs="*", help="films to draw; without a name all of them and the page")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    films = {name: FILMS[name][0]() for name in a.names or FILMS}
    for name, F in films.items():
        path = F.save(a.out)
        print(f"wrote {path.name}, {F.n} pictures, {F.n * F.dt:.0f} s, {path.stat().st_size / 1024:.0f} KB")
    if not a.names:
        path = a.out / "index.html"
        path.write_text(page(films), encoding="utf-8")
        print(f"wrote {path.name}, {path.stat().st_size / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
