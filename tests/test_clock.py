"""The films of docs/clock, and the page that holds them.

* the films and the page are those docs/clock/films.py draws from docs/clock/data, byte for byte;
* they play inside an <img>: well-formed, no script, nothing loaded from elsewhere, on white, and still for whoever asked for less motion;
* the recordings agree with the integer reference: the words on every stream, the running sums, the bounds, the messages, the Commit;
* the clocks and numbers in the tour, on the front page and in the list of figures are those of the recordings.

This file needs neither Verilator nor a compiler. That the recordings are what the RTL does is checked by `make clock`, which records them again.
"""
import importlib.util
import json
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

import numpy as np
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
HERE, GNNACC = ROOT / "docs" / "clock", ROOT / "gnnacc" / "docs" / "film"
sys.path.insert(0, str(HERE))

import films  # noqa: E402
import record  # noqa: E402
from accord import stream as st  # noqa: E402
from accord.certify import scores, to_witness  # noqa: E402
from accord.demo import Digits  # noqa: E402
from accord.graph_int import correction, dest_message  # noqa: E402

NAMES = list(films.FILMS)
README, TOUR, LIST = ((p).read_text(encoding="utf-8") for p in (ROOT / "README.md", HERE / "README.md", ROOT / "docs" / "FIGURES.md"))


@pytest.fixture(scope="module")
def drawn():
    return {name: films.FILMS[name][0]() for name in NAMES}


@pytest.fixture(scope="module")
def data():
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (HERE / "data").glob("*.json")}


@pytest.fixture(scope="module")
def ref():
    net = Digits()
    return net, record.Reference(net, record.IMAGE)


def words(data, name: str) -> tuple[list[int], list[int]]:
    """The clocks and the words of one stream of the run."""
    s = next(s for s in data["wires"]["streams"] if s["name"] == name)
    when, c = [], 0
    for gap, n in zip(*[iter(s["at"])] * 2):
        c += gap
        when += range(c, c + n)
        c += n
    d = s["digits"]
    return when, [int(s["words"][k:k + d], 16) for k in range(0, len(s["words"]), d)]


# ---------------------------------------------------------------------------------------- the pictures
def test_the_films_and_their_page_redraw_byte_for_byte(tmp_path):
    assert films.main(["--out", str(tmp_path)]) == 0
    for name in [f"{n}.svg" for n in NAMES] + ["index.html"]:
        assert (tmp_path / name).read_bytes() == (HERE / name).read_bytes(), f"docs/clock/{name} is not what films.py draws"
    assert {p.name for p in HERE.glob("*.svg")} == {f"{n}.svg" for n in NAMES}


@pytest.mark.parametrize("name", [*NAMES, "tile"])
def test_a_film_plays_inside_an_image_tag(name):
    text = ((GNNACC if name == "tile" else HERE) / f"{name}.svg").read_text(encoding="utf-8")
    svg = ET.fromstring(text)
    tag = lambda e: e.tag.split("}")[1]                                              # noqa: E731
    assert tag(svg) == "svg" and [tag(e) for e in list(svg)[:2]] == ["title", "desc"] and svg.get("viewBox") == f"0 0 {svg.get('width')} {svg.get('height')}"
    assert not {tag(e) for e in svg.iter()} & {"script", "foreignObject", "animate", "use"}, "a film moves with CSS alone"
    links = [v for e in svg.iter() for k, v in e.attrib.items() if k.endswith("href")] + re.findall(r"url\(([^)]*)\)", text)
    assert all(v.startswith(("data:image/png;base64,", "#")) for v in links) and "@import" not in text, "a film loads nothing"
    assert "prefers-reduced-motion:reduce" in text and "prefers-color-scheme" not in text
    assert text.count(f"#{name}:target *{{animation-delay:-") == 1, "name.svg#name starts where there is something to see: the small pictures of the front page"
    card = next(e for e in svg.iter() if tag(e) == "rect")
    assert card.get("fill", "").lower() in ("#ffffff", "#fff"), "the films stand on white"
    assert len(text) < 1_000_000 and 20 <= int(svg.get("data-frames")) * int(svg.get("data-ms")) / 1000 <= 40


def test_every_picture_of_a_film_has_its_clock_its_line_and_its_registers(drawn):
    for name, F in drawn.items():
        assert len(F.cycles) == F.n and all(a <= b for a, b in zip(F.cycles, F.cycles[1:])), name
        assert F.chapters[0][0] == 0 and all(a[0] < b[0] for a, b in zip(F.chapters, F.chapters[1:])) and F.chapters[-1][0] < F.n, name
        assert F.probes and all(len(values) == F.n for _, _, values in F.probes), name


def test_the_page_is_one_file_that_needs_no_network(data):
    page = (HERE / "index.html").read_text(encoding="utf-8")
    assert not re.search(r'<script[^>]+src=|<link|@import|fetch\(|XMLHttpRequest|(?:src|href)="http(?!s://github\.com/VKHS/ACCORD-IC)', page)
    assert "color-scheme: light" in page and "prefers-color-scheme" not in page
    block = lambda key: json.loads(re.search(rf'<script type="application/json" id="{key}">(.*?)</script>', page, re.S)[1])         # noqa: E731
    assert [f["key"] for f in block("films")] == NAMES and block("wires-data") == data["wires"]
    assert re.findall(r'<template id="film-(\w+)">', page) == NAMES
    streams = len(data["wires"]["streams"])
    total = sum(len(words(data, s["name"])[0]) for s in data["wires"]["streams"])
    assert streams == 20 and all(f"{total:,}" in text for text in (README, TOUR))


# ---------------------------------------------------------------------------------------- the recordings
def test_the_words_on_the_streams_are_those_of_the_integer_reference(data, ref):
    net, r = ref
    c, a = r.c, r.c.a
    image = net.images[record.IMAGE]
    get = lambda name: words(data, name)[1]                                          # noqa: E731
    assert get("image") == [st.head_word(a, 0, 0), *np.frombuffer(np.asarray(image, dtype=np.uint8).tobytes(), dtype="<u4").tolist()]
    pixels = [record.fields(v, 8, 3) for v in get("pixels")]
    assert pixels == (np.asarray(image, dtype=np.int64).reshape(-1, 3) - 128).tolist()
    for i, m in enumerate(r.maps):
        s = next(s for s in data["wires"]["streams"] if s["name"] == f"stage {i}")
        flat = [v for w in get(f"stage {i}") for v in record.fields(w, s["bits"], s["lanes"], s["signed"])]
        assert flat == np.asarray(m).transpose(1, 2, 0).reshape(-1).tolist(), f"stage {i}"
    evidence = st.pack_evidence(a, r.ev)
    assert get("evidence") == get("evidence taken") == evidence
    rows = [w for i in range(a.N) for w in st.pack_payload_row(a, r.ev, i)]
    assert get("payload in") == rows
    claims = [w for i in r.asked for w in st.pack_witness(a, to_witness(0, 0, i, r.R[i], r.result[i], a.DB))] + list(st.end_record(a, 0, 0))
    assert get("claims") == get("claims taken") == claims
    base = st.pack_base(a, 0, 0, r.z)
    assert get("base logits") == get("logits taken") == [int(v) for v in base]
    # a payload row is read once, when the first claim that needs it has been granted
    n, order = st.sizes(a, c.ncls)["payload_row"], []
    for i in r.asked:
        order += [j for j in r.members[i] if j not in order]
    assert get("payload out") == [w for j in order for w in rows[n * j:n * (j + 1)]]
    message = np.array([dest_message(c, i, r.members[i], r.ev.P) if i in r.members else np.zeros(a.DM, dtype=np.int64) for i in range(a.N)])
    visible = [int(p) + int(q) for p, q in zip(r.z, correction(c, message))]
    assert [record.signed(w, 32) for w in get("result")[2:]] == visible and int(np.argmax(visible)) == int(net.labels[record.IMAGE]) == 2


def test_the_sums_in_the_registers_are_those_of_the_integer_reference(data, ref):
    net, r = ref
    c, i = r.c, record.TOKEN
    assert data["trunk"]["sums"] == list(r.trunk_sums(i)) and data["trunk"]["q"] == r.ev.q[i].tolist() and data["trunk"]["payload"] == r.ev.P[i].tolist()
    # certification: what was read bounds every score from both sides, first loosely and then well enough
    b, res = data["bounds"], r.result[i]
    assert b["first"] == r.bound_sums(i, 0, [0] * c.a.NCAND) and b["last"] == data["claim"]["bounds"] == r.bound_sums(i, res.tq, res.tc)
    true = scores(r.ev.q[i], r.ev.k[r.pool[i]], c.bias[i, r.pool[i]], 0).tolist()
    assert b["true"] == true and set(b["members"]) == set(np.argsort(true)[-2:].tolist())
    ends = lambda d: (d["lower"][3::4], d["upper"][3::4])                             # noqa: E731
    for lo, hi in (ends(b["first"]), ends(b["last"])):
        assert all(x <= t <= y for x, t, y in zip(lo, true, hi))
    closed = lambda lo, hi: min(lo[s] for s in b["members"]) > max(h for s, h in enumerate(hi) if s not in b["members"])           # noqa: E731
    assert not closed(*ends(b["first"])) and closed(*ends(b["last"]))
    # the forged claim: the bounds that prove the honest set do not prove the other
    f = data["forged"]
    lo, hi = f["lower"], f["upper"]
    assert [lo, hi] == list(ends(b["last"])) and f["claims"][0]["reads"] and not f["claims"][1]["reads"]
    lied = f["claims"][1]["slots"]
    assert min(lo[s] for s in lied) < max(h for s, h in enumerate(hi) if s not in lied)
    assert f["claims"][0]["z"] == [int(p) + q for p, q in zip(r.z, data["commit"]["dz"])]
    # the shadow state, claim by claim, and the Commit
    pool = np.zeros(c.a.DM, dtype=np.int64)
    for q in data["commit"]["claims"]:
        pool += dest_message(c, q["token"], r.members[q["token"]], r.ev.P)
        assert q["pool"] == pool.tolist()
    assert {name for name, on in data["commit"]["flags"].items() if not on} == {"exit"}, "every condition holds, and the frame did not leave early"
    # the classifier and a neuron
    assert data["vote"]["sums"][-1] == [int(v) for v in np.asarray(net.tables.head, dtype=np.int64) @ np.array(data["vote"]["channels"])]
    assert [v for _, v in data["vote"]["logits"]] == [int(v) for v in r.z]
    y, x = data["neuron"]["position"]
    assert data["neuron"]["activations"] == np.asarray(r.maps[1])[:16, y, x].tolist()


def test_the_film_of_gnnacc_redraws_and_ends_in_the_output_of_the_kernels_model(tmp_path):
    spec = importlib.util.spec_from_file_location("make_film", GNNACC / "make_film.py")
    film = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(film)
    assert film.main(["--out", str(tmp_path)]) == 0
    assert (tmp_path / "tile.svg").read_bytes() == (GNNACC / "tile.svg").read_bytes()
    d, m = film.example(), film.model                             # the sums it shows, against the two matrix products
    x, w = np.array(d["X"]), np.array(d["W"])
    y = m.layer_dense(np.array(d["rows"]), np.array(d["cols"]), np.array(d["vals"]), x, w)
    assert np.array_equal(np.array(d["H"]), x @ w.T) and np.array_equal(np.array(d["Y"]), y) and d["steps"] == [1, 256, 32]
    assert re.search(r'<img src="gnnacc/docs/film/tile\.svg" width="100%"[^>]*>\n\n\*Film 13\. ', README) and "| 13 | [tile.svg](../gnnacc/docs/film/tile.svg) |" in LIST


def test_the_observer_only_reads():
    text = record.observer({"pins": ["system_tb.system.base_tvalid"]}, "system_tb")
    assert "$fwrite" in text and not re.search(r"\b(force|assign|release|deposit)\b", text)
    driven = set(re.findall(r"(\S+)\s*<=", text))
    assert driven == {"n"}, "the observer has a register of its own, the number of the clock, and drives no other"


# ---------------------------------------------------------------------------------------- what the texts say
def way_of_the_pixel(data) -> list[int]:
    """The clocks of the table in the tour, from the recordings."""
    j, i, (y, x) = data["journey"], record.TOKEN, record.SAMPLE
    place = lambda k, y, x: j["maps"][k]["ready"][y * j["maps"][k]["side"] + x]        # noqa: E731
    claim = next(q for q in j["claims"] if q["token"] == i)
    return [words(data, "pixels")[0][y * 32 + x], data["window"]["sample"]["begins"], place(0, y, x), data["neuron"]["begins"], place(1, y // 2, x // 2), place(2, y // 2, x // 2),
            place(3, y // 4, x // 4), place(4, y // 4, x // 4), place(5, y // 8, x // 8), place(6, y // 8, x // 8), data["trunk"]["stored"][-1][0], j["base"][-1], claim["sent"][1],
            claim["verdict"], next(q["end"] for q in data["commit"]["claims"] if q["token"] == i), j["out"][-1]]


def test_the_tour_gives_the_clocks_of_the_recordings(data):
    table = TOUR[TOUR.index("## The way of the yellow pixel"):TOUR.index("## How the films were made")]
    assert [int(v.replace(",", "")) for v in re.findall(r"^\| ([\d,]+) \|", table, re.M)] == way_of_the_pixel(data)
    j, d, s = data["journey"], data["deadline"], data["stream"]
    lead = lambda z: sorted(z)[-1] - sorted(z)[-2]                                    # noqa: E731
    seen = [a + b for a, b in zip(j["logits"], j["dz"])]
    quick = [q["sent"][1] - p["sent"][1] for p, q in zip(j["claims"], j["claims"][1:]) if q["planes"] == 0]
    each = [q["taken"][0] - p["taken"][0] for p, q in zip(j["claims"], j["claims"][1:])]
    verdict = {q["verdict"] - q["taken"][1] for q in j["claims"]}
    starts = {b[0] - a[0] for a, b in zip(s["image"][1:], s["image"][2:])}
    assert len(set(quick)) == len(verdict) == len(starts) == 1 and min(each) > max(quick)
    n = lambda v: f"{v:,}"                                                            # noqa: E731
    says = {"After {} clocks the base logits are there": j["base"][-1] - j["enter"][0], "The 2 is ahead by {}, and": lead(j["logits"]), "and {} would be enough": j["exit_margin"],
            "Then the 2 is ahead by {}": lead(seen), "The producer needs {} clocks": quick[0], "the checker at least {} for any": min(each),
            "### 1. One digit, {} clocks": j["age"], "a new one begins every {}:": starts.pop(), "At {} clocks it raises one wire": d["age_when_expired"],
            "and {} clocks later the last word": d["in_system"] - d["age_when_expired"], "has left, {} before the deadline": d["limit"] - d["in_system"]}
    flat = " ".join(TOUR.split())
    for phrase, value in says.items():
        assert phrase.format(n(value)) in flat, phrase.format(n(value))
    registers = sum(len(record.Core.of((ROOT / "models" / "digits" / "rtl" / f"accord_{ip}_hls.v").read_text())) for ip in ("producer", "checker"))
    assert f"searches all {registers:,} registers" in flat
    after = verdict.pop()
    assert f"{after} clocks after the last word of the claim the verdict is there" in flat and f"has its verdict {after} clocks after the last word" in " ".join(README.split())


def slug(heading: str) -> str:
    """The anchor GitHub gives a heading."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def test_the_front_page_shows_every_film_and_links_to_its_place_in_the_tour(drawn):
    places = {slug(h) for h in re.findall(r"^#+ (.+)$", TOUR, re.M)}
    for text in (README, TOUR, (ROOT / "docs" / "demo" / "README.md").read_text(encoding="utf-8")):
        used = re.findall(r"(?:docs/clock/README\.md|\.\./clock/README\.md)#([\w-]+)", text) + (re.findall(r"\]\(#([\w-]+)\)", text) if text is TOUR else [])
        assert used and set(used) <= places, set(used) - places
    listed = dict(re.findall(r"^\| (\d+) \| \[([a-z]+)\.svg\]\(clock/", LIST, re.M))
    for k, name in enumerate(NAMES, 1):
        assert listed[str(k)] == name and f'<img src="{name}.svg" width="100%"' in TOUR, name
        big = re.search(rf'<img src="docs/clock/{name}\.svg" width="100%"[^>]*>(?:</a>)?\n\n\*Film (\d+)\. ', README)
        assert big and int(big[1]) == k, f"{name} is not at full size on the front page as film {k}"
        clocks = re.search(rf"\(clock/{name}\.svg\).*\| ([\d,]+) to ([\d,]+)(?:,[^|]*)? \|$", LIST, re.M)
        F = drawn[name]
        assert [int(v.replace(",", "")) for v in clocks.groups()] == [F.cycles[0], F.cycles[-1]], name
    small = re.findall(r'<img src="docs/clock/(\w+)\.svg#(\w+)" width="100%"[^>]*></a><br><sub><b>Film (\d+)\.', README)
    assert small == [(name, name, str(k)) for k, name in enumerate(NAMES, 1) if k > 1]
