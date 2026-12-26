"""What the documents say is what the ledgers hold.

Every run of the hardware leaves a record in ``ledger/``; the documents quote these records. The tests look for the
quoted sentences and numbers, so a record that changes without its documents fails here, and so does the reverse. The
front page is also compared with the paper's values (``ledger/paper_reported.json``).
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from accord import stream as st_

ROOT = Path(__file__).resolve().parents[1]
LEDGER = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in (ROOT / "ledger").glob("*.json")}
PATH, SYSTEM = LEDGER["rtl_path"]["contracts"], LEDGER["rtl_path"]["complete_accelerator"]
OVERLAY, ENGINE = LEDGER["ultra96_overlay"]["scenarios"], LEDGER["base_engine"]["classes"]
SYNTH, PAPER = LEDGER["rtl_synth"], LEDGER["paper_reported"]


def text(name: str) -> str:
    """A document with its line breaks and markup out of the way."""
    return re.sub(r"\s+", " ", (ROOT / name).read_text(encoding="utf-8").replace("**", ""))


def quotes(name: str, *phrases: str) -> None:
    doc = text(name)
    missing = [p for p in phrases if p not in doc]
    assert not missing, f"{name} does not say: {missing}"


def synth():
    """hw/synth/run.py as a module: it knows how the record adds up."""
    spec = importlib.util.spec_from_file_location("accord_synth_run", ROOT / "hw" / "synth" / "run.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def k(x: float, digits: int = 1) -> str:
    return f"{x / 1000:.{digits}f}k"


# ------------------------------------------------------------------------------------------- the front page
def test_the_front_page_shows_what_the_demonstration_prints():
    r = SYSTEM["images"]
    after = r["after_the_base_logits"]
    quotes("README.md", f"PASS images {r['frames']} digits, every word equal; exits after {r['exit_frames']['median']:,.0f} cycles, relations add {after['min']:,} to {after['max']:,}")
    demo = (ROOT / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^ +(\d+)  (commit|exit) +([\d,]+) +([\d.]+) us   yes$", demo, re.M)
    assert len(rows) >= 7
    for _, outcome, cycles, us in rows:
        age, run = int(cycles.replace(",", "")), r["exit_frames" if outcome == "exit" else "relation_frames"]
        assert run["min"] <= age <= run["max"] and abs(float(us) - age / 200) < 0.06


def test_the_front_page_quotes_the_paper():
    h, lat = PAPER["headline"], PAPER["config"]["latency_budget_kcycles"]["optimized"]
    total = PAPER["table4_ownership"]["optimized"]["total"][0]
    quotes("README.md", f"{h['top1_opt_pct']} % Top-1 at {h['p99_opt_ms']} ms p99 latency; {h['top1_opt_pct'] - h['top1_gain_over_sbe_pp']:.1f} % without the relations",
           f"| {h['q6_closure_pct']} % |", f"equal accuracy within ±{h['matched_q10_equivalence_margin_pp']} pp, {h['edp_reduction_vs_matched_q10_pct']} % lower energy–delay product",
           f"| Base logits ready | {lat['base_ready']}k cycles |", f"p99 of all images {lat['p99']}k cycles", f"| An image every | {k(PAPER['config']['ii_cycles']['optimized'])} cycles |",
           f"| LUTs of the ZU3EG | {total}k after routing |", f"holds {h['gate_lut_share_pct']} % of the optimized build's LUTs")


def test_the_front_page_quotes_the_runs_of_the_hardware():
    full, digits = PATH["load"]["full_size"], json.loads((ROOT / "models" / "digits" / "report.json").read_text(encoding="utf-8"))["test"]
    one, many = full["one_at_a_time"], full["back_to_back"]
    d, load = PATH["test"]["deadline"], PATH["load"]["load"]
    total = synth().whole(SYNTH, "load")
    closed = digits["closed_at_depth"]
    mean = sum(load["stages"][s]["mean"] for s in ("trunk", "certification", "after the end record"))
    quotes("README.md",
           f"| {one['base_logits_ready']:,} cycles with 100 classes |", f"| {many['mean_interval']:,.0f} cycles |",
           f"{one['in_system']['min']:,} to {one['in_system']['max']:,} cycles at the paper's load", f"{100 * closed[0] / sum(closed):.0f} % on the digits",
           f"{k(total['lut'])} (Yosys estimate)", f"a result leaves every {SYSTEM['stream']['mean_interval']:,.0f} cycles",
           f"token by token from cycle {SYSTEM['images']['first_lattice_word']['median']:,.0f} on",
           f"over its whole service, {d['deadlines_tried']} times", f"the longest reaction is {d['longest_reaction']} cycles, a quarter of the guard band",
           f"at the paper's load {mean:,.0f} cycles on average", f"with a producer that lies in {len(PATH['test']['hostile']['attacks']) - 1} ways",
           f"{sum(len(c) for c in PATH.values()) - 1} scenario runs on three contracts reproduce their record",
           f"{len(OVERLAY)} scenario runs reproduce their record; every word as in the reference at any speed of the memory",
           f"{total['lut']:,} LUT, {total['ff']:,} FF, {total['dsp']} DSP, {total['bram36'] + total['bram18'] / 2:.0f} RAMB36",
           f"{ENGINE['100']['dense_equivalent_parameters']:,} parameters at {ENGINE['100']['stored_bits_per_parameter']:.2f} bits with 100 classes")
    assert abs(d["longest_reaction"] / d["guard"] - 0.25) < 0.05


# ------------------------------------------------------------------------------------------- the hardware
def test_the_hardware_document_quotes_its_runs():
    im, st, full = SYSTEM["images"], SYSTEM["stream"], PATH["load"]["full_size"]
    d, total = PATH["test"]["deadline"], synth().whole(SYNTH, "load")
    share = synth().share(total)
    quotes("docs/HARDWARE.md",
           f"| base logits ready | {ENGINE['100']['logits_ready']:,} (100 classes), {ENGINE['10']['logits_ready']:,} (digits) |",
           f"| {full['one_at_a_time']['in_system']['min']:,} to {full['one_at_a_time']['in_system']['max']:,} |",
           f"| {full['back_to_back']['mean_interval']:,.0f} (100 classes), {st['mean_interval']:,.0f} (digits), {OVERLAY['burst']['cycles_per_frame']:,.0f} (digits, overlay with its DMA) |",
           f"call to result in memory | {OVERLAY['smoke']['exit_frames']['for_the_ps']['median']:,.0f} |",
           f"from cycle {im['first_lattice_word']['median']:,.0f} on", f"{d['guard']:,} cycles with 10 classes", f"observed is {d['longest_reaction']} cycles, over {d['deadlines_tried']} deadlines",
           f"{k(total['lut'])} LUTs, {k(total['ff'])} flip-flops, {total['dsp']} DSP blocks and {total['bram36'] + total['bram18'] / 2:.0f} block RAMs",
           f"which are {100 * share['lut']:.0f} %, {100 * share['ff']:.0f} %, {100 * share['dsp']:.0f} % and {100 * share['bram']:.0f} % of the ZU3EG",
           f"{ENGINE['100']['dense_equivalent_parameters']:,} parameters at {ENGINE['100']['stored_bits_per_parameter']:.2f} bits")
    # the table of the longest paths
    def paths(p: dict) -> str:
        return f"{p['deepest']}; " + (f"{p['over_10']} of {p['ends']:,}" if p["over_10"] else "none")
    pl = SYNTH["pl"]
    rows = {"shell": lambda x: SYNTH["shell"][x], "base engine": lambda x: pl[x]["engine"], "producer IP": lambda x: pl[x]["ips"]["producer"],
            "checker IP": lambda x: pl[x]["ips"]["checker"], "the whole overlay, mapped as one design": lambda x: SYNTH["as_one"][x]}
    quotes("docs/HARDWARE.md", *(f"| {name} | {paths(of('digits')['paths'])} | {paths(of('load')['paths'])} |" for name, of in rows.items()))
    for ip, n in (("producer", st_.PC_COUNT), ("checker", st_.CC_COUNT)):
        assert re.search(rf"\| {ip} IP \| `ap_ctrl`[^|]* {n} counters", text("docs/HARDWARE.md")), ip


def test_the_simulation_document_quotes_its_runs():
    im, st, cu, full = SYSTEM["images"], SYSTEM["stream"], SYSTEM["catch_up"], PATH["load"]["full_size"]
    r, load = PATH["test"], PATH["load"]["load"]
    f, p, o, d, h = r["smoke"]["relation_frames"], r["pipeline"], r["overload"], r["deadline"], r["hostile"]
    sm, me, sl, cp = OVERLAY["smoke"], OVERLAY["memory"], OVERLAY["stalled"], OVERLAY["copy"]
    quotes("docs/SIMULATION.md",
           f"base logits after {im['base_logits_ready']['median']:,.0f} cycles, results after {im['exit_frames']['median']:,.0f} (exit) and {im['relation_frames']['min']:,} to "
           f"{im['relation_frames']['max']:,} ({im['requested_destinations']} requested destinations over the {im['outcomes']['commit'] and 'eight'})",
           f"a frame leaves every {st['mean_interval']:,.0f} cycles", f"the last after {cu['largest_age']:,} of {cu['t_max']:,} cycles; the tap has passed over five lattices whole",
           f"({full['requested_per_frame']} requested destinations per image, {full['degree_2_share']:.0f} % of them at degree 2, {full['closed_at']['q6']:.0f} % closed at q6)",
           f"The base logits are ready after {full['one_at_a_time']['base_logits_ready']:,} cycles",
           f"{full['one_at_a_time']['in_system']['min']:,} to {full['one_at_a_time']['in_system']['max']:,}, and back to back one leaves every {full['back_to_back']['mean_interval']:,.0f}",
           f"{sm['exit_frames']['for_the_ps']['median']:,.0f} cycles for an exit and {sm['relation_frames']['for_the_ps']['median']:,.0f} with relation work (medians)",
           f"{OVERLAY['burst']['cycles_per_frame']:,.0f} cycles per image, which would be {OVERLAY['burst']['frames_per_second_at_200_mhz']:,.0f} images per second",
           ", ".join(f"{me[x]['for_the_ps']['median']:,.0f}" for x in ("quick", "ordinary")) + f" and {me['slow']['for_the_ps']['median']:,.0f} cycles (medians)",
           f"at most {sl['largest_age']:,} of {sl['t_max']:,} cycles", f"copies {cp['words']:,} words in {cp['copies']} pieces", f"takes {cp['cycles_for_4096_words']:,} cycles",
           f"{f['min']:,} to {f['max']:,} cycles with relation work, {r['smoke']['exit_frames'][0]} for an exit",
           f"a frame leaves every {p['interval']['median']:,.0f} cycles (median) at {p['destinations_per_frame']} requested destinations",
           f"the last after {o['largest_age']:,} of {o['t_max']:,} cycles", f"in steps of {d['step']} cycles, {d['deadlines_tried']} times",
           f"at most {d['longest_reaction']} cycles; the guard band is {d['guard']:,}", f"{len(h['attacks']) - 1} kinds of attack over {h['frames']} frames",
           f"{h['outcomes']['base logits']} frames retire their base logits, {h['outcomes']['commit']} commit",
           f"{load['at_the_papers_interval']['in_system']['median']:,.0f} cycles after its base logits (median; at most {load['at_the_papers_interval']['in_system']['max']:,}); back to back one "
           f"leaves every {load['back_to_back']['mean']:,.0f}")
    assert cu["lattices_passed_over"] == 5 and im["outcomes"]["commit"] == 8 and cp["wrong_bytes"] == 0
    assert not PATH["stress"]["overload"]["late_frames"] and len(o["late_frames"]) == 7 and o["frames"] == 12


def test_the_documents_quote_the_points_of_the_breadth():
    p = LEDGER["rtl_points"]["points"]
    for k, r in p.items():
        s, cells = {x: v["mean"] for x, v in r["stages"].items()}, r["cells"]
        quotes("docs/SIMULATION.md", "| " + " | ".join([*k.split("x"), f"{r['load']['requested_per_frame']:.2f}", f"{r['load']['closed_at_q6_pct']} % ({r['paper']['closed_at_q6_pct']} %)",
                                                        f"{r['load']['planes_per_set']:.2f}", *(f"{s[x]:,.0f}" for x in ("trunk", "certification", "after the end record")),
                                                        f"{r['interval']['with_the_papers_exits']:,.0f}", f"{cells['total']['lut']:,}", str(cells["total"]["dsp"]), f"{cells['share_pct']['bram']} %"]) + " |")
    small, large = p["16x128"]["stages"], p["96x128"]["stages"]
    after = [r["stages"]["after the end record"]["mean"] for r in p.values()]
    quotes("docs/SIMULATION.md", f"gets by with {large['trunk']['mean']:,.0f} cycles", f"from {small['certification']['mean']:,.0f} cycles at 16 tokens to {large['certification']['mean']:,.0f} at 96",
           f"it needs {min(after):,.0f} to {max(after):,.0f} cycles")
    assert abs(large["per record"]["min"] - 600) < 15 and "costs the producer about 600 cycles" in " ".join(text("docs/OPEN_HLS.md").split())
    every = {k: r["interval"]["with_the_papers_exits"] for k, r in p.items()}
    anchor = PAPER["config"]["ii_cycles"]["optimized"]
    assert every["64x128"] < 0.9 * anchor < anchor < every["96x128"] < 1.1 * anchor                          # what the caption of the README says


def test_the_open_flow_document_quotes_its_runs():
    im, r, load = SYSTEM["images"], PATH["test"], PATH["load"]["load"]
    after = r["smoke"]["stages"]["after the end record"]
    quotes("docs/OPEN_HLS.md", f"is done {im['stages']['trunk']['median']:.0f} cycles after the last base logit",
           f"| a destination that closes with its q6 prefixes | {r['smoke']['stages']['per record']['min']} |",
           f"| an exit, from the last base logit to the last word of the result | {im['exit_frames']['min'] - im['base_logits_ready']['min']} |",
           f"{after['min']} to {after['max']} with 10 classes",
           f"{load['requested_per_frame']} requested destinations per admitted frame, {load['degree_2_share']:.0f} % of them at degree 2, {load['closed_at']['q6']} % closed at q6")
    import csv
    import numpy as np
    # the first claim of the recorded frame: from its last word to the first word of a payload row
    of: dict = {}
    for x in csv.DictReader(open(ROOT / "docs" / "figures" / "data" / "path_frame_events.csv")):
        of.setdefault(x["stage"], []).append((int(x["first_cycle"]), int(x["last_cycle"])))
    taken = of["record"][0][1]
    quotes("docs/OPEN_HLS.md", f"reading the first granted row | {min(a for a, _ in of['row read'] if a > taken) - taken - 1} |")
    # the fit per destination, from the recorded destinations
    rows = list(csv.DictReader(open(ROOT / "docs" / "figures" / "data" / "path_records.csv")))
    q, w, cycles = (np.array([float(x[c]) for x in rows]) for c in ("query_planes", "candidate_transactions", "cycles"))
    _, per_query, per_candidate = np.linalg.lstsq(np.stack([np.ones(len(q)), q, w], 1), cycles, rcond=None)[0]
    quotes("docs/OPEN_HLS.md", f"about {per_query:.0f}, about {per_candidate:.0f} (fit over {len(rows)} destinations)")


def test_the_other_documents_quote_the_runs():
    d, full, im = PATH["test"]["deadline"], PATH["load"]["full_size"], SYSTEM["images"]
    one, many = full["one_at_a_time"], full["back_to_back"]
    total = synth().whole(SYNTH, "load")
    quotes("docs/ASSUMPTIONS.md", f"The guard band of the deadline ({d['guard']:,} cycles at the anchor)", f"{d['longest_reaction']} cycles, over {d['deadlines_tried']} deadlines",
           f"{ENGINE['100']['dense_equivalent_parameters']:,} dense-equivalent parameters")
    quotes("docs/CONFORMANCE.md", f"every one of {d['deadlines_tried']} deadlines", f"base logits after {one['base_logits_ready']:,} cycles (paper: 30.8k), an image every "
           f"{many['mean_interval']:,.0f} (31.0k), an image that does not exit after {one['in_system']['min']:,} to {one['in_system']['max']:,}",
           f"{k(total['lut'])} LUTs against {PAPER['table4_ownership']['optimized']['total'][0]}k", f"{ENGINE['100']['dense_equivalent_parameters']:,} parameters at 1.44 bits")
    quotes("docs/LANDSCAPE.md", f"The trunk ends {im['stages']['trunk']['median']:.0f} cycles after the base logits",
           f"leaves {one['in_system']['min'] - one['base_logits_ready']:,} to {one['in_system']['max'] - one['base_logits_ready']:,} cycles after them",
           f"the longest reaction observed is {d['longest_reaction']} cycles", f"bring the shell with its tap to {SYNTH['shell']['digits']['total']['lut']:,} LUTs")
    quotes("CONTRIBUTING.md", f"takes {SYNTH['shell']['digits']['blocks']['deadline_timer']['lut']} of the shell's {SYNTH['shell']['digits']['total']['lut']:,} LUTs", f"It takes {SYNTH['pl']['digits']['engine']['total']['dsp']} with ten classes",
           f"The generated checker takes {k(SYNTH['pl']['digits']['ips']['checker']['lut'])} LUTs")


def test_the_page_of_the_digits_quotes_their_report():
    rep = json.loads((ROOT / "models" / "digits" / "report.json").read_text(encoding="utf-8"))
    t, e, tr = rep["test"], rep["engine"], rep["training"]
    q6 = t["closed_at_depth"][0] / sum(t["closed_at_depth"])
    quotes("models/digits/README.md", f"{e['dense_equivalent_parameters']:,} dense-equivalent parameters at {e['bits_per_parameter']:.2f} stored bits",
           f"{tr['images']:,} images, {tr['epochs']} epochs on a CPU, seed {tr['seed']}; {tr['heldout']} further images",
           f"{t['frames']} images: {100 * t['accuracy_base']:.1f} % right with the base logits, {100 * t['accuracy']:.1f} % with the relations; {100 * rep['test_exit_share']:.0f} % of them exit",
           f"{t['requested_destinations']} requested neighbour sets on the {t['admitted_frames']} images that do not exit; {100 * q6:.0f} % of them close")
    assert t["decisions_changed"] == 0                       # every page that shows the digits says so
    for name in ("README.md", "models/digits/README.md", "docs/VERIFICATION.md"):
        assert "no decision" in text(name), name
    m = e["model_and_tables"]
    quotes("docs/VERIFICATION.md", f"the lattice of the trained model on {m['images']} images; {m['logits_differ']} of {m['logits']:,} logits differ, by one unit")
    assert m["lattice_differs"] == 0 and m["largest_logit_difference"] == 1


# ------------------------------------------------------------------------------------------- proofs, defects, cells
def test_the_documents_quote_the_proofs_the_defects_and_the_cells():
    import test_formal
    import test_hls_csim
    import test_points
    import test_sbe
    from test_overlay_flow import TIMER_MUTANTS
    formal = LEDGER["rtl_formal"]
    proof, cone, eng = len(test_formal.PROOF_MUTANTS), len(test_formal.CONE_MUTANTS), len(test_sbe.MUTANTS)
    defects, kernels = proof + cone + eng, len(test_hls_csim.MUTANTS) + len(test_points.MUTANTS)
    proofs = [p for p in formal["proofs"] if p["kind"] == "prove"]
    covers = sum(p["covers"] for p in formal["proofs"] if p["kind"] == "cover")
    instances = sum(len(p["instances"]) for p in proofs)
    per_block = {p["block"]: p["assertions"] for p in proofs}
    cones, timers = len(formal["cones"]), len(TIMER_MUTANTS)
    total, digits = synth().whole(SYNTH, "load"), synth().whole(SYNTH, "digits")
    share = synth().share(total)
    quotes("README.md",
           f"{defects} of {defects} caught: {proof} by a proof, {cone} by the cone check, {eng} by the comparison of the base engine",
           f"all {instances} instances proved by k-induction at the parameters of the design, {covers} covers reached; {cones} of {cones} cone checks pass",
           f"{kernels} of {kernels} mutants detected", f"{timers} of {timers} mutated timers caught")
    quotes("docs/VERIFICATION.md",
           f"{defects} of {defects} caught: {proof} fail a proof, {cone} the cone check, {eng} the comparison of the base engine",
           f"all {instances} instances proved at the parameters of the design ({sum(per_block.values())} assertions in {len(per_block)} blocks), {covers} of {covers} covers",
           f"{cones} of {cones} output groups depend on allowed inputs only", f"all {timers} mutated timers", f"all {kernels} mutants detected",
           f"samples {len(test_hls_csim.SAMPLE) + len(test_points.SAMPLE)} of the {kernels} kernel mutants", f"Its {len(test_hls_csim.MUTANTS)} edits cover",
           f"{total['lut']:,} LUTs, {total['ff']:,} flip-flops, {total['dsp']} DSP blocks and {total['bram36'] + total['bram18'] / 2:.0f} RAMB36: {100 * share['lut']:.0f}, {100 * share['ff']:.0f}, "
           f"{100 * share['dsp']:.0f} and {100 * share['bram']:.0f} % of the ZU3EG", f"take {digits['lut']:,} LUTs",
           f"base logits after {ENGINE['10']['logits_ready']:,} and {ENGINE['100']['logits_ready']:,}, an image every {ENGINE['100']['interval'][0]:,}")
    quotes("docs/LANDSCAPE.md", f"{defects} injected RTL defects, each caught")


# ------------------------------------------------------------------------------------------- the energy
def test_the_documents_say_how_the_energy_was_measured():
    """In the paper on the supply rails, "integrated over matched marked rails after idle subtraction"; here nothing has been measured."""
    v, bc = PAPER["table6"]["counter_to_rail_validation"], PAPER["table6"]["board_campaigns"]
    sentence, counters = "integrated over matched marked rails after idle subtraction", f"slope {v['slope']}, MAPE {v['mape_pct']} %, R² {v['r2']}"
    for name in ("README.md", "docs/CONFORMANCE.md", "hw/measure/README.md"):
        quotes(name, sentence, counters)
        assert "measured externally" in text(name) or "measurement from outside" in text(name), name
    assert PAPER["table6"]["energy_method"] == sentence and LEDGER["measured"]["runs"] == []
    page = "hw/measure/README.md"
    quotes(page, f"{bc['reference']['boards']} boards with {bc['reference']['bursts']:,} bursts and {bc['optimized']['boards']} boards with {bc['optimized']['bursts']:,}",
           "no number on this page is a measurement", f"Results leave this design every {ENGINE['10']['interval'][0] / 200e3:.3f} ms",
           f"the paper's every {PAPER['config']['ii_cycles']['optimized'] / 200e3:.3f} ms")
    # the pins of the page are those the script gives to Vivado
    pins = dict(re.findall(r"(busy|frame) ([A-Z]\d+)", re.search(r"foreach \{mark pin\} \{([^}]+)\}", (ROOT / "hw" / "ultra96" / "overlay.tcl").read_text(encoding="utf-8")).group(1)))
    assert {m: p for m, p in re.findall(r"^\| `(busy|frame)` \|[^|]*\| ([A-Z]\d+) ", (ROOT / page).read_text(encoding="utf-8"), re.M)} == pins and len(pins) == 2


# ------------------------------------------------------------------------------------------- the campaigns
def test_the_documents_quote_the_campaigns_of_the_kernels():
    full = LEDGER["model_campaign"]["full"]
    honest = [r for r in full.values() if r["campaign"] == "honest"]
    faults = [r for r in full.values() if r["campaign"] != "honest"]
    frames, ranks = sum(r["frames"] for r in honest), sum(r["rank_decisions"] for r in honest)
    injected = sum(a["frames"] for r in faults for a in r["attacks"])
    assert not any(a["escaped"] for r in faults for a in r["attacks"])
    quotes("README.md", f"{frames / 1e6:.1f} million honest frames", f"0 among {ranks / 1e6:.0f} million", f"0 of {injected / 1e6:.2f} million injected faults")
    quotes("docs/VERIFICATION.md", f"{frames / 1e6:.1f} million honest frames ({ranks / 1e6:.1f} million rank decisions)", f"{injected / 1e6:.2f} million injected faults")


# ------------------------------------------------------------------------------------------- the tests themselves
def test_the_numbers_of_tests_are_those_that_exist():
    env = {k: v for k, v in os.environ.items() if not k.startswith("ACCORD_FULL")}
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"], cwd=ROOT, env=env, capture_output=True, text=True)
    have = {m.group(1): int(m.group(2)) for m in re.finditer(r"tests/(test_\w+)\.py: (\d+)", r.stdout)}
    doc = text("docs/VERIFICATION.md")
    given = {m.group(1): int(m.group(2)) for m in re.finditer(r"`(?:tests/)?(test_\w+)\.py`,? \(?(\d+)\)?", doc)}
    assert len(given) >= 15 and {k: n for k, n in given.items() if have.get(k, n) != n} == {}
    if set(have) == {f.stem for f in (ROOT / "tests").glob("test_*.py")}:          # nothing is missing here: the total as well
        passed, skipped = map(int, re.search(r"(\d+) tests pass, (\d+) are skipped", doc).groups())
        assert passed + skipped == sum(have.values())
        quotes("README.md", f"{passed} tests pass")


# ------------------------------------------------------------------------------------------- commands
def commands(doc: str) -> list[str]:
    """The commands of a document: inline code, and the lines of its shell blocks without their comments."""
    lines = re.findall(r"`([^`\n]+)`", doc) + [ln.split(" #")[0] for block in re.findall(r"```bash\n(.*?)```", doc, re.S) for ln in block.splitlines()]
    return [part.strip() for ln in lines for part in re.split(r"&&|;", ln)]


@pytest.mark.parametrize("name", ["README.md", "CONTRIBUTING.md", "docs/VERIFICATION.md", "docs/SIMULATION.md", "docs/OPEN_HLS.md", "docs/HARDWARE.md",
                                  "docs/LANDSCAPE.md", "docs/clock/README.md", "hw/README.md", "hw/measure/README.md", "models/digits/README.md", "examples/README.md",
                                  "gnnacc/README.md"])
def test_every_make_target_and_script_a_document_names_exists(name):
    doc = (ROOT / name).read_text(encoding="utf-8")
    for cmd in commands(doc):
        words = cmd.split()
        while words and re.match(r"^[A-Z_]+=", words[0]):                 # variables in front of a command
            words = words[1:]
        if words[:1] == ["make"]:
            folder, words = (ROOT / words[2], words[3:]) if words[1:2] == ["-C"] else (ROOT, words[1:])
            targets = set(re.findall(r"^([\w-]+(?: [\w-]+)*):", (folder / "Makefile").read_text(), re.M))
            targets = {t for group in targets for t in group.split()}
            asked = [w for w in words if re.fullmatch(r"[a-z][\w-]*", w)]
            assert asked and set(asked) <= targets, f"{name}: `{cmd}`"
        for script in re.findall(r"(?:^|\s)((?:[\w-]+/)+[\w-]+\.(?:py|sh|tcl))\b", cmd):
            assert (ROOT / script).is_file() or (ROOT / name).parent.joinpath(script).is_file(), f"{name}: `{cmd}` ({script})"
