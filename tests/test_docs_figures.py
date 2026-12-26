"""The documentation figures, the license and the citation file.

* every image or local link a document shows exists;
* every committed figure is listed in docs/FIGURES.md, and every README figure number appears once, in order;
* the hand-drawn block diagrams (docs/figures/make_diagrams.py and the SVG diagrams of the GNNACC script) redraw to
  the committed files byte for byte;
* the plotted figures redraw; with the matplotlib version recorded in the committed files they redraw byte for byte
  when the same font is installed (the plots use Inter when it is present), otherwise only rendering is checked.
"""
import importlib.util
import json
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOCS = [ROOT / "README.md", ROOT / "CONTRIBUTING.md", ROOT / "hw" / "README.md", ROOT / "hw" / "measure" / "README.md", ROOT / "examples" / "README.md", ROOT / "models" / "digits" / "README.md",
        ROOT / "docs" / "clock" / "README.md", ROOT / "docs" / "demo" / "README.md", *sorted((ROOT / "docs").glob("*.md")), *sorted((ROOT / "gnnacc").rglob("*.md"))]
LINK = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)|<img [^>]*src=\"([^\"]+)\"|<a href=\"([^\"]+)\"|\]\(([^)\s#]+)(?:#[^)]*)?\)")


def _load(path: pathlib.Path, name: str):
    import sys
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod                     # dataclasses look their module up while the class is built
    spec.loader.exec_module(mod)
    return mod


def _local_targets(md: pathlib.Path):
    for m in LINK.finditer(md.read_text(encoding="utf-8")):
        t = next(g for g in m.groups() if g)
        if re.match(r"^[a-z]+:", t) or t.startswith("#"):
            continue
        yield t, (md.parent / t.split("#")[0]).resolve()


@pytest.mark.parametrize("md", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_image_and_local_link_of_a_document_exists(md):
    missing = [t for t, p in _local_targets(md) if not p.exists()]
    assert not missing, f"{md.relative_to(ROOT)} points to missing files: {missing}"


def test_every_committed_figure_is_listed_and_the_readme_numbers_its_figures_in_order():
    listing = (ROOT / "docs" / "FIGURES.md").read_text(encoding="utf-8")
    svgs = sorted((ROOT / "docs" / "figures").glob("*.svg")) + sorted((ROOT / "gnnacc" / "docs" / "figures").glob("*.svg"))
    assert len(svgs) >= 40
    unlisted = [p.name for p in svgs if f"/{p.name})" not in listing and f"({p.name})" not in listing]
    assert not unlisted, f"not in docs/FIGURES.md: {unlisted}"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    numbers = [int(n) for n in re.findall(r"(?:\*|<b>)Figure (\d+)\.", readme)]
    assert numbers == list(range(1, len(numbers) + 1)), numbers
    shown = set(re.findall(r'src="((?:docs|gnnacc/docs)/figures/[\w.]+\.svg)"', readme))
    assert {str(p.relative_to(ROOT)) for p in svgs} <= shown, "a committed figure is not on the front page"
    # the list numbers them as the front page does
    pictures = re.findall(r'src="(?:docs|gnnacc/docs)/figures/([\w.]+\.svg)"[^>]*>(?:</a><br><sub>)?\s*(?:\*|<b>)Figure (\d+)\.', readme)
    listed = re.findall(r"^\| (\d+) \| \[([\w.]+\.svg)\]\((?!clock/|\.\./gnnacc/docs/film/)", listing, re.M)            # the films have numbers of their own: tests/test_clock.py
    assert len(pictures) == len(numbers) == len(listed) and set(pictures) == {(f, n) for n, f in listed}


def test_block_diagrams_redraw_byte_for_byte(tmp_path):
    pytest.importorskip("matplotlib")
    mod = _load(ROOT / "docs" / "figures" / "make_diagrams.py", "make_diagrams")
    assert mod.main(["--out", str(tmp_path)]) == 0
    for name in mod.FIGURES:
        new, old = (tmp_path / f"{name}.svg").read_bytes(), (ROOT / "docs" / "figures" / f"{name}.svg").read_bytes()
        assert new == old, f"docs/figures/{name}.svg differs from what make_diagrams.py draws"


def test_the_front_picture_and_the_link_preview_redraw_byte_for_byte(tmp_path):
    mod = _load(ROOT / "docs" / "figures" / "make_hero.py", "make_hero")
    assert mod.main(["--out", str(tmp_path)]) == 0
    for name, (_, place) in mod.FIGURES.items():
        assert (tmp_path / f"{name}.svg").read_bytes() == (place / f"{name}.svg").read_bytes(), name
    # GitHub takes a PNG or JPG for the preview of a link: 1280 x 640, below 1 MB
    png = (ROOT / ".github" / "social_preview.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and int.from_bytes(png[16:20], "big") == 1280 and int.from_bytes(png[20:24], "big") == 640
    assert len(png) < 1_000_000
    # the animation works inside an <img>: no script, nothing loaded from elsewhere, and it stands still for who asked for that
    hero = (ROOT / "docs" / "figures" / "hero.svg").read_text(encoding="utf-8")
    assert "<script" not in hero and not re.search(r'(?:href|src)="http', hero) and "prefers-reduced-motion" in hero


def test_gnnacc_diagrams_redraw_byte_for_byte_and_its_plots_render(tmp_path):
    mpl = pytest.importorskip("matplotlib")
    mod = _load(ROOT / "gnnacc" / "docs" / "figures" / "make_figures.py", "gnnacc_make_figures")
    with mpl.rc_context():                      # its plots set their own rcParams; keep them out of other tests
        _draw_gnnacc(mod, tmp_path)


def _draw_gnnacc(mod, tmp_path):
    for name, fn in mod.FIGURES.items():
        fig = fn()
        if isinstance(fig, mod.SVG):
            fig.save(tmp_path / f"{name}.svg")
            assert (tmp_path / f"{name}.svg").read_bytes() == \
                (ROOT / "gnnacc" / "docs" / "figures" / f"{name}.svg").read_bytes(), name
        else:
            import matplotlib.pyplot as plt
            fig.savefig(tmp_path / f"{name}.svg", metadata={"Date": None})
            plt.close(fig)
            assert (tmp_path / f"{name}.svg").stat().st_size > 1000, name


def test_plotted_figures_redraw(tmp_path):
    mpl = pytest.importorskip("matplotlib")
    pytest.importorskip("scipy")
    mod = _load(ROOT / "scripts" / "make_figures.py", "make_figures_docs")
    mpl.rcdefaults()                            # the state a fresh `make docs-figures` starts from
    mod.fs.setup()
    mod.CSV_SUBDIR = "data"
    for name, fn in mod.DOCS_FIGURES.items():
        fn(tmp_path, name=name, ext=".svg")
        new = (tmp_path / f"{name}.svg").read_bytes()
        old = (ROOT / "docs" / "figures" / f"{name}.svg").read_bytes()
        assert b"<dc:date>" not in new, "SVG output must carry no date"
        recorded = re.search(rb"Matplotlib v([\d.]+)", old)
        if recorded and recorded.group(1).decode() == mpl.__version__ and mod.fs.FAMILY == "Inter":
            assert new == old, f"docs/figures/{name}.svg differs from what scripts/make_figures.py draws"
    for csv in (ROOT / "docs" / "figures" / "data").glob("*.csv"):
        assert (tmp_path / "data" / csv.name).exists(), csv.name


def test_recorded_gnnacc_mutation_run_matches_the_mutant_list():
    data = json.loads((ROOT / "gnnacc" / "docs" / "figures" / "data" / "mutation_results.json").read_text())
    mt = _load(ROOT / "gnnacc" / "hls" / "mutation_test.py", "gnnacc_mutation_test")
    assert sorted(r["name"] for r in data["mutants"]) == sorted(m.name for m in mt.MUTANTS)
    counted = [r for r in data["mutants"] if not r["equivalent"]]
    assert data["counted"] == len(counted) and data["detected"] == len(counted)
    assert all(r["outcome"] == "detected" for r in counted)
    assert all(r["outcome"] == "survived" for r in data["mutants"] if r["equivalent"])


def test_license_and_citation_agree_with_the_readme():
    lic = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert lic.startswith("MIT License") and "Copyright (c) 2026 Abdolvahab Khalili Sadaghiani" in lic
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    cff = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    doi = re.search(r'doi: "([^"]+)"', cff).group(1)
    assert doi in readme and "license: MIT" in cff
    try:
        import yaml
    except ImportError:
        return
    meta = yaml.safe_load(cff)
    assert meta["cff-version"] == "1.2.0" and meta["preferred-citation"]["doi"] == doi
    assert [a["family-names"] for a in meta["preferred-citation"]["authors"]] == ["Khalili Sadaghiani", "Nunez-Yanez"]
